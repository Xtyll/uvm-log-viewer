import curses
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from viewer import viewer, message_slice, SOURCE
from index_uvm import Index

class Screen:
    def __init__(self, keys):
        self.keys = iter(keys)
        self.frames = []

    def getmaxyx(self):
        return 20, 120

    def erase(self):
        self.lines = {}

    def addnstr(self, y, x, s, width, attr):
        self.lines[y] = self.lines.get(y, "") + s[:width]

    def refresh(self):
        self.frames.append("\n".join(self.lines.values()))

    def getch(self):
        key = next(self.keys)
        return ord(key) if isinstance(key, str) else key

    def get_wch(self):
        return next(self.keys)


class ViewerTests(unittest.TestCase):
    def test_controls(self):
        keys = ["f", "a", "f", "f", "a", "/", "^", "P", "\n", "f",
                curses.KEY_MOUSE, "F", "q"]
        screen = Screen(keys)
        with Path(__file__).with_name("example.log").open("rb") as log, tempfile.TemporaryFile() as scratch:
            idx = Index(log, scratch)
            try:
                with patch.object(curses, "has_colors", return_value=False), patch.object(
                    curses, "getmouse", return_value=(0, 20, 1, 0, curses.BUTTON1_CLICKED)
                ):
                    viewer(screen, idx)
            finally:
                idx.close()
        self.assertIn("No visible records", screen.frames[3])
        final = screen.frames[-1]
        self.assertIn("data = 4", final)
        self.assertIn("7.5 ns", final)
        self.assertIn("UVM_ERROR", final)
        self.assertNotIn("driver.sv", final)
        self.assertNotIn("UVM_WARNING", final)

    def test_wheel_in_both_directions(self):
        screen = Screen([curses.KEY_MOUSE, curses.KEY_MOUSE, "q"])
        events = [(0, 5, 1, 0, flag) for flag in (curses.BUTTON5_PRESSED, curses.BUTTON4_PRESSED)]
        with Path(__file__).with_name("example.log").open("rb") as log, tempfile.TemporaryFile() as scratch:
            idx = Index(log, scratch)
            try:
                with patch.object(curses, "has_colors", return_value=False), patch.object(
                    curses, "mousemask"
                ) as mask, patch.object(curses, "getmouse", side_effect=events):
                    viewer(screen, idx)
                mask.assert_called_once_with(curses.BUTTON1_CLICKED | curses.BUTTON4_PRESSED | curses.BUTTON5_PRESSED)
            finally:
                idx.close()
        self.assertIn("simulation started", screen.frames[0])
        self.assertNotIn("simulation started", screen.frames[1])
        self.assertEqual(screen.frames[0], screen.frames[2])

    def test_horizontal_source_toggle(self):
        raw = b"UVM_INFO dir with spaces/test.sv(42) @ 10: env [TX] " + b"x"*10000 + b"tail"
        span = SOURCE.match(raw).span("location")
        display = raw[:span[0]] + raw[span[1]:]
        for shift in [0, 4, 8, 16, 9999, len(display)-4]:
            self.assertEqual(message_slice(raw, 0, len(raw), shift, 20, span), display[shift:shift+20])
