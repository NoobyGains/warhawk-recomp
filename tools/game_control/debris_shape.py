"""Inspect an observed Warhawk 01.50 NGP type-2 debris collision box.

Supply a descriptor offset from a local scene or debris-group walk. The
descriptor's signed self-relative link at +0x14 locates the box. Byte offsets
are absolute within the supplied member.

Axis lengths come directly from the encoded vectors, before any runtime
transforms. The zero header bytes and fourth vector are structural observations.
"""

import argparse
import json
import math
import mmap
from pathlib import Path
import struct


NGP_HEADER_SIZE = 0x28
DESCRIPTOR_SIZE = 0x18
SHAPE_LINK = 0x14
VECTOR_OFFSET = 0x10
ALIGNMENT = 16
TYPE2_BOX = struct.Struct(">H14x16f")


def parse_debris_shape(data, descriptor_offset):
    """Follow one caller-located descriptor and summarize its encoded type-2 box.

    Raises ValueError for a malformed or unsupported record and TypeError for
    invalid arguments. The caller supplies the descriptor's provenance. Axis
    extents are the Euclidean lengths of the stored XYZ vectors.
    """
    if type(descriptor_offset) is not int:
        raise TypeError("descriptor offset must be an integer")
    try:
        view = memoryview(data).cast("B")
    except (TypeError, ValueError) as exc:
        raise TypeError("data must be a contiguous bytes-like buffer") from exc
    with view:
        if len(view) < NGP_HEADER_SIZE or view[:4] != b"iep3":
            raise ValueError("expected an iep3 NGP header")
        descriptor_end = descriptor_offset + DESCRIPTOR_SIZE
        if descriptor_offset < NGP_HEADER_SIZE or descriptor_end > len(view):
            raise ValueError("descriptor is outside the NGP payload")
        if descriptor_offset % 4:
            raise ValueError("descriptor is not aligned to four bytes")

        link_offset = descriptor_offset + SHAPE_LINK
        relative, = struct.unpack_from(">i", view, link_offset)
        if relative == 0:
            raise ValueError("descriptor has no shape link")
        shape_offset = link_offset + relative
        shape_end = shape_offset + TYPE2_BOX.size
        if shape_offset < NGP_HEADER_SIZE or shape_end > len(view):
            raise ValueError("shape is outside the NGP payload")
        if shape_offset % ALIGNMENT:
            raise ValueError("shape is not aligned to sixteen bytes")
        if shape_offset < descriptor_end and descriptor_offset < shape_end:
            raise ValueError("shape overlaps its descriptor")

        shape_type, *vectors = TYPE2_BOX.unpack_from(view, shape_offset)
        if shape_type != 2:
            raise ValueError(f"unsupported debris shape type {shape_type}")
        if any(view[shape_offset + 2:shape_offset + VECTOR_OFFSET]):
            raise ValueError("unexpected nonzero bytes in the type-2 header")
        if not all(map(math.isfinite, vectors)):
            raise ValueError("non-finite value in a shape vector")
        if tuple(vectors[i] for i in (3, 7, 11, 15)) != (0.0, 0.0, 0.0, 1.0):
            raise ValueError("shape vectors do not have the observed affine w components")

    # The shape setter checks the type and reads the first three vectors.
    axes = [vectors[i:i + 3] for i in (0, 4, 8)]
    return {
        "schema": 1,
        "descriptor_offset": descriptor_offset,
        "link_field_offset": link_offset,
        "signed_displacement": relative,
        "shape_offset": shape_offset,
        "shape_size_bytes": TYPE2_BOX.size,
        "type": shape_type,
        "axes_xyz": axes,
        "axis_extent_lengths": [math.hypot(*axis) for axis in axes],
        "structural_fields": {
            "zero_header_bytes": VECTOR_OFFSET - 2,
            "fourth_vector": vectors[12:],
        },
        "descriptor_provenance": "caller_supplied",
    }


def _offset(text):
    try:
        return int(text, 0)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected a decimal or 0x-prefixed byte offset") from exc


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("member", type=Path, help="path to a local NGP file")
    parser.add_argument("--descriptor", type=_offset, required=True,
                        help="absolute byte offset of a known debris descriptor")
    args = parser.parse_args(argv)
    try:
        with args.member.open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as data:
            result = parse_debris_shape(data, args.descriptor)
    except (OSError, ValueError) as exc:
        parser.exit(2, f"debris shape validation failed: {exc}\n")
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
