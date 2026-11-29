"""Check local .loc tables and verify a typed, byte-identical rebuild.

    python -I tools/check_loc.py path/to/table.loc [path/to/another.loc ...]

The tool reports only file names, aggregate counts and errors. It reads local
files supplied by the caller and never writes reconstructed data.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from struct import Struct
import sys


COUNT = Struct(">I")
GROUP = Struct(">8si")
ENTRY = Struct(">Ii")
Group = tuple[bytes, list[tuple[int, str]]]


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def parse(data: bytes) -> list[Group]:
    require(len(data) >= COUNT.size, "missing group count")
    group_count, = COUNT.unpack_from(data)
    directory_end = COUNT.size + GROUP.size * group_count
    require(directory_end <= len(data), "truncated directory")
    cursor = directory_end
    tables = []
    previous_name = b""
    for position in range(COUNT.size, directory_end, GROUP.size):
        name_field, displacement = GROUP.unpack_from(data, position)
        name, terminator, fill = name_field.partition(b"\0")
        require(terminator and name > previous_name and not any(fill), "invalid group name or order")
        require(all(0x21 <= byte <= 0x7E for byte in name), "group name is not printable ASCII")
        previous_name = name
        require(position + GROUP.size - 4 + displacement == cursor, "group pointer does not match table")
        require(cursor + COUNT.size <= len(data), "missing entry count")
        entry_count, = COUNT.unpack_from(data, cursor)
        start = cursor + COUNT.size
        cursor = start + ENTRY.size * entry_count
        require(cursor <= len(data), "truncated entry table")
        entries = []
        previous_id = -1
        for record in range(start, cursor, ENTRY.size):
            identifier, relative = ENTRY.unpack_from(data, record)
            require(identifier > previous_id, "entry identifiers are not strictly ordered")
            previous_id = identifier
            entries.append((identifier, record + ENTRY.size - 4 + relative))
        tables.append((name, entries))

    parsed = []
    for name, entries in tables:
        values = []
        for identifier, target in entries:
            require(target == cursor, "string pointer overlaps or skips its pool position")
            end = cursor
            while end + 2 <= len(data) and data[end:end + 2] != b"\0\0":
                end += 2
            require(end + 2 <= len(data), "missing string terminator")
            value = data[cursor:end].decode("utf-16-be")
            values.append((identifier, value))
            cursor = end + 2
        parsed.append((name, values))
    require(cursor == len(data), "unclaimed trailing bytes")
    return parsed


def rebuild(groups: list[Group]) -> bytes:
    directory = bytearray(COUNT.pack(len(groups)))
    tables = bytearray()
    strings = bytearray()
    table_start = COUNT.size + GROUP.size * len(groups)
    pool_start = table_start + sum(COUNT.size + ENTRY.size * len(entries) for _, entries in groups)
    for name, entries in groups:
        pointer = len(directory) + GROUP.size - 4
        directory += GROUP.pack(name, table_start + len(tables) - pointer)
        tables += COUNT.pack(len(entries))
        for identifier, text in entries:
            pointer = table_start + len(tables) + ENTRY.size - 4
            tables += ENTRY.pack(identifier, pool_start + len(strings) - pointer)
            strings += text.encode("utf-16-be") + b"\0\0"
    return bytes(directory + tables + strings)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate and rebuild .loc tables in memory.")
    parser.add_argument("paths", nargs="+", type=Path)
    args = parser.parse_args(argv)
    failures = 0
    for path in args.paths:
        try:
            blob = path.read_bytes()
            groups = parse(blob)
            require(rebuild(groups) == blob, "typed rebuild differs")
        except UnicodeError:
            # UnicodeDecodeError can expose bytes from the source text.
            print(f"{path.name}: invalid UTF-16BE string", file=sys.stderr)
            failures += 1
        except OSError as error:
            print(f"{path.name}: {error.strerror or 'unable to read file'}", file=sys.stderr)
            failures += 1
        except ValueError as error:
            print(f"{path.name}: {error}", file=sys.stderr)
            failures += 1
        else:
            strings = sum(len(entries) for _, entries in groups)
            print(f"{path.name}: valid, {len(blob)} bytes, {len(groups)} groups, {strings} strings")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
