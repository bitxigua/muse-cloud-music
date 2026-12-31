#!/usr/bin/env python3
"""Muse cloud music CLI. JSON to stdout, no credentials in arguments."""

import argparse
import hashlib
import json
import os
import sqlite3
import sys

import fangpi
import jobs
from library import Library
from matching import VERSIONS, match


def doctor():
    result = {"status": "doctor", "python": sys.version.split()[0]}
    try:
        store = Library()
        result["library"] = "rclone" if store.remote else "local"
    except (ValueError, RuntimeError, OSError) as error:
        result["library"] = str(error) if not isinstance(error, OSError) else "目录不可访问"
    try:
        mode = jobs.backend()
        result["upload"] = mode
        result["next"] = (
            "确认 Muse 有可用的云盘上传工具，并能读取暂存路径"
            if mode == "native"
            else "仅验证了本机接口配置，未检测登录"
        )
    except (ValueError, RuntimeError, OSError) as error:
        result["upload"] = str(error) if not isinstance(error, OSError) else "配置不可读"
    return result


def catalog(title, artist):
    try:
        return {"status": "catalog", "songs": fangpi.search(title, artist)}
    except RuntimeError as exc:
        return {
            "status": "catalog_unavailable",
            "reason": str(exc),
            "search_page": fangpi.search_url(title, artist),
        }


def select(args):
    if not args.title.strip() or max(len(args.title), len(args.artist)) > 160:
        raise ValueError("请提供歌名，每项最多 160 字符")
    source = Library()
    index = source.index()
    paths = match(list(index), args.title, args.artist, args.version)
    if not paths:
        return {"status": "no_match", "version": args.version}
    # A stale choice must not silently select a different file if the folder changes.
    picks = {}
    for name in paths:
        key = hashlib.sha256(f"{name}\0{index[name]}".encode()).hexdigest()[:16]
        picks[key] = {"pick": key, "file": name, "size": index[name]}
    if args.pick and args.pick not in picks:
        raise ValueError("候选已变化，请重新匹配")
    if not args.pick and (len(paths) != 1 or not args.artist.strip() or args.version == "any"):
        return {"status": "choose", "count": len(paths), "choices": list(picks.values())[:25]}
    selected = picks[args.pick] if args.pick else next(iter(picks.values()))
    if args.command == "plan":
        return dict(status="ready", **selected)
    return jobs.send(source, selected["file"], selected["size"])


def parse(argv):
    parser = argparse.ArgumentParser(description="Muse 点歌与网易云音乐云盘入库")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor", help="只读检查基础配置")
    probe = commands.add_parser("test-download", help="从此仓库下载静音样本，独立验证文件交接")
    probe.add_argument("--version", choices=("studio", "live"), default="studio")
    probe.add_argument("--keep", action="store_true", help="保留本次测试副本并返回路径")
    commands.add_parser("pending", help="列出尚未核验的任务")
    for action in ("search", "plan", "send"):
        q = commands.add_parser(action)
        q.add_argument("--title", required=True)
        q.add_argument("--artist", default="")
        if action != "search":
            q.add_argument("--version", choices=VERSIONS, default="studio")
            q.add_argument("--pick", help="从上次候选中选定的标识")
    for action in ("verify", "finish"):
        q = commands.add_parser(action)
        q.add_argument("--ticket", required=True)
        if action == "finish":
            done = q.add_mutually_exclusive_group(required=True)
            done.add_argument("--cloud-id", help="经云盘核实的歌曲 ID")
            done.add_argument(
                "--confirmed-absent", action="store_true", help="确认未提交或确定失败后释放任务"
            )
    return parser.parse_args(argv)


def run(args):
    if args.command == "doctor":
        return doctor()
    if args.command == "search":
        return catalog(args.title, args.artist)
    if args.command == "test-download":
        from download_probe import probe

        return probe(args.version, args.keep)
    if args.command == "pending":
        return jobs.pending()
    if args.command == "verify":
        return jobs.finish(args.ticket)
    if args.command == "finish":
        return jobs.finish(args.ticket, args.cloud_id, args.confirmed_absent)
    return select(args)


def main():
    os.umask(0o077)
    try:
        result = run(parse(sys.argv[1:]))
    except (ValueError, RuntimeError) as error:
        result = {"status": "error", "reason": str(error)}
    except (OSError, sqlite3.Error) as error:
        result = {
            "status": "error",
            "reason": "文件或任务库读写失败，请核查路径、权限和磁盘空间",
            "error_type": type(error).__name__,
        }
    print(json.dumps(result, ensure_ascii=False))
    return 1 if result["status"] in ("error", "catalog_unavailable") else 0


if __name__ == "__main__":
    sys.exit(main())
