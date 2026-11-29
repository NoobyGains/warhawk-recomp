"""Read the observed on-disk NGP vertex-program structure.

This handles the 01.50 corpus layout, not RSX instruction semantics. The
caller supplies the adjacent fragment descriptor offset to bound the program.
"""
from dataclasses import dataclass
import struct


@dataclass(frozen=True)
class VertexProgram:
    offset: int
    end: int
    instruction_count: int
    start_slot: int
    input_mask: int
    mask_08: int  # precise roles not established here
    mask_0c: int
    microcode_offset: int
    constant_registers: tuple[int, ...]
    constant_words: tuple[tuple[int, int, int, int], ...]
    instructions: tuple[tuple[int, int, int, int], ...]
    tail_offset: int
    tail_entries: tuple[int, ...]  # observed offsets from the microcode start
    bri_instruction_offsets: tuple[int, ...]  # decoded scalar opcode 9 only
    tail_matches_bri: bool  # corpus observation, not a proven runtime use
    claims: tuple[tuple[str, int, int], ...]  # absolute half-open ranges


def parse_vertex_program(data, offset, fragment_offset):
    """Return a structural program record; raise ValueError if malformed.

    ``fragment_offset`` is the exclusive end from the owning NGP program
    record, not discovered by scanning. Padding/gap contents remain opaque.
    Tail presence is a data-derived 01.50 rule, not a proven runtime read.
    """
    if type(offset) is not int or type(fragment_offset) is not int:
        raise TypeError('offset and fragment_offset must be integers')
    try:
        buf = memoryview(data).cast('B')
    except (TypeError, ValueError) as exc:
        raise TypeError('data must be a contiguous bytes-like buffer') from exc
    if offset < 0 or not offset <= fragment_offset <= len(buf):
        raise ValueError('invalid program bounds')

    def require(pos, length, what):
        if pos < offset or length < 0 or pos > fragment_offset or length > fragment_offset - pos:
            raise ValueError(f'truncated {what}')

    require(offset, 24, 'vertex header')
    count, start, input_mask, mask_08, mask_0c, tail_at, code_at, tail_count, nconst = struct.unpack_from(
        '>HHIIIHHHH', buf, offset)
    if not 1 <= count <= 512 or start + count > 512:
        raise ValueError('unsupported vertex instruction count')
    register_end = offset + 24 + 4 * nconst
    require(offset + 24, 4 * nconst, 'constant registers')
    registers = tuple(struct.unpack_from('>I', buf, offset + 24 + 4 * i)[0] for i in range(nconst))
    constant_at = offset + ((nconst * 4 + 0x27) & ~15)
    code = offset + code_at
    if code_at % 16:
        raise ValueError('vertex microcode offset is not 16-byte aligned')
    if code < register_end or (nconst and constant_at < register_end):
        raise ValueError('overlapping vertex header and variable tables')
    if nconst:
        require(constant_at, 16 * nconst, 'constant vectors')
        if constant_at + 16 * nconst > code:
            raise ValueError('constant vectors overlap vertex microcode')
    require(code, 16 * count, 'vertex microcode')
    code_end = code + 16 * count
    if tail_count == 0:
        if tail_at != 0 or code_end != fragment_offset:
            raise ValueError('invalid absent vertex tail')
    elif tail_count in (2, 4):
        if offset + tail_at != code_end or code_end + 2 * tail_count != fragment_offset:
            raise ValueError('invalid vertex tail position or extent')
    else:
        raise ValueError('unsupported vertex tail entry count')
    tail = tuple(struct.unpack_from('>H', buf, code_end + 2 * i)[0] for i in range(tail_count))
    if (any(v % 16 or v >= 16 * count for v in tail)
            or any(a >= b for a, b in zip(tail, tail[1:]))):
        raise ValueError('vertex tail entries must be increasing, aligned and in instruction extent')
    constants = tuple(struct.unpack_from('>4I', buf, constant_at + 16 * i) for i in range(nconst))
    instructions = tuple(struct.unpack_from('>4I', buf, code + 16 * i) for i in range(count))
    bri = tuple(16 * i for i, words in enumerate(instructions) if words[1] >> 27 == 9)
    claims = [('header', offset, offset + 24), ('constant_registers', offset + 24, register_end)]
    if nconst:
        claims.append(('opaque_gap', register_end, constant_at))
        claims.append(('constant_vectors', constant_at, constant_at + 16 * nconst))
        gap_start = constant_at + 16 * nconst
    else:
        gap_start = register_end
    claims.extend([('opaque_gap', gap_start, code), ('microcode', code, code_end),
                   ('tail', code_end, fragment_offset)])
    return VertexProgram(offset, fragment_offset, count, start, input_mask, mask_08, mask_0c,
                         code_at, registers, constants, instructions, tail_at, tail, bri, tail == bri, tuple(claims))
