"""Read a bounded NGP lighting property record or an object's SH coefficient slot."""

import argparse
from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
import struct


class FormatError(ValueError):
    """The selected offset does not hold a supported lighting layout."""


@dataclass(frozen=True)
class LightingProperty:
    key: str
    values: tuple[float, ...]


@dataclass(frozen=True)
class LightingRecord:
    start: int
    end: int
    properties: tuple[LightingProperty, ...]


@dataclass(frozen=True)
class SHConstants:
    start: int
    end: int
    vectors: tuple[tuple[float, ...], ...]


def span(offset, size, limit):
    if offset < 0 or size < 0 or offset > limit - size:
        raise FormatError(f"field at {offset:#x} exceeds its bound")


def zero_padding(data, start, stop):
    if any(data[start:stop]):
        raise FormatError(f"nonzero alignment bytes at {start:#x}")


def floats(data, offset, count, limit):
    span(offset, count * 4, limit)
    values = struct.unpack_from(f">{count}f", data, offset)
    if not all(map(math.isfinite, values)):
        raise FormatError(f"nonfinite lighting value at {offset:#x}")
    return values


def read_lighting_record(data: bytes, offset: int, end: int | None = None) -> LightingRecord:
    """Read property labels and float runs in a scene-lighting record at a known file offset."""
    limit = len(data) if end is None else end
    span(0, limit, len(data))
    span(offset, 16, limit)
    if offset % 4 or data[offset] != 0x16 or struct.unpack_from(">I", data, offset + 12)[0] != 444:
        raise FormatError("expected an aligned scene-lighting property record")
    zero_padding(data, offset + 2, offset + 4)
    cursor = offset + 16
    records = []
    while True:
        span(cursor, 2, limit)
        kind, count = data[cursor:cursor + 2]
        if kind == 0:
            stop = (cursor + 5) & ~3
            span(cursor, stop - cursor, limit)
            zero_padding(data, cursor + 2, stop)
            return LightingRecord(offset, stop, tuple(records))
        if (kind, count) != (2, 1):
            raise FormatError(f"expected a single property name at {cursor:#x}")
        cursor += 2
        span(cursor, 1, limit)
        size = data[cursor]
        span(cursor, size, limit)
        name = data[cursor + 1:cursor + size - 1]
        if size < 3 or data[cursor + size - 1] != 0 or not all(32 <= value <= 126 for value in name):
            raise FormatError(f"invalid property name at {cursor:#x}")
        cursor += size
        span(cursor, 2, limit)
        kind, count = data[cursor:cursor + 2]
        if kind != 1 or count == 0:
            raise FormatError(f"expected a numeric property run at {cursor:#x}")
        begin = (cursor + 5) & ~3
        values = floats(data, begin, count, limit)
        zero_padding(data, cursor + 2, begin)
        records.append(LightingProperty(name.decode("ascii"), values))
        cursor = begin + count * 4


def read_sh_constants(data: bytes, object_offset: int) -> SHConstants | None:
    """Read a terminal SH tag's nine float4 vectors within the object's declared template."""
    span(object_offset, 0x3C, len(data))
    if data[object_offset] != 8:
        raise FormatError("expected a scene object")
    template_site, tag_site = object_offset + 0x2C, object_offset + 0x38
    template_rel = struct.unpack_from(">i", data, template_site)[0]
    tag_rel = struct.unpack_from(">i", data, tag_site)[0]
    if not tag_rel:
        return None
    tag = tag_site + tag_rel
    span(tag, 4, len(data))
    kind, last, displacement = struct.unpack_from(">BBH", data, tag)
    if kind != 0x3A:
        return None
    if last != 1 or not template_rel:
        raise FormatError("expected a terminal SH tag and instance template")
    template = template_site + template_rel
    extent = struct.unpack_from(">H", data, object_offset + 0x22)[0]
    span(template, extent, len(data))
    start = template + displacement
    values = floats(data, start, 36, template + extent)
    return SHConstants(start, start + 144, tuple(values[i:i + 4] for i in range(0, 36, 4)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ngp", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--light-offset", type=lambda value: int(value, 0))
    mode.add_argument("--object-offset", type=lambda value: int(value, 0))
    args = parser.parse_args()
    try:
        data = args.ngp.read_bytes()
        if data[:4] != b"iep3":
            raise FormatError("expected an NGP container")
        if args.light_offset is not None:
            result = read_lighting_record(data, args.light_offset)
        else:
            result = read_sh_constants(data, args.object_offset)
    except (OSError, FormatError) as exc:
        parser.error(str(exc))
    print(json.dumps(asdict(result) if result is not None else None, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
