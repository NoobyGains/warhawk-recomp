import struct
import unittest

from .fragment_descriptor import parse_fragment_descriptor


def synthetic(records=(), pairs=(), name=b'synthetic'):
    """Construct original synthetic values; no game bytes or names."""
    count = len(records)
    start = 24 + 4 * count
    body, offsets = bytearray(), []
    for slots in records:
        offsets.append(start + len(body))
        body += struct.pack('>H', len(slots))
        body += b''.join(struct.pack('>H', n) for n in slots)
    name_at = (start + len(body) + 15) & ~15
    data = bytearray(struct.pack('>IHHIIII', 128, 2, 4, 7, 16, name_at, count))
    data += b''.join(struct.pack('>I', o) for o in offsets) + body
    data += bytes(name_at - len(data))
    data += name + b'\0'
    data += bytes((-len(data)) % 4)
    data += bytes(v for pair in pairs for v in pair)
    data += bytes((-len(data)) % 4)
    return data


class FragmentDescriptorTests(unittest.TestCase):
    def test_multiple_records_and_pairs_at_nonzero_offset(self):
        raw = synthetic([(1, 4), (), (7,)], [(1, 0), (9, 2), (6, 8)])
        parsed = parse_fragment_descriptor(b'prefix!' + raw + b'tail', 7, 3, limit=7 + len(raw))
        self.assertEqual(parsed.end, 7 + len(raw))
        self.assertEqual(parsed.patch_offsets, (36, 42, 44))
        self.assertEqual(parsed.patch_slots, ((1, 4), (), (7,)))
        self.assertEqual(parsed.inputs, ((1, 0), (9, 2), (6, 8)))
        self.assertEqual((parsed.name, parsed.ucode_size, parsed.program_offset), ('synthetic', 128, 16))

    def test_no_patch_records_and_no_inputs(self):
        data = synthetic()
        p = parse_fragment_descriptor(data, 0, 0)
        self.assertEqual((p.patch_slots, p.inputs, p.end), ((), (), len(data)))

    def test_truncation_and_wrong_bounds(self):
        raw = synthetic([(2,)], [(1, 0)])
        for n in range(len(raw)):
            with self.subTest(n=n), self.assertRaises(ValueError):
                parse_fragment_descriptor(raw[:n], 0, 1)
        with self.assertRaises(ValueError):
            parse_fragment_descriptor(raw, 0, 1, limit=len(raw)-1)
        for value in (-1, 256):
            with self.assertRaises(ValueError):
                parse_fragment_descriptor(raw, 0, value)
        with self.assertRaises(TypeError):
            parse_fragment_descriptor(raw, True, 1)

    def test_corrupt_table_slots_alignment_padding_and_input(self):
        raw = synthetic([(1,)], [(1, 0)])
        def bad(pos, value):
            data = bytearray(raw)
            data[pos] = value
            with self.assertRaises(ValueError):
                parse_fragment_descriptor(data, 0, 1)
        bad(27, 29)  # record offset no longer points just after the table
        bad(31, 0)  # slot zero
        bad(31, 8)  # slot exceeds 128-byte microcode
        bad(19, 33)  # name offset must be aligned
        padded = synthetic([(1, 2)], [(1, 0)])
        padded[34] = 1  # zero-fill between records and the aligned name
        with self.assertRaises(ValueError):
            parse_fragment_descriptor(padded, 0, 1)
        bad(len(raw)-3, 16)  # vertex register range
        bad(len(raw)-1, 1)  # input padding
        for size in (0, 15):
            data = synthetic()
            struct.pack_into('>I', data, 0, size)
            with self.assertRaises(ValueError):
                parse_fragment_descriptor(data, 0, 0)

    def test_names_must_be_nonempty_ascii_and_terminated(self):
        for name in (b'', b'\xff'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                parse_fragment_descriptor(synthetic(name=name), 0, 0)
        raw = synthetic(name=b'x')
        with self.assertRaises(ValueError):
            parse_fragment_descriptor(raw, 0, 0, limit=33)


if __name__ == '__main__':
    unittest.main()
