"""Compare loader imports with NIDs in the generated ps3recomp handler table."""

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

REGISTER = re.compile(r'^\s*ps3_hle_register\(\s*0x([a-f0-9]{1,8})[uU]?\s*,\s*"', re.I | re.M)
# ps3recomp documents the libvdec import library under cellVdec.
MODULE_STATUS_NAMES = {"libvdec": "cellVdec"}


def summarize_coverage(imports, registrations, module_status):
    if not isinstance(imports, list) or not imports:
        raise ValueError("expected a nonempty loader import array")
    registered = {int(nid, 16) for nid in REGISTER.findall(registrations)}
    statuses = {}
    for line in module_status.splitlines():
        if line.startswith("|"):
            parts = line.strip("|").split("|")
            if len(parts) >= 3:
                name, status = parts[0].strip(), parts[2].strip().strip("*")
                if status in {"Complete", "Partial", "Stubbed", "Not Started"}:
                    statuses[name] = status

    by_library = defaultdict(set)
    for row in imports:
        if not isinstance(row, dict):
            raise ValueError(f"invalid import row {row!r}")
        library = row.get("library")
        nid = row.get("nid")
        if not isinstance(library, str) or not library or not isinstance(nid, str):
            raise ValueError(f"invalid import row {row!r}")
        if not re.fullmatch(r"0x[0-9a-f]{1,8}", nid, re.I):
            raise ValueError(f"invalid NID {nid!r}")
        by_library[library].add(int(nid, 16))

    libraries = {}
    for library, nids in sorted(by_library.items()):
        missing = sorted(nids - registered)
        libraries[library] = {
            "total": len(nids),
            "covered": len(nids) - len(missing),
            "missing": missing,
            "status": statuses.get(MODULE_STATUS_NAMES.get(library, library), "Unlisted"),
        }
    return {
        "total": sum(row["total"] for row in libraries.values()),
        "covered": sum(row["covered"] for row in libraries.values()),
        "libraries": libraries,
    }


def render_report(result):
    covered, total = result["covered"], result["total"]
    lines = [
        "# Phase 0 HLE coverage",
        "",
        f"{covered}/{total} imported library and NID pairs have a generated registration ({covered / total:.1%}).",
        "Registration presence measures dispatch coverage. Individual handlers still require runtime verification.",
        "",
        "| Library | Module status | Registered | Missing NIDs |",
        "|---|---|---:|---|",
    ]
    for library, row in result["libraries"].items():
        missing = ", ".join(f"`0x{nid:08X}`" for nid in row["missing"])
        lines.append(f"| {library} | {row['status']} | {row['covered']}/{row['total']} | {missing or 'None'} |")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("imports", type=Path)
    parser.add_argument("registrations", type=Path)
    parser.add_argument("--module-status", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    try:
        result = summarize_coverage(
            json.loads(args.imports.read_text(encoding="utf-8-sig")),
            args.registrations.read_text(encoding="utf-8-sig"),
            args.module_status.read_text(encoding="utf-8-sig"),
        )
        args.out.write_text(render_report(result), encoding="utf-8")
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(f"{result['covered']}/{result['total']} registered. Report saved to {args.out}.")


if __name__ == "__main__":
    main()
