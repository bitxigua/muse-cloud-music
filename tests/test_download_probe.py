import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import download_probe as probe


class DownloadTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.temp = Path(root.name)
        output = patch.object(tempfile, "tempdir", root.name)
        output.start()
        self.addCleanup(output.stop)
        mock = patch.object(probe, "HTTPSConnection")
        self.conn = mock.start().return_value
        self.addCleanup(mock.stop)
        self.response = self.conn.getresponse.return_value.__enter__.return_value
        self.response.status = 200
        self.index = (ROOT / "fixtures/index.json").read_bytes()

    def test_versions_and_cleanup(self):
        for version in ("studio", "live"):
            key = version + ".wav"
            self.conn.reset_mock()
            self.response.read.side_effect = [self.index, (ROOT / "fixtures" / key).read_bytes()]
            data = probe.probe(version)
            self.assertEqual(data["sample"], key)
            self.assertEqual(self.conn.request.call_count, 2)
            self.conn.request.assert_called_with("GET", probe.PREFIX + key)
            self.assertTrue(data["second_process_read"])
            self.assertFalse(data["uploaded"] or data["fangpi_audio_tested"])
            self.assertEqual(list(self.temp.iterdir()), [])

    def test_keep(self):
        audio = (ROOT / "fixtures/live.wav").read_bytes()
        self.response.read.side_effect = [self.index, audio]
        data = probe.probe("live", keep=True)
        self.assertEqual(Path(data["path"]).read_bytes(), audio)
        self.assertFalse(data["cleaned"])

    def test_failures_leave_no_file(self):
        for broken in (TimeoutError(), b"RIFF", b"<html>", bytes(64044)):
            self.response.read.side_effect = [self.index, broken]
            with self.assertRaises(RuntimeError):
                probe.probe(keep=True)
            self.assertEqual(list(self.temp.iterdir()), [])

    def test_http_error_is_not_success(self):
        self.response.status = 403
        with self.assertRaisesRegex(RuntimeError, "403"):
            probe.probe()
        self.response.read.assert_not_called()
        self.assertEqual(self.conn.request.call_count, 1)
