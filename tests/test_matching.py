import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from matching import VERSIONS, match


class MatchingTests(unittest.TestCase):
    def test_names_and_folders(self):
        good = ["甲 - 森林.mp3", "森林 - 甲.wav", "甲/森林.flac", "曲库/甲/旧日/森林.mp3", "甲-森林.M4A"]
        bad = ["乙 - 森林.mp3", "森林.flac", "森林/甲.wav", "乙/森林.mp3", "甲/乙 - 森林.mp3"]
        self.assertEqual(match(good + bad, "森林", "甲"), sorted(good))

    def test_mixed_versions(self):
        paths = [
            "甲 - 森林.mp3",
            "甲 - 森林（Live 2024）.mp3",
            "甲 - 森林DJ版.mp3",
            "甲 - 森林 [KTV版伴奏].mp3",
            "甲 - 森林 (Cover 乙).mp3",
        ]
        for expected, kind in zip(paths, VERSIONS[:-1]):
            with self.subTest(kind=kind):
                self.assertEqual(match(paths, "森林", "甲", kind), [expected])
        self.assertEqual(match(paths, "森林", "甲", "any"), sorted(paths))

    def test_keep_alternatives(self):
        paths = ["甲 - 船.wav", "甲 - 船.flac", "乙 - 船.mp3", "A/甲 - 船.mp3", "甲 - 船.mp3"]
        self.assertEqual(match(paths, "船"), sorted(paths[1:4]))
        self.assertEqual(match(paths[::-1], "船"), sorted(paths[1:4]))

    def test_no_fuzzy(self):
        paths = ["Neo - Sunshine.mp3", "Neo - Sun (feat. Z).mp3", "Neo - Sun!.mp3", "Neo - Sun Rise.mp3"]
        self.assertEqual(match(paths, "Sun", "Neo"), [])
        self.assertEqual(match(paths, "ＳＵＮ!", " neo "), [paths[2]])
        self.assertEqual(match(paths, "Sunrise", "Neo"), [])

    def test_special_titles(self):
        paths = ["AX - X-Y.mp3", "AX - X - Y.mp3", "AX - Live.mp3"]
        for title, wanted in zip(["X-Y", "X - Y", "Live"], paths):
            self.assertEqual(match(paths, title, "AX"), [wanted])
        self.assertEqual(match(paths, "X", "AX"), [])

    def test_album_and_compound_tags(self):
        paths = ["甲/巡回演唱会/船.flac", "甲 - 船【翻唱】（现场版）.mp3"]
        self.assertEqual(match(paths, "船", "甲"), [])
        self.assertEqual(match(paths, "船", "甲", "live"), [paths[0]])
        self.assertEqual(match(paths, "船", "甲", "any"), sorted(paths))

    def test_artist_unspecified_and_special_endings(self):
        paths = ["甲/巡回演唱会/甲 - 船.mp3", "甲 - 远行 - 船.mp3", "AX - Alive.mp3"]
        self.assertEqual(match(paths, "船"), [])
        self.assertEqual(match(paths, "船", "甲", "live"), [paths[0]])
        self.assertEqual(match(paths, "A", "AX", "live"), [])
        self.assertEqual(match(paths, "Alive", "AX"), [paths[2]])

    def test_nested_version_folders(self):
        paths = ["Live/阿海/白帆.wav", "阿海/演唱会/Disc 1/阿海 - 白帆.wav", "阿海/Live/白帆.mp3"]
        self.assertEqual(match(paths, "白帆", "阿海"), [])
        self.assertEqual(match(paths, "白帆", "阿海", "live"), sorted(paths))
        self.assertEqual(match(["Live/Sea.wav"], "Sea", "Live"), ["Live/Sea.wav"])

    def test_invalid(self):
        with self.assertRaises(ValueError):
            match([], " ")
        with self.assertRaises(ValueError):
            match([], "船", version="unknown")


if __name__ == "__main__":
    unittest.main()
