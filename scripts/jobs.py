"""Reserve uploads before handing a file to Muse. Uncertain writes are never repeated."""

import os
import re
import shutil
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path

import library
import ncm


def backend():
    mode = os.getenv("MUSE_UPLOAD_MODE", "native")
    if mode not in ("native", "ncm"):
        raise ValueError("MUSE_UPLOAD_MODE 应为 native 或 ncm")
    if mode == "ncm":
        ncm.check_config()
    return mode


def _base():
    base = Path(os.getenv("MUSE_STATE_DIR", "~/.local/state/muse-cloud-music")).expanduser()
    if not base.is_absolute() or base.is_symlink():
        raise ValueError("请为当前账号指定独立的状态目录绝对路径")
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = base.stat()
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("状态目录须归当前用户所有且仅自己可访问（0700）")
    return base


def _db(base):
    db = sqlite3.connect(base / "jobs.sqlite", timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS jobs (
        ticket TEXT PRIMARY KEY, sha TEXT UNIQUE NOT NULL, md5 TEXT NOT NULL,
        mode TEXT NOT NULL, cloud_id TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP)""")
    return db


def _summary(row):
    return {
        "status": "recorded" if row["cloud_id"] else "pending",
        "ticket": row["ticket"],
        "cloud_id": row["cloud_id"],
        "mode": row["mode"],
    }


def _get(db, ticket):
    if not re.fullmatch("[a-f0-9]{32}", ticket):
        raise ValueError("无效的任务编号")
    row = db.execute("SELECT * FROM jobs WHERE ticket=?", (ticket,)).fetchone()
    if not row:
        raise ValueError("未找到该任务")
    return row


def finish(ticket, cloud_id=None, absent=False):
    """Reconcile pending jobs. Clear only this ticket's private staging directory."""
    base = _base()
    with closing(_db(base)) as db:
        row = _get(db, ticket)
        if row["cloud_id"]:
            return _summary(row)
        if absent:
            if cloud_id is not None:
                raise ValueError("任务状态冲突")
            with db:
                change = db.execute("DELETE FROM jobs WHERE ticket=? AND cloud_id IS NULL", (ticket,))
                if not change.rowcount:
                    return _summary(_get(db, ticket))
            status = "released"
        else:
            if not cloud_id:
                if row["mode"] != "ncm" or backend() != "ncm":
                    return _summary(row)
                cloud_id = ncm.lookup(row["md5"])
                if not cloud_id:
                    return _summary(row)
            if not re.fullmatch(r"[1-9][0-9]{0,29}", cloud_id):
                raise ValueError("需要已核实的网易云歌曲 ID")
            with db:
                change = db.execute(
                    "UPDATE jobs SET cloud_id=? WHERE ticket=? AND cloud_id IS NULL", (cloud_id, ticket)
                )
                if not change.rowcount:
                    return _summary(_get(db, ticket))
            status = "verified"
    result = {"status": status, "ticket": ticket, "cloud_id": cloud_id}
    temp = base / ticket
    if temp.exists():
        try:
            shutil.rmtree(temp)
        except OSError:
            result["warning"] = "已记录结果，但暂存目录未清理"
    return result


def pending():
    with closing(_db(_base())) as db:
        rows = db.execute("SELECT * FROM jobs WHERE cloud_id IS NULL ORDER BY created")
        return {
            "status": "pending_list",
            "tasks": [dict(_summary(r), md5=r["md5"], created_utc=r["created"]) for r in rows],
        }


def send(source, name, size):
    mode = backend()
    base = _base()
    ticket = uuid.uuid4().hex
    stage = base / ticket
    stage.mkdir(mode=0o700)
    keep = False
    try:
        path = source.stage(name, size, stage)
        sha, md5 = library.fingerprints(path)
        with closing(_db(base)) as db:
            # Race-safe even when two conversations select the same bytes.
            with db:
                db.execute(
                    "INSERT OR IGNORE INTO jobs (ticket,sha,md5,mode) VALUES (?,?,?,?)",
                    (ticket, sha, md5, mode),
                )
                previous = db.execute("SELECT * FROM jobs WHERE sha=?", (sha,)).fetchone()
            if previous["ticket"] != ticket:
                return _summary(previous)
        if mode == "native":
            keep = True
            return {"status": "handoff", "ticket": ticket, "path": str(path), "md5": md5, "size": size}
        try:
            existing = ncm.lookup(md5)
        except (RuntimeError, ValueError, OSError):
            finish(ticket, absent=True)  # The upload has not started.
            raise
        if existing:
            return dict(finish(ticket, existing), status="already_in_cloud")
        try:
            ncm.upload(path)
            return finish(ticket)
        except (RuntimeError, ValueError, OSError):
            return {
                "status": "pending",
                "ticket": ticket,
                "mode": mode,
                "warning": "上传已尝试，暂不能确认结果。请先核对云盘，勿重复提交",
            }
    finally:
        if not keep and stage.exists():
            shutil.rmtree(stage)
