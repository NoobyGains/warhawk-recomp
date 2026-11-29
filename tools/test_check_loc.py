"""Synthetic tests for the local localization table validator."""

from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from tools.check_loc import parse, rebuild


TOOL = Path(__file__).with_name("check_loc.py")


def example():
    directory = struct.pack(">I8si", 1, b"demo", 4)
    entries = struct.pack(">III", 1, 7, 4)
    return directory + entries + "Sample text\0".encode("utf-16-be")


class CheckLocTests(unittest.TestCase):
    def test_independent_layout_rebuild(self):
        blob = example()
        groups = [(b"demo", [(7, "Sample text")])]
        self.assertEqual(parse(blob), groups)
        self.assertEqual(rebuild(groups), blob)

    def test_multiple_groups_and_empty_value(self):
        groups = [(b"a", [(0, ""), (4, "\ufeffSample")]), (b"b", [(0, "Item")])]
        self.assertEqual(parse(rebuild(groups)), groups)

    def test_rejects_unclaimed_bytes_and_bad_pointers(self):
        blob = example()
        wrong_pointer = bytearray(blob)
        struct.pack_into(">i", wrong_pointer, 24, 0)
        for broken in (blob[:-2], blob + b"\0\0", bytes(wrong_pointer)):
            with self.subTest(blob=broken), self.assertRaises(ValueError):
                parse(broken)

    def test_rejects_duplicate_identifier(self):
        groups = [(b"demo", [(7, "First"), (7, "Second")])]
        with self.assertRaisesRegex(ValueError, "strictly ordered"):
            parse(rebuild(groups))

    def test_cli_reports_counts_and_rejects_bad_input_without_text(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            good = folder / "demo.loc"
            bad = folder / "bad.loc"
            good.write_bytes(example())
            bad.write_bytes(example()[:-2])
            result = subprocess.run(
                [sys.executable, "-I", str(TOOL), str(good), str(bad)],
                capture_output=True, text=True, check=False,
            )
        self.assertEqual(result.returncode, 1)
        self.assertIn("1 groups, 1 strings", result.stdout)
        self.assertIn("missing string terminator", result.stderr)
        self.assertNotIn("Sample text", result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
