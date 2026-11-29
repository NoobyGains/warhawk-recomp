import tempfile
import unittest
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from tools.game_control import render_pipeline


# Invented stage rules and input records for exercising the parser without any saved capture.
SYNTHETIC_SIGNATURES = {
    "water": {"rt": ("0x01100000",), "fp": ("0x00608101",)},
    "clouds": {"fph": ("0x711F4301",), "t0": ("0x01120000",), "t1": ("0x01140000",)},
    "exposure_analysis": {"rt": ("0x01160000", "0x01180000"), "fp": ("0x00608001",), "t0": ("0x01100000",)},
    "exposure_resolve": {"rt": ("0x011A0000",), "fp": ("0x00608201",)},
    "display_correction": {"rt": ("0x00000000",), "fp": ("0x00608301",), "t0": ("0x011C0000",)},
    "scene_copy": {"rt": ("0x01200000",), "fp": ("0x00608001",), "t0": ("0x01100000",), "fph": ("0x711F4302",)},
    "world_flares": {"rt": ("0x01100000",), "fp": ("0x00608401",)},
    "light_shaft_zoom": {"rt": ("0x01220000",), "fp": ("0x00608501",), "t0": ("0x01240000",)},
    "light_shafts_flares": {"rt": ("0x011A0000",), "fp": ("0x00608601", "0x00608701"), "t1": ("0x01260000",)},
    "light_shaft_downsample": {"rt": ("0x01240000",), "fp": ("0x00608801",), "t1": ("0x01100000",)},
    "flare_visibility": {"rt": ("0x01260000",), "fp": ("0x00608901",), "t0": ("0x01100000",)},
}

SPLIT_MANIFEST = """frame_count=73 draws=8 backbuffer=42x30
op002 DRAW rt=0x01100000 vp=2,3,18x24 fp=0x00608101 zeta=0x01140000
op004 DRAW rt=0x01100000 vp=22,3,18x24 fp=0x00608A01 t0=0x01120000 t1=0x01140000 zeta=0x01140000 fph=0x711F4301
op007 DRAW rt=0x01160000 vp=0,0,8x8 fp=0x00608001 t0=0x01100000
op009 DRAW rt=0x01180000 vp=0,0,8x8 fp=0x00608001 t0=0x01100000
op013 DRAW rt=0x011A0000 vp=0,0,42x30 fp=0x00608201 t0=0x01100000
    scissor: guest x=2 y=3 w=18 h=24, surface clip 42x30
op014 DRAW rt=0x011A0000 vp=0,0,42x30 fp=0x00608201 t0=0x01100000
    scissor: guest x=22 y=3 w=18 h=24, surface clip 42x30
op018 DRAW rt=0x00000000 vp=0,0,42x30 fp=0x00608301 t0=0x011C0000
op021 DRAW rt=0x00000000 vp=0,0,42x30 fp=0x00608B01
"""


class RenderPipelineTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def pipeline(self, term=None, **options):
        return render_pipeline.pipeline(
            term, root=self.root, backend_root=self.root / "backend", capture_root=self.root / "captures", **options,
        )

    def inspect_fixture(self, text, **options):
        path = self.root / "manifest.txt"
        path.write_bytes(text.encode("utf-8"))
        stages = []
        for stage in render_pipeline.STAGES:
            checks = SYNTHETIC_SIGNATURES.get(stage.id, {})
            if checks:
                self.assertEqual(set(checks), {field for field, _ in stage.checks})
            stages.append(replace(stage, checks=tuple(checks.items())))
        with patch.object(render_pipeline, "STAGES", stages):
            return render_pipeline.inspect_capture(path, **options)

    def test_stage_selection_in_both_directions(self):
        display = self.pipeline("display_correction")["stages"][0]
        self.assertEqual(self.pipeline(display["guest"][-1]["pc"])["stages"][0]["id"], "display_correction")
        cloud_signature = self.pipeline("clouds")["stages"][0]["capture_signature"]
        self.assertEqual(self.pipeline(cloud_signature["fph"][0])["stages"][0]["id"], "clouds")
        self.assertEqual(self.pipeline("Dynamic Gamma")["stages"][0]["id"], "exposure_resolve")
        self.assertIn("exposure_analysis", {row["stage"] for row in self.pipeline("exposure_resolve")["stages"][0]["depends_on"]})

    def test_catalogue_has_only_valid_forward_dependencies(self):
        result = self.pipeline()
        seen = set()
        for stage in result["stages"]:
            self.assertNotIn(stage["id"], seen)
            self.assertTrue({dependency["stage"] for dependency in stage["depends_on"]} <= seen)
            seen.add(stage["id"])
        self.assertIn("present", seen)
        active, = [row["id"] for row in result["backends"] if row["active_in_saved_runs"]]
        self.assertEqual(active, "d3d12")

    def test_read_only_capture_preserves_per_view_scissors_and_limits(self):
        result = self.inspect_fixture(SPLIT_MANIFEST, sample_limit=1)
        self.assertEqual(result["frame"], 73)
        self.assertEqual(result["parsed_draw_lines"], 8)
        self.assertEqual(result["unclassified_draw_lines"], 1)
        self.assertEqual(result["sha256"], sha256(SPLIT_MANIFEST.encode("utf-8")).hexdigest())
        exposure = result["matches"]["exposure_resolve"]
        self.assertEqual(exposure["count"], 2)
        self.assertEqual(exposure["scissors"], [[2, 3, 18, 24], [22, 3, 18, 24]])
        self.assertEqual([row["op"] for row in exposure["samples"]], [13])

    def test_shared_scene_copy_and_material_consumer(self):
        copy, = self.pipeline("0x0014AA58")["stages"]
        self.assertEqual(copy["id"], "scene_copy")
        self.assertEqual(set(copy["capture_signature"]), {"rt", "fp", "t0", "fph"})
        self.assertTrue(copy["static_inventory_rows"][0]["refined_by_stage_evidence"])
        self.assertEqual(self.pipeline("unknown_scene_copy")["stages"][0]["id"], copy["id"])
        material, = self.pipeline("0x00BBDD84")["stages"]
        self.assertEqual(material["id"], "scene_copy_materials")
        self.assertEqual([item["stage"] for item in material["depends_on"]], [copy["id"]])
        self.assertEqual(material["capture_signature"], {})

    def test_raw_material_types_resolve_separately_from_decompiler_case_order(self):
        for query in ("0x35", "material binding 0x35", "0x00422B90", "0x00BBDD0C"):
            with self.subTest(query=query):
                primary, = self.pipeline(query)["stages"]
                self.assertEqual(primary["id"], "primary_texture_materials")
                self.assertIn("case 0x32", primary["condition"])
        for query in ("0x38", "material binding 0x38", "0x00422AC0", "decompiler case 0x35"):
            with self.subTest(query=query):
                scene_copy, = self.pipeline(query)["stages"]
                self.assertEqual(scene_copy["id"], "scene_copy_materials")
                self.assertIn("case 0x35", scene_copy["condition"])

    def test_light_and_scene_copy_signatures_reject_other_target_draws(self):
        result = self.inspect_fixture("""frame_count=86 draws=9 backbuffer=42x30
op003 DRAW rt=0x01200000 fp=0x00608001 t0=0x01100000 fph=0x711F4302
op006 DRAW rt=0x01100000 fp=0x00608401
op008 DRAW rt=0x01220000 fp=0x00608501 t0=0x01240000
op011 DRAW rt=0x011A0000 fp=0x00608601 t0=0x011E0000 t1=0x01260000
op013 DRAW rt=0x011A0000 fp=0x00608701 t0=0x01220000 t1=0x01260000
op016 DRAW rt=0x01240000 fp=0x00608801 t1=0x01100000
op019 DRAW rt=0x01260000 fp=0x00608901 t0=0x01100000
op022 DRAW rt=0x01260000 fp=0x00608001 t0=0x01100000 fph=0x711F4302
op027 DRAW rt=0x01200000 fp=0x00608001 t0=0x01100000 fph=0x711F4303
""")
        self.assertEqual(result["unclassified_draw_lines"], 2)
        self.assertEqual({key: [sample["op"] for sample in bucket["samples"]]
                          for key, bucket in result["matches"].items()},
                         {"scene_copy": [3], "world_flares": [6], "light_shaft_zoom": [8],
                          "light_shafts_flares": [11, 13], "light_shaft_downsample": [16],
                          "flare_visibility": [19]})
        self.assertEqual([stage["id"] for stage in self.pipeline("unknown_auxiliary")["stages"]],
                         ["light_shaft_zoom", "light_shaft_downsample", "flare_visibility"])

    def test_missing_artifacts_and_unknown_stage_are_reported(self):
        result = self.pipeline("untracked fx", include_samples=True)
        self.assertEqual(result["stages"], [])
        self.assertEqual(result["inventory_status"], "missing")
        self.assertEqual([row["status"] for row in result["captures"]], ["missing", "missing"])


if __name__ == "__main__":
    unittest.main()
