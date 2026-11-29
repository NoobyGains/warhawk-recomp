import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from .code_coverage import audit


class CodeCoverageTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.write("coverage.json", '{"function_total": 99, "updated": "fixture"}')
        self.tsv("functions.tsv", "address row_kind name name_kind purpose name_confidence subsystem subsystem_confidence insns", [
            ("0x10", "function", "Update", "real", "Updates the clock", "medium", "modes", "medium", 12),
            ("0x20", "function", "CopyWords", "mechanical", "Copies four words", "low", "modes", "low", 9),
            ("0x30", "import", "PollPad", "import", "", "high", "input", "high", 4),
            ("0x40", "fragment", "Reset", "real", "Resets state", "high", "modes", "high", 5),
            ("0x50", "fragment", "", "", "", "", "", "", 5),
            ("0x60", "noncode", "", "", "", "", "", "", 0),
        ])
        self.tsv("decomp/ghidra-vs-table.tsv", "address status", [
            ("0x10", "same"), ("0x20", "missing-in-ghidra"), ("0x30", "same"), ("0x40", "same"),
        ])
        for address in (0x10, 0x30, 0x40, 0x50):
            self.write(f"decomp/c/0x{address:08X}.c", "decompiled output\n")
        self.tsv("decomp/failed.tsv", "address reason", [("0x20", "timeout")])
        self.tsv("decomp/calls.tsv", "caller callee kind site note", [
            ("0x10", "0x30", "import", "0x14", ""),
            ("0x10", "", "virtual", "0x18", "slot +0x10"),
            ("0x10", "", "virtual", "0x18", "duplicate export row"),
            ("0x20", "", "global-pointer", "0x24", "dynamic address"),
            ("0x40", "0x10", "descriptor", "0x44", "via OPD"),
        ])
        self.tsv("classes.tsv", "vtable class class_confidence", [("0x100", "Match", "medium"), ("0x110", "", "")], comment=True)
        self.tsv("spu/spu-programs.tsv", "id program class guest_ea role role_confidence inputs outputs started_by seen_at_run_time", [
            ("208", "occluder", "job", "0x600", "occludes", "high", "list", "depth", "builder", "yes: sample"),
            ("219", "audio", "job", "0x700", "mixes", "medium", "list", "audio", "builder", "no"),
            ("fw-audio", "mixer", "firmware", "", "system mixing", "high", "data", "audio", "boot", "seen at run time (log)"),
        ])
        self.tsv("spu/semantics-by-program.tsv", "row opcode", [("D01", "test")])
        self.write("spu/jobs/depth-occlusion-dma.md", "static evidence")

    def write(self, filename, content):
        path = self.root / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def tsv(self, filename, fields, rows, *, comment=False):
        with self.write(filename, "# comment\n" if comment else "").open("a", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream, delimiter="\t")
            writer.writerow(fields.split())
            writer.writerows(rows)

    def test_counts_entries_descriptions_and_semantic_roles_independently(self):
        result = audit(self.root)
        ppu = result["ppu"]
        self.assertEqual(ppu["inventory_rows"], 6)
        self.assertEqual(ppu["entries_by_kind"], {"function": 2, "import": 1, "fragment": 1})
        self.assertEqual(ppu["entries"], 4)
        self.assertEqual(ppu["saved_decompiled_entries"], 3)
        self.assertEqual(ppu["decompile_failure_entries"], 1)
        self.assertEqual(ppu["decompile_files_outside_entries"], 1)
        self.assertEqual(ppu["described_game_entries"], 3)
        self.assertEqual(ppu["semantic_role_entries"], 2)
        self.assertEqual(result["subsystems"]["modes"], {
            "entries": 3, "imports": 0, "role_named": 2, "role_unresolved": 1,
            "low_confidence_subsystem": 1, "targetless_dynamic_sites": 2,
        })
        self.assertEqual(result["subsystems"]["input"]["imports"], 1)
        self.assertEqual(ppu["without_semantic_role"], 1)
        self.assertEqual(result["recorded_snapshot"]["function_total"], 99)
        self.assertEqual(result["priorities"]["semantic_gaps"][0]["address"], "0x00000020")

    def test_graph_and_spu_do_not_count_evidence_as_proof(self):
        result = audit(self.root)
        graph = result["call_graph"]
        self.assertEqual(graph["rows"], 5)
        self.assertEqual(graph["unique_sites"], 4)
        self.assertEqual(graph["unresolved_dynamic_sites"], 2)
        self.assertEqual(graph["entries_with_any_call_record"], 4)
        self.assertEqual(graph["entries_with_concrete_edge"], 3)
        self.assertEqual(result["classes"]["named_vtables"], 1)
        self.assertEqual(result["spu"]["job_entries"], 2)
        self.assertEqual(result["spu"]["fully_traced_job_dma_directions"], 1)
        self.assertEqual(result["live_events"]["status"], "no_captures_supplied")

    def test_native_event_records_are_a_separate_optional_input(self):
        capture = self.write("capture.jsonl", "\n".join(json.dumps(row) for row in [
            {"schema": 1, "kind": "sample", "flip": 4, "players": []},
            {"schema": 1, "kind": "pistol_shot", "flip": 5},
            {"schema": 1, "kind": "damage", "flip": 6},
            {"schema": 1, "kind": "damage", "flip": 6},
            {"schema": 1, "kind": "kill_credit", "flip": 7},
            {"schema": 1, "kind": "kill_credit"},
        ]) + "\n")
        result = audit(self.root, event_paths=[capture])
        live = result["live_events"]
        self.assertEqual(live["sample_records"], 1)
        self.assertEqual(live["event_records_by_kind"], {"pistol_shot": 1, "damage": 2, "kill_credit": 1})
        self.assertEqual(live["records_without_valid_flip"], 1)
        self.assertEqual(result["ppu"]["semantic_role_entries"], 2)


if __name__ == "__main__":
    unittest.main()
