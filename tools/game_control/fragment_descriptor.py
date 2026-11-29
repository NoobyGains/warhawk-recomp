"""Read an on-disk NGP fragment descriptor, without loading shader microcode.

Offsets inside the descriptor are relative to its start. The number of input
pairs is stored in the owning NGP program record, not in this descriptor.
Name and input meanings are based on observed data; no game reader is known.
"""

from dataclasses import dataclass
import struct


@dataclass(frozen=True)
class FragmentDescriptor:
    offset: int
    end: int  # exclusive absolute offset in the supplied byte buffer
    ucode_size: int
    texcoord_centroid_mask: int
    texcoord_2d_mask: int
    shader_control: int
    program_offset: int  # on-disk VRAM offset/fixup, not the microcode
    ucode_offset: int  # on disk: relative offset to the name
    patch_offsets: tuple[int, ...]
    patch_slots: tuple[tuple[int, ...], ...]
    name: str
    inputs: tuple[tuple[int, int], ...]


def parse_fragment_descriptor(data, offset, input_count, *, limit=None):
    """Parse and validate one on-disk descriptor from a bytes-like NGP.

    ``limit`` is an optional exclusive absolute bound for this descriptor. If
    omitted, parsing is bounded by the buffer, which cannot by itself rule out
    a malformed name or input tail consuming bytes of an adjacent structure.
    Raises ValueError for invalid structure and TypeError for wrong arguments.
    Slot and vertex-register checks reflect the surveyed 01.50 corpus and may
    reject other variants. This does not prove that a slot identifies a
    constant instruction in VRAM or that an observed metadata field is used.
    """
    if type(offset) is not int or type(input_count) is not int:
        raise TypeError('offset and input_count must be integers')
    if limit is not None and type(limit) is not int:
        raise TypeError('limit must be an integer')
    try:
        buf = memoryview(data).cast('B')
    except (TypeError, ValueError) as exc:
        raise TypeError('data must be a contiguous bytes-like buffer') from exc
    if limit is None:
        limit = len(buf)
    if offset < 0 or not 0 <= input_count <= 255 or not offset <= limit <= len(buf):
        raise ValueError('invalid descriptor bounds or input count')

    def require(pos, length, what):
        if pos < offset or length < 0 or pos > limit or length > limit - pos:
            raise ValueError(f'truncated {what}')

    def zero(start, end, what):
        require(start, end - start, what)
        if any(buf[start:end]):
            raise ValueError(f'nonzero {what}')

    require(offset, 0x18, 'header')
    size, centroid, tex2d, control, program, name_offset, count = struct.unpack_from('>IHHIIII', buf, offset)
    if size == 0 or size % 16:
        raise ValueError('fragment microcode size must be a positive multiple of 16')
    table = offset + 0x18
    require(table, count * 4, 'patch-offset table')
    offsets = tuple(struct.unpack_from('>I', buf, table + i * 4)[0] for i in range(count))
    cursor = table + 4 * count
    records = []
    for relative in offsets:
        if offset + relative != cursor:
            raise ValueError('patch records must be contiguous and ordered')
        require(cursor, 2, 'patch slot count')
        nslots = struct.unpack_from('>H', buf, cursor)[0]
        require(cursor + 2, nslots * 2, 'patch slots')
        slots = tuple(struct.unpack_from('>H', buf, cursor + 2 + i * 2)[0] for i in range(nslots))
        if any(slot == 0 or (slot + 1) * 16 > size for slot in slots):
            raise ValueError('patch slot outside the declared microcode size')
        records.append(slots)
        cursor += 2 + nslots * 2
    aligned = (cursor - offset + 15) & ~15
    if name_offset != aligned:
        raise ValueError('name offset does not follow aligned patch records')
    name_start = offset + name_offset
    zero(cursor, name_start, 'patch padding')
    require(name_start, 1, 'name')
    nul_at = next((i for i in range(name_start, limit) if buf[i] == 0), None)
    if nul_at is None or nul_at == name_start:
        raise ValueError('missing or empty descriptor name')
    try:
        name = bytes(buf[name_start:nul_at]).decode('ascii')
    except UnicodeDecodeError as exc:
        raise ValueError('descriptor name is not ASCII') from exc
    name_end = nul_at + 1
    input_start = offset + ((name_end - offset + 3) & ~3)
    zero(name_end, input_start, 'name padding')
    input_end = input_start + 2 * input_count
    require(input_start, 2 * input_count, 'vertex input pairs')
    inputs = tuple((buf[input_start + i * 2], buf[input_start + i * 2 + 1]) for i in range(input_count))
    if any(reg >= 16 for _, reg in inputs):
        raise ValueError('vertex input register exceeds RSX register range')
    end = offset + ((input_end - offset + 3) & ~3)
    zero(input_end, end, 'input padding')
    return FragmentDescriptor(offset, end, size, centroid, tex2d, control, program,
                              name_offset, offsets, tuple(records), name, inputs)
