"""Read only an operator-configured directory or a connected personal rclone library."""

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

LIMIT = 256 * 1024 * 1024
FORMATS = {".mp3", ".flac", ".m4a", ".wav"}


def safe(name):
    return (
        isinstance(name, str)
        and 0 < len(name) <= 2048
        and not any(p.startswith(".") or not p for p in name.split("/"))
        and not re.search(r'[\x00-\x1f\x7f\\":]', name)
    )


def _rclone(*args, output=subprocess.PIPE):
    try:
        return subprocess.run(
            ["rclone", *args],
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.DEVNULL,
            timeout=180,
            check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("读取个人远程曲库失败，请检查 rclone 连接和权限") from exc


def _raise(error):
    raise error


class Library:
    def __init__(self):
        local = os.getenv("MUSE_LIBRARY")
        remote = os.getenv("MUSE_RCLONE")
        if not local and not remote:
            local = "~/.local/share/muse-cloud-music/inbox"
            if not Path(local).expanduser().is_dir():
                raise ValueError(
                    "尚无曲库。请设置 MUSE_LIBRARY、MUSE_RCLONE 或使用 ~/.local/share/muse-cloud-music/inbox"
                )
        if local and remote:
            raise ValueError("请设置 MUSE_LIBRARY 或 MUSE_RCLONE，只选一个专用曲库")
        if local:
            root = Path(local).expanduser()
            if not root.is_absolute() or not root.is_dir() or root.resolve() == Path("/"):
                raise ValueError("MUSE_LIBRARY 需要指向已有的曲库绝对路径")
            self.root = root.resolve()
            self.remote = None
        else:
            alias, _, folder = remote.partition(":")
            if not re.fullmatch(r"[A-Za-z0-9_][\w.-]*", alias) or not safe(folder.rstrip("/")):
                raise ValueError("MUSE_RCLONE 应使用已配置的个人存储和子目录，例如 mydisk:Music")
            if not shutil.which("rclone"):
                raise RuntimeError("远程模式需要 rclone")
            self.remote = remote.rstrip("/")
            self.root = None

    def _entries(self):
        if self.remote:
            raw = _rclone("lsjson", self.remote, "-R", "--files-only", "--no-modtime", "--no-mimetype")
            try:
                rows = json.loads(raw)
                if not isinstance(rows, list):
                    raise TypeError
                for row in rows:
                    yield row["Path"], row["Size"]
            except (KeyError, TypeError, ValueError) as exc:
                raise RuntimeError("无法识别 rclone 曲库列表") from exc
        else:
            for base, dirs, files in os.walk(self.root, onerror=_raise):
                dirs[:] = [d for d in dirs if safe(d) and not (Path(base) / d).is_symlink()]
                for name in files:
                    path = Path(base) / name
                    if path.suffix.lower() not in FORMATS:
                        continue
                    info = path.lstat()
                    if stat.S_ISREG(info.st_mode):
                        yield path.relative_to(self.root).as_posix(), info.st_size

    def index(self):
        items = {}
        for name, size in self._entries():
            if not safe(name) or Path(name).suffix.lower() not in FORMATS:
                continue
            if name in items:
                raise ValueError("曲库有重名的相对路径，无法唯一定位文件")
            if type(size) is int and 0 < size <= LIMIT:
                items[name] = size
        return items

    def stage(self, name, size, directory):
        """Copy a selected item to a fresh private directory. Never modify the original."""
        if not safe(name) or Path(name).suffix.lower() not in FORMATS or not 0 < size <= LIMIT:
            raise ValueError("无效的曲库条目")
        target = directory / Path(name).name
        with target.open("xb") as dest:
            if self.remote:
                _rclone("cat", self.remote + "/" + name, "--count", str(size + 1), output=dest)
            else:
                self._copy_local(name, size, dest)
        if target.stat().st_size != size:
            raise ValueError("文件大小变动或传输不完整，请重新检查曲库")
        return target

    def _copy_local(self, name, size, output):
        # Refuse symlinks even when a library entry changes between listing and opening.
        flags = os.O_RDONLY | os.O_NOFOLLOW
        parent = os.open(self.root, flags | os.O_DIRECTORY)
        try:
            *folders, filename = name.split("/")
            for folder in folders:
                child = os.open(folder, flags | os.O_DIRECTORY, dir_fd=parent)
                os.close(parent)
                parent = child
            fd = os.open(filename, flags | os.O_NONBLOCK, dir_fd=parent)
        finally:
            os.close(parent)
        with os.fdopen(fd, "rb") as source:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError("只支持普通音频文件")
            remaining = size + 1
            while remaining:
                data = source.read(min(remaining, 1024 * 1024))
                if not data:
                    break
                output.write(data)
                remaining -= len(data)


def fingerprints(path):
    """Reject obvious mismatches. A header check does not decode or rate the recording."""
    sha = hashlib.sha256()
    md5 = hashlib.md5(usedforsecurity=False)  # NetEase library identifier
    with path.open("rb") as f:
        h = f.read(12)
        checks = {
            ".wav": h.startswith(b"RIFF") and h[8:12] == b"WAVE",
            ".flac": h.startswith(b"fLaC"),
            ".m4a": h[4:8] == b"ftyp" and h[8:12] in (b"M4A ", b"isom", b"mp42", b"mp41"),
            ".mp3": h.startswith(b"ID3")
            or h[:2] in (b"\xff\xfb", b"\xff\xfa", b"\xff\xf3", b"\xff\xf2", b"\xff\xe3", b"\xff\xe2"),
        }
        if path.stat().st_size < 64 or not checks.get(path.suffix.lower()):
            raise ValueError("文件头与音频格式不符，已停止")
        f.seek(0)
        for block in iter(lambda: f.read(1024 * 1024), b""):
            sha.update(block)
            md5.update(block)
    return sha.hexdigest(), md5.hexdigest()
