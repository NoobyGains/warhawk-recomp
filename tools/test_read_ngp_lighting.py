import struct
import unittest

from read_ngp_lighting import FormatError, read_lighting_record, read_sh_constants


def make_record():
    data = bytearray(16)
    data[0] = 0x16
    struct.pack_into(">I", data, 12, 444)
    name = b"Fixture Key"
    data += bytes((2, 1, len(name) + 2)) + name + b"\0"
    numeric = len(data)
    data += bytes((1, 2))
    data += bytes(-len(data) % 4)
    data += struct.pack(">2f", -1.25, 0.75)
    data += bytes(2)
    data += bytes(-len(data) % 4)
    return data, numeric


def make_object():
    data = bytearray(240)
    data[0] = 8
    struct.pack_into(">H", data, 0x22, 148)
    struct.pack_into(">i", data, 0x2C, 80 - 0x2C)
    struct.pack_into(">i", data, 0x38, 64 - 0x38)
    struct.pack_into(">BBH", data, 64, 0x3A, 1, 4)
    struct.pack_into(">36f", data, 84, *range(36))
    return data


class LightingTests(unittest.TestCase):
    def test_lighting_record_stops_at_its_own_end(self):
        data, _ = make_record()
        record = read_lighting_record(data + b"unrelated", 0)
        self.assertEqual((record.start, record.end), (0, len(data)))
        self.assertEqual(record.properties[0].key, "Fixture Key")
        self.assertEqual(record.properties[0].values, (-1.25, 0.75))

    def test_lighting_rejects_wrong_id_or_truncated_numeric_span(self):
        data, numeric = make_record()
        with self.assertRaises(FormatError):
            read_lighting_record(data, 0, numeric + 4)
        data[15] = 1
        with self.assertRaises(FormatError):
            read_lighting_record(data, 0)

    def test_lighting_rejects_bad_name_count_terminator_and_padding(self):
        for offset in (17, 18, 30, 31, 33, 44):
            with self.subTest(offset=offset), self.assertRaises(FormatError):
                data, _ = make_record()
                data[offset] = 0xFF
                read_lighting_record(data, 0)

    def test_sh_reads_nine_vectors_from_template_relative_slot(self):
        result = read_sh_constants(make_object(), 0)
        self.assertEqual((result.start, result.end), (84, 228))
        self.assertEqual(len(result.vectors), 9)
        self.assertEqual(result.vectors[-1], (32.0, 33.0, 34.0, 35.0))

    def test_different_tag_has_no_supported_sh_slot(self):
        data = make_object()
        data[64] = 0x39
        self.assertIsNone(read_sh_constants(data, 0))

    def test_sh_rejects_template_overrun_and_nonfinite_values(self):
        data = make_object()
        struct.pack_into(">H", data, 0x22, 143)
        with self.assertRaises(FormatError):
            read_sh_constants(data, 0)
        data = make_object()
        struct.pack_into(">f", data, 84, float("nan"))
        with self.assertRaises(FormatError):
            read_sh_constants(data, 0)


if __name__ == "__main__":
    unittest.main()
