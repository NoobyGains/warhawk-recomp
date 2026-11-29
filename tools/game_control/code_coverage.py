"""Audit the saved Warhawk 01.50 code inventory and optional native event captures."""

import argparse
import csv
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

from .observe import native_records


DEFAULT_ROOT = Path(__file__).resolve().parents[2] / "work" / "re" / "full-pass"
DYNAMIC_CALLS = {"indirect", "virtual", "global-pointer", "pointer", "descriptor"}
OBSERVER_EVENTS = ("damage", "kill_credit", "pistol_shot")
FULL_DMA_NOTES = {
    "208": "depth-occlusion-dma.md", "209": "depth-occlusion-dma.md", "210": "depth-occlusion-dma.md",
    "217": "217-meshtrimmer.md",
}
PARTIAL_DMA_NOTES = {"212": "212-subdivision.md", "215": "215-DynamicGamma.md", "218": "218-SpringCloth.md"}


def _rows(root, relative, *columns):
    with (root / relative).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader((line for line in stream if line.strip() and not line.startswith("#")), delimiter="\t")
        missing = set(columns) - set(reader.fieldnames or ())
        if missing:
            raise ValueError(f"{relative} is missing columns: {', '.join(sorted(missing))}")
        for row in reader:
            if any(row[column] is None for column in columns):
                raise ValueError(f"short row in {relative} at input line {reader.line_num}")
            yield row


def _by_address(rows, field):
    result = {}
    for row in rows:
        address = int(row[field], 16)
        if address in result:
            raise ValueError(f"duplicate {field}: 0x{address:08X}")
        result[address] = row
    return result


def _count(rows, field):
    return dict(Counter(row[field].strip() or "unrecorded" for row in rows))


def _present(row, field):
    return row[field].strip() not in {"", "-", "?"}


def _described(row):
    return row["name_kind"] in {"real", "mechanical"} and _present(row, "purpose")


def _ppu(root, top):
    rows = _by_address(_rows(root, "functions.tsv", "address", "row_kind", "name", "name_kind", "purpose",
                             "name_confidence", "subsystem", "subsystem_confidence", "insns"), "address")
    comparison = _by_address(_rows(root, "decomp/ghidra-vs-table.tsv", "address", "status"), "address")
    indexed = {address for address, row in comparison.items() if row["status"] != "missing-in-ghidra"}
    entries = {address: row for address, row in rows.items() if row["row_kind"] in {"function", "import"}
               or (row["row_kind"] == "fragment" and address in indexed)}
    decompiled = set()
    with os.scandir(root / "decomp/c") as files:
        for file in files:
            stem, ext = os.path.splitext(file.name)
            if ext.lower() == ".c" and stem.lower().startswith("0x") and file.is_file() and file.stat().st_size:
                decompiled.add(int(stem, 16))
    failures = _by_address(_rows(root, "decomp/failed.tsv", "address"), "address")
    game = {address: row for address, row in entries.items() if row["row_kind"] != "import"}
    described = [row for row in game.values() if _described(row)]
    semantic = {address for address, row in game.items() if _described(row) and row["name_kind"] == "real"}
    gaps = {address: row for address, row in game.items() if address not in semantic}
    return {
        "inventory_rows": len(rows), "inventory_rows_by_kind": _count(rows.values(), "row_kind"),
        "entries": len(entries), "entries_by_kind": _count(entries.values(), "row_kind"),
        "ghidra_indexed": len(indexed), "ghidra_entries_outside_inventory_entries": len(indexed - entries.keys()),
        "ghidra_comparison_rows_by_status": _count(comparison.values(), "status"),
        "saved_decompiled_entries": len(decompiled & entries.keys() - failures.keys()),
        "decompile_failure_entries": len(failures.keys() & entries.keys()),
        "decompile_files_outside_entries": len(decompiled - entries.keys()),
        "missing_decompiled_entry_examples": [_address(addr) for addr in sorted(entries.keys() - decompiled)[:top]],
        "game_entries": len(game), "described_game_entries": len(described),
        "descriptions_by_name_kind": _count(described, "name_kind"),
        "description_name_confidence": _count(described, "name_confidence"),
        "semantic_role_entries": len(semantic), "without_semantic_role": len(gaps),
        "without_semantic_role_by_name_kind": _count(gaps.values(), "name_kind"),
        "semantic_role_name_confidence": _count((game[addr] for addr in semantic), "name_confidence"),
        "entry_subsystem_confidence": _count(entries.values(), "subsystem_confidence"),
        "name_confidence_by_kind": dict(Counter(f"{row['name_kind'] or 'unrecorded'}/{row['name_confidence'] or 'unrecorded'}"
                                                for row in entries.values())),
    }, entries, gaps


def _address(address):
    return f"0x{address:08X}"


def _call_graph(root, entries):
    counts = Counter()
    participants, edge_entries, callers, sites, targetless = set(), set(), set(), set(), set()
    unresolved = defaultdict(dict)
    for row in _rows(root, "decomp/calls.tsv", "caller", "callee", "kind", "site", "note"):
        caller, site = int(row["caller"], 16), int(row["site"], 16)
        key = caller, site
        kind = row["kind"]
        counts[kind] += 1
        sites.add(key)
        callers.add(caller)
        participants.add(caller)
        if row["callee"]:
            callee = int(row["callee"], 16)
            participants.add(callee)
            edge_entries.update((caller, callee))
        else:
            targetless.add(key)
            if kind in DYNAMIC_CALLS:
                unresolved[caller][site] = {"site": _address(site), "kind": kind, "evidence": row["note"]}
    return {
        "rows": sum(counts.values()), "rows_by_kind": dict(counts), "unique_sites": len(sites),
        "entries_with_outgoing_record": len(callers & entries.keys()),
        "entries_with_any_call_record": len(participants & entries.keys()),
        "entries_with_concrete_edge": len(edge_entries & entries.keys()),
        "entries_without_call_record": len(entries.keys() - participants),
        "sites_with_targetless_rows": len(targetless),
        "unresolved_dynamic_sites": sum(map(len, unresolved.values())),
        "callers_with_unresolved_dynamic_sites": len(unresolved),
        "note": "Static site export. A concrete target is recorded evidence. Function-level graph reachability and semantic validation were not evaluated.",
    }, unresolved


def _classes(root):
    classes = _by_address(_rows(root, "classes.tsv", "vtable", "class", "class_confidence"), "vtable")
    named = [row for row in classes.values() if _present(row, "class")]
    return {"vtables": len(classes), "named_vtables": len(named),
            "distinct_recorded_class_names": len({row["class"] for row in named}),
            "class_name_confidence": _count(named, "class_confidence")}


def _spu(root):
    rows = list(_rows(root, "spu/spu-programs.tsv", "id", "program", "class", "guest_ea", "role", "role_confidence",
                      "inputs", "outputs", "started_by", "seen_at_run_time"))
    jobs = [row for row in rows if row["class"] == "job"]
    incomplete = []
    for row in rows:
        absent = [field for field in ("role", "inputs", "outputs", "started_by") if not _present(row, field)]
        if absent:
            incomplete.append({"id": row["id"], "program": row["program"], "missing_fields": absent})
    completed, partial, uncovered = [], [], []
    for row in jobs:
        program = {field: row[field] for field in ("id", "program", "guest_ea")}
        for notes, group in ((FULL_DMA_NOTES, completed), (PARTIAL_DMA_NOTES, partial)):
            note = notes.get(row["id"])
            if note and (root / "spu/jobs" / note).is_file():
                group.append(dict(program, evidence=f"spu/jobs/{note}"))
                break
        else:
            uncovered.append(program)
    return {
        "program_entries": len(rows), "entries_by_class": _count(rows, "class"), "job_entries": len(jobs),
        "inventory_fields_filled": len(rows) - len(incomplete), "incomplete_inventory_entries": incomplete,
        "role_confidence": _count(rows, "role_confidence"),
        "embedded_programs": sum(row["class"] != "firmware" for row in rows),
        "semantics_audit_rows": sum(1 for _ in _rows(root, "spu/semantics-by-program.tsv", "row")),
        "fully_traced_job_dma_directions": len(completed), "fully_traced_jobs": completed,
        "partially_traced_jobs": partial, "jobs_without_dedicated_direction_audit": uncovered,
        "jobs_marked_seen_in_published_snapshot": sum(row["seen_at_run_time"].lower().startswith("yes:") for row in jobs),
        "note": "DMA counts refer to identified job buffer roles with dedicated static evidence. Inventory field presence and historical SPU dispatch observations have separate counts.",
    }


def _events(event_paths):
    events = Counter()
    captures = []
    samples = invalid = 0
    for path in map(Path, event_paths):
        with path.open(encoding="utf-8-sig") as stream:
            for row in native_records(stream):
                flip = row.get("flip")
                if type(flip) is not int or flip < 0:
                    invalid += 1
                    continue
                kind = row.get("kind", row.get("event"))
                if isinstance(row.get("players"), list) or kind == "sample":
                    samples += 1
                elif isinstance(kind, str) and kind:
                    events[kind] += 1
        captures.append(str(path))
    return {
        "status": "captures_supplied" if captures else "no_captures_supplied", "capture_paths": captures,
        "sample_records": samples, "event_records_by_kind": dict(events), "records_without_valid_flip": invalid,
        "observer_event_kinds": list(OBSERVER_EVENTS),
        "observer_event_kinds_seen": [kind for kind in OBSERVER_EVENTS if events[kind]],
        "note": "Counts only supplied native JSONL records. Outcome proof, capture completeness and live code coverage were not evaluated.",
    }


def _priorities(entries, gaps, unresolved, top):
    def detail(address):
        row = entries[address]
        sites = unresolved.get(address, {})
        return {"address": _address(address), "recorded_name": row["name"] or None, "name_kind": row["name_kind"],
                "name_confidence": row["name_confidence"], "subsystem": row["subsystem"] or None,
                "subsystem_confidence": row["subsystem_confidence"], "instructions": int(row["insns"] or 0),
                "unresolved_dynamic_sites": len(sites), "example_sites": [sites[site] for site in sorted(sites)[:3]]}

    ranked_gaps = sorted(gaps, key=lambda addr: (-len(unresolved.get(addr, {})), -int(gaps[addr]["insns"] or 0), addr))
    ranked_calls = sorted(unresolved.keys() & entries.keys(), key=lambda addr: (-len(unresolved[addr]), addr))
    return {"semantic_gaps_by_subsystem": _count(gaps.values(), "subsystem"),
            "semantic_gaps": [detail(addr) for addr in ranked_gaps[:top]],
            "indirect_target_gaps": [detail(addr) for addr in ranked_calls[:top]],
            "symbol_lookup": "python -m tools.game_control.symbols ADDRESS --calls"}


def _subsystems(entries, gaps, unresolved):
    systems = {}
    for address, row in entries.items():
        name = row["subsystem"] or "unassigned"
        counts = systems.setdefault(name, dict(entries=0, imports=0, role_named=0, role_unresolved=0,
                                               low_confidence_subsystem=0, targetless_dynamic_sites=0))
        counts["entries"] += 1
        if row["row_kind"] == "import":
            counts["imports"] += 1
        elif address in gaps:
            counts["role_unresolved"] += 1
        else:
            counts["role_named"] += 1
        counts["low_confidence_subsystem"] += row["subsystem_confidence"] == "low"
        counts["targetless_dynamic_sites"] += len(unresolved.get(address, ()))
    return dict(sorted(systems.items()))


def audit(root=DEFAULT_ROOT, *, event_paths=(), top=10):
    """Return evidence counts and ranked follow-up locations from a saved full-pass directory."""
    root = Path(root)
    if top < 0:
        raise ValueError("top must be nonnegative")
    snapshot = json.loads((root / "coverage.json").read_text(encoding="utf-8-sig"))
    ppu, entries, gaps = _ppu(root, top)
    graph, unresolved = _call_graph(root, entries)
    return {
        "target": "Warhawk 01.50 PPU executable and SPU inventory", "full_pass": str(root),
        "recorded_snapshot": {"updated": snapshot.get("updated"), "function_total": snapshot.get("function_total")},
        "ppu": ppu, "call_graph": graph, "subsystems": _subsystems(entries, gaps, unresolved),
        "classes": _classes(root), "spu": _spu(root),
        "live_events": _events(event_paths), "priorities": _priorities(entries, gaps, unresolved, top),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full-pass", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--events", action="append", type=Path, default=[], help="saved native JSONL capture, repeatable")
    parser.add_argument("--top", type=int, default=10, help="maximum entries in each ranked priority list")
    parser.add_argument("--subsystems", action="store_true", help="show just the subsystem coverage table")
    args = parser.parse_args(argv)
    try:
        report = audit(args.full_pass, event_paths=args.events, top=args.top)
        print(json.dumps(report["subsystems"] if args.subsystems else report, indent=2, sort_keys=True))
        return 0
    except (OSError, ValueError, csv.Error) as error:
        print(str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
