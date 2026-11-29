"""Read authored Particool record layouts from a caller-supplied 01.50 program span."""

import argparse
from collections import Counter
from dataclasses import dataclass
import json
import math
from pathlib import Path
import struct
import sys


@dataclass(frozen=True)
class Field:
    offset: int
    format: str
    name: str
    attribute_extent: int = 0


@dataclass(frozen=True)
class Instruction:
    words: int
    name: str
    fields: tuple[Field, ...]


_DEST_WORD = Field(2, "B", "attribute_destination", 4)
_DEST_VECTOR = Field(2, "B", "attribute_destination", 12)
_DEST_PACKED_CHANNELS = Field(2, "B", "attribute_destination", 3)
_SCALES = (Field(4, "f", "vector_scale_start"), Field(8, "f", "vector_scale_end"))
_AXIS_RANGE = Instruction(9, "random_axis_vector", (
    _DEST_VECTOR, *_SCALES,
    Field(12, "f", "axis_0_min"), Field(16, "f", "axis_0_max"),
    Field(20, "f", "axis_1_min"), Field(24, "f", "axis_1_max"),
    Field(28, "f", "axis_2_min"), Field(32, "f", "axis_2_max"),
))
_RANDOM_SCALAR = Instruction(3, "random_scalar", (
    _DEST_WORD, Field(4, "f", "range_min"), Field(8, "f", "range_max"),
))
_COPY_WORD = Instruction(2, "copy_word", (_DEST_WORD, Field(4, "I", "word_value")))
_UPDATE_SCALAR = Instruction(2, "update_scalar", (
    _DEST_WORD, Field(4, "f", "time_scaled_multiplier"),
))

# Scalar coefficients use big-endian binary32. Attribute offsets are bytes.
_LAYOUTS = {
    ("A", 0x0D): Instruction(1, "clear_attribute", (_DEST_WORD,)),
    ("A", 0x0E): _RANDOM_SCALAR,
    ("A", 0x0F): Instruction(1, "copy_emitter_vector_30", (_DEST_VECTOR,)),
    ("A", 0x10): Instruction(4, "initialize_transformed_position", (
        _DEST_VECTOR, Field(4, "f", "local_position_component_0"),
        Field(8, "f", "local_position_component_1"), Field(12, "f", "local_position_component_2"),
    )),
    ("A", 0x11): Instruction(2, "initialize_emitter_origin_with_radial_offset", (
        _DEST_VECTOR, Field(4, "f", "radial_displacement_scale"),
    )),
    ("A", 0x12): Instruction(5, "initialize_transformed_origin_with_radial_offset", (
        _DEST_VECTOR, Field(4, "f", "radial_displacement_scale"),
        Field(8, "f", "local_position_component_0"), Field(12, "f", "local_position_component_1"),
        Field(16, "f", "local_position_component_2"),
    )),
    ("A", 0x13): Instruction(4, "initialize_position_with_basis_jitter", (
        _DEST_VECTOR, Field(4, "f", "basis_0_coefficient_extent"),
        Field(8, "f", "basis_1_coefficient_extent"), Field(12, "f", "basis_2_coefficient_extent"),
    )),
    ("A", 0x14): Instruction(1, "initialize_emitter_vector", (_DEST_VECTOR,)),
    ("A", 0x15): Instruction(3, "initialize_translation_with_angular_offset", (
        _DEST_VECTOR, Field(4, "f", "angle_degrees"), Field(8, "f", "secondary_basis_scale"),
    )),
    ("A", 0x17): _COPY_WORD,
    ("A", 0x18): _RANDOM_SCALAR,
    ("A", 0x1A): Instruction(4, "initialize_packed_three_channels", (
        _DEST_PACKED_CHANNELS, Field(4, "f", "channel_0"),
        Field(8, "f", "channel_1"), Field(12, "f", "channel_2"),
    )),
    ("A", 0x1C): _COPY_WORD,
    ("A", 0x1D): _RANDOM_SCALAR,
    ("A", 0x1F): Instruction(3, "initialize_random_scaled_vector", (_DEST_VECTOR, *_SCALES)),
    ("A", 0x20): Instruction(3, "initialize_scaled_emitter_basis_vector", (_DEST_VECTOR, *_SCALES)),
    ("A", 0x22): _AXIS_RANGE,
    ("A", 0x23): _AXIS_RANGE,
    ("A", 0x25): Instruction(3, "initialize_scaled_emitter_translation_delta", (_DEST_VECTOR, *_SCALES)),
    ("A", 0x28): _RANDOM_SCALAR,
    ("A", 0x29): _RANDOM_SCALAR,
    ("A", 0x48): Instruction(7, "initialize_interpolated_packed_channels", (
        _DEST_PACKED_CHANNELS, Field(4, "f", "channel_0_start"), Field(8, "f", "channel_1_start"),
        Field(12, "f", "channel_2_start"), Field(16, "f", "channel_0_end"),
        Field(20, "f", "channel_1_end"), Field(24, "f", "channel_2_end"),
    )),
    ("A", 0x53): Instruction(9, "random_axis_vector", (
        _DEST_VECTOR, *_SCALES, Field(12, "f", "axis_0_start"), Field(16, "f", "axis_0_end"),
        Field(20, "f", "axis_1_start"), Field(24, "f", "axis_1_end"),
        Field(28, "f", "axis_2_start"), Field(32, "f", "axis_2_end"),
    )),
    ("A", 0x56): Instruction(5, "initialize_planar_random_vector_with_axis_component", (
        _DEST_VECTOR, Field(4, "f", "basis_2_scale_start"), Field(8, "f", "basis_2_scale_end"),
        Field(12, "f", "planar_scale_start"), Field(16, "f", "planar_scale_end"),
    )),
    ("B", 0x01): Instruction(3, "add_rate_after_runtime_start",
                             (Field(4, "f", "runtime_b8_start"), Field(8, "f", "runtime_bc_rate"))),
    ("B", 0x02): Instruction(4, "add_random_rate_after_runtime_start",
                             (Field(4, "f", "runtime_b8_start"),
                              Field(8, "f", "runtime_bc_rate_endpoint_a"),
                              Field(12, "f", "runtime_bc_rate_endpoint_b"))),
    ("B", 0x03): Instruction(4, "add_rate_in_runtime_window",
                             (Field(4, "f", "runtime_b8_start"), Field(8, "f", "runtime_b8_duration"),
                              Field(12, "f", "runtime_bc_rate"))),
    ("B", 0x04): Instruction(5, "add_random_rate_in_runtime_window",
                             (Field(4, "f", "runtime_b8_start"), Field(8, "f", "runtime_b8_duration"),
                              Field(12, "f", "runtime_bc_rate_endpoint_a"),
                              Field(16, "f", "runtime_bc_rate_endpoint_b"))),
    ("B", 0x05): Instruction(4, "add_motion_scaled_rate_after_runtime_start",
                             (Field(4, "f", "runtime_b8_start"), Field(8, "f", "emitter_speed_coefficient"),
                              Field(12, "f", "runtime_bc_base_rate"))),
    ("B", 0x06): Instruction(2, "remove_particles_above_threshold",
                             (Field(2, "B", "attribute_scalar_source", 4),
                              Field(4, "f", "removal_threshold"))),
    ("B", 0x07): Instruction(2, "scan_particle_scalars_against_threshold",
                             (Field(2, "B", "attribute_scalar_source", 4),
                              Field(4, "f", "comparison_threshold"))),
    ("B", 0x2A): Instruction(1, "add_time_step_to_scalar",
                             (Field(2, "B", "attribute_destination", 4),)),
    ("B", 0x2B): Instruction(1, "integrate_vector_attribute",
                             (Field(2, "B", "attribute_destination", 12),
                              Field(3, "B", "attribute_source", 12))),
    ("B", 0x2C): Instruction(2, "subtract_step_scaled_third_component",
                             (Field(2, "B", "attribute_destination", 12),
                              Field(4, "f", "time_step_coefficient"))),
    ("B", 0x2E): Instruction(2, "scale_vector_with_time_step",
                             (Field(2, "B", "attribute_destination", 12),
                              Field(4, "f", "time_step_coefficient"))),
    ("B", 0x2F): _UPDATE_SCALAR,
    ("B", 0x30): _UPDATE_SCALAR,
    ("B", 0x33): _UPDATE_SCALAR,
    ("B", 0x34): Instruction(1, "integrate_scalar_attribute",
                             (Field(2, "B", "attribute_destination", 4),
                              Field(3, "B", "attribute_source", 4))),
    ("B", 0x35): Instruction(2, "scale_scalar_with_time_step",
                             (Field(2, "B", "attribute_destination", 4),
                              Field(4, "f", "time_step_coefficient"))),
    ("B", 0x36): Instruction(1, "accumulate_runtime_bounds",
                             (Field(2, "B", "attribute_point_source", 12),
                              Field(3, "B", "attribute_radius_source", 4))),
    ("B", 0x42): Instruction(6, "apply_runtime_vector_adjustment",
                             (Field(2, "B", "attribute_vector_source", 12),
                              Field(3, "B", "attribute_destination", 12),
                              Field(4, "f", "time_step_coefficient"),
                              Field(8, "f", "projection_target_intercept"),
                              Field(12, "f", "distance_scale_intercept"),
                              Field(16, "f", "projection_target_slope"),
                              Field(20, "f", "distance_scale_slope"))),
    ("B", 0x43): Instruction(1, "increment_runtime_accumulator",
                             (Field(3, "B", "runtime_bc_addend"),)),
    ("B", 0x44): Instruction(2, "add_random_runtime_accumulator_value",
                             (Field(3, "B", "runtime_bc_random_endpoint_a"),
                              Field(4, "B", "runtime_bc_random_endpoint_b"))),
    ("B", 0x47): Instruction(1, "add_emitter_displacement_vector",
                             (Field(2, "B", "attribute_destination", 12),)),
    ("B", 0x4C): Instruction(2, "add_scaled_normalized_self",
                             (Field(2, "B", "attribute_destination", 12),
                              Field(4, "f", "time_step_coefficient"))),
    ("B", 0x4D): Instruction(3, "scale_vector_below_scalar_threshold",
                             (Field(2, "B", "attribute_destination", 12),
                              Field(3, "B", "attribute_scalar_source", 4),
                              Field(4, "f", "time_step_coefficient"),
                              Field(8, "f", "comparison_threshold"))),
    ("B", 0x55): Instruction(1, "scan_scalar_against_projected_point",
                             (Field(2, "B", "attribute_point_source", 12),
                              Field(3, "B", "attribute_scalar_source", 4))),
    ("C", 0x46): Instruction(3, "render_trail", (
        Field(2, "B", "attribute_position", 12), Field(3, "B", "attribute_offset_1", 1),
        Field(4, "B", "attribute_offset_2", 1), Field(5, "B", "attribute_offset_3", 1),
        Field(6, "B", "attribute_texture_time", 4), Field(7, "B", "reverse_particle_order_flag"),
        Field(8, "f", "trail_texture_u_scale"),
    )),
    ("C", 0x4A): Instruction(3, "render_ribbon", (
        Field(2, "B", "attribute_position", 12), Field(3, "B", "attribute_secondary_point", 12),
        Field(4, "B", "attribute_ribbon_width", 4), Field(5, "B", "attribute_packed_color", 3),
        Field(6, "B", "attribute_alpha", 4), Field(7, "B", "reverse_particle_order_flag"),
        Field(8, "f", "ribbon_lateral_scale"),
    )),
    ("C", 0x4E): Instruction(4, "render_extended_ribbon", (
        Field(2, "B", "attribute_position", 12), Field(3, "B", "attribute_secondary_point", 12),
        Field(4, "B", "attribute_ribbon_width", 4), Field(5, "B", "attribute_packed_color", 3),
        Field(6, "B", "attribute_alpha", 4), Field(7, "B", "attribute_secondary_texture_coordinate", 4),
        Field(8, "B", "reverse_particle_order_flag"), Field(12, "f", "ribbon_lateral_scale"),
    )),
}

_GROUPS = ('A', 'B', 'C', 'D')
_ENCODING = {'B': 'u8', 'H': 'u16be', 'I': 'u32be', 'f': 'f32be'}


def _counts():
    return dict(records=0, records_with_fields=0, unknown_opcode_records=0, fields=0,
                header_bytes=0, decoded_payload_bytes=0, serialized_unreached_key_bytes=0,
                unresolved_bytes=0)


def _key_layout(record, offset):
    opcode, words = record[:2]
    rgb = opcode == 0x31
    if len(record) < 16 or record[12] < 2 or len(record) != 16 + 4 * record[12]:
        raise ValueError(f'curve key count does not match record at {offset:#x}')
    fields = [Field(2, 'B', 'attribute_input', 4), Field(3, 'B', 'attribute_output', 3 if rgb else 4),
              Field(4, 'f', 'range_min'), Field(8, 'f', 'range_max'), Field(12, 'B', 'key_count')]
    for index, at in enumerate(range(16, len(record), 4)):
        prefix = f'key_{index}_'
        if rgb:
            fields.append(Field(at, 'B', prefix + 'time'))
            fields.extend(Field(at + 1 + channel, 'B', prefix + f'channel_{channel}')
                          for channel in range(3))
            terminal = record[at] == 0xFF
        else:
            fields.extend((Field(at, 'H', prefix + 'time'), Field(at + 2, 'H', prefix + 'value')))
            terminal = struct.unpack_from('>H', record, at)[0] == 0xFFFF
        # The search compares slot 1 first. Slot 0 is the left endpoint.
        if index and terminal:
            break
    return Instruction(words, 'rgb_gradient' if rgb else 'scalar_curve', tuple(fields))


def parse_particle_program(data, group, particle_stride, *, offset=0, length=None,
                           record_count=None, include_records=True):
    """Read a contiguous program span and return JSON-serializable field coverage.

    Record offsets are absolute within data. Field offsets and opaque ranges
    are relative to the record. The optional record count must match the exact
    span. The layout map covers 24 group A, 26 group B and 3 group C opcodes.
    Other opcodes retain their framing and opaque payload.
    Raises ValueError for malformed spans and TypeError for wrong argument types.
    """
    if group not in _GROUPS:
        raise ValueError('group must be A, B, C or D')
    for name, value, optional in (('particle_stride', particle_stride, False),
                                  ('offset', offset, False), ('length', length, True),
                                  ('record_count', record_count, True)):
        if type(value) is not int and (value is not None or not optional):
            raise TypeError(f'{name} must be an integer')
    if not 0 <= particle_stride <= 0xFFFF:
        raise ValueError('particle stride outside the unsigned 16-bit range')
    if record_count is not None and not 0 <= record_count <= 255:
        raise ValueError('record count outside the unsigned 8-bit range')
    try:
        buf = memoryview(data).cast('B')
    except (TypeError, ValueError) as exc:
        raise TypeError('data must be a contiguous bytes-like buffer') from exc
    if length is None:
        length = len(buf) - offset
    end = offset + length
    if offset < 0 or not offset <= end <= len(buf):
        raise ValueError('program span lies outside the buffer')

    records = []
    stats = _counts()
    pos = offset
    while pos < end:
        if record_count is not None and stats['records'] == record_count:
            raise ValueError(f'bytes beyond declared record count at {pos:#x}')
        if end - pos < 2:
            raise ValueError(f'truncated record header at {pos:#x}')
        opcode, words = buf[pos:pos + 2]
        size = words * 4
        if not words or size > end - pos:
            raise ValueError(f'invalid record size at {pos:#x}')
        curve = group == 'B' and opcode in (0x31, 0x32)
        if curve:
            layout = _key_layout(buf[pos:pos + size], pos)
        else:
            layout = _LAYOUTS.get((group, opcode))
        fields = []
        unknown = []
        unreached = []
        cursor = 2
        if layout is None:
            stats['unknown_opcode_records'] += 1
        else:
            if words != layout.words:
                raise ValueError(f'wrong word count for {group} opcode {opcode:#x} at {pos:#x}')
            for field in layout.fields:
                fmt = '>' + field.format
                width = struct.calcsize(fmt)
                value, = struct.unpack_from(fmt, buf, pos + field.offset)
                if field.attribute_extent and (value % 4 or value + field.attribute_extent > particle_stride):
                    raise ValueError(f'{field.name} outside aligned particle attribute bounds at {pos:#x}')
                if field.format == 'f' and not math.isfinite(value):
                    raise ValueError(f'non-finite {field.name} at {pos:#x}')
                if field.offset > cursor:
                    unknown.append({'offset': cursor, 'size': field.offset - cursor})
                fields.append({'name': field.name, 'offset': field.offset, 'size': width,
                               'encoding': _ENCODING[field.format], 'value': value})
                cursor = field.offset + width
                stats['decoded_payload_bytes'] += width
            stats['records_with_fields'] += 1
        if cursor < size:
            if curve:
                unreached.append({'offset': cursor, 'size': size - cursor, 'slots': (size - cursor) // 4})
                stats['serialized_unreached_key_bytes'] += size - cursor
            else:
                unknown.append({'offset': cursor, 'size': size - cursor})
        stats['fields'] += len(fields)
        stats['unresolved_bytes'] += sum(span['size'] for span in unknown)
        stats['records'] += 1
        stats['header_bytes'] += 2
        if include_records:
            records.append({'offset': pos, 'opcode': opcode, 'words': words,
                            'operation': layout.name if layout else None,
                            'fields': fields, 'unknown_payload_ranges': unknown,
                            'serialized_unreached_key_ranges': unreached})
        pos += size
    if record_count is not None and stats['records'] != record_count:
        raise ValueError('record count exceeds the supplied program span')
    if sum(stats[key] for key in ('header_bytes', 'decoded_payload_bytes',
                                  'serialized_unreached_key_bytes', 'unresolved_bytes')) != length:
        raise ValueError('program byte accounting does not match the supplied span')

    result = {'group': group, 'particle_stride': particle_stride, 'offset': offset,
              'length': length, 'counts': stats}
    if include_records:
        result['records'] = records
    return result


def parse_ngp_particle_programs(data, *, include_records=False):
    """Find particle program spans through the 01.50 NGP effect tables."""
    try:
        buf = memoryview(data).cast('B')
    except (TypeError, ValueError) as exc:
        raise TypeError('data must be a contiguous bytes-like buffer') from exc
    if len(buf) < 0x28 or buf[:4] != b'iep3':
        raise ValueError('invalid or truncated NGP header')

    def require(start, size, label):
        if start < 0 or size > len(buf) - start:
            raise ValueError(f'{label} outside the NGP at {start:#x}')

    extents = [(0, 0x28, 'NGP header')]
    starts = {0}

    def region(start, size, label):
        require(start, size, label)
        if start in starts:
            raise ValueError(f'overlapping {label} at {start:#x}')
        extents.append((start, start + size, label))
        starts.add(start)

    def relative(at):
        delta, = struct.unpack_from('>i', buf, at)
        return at + delta if delta else None

    programs = []
    effect_count = emitter_count = 0
    root = relative(0x18)
    if root is not None:
        require(root, 4, 'effect root')
        effect_count, = struct.unpack_from('>H', buf, root)
        region(root, 4 + 4 * effect_count, 'effect root')
        for effect_index in range(effect_count):
            definition = relative(root + 4 + 4 * effect_index)
            if definition is None:
                raise ValueError(f'null effect definition at index {effect_index}')
            require(definition, 4, 'effect definition')
            effect_id, count = struct.unpack_from('>HB', buf, definition)
            region(definition, 4 + 4 * count, 'effect definition')
            emitter_count += count
            for emitter_index in range(count):
                emitter = relative(definition + 4 + 4 * emitter_index)
                if emitter is None:
                    raise ValueError(f'null emitter at effect index {effect_index}, emitter index {emitter_index}')
                region(emitter, 0x18, 'emitter')
                stride, count_a, count_b = struct.unpack_from('>HBB', buf, emitter)
                for group, slot, count in (('A', 8, count_a), ('B', 12, count_b),
                                           ('C', 16, 1), ('D', 20, 1)):
                    start = relative(emitter + slot)
                    if not count or (start is None and group in ('C', 'D')):
                        continue
                    if start is None:
                        raise ValueError(f'missing group {group} program at {emitter:#x}')
                    if start in starts:
                        raise ValueError(f'overlapping group {group} program at {start:#x}')
                    end = start
                    for _ in range(count):
                        require(end, 2, 'particle record header')
                        words = buf[end + 1]
                        if not words:
                            raise ValueError(f'zero particle record length at {end:#x}')
                        require(end, 4 * words, 'particle record')
                        end += 4 * words
                    region(start, end - start, 'group ' + group + ' program')
                    programs.append((group, stride, start, end - start, count, effect_id, emitter))

    previous_end = 0
    for start, end, label in sorted(extents):
        if start < previous_end:
            raise ValueError(f'overlapping {label} at {start:#x}')
        previous_end = end

    summaries = {group: Counter(_counts(), programs=0) for group in _GROUPS}
    details = []
    for group, stride, start, length, count, effect_id, emitter in programs:
        program = parse_particle_program(buf, group, stride, offset=start, length=length,
                                         record_count=count, include_records=include_records)
        summaries[group].update(program['counts'])
        summaries[group]['programs'] += 1
        if include_records:
            details.append({**program, 'effect_id': effect_id, 'emitter_offset': emitter})
    totals = Counter(_counts(), programs=0)
    for summary in summaries.values():
        totals.update(summary)
    result = {'effect_count': effect_count, 'emitter_count': emitter_count,
              'counts': dict(totals), 'groups': {group: dict(stats) for group, stats in summaries.items()}}
    if include_records:
        result['programs'] = details
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('file', type=Path, help='local program span or file containing it')
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--all', action='store_true', help='discover particle lists in a complete local NGP')
    mode.add_argument('--group', choices=_GROUPS, help='read one explicit program span')
    parser.add_argument('--stride', type=lambda value: int(value, 0))
    parser.add_argument('--offset', type=lambda value: int(value, 0))
    parser.add_argument('--length', type=lambda value: int(value, 0))
    parser.add_argument('--record-count', type=lambda value: int(value, 0))
    parser.add_argument('--records', action='store_true', help='include records, decoded fields and opaque ranges')
    args = parser.parse_args(argv)
    if args.all and any(value is not None for value in (args.stride, args.offset, args.length, args.record_count)):
        parser.error('--all discovers span metadata and cannot be combined with explicit span options')
    if args.group and args.stride is None:
        parser.error('--group requires --stride')
    try:
        data = args.file.read_bytes()
        if args.all:
            result = parse_ngp_particle_programs(data, include_records=args.records)
        else:
            result = parse_particle_program(data, args.group, args.stride,
                                            offset=args.offset or 0, length=args.length,
                                            record_count=args.record_count, include_records=args.records)
    except (OSError, ValueError) as exc:
        print(f'particle program: {exc}', file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
