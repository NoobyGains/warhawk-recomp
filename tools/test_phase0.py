import struct
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path

from disc_info import inspect_build, read_sfo
from phase0_coverage import summarize_coverage


def make_sfo(fields):
    keys = bytearray()
    values = bytearray()
    entries = bytearray()
    for name, value in fields.items():
        data = value.encode() + b"\0"
        entries += struct.pack("<HHIII", len(keys), 0x0204, len(data), len(data), len(values))
        keys += name.encode() + b"\0"
        values += data
    key_offset = 20 + len(entries)
    return struct.pack("<4sIIII", b"\0PSF", 0x101, key_offset, key_offset + len(keys), len(fields)) + entries + keys + values


class DiscInfoTests(unittest.TestCase):
    def test_reports_disc_version_without_inventing_app_version(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            game = root / "PS3_GAME"
            (game / "USRDIR").mkdir(parents=True)
            (game / "PARAM.SFO").write_bytes(make_sfo({"TITLE_ID": "BCES00008", "VERSION": "01.01"}))
            (game / "USRDIR/EBOOT.BIN").write_bytes(b"synthetic executable")
            result = inspect_build(root)
        self.assertEqual(result["TITLE_ID"], "BCES00008")
        self.assertEqual(result["VERSION"], "01.01")
        self.assertIsNone(result["APP_VER"])
        self.assertEqual(result["eboot"]["sha256"], sha256(b"synthetic executable").hexdigest())

    def test_reads_update_root_and_rejects_truncated_sfo(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "USRDIR").mkdir()
            (root / "USRDIR/EBOOT.BIN").write_bytes(b"synthetic executable")
            sfo = root / "PARAM.SFO"
            data = make_sfo({"TITLE_ID": "BCES00008", "APP_VER": "01.50", "VERSION": "02.00"})
            sfo.write_bytes(data)
            self.assertEqual(inspect_build(root)["APP_VER"], "01.50")
            sfo.write_bytes(data[:-1])
            with self.assertRaises(ValueError):
                read_sfo(sfo)


class CoverageTests(unittest.TestCase):
    def test_counts_registration_and_deduplicates_stubs_by_library_and_nid(self):
        imports = [
            {"library": "cellSpurs", "nid": "0x0a"},
            {"library": "cellSpurs", "nid": "0x0000000A"},
            {"library": "cellSpurs", "nid": "0x0b", "name": "knownButUnregistered"},
            {"library": "libvdec", "nid": "0x0a"},
        ]
        registrations = """
extern "C" void ps3_hle_register(unsigned int nid, const char* name, void* handler);
    ps3_hle_register(0x0000000Au, "implemented", (void*)implemented);
    // ps3_hle_register(0x0000000Bu, "knownButUnregistered", (void*)knownButUnregistered);
"""
        modules = (
            "| cellSpurs | Scheduling | **Partial** | note |\n"
            "| cellVdec | Video decoder | **Partial** | note |"
        )
        result = summarize_coverage(imports, registrations, modules)
        self.assertEqual((result["covered"], result["total"]), (2, 3))
        self.assertEqual(result["libraries"]["cellSpurs"]["status"], "Partial")
        self.assertEqual(result["libraries"]["cellSpurs"]["missing"], [11])
        self.assertEqual(result["libraries"]["libvdec"]["status"], "Partial")

    def test_empty_generated_table_reports_zero_coverage(self):
        result = summarize_coverage([{"library": "cellFoo", "nid": "0x10"}], "", "")
        self.assertEqual((result["covered"], result["total"]), (0, 1))


if __name__ == "__main__":
    unittest.main()
