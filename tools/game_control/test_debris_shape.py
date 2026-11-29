"""Synthetic tests for the descriptor-owned type-2 debris box reader."""

import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

from tools.game_control.debris_shape import parse_debris_shape


def member(descriptor=0x120, shape=0x40):
    data = bytearray(max(descriptor + 0x18, shape + 0x50))
    data[:4] = b"iep3"
    link = descriptor + 0x14
    struct.pack_into(">i", data, link, shape - link)
    struct.pack_into(">H14x16f", data, shape, 2,
                     3, 4, 0, 0, 0, -6, 0, 0, 0, 0, 2, 0, 7, 8, 9, 1)
    return data


class DebrisShapeTests(unittest.TestCase):
    def test_follows_signed_self_relative_link_from_field(self):
        report = parse_debris_shape(member(), 0x120)
        self.assertEqual(report["descriptor_offset"], 0x120)
        self.assertEqual(report["link_field_offset"], 0x134)
        self.assertEqual(report["signed_displacement"], -0xF4)
        self.assertEqual(report["shape_offset"], 0x40)
        self.assertEqual(report["type"], 2)
        self.assertEqual(report["shape_size_bytes"], 80)
        self.assertEqual(report["axes_xyz"], [[3, 4, 0], [0, -6, 0], [0, 0, 2]])
        self.assertEqual(report["axis_extent_lengths"], [5.0, 6.0, 2.0])
        self.assertEqual(report["structural_fields"], {"zero_header_bytes": 14, "fourth_vector": [7, 8, 9, 1]})
        self.assertEqual(report["descriptor_provenance"], "caller_supplied")

    def test_far_forward_and_backward_links_with_exact_file_boundary(self):
        for descriptor, shape in ((0x28, 0x100040), (0x100028, 0x40)):
            with self.subTest(descriptor=hex(descriptor)):
                data = member(descriptor, shape)
                self.assertEqual(parse_debris_shape(data, descriptor)["shape_offset"], shape)
                with self.assertRaisesRegex(ValueError, "outside the NGP payload"):
                    parse_debris_shape(data[:-1], descriptor)

    def test_rejects_header_corruption_and_invalid_descriptor(self):
        data = member()
        for short in (b"", b"iep3", b"wrong" + data[5:]):
            with self.subTest(size=len(short)), self.assertRaisesRegex(ValueError, "NGP header"):
                parse_debris_shape(short, 0x120)
        for offset in (-4, 0, 0x24, len(data) - 4, len(data), len(data) * 2):
            with self.subTest(descriptor=offset), self.assertRaisesRegex(ValueError, "descriptor is outside"):
                parse_debris_shape(data, offset)
        with self.assertRaisesRegex(ValueError, "descriptor is not aligned"):
            parse_debris_shape(data, 0x41)

    def test_null_link_does_not_fall_back_to_an_existing_valid_shape(self):
        data = member()
        struct.pack_into(">i", data, 0x134, 0)
        with self.assertRaisesRegex(ValueError, "no shape link"):
            parse_debris_shape(data, 0x120)

    def test_rejects_extreme_and_header_overlapping_links(self):
        for delta in (-0x80000000, 0x7FFFFFFF, 0x20 - 0x134):
            with self.subTest(delta=delta):
                data = member()
                struct.pack_into(">i", data, 0x134, delta)
                with self.assertRaisesRegex(ValueError, "shape is outside"):
                    parse_debris_shape(data, 0x120)

    def test_rejects_misaligned_shape(self):
        with self.assertRaisesRegex(ValueError, "shape is not aligned"):
            parse_debris_shape(member(shape=0x44), 0x120)

    def test_rejects_overlap_and_accepts_touching_ranges(self):
        data = member()
        data.extend(bytes(0x50))
        struct.pack_into(">i", data, 0x134, 0x100 - 0x134)
        with self.assertRaisesRegex(ValueError, "shape overlaps its descriptor"):
            parse_debris_shape(data, 0x120)
        for descriptor, shape in ((0x90, 0x40), (0x28, 0x40)):
            with self.subTest(descriptor=descriptor):
                self.assertEqual(parse_debris_shape(member(descriptor, shape), descriptor)["shape_offset"], shape)

    def test_rejects_wrong_type_and_nonzero_header(self):
        data = member()
        struct.pack_into(">H", data, 0x40, 3)
        with self.assertRaisesRegex(ValueError, "unsupported debris shape type 3"):
            parse_debris_shape(data, 0x120)
        data = member()
        data[0x42] = 1
        with self.assertRaisesRegex(ValueError, "nonzero bytes"):
            parse_debris_shape(data, 0x120)

    def test_rejects_nonfinite_values_in_each_vector(self):
        for offset in (0x50, 0x60, 0x70, 0x80):
            for value in (float("inf"), float("nan")):
                with self.subTest(offset=offset, value=value):
                    data = member()
                    struct.pack_into(">f", data, offset, value)
                    with self.assertRaisesRegex(ValueError, "non-finite"):
                        parse_debris_shape(data, 0x120)

    def test_rejects_wrong_affine_w_components(self):
        for index, value in ((3, 1.0), (7, 1.0), (11, 1.0), (15, 0.0)):
            with self.subTest(index=index):
                data = member()
                struct.pack_into(">f", data, 0x50 + index * 4, value)
                with self.assertRaisesRegex(ValueError, "affine w"):
                    parse_debris_shape(data, 0x120)

    def test_rejects_noninteger_offsets_and_noncontiguous_buffers(self):
        with self.assertRaisesRegex(TypeError, "offset must be an integer"):
            parse_debris_shape(member(), True)
        with self.assertRaisesRegex(TypeError, "contiguous bytes-like buffer"):
            parse_debris_shape(memoryview(member())[::2], 0x120)

    def test_module_cli_reads_local_file_and_reports_validation_errors(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "synthetic.ngp"
            data = member()
            source.write_bytes(data)
            cmd = [sys.executable, "-B", "-m", "tools.game_control.debris_shape", str(source), "--descriptor"]
            parsed = subprocess.run(cmd + ["0x120"], capture_output=True, text=True, check=True)
            self.assertEqual(json.loads(parsed.stdout)["shape_offset"], 0x40)
            self.assertEqual(source.read_bytes(), data)

            truncated = subprocess.run(cmd + ["300"], capture_output=True, text=True)
            self.assertEqual(truncated.returncode, 2)
            self.assertEqual(truncated.stdout, "")
            self.assertIn("descriptor is outside the NGP payload", truncated.stderr)


if __name__ == "__main__":
    unittest.main()
