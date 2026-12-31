"""Exercise the real HTTP connection against a temporary loopback fixture."""

import hashlib
import json
import os
import subprocess
import sys
import threading
import unittest
import wave
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ncm

DIGEST = "a" * 32


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        data = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        self.server.calls.append((self.command, self.path, self.headers, data))
        status, result = self.server.replies.pop(0)
        self.send_response(status)
        if status == 302:
            self.send_header("Location", "/unexpected")
        self.end_headers()
        self.wfile.write(result if isinstance(result, bytes) else json.dumps(result).encode())

    do_POST = do_GET


class BridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        server = cls.server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        cls.addClassCleanup(server.server_close)
        cls.addClassCleanup(thread.join)
        cls.addClassCleanup(server.shutdown)

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cookie = Path(tmp.name) / "session"
        self.cookie.write_bytes(b"MUSIC_U=test-value\n")
        self.cookie.chmod(0o600)
        self.track = Path(tmp.name) / "测试.wav"
        self.track.write_bytes(b"mock-file" * 30000)
        self.server.replies = []
        self.server.calls = []
        env = patch.dict(
            os.environ, MUSE_NCM_PORT=str(self.server.server_port), MUSE_NCM_COOKIE_FILE=str(self.cookie)
        )
        env.start()
        self.addCleanup(env.stop)

    def test_config_is_local_only(self):
        self.assertIsNone(ncm.check_config())
        self.cookie.chmod(0o644)
        with self.assertRaises(ValueError):
            ncm.check_config()
        self.cookie.chmod(0o400)
        with patch.dict(os.environ, MUSE_NCM_PORT="example.com:80"), self.assertRaises(ValueError):
            ncm.check_config()
        self.cookie.chmod(0o600)
        self.cookie.write_bytes(b"MUSIC_U=test-value\r\nOther: test\n")
        with self.assertRaises(ValueError):
            ncm.check_config()
        self.assertFalse(self.server.calls)

    def test_paged_match(self):
        first = {"code": 200, "data": [{"md5": "b" * 32, "songId": 1}], "count": 2}
        last = {"code": 200, "data": [{"md5": DIGEST.upper(), "songId": 123}], "count": 2}
        self.server.replies = [(200, first), (200, last)]
        self.assertEqual(ncm.lookup(DIGEST), "123")
        self.assertEqual(
            [x[1] for x in self.server.calls],
            ["/user/cloud?limit=100&offset=0", "/user/cloud?limit=100&offset=1"],
        )
        self.assertEqual(self.server.calls[0][2]["Cookie"], "MUSIC_U=test-value")

    def test_missing_and_incomplete_are_different(self):
        self.server.replies = [(200, {"code": 200, "data": [], "count": 0})]
        self.assertIsNone(ncm.lookup(DIGEST))
        for rows in (
            {"data": [{}]},
            {"data": [{"md5": DIGEST}]},
            {"data": [], "hasMore": True},
            {"data": [], "count": 5},
        ):
            self.server.replies = [(200, {"code": 200, **rows})]
            with self.assertRaises(RuntimeError):
                ncm.lookup(DIGEST)

    def test_upload(self):
        self.server.replies = [(200, {"code": 200})]
        self.assertIsNone(ncm.upload(self.track))
        method, route, headers, body = self.server.calls[0]
        self.assertEqual((method, route), ("POST", "/cloud"))
        self.assertEqual(headers["Cookie"], "MUSIC_U=test-value")
        boundary = headers.get_boundary().encode()
        head, payload = body.split(b"\r\n\r\n", 1)
        self.assertTrue(head.startswith(b"--" + boundary))
        self.assertIn('name="songFile"; filename="测试.wav"'.encode(), head)
        self.assertEqual(payload, self.track.read_bytes() + b"\r\n--" + boundary + b"--\r\n")

    def test_failure_is_redacted_and_never_retried(self):
        for reply in [
            (302, {}),
            (200, {"code": 401, "msg": "test-value"}),
            (200, b"invalid test-value"),
            (200, b"x" * 201),
        ]:
            self.server.replies = [reply]
            self.server.calls.clear()
            with patch.object(ncm, "_MAX_RESPONSE", 200), self.assertRaises(RuntimeError) as error:
                ncm.upload(self.track)
            self.assertNotIn("test-value", str(error.exception))
            self.assertEqual(len(self.server.calls), 1)

    def test_cli_to_loopback_cloud(self):
        home = self.cookie.parent
        root = home / "music"
        root.mkdir()
        selected = root / "阿海 - 白帆.wav"
        with wave.open(str(selected), "wb") as out:
            out.setparams((1, 2, 8000, 0, "NONE", ""))
            out.writeframes(bytes(8000))
        digest = hashlib.md5(selected.read_bytes(), usedforsecurity=False).hexdigest()
        found = {"code": 200, "data": [{"md5": digest, "songId": 782}], "count": 1}
        empty = {"code": 200, "data": [], "count": 0}
        self.server.replies = [(200, empty), (200, {"code": 200}), (200, empty), (200, found)]
        env = {
            "HOME": str(home),
            "MUSE_UPLOAD_MODE": "ncm",
            "MUSE_LIBRARY": str(root),
            "MUSE_NCM_COOKIE_FILE": str(self.cookie),
            "MUSE_NCM_PORT": str(self.server.server_port),
        }

        def run(*args):
            result = subprocess.run(
                [sys.executable, "-B", str(Path(ncm.__file__).with_name("muse.py")), *args],
                capture_output=True,
                check=True,
                env=env,
                timeout=10,
            )
            self.assertNotIn(b"test-value", result.stdout + result.stderr)
            return json.loads(result.stdout)

        send = ("send", "--artist", "阿海", "--title", "白帆")
        result = run(*send)
        self.assertEqual(result["status"], "pending")
        self.assertEqual(run(*send)["status"], "pending")
        verified = run("verify", "--ticket", result["ticket"])
        self.assertEqual((verified["status"], verified["cloud_id"]), ("verified", "782"))
        self.assertEqual(run(*send)["status"], "recorded")
        self.assertEqual([call[0] for call in self.server.calls], ["GET", "POST", "GET", "GET"])
        self.assertIn(selected.read_bytes(), self.server.calls[1][3])
        self.assertTrue(selected.exists())

    def test_invalid_data_never_sent(self):
        with self.assertRaises(ValueError):
            ncm.lookup("")
        with self.assertRaises(ValueError):
            ncm.upload(self.track.with_name("a\nb.wav"))
        link = self.track.with_name("alias.wav")
        link.symlink_to(self.track)
        with self.assertRaises(RuntimeError):
            ncm.upload(link)
        self.assertFalse(self.server.calls)


if __name__ == "__main__":
    unittest.main()
