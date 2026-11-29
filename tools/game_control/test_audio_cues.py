"""Public synthetic fixtures for the static audio cue query. No game assets needed."""

import csv
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest

from tools.game_control import audio_cues


class AudioCueTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.receipt = self.root / "cues.tsv"
        with self.receipt.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=(
                "function", "function_name", "c_line", "cue", "elf_string",
                "disc_index", "update_0150_index"), delimiter="\t")
            writer.writeheader()
            writer.writerows([
                {"function": "0x00000010", "function_name": "Fire", "c_line": "5", "cue": "SHOT",
                 "elf_string": "0x100", "disc_index": "2", "update_0150_index": "8"},
                {"function": "0x00000010", "function_name": "Fire", "c_line": "9", "cue": "RELOAD",
                 "elf_string": "0x110", "disc_index": "", "update_0150_index": "9"},
                {"function": "0x00000020", "function_name": "Turret", "c_line": "3", "cue": "SHOT",
                 "elf_string": "0x120", "disc_index": "3", "update_0150_index": "10"},
            ])

    def test_cue_to_callers_exact_and_source_row(self):
        result = audio_cues.query("cue", "SHOT", root=self.root, data_path=self.receipt)
        self.assertEqual(result["match_count"], 2)
        self.assertEqual([m["caller"] for m in result["matches"]], ["0x00000010", "0x00000020"])
        self.assertEqual([m["receipt_row"]["line"] for m in result["matches"]], [2, 4])
        self.assertEqual(result["matches"][0]["disc"], {"present": True, "index": 2})
        self.assertEqual(audio_cues.query("cue", "shot", data_path=self.receipt)["match_count"], 0)

    def test_caller_to_cues_and_update_only(self):
        result = audio_cues.query("caller", "0x10", root=self.root, data_path=self.receipt)
        self.assertEqual([m["cue"] for m in result["matches"]], ["SHOT", "RELOAD"])
        self.assertEqual(result["matches"][1]["disc"], {"present": False, "index": None})
        self.assertEqual(result["matches"][1]["update_0150"], {"present": True, "index": 9})
        self.assertIsNone(result["matches"][0]["guest_source"]["path"])

    def test_missing_receipt_and_partial_columns(self):
        missing = audio_cues.query("cue", "SHOT", data_path=self.root / "absent.tsv")
        self.assertEqual((missing["receipt"]["status"], missing["match_count"]), ("missing", 0))
        partial = self.root / "partial.tsv"
        partial.write_text("function\tcue\n0x00000010\tSHOT\n", encoding="utf-8")
        match = audio_cues.query("cue", "SHOT", data_path=partial)["matches"][0]
        self.assertEqual(match["disc"], {"present": None, "index": None})
        self.assertIsNone(match["guest_source"]["line"])

    def test_cli_json_and_bad_address(self):
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(audio_cues.main(["caller", "00000010", "--data", str(self.receipt)]), 0)
        self.assertEqual(json.loads(output.getvalue())["match_count"], 2)
        with self.assertRaises(ValueError):
            audio_cues.query("caller", "0xNOTHEX", data_path=self.receipt)


if __name__ == "__main__":
    unittest.main()
