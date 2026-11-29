"""Summarize one caller-located NGP vertex/fragment descriptor pair.

Offsets and the input count must come from a trusted NGP program record.
Only aggregate facts are printed; shader names and instructions are omitted.
"""
import argparse
import json
from pathlib import Path
import struct

from .fragment_descriptor import parse_fragment_descriptor
from .vertex_program import parse_vertex_program


def _integer(text):
    try:
        return int(text, 0)
    except ValueError as exc:
        raise argparse.ArgumentTypeError('expected decimal or 0x-prefixed integer') from exc


def summarize(data, vp, fp, inputs, limit=None):
    vertex = parse_vertex_program(data, vp, fp)
    fragment = parse_fragment_descriptor(data, fp, inputs, limit=limit)
    return {
        'vertex': {
            'extent': [vertex.offset, vertex.end],
            'instruction_count': vertex.instruction_count,
            'constant_count': len(vertex.constant_registers),
            'tail_entry_count': len(vertex.tail_entries),
            'scalar_bri_count': len(vertex.bri_instruction_offsets),
            'tail_matches_bri': vertex.tail_matches_bri,
            'claims': [{'kind': kind, 'start': start, 'end': end} for kind, start, end in vertex.claims],
        },
        'fragment': {
            'extent': [fragment.offset, fragment.end],
            'ucode_size': fragment.ucode_size,
            'patch_record_count': len(fragment.patch_slots),
            'patch_slot_count': sum(map(len, fragment.patch_slots)),
            'input_count': len(fragment.inputs),
            'boundary': 'caller-supplied' if limit is not None else 'buffer-only',
        },
    }


def discover(data):
    """Enumerate pairs from an observed NGP header and its program records.

    All links are signed, self-relative and zero means absent. No scan for
    descriptor-shaped byte sequences is performed. Null pairs are counted;
    one-sided null pairs and invalid links fail validation.
    """
    buf = memoryview(data).cast('B')

    def need(at, size, label):
        if at < 0 or size < 0 or at > len(buf) or size > len(buf) - at:
            raise ValueError(f'truncated or out-of-range {label}')

    def rel(at, label):
        need(at, 4, label)
        delta = struct.unpack_from('>i', buf, at)[0]
        target = at + delta if delta else None
        if target is not None and not 0 <= target < len(buf):
            raise ValueError(f'out-of-range {label}')
        return target

    need(0, 0x28, 'NGP header')
    if bytes(buf[:4]) != b'iep3':
        raise ValueError('not an observed iep3 NGP')
    block = rel(0x14, 'program block link')
    if block is None:
        return {'program_records': 0, 'empty_programs': 0, 'pairs': []}
    need(block, 8, 'program block')
    count, materials = struct.unpack_from('>HH', buf, block)
    need(block + 8, materials * 4, 'material links')
    table = rel(block + 4, 'program table link')
    if table is None and count:
        raise ValueError('missing program table')
    if table is not None:
        need(table, count * 4, 'program table')
    pairs, empty = [], 0
    for index in range(count):
        record = rel(table + index * 4, 'program record link')
        if record is None:
            raise ValueError('null program record link')
        need(record, 0x2c, 'program record')
        vp = rel(record + 0x0c, 'vertex link')
        fp = rel(record + 0x10, 'fragment link')
        if vp is None and fp is None:
            empty += 1
            continue
        if vp is None or fp is None:
            raise ValueError('one-sided null shader pair')
        value = summarize(buf, vp, fp, buf[record])
        # Independent self-relative record links tie the decoded name and
        # input metadata to this record. They do not imply runtime use.
        name = rel(record + 8, 'shader name link')
        vertex_inputs = rel(record + 0x1c, 'vertex inputs link')
        fragment = parse_fragment_descriptor(buf, fp, buf[record])
        name_at = fp + fragment.ucode_offset
        inputs_at = fp + ((fragment.ucode_offset + len(fragment.name.encode('ascii')) + 1 + 3) & ~3)
        if name != name_at or vertex_inputs != inputs_at:
            raise ValueError('program metadata links disagree with descriptor')
        value['program_index'] = index
        value['program_record_offset'] = record
        pairs.append(value)
    return {'program_records': count, 'empty_programs': empty, 'pairs': pairs}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ngp', type=Path, help='Local NGP file (contents are not uploaded)')
    parser.add_argument('--all', action='store_true', help='Discover all program pairs from the NGP program table')
    parser.add_argument('--vp', type=_integer, help='Absolute vertex program offset')
    parser.add_argument('--fp', type=_integer, help='Absolute fragment descriptor offset')
    parser.add_argument('--inputs', type=_integer, help='Input count from owning program record')
    parser.add_argument('--fp-limit', type=_integer, help='Known exclusive end of fragment descriptor')
    args = parser.parse_args(argv)
    if args.all:
        if any(value is not None for value in (args.vp, args.fp, args.inputs, args.fp_limit)):
            parser.error('--all cannot be combined with explicit offsets or --fp-limit')
    elif any(value is None for value in (args.vp, args.fp, args.inputs)):
        parser.error('supply --all or all of --vp, --fp and --inputs')
    try:
        data = args.ngp.read_bytes()
        result = discover(data) if args.all else summarize(data, args.vp, args.fp, args.inputs, args.fp_limit)
    except (OSError, ValueError, TypeError) as exc:
        parser.exit(2, f'descriptor validation failed: {exc}\n')
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
