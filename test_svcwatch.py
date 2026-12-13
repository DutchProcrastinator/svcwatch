#!/usr/bin/env python3
# svcwatch - Copyright (C) 2026 DutchProcrastinator
# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for the parts of svcwatch that need neither systemd nor a terminal."""

import unittest

import svcwatch as s


class ParsingTest(unittest.TestCase):
    def test_show_output_splits_per_unit(self):
        blocks = s.parse_show("Id=a.service\nDescription=x=y\n\nId=b.service\n")
        self.assertEqual([b["Id"] for b in blocks], ["a.service", "b.service"])
        self.assertEqual(blocks[0]["Description"], "x=y")

    def test_unset_values(self):
        self.assertIsNone(s.parse_number("[not set]"))
        self.assertIsNone(s.parse_timestamp(""))
        self.assertIsNone(s.parse_span("infinity"))
        self.assertEqual(s.parse_span("1h 2min 3s"), 3723)

    def test_timer_warning(self):
        def timer(sub):
            return s.make_unit("a.timer", False, {"ActiveState": "active", "SubState": sub}, 0)
        self.assertTrue(timer("elapsed").no_next_run)
        self.assertFalse(timer("running").no_next_run)


class LayoutTest(unittest.TestCase):
    def test_panes_stay_inside_the_area(self):
        for count in range(1, 13):
            rects = s.grid(count, 60, 200)
            self.assertEqual(len(rects), count)
            for y, x, h, w in rects:
                self.assertTrue(y + h <= 60 and x + w <= 200)
                self.assertTrue(h >= s.MIN_PANE_HEIGHT and w >= s.MIN_PANE_WIDTH)

    def test_too_small(self):
        self.assertIsNone(s.grid(4, 8, 60))

    def test_clip_counts_wide_characters(self):
        self.assertEqual(s.clip("ab漢字", 4), "ab漢")

    def test_log_prefix_is_shortened(self):
        line = "Dec 13 00:47:47 ollama[1066]: ready"
        self.assertEqual(s.LOG_PREFIX.sub(r"\1 ", line), "00:47:47 ready")


if __name__ == "__main__":
    unittest.main()
