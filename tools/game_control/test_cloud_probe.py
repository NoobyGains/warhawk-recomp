import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from tools.game_control import cloud_probe


# Invented offsets and program hash exercise the cloud matcher without saved draw data.
SCENE = 0x01600000
ATLAS = 0x01620000
SCRATCH = 0x01640000
DEPTH = 0x01660000
FRAGMENT_HASH = 0x522A6183


def fixture(path, atlas_binding):
    path.mkdir()
    previous_snapshot = f"op004_rt_{SCENE:08X}.bmp"
    cloud_snapshot = f"op005_rt_{SCENE:08X}.bmp"
    (path / "manifest.txt").write_text(
        "frame_count=96 draws=3 backbuffer=2x2\n"
        f"op002 DRAW rt=0x{ATLAS:08X} cmask=F fph=0x522A6141\n"
        f"op004 DRAW rt=0x{SCENE:08X} cmask=F fph=0x522A6162\n"
        f"    target after this op: {previous_snapshot} (2x2)\n"
        f"op005 DRAW rt=0x{SCENE:08X} fph=0x{FRAGMENT_HASH:08X} t0=0x{ATLAS:08X} t1=0x{DEPTH:08X} zeta=0x{DEPTH:08X}\n"
        f"    t00 off=0x{0xC0000000 | ATLAS:08X} raw=0x{ATLAS:08X} fmt=0x85 4x4 color fixture\n"
        f"        bound: {atlas_binding}\n"
        f"    t01 off=0x{0xC0000000 | DEPTH:08X} raw=0x{DEPTH:08X} fmt=0xA5 2x2 depth fixture\n"
        "        bound: depth conversion of test surface slot 6\n"
        f"    target after this op: {cloud_snapshot} (2x2)\n",
        encoding="utf-8",
    )
    Image.new("RGB", (2, 2), (120, 140, 160)).save(path / previous_snapshot)
    Image.new("RGB", (2, 2), (80, 100, 120)).save(path / cloud_snapshot)


class CloudProbeTests(unittest.TestCase):
    def setUp(self):
        rules = patch.multiple(cloud_probe, CLOUD_FP=FRAGMENT_HASH, ATLAS=ATLAS, ATLAS_SCRATCH=SCRATCH, SCENE_DEPTH=DEPTH)
        rules.start()
        self.addCleanup(rules.stop)

    def test_alias_and_scene_depth_are_reported_independently(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "capture"
            fixture(folder, f"depth conversion of test surface slot 3 (off 0x{ATLAS:08X})")
            result = cloud_probe.inspect_clouds(folder, target=SCENE, rect=(0, 0, 2, 2))
        self.assertEqual(result["cloud_draw_count"], 1)
        self.assertEqual(result["atlas_producers"][0]["op"], 2)
        row, = result["samples"]
        self.assertEqual(row["atlas"]["path"], "depth_conversion")
        self.assertEqual(row["depth"]["path"], "depth_conversion")
        self.assertTrue(row["samples_bound_zeta"])
        self.assertEqual(row["pixels"]["attribution"], "adjacent_operations")
        self.assertEqual(row["pixels"]["channel_delta"]["changed_pixels"], 4)

    def test_pair_highlights_provenance_change_without_claiming_causation(self):
        with tempfile.TemporaryDirectory() as temp:
            left, right = Path(temp) / "left", Path(temp) / "right"
            fixture(left, f"host render target slot 4 (off 0x{ATLAS:08X} 4x4)")
            fixture(right, "uploaded guest texture (slot 8)")
            result = cloud_probe.compare_captures(left, right, target=SCENE)
        self.assertTrue(result["atlas_paths_differ"])
        self.assertFalse(result["depth_paths_differ"])
        self.assertFalse(result["matched_camera_established"])
        self.assertEqual(result["left"]["samples"][0]["pixels"]["status"], "not_requested")
        self.assertEqual(result["left"]["path_counts"]["atlas"], {"host_color_target": 1})

    def test_no_manifest_is_explicit(self):
        with tempfile.TemporaryDirectory() as temp:
            self.assertEqual(cloud_probe.inspect_clouds(Path(temp), target=SCENE)["status"], "missing_manifest")


if __name__ == "__main__":
    unittest.main()
