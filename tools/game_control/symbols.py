"""Query Warhawk 01.50 symbol metadata and capability links from local indexes.

Addresses are guest PCs. This module reads TSV metadata and returns local
decompiler paths without opening the pseudocode or loading a game.
"""

import argparse
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
import heapq
import json
from pathlib import Path
import re
import sys


DEFAULT_ROOT = Path(__file__).resolve().parents[2]
INDEX_DIR = Path("work/re/full-pass")
SOURCES = "work/team/resume-20261129/"
MAX_LIMIT = 100


@dataclass(frozen=True)
class Anchor:
    entry: int
    label: str
    capabilities: tuple[str, ...]
    site: int | None = None
    evidence: str | None = None


ANCHORS = (
    Anchor(0x00010230, "Guest program entry", ("boot.title",)),
    Anchor(0x0014CA58, "LAN Home commerce call", ("menu.local_setup", "menu.local_navigation_clean"),
           0x0014CAD0, SOURCES + "menu/REPORT.md"),
    Anchor(0x001BF420, "Prepare multiplayer round", ("menu.host_match",)),
    Anchor(0x00272C78, "Pause menu and resume state", ("menu.pause_resume",)),
    Anchor(0x001D7C78, "Final player score rows", ("menu.results", "combat.kill"),
           evidence=SOURCES + "damage-re/REVIEW.md"),
    Anchor(0x001C2FC0, "On-foot avatar spawning branch", ("local.spawn", "local.respawn"),
           0x001C3138, SOURCES + "damage-re/REVIEW.md"),
    Anchor(0x001C37D0, "Vehicle or on-foot respawn", ("local.respawn",),
           0x001C3B20, SOURCES + "damage-re/REVIEW.md"),
    Anchor(0x00075B58, "Split-screen viewport layout", ("local.split_two", "local.split_three", "local.split_four")),
    Anchor(0x001BEA68, "Round end condition", ("local.round_time", "local.round_score", "local.sustained_match")),
    Anchor(0x001BEB80, "Round clock and end condition", ("local.round_time", "local.round_score", "local.sustained_match")),
    Anchor(0x002F44D8, "Infantry stick input", ("infantry.move_look",)),
    Anchor(0x003467E8, "Commit the selected aim actor", ("infantry.aim_target",),
           evidence=SOURCES + "aim-re/REPORT.md"),
    Anchor(0x00346120, "Aim actor collision ray", ("infantry.aim_target",), 0x0034651C,
           SOURCES + "aim-re/REPORT.md"),
    Anchor(0x00303488, "Pistol projectile spawn return", ("infantry.fire_ammo",), 0x00303924,
           SOURCES + "damage-re/REVIEW.md"),
    Anchor(0x002B6FC0, "Weapon ammo HUD", ("infantry.fire_ammo", "infantry.pickup_switch"),
           evidence=SOURCES + "damage-re/REVIEW.md"),
    Anchor(0x001457E8, "Avatar health subtraction", ("combat.health_loss",), 0x001459F4,
           SOURCES + "damage-re/REVIEW.md"),
    Anchor(0x001A8590, "Vehicle damage", ("combat.health_loss", "flight.dogfight"),
           evidence=SOURCES + "damage-re/REVIEW.md"),
    Anchor(0x000EE760, "Committed credited kill store", ("combat.kill", "flight.dogfight"),
           0x000EF0D4, SOURCES + "damage-re/REVIEW.md"),
    Anchor(0x00143FA8, "Avatar death context", ("combat.kill",), evidence=SOURCES + "damage-re/REVIEW.md"),
    Anchor(0x001AF290, "Vehicle seat role check", ("vehicle.mount_ground", "vehicle.mount_aircraft",
                                                 "vehicle.seats_dismount"),
           evidence=SOURCES + "grounddrive/REPORT.md"),
    Anchor(0x00198110, "Ground wheel drive and steering", ("vehicle.drive_jeep",)),
    Anchor(0x0017C3F8, "Enter flight state", ("flight.takeoff", "flight.controls", "flight.dogfight")),
    Anchor(0x00179C38, "Plane handling and flight controls", ("flight.controls", "flight.dogfight")),
    Anchor(0x00176A60, "Hover steering response", ("flight.controls",)),
    Anchor(0x0018D0C8, "Fire mounted aircraft weapon", ("flight.air_weapons", "flight.dogfight")),
)

ALIASES = {
    "credited kill": "combat.kill",
    "plane handling": "flight.controls",
    "aircraft handling": "flight.controls",
    "crosshair target": "infantry.aim_target",
    "reticle target": "infantry.aim_target",
}


def _rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream, delimiter="\t", quoting=csv.QUOTE_NONE)


def _hex(value):
    return f"0x{value:08X}" if value is not None else None


def _tsv_address(value):
    return int(value, 16) if value else None


def _pc(term):
    prefix = re.match(r"^(?:(?:pc|cia|lr)\s*[:=]\s*|(?:func|loc|sub|fun)_)", term, re.I)
    raw = term[prefix.end():] if prefix else term
    if re.fullmatch(r"0x[0-9a-f]+", raw, re.I):
        value = int(raw, 16)
    elif re.fullmatch(r"[0-9a-f]+", raw, re.I) and (
        prefix or (len(raw) == 8 and raw.startswith("0")) or re.search(r"\d", raw) and not raw.isdecimal()
    ):
        value = int(raw, 16)
    elif raw.isdecimal():
        value = int(raw, 10)
    elif prefix or re.match(r"0x", raw, re.I):
        raise ValueError(f"invalid guest address: {term}")
    else:
        return None
    if not 0 <= value <= 0xFFFFFFFF:
        raise ValueError("guest address must be an unsigned 32-bit value")
    return value


def _words(text):
    return re.findall(r"[a-z0-9]+", re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text).casefold())


def _rank_name(row, term, words):
    labels = tuple(row.get(field) or "" for field in ("name", "c_identifier", "name_alias"))
    if term.casefold() in (label.casefold() for label in labels):
        return 0
    if not words:
        return None
    name_words = _words(" ".join(labels))
    if "".join(words) in ("".join(_words(label)) for label in labels):
        return 1
    if all(word in name_words for word in words):
        return 2
    if all(any(word in name_word for name_word in name_words) for word in words):
        return 3
    meaning_words = _words(" ".join(row.get(field) or "" for field in ("purpose", "class_or_vtable")))
    if all(word in name_words or word in meaning_words for word in words):
        return 4
    return None


def _matching_rows(path, term, pc, selected, limit):
    counts = Counter()
    words = _words(term) if pc is None and selected is None else ()

    def candidates():
        for row in _rows(path):
            entry = _tsv_address(row["address"])
            if selected is not None:
                rank = selected.get(entry)
            elif pc is None:
                rank = _rank_name(row, term, words)
            elif entry == pc:
                rank = 0
            elif entry <= pc < (_tsv_address(row.get("end")) or entry):
                rank = 2 if row.get("row_kind") == "fragment" else 1
            else:
                rank = None
            if rank is not None:
                counts[rank] += 1
                yield rank, entry, row

    matches = heapq.nsmallest(limit, candidates(), key=lambda item: item[:2])
    if pc is not None and matches:
        best = matches[0][0]
        return [item for item in matches if item[0] == best], counts[best]
    return matches, sum(counts.values())


def _anchor(known):
    return {
        "label": known.label,
        "entry": _hex(known.entry),
        "site": _hex(known.site),
        "capability_ids": list(known.capabilities),
        "evidence": known.evidence or (INDEX_DIR / "functions.tsv").as_posix(),
    }


def _result(index_dir, row, match):
    address = _tsv_address(row["address"])
    pseudocode = index_dir / "decomp" / "c" / f"{_hex(address)}.c"
    reviewed = index_dir.parent / "ghidra-projects" / "20261129" / "reviewed" / pseudocode.name
    preferred = reviewed if reviewed.is_file() else pseudocode
    anchors = [anchor for anchor in ANCHORS if anchor.entry == address]
    return {
        "address": _hex(address),
        "end_exclusive": _hex(_tsv_address(row.get("end"))),
        "match": match,
        "row_kind": row.get("row_kind") or None,
        "name": row.get("name") or None,
        "c_identifier": row.get("c_identifier") or None,
        "confidence": row.get("name_confidence") or None,
        "name_kind": row.get("name_kind") or None,
        "name_source": row.get("name_source") or row.get("source") or None,
        "subsystem": row.get("subsystem") or None,
        "subsystem_confidence": row.get("subsystem_confidence") or None,
        "class_or_vtable": row.get("class_or_vtable") or None,
        "purpose": row.get("purpose") or None,
        "pseudocode_path": str(preferred) if preferred.is_file() else None,
        "baseline_pseudocode_path": str(pseudocode) if pseudocode.is_file() else None,
        "pseudocode_pass": ("verified_flow_correction" if preferred == reviewed else
                            "full_export" if pseudocode.is_file() else None),
        "capability_ids": sorted({id_ for anchor in anchors for id_ in anchor.capabilities}),
        "anchors": [_anchor(anchor) for anchor in anchors],
    }


def _relationships(path, results, limit):
    targets = {item["address"]: item for item in results}
    for result in results:
        for name in ("callers", "callees"):
            result[name] = {"items": [], "count": 0, "truncated": False}

    for edge in _rows(path):
        for name, own, other in (("callers", "callee", "caller"), ("callees", "caller", "callee")):
            result = targets.get(edge[own])
            if result is None:
                continue
            bucket = result[name]
            bucket["count"] += 1
            if len(bucket["items"]) < limit:
                bucket["items"].append({
                    "address": edge[other] or None,
                    "name": edge.get(f"{other}_name") or None,
                    "site": edge["site"] or None,
                    "kind": edge["kind"] or None,
                    "note": edge.get("note") or None,
                })
            else:
                bucket["truncated"] = True


def _capabilities():
    from .capabilities import CAPABILITIES

    return {item.id: item for item in CAPABILITIES}


def _capability_result(capability, anchors, indexed_anchor_count):
    return {
        "id": capability.id,
        "game_path": capability.game_path,
        "gameplay_evidence": capability.proof,
        "gameplay_gaps": capability.gaps,
        "code_mapping": "seeded" if anchors else "unmapped",
        "anchors": [_anchor(anchor) for anchor in anchors],
        "indexed_anchor_count": indexed_anchor_count,
    }


def _source(root):
    index_dir = Path(root).resolve() / INDEX_DIR
    for path, status in ((index_dir / "functions.tsv", "full"),
                         (index_dir / "reading" / "merged-names.tsv", "names_only")):
        if path.is_file():
            return index_dir, path, status
    return index_dir, None, "missing"


def _limit(value):
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= MAX_LIMIT:
        raise ValueError(f"limits must be integers between 1 and {MAX_LIMIT}")
    return value


def query(term: str | int, *, root=DEFAULT_ROOT, limit=10, include_calls=False, call_limit=20):
    """Resolve a capability ID, name, description, or guest PC to local index rows."""
    limit, call_limit = _limit(limit), _limit(call_limit)
    if type(term) is int:
        if not 0 <= term <= 0xFFFFFFFF:
            raise ValueError("guest address must be an unsigned 32-bit value")
        term = _hex(term)
    term = term.strip()
    if not term:
        raise ValueError("provide a capability ID, symbol name, or guest PC")
    index_dir, table, status = _source(root)
    call_table = index_dir / "decomp" / "calls.tsv"
    calls_status = ("available" if call_table.is_file() else "missing") if include_calls else "not_requested"
    normalized = " ".join(_words(term))
    capability_id = ALIASES.get(normalized, term.casefold())
    capability = _capabilities().get(capability_id)
    anchors = [anchor for anchor in ANCHORS if capability and capability.id in anchor.capabilities]
    if normalized in ALIASES:
        anchors.sort(key=lambda anchor: not set(normalized.split()).issubset(_words(anchor.label)))
    pc = None if capability else _pc(term)
    known = [anchor for anchor in ANCHORS if pc in (anchor.entry, anchor.site) and pc is not None]
    seeded_hook = status == "names_only" and any(pc == anchor.site for anchor in known)
    selected = None
    if capability or seeded_hook:
        entries = dict.fromkeys(anchor.entry for anchor in (known if seeded_hook else anchors))
        selected = {entry: rank for rank, entry in enumerate(entries)}
    results = []
    count = 0
    if table:
        matches, count = _matching_rows(table, term, None if seeded_hook else pc, selected, limit)
        for rank, entry, row in matches:
            if seeded_hook:
                match = "seeded_hook"
            elif pc is None:
                match = "capability_anchor" if capability else ("name" if rank < 4 else "description")
            else:
                match = "entry" if rank == 0 else "recorded_range"
            if pc is not None and row.get("row_kind") == "fragment":
                fragment = entry
                owner = re.search(r"continuation range of (0x[0-9a-f]+)", row.get("name_source") or "", re.I)
                if owner:
                    owners, _ = _matching_rows(table, term, None, {int(owner[1], 16): 0}, 1)
                    if owners:
                        row = owners[0][2]
                result = _result(index_dir, row, "fragment_entry" if rank == 0 else "fragment_range")
                result["fragment_address"] = _hex(fragment)
            else:
                result = _result(index_dir, row, match)
            results.append(result)
    if calls_status == "available" and results:
        _relationships(call_table, results, call_limit)
    return {
        "query": term,
        "guest_pc": _hex(pc),
        "capability": _capability_result(capability, anchors, count) if capability else None,
        "known_anchors": [_anchor(anchor) for anchor in known],
        "index": {
            "status": status,
            "path": str(table) if table else None,
            "calls_status": calls_status,
            "calls_path": str(call_table) if calls_status == "available" else None,
        },
        "results": results,
        "match_count": count,
        "truncated": count > len(results),
    }


def code_coverage(*, root=DEFAULT_ROOT):
    """List which known gameplay capability IDs have local code anchors."""
    _, table, status = _source(root)
    wanted = {anchor.entry for anchor in ANCHORS}
    indexed = set()
    if table:
        for row in _rows(table):
            address = _tsv_address(row["address"])
            if address in wanted:
                indexed.add(address)
    by_id = defaultdict(list)
    for anchor in ANCHORS:
        for capability_id in anchor.capabilities:
            by_id[capability_id].append(anchor)
    return {
        "index_status": status,
        "capabilities": [
            _capability_result(capability, by_id[id_], len({anchor.entry for anchor in by_id[id_]} & indexed))
            for id_, capability in _capabilities().items()
        ],
    }


def add_arguments(parser):
    parser.add_argument("query", nargs="*", help="capability ID, function name, keywords, or 0x-prefixed guest PC")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT, help="project with the local work/re/full-pass indexes")
    parser.add_argument("--limit", type=int, default=10, help="maximum matching symbols")
    parser.add_argument("--calls", action="store_true", help="show indexed callers and callees, including unresolved calls")
    parser.add_argument("--call-limit", type=int, default=20, help="maximum rows per direction and function")
    parser.add_argument("--coverage", action="store_true", help="list code mapping coverage for all known capability IDs")


def run_query(args):
    if args.coverage:
        if args.query or args.calls:
            raise ValueError("--coverage cannot be combined with a query or --calls")
        return code_coverage(root=args.root)
    return query(" ".join(args.query), root=args.root, limit=args.limit, include_calls=args.calls,
                 call_limit=args.call_limit)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    add_arguments(parser)
    try:
        result = run_query(parser.parse_args(argv))
    except (OSError, ValueError, KeyError) as error:
        print(str(error), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
