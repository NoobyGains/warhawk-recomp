import json
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

from .particle_program import main, parse_ngp_particle_programs, parse_particle_program


def synthetic_ngp():
    data = bytearray(0x90)
    data[:4] = b'iep3'
    struct.pack_into('>i', data, 0x18, 0x30 - 0x18)
    struct.pack_into('>H', data, 0x30, 1)
    struct.pack_into('>i', data, 0x34, 0x40 - 0x34)
    struct.pack_into('>HB', data, 0x40, 101, 1)
    struct.pack_into('>i', data, 0x44, 0x50 - 0x44)
    struct.pack_into('>HBB', data, 0x50, 32, 1, 1)
    struct.pack_into('>ii', data, 0x58, 0x70 - 0x58, 0x80 - 0x5C)
    data[0x70:0x74] = bytes((0x14, 1, 4, 1))
    data[0x80:0x84] = bytes((0x43, 1, 91, 201))
    return data


class ParticleProgramTests(unittest.TestCase):
    def test_mixed_span_with_offsets_and_coverage(self):
        vector = bytes((0x2B, 1, 4, 20))
        accumulator = bytes((0x44, 2, 0xCD, 109, 7, 0xEF, 0xAA, 0x99))
        unknown = bytes((0xEE, 1, 0xBB, 0xCC))
        data = b'outside' + vector + accumulator + unknown + b'outside'
        result = parse_particle_program(data, 'B', 32, offset=7, length=16, record_count=3)
        self.assertEqual(result['counts'], {
            'records': 3, 'records_with_fields': 2, 'unknown_opcode_records': 1, 'fields': 4,
            'header_bytes': 6, 'decoded_payload_bytes': 4, 'serialized_unreached_key_bytes': 0,
            'unresolved_bytes': 6,
        })
        first, second, third = result['records']
        self.assertEqual((first['offset'], second['offset'], third['offset']), (7, 11, 19))
        self.assertEqual(first['fields'][0], {'name': 'attribute_destination', 'offset': 2, 'size': 1,
                                             'encoding': 'u8', 'value': 4})
        self.assertEqual(second['unknown_payload_ranges'], [{'offset': 2, 'size': 1}, {'offset': 5, 'size': 3}])
        self.assertIsNone(third['operation'])
        self.assertEqual(third['unknown_payload_ranges'], [{'offset': 2, 'size': 2}])

    def test_group_specific_lookup(self):
        record = bytes((0x14, 1, 4, 0xDC))
        self.assertEqual(parse_particle_program(record, 'A', 16)['counts']['fields'], 1)
        for other in ('B', 'C', 'D'):
            result = parse_particle_program(record, other, 16)
            self.assertEqual(result['counts']['unresolved_bytes'], 2)
            self.assertEqual(result['counts']['fields'], 0)

    def test_big_endian_float_and_attribute_extent(self):
        vector = bytes((0x2E, 2, 12, 0xBD)) + struct.pack('>f', -2.75)
        result = parse_particle_program(vector, 'B', 24)
        self.assertEqual(result['records'][0]['fields'][1]['value'], -2.75)
        self.assertEqual(result['records'][0]['fields'][1]['encoding'], 'f32be')
        for bad in (vector[:2] + b'\x0B' + vector[3:], vector[:4] + struct.pack('>f', float('nan'))):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                parse_particle_program(bad, 'B', 24)
        with self.assertRaisesRegex(ValueError, 'attribute bounds'):
            parse_particle_program(vector, 'B', 23)

    def test_list_a_packed_output_has_three_byte_extent(self):
        record = bytes((0x1A, 4, 8, 0xA6)) + struct.pack('>3f', 1.5, 2.5, 3.5)
        parsed = parse_particle_program(record, 'A', 11)['records'][0]
        self.assertEqual(parsed['operation'], 'initialize_packed_three_channels')
        self.assertEqual(parsed['unknown_payload_ranges'], [{'offset': 3, 'size': 1}])
        self.assertEqual([field['value'] for field in parsed['fields']], [8, 1.5, 2.5, 3.5])
        with self.assertRaisesRegex(ValueError, 'attribute bounds'):
            parse_particle_program(record, 'A', 10)

    def test_list_a_shared_axis_range_and_integer_word(self):
        record = bytes((0x23, 9, 4, 0xA6)) + struct.pack('>8f', *range(1, 9))
        parsed = parse_particle_program(record, 'A', 16)['records'][0]
        self.assertEqual(parsed['unknown_payload_ranges'], [{'offset': 3, 'size': 1}])
        self.assertEqual(parsed['fields'][1]['name'], 'vector_scale_start')
        self.assertEqual(parsed['fields'][-1]['value'], 8.0)
        word = bytes((0x1C, 2, 0, 0xB9)) + struct.pack('>I', 0xAB12AB12)
        field = parse_particle_program(word, 'A', 4)['records'][0]['fields'][1]
        self.assertEqual((field['encoding'], field['value']), ('u32be', 0xAB12AB12))

    def test_gradient_omits_slots_after_first_terminal_key(self):
        header = bytes((0x31, 7, 0, 4)) + struct.pack('>2f', -0.25, 3.0) + bytes((3, 0xAA, 0xBB, 0xCC))
        keys = bytes((0, 21, 31, 41, 255, 22, 32, 42, 17, 23, 33, 43))
        result = parse_particle_program(header + keys, 'B', 7)
        parsed = result['records'][0]
        self.assertEqual(parsed['operation'], 'rgb_gradient')
        self.assertEqual(parsed['unknown_payload_ranges'], [{'offset': 13, 'size': 3}])
        self.assertEqual(parsed['serialized_unreached_key_ranges'], [{'offset': 24, 'size': 4, 'slots': 1}])
        self.assertEqual(result['counts']['serialized_unreached_key_bytes'], 4)
        self.assertEqual(result['counts']['unresolved_bytes'], 3)
        self.assertEqual(parsed['fields'][-1]['name'], 'key_1_channel_2')
        with self.assertRaisesRegex(ValueError, 'curve key count'):
            parse_particle_program(header[:12] + b'\x02' + header[13:] + keys, 'B', 7)

    def test_scalar_curve_decodes_nonterminal_u16_keys_in_order(self):
        header = bytes((0x32, 6, 0, 8)) + struct.pack('>2f', 1.0, 9.0) + bytes((2, 0xAB, 0xBC, 0xCD))
        keys = struct.pack('>4H', 1, 0x21FF, 11, 0x43FF)
        parsed = parse_particle_program(header + keys, 'B', 12)['records'][0]
        self.assertEqual(parsed['fields'][-1], {'name': 'key_1_value', 'offset': 22, 'size': 2,
                                               'encoding': 'u16be', 'value': 0x43FF})
        self.assertEqual(parsed['unknown_payload_ranges'], [{'offset': 13, 'size': 3}])

    def test_first_key_is_a_left_endpoint_not_the_search_start(self):
        header = bytes((0x32, 6, 0, 4)) + struct.pack('>2f', 0.0, 2.0) + bytes((2, 0, 0, 0))
        first = struct.pack('>2H', 0xFFFF, 901)
        result = parse_particle_program(header + first + struct.pack('>2H', 0xFFFF, 902), 'B', 8)
        self.assertEqual(result['records'][0]['fields'][-1]['value'], 902)
        with self.assertRaisesRegex(ValueError, 'curve key count'):
            parse_particle_program(bytes((0x32, 5)) + header[2:12] + b'\x01' + header[13:] + first, 'B', 8)

    def test_render_scales_use_variant_offsets(self):
        trail = bytes((0x46, 3, 0, 4, 8, 12, 16, 1)) + struct.pack('>f', 0.625)
        ribbon = bytes((0x4A, 3, 0, 4, 8, 12, 16, 0)) + struct.pack('>f', 0.875)
        extended = bytes((0x4E, 4, 0, 4, 8, 12, 16, 20, 1, 91, 92, 93)) + struct.pack('>f', -0.75)
        for record, scale, offset, name in ((trail, 0.625, 8, 'trail_texture_u_scale'),
                                             (ribbon, 0.875, 8, 'ribbon_lateral_scale'),
                                             (extended, -0.75, 12, 'ribbon_lateral_scale')):
            with self.subTest(opcode=record[0]):
                parsed = parse_particle_program(record, 'C', 24)['records'][0]
                self.assertEqual(parsed['fields'][-1], {'name': name, 'offset': offset, 'size': 4,
                                                        'encoding': 'f32be', 'value': scale})
        self.assertEqual(parsed['unknown_payload_ranges'], [{'offset': 9, 'size': 3}])
        with self.assertRaisesRegex(ValueError, 'attribute bounds'):
            parse_particle_program(trail, 'C', 19)

    def test_bad_headers_counts_and_ranges(self):
        record = bytes((0x2A, 1, 0, 37))
        for data, opts in ((b'\xFF', {}), (b'\xFF\x00', {}), (record[:3], {}),
                           (bytes((0x2A, 2)) + bytes(6), {}), (record, {'length': 5}),
                           (record, {'offset': -1}), (record, {'record_count': 0}),
                           (record, {'record_count': 2}), (record, {'record_count': 256}),
                           (record + b'\xA9', {'record_count': 1})):
            with self.subTest(data=data, opts=opts), self.assertRaises(ValueError):
                parse_particle_program(data, 'B', 16, **opts)
        with self.assertRaises(TypeError):
            parse_particle_program(record, 'B', 16, record_count=True)

    def test_cli_summary_and_error_are_atomic(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'synthetic.bin'
            path.write_bytes(b'lead' + bytes((0x43, 1, 0x99, 199)) + b'tail')
            args = [str(path), '--group', 'B', '--stride', '0x20', '--offset', '4', '--length', '4']
            with redirect_stdout(StringIO()) as stdout:
                self.assertEqual(main(args), 0)
            result = json.loads(stdout.getvalue())
            self.assertNotIn('records', result)
            self.assertEqual(result['counts']['unresolved_bytes'], 1)
            with redirect_stdout(StringIO()) as stdout, redirect_stderr(StringIO()) as stderr:
                self.assertEqual(main([*args, '--record-count', '2']), 1)
            self.assertEqual(stdout.getvalue(), '')
            self.assertIn('record count', stderr.getvalue())

    def test_whole_ngp_reports_group_totals(self):
        data = synthetic_ngp()
        result = parse_ngp_particle_programs(data, include_records=True)
        self.assertEqual((result['effect_count'], result['emitter_count']), (1, 1))
        self.assertEqual(result['counts']['programs'], 2)
        self.assertEqual(result['counts']['decoded_payload_bytes'], 2)
        self.assertEqual(result['counts']['unresolved_bytes'], 2)
        self.assertEqual(result['groups']['C']['records'], 0)
        self.assertEqual(result['programs'][0]['emitter_offset'], 0x50)
        self.assertEqual(result['programs'][1]['records'][0]['offset'], 0x80)
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'synthetic.ngp'
            path.write_bytes(data)
            with redirect_stdout(StringIO()) as stdout:
                self.assertEqual(main([str(path), '--all']), 0)
            output = json.loads(stdout.getvalue())
            self.assertEqual(output['counts'], result['counts'])
            self.assertNotIn('programs', output)

    def test_whole_ngp_empty_effect_root(self):
        data = b'iep3' + bytes(0x24)
        self.assertEqual(parse_ngp_particle_programs(data)['counts']['programs'], 0)
        with self.assertRaisesRegex(ValueError, 'NGP header'):
            parse_ngp_particle_programs(data[:-1])

    def test_whole_ngp_rejects_missing_bounds_and_overlap(self):
        for pointer, target, message in ((0x34, None, 'null effect definition'),
                                         (0x44, 0x100, 'emitter outside'),
                                         (0x5C, None, 'missing group B'),
                                         (0x5C, 0x8F, 'record header outside'),
                                         (0x5C, 0x70, 'overlapping group B'),
                                         (0x5C, 0x72, 'overlapping group B')):
            data = synthetic_ngp()
            struct.pack_into('>i', data, pointer, 0 if target is None else target - pointer)
            with self.subTest(pointer=pointer, target=target), self.assertRaisesRegex(ValueError, message):
                parse_ngp_particle_programs(data)


if __name__ == '__main__':
    unittest.main()
