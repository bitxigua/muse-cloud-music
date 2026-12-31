"""End-to-end download probe for two fixed, self-made digital silence fixtures."""

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from http.client import HTTPException, HTTPSConnection
from pathlib import Path

from matching import match

HOST = "raw.githubusercontent.com"
PREFIX = "/bitxigua/muse-cloud-music/6f47633f8671a423349a6d524b5fb61421df496f/fixtures/"
FILES = {
    "index.json": (104, "fd785dcdcc765a2a9b62800295d778629c488861561ed968c27f9879931c1a9a"),
    "live.wav": (32044, "643f8a8dc8bd9c19225afffad2becfec5426180b3749cb208abdf1a6c8354efc"),
    "studio.wav": (64044, "20eaebffe1816e0ffa6f7f854f5ef4ea80d5349faaf0ce1fec1b713e7fde58fa"),
}


def _fixture(key):
    size, checksum = FILES[key]
    conn = HTTPSConnection(HOST, timeout=12)
    try:
        conn.request("GET", PREFIX + key)
        with conn.getresponse() as response:
            if response.status != 200:
                raise RuntimeError(f"测试资源 {key} 返回 HTTP {response.status}")
            data = response.read(size + 1)
    except (HTTPException, OSError):
        raise RuntimeError(f"测试资源 {key} 连接失败或读取中断") from None
    finally:
        conn.close()
    if len(data) != size or hashlib.sha256(data).hexdigest() != checksum:
        raise RuntimeError(f"测试资源 {key} 长度或 SHA-256 不一致")
    return data


def probe(version="studio", keep=False):
    # No fallback to bundled fixtures. Success requires two actual HTTPS responses.
    index = json.loads(_fixture("index.json"))
    choices = match(list(index), "通路验证", "测试员", version)
    if len(choices) != 1 or index[choices[0]] != version + ".wav":
        raise RuntimeError("静音测试样本选版异常")
    key = index[choices[0]]
    folder = Path(tempfile.mkdtemp(prefix="muse-download-"))
    complete = False
    try:
        partial = folder / "download.part"
        partial.write_bytes(_fixture(key))
        path = partial.rename(folder / choices[0])
        # A second process reopens the actual path, just as a separate uploader would.
        read_back = (
            "import hashlib,sys,wave; from pathlib import Path; "
            "p=Path(sys.argv[1]); w=wave.open(str(p),'rb'); "
            "print(w.getnframes(),w.getframerate(),hashlib.sha256(p.read_bytes()).hexdigest()); w.close()"
        )
        try:
            result = subprocess.run(
                [sys.executable, "-I", "-B", "-c", read_back, str(path)],
                capture_output=True,
                text=True,
                timeout=10,
                check=True,
            )
        except (OSError, subprocess.SubprocessError):
            raise RuntimeError("接收进程无法读取下载的测试文件") from None
        frames, rate, checksum = result.stdout.strip().split()
        duration = int(frames) / int(rate)
        if duration != {"studio": 2, "live": 1}[version] or checksum != FILES[key][1]:
            raise RuntimeError("接收进程校验失败")
        report = {
            "status": "probe_passed",
            "sample": key,
            "source": "https://" + HOST + PREFIX + key,
            "bytes": path.stat().st_size,
            "seconds": duration,
            "sha256": checksum,
            "second_process_read": True,
            "uploaded": False,
            "fangpi_audio_tested": False,
            "path": str(path) if keep else None,
            "cleaned": not keep,
        }
        complete = True
        return report
    finally:
        if not (keep and complete):
            shutil.rmtree(folder)
