"""Offline regression cases for printed word lists. Run with python -m unittest."""

import unittest

from textbook import extract_words, headword


class TextbookTests(unittest.TestCase):
    def test_english_only(self):
        for line, expected in [
            ("1. abandon /əˈbændən/ vt. 放弃；抛弃", "abandon"),
            ("2 ． ability [əˈbɪləti] n. 能力", "ability"),
            ("★ take part in phr. 参加", "take part in"),
            ("well - known adj . 著名的", "well-known"),
            ("don’ t worry 不要担心", "don't worry"),
            ("in the open air 露天", "in the open air"),
            ("a number of 许多", "a number of"),
            ("talk to sb. 和某人谈话", "talk to sb."),
            ("Words and Expressions", ""),
            ("Unit 2 Travelling Around", ""),
            ("adj. 令人惊奇的", ""),
            ("[əˈbɪləti] n.", ""),
            ("中文释义", ""),
            ("", ""),
        ]:
            with self.subTest(line=line):
                self.assertEqual(headword(line), expected)

    def test_split_header_and_chinese_misread_as_english(self):
        lines = [
            [["Travelling", 155, 23, 148, 34], ["Around", 314, 23, 113, 26]],
            [["Unit", 28, 24, 62, 25], ["2", 102, 24, 15, 25]],
            [["look", 64, 209, 64, 26], ["forward", 138, 209, 115, 26],
             ["to", 264, 212, 31, 23], ["Bfj", 342, 208, 73, 32]],
            [["apple", 63, 519, 83, 34]],
        ]
        self.assertEqual(extract_words(lines, [[342, 208, 31, 32]]), ["look forward to", "apple"])
        self.assertEqual(extract_words(lines[-1:], []), ["apple"])
        self.assertEqual(extract_words([], []), [])
