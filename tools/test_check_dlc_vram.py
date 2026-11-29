"""Synthetic coverage for the standalone DLC VRAM verifier."""

from hashlib import md5
from copy import deepcopy
from io import BytesIO
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
import zlib

from tools import check_dlc_vram as checker


ROOT = 128
CHAIN = 2744
STRIDE = 2816
NEXT = ROOT + 6 * STRIDE


def companions():
    ident = 0x10203040
    ngp = bytearray(160)
    ngp[:4] = b"iep3"
    struct.pack_into(">I", ngp, 8, ident)
    struct.pack_into(">i", ngp, 0x10, 0x20)
    struct.pack_into(">Ii", ngp, 0x30, 1, 0x0C)
    struct.pack_into(">B3xHH4BI", ngp, 0x40, 6, 64, 64, 0, 1, 7, 6, ROOT)
    struct.pack_into(">I", ngp, 0x90, NEXT)
    ptr = struct.pack(">6I", ident, 2, 0, 0, 0x4C, 0x90)
    vram = bytearray(NEXT + 8)
    struct.pack_into(">I", vram, 0, ident)
    vram[16:90] = b"a" * 74
    for face in range(6):
        for block in range(CHAIN // checker.BLOCK.size):
            checker.BLOCK.pack_into(vram, ROOT + STRIDE * face + block * checker.BLOCK.size,
                                    0x1459 + face, block, face * 1000 + block)
    vram[NEXT:] = b"next ref"
    return bytes(ngp), ptr, bytes(vram)


def archive(named):
    """Construct a synthetic PSARC with the flags advertised by the audited archives."""
    manifest = b"".join(f"/{name}\n".encode() for name, _ in named)
    records = [(None, manifest), *named]
    parts, indices = [], []
    for _, member in records:
        indices.append(len(parts))
        for at in range(0, len(member), 65536):
            block = member[at:at + 65536]
            packed = zlib.compress(block)
            parts.append(packed if len(packed) < len(block) else block)
    toc = checker.HEADER.size + 30 * len(records) + 2 * len(parts)
    index = 0
    cursor = toc
    rows = []
    for (name, raw), start in zip(records, indices):
        digest = md5(f"/{name}".encode(), usedforsecurity=False).digest() if name else bytes(16)
        rows.append(digest + start.to_bytes(4, "big") + len(raw).to_bytes(5, "big") + cursor.to_bytes(5, "big"))
        while index < start + (len(raw) + 65535) // 65536:
            cursor += len(parts[index])
            index += 1
    header = checker.HEADER.pack(b"PSAR", 0x10002, b"zlib", toc, 30, len(records), 65536, 2)
    lengths = b"".join(struct.pack(">H", len(part) % 65536) for part in parts)
    return header + b"".join(rows) + lengths + b"".join(parts)


def changed(data, offset, byte):
    return data[:offset] + bytes([byte]) + data[offset + 1:]


class DlcVramTest(unittest.TestCase):
    def test_typed_cubemap_keeps_last_face_and_proves_padding(self):
        row = checker.inspect_trio(*companions())
        self.assertEqual(row["vram_relocation_sites"], 2)
        cube, = row["cubemaps"]
        self.assertEqual(cube["mip_data_bytes"], [2048, 512, 128, 32, 8, 8, 8])
        self.assertEqual(cube["extent"], [ROOT, NEXT - 72])
        self.assertEqual(cube["additional_typed_tail_bytes"], 360)
        self.assertEqual(cube["terminal_alignment_bytes"], 72)
        self.assertEqual(cube["inter_face_padding_bytes"], 360)
        self.assertTrue(cube["json_only_exact"])

    def test_rejects_nonzero_padding(self):
        ngp, ptr, vram = companions()
        for address, message in ((4, "header padding"), (ROOT + CHAIN, "between cube faces"),
                                 (NEXT - 1, "before the next relocated resource")):
            with self.subTest(address=address), self.assertRaisesRegex(ValueError, message):
                checker.inspect_trio(ngp, ptr, changed(vram, address, 0x29))

    def test_small_faces_count_only_payload_past_contiguous_end(self):
        small = bytearray(ROOT + 5 * 128 + 8)
        for face in range(6):
            checker.BLOCK.pack_into(small, ROOT + face * 128, face, 0, 0)
        cube = checker.cube_roundtrip(small, ROOT, 4, 1, None)
        self.assertEqual(cube["contiguous_face_end"], ROOT + 48)
        self.assertEqual(cube["additional_typed_tail_bytes"], 40)

    def test_rejects_impossible_shape_and_overlapping_reference(self):
        ngp, ptr, vram = companions()
        with self.assertRaisesRegex(ValueError, "cube shape"):
            checker.inspect_trio(changed(ngp, 0x4A, 8), ptr, vram)
        with self.assertRaisesRegex(ValueError, "invalid cube range"):
            checker.inspect_trio(ngp, ptr, vram[:NEXT - 73])
        with self.assertRaisesRegex(ValueError, "another relocation lies within"):
            checker.inspect_trio(ngp[:0x90] + struct.pack(">I", NEXT - 128) + ngp[0x94:], ptr, vram)

    def test_declines_unanchored_terminal_padding(self):
        ngp, ptr, vram = companions()
        ptr = ptr[:7] + b"\x01" + ptr[8:20]
        cube, = checker.inspect_trio(ngp, ptr, changed(vram, NEXT - 1, 0x29))["cubemaps"]
        self.assertEqual(cube["terminal_alignment_bytes"], 0)

    def test_rejects_eof_relocation_as_following_resource(self):
        ngp, ptr, vram = companions()
        with self.assertRaisesRegex(ValueError, "resource lies at or beyond EOF"):
            checker.inspect_trio(ngp, ptr, vram[:NEXT])

    def test_verifies_archive_members_and_whole_file_receipt(self):
        pairs = list(zip(("db/synthetic" + ext for ext in checker.COMPANIONS), companions()))
        synthetic = archive(pairs)
        with TemporaryDirectory() as directory:
            root = Path(directory)
            paths = {name: root / (name + ".psarc") for name in ("booster01", "booster02")}
            for path in paths.values():
                path.write_bytes(synthetic)
            report = checker.audit(paths)
            self.assertEqual(report["counts"]["vram_paths"], 2)
            self.assertEqual(report["counts"]["unique_vram_files"], 1)
            self.assertEqual(report["counts"]["cube_json_rebuilds"], 2)
            typed, padding = NEXT + 8 - 482, 482
            strict = {**report,
                      "counts": dict(files=2, unique_files=1, strict_json_files=2, strict_json_bytes=2 * (NEXT + 8),
                                     typed_bytes=2 * typed, padding_bytes=2 * padding, unknown_bytes=0,
                                     opaque_fallback_bytes=0, cube_gaps_recovered=2),
                      "members": [dict(row, json_only_exact=True, typed_bytes=typed, padding_bytes=padding,
                                       unknown_bytes=0, opaque_fallback_bytes=0, rebuild_sha256=row["sha256"],
                                       recovered_cube_gaps=[dict(cube_start=ROOT, descriptor_fields=[0x4C],
                                                                old_span=[ROOT + 6 * CHAIN, NEXT],
                                                                typed_data_span=[ROOT + 6 * CHAIN, NEXT - 72],
                                                                padding_span=[NEXT - 72, NEXT],
                                                                mip_bytes=[2048, 512, 128, 32, 8, 8, 8],
                                                                face_data_bytes=CHAIN, face_padding=72, face_stride=STRIDE,
                                                                face_starts=[ROOT + i * STRIDE for i in range(6)],
                                                                decoded_data_sha256=row["cubemaps"][0][
                                                                    "additional_typed_tail_sha256"],
                                                                next_vertex_buffer=[NEXT, 8, "vertex_buffer"])])
                                  for row in report["members"]]}
            checker.verify_receipt(report, strict)
            for key, value, error in (("opaque_fallback_bytes", 1, "strict JSON rebuild"),
                                      ("typed_bytes", -1, "whole-file byte partition"),
                                      ("typed_bytes", True, "whole-file byte partition"),
                                      ("typed_bytes", 1, "whole-file byte partition"),
                                      ("recovered_cube_gaps", [], "gap list differs"),
                                      ("rebuild_sha256", "0" * 64, "strict JSON rebuild")):
                malformed = deepcopy(strict)
                malformed["members"][0][key] = value
                with self.subTest(key=key, value=value), self.assertRaisesRegex(ValueError, error):
                    checker.verify_receipt(report, malformed)
            malformed = deepcopy(strict)
            malformed["members"][0]["recovered_cube_gaps"][0]["padding_span"][0] -= 1
            with self.assertRaisesRegex(ValueError, "padding_span differs"):
                checker.verify_receipt(report, malformed)
            malformed = deepcopy(strict)
            malformed["archives"].insert(0, dict(strict["archives"][0], sha256="0" * 64))
            with self.assertRaisesRegex(ValueError, "duplicate receipt archive"):
                checker.verify_receipt(report, malformed)
            for key, value in (("unique_files", True), ("typed_bytes", 1), ("strict_json_bytes", 1)):
                malformed = deepcopy(strict)
                malformed["counts"][key] = value
                with self.subTest(key=key), self.assertRaisesRegex(ValueError, f"aggregate: receipt {key} differs"):
                    checker.verify_receipt(report, malformed)

    def test_rejects_undigested_paths_and_unowned_archive_tail(self):
        raw = archive([("case.txt", b"hello" * 4)])
        with self.assertRaisesRegex(ValueError, "path digest"):
            checker.catalogue(BytesIO(changed(raw, checker.HEADER.size + 30, raw[checker.HEADER.size + 30] ^ 1)))
        with self.assertRaisesRegex(ValueError, "unowned bytes"):
            checker.catalogue(BytesIO(raw + b"extra"))

    def test_rejects_incomplete_and_patch_only_archives(self):
        ngp, _, vram = companions()
        with TemporaryDirectory() as directory:
            path = Path(directory) / "source.psarc"
            path.write_bytes(archive([("some.hud", b"content")]))
            with self.assertRaisesRegex(ValueError, "has no VRAM companions"):
                checker.audit({"booster01": path})
            path.write_bytes(archive([("case.ngp", ngp), ("case.vram", vram)]))
            with self.assertRaisesRegex(ValueError, "missing NGP or PTR"):
                checker.audit({"booster01": path})


if __name__ == "__main__":
    unittest.main()
