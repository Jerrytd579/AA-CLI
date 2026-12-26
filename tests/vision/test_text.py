"""Verify which parts of a screenshot label are safe to ignore."""

import unittest

from aa_cli.vision.text import key, letters


class LabelTests(unittest.TestCase):
    def test_punctuation_and_case_do_not_split_unit_names(self):
        self.assertEqual(key("C.E.O."), "ceo")
        self.assertEqual(key("Wind Song"), key("WINDSOnG"))

    def test_numbered_labels_remain_distinct(self):
        self.assertEqual(key("Room #12"), "room12")
        self.assertNotEqual(key("Room 12"), key("Room 2"))

    def test_button_countdown_is_optional(self):
        self.assertEqual(letters("Play Here (3)"), "playhere")
        self.assertEqual(letters(""), "")
