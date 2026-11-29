"""Synthetic checks for the boarding overlay; no game inputs are needed."""
import tempfile
import hashlib
import unittest
from pathlib import Path
from unittest.mock import patch

import stage_boarding as boarding


def generated_function(address, lines):
    return f"void func_{address}(ppu_context* ctx) {{\n" + "\n".join(lines) + "\n}\n"


def spawn_source():
    return "".join(generated_function(pc, ["    PPU_MM_SNAP;"]) for pc in boarding.SPAWN)


def selector_source():
    lines = [f"    ctx->lr = 0x{pc}; func_{boarding.CALLEE}(ctx); synthetic_finish(ctx);"
             for pc in boarding.RETURNS]
    return generated_function(boarding.SELECTOR, lines)


class BoardingStageTest(unittest.TestCase):
    def test_hooks_each_required_site_once(self):
        result = boarding.inject(spawn_source(), "ppu_recomp_015.cpp")
        self.assertEqual(result.count("port_boarding_observer_respawn("), 3)
        result = boarding.inject(selector_source(), "ppu_recomp_030.cpp")
        self.assertEqual(result.count("port_boarding_observer_selection("), 2)
        for pc in boarding.RETURNS:
            self.assertLess(result.index(pc), result.index("port_boarding_observer_selection(", result.index(pc)))

    def test_missing_duplicate_and_already_instrumented_rejected(self):
        source = spawn_source()
        with self.assertRaises(ValueError):
            boarding.inject(source.replace(boarding.SPAWN[0], "00000000"), "ppu_recomp_015.cpp")
        with self.assertRaises(ValueError):
            boarding.inject(source + generated_function(boarding.SPAWN[0], ["    PPU_MM_SNAP;"]), "ppu_recomp_015.cpp")
        with self.assertRaises(ValueError):
            boarding.inject(boarding.inject(source, "ppu_recomp_015.cpp"), "ppu_recomp_015.cpp")
        with self.assertRaises(ValueError):
            boarding.inject(selector_source().replace(boarding.RETURNS[0], "00000000"), "ppu_recomp_030.cpp")

    def test_existing_or_nested_destination_rejected_before_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "input"
            base.mkdir()
            sentinel = base / "sentinel"
            sentinel.write_text("unchanged")
            with patch.object(boarding, "verify_base") as verify:
                for output in (base, base / "nested", base.parent):
                    with self.assertRaises(ValueError):
                        boarding.stage(base, output)
                verify.assert_not_called()
            self.assertEqual(sentinel.read_text(), "unchanged")

    def test_production_observer_transform_is_repeatable(self):
        source = (boarding.HERE / "port_split_observer.cpp").read_text(encoding="utf-8")
        transformed = boarding.observer_source(source)
        self.assertEqual(transformed, boarding.observer_source(source))
        self.assertIn('env_value("PORT_BOARDING_OBSERVER")', transformed)
        self.assertIn('every == 1', transformed)
        self.assertIn('#include "boarding_observer.inc"', transformed)
        with self.assertRaises(ValueError):
            boarding.observer_source(source.replace('bool port_split_observer_enabled = false;', ''))

    def test_stage_copies_inputs_and_detects_wrong_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = root / "base"
            for name in ("toolkit/libs/video", "project", "lifted"):
                (base / name).mkdir(parents=True)
            (base / boarding.base_stage.GCM_FILE).write_text("synthetic")
            (base / "observer-inputs.json").write_text("{}")
            sources = {"ppu_recomp_015.cpp": spawn_source(), "ppu_recomp_030.cpp": selector_source()}
            pins = {}
            for name, source in sources.items():
                data = source.encode()
                (base / "lifted" / name).write_bytes(data)
                pins[name] = hashlib.sha256(data).hexdigest()
            (base / "lifted/port_split_observer.cpp").write_bytes((boarding.HERE / "port_split_observer.cpp").read_bytes())
            with patch.object(boarding, "INPUTS", pins), patch.object(boarding, "verify_base"), patch.object(boarding, "verify"):
                output = root / "output"
                boarding.stage(base, output)
                self.assertTrue((output / boarding.MANIFEST).is_file())
                self.assertEqual((base / "lifted/ppu_recomp_015.cpp").read_text(), sources["ppu_recomp_015.cpp"])
                self.assertIn("port_boarding_observer_respawn", (output / "lifted/ppu_recomp_015.cpp").read_text())
                (base / "lifted/ppu_recomp_030.cpp").write_text("changed")
                with self.assertRaisesRegex(ValueError, "SHA-256"):
                    boarding.stage(base, root / "rejected")
                self.assertFalse((root / "rejected").exists())


if __name__ == "__main__":
    unittest.main()
