"""Read a small, read-only set of Warhawk 01.50 aircraft control flags.

WHPREF contains private and unrelated profile data. This module reads the
supported Controller Config records but returns only aircraft control flags;
it never emits source paths, other sections, or record values outside that
allowlist. It writes no files and never follows a save-data sidecar.
"""

from __future__ import annotations

import hashlib
import math
import struct
from pathlib import Path


PINNED_ELF_SHA256 = "f8da164d6a2b5baf9b71f5b8cad3f8d1cec01ec6be182f093cf59babe5d520ab"
WHPREF_MAGIC = b"TwkBin\0\0"
WHPREF_SIZE = 65_536
CONTROL_TAG = 9
CONTROL_RECORD_SIZE = 20
MODE_NAMES = ("character", "ground_vehicle", "aircraft_flight", "aircraft_hover")
SAVE_DIRECTORY = "BCES00008-AUTO-"
__all__ = ["extract_control_flags", "read_supported_profile"]


class UnknownProfile(ValueError):
    """The input is outside the one supported version or save layout."""


def sha256(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _control_records(data: bytes) -> list[bytes]:
    if len(data) != WHPREF_SIZE or data[:8] != WHPREF_MAGIC:
        raise UnknownProfile("unrecognized WHPREF envelope")

    pos = 8
    records: list[bytes] = []
    terminated = False
    while pos + 4 <= len(data):
        tag, size = struct.unpack_from("<HH", data, pos)
        pos += 4
        if tag == 0xFFFF:
            if size != 0xFFFF:
                raise UnknownProfile("invalid WHPREF terminator")
            terminated = True
            break
        if pos + size > len(data):
            raise UnknownProfile("WHPREF section exceeds file")
        if tag == CONTROL_TAG:
            payload = data[pos:pos + size]
            if len(payload) != CONTROL_RECORD_SIZE:
                raise UnknownProfile("unrecognized Controller Config record size")
            records.append(payload)
        pos += size

    if not terminated or any(data[pos:]):
        raise UnknownProfile("missing terminator or nonzero WHPREF tail")
    if len(records) != 4:
        raise UnknownProfile("unexpected Controller Config record count")
    if [record[0] for record in records] != [0, 1, 2, 3]:
        raise UnknownProfile("unexpected Controller Config mode indices")
    return records


def _decode_record(mode: int, record: bytes) -> dict[str, object]:
    flags = tuple(record[1:6])
    if any(value not in (0, 1) for value in flags + tuple(record[18:20])):
        raise UnknownProfile("unexpected Controller Config flag value")

    floats = struct.unpack_from("<fff", record, 6)
    if any(not math.isfinite(value) for value in floats):
        raise UnknownProfile("non-finite Controller Config float")

    result: dict[str, object] = {
        "mode": MODE_NAMES[mode],
        "motion_sensor_enabled": bool(record[1]),
        "invert_lr": bool(record[2]),
        "invert_ud": bool(record[3]),
        "swap_analog_sticks": bool(record[19]),
    }
    if mode == 2:
        result["pro_flight"] = bool(record[4])
    elif mode == 3:
        # UI option R2 Ascend is stored as the complement of byte +5.
        result["r2_ascend"] = bool(record[5] ^ 1)
    return result


def extract_control_flags(data: bytes, paired_elf_sha256: str) -> dict[str, object]:
    """Extract only aircraft flags from bytes paired with the pinned ELF.

    This byte-oriented API is intended for explicit synthetic fixtures and
    callers that already verified the paired executable digest.
    """
    if not isinstance(data, bytes):
        return {"status": "unknown", "reason": "input must be bytes"}
    if paired_elf_sha256 != PINNED_ELF_SHA256:
        return {"status": "unknown", "reason": "unrecognized paired ELF version"}
    try:
        records = _control_records(data)
        modes = [_decode_record(index, records[index]) for index in (2, 3)]
    except UnknownProfile as exc:
        return {"status": "unknown", "reason": str(exc)}
    return {"status": "known", "modes": modes}


def _supported_profile_path(source: str | Path) -> Path:
    """Resolve only a WHPREF in the supported title-specific save layout."""
    original = Path(source)
    if any(_is_link_or_junction(part) for part in (original, *original.parents)):
        raise UnknownProfile("unsupported save layout")
    try:
        original = original.resolve(strict=True)
    except OSError:
        raise UnknownProfile("source unavailable") from None
    if original.is_dir():
        if original.name.lower() != "savedata":
            raise UnknownProfile("unsupported save layout")
        path = original / SAVE_DIRECTORY / "WHPREF"
    else:
        path = original
    # A caller may supply the parent `savedata` directory, so check the
    # appended title folder and WHPREF too; either may be a redirect.
    if any(_is_link_or_junction(part) for part in (path, *path.parents)):
        raise UnknownProfile("unsupported save layout")
    if path.name.upper() != "WHPREF" or path.parent.name.upper() != SAVE_DIRECTORY:
        raise UnknownProfile("unsupported save layout")
    if path.parent.parent.name.lower() != "savedata":
        raise UnknownProfile("unsupported save layout")
    return path


def _is_link_or_junction(path: Path) -> bool:
    if path.is_symlink():
        return True
    is_junction = getattr(path, "is_junction", None)
    return bool(is_junction and is_junction())


def inspect_profile(source: str | Path, elf_known: bool) -> dict[str, object]:
    """Read one supported save and return path-free, allowlisted fields."""
    if not elf_known:
        return {"status": "unknown", "reason": "unrecognized paired ELF version"}
    try:
        path = _supported_profile_path(source)
        with path.open("rb") as stream:
            data = stream.read(WHPREF_SIZE + 1)
        if len(data) != WHPREF_SIZE:
            raise UnknownProfile("unrecognized WHPREF envelope")
    except UnknownProfile as exc:
        return {"status": "unknown", "reason": str(exc)}
    except OSError:
        # OSError strings may include the owner's full path and account ID.
        return {"status": "unknown", "reason": "source unavailable"}
    return extract_control_flags(data, PINNED_ELF_SHA256)


def read_supported_profile(source: str | Path, paired_elf: str | Path) -> dict[str, object]:
    """Public path API: verify the paired ELF, read one supported save, redact paths."""
    try:
        elf_known = sha256(paired_elf) == PINNED_ELF_SHA256
    except OSError:
        elf_known = False
    return inspect_profile(source, elf_known)
