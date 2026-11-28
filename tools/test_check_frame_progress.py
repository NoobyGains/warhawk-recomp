"""Synthetic regression for the screenshot progress analyzer."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image


TOOL = Path(__file__).with_name("check_frame_progress.py")


class FrameProgressTest(unittest.TestCase):
    def test_frozen_black_right_half_with_changing_left_and_title(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            for index, seconds in enumerate((0, 5, 10, 15)):
                image = Image.new("RGB", (200, 100), "black")
                image.paste((100 + index * 20, 60, 20), (6, 7, 100, 95))
                image.paste((index * 30, 0, 0), (0, 0, 200, 7))
                image.save(folder / f"run-test-t{seconds:03d}.png")

            result = subprocess.run(
                [sys.executable, "-I", str(TOOL), "--glob",
                 str(folder / "run-test-t*.png"), "--min-freeze-seconds", "10"],
                check=True, capture_output=True, text=True,
            )
            report = json.loads(result.stdout)
            self.assertEqual(1, report["schema_version"])
            self.assertEqual(4, report["summary"]["sample_count"])
            self.assertEqual([], report["summary"]["scene_freeze_intervals"]["left"])
            self.assertEqual([], report["summary"]["scene_freeze_intervals"]["full"])
            self.assertEqual([], report["summary"]["exact_content_freeze_intervals"])
            self.assertEqual(15, report["summary"]["scene_freeze_intervals"]["right"][0]["duration_seconds"])
            self.assertEqual(4, report["summary"]["black_like_samples"]["right"])
            self.assertEqual(4, report["summary"]["dark_dominant_samples"]["right"])
            self.assertGreater(report["frames"][1]["regions"]["left"]["changed_fraction_since_previous"], 0.1)
            self.assertEqual(0, report["frames"][1]["regions"]["right"]["changed_fraction_since_previous"])

    def test_reference_keyframe_names(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            for index, seconds in enumerate((206, 208, 210)):
                Image.new("RGB", (200, 100), (60 + index * 20, 80, 100)).save(
                    folder / f"t{seconds:04d}k.png")
            result = subprocess.run(
                [sys.executable, "-I", str(TOOL), "--glob", str(folder / "t*k.png"),
                 "--start-seconds", "206"],
                check=True, capture_output=True, text=True,
            )
            report = json.loads(result.stdout)
            self.assertEqual([206, 208, 210], [frame["seconds"] for frame in report["frames"]])


if __name__ == "__main__":
    unittest.main()
