"""Optional Fangpi search. Reads a single HTML result page, never follows links."""

import re
from html.parser import HTMLParser
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, Request, build_opener

_ORIGIN = "https://www.fangpiw.com"
_MAX_BYTES = 1024 * 1024
_SONG = re.compile(r"(?:(?:https:)?//www\.fangpiw\.com)?(/music/[0-9]{1,20})/?")


def search_url(title: str, artist: str = "") -> str:
    if not all(isinstance(x, str) and len(x) <= 160 for x in (title, artist)):
        raise ValueError("歌名和歌手须为不超过 160 个字符的文本")
    if not title.strip() or title.strip() in (".", ".."):
        raise ValueError("请提供歌名")
    query = f"{title.strip()} {artist.strip()}".strip()
    return _ORIGIN + "/s/" + quote(query, safe="")


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _fetch(url):
    req = Request(url, headers={"Accept": "text/html", "User-Agent": "MuseCloudMusic/1.0"})
    try:
        with build_opener(_NoRedirect).open(req, timeout=8) as response:
            if response.headers.get_content_type() != "text/html":
                raise RuntimeError("放屁网未返回 HTML 搜索页")
            data = response.read(_MAX_BYTES + 1)
    except HTTPError as error:
        error.close()
        raise RuntimeError(f"放屁网搜索不可用（HTTP {error.code}）") from error
    except (OSError, HTTPException) as error:
        raise RuntimeError("无法连接放屁网或读取搜索页") from error
    if len(data) > _MAX_BYTES:
        raise RuntimeError("搜索页超过 1 MiB")
    return data.decode("utf-8", errors="replace")


class _Songs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = {}
        self.path = None
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            match = _SONG.fullmatch(dict(attrs).get("href") or "")
            self.path = match[1] if match else None
            self.parts = []

    def handle_data(self, data):
        if self.path and data.strip():
            self.parts.append(" ".join(data.split()))

    def handle_endtag(self, tag):
        if tag == "a" and self.path:
            label = " ".join(self.parts)
            if label and len(label) <= 320 and label.replace(" ", "") != "播放&下载":
                self.links.setdefault(self.path, self.parts)
            self.path = None


def _split(parts, title, artist):
    if len(parts) == 2:
        return parts
    label = " ".join(parts)
    if artist and label.lower().endswith(" " + artist.lower()):
        return label[: -len(artist)].rstrip(), label[-len(artist) :]
    if label.lower().startswith(title.lower() + " "):
        suffix = label[len(title) :].strip()
        if not suffix.startswith(("(", "（", "[")):
            return label[: len(title)], suffix
    name, _, singer = label.rpartition(" ")
    return (name, singer) if name else (label, "")


def search(title: str, artist: str = "", limit: int = 8) -> list[dict]:
    """Return untrusted metadata only. A blocked or changed page is not a miss."""
    if type(limit) is not int or not 1 <= limit <= 20:
        raise ValueError("limit 须为 1 到 20 的整数")
    page = _fetch(search_url(title, artist))
    parser = _Songs()
    parser.feed(page)
    parser.close()
    if not parser.links and not re.search(r"共\s*0\s*首|没有找到相关歌曲|暂无搜索结果", page):
        raise RuntimeError("放屁网搜索页无法识别，可能需要验证或页面结构已变")
    results = []
    for path, parts in parser.links.items():
        name, singer = _split(parts, title.strip(), artist.strip())
        results.append({"title": name, "artist": singer, "url": _ORIGIN + path})
        if len(results) == limit:
            break
    return results
