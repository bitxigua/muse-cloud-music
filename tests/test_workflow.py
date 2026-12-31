"""Exercise the CLI using only local silence and a personal-drive fixture."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import library
import muse
import ncm


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.music = self.home / "Music"
        self.music.mkdir()
        self.state = self.home / "state"
        self.track = self.music / "阿海 - 白帆.wav"
        with wave.open(str(self.track), "wb") as out:
            out.setparams((1, 2, 8000, 0, "NONE", ""))
            out.writeframes(bytes(16000))
        self.args = ["--title", "白帆", "--artist", "阿海"]
        self.env = {
            "MUSE_STATE_DIR": str(self.state),
            "MUSE_LIBRARY": str(self.music),
            "HOME": str(self.home),
            "PATH": os.environ.get("PATH", ""),
        }
        # Never consult the operator's credentials, configuration or music.
        env = patch.dict(os.environ, self.env, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def call(self, *argv):
        return muse.run(muse.parse(argv))

    def cli(self, *argv):
        proc = subprocess.run(
            [sys.executable, "-B", str(SCRIPTS / "muse.py"), *argv],
            env=self.env,
            capture_output=True,
            check=True,
            timeout=20,
        )
        return json.loads(proc.stdout)

    def test_native_and_concurrent_duplicate(self):
        self.assertEqual(self.cli("doctor")["library"], "local")
        result = self.cli("plan", *self.args)
        self.assertEqual(result["status"], "ready")
        self.assertFalse(self.state.exists())
        with ThreadPoolExecutor(2) as pool:
            tasks = list(pool.map(lambda _: self.cli("send", *self.args), range(2)))
        self.assertEqual(sorted(x["status"] for x in tasks), ["handoff", "pending"])
        task = next(x for x in tasks if x["status"] == "handoff")
        staged = Path(task["path"])
        self.assertEqual(staged.read_bytes(), self.track.read_bytes())
        self.assertEqual(self.cli("pending")["tasks"][0]["ticket"], task["ticket"])
        self.assertEqual(
            self.cli("finish", "--ticket", task["ticket"], "--cloud-id", "52")["status"], "verified"
        )
        self.assertFalse(staged.exists())
        self.assertTrue(self.track.exists())
        self.assertEqual(self.cli("send", *self.args)["status"], "recorded")
        self.assertFalse(self.cli("pending")["tasks"])

    def test_choice_is_scoped(self):
        alt = self.music / "另一个专辑"
        alt.mkdir()
        other = alt / self.track.name
        shutil.copyfile(self.track, other)
        result = self.call("send", *self.args)
        self.assertEqual(result["count"], 2)
        self.assertFalse(self.state.exists())
        key = next(c["pick"] for c in result["choices"] if "/" in c["file"])
        self.assertEqual(self.call("plan", *self.args, "--pick", key)["status"], "ready")
        other.unlink()
        with self.assertRaises(ValueError):
            self.call("send", *self.args, "--pick", key)
        self.assertEqual(self.call("send", "--title", "白帆")["status"], "choose")
        self.assertEqual(self.call("send", *self.args, "--version", "live")["status"], "no_match")

    def test_reset_only_after_confirmed_failure(self):
        job = self.call("send", *self.args)
        with self.assertRaises(ValueError):
            self.call("finish", "--ticket", "../Music", "--confirmed-absent")
        with self.assertRaises(ValueError):
            self.call("finish", "--ticket", job["ticket"], "--cloud-id", "fake")
        self.assertEqual(self.call("verify", "--ticket", job["ticket"])["status"], "pending")
        self.call("finish", "--ticket", job["ticket"], "--confirmed-absent")
        self.assertFalse(Path(job["path"]).exists())
        self.assertTrue(self.track.exists())
        self.assertNotEqual(self.call("send", *self.args)["ticket"], job["ticket"])

    def test_unsafe_inputs_and_format(self):
        data = self.track.read_bytes()
        self.track.write_bytes(b"<html>invalid</html>" * 20)
        with self.assertRaises(ValueError):
            self.call("send", *self.args)
        self.assertFalse(list(self.state.iterdir()))
        target = self.home / "outside.wav"
        target.write_bytes(data)
        self.track.unlink()
        self.track.symlink_to(target)
        self.assertEqual(self.call("send", *self.args)["status"], "no_match")
        for path in ("../outside.wav", "/outside.wav", "a//b.wav", "a\nb.wav", ".hidden/a.mp3"):
            self.assertFalse(library.safe(path))

    def test_missing_library_and_default_inbox(self):
        del os.environ["MUSE_LIBRARY"]
        self.assertIn("尚无曲库", self.call("doctor")["library"])
        inbox = self.home / ".local/share/muse-cloud-music/inbox"
        inbox.mkdir(parents=True)
        shutil.copyfile(self.track, inbox / self.track.name)
        self.assertEqual(self.call("plan", *self.args)["status"], "ready")

    def test_blocked_catalog_independent(self):
        with patch.object(muse.fangpi, "search", side_effect=RuntimeError("HTTP 403")):
            self.assertEqual(self.call("search", *self.args)["status"], "catalog_unavailable")
        self.assertEqual(self.call("plan", *self.args)["status"], "ready")

    def bridge(self):
        os.environ["MUSE_UPLOAD_MODE"] = "ncm"
        for name in ("check_config", "lookup", "upload"):
            obj = patch.object(ncm, name)
            obj.start()
            self.addCleanup(obj.stop)

    def test_cloud_before_and_after(self):
        self.bridge()
        ncm.lookup.side_effect = [None, "765"]
        verified = self.call("send", *self.args)
        self.assertEqual(verified["cloud_id"], "765")
        self.assertEqual(verified["status"], "verified")
        digest = hashlib.md5(self.track.read_bytes(), usedforsecurity=False).hexdigest()
        ncm.lookup.assert_called_with(digest)
        ncm.upload.assert_called_once()
        self.assertFalse(ncm.upload.call_args.args[0].exists())

    def test_existing_or_incomplete_cloud(self):
        self.bridge()
        ncm.lookup.side_effect = [RuntimeError("查重失败"), "825"]
        with self.assertRaises(RuntimeError):
            self.call("send", *self.args)
        self.assertEqual(self.call("send", *self.args)["status"], "already_in_cloud")
        ncm.upload.assert_not_called()

    def test_uncertain_submission(self):
        self.bridge()
        ncm.lookup.side_effect = [None, None, "232"]
        ncm.upload.side_effect = RuntimeError("timeout")
        task = self.call("send", *self.args)
        self.assertEqual(task["status"], "pending")
        self.assertEqual(self.call("send", *self.args)["status"], "pending")
        self.assertEqual(self.call("verify", "--ticket", task["ticket"])["status"], "pending")
        self.assertEqual(self.call("verify", "--ticket", task["ticket"])["cloud_id"], "232")
        ncm.upload.assert_called_once()

    @unittest.skipUnless(shutil.which("rclone"), "optional rclone not installed")
    def test_rclone_local_alias(self):
        cfg = self.home / "rclone.conf"
        cfg.write_text(f"[private]\ntype = alias\nremote = {self.home}\n", encoding="utf-8")
        del os.environ["MUSE_LIBRARY"]
        os.environ.update(RCLONE_CONFIG=str(cfg), MUSE_RCLONE="private:Music")
        self.assertEqual(self.call("doctor")["library"], "rclone")
        self.assertEqual(self.call("plan", *self.args)["status"], "ready")
        result = self.call("send", *self.args)
        self.assertEqual(Path(result["path"]).read_bytes(), self.track.read_bytes())


if __name__ == "__main__":
    unittest.main()
