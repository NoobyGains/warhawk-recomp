"""Query static SCREAM global-bank cue/caller joins from a local evidence receipt.

This reports indexed, direct literal calls only. It does not establish playback.
"""

import argparse
import csv
import json
from pathlib import Path
import re


DEFAULT_ROOT = Path(__file__).resolve().parents[2]
RECEIPT = Path("work/team/resume-20261129/pass2-sound/global-direct-cues.tsv")
GUEST_C = Path("work/re/full-pass/decomp/c")
ADDRESS = re.compile(r"(?:0[xX])?([0-9a-fA-F]{1,8})\Z")


def _caller(value):
    """Normalize a guest function entry address; unprefixed input is hexadecimal."""
    if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 0xFFFFFFFF:
        return f"0x{value:08X}"
    if not isinstance(value, str):
        raise ValueError("caller must be a 32-bit guest function address")
    match = ADDRESS.fullmatch(value.strip())
    if not match:
        raise ValueError("caller must be a 32-bit hexadecimal guest function address")
    return f"0x{int(match.group(1), 16):08X}"


def _index(row, field):
    if field not in row:
        return {"present": None, "index": None}
    raw = row[field]
    if raw is None or raw == "":
        return {"present": False, "index": None}
    try:
        value = int(raw)
    except ValueError:
        return {"present": None, "index": None}
    return {"present": True, "index": value} if value >= 0 else {"present": None, "index": None}


def _match(row, number, data_path, root):
    caller = row.get("function") or None
    line_raw = row.get("c_line") or ""
    try:
        line = int(line_raw)
    except ValueError:
        line = None
    source = root / GUEST_C / f"{caller}.c" if caller else None
    return {
        "cue": row.get("cue") or None,
        "caller": caller,
        "caller_name": row.get("function_name") or None,
        "elf_string": row.get("elf_string") or None,
        "disc": _index(row, "disc_index"),
        "update_0150": _index(row, "update_0150_index"),
        "receipt_row": {"path": str(data_path), "line": number},
        "guest_source": {"path": str(source) if source and source.is_file() else None,
                         "line": line if source and source.is_file() else None},
    }


def query(kind, value, *, root=DEFAULT_ROOT, data_path=None):
    """Return exact cue->caller or caller->cue matches from the validated TSV receipt.

    Missing TSVs yield status=missing. Blank index cells mean absent in that bank;
    missing index columns yield unknown presence. Caller is a guest function entry.
    """
    if kind not in ("cue", "caller"):
        raise ValueError("query kind must be cue or caller")
    if kind == "caller":
        value = _caller(value)
    elif not isinstance(value, str) or not value:
        raise ValueError("cue must be a nonempty, case-sensitive name")
    root = Path(root)
    path = Path(data_path) if data_path is not None else root / RECEIPT
    result = {
        "query": {"kind": kind, "value": value, "exact": True},
        "receipt": {"path": str(path), "status": "available" if path.is_file() else "missing"},
        "matches": [], "match_count": 0,
        "evidence_scope": "static direct literal global-bank call and bank-name join; playback unmeasured",
    }
    if not path.is_file():
        return result
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for number, row in enumerate(csv.DictReader(stream, delimiter="\t"), start=2):
            if kind == "cue":
                selected = row.get("cue") == value
            else:
                try:
                    selected = _caller(row.get("function")) == value
                except ValueError:
                    selected = False
            if selected:
                result["matches"].append(_match(row, number, path, root))
    result["match_count"] = len(result["matches"])
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="kind", required=True)
    for kind, help_text in (("cue", "list guest callers of one exact cue name"),
                            ("caller", "list cues at one guest function entry address")):
        command = commands.add_parser(kind, help=help_text)
        command.add_argument("value")
        command.add_argument("--data", type=Path, help="TSV receipt, for an alternate local corpus")
        command.add_argument("--root", type=Path, default=DEFAULT_ROOT, help="repository root")
    args = parser.parse_args(argv)
    result = query(args.kind, args.value, root=args.root, data_path=args.data)
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
