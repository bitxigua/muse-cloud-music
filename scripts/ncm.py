"""Optional loopback bridge for NeteaseCloudMusicApi-compatible servers."""

from __future__ import annotations

import http.client
import json
import os
import re
import secrets
import stat
from contextlib import contextmanager
from pathlib import Path

_PAGE = 100
_MAX_RESPONSE = 2 * 1024 * 1024
_MD5 = re.compile(r"[a-fA-F0-9]{32}")
_AUDIO = {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".flac": "audio/flac", ".wav": "audio/wav"}


@contextmanager
def _open(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as f:
            yield f
    except OSError:
        raise RuntimeError("无法读取文件，请检查路径和权限，不能使用符号链接") from None


def _config():
    port = os.getenv("MUSE_NCM_PORT", "")
    filename = os.getenv("MUSE_NCM_COOKIE_FILE", "")
    if not re.fullmatch(r"[0-9]{1,5}", port) or not 1 <= int(port) <= 65535:
        raise ValueError("MUSE_NCM_PORT 必须是有效的本机端口")
    if not os.path.isabs(filename):
        raise ValueError("MUSE_NCM_COOKIE_FILE 必须是绝对路径")
    with _open(filename) as f:
        info = os.fstat(f.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) not in (0o400, 0o600)
        ):
            raise ValueError("Cookie 文件须为当前用户所有且权限为 0400 或 0600")
        raw = f.read(8193)
    if len(raw) > 8192 or not re.fullmatch(rb"[A-Za-z0-9_-]+=[ -~]+(?:\r?\n)?", raw):
        raise ValueError("Cookie 文件应为单行 Cookie 值，不含请求头名称")
    return int(port), raw.rstrip().decode("ascii")


def check_config() -> None:
    """Validate local configuration without contacting the server."""
    _config()


def _request(config, route, body=None, headers=None):
    port, cookie = config
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=120 if body else 10)
    try:
        conn.request(
            "POST" if body else "GET",
            route,
            body=body,
            headers={"Cookie": cookie, "Cache-Control": "no-cache", **(headers or {})},
        )
        with conn.getresponse() as response:
            if response.status != 200:
                raise RuntimeError(f"云盘服务返回 HTTP {response.status}")
            data = response.read(_MAX_RESPONSE + 1)
            if len(data) > _MAX_RESPONSE:
                raise RuntimeError("云盘响应超过大小限制")
            result = json.loads(data)
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        raise RuntimeError("云盘连接失败或响应异常，请先核实云盘状态") from None
    finally:
        conn.close()
    if not isinstance(result, dict) or result.get("code") != 200:
        raise RuntimeError("云盘服务未确认成功，请检查登录状态及接口兼容性")
    return result


def lookup(md5: str) -> str | None:
    """Only report a miss after a complete scan with usable per-file MD5s."""
    if not isinstance(md5, str) or not _MD5.fullmatch(md5):
        raise ValueError("无效的文件 MD5")
    config = _config()
    offset = 0
    incomplete = False
    for _ in range(200):
        page = _request(config, f"/user/cloud?limit={_PAGE}&offset={offset}")
        rows, count, more = page.get("data"), page.get("count"), page.get("hasMore")
        if not isinstance(rows, list) or len(rows) > _PAGE:
            raise RuntimeError("云盘列表格式异常")
        for row in rows:
            digest = row.get("md5") if isinstance(row, dict) else None
            if not isinstance(digest, str) or not _MD5.fullmatch(digest):
                incomplete = True
            elif digest.lower() == md5.lower():
                song_id = str(row.get("songId"))
                if not re.fullmatch(r"[1-9][0-9]{0,24}", song_id):
                    raise RuntimeError("云盘已有该文件但缺少有效的歌曲 ID")
                return song_id
        offset += len(rows)
        if count is not None:
            if (
                type(count) is not int
                or offset > count
                or (more is not None and more != (offset < count))
            ):
                raise RuntimeError("云盘分页总数不一致，无法查重")
            more = offset < count
        elif more is None:
            more = len(rows) == _PAGE
        if more is False:
            if incomplete:
                raise RuntimeError("云盘列表缺少 MD5，无法确认文件是否已存在")
            return None
        if not rows or more is not True:
            break
    raise RuntimeError("云盘分页异常或超过 200 页，未完成查重")


def _parts(stream, size, head, tail):
    yield head
    while size:
        chunk = stream.read(min(size, 128 * 1024))
        if not chunk:
            raise RuntimeError("上传期间文件发生变化，请核实云盘状态")
        size -= len(chunk)
        yield chunk
    yield tail


def upload(path: Path) -> None:
    """Submit a single owned file once. Call lookup separately to verify."""
    mime = _AUDIO.get(path.suffix.lower())
    if not mime or re.search(r'[\x00-\x1f\x7f"\\]', path.name):
        raise ValueError("音频格式或文件名不适合上传")
    boundary = secrets.token_hex(24)
    head = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="songFile"; '
        f'filename="{path.name}"\r\nContent-Type: {mime}\r\n\r\n'
    ).encode()
    tail = f"\r\n--{boundary}--\r\n".encode()
    with _open(path) as f:
        info = os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size <= 0:
            raise ValueError("请选择非空的本地音频文件")
        _request(
            _config(),
            "/cloud",
            _parts(f, info.st_size, head, tail),
            {
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Content-Length": str(len(head) + info.st_size + len(tail)),
            },
        )
