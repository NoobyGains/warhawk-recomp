"""Read a PS3 disc or update folder's identity and hash its EBOOT.BIN."""

import argparse
import hashlib
import json
import struct
from pathlib import Path

HEADER = struct.Struct("<4sIIII")
INDEX = struct.Struct("<HHIII")


def read_sfo(path):
    data = path.read_bytes()
    if len(data) < HEADER.size:
        raise ValueError(f"{path}: truncated SFO header")
    magic, _, keys, values, count = HEADER.unpack_from(data)
    if magic != b"\0PSF" or not HEADER.size + count * INDEX.size <= keys <= values <= len(data):
        raise ValueError(f"{path}: invalid SFO header")

    fields = {}
    for index in range(count):
        key_offset, fmt, size, capacity, value_offset = INDEX.unpack_from(
            data, HEADER.size + index * INDEX.size
        )
        key_start = keys + key_offset
        key_end = data.find(b"\0", key_start, values)
        value_start = values + value_offset
        if key_end <= key_start or size > capacity or value_start + capacity > len(data):
            raise ValueError(f"{path}: invalid SFO entry {index}")
        key = data[key_start:key_end].decode("ascii")
        if fmt == 0x0204:
            fields[key] = data[value_start:value_start + size].split(b"\0", 1)[0].decode("utf-8")
    return fields


def inspect_build(root):
    disc = root / "PS3_GAME"
    payload = disc if disc.is_dir() else root
    sfo = payload / "PARAM.SFO"
    eboot = payload / "USRDIR" / "EBOOT.BIN"
    fields = read_sfo(sfo)
    if not fields.get("TITLE_ID"):
        raise ValueError(f"{sfo}: missing TITLE_ID")
    with eboot.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    return {
        "root": str(root),
        "TITLE_ID": fields["TITLE_ID"],
        "CATEGORY": fields.get("CATEGORY"),
        "APP_VER": fields.get("APP_VER"),
        "VERSION": fields.get("VERSION"),
        "eboot": {"bytes": eboot.stat().st_size, "sha256": digest},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("roots", metavar="FOLDER", type=Path, nargs="+")
    args = parser.parse_args()
    try:
        builds = [inspect_build(path) for path in args.roots]
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(builds, indent=2))


if __name__ == "__main__":
    main()
