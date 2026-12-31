"""Conservative music filename matching. No filesystem or network access."""

import posixpath
import re
import unicodedata

VERSIONS = ("studio", "live", "remix", "instrumental", "cover", "any")
_PRIORITY = {ext: i for i, ext in enumerate((".flac", ".wav", ".m4a", ".mp3"))}
_MARKERS = {
    "live": r"(?<![a-z])(?:live|unplugged)(?![a-z])|现场|演唱会|不插电",
    "remix": r"(?<![a-z])(?:dj|remix|mix)(?![a-z])|混音|舞曲|慢摇|电音",
    "instrumental": r"(?<![a-z])(?:instrumental|karaoke|ktv)(?![a-z])|伴奏|纯音乐|无人声",
    "cover": r"(?<![a-z])cover(?![a-z])|翻唱",
    "studio": r"(?<![a-z])studio(?![a-z])|录音室|原唱|原版",
}
_NOTE = re.compile(r"\(([^()]*)\)$|\[([^\[\]]*)\]$|【([^【】]*)】$")
_SUFFIX = re.compile(
    r"(?:\s+[-–—]?\s*|[-–—])"
    r"((?:live|unplugged|dj|remix|mix|instrumental|karaoke|ktv|cover|studio)"
    r"(?: version|版)?)$"
    r"|((?:现场|演唱会|翻唱|混音|伴奏|纯音乐|电音|原唱|录音室|原版|(?<![a-z])(?:dj|live|ktv))版?)$"
)
_SEPARATOR = re.compile(r"\s+[-–—]\s+")
_COMPACT = re.compile(r"\s*[-–—]\s*")


def _normalize(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def _markers(note: str) -> set[str]:
    return {kind for kind, pattern in _MARKERS.items() if re.search(pattern, note)}


def _split_version(name: str) -> tuple[str, set[str]]:
    """Only remove recognized trailing annotations. Keep subtitles and punctuation."""
    kinds = set()
    while True:
        note = _NOTE.search(name) or _SUFFIX.search(name)
        if not note or not note.start():
            break
        found = _markers(note.group())
        if not found:
            break
        kinds.update(found)
        name = name[: note.start()].rstrip()
    return name, kinds


def _titles(stem: str, folders: list[str], artist: str):
    # Try explicit filename credits first. A parent folder can't override a credit.
    album_kinds = set()
    for folder in folders:
        if folder != artist:
            album_kinds.update(_markers(folder))
    for separator in (_COMPACT if artist else _SEPARATOR).finditer(stem):
        left, right = stem[: separator.start()], stem[separator.end() :]
        if left and right:
            if not artist or left == artist:
                yield right, album_kinds
            if artist and right == artist:
                yield left, album_kinds
        if not artist:
            break
    if not artist or artist in folders[-2:]:
        yield stem, album_kinds


def match(paths: list[str], title: str, artist: str = "", version: str = "studio") -> list[str]:
    """Return original POSIX paths, preserving distinct alternatives for selection."""
    if version not in VERSIONS:
        raise ValueError("不支持的版本")
    title, artist = _normalize(title), _normalize(artist)
    if not title:
        raise ValueError("歌名不能为空")
    choices = {}
    for path in paths:
        base, ext = posixpath.splitext(path)
        *folders, stem = [_normalize(part) for part in base.split("/")]
        for candidate, album_kinds in _titles(stem, folders, artist):
            name, kinds = _split_version(candidate)
            if name != title:
                continue
            kinds = (kinds | album_kinds) or {"studio"}
            if version != "any" and kinds != {version}:
                continue
            # Only prefer a format when the original directory and stem coincide.
            rank = _PRIORITY.get(ext.lower())
            key = (base, "") if rank is not None else (base, ext)
            variants = choices.setdefault(key, {})
            variants.setdefault(rank, set()).add(path)
            break
    return sorted(path for variants in choices.values() for path in variants[min(variants)])
