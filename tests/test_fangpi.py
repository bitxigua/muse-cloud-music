import io
import sys
import unittest
from email.message import Message
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import fangpi


class SearchTests(unittest.TestCase):
    def setUp(self):
        factory = patch.object(fangpi, "build_opener")
        self.open_page = factory.start().return_value.open
        self.addCleanup(factory.stop)

    def respond(self, html, content_type="text/html"):
        data = io.BytesIO(html.encode("utf-8"))
        data.headers = Message()
        data.headers["Content-Type"] = content_type
        self.open_page.return_value = data

    def test_parse_only_same_site_and_preserve_versions(self):
        self.respond("""
          <a href="/music/13"><span>小雨 (现场)</span><i>A &amp; B</i></a>
          <a href="/music/13">播放&amp;下载</a>
          <a href="//www.fangpiw.com/music/14">播放&amp;下载</a>
          <a href="https://www.fangpiw.com/music/14">小雨 A &amp; B</a>
          <a href="https://other.example/music/74">无关 歌手</a>
          <a href="/music/17?a=b">无关 歌手</a>
          <a href="/music/18">小雨 第三位歌手</a>
        """)
        self.assertEqual(
            fangpi.search("小雨", "A & B", 2),
            [
                {"title": "小雨 (现场)", "artist": "A & B", "url": "https://www.fangpiw.com/music/13"},
                {"title": "小雨", "artist": "A & B", "url": "https://www.fangpiw.com/music/14"},
            ],
        )
        self.open_page.assert_called_once()
        request = self.open_page.call_args.args[0]
        self.assertEqual(request.full_url, "https://www.fangpiw.com/s/%E5%B0%8F%E9%9B%A8%20A%20%26%20B")
        self.assertEqual(self.open_page.call_args.kwargs["timeout"], 8)

    def test_untrusted_links(self):
        self.respond('<a href="https://bad.example/music/42">歌曲 歌手</a>')
        with self.assertRaises(RuntimeError):
            fangpi.search("歌曲")

    def test_no_results(self):
        self.respond("搜索结果 共 0 首")
        self.assertEqual(fangpi.search("test"), [])
        self.assertEqual(fangpi.search_url("a/b?#"), "https://www.fangpiw.com/s/a%2Fb%3F%23")

    def test_no_network_for_invalid_input(self):
        for args in [(" ",), ("..",), ("a", "", 0), ("a", "", 21), ("a" * 161,)]:
            with self.assertRaises(ValueError):
                fangpi.search(*args)
        self.open_page.assert_not_called()

    def test_response_validation(self):
        for page, kind in [
            ("x", "application/json"),
            ("Just a moment...", "text/html"),
            ("x" * (1024**2 + 1), "text/html"),
        ]:
            self.respond(page, kind)
            with self.assertRaises(RuntimeError):
                fangpi.search("test")

    def test_blocked_page_and_timeout(self):
        self.open_page.side_effect = HTTPError("", 403, "Forbidden", {}, io.BytesIO())
        with self.assertRaisesRegex(RuntimeError, "HTTP 403"):
            fangpi.search("test")
        self.open_page.side_effect = TimeoutError()
        with self.assertRaises(RuntimeError):
            fangpi.search("test")


if __name__ == "__main__":
    unittest.main()
