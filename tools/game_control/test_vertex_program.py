import struct
import unittest
import json
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from .vertex_program import parse_vertex_program
from .shader_descriptors import discover, main, summarize
from .test_fragment_descriptor import synthetic as synthetic_fragment


def synthetic(nconst=2, ninst=5, tail=(0, 32, 48, 64)):
    table_end = 24 + 4 * nconst
    constants_at = (nconst * 4 + 0x27) & ~15
    code_at = constants_at + 16 * nconst if nconst else (table_end + 15) & ~15
    code_end = code_at + 16 * ninst
    tail_at = code_end if tail else 0
    data = bytearray(struct.pack('>HHIIIHHHH', ninst, 2, 3, 4, 5,
                                 tail_at, code_at, len(tail), nconst))
    data += b''.join(struct.pack('>I', n + 10) for n in range(nconst))
    data += bytes(code_at - len(data))
    for i in range(nconst):
        struct.pack_into('>4I', data, constants_at + 16 * i, i + 1, i + 2, i + 3, i + 4)
    data += b''.join(struct.pack('>4I', i, 1, 2, 3) for i in range(ninst))
    data += b''.join(struct.pack('>H', x) for x in tail)
    return data


def synthetic_ngp():
    vertex = synthetic(nconst=0, tail=())
    fragment = synthetic_fragment([(1,)], [(1, 0)])
    block, table, record, vp = 0x28, 0x30, 0x34, 0x60
    fp = vp + len(vertex)
    data = bytearray(fp + len(fragment))
    data[:4] = b'iep3'
    def link(at, target):
        struct.pack_into('>i', data, at, target-at)
    link(0x14, block)
    struct.pack_into('>HH', data, block, 1, 0)
    link(block + 4, table)
    link(table, record)
    data[record] = 1
    link(record + 0x0c, vp)
    link(record + 0x10, fp)
    name = fp + struct.unpack_from('>I', fragment, 0x10)[0]
    inputs = (name + len('synthetic') + 1 + 3) & ~3
    link(record + 8, name)
    link(record + 0x1c, inputs)
    data[vp:fp] = vertex
    data[fp:] = fragment
    return data


class VertexProgramTests(unittest.TestCase):
    def test_variable_tables_and_claims(self):
        data = synthetic()
        p = parse_vertex_program(b'lead' + data + b'extra', 4, 4 + len(data))
        self.assertEqual((p.instruction_count, p.start_slot, p.input_mask), (5, 2, 3))
        self.assertEqual(p.constant_registers, (10, 11))
        self.assertEqual(p.constant_words, ((1, 2, 3, 4), (2, 3, 4, 5)))
        self.assertEqual(len(p.instructions), 5)
        self.assertEqual(p.tail_entries, (0, 32, 48, 64))
        self.assertFalse(p.tail_matches_bri)
        spans = [(a, b) for _, a, b in p.claims if a != b]
        self.assertEqual(spans[0][0], 4)
        self.assertEqual(spans[-1][1], 4 + len(data))
        self.assertTrue(all(a[1] == b[0] for a, b in zip(spans, spans[1:])))

    def test_absent_tail_and_no_constants(self):
        data = synthetic(nconst=0, tail=())
        p = parse_vertex_program(data, 0, len(data))
        self.assertEqual((p.constant_registers, p.tail_entries, p.tail_offset), ((), (), 0))
        self.assertTrue(p.tail_matches_bri)

    def test_bri_offsets_reported_without_silently_rejecting_other_tables(self):
        data = synthetic(nconst=0, ninst=3, tail=(0, 32))
        code = struct.unpack_from('>H', data, 18)[0]
        for instruction in (0, 2):
            struct.pack_into('>I', data, code + instruction * 16 + 4, 9 << 27)
        p = parse_vertex_program(data, 0, len(data))
        self.assertEqual(p.bri_instruction_offsets, (0, 32))
        self.assertTrue(p.tail_matches_bri)

    def test_truncation_and_overlaps_rejected(self):
        data = synthetic()
        for end in range(len(data)):
            with self.subTest(end=end), self.assertRaises(ValueError):
                parse_vertex_program(data[:end], 0, end)
        bad = bytearray(data)
        struct.pack_into('>H', bad, 18, 32)  # code overlaps constant vectors
        with self.assertRaises(ValueError):
            parse_vertex_program(bad, 0, len(bad))
        with self.assertRaises(TypeError):
            parse_vertex_program(data, True, len(data))
        for count in (0, 513):
            bad = bytearray(data)
            struct.pack_into('>H', bad, 0, count)
            with self.assertRaises(ValueError):
                parse_vertex_program(bad, 0, len(bad))

    def test_tail_shape_validation(self):
        for tail in ((0, 15), (16, 16), (32, 16), (16, 80), (16,)):
            with self.subTest(tail=tail), self.assertRaises(ValueError):
                data = synthetic(tail=tail)
                parse_vertex_program(data, 0, len(data))
        data = synthetic(tail=(0, 16))
        struct.pack_into('>H', data, 16, 16)
        with self.assertRaises(ValueError):
            parse_vertex_program(data, 0, len(data))

    def test_combined_cli_reports_only_aggregate_and_bounds(self):
        vertex = synthetic(nconst=0, tail=())
        fragment = synthetic_fragment([(1,)], [(1, 0)])
        data = b'prefix' + vertex + fragment
        vp, fp = 6, 6 + len(vertex)
        result = summarize(data, vp, fp, 1, len(data))
        self.assertEqual(result['vertex']['extent'], [vp, fp])
        self.assertEqual(result['fragment']['extent'], [fp, len(data)])
        self.assertEqual(result['fragment']['patch_slot_count'], 1)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'synthetic.ngp'
            path.write_bytes(data)
            with redirect_stdout(StringIO()) as output:
                self.assertEqual(main([str(path), '--vp', hex(vp), '--fp', hex(fp), '--inputs', '1',
                                       '--fp-limit', hex(len(data))]), 0)
            payload = json.loads(output.getvalue())
            self.assertEqual(payload, result)
            self.assertNotIn('synthetic', output.getvalue())

    def test_discovery_and_malformed_links(self):
        data = synthetic_ngp()
        found = discover(data)
        self.assertEqual((found['program_records'], found['empty_programs'], len(found['pairs'])), (1, 0, 1))
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'local.ngp'
            path.write_bytes(data)
            with redirect_stdout(StringIO()) as output:
                self.assertEqual(main([str(path), '--all']), 0)
            self.assertEqual(json.loads(output.getvalue()), found)
            self.assertNotIn('synthetic', output.getvalue())
        empty = bytearray(data)
        struct.pack_into('>ii', empty, 0x34 + 0x0c, 0, 0)
        self.assertEqual(discover(empty)['empty_programs'], 1)
        self.assertEqual(discover(empty)['pairs'], [])
        for position, value in ((0x14, -0x1000), (0x30, 0), (0x34 + 0x10, 0),
                                (0x34 + 0x08, 1), (0x34 + 0x1c, 1)):
            with self.subTest(position=position):
                bad = bytearray(data)
                struct.pack_into('>i', bad, position, value)
                with self.assertRaises(ValueError):
                    discover(bad)
        with self.assertRaises(ValueError):
            discover(b'bad!' + bytes(60))


if __name__ == '__main__':
    unittest.main()
