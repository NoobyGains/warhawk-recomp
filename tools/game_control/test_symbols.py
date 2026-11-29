import tempfile
import unittest
from pathlib import Path

from tools.game_control.symbols import query


TABLE = """address	end	row_kind	name	name_confidence	name_kind	c_identifier	subsystem	class_or_vtable	purpose	name_source
0x000EE760	0x000EF100	function	ExampleScoreRow	medium	real	ExampleScoreRow	fixture.score		Synthetic row for the curated scoring anchor.	Test fixture
0x000EE800	0x000EF100	fragment					fixture.score			continuation range of 0x000EE760
0x00681000	0x00681020	function	ScoreDemoAim	medium	real	ScoreDemoAim	fixture.aim		Ranks test points.	Test fixture
0x00682000	0x00682040	function	CommitDemoAim	medium	real	CommitDemoAim	fixture.aim	DemoAim	Stores a test point.	Test fixture
0x00683000	0x00683040	function	CheckDemoAim	low	mechanical	CheckDemoAim	fixture.aim		Checks a test state.	Test fixture
"""

CALLS = """caller	caller_name	callee	callee_name	kind	site	note
0x00683000	CheckDemoAim	0x00682000	CommitDemoAim	direct	0x00683018	fixture entry check
0x00682000	CommitDemoAim	0x00681000	ScoreDemoAim	direct	0x0068200C	fixture rank call
0x00682000	CommitDemoAim			indirect	0x00682028	fixture target unavailable
"""


class SymbolQueryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.data = self.root / "work" / "re" / "full-pass"
        self.decomp = self.data / "decomp"
        (self.decomp / "c").mkdir(parents=True)
        (self.data / "functions.tsv").write_text(TABLE, encoding="utf-8")
        (self.decomp / "calls.tsv").write_text(CALLS, encoding="utf-8")
        (self.decomp / "c" / "0x00682000.c").write_text("Fixture pseudocode marker.", encoding="utf-8")

    def test_exact_entry_and_bounded_call_graph(self):
        result = query("pc=0x00682000", root=self.root, include_calls=True, call_limit=1)
        row, = result["results"]
        self.assertEqual(row["address"], "0x00682000")
        self.assertEqual(row["match"], "entry")
        self.assertEqual(row["confidence"], "medium")
        self.assertEqual(row["class_or_vtable"], "DemoAim")
        self.assertTrue(row["pseudocode_path"].endswith("0x00682000.c"))
        self.assertNotIn("Fixture pseudocode marker.", str(result))
        self.assertEqual(row["callers"]["items"][0]["address"], "0x00683000")
        self.assertEqual(row["callees"]["items"][0]["address"], "0x00681000")
        self.assertTrue(row["callees"]["truncated"])
        self.assertEqual(row["callees"]["count"], 2)
        row, = query(0x00682000, root=self.root, include_calls=True)["results"]
        self.assertEqual(row["callees"]["items"][-1], {
            "address": None, "name": None, "site": "0x00682028", "kind": "indirect",
            "note": "fixture target unavailable",
        })

    def test_reviewed_decompilation_preserves_baseline_and_fallback(self):
        baseline = self.decomp / "c" / "0x00682000.c"
        reviewed = self.data.parent / "ghidra-projects" / "20261129" / "reviewed" / baseline.name
        reviewed.parent.mkdir(parents=True)
        reviewed.write_text("Repaired flow fixture.", encoding="utf-8")
        row, = query("0x00682000", root=self.root)["results"]
        self.assertEqual(row["pseudocode_path"], str(reviewed))
        self.assertEqual(row["baseline_pseudocode_path"], str(baseline))
        self.assertEqual(row["pseudocode_pass"], "verified_flow_correction")
        reviewed.unlink()
        row, = query("0x00682000", root=self.root)["results"]
        self.assertEqual(row["pseudocode_path"], str(baseline))
        self.assertEqual(row["pseudocode_pass"], "full_export")

    def test_inside_half_open_range_and_known_hook(self):
        row, = query("0x000EF0D4", root=self.root)["results"]
        self.assertEqual(row["address"], "0x000EE760")
        self.assertEqual(row["match"], "recorded_range")
        self.assertIn("combat.kill", row["capability_ids"])
        self.assertEqual(row["anchors"][0]["site"], "0x000EF0D4")
        self.assertFalse(query("0x000EF100", root=self.root)["results"])
        row, = query("0x00683000", root=self.root)["results"]
        self.assertEqual(row["confidence"], "low")
        self.assertEqual(row["name_kind"], "mechanical")

    def test_fragment_is_reported_with_verified_owner(self):
        row, = query("0x000EE800", root=self.root)["results"]
        self.assertEqual(row["address"], "0x000EE760")
        self.assertEqual(row["match"], "fragment_entry")
        self.assertEqual(row["fragment_address"], "0x000EE800")

    def test_name_words_and_capability_alias(self):
        result = query("demo aim", root=self.root, limit=1)
        self.assertTrue(result["truncated"])
        self.assertEqual(result["match_count"], 3)
        row, = query("CommitDemoAim", root=self.root)["results"]
        self.assertEqual(row["address"], "0x00682000")
        result = query("credited kill", root=self.root)
        self.assertEqual(result["capability"]["id"], "combat.kill")
        self.assertEqual(result["results"][0]["address"], "0x000EE760")

    def test_missing_indexes_and_unmapped_capability_are_explicit(self):
        missing = self.root / "missing"
        result = query("infantry.aim_target", root=missing, include_calls=True)
        self.assertEqual(result["index"]["status"], "missing")
        self.assertEqual(result["index"]["calls_status"], "missing")
        self.assertEqual(result["capability"]["code_mapping"], "seeded")
        self.assertEqual(result["results"], [])
        unmapped = query("training.flight_practice.complete", root=missing)
        self.assertEqual(unmapped["capability"]["code_mapping"], "unmapped")
        self.assertFalse(unmapped["results"])
        self.assertEqual(query("0x000EF0D4", root=missing)["known_anchors"][0]["entry"], "0x000EE760")

    def test_names_only_index_resolves_seeded_site_but_has_no_general_ranges(self):
        (self.data / "functions.tsv").unlink()
        reading = self.data / "reading"
        reading.mkdir()
        (reading / "merged-names.tsv").write_text(
            "address\tname\tname_confidence\n0x000EE760\tExampleScoreRow\tmedium\n",
            encoding="utf-8",
        )
        result = query("0x000EF0D4", root=self.root)
        self.assertEqual(result["index"]["status"], "names_only")
        self.assertEqual(result["results"][0]["match"], "seeded_hook")
        self.assertFalse(query("0x000EE764", root=self.root)["results"])


if __name__ == "__main__":
    unittest.main()
