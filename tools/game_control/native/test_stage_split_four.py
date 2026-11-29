"""Synthetic and local transformation tests for the split observer stage."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import stage_split_four as stage


class SplitFourStageTest(unittest.TestCase):
    def test_expected_observer_and_ambiguous_anchor(self):
        source = (stage.SOURCE / "port_split_observer.cpp").read_text(encoding="utf8")
        result = stage.transform(source)
        self.assertIn('env_value("PORT_SPLIT_OBSERVER_PLAYERS")', result)
        self.assertIn("int observed_players = 2;", result)
        with self.assertRaises(ValueError):
            stage.transform(source + "\nunsigned every = 1;\n")

    def test_separate_output_and_tamper(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            base = root / "base"
            for name in ("toolkit/libs/video", "project", "lifted"):
                (base / name).mkdir(parents=True)
            (base / "toolkit/libs/video/cellGcmSys.c").write_text("synthetic")
            (base / "lifted/port_split_observer.cpp").write_bytes((stage.SOURCE / "port_split_observer.cpp").read_bytes())
            (base / "lifted/port_split_observer.h").write_bytes((stage.SOURCE / "port_split_observer.h").read_bytes())
            (base / "observer-inputs.json").write_text("{}")
            original = (base / "lifted/port_split_observer.cpp").read_bytes()
            with patch.object(stage, "verify_base"), patch.object(stage, "verify_toolkit"):
                output = root / "stage"
                stage.stage(base, output)
                self.assertEqual((base / "lifted/port_split_observer.cpp").read_bytes(), original)
                stage.verify(output)
                (output / "lifted/port_split_observer.cpp").write_text("tampered")
                with self.assertRaises(ValueError):
                    stage.verify(output)
                with self.assertRaises(ValueError):
                    stage.stage(base, base / "nested")


if __name__ == "__main__":
    unittest.main()
