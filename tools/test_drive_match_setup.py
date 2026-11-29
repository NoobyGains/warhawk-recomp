import os
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import drive_match_setup as driver
from drive_match_setup import (contradicts_options, measure_menu_viewport, next_action,
                               parse_rotation_slot, read_split_flags, recent_pair)
from read_match_setup import editor_state


class MatchSetupTests(unittest.TestCase):
    def setUp(self):
        self.state = {"tab": "Game Options", "editing": True, "row": "mode", "map": "Island Outpost",
                      "mode": "Team Death Match", "layout": "Island Battle", "time_limit_minutes": 30}

    def test_enter_adjust_and_recheck(self):
        self.assertEqual(next_action({**self.state, "editing": False}, {"time": 5}), "open")
        self.assertEqual(next_action(self.state, {"time": 5}), "down")
        self.assertEqual(next_action({**self.state, "row": "time"}, {"time": 5}), "left")
        self.assertEqual(next_action({**self.state, "time_limit_minutes": 5}, {"time": 5}), "ready")
        self.assertEqual(next_action(self.state, {"mode": "Death Match", "time": 5}), "right")
        self.assertEqual(next_action({**self.state, "row": "time"}, {"mode": "Death Match"}), "up")

    def test_unknown_screen_or_unreadable_target_never_sends_input(self):
        self.assertEqual(next_action({"tab": "Start Game"}, {"time": 5}), "wait")
        self.assertEqual(next_action({**self.state, "mode": ""}, {"mode": "Death Match"}), "wait")
        self.assertEqual(next_action({**self.state, "row": None}, {"time": 5}), "wait")
        for targets in ({"time": 5}, {"time": 30}, {"time": 30, "split_policy": "same-team"}):
            self.assertEqual(next_action({**self.state, "editing": None}, targets), "wait")

    def test_editor_state_requires_distinct_witnesses(self):
        self.assertEqual(editor_state("Set Game Options"), (False, None))
        self.assertEqual(editor_state("Menu"), (True, None))
        self.assertEqual(editor_state("", "Games In Rotation", "Move up or down"), (True, "rotation"))
        self.assertEqual(editor_state("Option"), (None, None))
        self.assertEqual(editor_state("", "Games In Rotation", ""), (None, None))

    def test_setup_evidence_discards_changes_and_unrequested_start(self):
        targets = {"map": "Island Outpost", "time": 30, "rotation_slot": (1, 1)}
        self.assertFalse(contradicts_options(self.state, targets, start_requested=False))
        self.assertTrue(contradicts_options({**self.state, "map": "Eucadia"}, targets, start_requested=True))
        self.assertTrue(contradicts_options({**self.state, "rotation_slot": (1, 2)}, targets, start_requested=True))
        self.assertTrue(contradicts_options({"tab": "Advanced Options"}, targets, start_requested=True))
        self.assertTrue(contradicts_options({"tab": "Start Game"}, targets, start_requested=False))
        self.assertFalse(contradicts_options({"tab": "Start Game"}, targets, start_requested=True))

    def test_rotation_guard_never_edits_unconfirmed_or_other_slot(self):
        targets = {"rotation_slot": (2, 3), "time": 5}
        self.assertEqual(parse_rotation_slot("2 of 3"), (2, 3))
        self.assertEqual(parse_rotation_slot("2/3"), (2, 3))
        for invalid in ("0 of 1", "4 of 3", "slot 1", "1 of 1 or 2"):
            self.assertIsNone(parse_rotation_slot(invalid))
        self.assertEqual(next_action(self.state, targets), "wait")
        self.assertEqual(next_action({**self.state, "rotation_slot": (1, 3)}, targets), "rotation-slot-mismatch")
        self.assertEqual(next_action({**self.state, "rotation_slot": (2, 3)}, targets), "down")

    def test_verify_split_policy_after_options_and_never_launch(self):
        targets = {"time": 30, "split_policy": "same-team"}
        start = {"tab": "Start Game", "split_flags": (True, True)}
        self.assertEqual(next_action(start, targets), "wait")
        self.assertEqual(next_action(self.state, targets), "verify-options")
        self.assertEqual(next_action(self.state, targets, options_verified=True), "close")
        self.assertEqual(next_action({**self.state, "editing": False}, targets, options_verified=True), "right")
        self.assertEqual(next_action(start, targets, options_verified=True), "ready")
        self.assertEqual(next_action({**start, "split_flags": (True, False)}, targets, options_verified=True),
                         "split-policy-mismatch")
        self.assertEqual(next_action({**start, "split_flags": None}, targets, options_verified=True), "wait")
        self.assertEqual(next_action({**start, "split_flags": (False, True)},
                                     {"split_policy": "disabled"}, options_verified=True), "ready")

    def test_read_split_flags_needs_labeled_unambiguous_boxes(self):
        from PIL import Image

        def reader(labels):
            return lambda *args, **kwargs: SimpleNamespace(txts=(next(labels),), scores=(0.98,))

        image = Image.new("RGB", (1296, 759))
        image.paste((255, 255, 255), (497, 479, 500, 489))
        labels = ("Allow Split Screen:", "Split Same Team:")
        self.assertEqual(read_split_flags(image, reader(iter(labels))), (True, False))
        image.paste((255, 255, 255), (497, 508, 500, 518))
        self.assertEqual(read_split_flags(image, reader(iter(labels))), (True, True))
        self.assertIsNone(read_split_flags(image, reader(iter(("Wrong label", "Split Same Team")))))
        image.paste((0, 0, 0), (498, 508, 500, 518))
        self.assertIsNone(read_split_flags(image, reader(iter(labels))))

    def test_measures_scaled_picture_without_using_a_legacy_guess(self):
        from PIL import Image

        image = Image.new('RGB', (2000, 1150))
        image.paste((240, 240, 240), (0, 0, 2000, 28))
        rect = (58, 50, 1942, 1109)
        image.paste((65, 80, 90), rect)
        self.assertEqual(measure_menu_viewport(image).rect, rect)
        image.paste((0, 0, 0), rect)
        self.assertIsNone(measure_menu_viewport(image))

    def test_recent_pair_reuses_buffered_post_action_frames_and_rejects_stale(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            name_pattern = re.compile(r"run-22-t(\d+)\.png$")
            base = 1_800_000_000_000_000_000

            def add(name, elapsed):
                path = root / name
                path.touch()
                stamp = base + elapsed * 1_000_000_000
                os.utime(path, ns=(stamp, stamp))
                return path, stamp

            def pair(after=0, now=6):
                return recent_pair(root, 22, name_pattern, after_ns=base + after * 1_000_000_000,
                                   now_ns=base + now * 1_000_000_000)

            add("run-22-t012.png", 1)
            one = add("run-22-t014.png", 2)
            two = add("run-22-t016.png", 4)
            add("run-23-t100.png", 5)
            self.assertEqual(pair(), (one, two))
            self.assertEqual(pair(after=2), ())
            self.assertEqual(pair(now=11), ())
            add("run-22-t018.png", 8)
            self.assertEqual(pair(), ())
            add("run-22-t18.png", 8)
            self.assertEqual(pair(now=9), ())

    def test_driver_uses_buffered_confirmation_when_mailbox_clears(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            pad = root / 'pad.txt'
            pad.write_bytes(b'previous command')
            base = 1_800_000_000_000_000_000
            tick = 0

            def add_pair(start):
                for i, elapsed in enumerate((start, start + 1), start=1):
                    path = root / f'run-22-t{elapsed:03}.png'
                    path.touch()
                    stamp = base + tick * 1_000_000_000 - (3 - i) * 1000
                    os.utime(path, ns=(stamp, stamp))

            def sleep(delay):
                nonlocal tick
                tick += 1
                if tick == 1:
                    add_pair(10)
                elif tick == 2:
                    pad.write_bytes(b'')
                elif tick == 3:
                    self.assertEqual(pad.read_text(encoding='ascii'), '0x0080 4')
                    pad.write_bytes(b'')
                    add_pair(20)

            def inspect_image(path, reader, targets):
                return {**self.state, 'row': 'time',
                        'capture_viewport': {'frame_size': (1296, 759), 'rect': (40, 49, 1256, 733),
                                             'source': 'measured'},
                        'time_limit_minutes': 5 if path.stem.endswith(('020', '021')) else 10}

            with (patch.dict(sys.modules, {'rapidocr': SimpleNamespace(RapidOCR=lambda **kw: None)}),
                  patch.object(driver.time, 'monotonic', side_effect=lambda: tick),
                  patch.object(driver.time, 'time_ns', side_effect=lambda: base + tick * 1_000_000_000),
                  patch.object(driver.time, 'sleep', side_effect=sleep),
                  patch.object(driver, 'inspect_setup', side_effect=inspect_image),
                  redirect_stdout(StringIO()) as log):
                driver.drive(root, 22, pad, {'time': 5}, timeout=5)
            self.assertEqual(tick, 3)
            self.assertIn('run-22-t021.png', log.getvalue())

    def test_driver_rejects_pair_superseded_during_ocr_before_input_or_ready(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            pad = root / 'pad.txt'
            pad.touch()
            frames = tuple(root / f'run-22-t{t}.png' for t in ('010', '012'))
            for frame in frames:
                frame.touch()
            pair = tuple((frame, frame.stat().st_mtime_ns) for frame in frames)
            for desired in (5, 30):
                state = {**self.state, 'capture_viewport': {'frame_size': (1296, 759),
                         'rect': (40, 49, 1256, 733), 'source': 'measured'}}
                with (self.subTest(desired=desired),
                      patch.dict(sys.modules, {'rapidocr': SimpleNamespace(RapidOCR=lambda **kw: None)}),
                      patch.object(driver.time, 'monotonic', side_effect=(0, 0, 5)),
                      patch.object(driver, 'recent_pair', side_effect=(pair, ())),
                      patch.object(driver, 'inspect_setup', return_value=state),
                      redirect_stdout(StringIO()) as output,
                      self.assertRaises(TimeoutError)):
                    driver.drive(root, 22, pad, {'time': desired}, timeout=5)
                self.assertEqual(output.getvalue(), '')
                self.assertEqual(pad.read_bytes(), b'')
