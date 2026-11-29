"""Offline RGB checkpoint and render manifest regression tests."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from .render_evidence import compare_images, read_capture, read_diagnostics, trace_target


class RenderEvidenceTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def manifest(self, text):
        (self.folder / "manifest.txt").write_text(text, encoding="utf-8")
        return read_capture(self.folder)

    def bmp(self, index, color, *, offset=0x00120000, size=(3, 2)):
        path = self.folder / f"op{index:03d}_rt_{offset:08X}.bmp"
        Image.new("RGB", size, color).save(path)
        return path

    def test_sparse_history_names_candidates_and_keeps_first_snapshot_as_baseline(self):
        self.bmp(0, (37, 96, 112))
        self.bmp(2, (0, 0, 0), offset=0x200000)
        self.bmp(4, (37, 96, 136))
        capture = self.manifest(
            "frame_count=28 draws=5 backbuffer=3x2\n"
            "offrt[2] off=0x00120000 3x2 dxgi=28\n"
            "capture: ops=pass full=1  note: fixture\n"
            "op000 CLEAR rt=0x00120000 mrt=0x0/0x0/0x0 mask=0xF0\n"
            "target after this op: op000_rt_00120000.bmp (3x2)\n"
            "op001 DRAW rt=0x00120000 mrt=0x0/0x0/0x0 fp=0x00602A01 cmask=F\n"
            "op002 DRAW rt=0x00200000 cmask=F\n"
            "target after this op: op002_rt_00200000.bmp (3x2)\n"
            "op003 CLEAR rt=0x00120000 mask=0x3\n"
            "op004 DRAW rt=0x00200000 mrt=0x120000/0x0/0x0 vp=0,0,3x2 fp=0x00602B01 fph=0x516EF027 n=3 cmask=F\n"
            "vp: start slot 2, 5 instrs, hash 0x14689203, vs cache slot 7\n"
            "fp_constants[4] = (0.125, -0.25, 1.5, 0.75)\n"
            "t00 off=0xC043B000 raw=0x0043B000 fmt=0x85 swizzled RGBA sample 4x4\n"
            "    bound: uploaded guest texture (slot 12)\n"
            "target after this op: op004_rt_00120000.bmp (3x2)\n"
        )
        result = trace_target(capture, 0x120000, (1, 1, 2, 2))
        self.assertEqual(capture.metadata, dict(frame_count=28, draws=5, backbuffer="3x2", ops="pass", full=1))
        self.assertEqual(result["baseline"]["mean_rgb"], [37, 96, 112])
        change = result["first_observed_change"]
        self.assertEqual((change["before_op"], change["after_op"]), (0, 4))
        self.assertEqual(change["candidate_target_writers"], [1, 4])
        self.assertEqual(change["before_rgb"], [37, 96, 112])
        self.assertEqual(change["after_rgb"], [37, 96, 136])
        self.assertEqual(change["changed_bounds"], (1, 1, 2, 2))
        self.assertEqual(change["attribution"], "observed_interval")
        op = change["ending_op"]
        self.assertEqual(op["guest_fragment_hash"], "0x516EF027")
        self.assertEqual(op["guest_vertex_hash"], "0x14689203")
        self.assertEqual(op["state"]["fragment_constants"][4], "0.125, -0.25, 1.5, 0.75")
        self.assertEqual(op["texture_bindings"][0]["host_binding"], "uploaded guest texture (slot 12)")

    def test_adjacent_snapshots_report_full_delta_and_malformed_bounds_fail(self):
        self.bmp(0, (10, 20, 30))
        self.bmp(1, (10, 20, 31))
        capture = self.manifest(
            "op000 DRAW rt=0x00120000 cmask=F\n"
            "target after this op: op000_rt_00120000.bmp (3x2)\n"
            "op001 DRAW rt=0x00120000 cmask=F\n"
            "target after this op: op001_rt_00120000.bmp (3x2)\n"
        )
        change = trace_target(capture, 0x120000, threshold=0)["first_observed_change"]
        self.assertEqual(change["attribution"], "adjacent_recorded_ops")
        self.assertEqual(change["changed_pixels"], 6)
        self.assertIsNone(trace_target(capture, 0x120000, threshold=1)["first_observed_change"])
        with self.assertRaisesRegex(ValueError, "outside"):
            trace_target(capture, 0x120000, (-1, 0, 1, 1))

    def test_missing_and_resized_snapshots_do_not_create_evidence(self):
        self.bmp(0, (10, 20, 30))
        self.bmp(2, (40, 50, 60), size=(4, 2))
        capture = self.manifest(
            "op000 DRAW rt=0x00120000\n"
            "target after this op: op000_rt_00120000.bmp (3x2)\n"
            "op001 DRAW rt=0x00120000\n"
            "target after this op: op001_rt_00120000.bmp (3x2)\n"
            "op002 DRAW rt=0x00120000\n"
            "target after this op: op002_rt_00120000.bmp (4x2)\n"
        )
        result = trace_target(capture, 0x120000)
        self.assertEqual(result["status"], "unmeasured")
        self.assertEqual(result["sample_breaks"][0]["reason"], "size_changed")
        self.assertEqual(result["missing_snapshots"], ["op001_rt_00120000.bmp"])
        self.assertIsNone(result["first_observed_change"])

    def test_mismatched_snapshot_operation_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "does not match operation"):
            self.manifest("op000 DRAW rt=0x00120000\n"
                          "target after this op: op001_rt_00120000.bmp (3x2)\n")

    def test_comparison_uses_explicit_screen_rectangles_without_camera_attribution(self):
        a = self.bmp(0, (250, 250, 100))
        b = self.bmp(1, (35, 40, 25))
        result = compare_images(a, b, (0, 0, 2, 2), (1, 0, 3, 2))
        self.assertFalse(result["matched_camera_established"])
        self.assertEqual(result["screen_coordinate_delta"]["changed_fraction"], 1)
        result = compare_images(a, b, (0, 0, 3, 2), (1, 0, 3, 2))
        self.assertIsNone(result["screen_coordinate_delta"])

    def test_diagnostics_separate_cumulative_counts_and_explicit_errors(self):
        log = self.folder / "run.log"
        log.write_text(
            "[D3D12 drops] flips=1 upload_empty=5 vp_fallback_ps=2\n"
            "[D3D12 drops] flips=2 upload_empty=9 vp_fallback_ps=3\n"
            "[RTDROP] #1: target 0x00120000 gets no slot\n"
            "[D3D12] PSO TRIANGLE creation failed (0x80070057)\n"
            "D3D12 ERROR: CreateGraphicsPipelineState invalid format\n"
            "[RTINIT] fixture slot 9 off 0x0043B000 4x4\n"
            "[D3D12-IQ][sev=1 id=1873] fixture pipeline format mismatch\n"
            "[D3D12-IQ][sev=2 id=1914] fixture warning\n"
            "[fixture] Present failed after device removal (0x887A0007)\n"
            "SCREAM: cellFsOpen failed for a sound asset\n",
            encoding="utf-8",
        )
        result = read_diagnostics(log)
        self.assertEqual(result["drop_summary_rows"], 2)
        self.assertEqual(result["cumulative_counters_max"], {"upload_empty": 9, "vp_fallback_ps": 3})
        self.assertEqual(result["observed_line_counts"], dict(drop_sample=1, pso_error=2, debug_layer_error=2,
                                                              device_removed=1, present_error=1))
        self.assertEqual(result["severe_info_queue_ids"], {"1873": 1})
        self.assertEqual(result["rt_initialization_rows"][0]["line"], 6)

    def test_sparse_split_capture_can_have_no_observed_change(self):
        for index in (2, 4, 9, 15):
            self.bmp(index, (55, 72, 98), size=(6, 4))
        capture = self.manifest(
            "frame_count=49 draws=5 backbuffer=6x4\n"
            "capture: ops=pass full=1  note: synthetic split views\n"
            "op002 DRAW rt=0x00120000 vp=0,0,3x4 cmask=F\n"
            "target after this op: op002_rt_00120000.bmp (6x4)\n"
            "op004 DRAW rt=0x00120000 vp=3,0,3x4 cmask=F\n"
            "target after this op: op004_rt_00120000.bmp (6x4)\n"
            "op006 DRAW rt=0x00120000 vp=3,0,3x4 cmask=F\n"
            "t00 off=0xC043B000 raw=0x0043B000 fmt=0x85 4x4 sample\n"
            "    bound: depth conversion of test surface slot 5\n"
            "op009 DRAW rt=0x00120000 vp=0,0,3x4 cmask=F\n"
            "target after this op: op009_rt_00120000.bmp (6x4)\n"
            "op015 DRAW rt=0x00120000 vp=3,0,3x4 cmask=F\n"
            "target after this op: op015_rt_00120000.bmp (6x4)\n"
        )
        self.assertEqual(capture.metadata["ops"], "pass")
        self.assertEqual(capture.op(2)["viewport"], "0,0,3x4")
        self.assertEqual(capture.op(6)["viewport"], "3,0,3x4")
        self.assertIn("depth conversion", capture.op(6)["texture_bindings"][0]["host_binding"])
        report = trace_target(capture, 0x00120000, (3, 0, 6, 4))
        self.assertEqual(report["sample_count"], 4)
        self.assertEqual(report["baseline"]["op"], 2)
        self.assertIsNone(report["first_observed_change"])

    def test_color_and_depth_bindings_with_partial_sparse_scene_change(self):
        self.bmp(3, (18, 37, 61))
        pixels = Image.new("RGB", (3, 2), (18, 37, 61))
        pixels.putpixel((0, 0), (41, 37, 61))
        pixels.putpixel((1, 1), (18, 71, 61))
        pixels.save(self.folder / "op014_rt_00120000.bmp")
        capture = self.manifest(
            "frame_count=63 draws=3 backbuffer=3x2\n"
            "op003 DRAW rt=0x00120000 vp=0,0,3x2 cmask=F\n"
            "target after this op: op003_rt_00120000.bmp (3x2)\n"
            "op008 DRAW rt=0x00120000 vp=0,0,3x2 fph=0x69C08211 cmask=F\n"
            "t00 off=0xC043B000 raw=0x0043B000 fmt=0x85 4x4 sampled color\n"
            "    bound: uploaded guest texture (slot 9)\n"
            "t01 off=0xC0457000 raw=0x00457000 fmt=0xA5 3x2 sampled depth conversion\n"
            "    bound: depth conversion of test surface slot 6\n"
            "op014 DRAW rt=0x00120000 vp=0,0,3x2 cmask=F\n"
            "target after this op: op014_rt_00120000.bmp (3x2)\n"
        )
        op = capture.op(8)
        self.assertEqual(op["guest_fragment_hash"], "0x69C08211")
        self.assertEqual(op["texture_bindings"][0]["guest_address"], "0xC043B000")
        self.assertIn("depth conversion", op["texture_bindings"][1]["host_binding"])
        change = trace_target(capture, 0x00120000, (0, 0, 3, 2))["first_observed_change"]
        self.assertEqual((change["before_op"], change["after_op"]), (3, 14))
        self.assertEqual(change["attribution"], "observed_interval")
        self.assertEqual(change["changed_pixels"], 2)
        self.assertEqual(change["changed_fraction"], 0.333333)

    def test_repeated_severe_rtv_mismatch_is_counted_by_id(self):
        path = self.folder / "severe.log"
        path.write_text(
            "[D3D12-IQ][sev=1 id=1937] synthetic RTV mismatch\n" * 4
            + "[D3D12-IQ][sev=2 id=1937] synthetic warning\n"
            + "[D3D12] PSO creation failed for fixture\n", encoding="utf-8",
        )
        report = read_diagnostics(path)
        self.assertEqual(report["severe_info_queue_ids"], {"1937": 4})
        self.assertEqual(report["observed_line_counts"]["pso_error"], 1)


if __name__ == "__main__":
    unittest.main()
