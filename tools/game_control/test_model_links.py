"""Synthetic NGP resource graph tests. Run with python -m unittest tools.game_control.test_model_links."""

from contextlib import redirect_stderr
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest

from tools.game_control import model_links as ml


def write(data, at, fmt, *values):
    struct.pack_into(">" + fmt, data, at, *values)


def rel(data, field, target):
    write(data, field, "i", target - field)


def fixture():
    data = bytearray(0xa00)
    data[:4] = b"iep3"
    rel(data, 12, 0x30)
    write(data, 0x30, "I", 1)
    rel(data, 0x34, 0x60)
    data[0x60] = 8
    rel(data, 0x6c, 0x100)
    rel(data, 0x88, 0xb0)
    rel(data, 0x8c, 0x800)
    write(data, 0xb0, "HHHHi", 1, 0, 0x30, 0, 0x20)
    write(data, 0x824, "HH", 0x30, 0)
    rel(data, 0x828, 0x840)
    rel(data, 0x82c, 0x500)
    write(data, 0x100, "BB", 7, 1)
    write(data, 0x108, "H", 0x40)
    rel(data, 0x10c, 0x130)
    write(data, 0x130, "BB", 9, 1)
    write(data, 0x138, "H", 0x40)
    rel(data, 0x140, 0x160)
    data[0x160] = 10
    data[0x169] = 1
    rel(data, 0x184, 0x200)
    data[0x203] = 2
    rel(data, 0x218, 0x238)
    rel(data, 0x21c, 0x300)
    rel(data, 0x220, 0x400)
    write(data, 0x22c, "IHH", 6, 2, 2)
    write(data, 0x240, "H", 2)
    data[0x400:0x406] = bytes([1, 1, 2, 64, 0, 1])
    write(data, 0x500, "7H", 1, 64, 0, 8, 8, 0, 192)
    rel(data, 0x518, 0x590)
    rel(data, 0x51c, 0x5b0)
    rel(data, 0x524, 0x660)
    write(data, 0x590, "4H", 2, 8, 0, 1)
    write(data, 0x5b0, "4H", 2, 0, 2, 1)
    write(data, 0x660, "4H", 91, 2, 16, 16)
    rel(data, 0x674, 0x700)
    rel(data, 0x67c, 0x740)
    # One constant (skipped), then a float translation for joint 2,
    # a fourth float lane with no joint reader, and an angle for joint 1.
    write(data, 0x700, "8H", 1, 0, 2, 1, 4, 16, 12, 32)
    return data


class ModelLinksTests(unittest.TestCase):
    def test_readers_join_permuted_gather_and_parents(self):
        report = ml.model_links(fixture())
        self.assertEqual(report["counts"]["used_skin_slots_resolved"], 2)
        obj = report["objects"][0]
        slots = obj["skinned_meshes"][0]["slots"]
        self.assertEqual([(s["slot"], s["influence_count"], s["writers"][0]["transform"],
                           s["writers"][0]["parent"]) for s in slots], [(0, 1, 2, 1), (1, 2, 1, 0)])
        self.assertEqual(obj["transform_nodes"][0]["writers"], slots[1]["writers"])
        self.assertEqual(slots[1]["writers"][0]["bank_record"], obj["banks"][0]["record_offset"])

    def test_sampled_channels_are_distinguished_from_unread_pose_values(self):
        clip = ml.model_links(fixture())["objects"][0]["banks"][0]["clips"][0]
        self.assertEqual((clip["id"], clip["sampled_channels"], clip["other_sampled_channels"],
                          clip["sampled_local_transforms"]), (91, 3, 1, [1, 2]))

    def test_duplicate_destinations_are_ambiguous(self):
        data = fixture()
        write(data, 0xb0, "H", 2)
        write(data, 0xbc, "HHi", 0x31, 0, 0x100)
        write(data, 0x904, "H", 0x31)
        rel(data, 0x908, 0x840)
        rel(data, 0x90c, 0x500)
        stats = ml.model_links(data)["counts"]
        self.assertEqual(stats["used_skin_slots_ambiguous"], 2)
        self.assertEqual(stats["transform_nodes_ambiguous"], 1)

    def test_another_objects_writers_are_never_used(self):
        data = fixture()
        write(data, 0x30, "I", 2)
        rel(data, 0x38, 0xd0)
        data[0xd0] = 8
        rel(data, 0xdc, 0x100)
        rel(data, 0xfc, 0x800)
        second = ml.model_links(data)["objects"][1]
        self.assertEqual(second["banks"], [])
        self.assertTrue(all(s["status"] == "unresolved" for s in second["skinned_meshes"][0]["slots"]))

    def test_one_byte_shift_yields_no_matches(self):
        data = fixture()
        write(data, 0x228, "i", 1)
        self.assertEqual(ml.model_links(data)["counts"]["used_skin_slots_unresolved"], 2)

    def test_malformed_records(self):
        cases = [(0x228, "i", 0x2000), (0x22c, "I", 5), (0x22c, "I", 7),
                 (0x401, "B", 2), (0x240, "H", 3), (0x596, "H", 2), (0x5b6, "H", 3),
                 (0x50c, "H", 64), (0x824, "H", 0x31), (0x70e, "H", 64), (0x666, "H", 12)]
        for at, fmt, value in cases:
            with self.subTest(at=at):
                data = fixture()
                write(data, at, fmt, value)
                with self.assertRaises(ml.FormatError):
                    ml.model_links(data)

    def test_cli_preserves_input_and_outputs_portable_lookup(self):
        with tempfile.TemporaryDirectory() as directory:
            member = Path(directory) / "sample.ngp"
            output = member.with_suffix(".json")
            member.write_bytes(fixture())
            ml.main([str(member), "-o", str(output)])
            self.assertEqual(json.loads(output.read_text())["member"], "sample.ngp")
            with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                ml.main([str(member), "-o", str(member)])
            self.assertEqual(member.read_bytes(), fixture())


if __name__ == "__main__":
    unittest.main()
