import json
from pathlib import Path
import tempfile
import unittest

from tools.game_control.graphics_settings import _inventory, compare, list_settings, scan, show


class GraphicsSettingsTests(unittest.TestCase):
    def test_literal_wrapped_macro_and_relevant_hidden_readers(self):
        rows, gaps = _inventory({
            "toolkit/libs/video/env.h": '#define SURFACES_ENV "PS3RECOMP_HOST_SURFACES"\n',
            "toolkit/libs/video/rsx_metal_backend.m":
                'int init(void) {\n getenv(SURFACES_ENV);\n upscale_env("off");\n}\n',
            "toolkit/libs/video/rsx_d3d12_backend.c":
                '/* getenv("RSX_COMMENT") */\nstatic void pipe_init(void) {\n'
                ' env_on("HIDDEN");\n int x = cap_when_env_u32(getenv("RSX_MAX"), 4, 1, 1000);\n'
                ' getenv(dynamic_name);\n}\n',
            "toolkit/libs/video/rsx_draw_engine.c": 'eng_parse_hash_list("RSX_ENGINE_SKIP_FP", hashes);\n',
            "toolkit/libs/input/pad.c": 'getenv("PAD_FILE");\n',
        })
        self.assertEqual(list(rows), ["HIDDEN", "PS3RECOMP_HOST_SURFACES", "RSX_ENGINE_SKIP_FP", "RSX_MAX"])
        self.assertEqual(rows["HIDDEN"]["references"][0]["symbol"], "pipe_init")
        self.assertEqual(rows["RSX_MAX"]["parser_hints"][0]["computed_on_unset"], "4")
        self.assertEqual(rows["PS3RECOMP_HOST_SURFACES"]["references"][0]["backend"], "metal")
        self.assertEqual([gap["value"] for gap in gaps], ["dynamic_name"])

    def test_distinguishes_values_writers_test_only_and_templates(self):
        rows, _ = _inventory({
            "project/config.toml": "[graphics]\nwidth = 0\n[audio]\nrate = 0\n",
            "launcher/play.cmd": 'rem set "RSX_DISABLED=0"\nset "D3D12_ASYNC_SHADERS=2"\n',
            "launcher/play.ps1": "  PS3_WINDOW_DPI = '0'\n",
            "toolkit/libs/video/rsx_d3d12_backend.c":
                'const char* e = getenv("VTX_WILD"); on = (e && e[0] == \'0\') ? 0 : 1;\n',
            "toolkit/libs/video/tests/test_window.c":
                'unsetenv("PS3_WINDOW_DPI"); setenv("PS3_WINDOW_DPI", "1", 1); getenv("PS3_WINDOW_DPI");\n',
            "lifted/set_window.cpp": 'setenv("D3D12_VSYNC", "0", 1); _putenv("VTX_WILD=0");\n',
        })
        self.assertNotIn("graphics.rate", rows)
        self.assertNotIn("RSX_DISABLED", rows)
        self.assertEqual(rows["graphics.width"]["references"][0]["kind"], "template-config")
        self.assertEqual(rows["D3D12_ASYNC_SHADERS"]["references"][0]["value"], "2")
        self.assertEqual(rows["VTX_WILD"]["parser_hints"][0]["computed_on_unset"], "1")
        self.assertEqual(rows["D3D12_VSYNC"]["references"][0]["kind"], "runtime-writer")
        self.assertEqual({ref["kind"] for ref in rows["PS3_WINDOW_DPI"]["references"]},
                         {"launcher-assignment", "test-reader", "test-writer"})
        self.assertEqual([ref["reader"] for ref in rows["PS3_WINDOW_DPI"]["references"] if ref["kind"] == "test-writer"],
                         ["setenv", "unsetenv"])

    def test_scan_compare_and_profiles(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            for label, body in (
                ("6", 'getenv("D3D12_VSYNC");\n'),
                ("9", '\ngetenv("D3D12_VSYNC");\ngetenv("RSX_DEPTH_LIVE_COPY");\n'),
            ):
                folder = root / label
                folder.mkdir()
                (folder / "render.c").write_text(body)
                (root / f"{label}.meta.txt").write_text(f"env: D3D12_VSYNC={label}; PAD_FILE=private\n")
            sidecar = root / "sources.json"
            sidecar.write_text(json.dumps({
                "format": 1,
                "candidates": {label: {
                    "sources": {"test-source": {"root": label, "patterns": ["*.c"]}},
                    "profiles": {"recorded": f"{label}.meta.txt"},
                } for label in ("6", "9")},
                "annotations": {"menu.video.example": {"engine_default": None}},
            }))
            before = scan(sidecar, "6")
            after = scan(sidecar, "9")
            self.assertEqual(before, scan(sidecar, "6"))
            self.assertEqual(list_settings(before), ["D3D12_VSYNC", "menu.video.example"])
            self.assertEqual(show(before, "D3D12_VSYNC")["recorded_overrides"][0]["value"], "6")
            self.assertEqual(compare(before, after)["added"], ["RSX_DEPTH_LIVE_COPY"])
            self.assertEqual(compare(before, after)["changed"], [])
            self.assertEqual(compare(before, after)["recorded_overrides_changed"], ["D3D12_VSYNC"])
            self.assertNotIn("PAD_FILE", after["settings"])


if __name__ == "__main__":
    unittest.main()
