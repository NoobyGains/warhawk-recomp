import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from .ghidra_marks import gameplay_role_marks, marks, media_role_marks, require_unique_keys, role_marks, script_marks


class GhidraMarkTests(unittest.TestCase):
    def test_unknown_functions_cannot_be_imported(self):
        catalog = {"target": {"elf_sha256": "abc"}, "index": {"status": "available"}, "behaviors": [{
            "id": "example", "symbols": [{"index_status": "unknown", "address": "0x40"}]
        }]}
        with self.assertRaisesRegex(ValueError, "invalid function"):
            marks(catalog)

    def test_script_identity_and_address(self):
        dispatch = {"elf_sha256": "abc", "natives": {}, "interpreter": "0x20",
                    "opcode_cases": {"0x03": {"name": "test", "table_entry": "0x40",
                                              "ppu_case": "0x50", "reachable": 2}}}
        with self.assertRaisesRegex(ValueError, "different"):
            script_marks(dispatch, "other")
        [mark] = script_marks(dispatch, "abc")
        self.assertEqual(mark[1:3], ("0x20", "0x50"))

    def test_role_overlay_rejects_changed_data_and_withheld_claims(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            data = json.dumps({"address": "0x20", "status": "unresolved", "claims": []}).encode()
            (folder / "roles.jsonl").write_bytes(data)
            summary = folder / "summary.json"
            summary.write_text(json.dumps({"sha256": {"roles.jsonl": "wrong"}}))
            with self.assertRaisesRegex(ValueError, "receipt"):
                role_marks(folder, "abc")
            summary.write_text(json.dumps({"sha256": {"roles.jsonl": hashlib.sha256(data).hexdigest()}}))
            with self.assertRaisesRegex(ValueError, "unsupported"):
                role_marks(folder, "abc")

    def test_gameplay_overlay_requires_pin_and_supported_proof(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            record = {"address": "0x00000020", "status": "matched", "basis": "supplemental",
                      "proof": {"role": "Checks camera state.", "rule": "verified_predicate",
                                "source": ["camera.c:10"]}}
            data = json.dumps(record).encode()
            receipt = {"elf_sha256": "abc", "outputs_sha256": {"roles.jsonl": hashlib.sha256(data).hexdigest()},
                       "scope_basis": {"supplemental": 1}}
            (folder / "roles.jsonl").write_bytes(data)
            (folder / "summary.json").write_text(json.dumps(receipt))
            [mark] = gameplay_role_marks(folder, "abc")
            self.assertEqual(mark[1:4], ("0x00000020", "0x00000020", "Warhawk/reviewed-function-role"))
            self.assertIn("camera.c:10", mark[4])
            with self.assertRaisesRegex(ValueError, "different game executable"):
                gameplay_role_marks(folder, "other")
            (folder / "roles.jsonl").write_bytes(data + b"\n")
            with self.assertRaisesRegex(ValueError, "receipt"):
                gameplay_role_marks(folder, "abc")
            record["basis"] = "candidate_context"
            data = json.dumps(record).encode()
            receipt["outputs_sha256"]["roles.jsonl"] = hashlib.sha256(data).hexdigest()
            (folder / "roles.jsonl").write_bytes(data)
            (folder / "summary.json").write_text(json.dumps(receipt))
            with self.assertRaisesRegex(ValueError, "unsupported"):
                gameplay_role_marks(folder, "abc")

    def test_distinct_categories_can_share_bookmark_address(self):
        role = ("abc", "0x20", "0x20", "Warhawk/reviewed-function-role", "Camera state check.")
        native = ("abc", "0x20", "0x00000020", "Warhawk/TVM3/native/20", "Registry entry.")
        require_unique_keys([role, native])
        with self.assertRaisesRegex(ValueError, "duplicate bookmark"):
            require_unique_keys([role, (*native[:3], role[3], "Conflicting evidence.")])

    def test_media_role_formats_pinned_evidence_and_rejects_unsupported_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            record = {"address": "0x00000020", "status": "supported", "role": "Writes a render field.",
                      "body": [{"line": "role.c:13"}], "calls": [], "slots": [{"slot": 4}]}
            data = json.dumps(record).encode()
            receipt = {"elf_sha256": "abc", "roles_sha256": hashlib.sha256(data).hexdigest(), "supplemental_roles": 1}
            roles = folder / "roles.jsonl"
            summary = folder / "summary.json"
            roles.write_bytes(data)
            summary.write_text(json.dumps(receipt))
            [mark] = media_role_marks(folder, "abc")
            self.assertEqual(mark, ("abc", "0x00000020", "0x00000020", "Warhawk/reviewed-function-role",
                                    "Writes a render field. | Evidence: role.c:13 | Static role. "
                                    "Full proof in ghidra-roles/pass2-roles/roles.jsonl at 0x00000020."))
            with self.assertRaisesRegex(ValueError, "different game executable"):
                media_role_marks(folder, "other")
            roles.write_bytes(data + b"\n")
            with self.assertRaisesRegex(ValueError, "receipt"):
                media_role_marks(folder, "abc")
            record["slots"] = []
            data = json.dumps(record).encode()
            receipt["roles_sha256"] = hashlib.sha256(data).hexdigest()
            roles.write_bytes(data)
            summary.write_text(json.dumps(receipt))
            with self.assertRaisesRegex(ValueError, "unsupported role"):
                media_role_marks(folder, "abc")
