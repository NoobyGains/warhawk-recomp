"""Audit PSARC VRAM companions and rebuild their DXT1 cubemaps from typed values."""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
from hashlib import file_digest, md5, sha256
import json
from pathlib import Path, PurePosixPath
import struct
import sys
import zlib


HEADER = struct.Struct(">4sI4s5I")
BLOCK = struct.Struct(">HHI")
COMPANIONS = (".ngp", ".ptr", ".vram")


def require(condition, message):
    if not condition:
        raise ValueError(message)


@dataclass(frozen=True)
class Member:
    offset: int
    size: int
    blocks: tuple[tuple[int, int], ...]


def read_member(stream, member):
    stream.seek(member.offset)
    output = bytearray()
    for packed, size in member.blocks:
        raw = stream.read(packed)
        require(len(raw) == packed, "truncated archive member")
        if packed != size:
            decoder = zlib.decompressobj()
            try:
                raw = decoder.decompress(raw, size + 1)
            except zlib.error as error:
                raise ValueError("invalid compressed archive block") from error
            require(decoder.eof and not decoder.unused_data, "invalid compressed block extent")
        require(len(raw) == size, "archive block size differs")
        output.extend(raw)
    require(len(output) == member.size, "archive member size differs")
    return bytes(output)


def catalogue(stream):
    """Verify the observed PSARC layout and recover member names from its manifest."""
    stream.seek(0)
    header = stream.read(HEADER.size)
    require(len(header) == HEADER.size, "truncated archive header")
    magic, version, codec, toc, stride, count, unit, flags = HEADER.unpack(header)
    require((magic, version, codec, stride, unit, flags) == (b"PSAR", 0x10002, b"zlib", 30, 65536, 2),
            "unsupported DLC PSARC layout")
    size = stream.seek(0, 2)
    require(count and HEADER.size + count * stride <= toc <= size
            and (toc - HEADER.size - count * stride) % 2 == 0, "invalid archive TOC extent")
    stream.seek(HEADER.size)
    table = stream.read(toc - HEADER.size)
    require(len(table) == toc - HEADER.size, "truncated archive TOC")
    lengths = [n or unit for n, in struct.iter_unpack(">H", table[count * stride:])]
    records, digests = [], []
    cursor, block_index = toc, 0
    for i in range(count):
        row = table[i * stride:(i + 1) * stride]
        first = int.from_bytes(row[16:20], "big")
        width = int.from_bytes(row[20:25], "big")
        address = int.from_bytes(row[25:30], "big")
        nblocks = (width + unit - 1) // unit
        require(address == cursor and first == block_index and first + nblocks <= len(lengths),
                f"invalid archive member extent at index {i}")
        blocks = tuple((lengths[first + j], min(unit, width - j * unit)) for j in range(nblocks))
        cursor += sum(packed for packed, _ in blocks)
        require(cursor <= size, f"archive member {i} runs past EOF")
        block_index += nblocks
        records.append(Member(address, width, blocks))
        digests.append(row[:16])
    require(cursor == size and block_index == len(lengths) and digests[0] == bytes(16),
            "archive TOC leaves unowned bytes or lacks a manifest")
    names = read_member(stream, records[0]).decode("utf-8").splitlines()
    require(len(names) == count - 1, "archive manifest count differs")
    members = {}
    for raw, record, expected in zip(names, records[1:], digests[1:]):
        name = raw.removeprefix("/")
        require(raw.startswith("/") and all(x and x not in (".", "..") for x in name.split("/"))
                and "\\" not in raw and ":" not in raw and name not in members, "invalid archive path")
        require(md5(raw.encode("utf-8"), usedforsecurity=False).digest() == expected,
                f"archive path digest differs for {name}")
        members[name] = record
    return members


def u32(data, offset):
    require(0 <= offset <= len(data) - 4, "truncated 32-bit field")
    return struct.unpack_from(">I", data, offset)[0]


def relative(data, offset):
    require(0 <= offset <= len(data) - 4, "truncated relative field")
    delta, = struct.unpack_from(">i", data, offset)
    result = offset + delta
    require(delta and 0 <= result < len(data), "invalid relative field")
    return result


def vram_sites(ngp, ptr, vram):
    require(len(ngp) >= 0x28 and ngp[:4] == b"iep3" and len(ptr) >= 16
            and (len(vram) == 90 or len(vram) >= 128),
            "truncated or invalid companion")
    require(not any(vram[4:16]) and not any(vram[90:128]), "nonzero VRAM header padding")
    ident, count, mapped, groups = struct.unpack_from(">4I", ptr)
    require(ident == u32(ngp, 8) == u32(vram, 0), "companion object IDs differ")
    require(groups == 0 and len(ptr) == 16 + 4 * (count + mapped), "unsupported PTR directory extent")
    sites = [p for p, in struct.iter_unpack(">I", ptr[16 + 4 * mapped:])]
    require(len(set(sites)) == count and all(p % 4 == 0 and p <= len(ngp) - 4 for p in sites),
            "duplicate or invalid VRAM relocation site")
    return {position: u32(ngp, position) for position in sites}


def cubemaps(ngp, sites):
    """Resolve only cube textures named by the native NGP texture directory."""
    table = relative(ngp, 0x10)
    count = u32(ngp, table)
    end = table + 4 + 4 * count
    require(end <= len(ngp), "truncated texture reference table")
    cubes = {}
    for at in range(table + 4, end, 4):
        desc = relative(ngp, at)
        require(desc + 0x3C <= len(ngp), "truncated texture descriptor")
        if ngp[desc + 8] or ngp[desc + 0x0B] != 6:
            continue
        fmt, width, height = ngp[desc], *struct.unpack_from(">HH", ngp, desc + 4)
        mips, field = ngp[desc + 0x0A], desc + 0x0C
        require(fmt == 6 and width == height and width and 1 <= mips <= width.bit_length(),
                "unsupported DXT1 cube shape")
        require(field in sites, "cube offset is absent from the VRAM relocation table")
        root = sites[field]
        shape = (width, mips)
        if root in cubes:
            require(cubes[root][0] == shape, "conflicting cube descriptors at one offset")
        else:
            cubes[root] = (shape, [])
        cubes[root][1].append(field)
    return cubes


def cube_roundtrip(vram, offset, width, mips, next_reference):
    require(width > 0 and 1 <= mips <= width.bit_length(), "invalid cube dimensions or mip count")
    lengths = []
    n = width
    for _ in range(mips):
        lengths.append(((n + 3) // 4) ** 2 * BLOCK.size)
        n = max(1, n // 2)
    chain = sum(lengths)
    stride = (chain + 127) & ~127
    end = offset + 5 * stride + chain
    contiguous_end = offset + 6 * chain
    require(offset >= 128 and offset % 128 == 0 and end <= len(vram), "invalid cube range")
    require(next_reference is None or next_reference >= end, "another relocation lies within the cube")
    require(next_reference is None or next_reference < len(vram), "next relocated resource lies at or beyond EOF")
    source, rebuilt = memoryview(vram), sha256()
    for face in range(6):
        cursor = offset + face * stride
        for size in lengths:
            values = json.loads(json.dumps(list(BLOCK.iter_unpack(source[cursor:cursor + size]))))
            output = b"".join(BLOCK.pack(*element) for element in values)
            require(output == source[cursor:cursor + size], "typed DXT1 blocks changed during replay")
            rebuilt.update(output)
            cursor += size
        if face < 5:
            pad = stride - chain
            require(not any(source[cursor:cursor + pad]), "nonzero padding between cube faces")
            rebuilt.update(bytes(pad))
    require(rebuilt.digest() == sha256(source[offset:end]).digest(), "cubemap hash differs after JSON replay")
    final_alignment = (end + 127) & ~127
    covered_tail = final_alignment - end if next_reference == final_alignment else 0
    if covered_tail:
        require(not any(source[end:final_alignment]), "nonzero padding before the next relocated resource")
    typed_spans = []
    tail_digest = sha256()
    for face in range(6):
        start = offset + face * stride
        tail = max(start, contiguous_end)
        if tail < start + chain:
            typed_spans.append([tail, start + chain])
            tail_digest.update(source[tail:start + chain])
    return {"vram_offset": offset, "width": width, "mips": mips, "faces": 6,
            "mip_data_bytes": lengths, "face_data_bytes": chain, "face_stride": stride,
            "typed_bytes": 6 * chain, "inter_face_padding_bytes": 5 * (stride - chain),
            "terminal_alignment_bytes": covered_tail, "extent": [offset, end],
            "contiguous_face_end": contiguous_end, "additional_typed_tail_spans": typed_spans,
            "additional_typed_tail_bytes": sum(stop - start for start, stop in typed_spans),
            "additional_typed_tail_sha256": tail_digest.hexdigest() if typed_spans else None,
            "json_only_exact": True}


def inspect_trio(ngp, ptr, vram):
    sites = vram_sites(ngp, ptr, vram)
    offsets = sorted({raw & ~3 for raw in sites.values()})
    cubes = []
    for offset, ((width, mips), fields) in sorted(cubemaps(ngp, sites).items()):
        following = next((off for off in offsets if off > offset), None)
        row = cube_roundtrip(vram, offset, width, mips, following)
        row["ngp_relocation_fields"] = fields
        cubes.append(row)
    return {"bytes": len(vram), "sha256": sha256(vram).hexdigest(), "ngp_sha256": sha256(ngp).hexdigest(),
            "ptr_sha256": sha256(ptr).hexdigest(), "vram_relocation_sites": len(sites), "cubemaps": cubes}


def audit(archives):
    rows, sources = [], []
    for key, path in sorted(archives.items()):
        with path.open("rb") as stream:
            archive_sha = file_digest(stream, "sha256").hexdigest()
            members = catalogue(stream)
            companion_names = {name for name in members if PurePosixPath(name).suffix in COMPANIONS}
            vram_names = sorted(name for name in companion_names if name.endswith(".vram"))
            require(vram_names, f"{key}: original DLC archive has no VRAM companions")
            accounted = set()
            for name in vram_names:
                stem = name.removesuffix(".vram")
                triple = [stem + extension for extension in COMPANIONS]
                require(set(triple) <= companion_names, f"{name}: missing NGP or PTR companion")
                accounted.update(triple)
                row = inspect_trio(*(read_member(stream, members[member]) for member in triple))
                rows.append({"archive": key, "path": key + "/" + name, **row})
            require(accounted == companion_names, f"{key}: unpaired companion")
            sources.append({"archive": key, "bytes": stream.seek(0, 2), "sha256": archive_sha,
                            "vram_paths": len(vram_names)})
    all_cubes = [cube for row in rows for cube in row["cubemaps"]]
    unique = {row["sha256"]: row["bytes"] for row in rows}
    counts = Counter(vram_paths=len(rows), unique_vram_files=len(unique), unique_vram_bytes=sum(unique.values()),
                     cube_json_rebuilds=len(all_cubes))
    counts["cube_typed_tail_bytes"] = sum(cube["additional_typed_tail_bytes"] for cube in all_cubes)
    counts["cube_terminal_alignment_bytes"] = sum(cube["terminal_alignment_bytes"] for cube in all_cubes)
    return {"schema_version": 1, "scope": "archive-companions-and-dxt1-cubemaps", "archives": sources,
            "counts": dict(counts), "members": rows}


def nonnegative(value):
    return type(value) is int and value >= 0


def receipt_index(rows, key):
    result = {row[key]: row for row in rows}
    require(len(result) == len(rows), f"duplicate receipt {key}")
    return result


def same_receipt_fields(observed, declared, fields, context):
    for key in fields:
        expected = observed[key]
        actual = declared[key]
        require(type(actual) is type(expected) and actual == expected, f"{context}: receipt {key} differs")


def verify_gaps(observed, declared):
    """Compare the profile's contiguous recovered tails to source-backed extents."""
    gaps = receipt_index(declared["recovered_cube_gaps"], "cube_start")
    cubes = {c["vram_offset"]: c for c in observed["cubemaps"]
             if c["additional_typed_tail_bytes"] and c["terminal_alignment_bytes"]}
    require(gaps.keys() == cubes.keys(), f"{observed['path']}: receipt cubemap gap list differs")
    for start, cube in cubes.items():
        gap = gaps[start]
        spans = cube["additional_typed_tail_spans"]
        end = cube["extent"][1]
        stop = end + cube["terminal_alignment_bytes"]
        stride, chain = cube["face_stride"], cube["face_data_bytes"]
        require(len(spans) == 1 and spans[0] == [cube["contiguous_face_end"], end],
                "receipt schema requires a contiguous recovered cubemap tail")
        same_receipt_fields({"cube_start": start, "descriptor_fields": cube["ngp_relocation_fields"],
                             "old_span": [spans[0][0], stop], "typed_data_span": spans[0], "padding_span": [end, stop],
                             "mip_bytes": cube["mip_data_bytes"], "face_data_bytes": chain, "face_stride": stride,
                             "face_padding": stride - chain, "face_starts": [start + i * stride for i in range(6)],
                             "decoded_data_sha256": cube["additional_typed_tail_sha256"]},
                            gap, ("cube_start", "descriptor_fields", "old_span", "typed_data_span", "padding_span",
                                  "mip_bytes", "face_data_bytes", "face_stride", "face_padding", "face_starts",
                                  "decoded_data_sha256"), observed["path"])
        require(len(gap["next_vertex_buffer"]) == 3, "invalid receipt next vertex buffer")
        address, size, kind = gap["next_vertex_buffer"]
        require(nonnegative(address) and address == stop and nonnegative(size) and 0 < size <= observed["bytes"] - stop
                and kind == "vertex_buffer", "invalid receipt next vertex buffer")
    return len(gaps)


def verify_receipt(report, expected):
    """Compare source identities, original cubemap boundaries and internally consistent strict claims."""
    require(type(expected.get("schema_version")) is int and expected["schema_version"] == 1,
            "unsupported whole-file receipt schema")
    archives = receipt_index(expected["archives"], "archive")
    members = receipt_index(expected["members"], "path")
    require(archives.keys() == {row["archive"] for row in report["archives"]}, "whole-file receipt archive names differ")
    require(members.keys() == {row["path"] for row in report["members"]}, "whole-file receipt member paths differ")
    for actual in report["archives"]:
        key = actual["archive"]
        same_receipt_fields(actual, archives[key], ("bytes", "sha256", "vram_paths"), key)
    partition = ("typed_bytes", "padding_bytes", "unknown_bytes", "opaque_fallback_bytes")
    totals = Counter(files=len(members), strict_json_files=len(members))
    unique = {}
    for actual in report["members"]:
        path = actual["path"]
        row = members[path]
        same_receipt_fields(actual, row, ("archive", "bytes", "sha256", "ngp_sha256", "ptr_sha256"), path)
        require(all(nonnegative(row[key]) for key in partition) and
                row["typed_bytes"] + row["padding_bytes"] == row["bytes"], f"{path}: invalid whole-file byte partition")
        require(row["json_only_exact"] is True and row["unknown_bytes"] == row["opaque_fallback_bytes"] == 0
                and row["rebuild_sha256"] == actual["sha256"], f"{path}: whole-file receipt lacks strict JSON rebuild")
        identity = row["sha256"]
        counts = tuple(row[key] for key in partition)
        require(unique.setdefault(identity, counts) == counts, "identical VRAM payloads disagree on their partition")
        totals["strict_json_bytes"] += row["bytes"]
        totals["cube_gaps_recovered"] += verify_gaps(actual, row)
        for key in partition:
            totals[key] += row[key]
    totals["unique_files"] = len(unique)
    require(sum(typed + padding for typed, padding, _, _ in unique.values()) == report["counts"]["unique_vram_bytes"],
            "receipt unique VRAM byte total differs")
    same_receipt_fields(totals, expected["counts"], totals, "aggregate")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--booster01", type=Path, required=True, help="Local original Omega Dawn PSARC")
    parser.add_argument("--booster02", type=Path, required=True, help="Local original Broken Mirror PSARC")
    parser.add_argument("--against", type=Path, help="Optional independently produced whole-file JSON receipt")
    args = parser.parse_args(argv)
    try:
        result = audit({"booster01": args.booster01, "booster02": args.booster02})
        if args.against:
            verify_receipt(result, json.loads(args.against.read_bytes()))
            result["matched_whole_file_receipt"] = True
    except (OSError, ValueError, KeyError, TypeError, AttributeError, struct.error) as error:
        print(str(error), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
