"""Inventory native analysis, decoded game data and runtime dependencies with explicit evidence scopes."""

import argparse
from collections import Counter, defaultdict
import csv
from datetime import datetime
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import struct
import sys
import tempfile

from .maps import MAPS, DEFAULT_NAVIGATION_ROOT
from .code_coverage import DYNAMIC_CALLS

ROOT = Path(__file__).resolve().parents[2]
DECODE = Path("D:/tmp/wh-decode")
DLC_DECODE = Path("D:/tmp/wh-decode-dlc-model-20261129")
FIRMWARE = Path("D:/Tools/RPCS3-3bfac607/dev_flash")
FRESH = Path("D:/tmp/wh-ghidra-complete-20261129/export")
SPU_EXPORT = Path("D:/tmp/wh-ghidra-spu-20261129")
FLOW_EXPORT = Path("D:/tmp/wh-ghidra-flow-override-20261129")
EDGE_BUILD = Path("D:/tmp/wh-icall-coverage-20261129")
CAPTURE_ROOT = Path("D:/tmp/integration-20261128/caps")
FROZEN_PASS2_SHA256 = "e37e191ee5c04002bde95292619132c0fb07b38ff613567e5e337543256c69b4"
FROZEN_DMA_INTERMEDIATE_SHA256 = "0e3867d00edaa10171abd74d0a2f76d923994b6f6ebe5f5fd9dfbe7a599b7518"
PACKS = (
    "spu",
    "images",
    "rsx",
    "scripts",
    "render",
    "geometry",
    "session",
    "audio",
    "modes",
    "gameplay",
    "indirect",
)
NET_LIBS = {"sys_net", "cellNetCtl", "cellHttp", "cellHttpUtil", "cellSsl", "sceNp"}
SPU_SUMMARY_FIELDS = (
    "ranges",
    "functions",
    "decompiled",
    "failed",
    "decoded",
    "undecoded",
    "userop",
    "unimplemented",
    "no_pcode",
)


class Evidence:
    def __init__(self):
        self.files = {}
        self.gaps = []

    def file(self, path):
        path = Path(path).resolve()
        key = str(path)
        if key not in self.files:
            try:
                with path.open("rb") as stream:
                    digest = hashlib.file_digest(stream, "sha256").hexdigest()
                    self.files[key] = {
                        "sha256": digest,
                        "bytes": os.fstat(stream.fileno()).st_size,
                    }
            except FileNotFoundError:
                self.files[key] = {"status": "missing"}
        return key

    def binary(self, path):
        path = Path(path).resolve()
        key = str(path)
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            self.files[key] = {"status": "missing"}
            return None
        source = {"sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}
        if key in self.files and self.files[key] != source:
            raise ValueError(f"receipt changed during the audit: {path}")
        self.files[key] = source
        return raw

    def read(self, path):
        raw = self.binary(path)
        return raw.decode("utf-8-sig") if raw is not None else None

    def json(self, path):
        body = self.read(path)
        return json.loads(body) if body is not None else None

    def table(self, path, *columns):
        body = self.read(path)
        if body is None:
            return None
        with io.StringIO(body, newline="") as stream:
            reader = csv.DictReader(
                (line for line in stream if line.strip() and not line.startswith("#")),
                delimiter="\t",
            )
            if set(columns) - set(reader.fieldnames or []):
                raise ValueError(f"invalid columns in {path}")
            return list(reader)

    def gap(self, domain, message):
        self.gaps.append(dict(domain=domain, detail=message))


def measure(unit, scope, numerator, denominator, *sources):
    if any(type(x) is not int or x < 0 for x in (numerator, denominator) if x is not None):
        raise ValueError(f"invalid count for {unit}")
    if numerator is not None and denominator is not None and numerator > denominator:
        raise ValueError(f"numerator exceeds denominator for {unit}")
    return dict(
        unit=unit,
        scope=scope,
        numerator=numerator,
        denominator=denominator,
        sources=list(map(str, sources)),
    )


def _native(root, fresh, ev):
    full = root / "work/re/full-pass"
    exe = root / "work/team/target-0150/EBOOT-0150.elf"
    checksum = exe.with_suffix(".sha256")
    target = ev.file(exe)
    ev.file(checksum)
    if exe.is_file() and checksum.is_file():
        expected = checksum.read_text().split()[0].lower()
        if ev.files[target]["sha256"] != expected:
            raise ValueError("saved EBOOT SHA-256 differs from the decrypted input")
    snapshot = full / "decomp/stats.json"
    stats = ev.json(snapshot)
    count = stats["functions_in_program"] if stats else None
    if not exe.is_file():
        ev.gap(
            "ppu",
            "Decrypted executable missing. The saved export cannot be rebound to local input bytes.",
        )
    ppu = {
        "input": target,
        "exporter_source": ev.file(full / "decomp/scripts/ghidra/WH_Decompile.java"),
        "export_population": "WH_Decompile writes funcs.size() after iterating fm.getFunctions(true) and excluding f.isExternal(). Guest import stubs remain in the image.",
        "decompiler": stats and stats.get("ghidra"),
        "language": stats and stats.get("language"),
        "saved_pseudocode": measure(
            "PPU entries",
            "01.50 Ghidra export including import thunks and called continuations",
            stats and stats["c_files"],
            count,
            snapshot,
        ),
        "failed": stats and stats["failed_files"],
    }
    code = root / "work/team/resume-20261129/code-atlas/coverage.json"
    atlas = ev.json(code)
    for source in (
        "functions.tsv",
        "decomp/ghidra-vs-table.tsv",
        "decomp/failed.tsv",
        "decomp/calls.tsv",
    ):
        ev.file(full / source)
    if atlas:
        p, c = atlas["ppu"], atlas["call_graph"]
        if count is not None and p["entries"] != count:
            raise ValueError("code atlas and Ghidra export denominators differ")
        ppu["semantic_names"] = measure(
            "game entries",
            "named with a semantic role and a purpose, imports excluded",
            p["semantic_role_entries"],
            p["game_entries"],
            code,
        )
        ppu["unresolved_call_sites"] = measure(
            "call sites",
            "exported call-site addresses with an unresolved dynamic target",
            c["unresolved_dynamic_sites"],
            c["unique_sites"],
            code,
        )
    fresh_stats = fresh / "stats.json"
    new = ev.json(fresh_stats)
    index_path = full / "decomp/ghidra-vs-table.tsv"
    index = ev.table(index_path, "address", "status")
    fresh_count = None
    if new and index is not None and (fresh / "c").is_dir():
        indexed = [int(r["address"], 16) for r in index if r["status"] != "missing-in-ghidra"]
        expected = set(indexed)
        if (
            len(expected) != len(indexed)
            or (count is not None and len(expected) != count)
            or len(expected) != new["functions_in_program"]
        ):
            raise ValueError("fresh PPU inventory has duplicate addresses or a different Ghidra population")
        with os.scandir(fresh / "c") as exports:
            actual = {
                int(p.name[:-2], 16)
                for p in exports
                if re.fullmatch(r"0x[0-9a-fA-F]+\.c", p.name) and p.is_file() and p.stat().st_size > 0
            }
        fresh_count = len(actual & expected)
        ppu["fresh_export_check"] = {
            "extra_addresses": len(actual - expected),
            "missing_addresses": len(expected - actual),
            "stats_reported_files": new["c_files"],
            "stat_attempts": new.get("this_run"),
        }
    ppu["fresh_pseudocode"] = measure(
        "PPU entries",
        "nonempty fresh C exports at addresses in the saved Ghidra index",
        fresh_count,
        count,
        fresh_stats,
        index_path,
        fresh / "c",
    )
    if not new:
        ev.gap("ppu", "Fresh rerun has no completed stats.json receipt yet.")
    comparison = fresh.parent / "verified-replay.json"
    verified = ev.json(comparison)
    if verified:
        if (
            len(verified["missing"]) + verified["equal"] + len(verified["changed"]) != verified["old"]
            or len(verified["added"]) + verified["equal"] + len(verified["changed"]) != verified["new"]
        ):
            raise ValueError("replay file equality does not reconcile with both export populations")
        ppu["byte_equal_saved_outputs"] = measure(
            "PPU C text files",
            "fresh exports compared byte-for-byte with previous outputs",
            verified["equal"],
            verified["new"],
            comparison,
        )
        ppu["compared_export_sets"] = {k: verified[k] for k in ("old", "new", "missing", "added", "changed")}
        ppu["fresh_text_quality"] = {
            "lexical_flags_by_file": verified["fresh_quality"],
            "source": str(comparison),
            "interpretation": "Independent lexical signals can overlap. Warning matches and empty-body labels need adjudication against the guest instructions.",
        }
    spu_table = full / "spu/spu-programs.tsv"
    spu = ev.table(spu_table, "class", "sha256", "program", "seen_at_run_time")
    units = None if spu is None else {r["sha256"] for r in spu if r["class"] != "firmware"}
    if units is not None and any(not re.fullmatch(r"[0-9a-fA-F]{64}", v) for v in units):
        raise ValueError("SPU image inventory has an invalid payload hash")
    result = {
        "inventory": measure(
            "SPU rows",
            "game-embedded and external firmware program roles",
            len(spu) if spu is not None else None,
            None,
            spu_table,
        ),
        "embedded_hashes": sorted(units) if units is not None else None,
    }
    if spu:
        jobs = [r for r in spu if r["class"] == "job"]
        result["classes"] = dict(Counter(r["class"] for r in spu))
        result["observed_jobs"] = measure(
            "game jobs",
            "SPU dispatch observed in the saved inventory's cited runs",
            sum(r["seen_at_run_time"].startswith("yes:") for r in jobs),
            len(jobs),
            spu_table,
        )
    return ppu, result


def _spu_exports(root, folder, ev):
    path = root / "tools/regenerate_spu_manifest.json"
    manifest = ev.json(path)
    if not manifest:
        return {"input_image_manifest": str(path), "exported_images": None}
    version = root / "work/team/target-0150/EBOOT-0150.elf"
    images = {r["image"]: r for r in manifest["images"]}
    if len(images) != len(manifest["images"]) or len({i["sha256"] for i in images.values()}) != len(images):
        raise ValueError("duplicate embedded SPU image names or hashes")
    for unit in images.values():
        previous_end = 0
        for start, end in sorted(unit["functions"]):
            if start < previous_end or end <= start or (start | end) & 3:
                raise ValueError("unaligned, duplicate or overlapping SPU candidate ranges")
            previous_end = end
    raw = version.read_bytes() if version.is_file() else None
    if raw is not None:
        if hashlib.sha256(raw).hexdigest() != manifest["elf_sha256"]:
            raise ValueError("SPU manifest target differs from game ELF")
        for image in images.values():
            off, size = int(image["file_offset"], 16), int(image["bytes"], 16)
            if hashlib.sha256(raw[off : off + size]).hexdigest() != image["sha256"]:
                raise ValueError(f"SPU byte range differs for {image['image']}")
    completed, functions, ranges, decoded, holes, opaque, unimplemented, empty = (
        {},
        0,
        0,
        0,
        0,
        0,
        0,
        0,
    )
    source_counts = {}
    for summary in sorted(folder.glob("batch*/export/*/summary.tsv")):
        cols = summary.read_text(encoding="utf-8-sig").strip().split("\t")
        if len(cols) != 13:
            raise ValueError(f"invalid SPU summary {summary}")
        name, digest = cols[:2]
        if name not in images or name in completed or images[name]["sha256"] != digest:
            raise ValueError(f"unmatched or duplicate SPU export: {summary}")
        candidates, created, good, failed, n_decode, missing, op, unimpl, noops = map(int, cols[4:])
        if (
            len(images[name]["functions"]) != candidates
            or sum((end - start) // 4 for start, end in images[name]["functions"]) != n_decode + missing
            or min(candidates, created, good, failed, n_decode, missing, op, unimpl, noops) < 0
            or good + failed > created
            or created > candidates
        ):
            raise ValueError(f"invalid Ghidra function counts for {name}")
        completed[name] = ev.file(summary)
        source_counts[digest] = dict(zip(SPU_SUMMARY_FIELDS, map(int, cols[4:]), strict=True))
        functions += good
        ranges += candidates
        decoded += n_decode
        holes += missing
        opaque += op
        unimplemented += unimpl
        empty += noops
    total_ranges = sum(len(i["functions"]) for i in images.values())
    return {
        "elf_image_sha256_verified": len(images) if raw is not None else None,
        "exported_images": measure(
            "SPU images",
            "hash-matched completed Ghidra summary for each game-embedded payload",
            len(completed) if folder.is_dir() else None,
            len(images),
            path,
            folder,
        ),
        "pseudocode": measure(
            "candidate SPU ranges",
            "Ghidra successful pseudocode for ranges in the pinned SPU lifter manifest",
            functions if folder.is_dir() else None,
            total_ranges,
            path,
            *completed.values(),
        ),
        "finished_image_ranges": ranges if completed else None,
        "decoded_instructions": decoded if completed else None,
        "undecoded_words": holes if completed else None,
        "opaque_userop_instructions": opaque if completed else None,
        "unimplemented_instructions": unimplemented if completed else None,
        "empty_pcode_instructions": empty if completed else None,
        "missing_image_exports": sorted(images.keys() - completed.keys()),
        "per_image_summary_counts": source_counts if completed else None,
    }


def _modules(root, firmware, ev):
    dirs = [
        root / "Game/BCES00008/PS3_GAME/USRDIR",
        root / "work/port-0150/update-0150/USRDIR",
    ]
    images = []
    for folder in dirs:
        if not folder.is_dir():
            ev.gap("prx", f"Missing game image root {folder}")
            continue
        for p in sorted(folder.rglob("*")):
            if p.is_file() and (
                p.name.lower() == "eboot.bin" or p.suffix.lower() in (".self", ".prx", ".sprx")
            ):
                images.append(ev.file(p))
    fwdir = firmware / "sys/external"
    fw = sorted(fwdir.glob("*.sprx")) if fwdir.is_dir() else None
    files = [ev.file(p) for p in fw] if fw is not None else None
    log = root / "work/team/target-0150/boot-RPCS3.log"
    ev.file(log)
    loaded = requested = None
    if log.is_file():
        loaded = set()
        requested = set()
        pattern = re.compile(r'Loaded module.*?/dev_flash/sys/external/([\w.-]+\.sprx)["”]', re.I)
        request_pattern = re.compile(
            r'_sys_prx_load_module\(path=.*?/dev_flash/sys/external/([\w.-]+\.sprx)["”]',
            re.I,
        )
        with log.open(encoding="utf-8", errors="replace") as stream:
            for line in stream:
                match = pattern.search(line)
                if match:
                    loaded.add(match[1].lower())
                match = request_pattern.search(line)
                if match:
                    requested.add(match[1].lower())
    if fw is None:
        ev.gap("prx", f"Firmware sys/external directory unavailable at {fwdir}")
    ev.gap(
        "prx",
        "Installed firmware inventory is broader than Warhawk's dependencies. Additional game paths can load other modules.",
    )
    return {
        "game_images": images,
        "image_roots": [str(p) for p in dirs],
        "firmware_files": files,
        "boot_requested_external": sorted(requested) if requested is not None else None,
        "boot_loaded_external": sorted(loaded) if loaded is not None else None,
        "matched_boot_loads": measure(
            "SPRX basenames",
            "successful external module loads in the named 01.50 RPCS3 boot log present in selected firmware",
            len(loaded & {p.name.lower() for p in fw}) if fw is not None and loaded is not None else None,
            len(loaded) if loaded is not None else None,
            log,
        ),
        "auxiliary_self": "Update BCES00008.self is a separate encrypted image with no established code equivalence to EBOOT.",
    }


def _format_scope(root, decode, rows, formats, ev):
    """Reconcile the raw census with the published format ledger by member occurrence."""
    if rows is None or not formats:
        return None
    loose_source = decode / "loose/check-results.json"
    trophy_source = root / "work/re/data-pass/coverage/trophy.json"
    loose, trophy = ev.json(loose_source), ev.json(trophy_source)
    if loose is None or trophy is None:
        return None
    extras = []
    # The loose checker explicitly records both ancillary files outside its scan roots.
    for digest, record in loose["results"].items():
        if record["in_census"]:
            continue
        for source, relative in record["paths"]:
            extras.append(
                dict(
                    source=source,
                    path=relative,
                    format=record["kind"],
                    sha256=digest,
                    bytes=record["bytes"],
                    receipt=str(loose_source),
                )
            )
    trp = trophy["census_note"]
    install = Path(trp["path"]).parents[2]
    roots = {
        "loose-disc": root / "Game/BCES00008/PS3_GAME",
        "loose-update": install / "USRDIR",
    }
    extras.append(
        dict(
            source="loose-update",
            path="../TROPDIR/NPWR00163_00/TROPHY.TRP",
            format="trophy",
            sha256=trp["sha256"],
            bytes=trp["bytes"],
            receipt=str(trophy_source),
        )
    )
    counts = Counter()
    raw_only = []
    for row in rows:
        ext, path = row["ext"], row["path"].casefold()
        if ext in {"vbin", "fbin"}:
            kind = "shaders"
        elif ext in {"avi", "mp3", "at3", "xvag", "png"}:
            kind = "media"
        elif path == "ps3logo.dat":
            kind = "logo_png"
        elif Path(path).name == "install.txt":
            kind = "install_txt"
        else:
            kind = ext
        if kind in formats:
            counts[kind] += 1
        else:
            raw_only.append(
                {k: (int(row[k]) if k == "bytes" else row[k]) for k in ("source", "path", "bytes", "sha256")}
            )
    overlap = sum(counts.values())
    raw_keys = {(row["source"], row["path"]) for row in rows}
    extra_keys = set()
    for extra in extras:
        key = (extra["source"], extra["path"])
        if key in raw_keys or key in extra_keys:
            raise ValueError("extra format record duplicates another source/member")
        extra_keys.add(key)
        file = ev.file(roots[extra["source"]] / extra["path"])
        reference = ev.files[file]
        extra.update(
            file=file,
            hash_verified=None
            if "sha256" not in reference
            else (reference["bytes"], reference["sha256"]) == (extra["bytes"], extra["sha256"]),
        )
        if extra["hash_verified"] is False:
            raise ValueError("format-only payload differs from its original receipt")
        counts[extra["format"]] += 1
    for row in raw_only:
        if row["source"] in roots:
            file = ev.file(roots[row["source"]] / row["path"])
            evidence = ev.files[file]
            row.update(
                file=file,
                hash_verified=None
                if "sha256" not in evidence
                else (evidence["bytes"], evidence["sha256"]) == (row["bytes"], row["sha256"]),
            )
            if row["hash_verified"] is False:
                raise ValueError("census-only payload differs from its original census digest")
    expected = {k: v["denominator"] for k, v in formats.items()}
    if counts != expected:
        raise ValueError(
            f"asset format occurrence counts disagree: {counts - Counter(expected)}, {Counter(expected) - counts}"
        )
    return dict(
        census_count=len(rows),
        format_count=sum(expected.values()),
        common_count=overlap,
        census_only=raw_only,
        format_only=extras,
        reconciled_formats=dict(counts),
        fully_hash_verified_extras=all(e["hash_verified"] for e in extras),
        fully_hash_verified_census_only=all(r.get("hash_verified") for r in raw_only),
        scope="Membership uses (source, member path), including the runtime-written manifest.cfg in both populations.",
    )


def _archives(root, decode, ev):
    census = decode / "all/sha256.tsv"
    rows = ev.table(census, "source", "path", "bytes", "sha256", "ext")
    if rows is not None:
        if any(not re.fullmatch("[0-9a-fA-F]{64}", r["sha256"]) for r in rows):
            raise ValueError("asset inventory has an invalid payload digest")
        if len({(r["source"], r["path"]) for r in rows}) != len(rows):
            raise ValueError("duplicate source/member in asset inventory")
    formats = root / "work/re/data-pass/coverage.json"
    scan = ev.json(formats)
    metrics = {}
    if scan:
        for name, record in scan["formats"].items():
            metrics[name] = measure(
                "path occurrences",
                "T4 strict rebuild or declared standard-media container/decoder check",
                record.get("t4_files"),
                record["files"],
                formats,
            )
    return rows, {
        "path_manifest": str(census),
        "path_count": len(rows) if rows is not None else None,
        "unique_sha256": len({r["sha256"] for r in rows}) if rows is not None else None,
        "formats": metrics,
        "scope_reconciliation": _format_scope(root, decode, rows, metrics, ev),
        "scope": "published disc, 01.50 patch and loose-file corpus; recovered booster archives have separate receipts",
    }


def _scripts(root, decode, rows, ev):
    listing = decode / "tvm3/listings"
    census = decode / "all/sha256.tsv"
    source = None if rows is None else {r["path"]: r["sha256"] for r in rows if r["ext"] == "tvm3"}
    if source is not None and len(source) != sum(r["ext"] == "tvm3" for r in rows):
        raise ValueError("TVM3 listing path is ambiguous across source archives")
    outputs = (
        None
        if not listing.is_dir()
        else {
            p.relative_to(listing).with_suffix(".tvm3").as_posix()
            for p in listing.rglob("*.txt")
            if p.stat().st_size
        }
    )
    names = root / "work/re/data-pass/tvm3/native_names.tsv"
    native = ev.table(names, "native", "handler", "name", "name_confidence")
    return {
        "listing_coverage": measure(
            "TVM3 member paths",
            "nonempty disassembly at the matching member path in the baseline TVM3 corpus",
            len(source.keys() & outputs) if source is not None and outputs is not None else None,
            len(source) if source is not None else None,
            census,
            listing,
        ),
        "unique_script_payloads": len(set(source.values())) if source is not None else None,
        "native_handler_rows": len(native) if native is not None else None,
        "native_handler_table": str(names),
    }


def _graphics(root, decode, ev):
    path = decode / "shaders/per-file.tsv"
    rows = ev.table(path, "archive_path", "kind", "program_hash", "seen_in_captures")
    coverage = root / "work/re/data-pass/coverage/shaders.json"
    data = ev.json(coverage)
    passes = root / "work/re/full-pass/dives/render-passes.tsv"
    render = ev.table(passes, "order", "pass_as_captured", "evidence")
    ev.file(root / "work/re/data-pass/ngp-fpdesc/SPEC.md")
    return {
        "builtins_by_stage": dict(Counter(r["kind"] for r in rows)) if rows is not None else None,
        "captured_builtins": measure(
            "builtin member paths",
            "loose vertex/fragment shader members marked seen in cited frame captures",
            sum(r["seen_in_captures"] == "yes" for r in rows) if rows is not None else None,
            len(rows) if rows is not None else None,
            path,
        ),
        "unexplained_builtin_bit_positions": data and data.get("unexplained_bit_positions"),
        "captured_pipeline_rows": len(render) if render is not None else None,
        "render_table": str(passes),
        "material_fragment_source": str(root / "work/re/data-pass/ngp-fpdesc/SPEC.md"),
        "complete_runtime_variant_denominator": None,
    }


def _models(root, ev, decode=None, dlc_decode=None):
    lane = root / "work/team/resume-20261129/model-atlas"
    paths = [lane / "atlas.json", lane / "dlc/dlc-model-atlas.json"]
    docs = [ev.json(path) for path in paths]
    docs_present = [d for d in docs if d is not None]
    if not docs_present:
        return {
            "assets": None,
            "linked_model_ids": measure(
                "model IDs", "declared IDs in loaded model atlases", None, None, *paths
            ),
        }, {}
    assets, classes, linked = {}, set(), set()
    for d in docs_present:
        for asset in d["assets"]:
            key = asset["archive"], asset["member"]
            if key in assets and assets[key]["sha256"] != asset["sha256"]:
                raise ValueError(f"conflicting model payload for {key}")
            assets[key] = asset
        for cls in d["model_classes"]:
            classes.add(cls["model_id"])
            if cls.get("status") == "linked":
                linked.add(cls["model_id"])
    models = {
        "members": len(assets),
        "distinct_payloads": len({a["sha256"] for a in assets.values()}),
        "linked_model_ids": measure(
            "model IDs",
            "IDs with at least one asset link in a loaded atlas; sources include recovered backup",
            len(linked),
            len(classes),
            *[p for p, d in zip(paths, docs) if d is not None],
        ),
        "unlinked_ids": sorted(classes - linked),
    }
    maps = {}
    for m in MAPS:
        member = f"levels/multi/{m.map_id}/{m.map_id}.ngp"
        a = assets.get((m.archive, member))
        base = dlc_decode if m.expansion else decode
        measured = None
        file = None
        if a and a.get("extracted_ngp") and base is not None:
            raw = (Path(base) / a["extracted_ngp"]).resolve()
            if not raw.is_relative_to(Path(base).resolve()):
                raise ValueError(f"world payload escapes its decode root: {raw}")
            file = ev.file(raw)
            measured = ev.files[file].get("sha256")
            if measured and measured != a["sha256"]:
                raise ValueError(f"world geometry disagrees with atlas SHA-256: {raw}")
        maps[m.map_id] = dict(
            name=m.name,
            archive=m.archive,
            geometry_sha256=a and a["sha256"],
            raw_file=file,
            verified_sha256=measured,
        )
    return models, maps


def _online(root, ev):
    imports = root / "work/team/target-0150/analysis/imports_named.json"
    named = ev.json(imports)
    network = [r for r in named if r["lib"] in NET_LIBS] if named is not None else None
    table = root / "work/re/full-pass/dives/codex/lan-online-session.tsv"
    phases = ev.table(table, "address", "name", "purpose", "confidence")
    ev.file(root / "kb/online-play.md")
    return {
        "firmware_imports": len(named) if named is not None else None,
        "network_imports": len(network) if network is not None else None,
        "network_library_filter": sorted(NET_LIBS),
        "network_by_library": dict(Counter(r["lib"] for r in network)) if network is not None else None,
        "session_function_rows": len(phases) if phases is not None else None,
        "server_implementation_inventory": None,
        "sources": [str(imports), str(table)],
    }


def _role_overlays(root, domains, ev):
    base = root / "work/team/resume-20261129/ghidra-roles"
    first, second = base / "output", base / "gameplay"
    one, two = ev.json(first / "summary.json"), ev.json(second / "summary.json")
    if not one or not two:
        return

    def roles(directory, digest, field, expected):
        path = directory / "roles.jsonl"
        body = ev.read(path)
        if body is None or ev.files[str(path.resolve())]["sha256"] != digest:
            raise ValueError("role overlay differs from its pinned identity ledger")
        rows = [json.loads(line) for line in body.splitlines() if line.strip()]
        pcs = {int(row["address"], 16) for row in rows}
        if len(pcs) != len(rows) or any(r[field] != expected for r in rows):
            raise ValueError("unsupported or duplicate row in role overlay")
        return pcs

    known = roles(first, one["sha256"]["roles.jsonl"], "status", "supported")
    extra = roles(second, two["outputs_sha256"]["roles.jsonl"], "basis", "supplemental")
    if known & extra or two["frozen_roles_sha256"] != one["sha256"]["roles.jsonl"]:
        raise ValueError("role overlays must refer to the same frozen base and disjoint addresses")
    source = root / "work/re/full-pass/functions.tsv"
    rows = ev.table(source, "address", "name_kind")
    target = domains["ppu"]["input"]
    if rows is None or ev.files[target].get("sha256") != two["elf_sha256"]:
        raise ValueError("role overlays require the matching PPU executable and function table")
    mech = {int(r["address"], 16) for r in rows if r["name_kind"] == "mechanical"}
    if (
        not (known | extra) <= mech
        or len(mech) != one["mechanical_entries"]
        or len(known) != one["status"]["supported"]
        or len(extra) != two["scope_basis"]["supplemental"]
    ):
        raise ValueError("role counts contradict the baseline function inventory")
    domains["ppu"]["mechanical_role_overlays"] = {
        "supported": measure(
            "distinct guest entry addresses",
            "supported annotations on the frozen mechanical entry set",
            len(known | extra),
            len(mech),
            first / "roles.jsonl",
            second / "roles.jsonl",
            source,
        ),
        "first_pass": len(known),
        "new_gameplay_roles": len(extra),
        "intersection": len(known & extra),
        "mechanical_without_supported_overlay": len(mech - (known | extra)),
        "gameplay_stage": {
            "examined": two["scope_total"],
            "previous_matches_in_scope": two["scope_basis"]["frozen_overlay"],
            "ambiguous": two["scope_status"]["ambiguous"],
            "unknown": two["scope_status"]["unknown"],
        },
    }
    domains["ppu"]["pass2_mechanical_roles"] = _pass2_roles(
        root, first, second, known | extra, mech, target, ev
    )
    replay = second / "bookmark-replay"
    saved = ev.json(replay / "verified.json")
    if saved:
        archive = root / "work/re/ghidra-projects/20261129"
        pre = replay / "pre/marks-readback.tsv"
        post = replay / "post/marks-readback.tsv"
        _assert_digest(ev, archive / "marks-reviewed.tsv", saved["baseline_sha256"])
        _assert_digest(ev, pre, saved["baseline_sha256"])
        _assert_digest(ev, archive / "marks-aggregate-829.tsv", saved["aggregate_sha256"])
        _assert_digest(ev, post, saved["aggregate_sha256"])
        before = ev.table(pre, "entry", "address", "category", "exe_sha256")
        after = ev.table(post, "entry", "address", "category", "exe_sha256")
        prior = {(r["address"], r["category"]): r for r in before}
        current = {(r["address"], r["category"]): r for r in after}
        role_pcs = {int(r["address"], 16) for r in after if r["category"] == "Warhawk/reviewed-function-role"}
        addresses = {int(r["address"], 16) for r in after}
        entries = {int(r["entry"], 16) for r in after}
        if (
            len(prior) != len(before)
            or len(current) != len(after)
            or (len(prior), len(current))
            != (saved["baseline_bookmark_keys"], saved["aggregate_bookmark_keys"])
            or any(current.get(k) != v for k, v in prior.items())
            or any(r["exe_sha256"] != two["elf_sha256"] for r in after)
            or saved["exe_sha256"] != two["elf_sha256"]
            or role_pcs != known | extra
            or len(addresses) != saved["unique_bookmark_addresses"]
            or len(entries) != int(saved["unique_guest_entries"])
        ):
            raise ValueError(
                "reopened Ghidra bookmarks differ from the supported role identities or saved manifest"
            )
        domains["ppu"]["reopened_bookmarks"] = dict(
            original_keys=len(prior),
            added_keys=len(current.keys() - prior.keys()),
            current_keys=len(current),
            distinct_bookmark_addresses=len(addresses),
            distinct_guest_function_entries=len(entries),
            reviewed_role_addresses=len(role_pcs),
            all_project_bookmarks=int(saved["all_bookmarks"]),
            preserved_prior_project_bookmarks=saved["prior_bookmarks_unchanged"],
            scope="A key is an address and category in the saved project. Several categories can mark one function.",
            sources=[str(pre), str(post), str(replay / "verified.json")],
        )


def _pass2_roles(root, first, second, historic, eligible, elf, ev):
    folder = first.parent / "pass2-roles"
    summary_path = folder / "summary.json"
    if not summary_path.is_file():
        return None
    declared = ev.json(summary_path)
    prior_paths = [first / "roles.jsonl", second / "roles.jsonl"]
    expected_prior_paths = {path.relative_to(root).as_posix() for path in prior_paths}
    if set(declared["prior_overlays"]) != expected_prior_paths or not declared["inputs_sha256"]:
        raise ValueError("pass2 roles require the exact two prior stage identities and static inputs")
    _assert_digest(ev, elf, declared["elf_sha256"])
    sources = []
    for name, digest in (declared["prior_overlays"] | declared["inputs_sha256"]).items():
        path = (root / name).resolve()
        if Path(name).is_absolute() or not path.is_relative_to(root):
            raise ValueError("pass2 role source is outside the repository")
        sources.append(_assert_digest(ev, path, digest))
    role_path = folder / "roles.jsonl"
    _assert_digest(ev, role_path, declared["roles_sha256"])
    rows = [json.loads(line) for line in ev.read(role_path).splitlines() if line.strip()]
    addresses = {int(row["address"], 16) for row in rows}
    if (
        not rows
        or len(rows) != len(addresses)
        or len(rows) != declared["supplemental_roles"]
        or addresses & historic
        or addresses - eligible
        or dict(Counter(row["subsystem"] for row in rows)) != declared["by_subsystem"]
        or any(
            row["status"] != "supported"
            or not row["role"]
            or not row["body"]
            or not (row["calls"] or row["slots"])
            for row in rows
        )
    ):
        raise ValueError(
            "pass2 role rows must be static, evidenced, and disjoint from the frozen role overlays"
        )
    return {
        "supported": measure(
            "distinct guest entry addresses",
            "three statically supported role overlays",
            len(historic | addresses),
            len(eligible),
            *sources,
            summary_path,
            role_path,
        ),
        "historical_supported": len(historic),
        "new_supported": measure(
            "distinct guest entry addresses",
            "known render/sound scope with unresolved roles",
            len(addresses),
            declared["scope_unresolved"],
            summary_path,
            role_path,
        ),
        "new_addresses": sorted(f"0x{address:08X}" for address in addresses),
        "by_subsystem": declared["by_subsystem"],
        "runtime_role_verification": None,
        "reopened_bookmarks": _pass2_role_readback(root, folder, historic | addresses, declared, ev),
    }


def _pass2_role_readback(root, folder, roles, declared, ev):
    replay = folder / "bookmark-replay"
    receipt_path = replay / "verified.json"
    if not receipt_path.is_file():
        return None
    receipt = ev.json(receipt_path)
    saved, archive = receipt["reopened"], root / "work/re/ghidra-projects/20261129"
    before, after = (replay / moment / "marks-readback.tsv" for moment in ("pre", "post"))
    _assert_digest(ev, before, ev.files[ev.file(archive / "marks-aggregate-829.tsv")]["sha256"])
    _assert_digest(ev, after, saved["aggregate_sha256"])
    _assert_digest(ev, archive / "marks-aggregate-884.tsv", saved["aggregate_sha256"])
    prior, current = (
        ev.table(path, "address", "entry", "category", "exe_sha256") for path in (before, after)
    )
    old = {(row["address"], row["category"]): row for row in prior}
    new = {(row["address"], row["category"]): row for row in current}
    prior_all, reopened_all = (
        ev.read(replay / moment / "all-bookmarks.tsv").splitlines() for moment in ("pre", "post")
    )
    before_digest, after_digest = (
        ev.read(replay / moment / "function-digest.txt") for moment in ("pre", "post")
    )
    program = saved["program"]
    categories = {
        int(row["address"], 16) for row in current if row["category"] == "Warhawk/reviewed-function-role"
    }
    if (
        len(old) != len(prior)
        or len(new) != len(current)
        or any(new.get(key) != row for key, row in old.items())
        or len(new) != saved["updated_warhawk_bookmarks"]
        or len(new.keys() - old.keys()) != receipt["roles_verified"]
        or receipt["roles_verified"] != declared["supplemental_roles"]
        or len(roles) - receipt["roles_verified"] != receipt["prior_roles_unchanged"]
        or receipt["roles_sha256"] != declared["roles_sha256"]
        or categories != roles
        or any(row["exe_sha256"] != declared["elf_sha256"] for row in current)
        or len({row["address"] for row in current}) != saved["unique_bookmark_addresses"]
        or len({row["entry"] for row in current}) != int(program["unique_guest_entries"])
        or len(prior_all) != saved["prior_bookmarks_unchanged"]
        or len(reopened_all) != int(program["all_bookmarks"])
        or not set(prior_all) <= set(reopened_all)
        or before_digest != after_digest
        or "function_digest=" + program["function_digest"] not in (after_digest or "")
    ):
        raise ValueError(
            "pass2 persisted bookmarks do not preserve the frozen project and reviewed role addresses"
        )
    return {
        "source": str(receipt_path),
        "prior_keys": len(old),
        "new_keys": len(new.keys() - old.keys()),
        "current_keys": len(new),
        "distinct_bookmark_addresses": saved["unique_bookmark_addresses"],
        "distinct_guest_function_entries": int(program["unique_guest_entries"]),
        "all_project_bookmarks": len(reopened_all),
        "preserved_prior_project_bookmarks": len(prior_all),
        "function_digest_unchanged": True,
    }


def _flow_copy(folder, ev):
    applied = folder / "durable-boot-applied"
    boot = folder / "final-reopened-boot"
    flow = folder / "final-reopened-switches"
    switches = ev.table(
        flow / "override-results.tsv",
        "owner",
        "branch",
        "input_cases",
        "input_unique_targets",
        "recovered_unique_targets",
        "verified_target_set",
        "has_switch_c",
        "has_unrecovered_warning",
        "case_labels_by_target",
    )
    persisted = ev.table(boot / "no-return-flags.tsv", "function", "has_no_return", "body_unchanged")
    flags = ev.table(
        applied / "no-return-flags.tsv",
        "function",
        "had_no_return",
        "has_no_return",
        "body_unchanged",
    )
    if switches is None or persisted is None or flags is None:
        return None
    for path in (boot / "proof.txt", flow / "proof.txt", applied / "boot-results.tsv"):
        ev.file(path)
    addresses = {r["branch"] for r in switches}
    if len(addresses) != len(switches) or any(
        r["verified_target_set"] != "true"
        or r["has_switch_c"] != "true"
        or r["has_unrecovered_warning"] != "false"
        or int(r["input_unique_targets"]) != int(r["recovered_unique_targets"])
        for r in switches
    ):
        raise ValueError("switch reopen did not verify its exact recovered target sets")
    for row in switches:
        c = ev.read(flow / f"after-{row['owner']}.c")
        if not c or not re.search(r"\bswitch\s*\(", c):
            raise ValueError("reopened switch lacks its C-side result")
    changed = {
        r["function"]
        for r in flags
        if r["had_no_return"] == "false" and r["has_no_return"] == "true" and r["body_unchanged"] == "true"
    }
    now = {r["function"] for r in persisted if r["has_no_return"] == "true" and r["body_unchanged"] == "true"}
    if changed != now or len(now) != len(persisted):
        raise ValueError("durable no-return flags differ from the applied correction")
    before = ev.read(applied / "before-00010230.c")
    after = ev.read(boot / "after-00010230.c")
    fixed = (
        None if before is None or after is None else "halt_baddata" in before and "halt_baddata" not in after
    )
    targets = {v.split("=")[-1] for row in switches for v in row["case_labels_by_target"].split(",")}
    return {
        "switches": len(switches),
        "physical_table_entries": sum(int(r["input_cases"]) for r in switches),
        "distinct_target_addresses": len(targets),
        "dispatch_addresses": sorted(addresses),
        "startup_entry": "0x00010230",
        "startup_bad_data_marker_removed": fixed,
        "persisted_no_return_functions": sorted(now),
        "scope": "read-only reopen of the dated project copy; earlier full export lexical counts have their own scope",
        "sources": [
            str(flow / "override-results.tsv"),
            str(boot / "no-return-flags.tsv"),
            str(applied / "no-return-flags.tsv"),
        ],
    }


def _dma_corpus(root, ev):
    path = root / "work/team/resume-20261129/ghidra-spu-dma/corpus/coverage.json"
    data = ev.json(path)
    if not data:
        return None
    tables = ev.table(root / "work/re/full-pass/spu/spu-programs.tsv", "id", "class")
    if tables is None:
        return None
    groups = [set(data[x + "_field_audit_images"]) for x in ("complete", "partial", "open")]
    jobs = {int(r["id"]) for r in tables if r["class"] == "job"}
    if (
        (groups[0] | groups[1] | groups[2]) != jobs
        or any(groups[i] & groups[j] for i, j in ((0, 1), (0, 2), (1, 2)))
        or any(
            len(groups[i]) != len(data[key + "_field_audit_images"])
            for i, key in enumerate(("complete", "partial", "open"))
        )
        or len(jobs) != data["job_images"]
        or not 0 <= data["ghidra_verified_command_words"] <= data["raw_command_words"]
    ):
        raise ValueError("DMA field audit does not partition the exact original game jobs")
    members = ev.table(path.parent / "jobs.tsv", "image_id", "field_audit")
    commands = ev.table(path.parent / "mfc-command-sites.tsv", "image_id", "pc_ls", "decoder_agreement")
    helpers = ev.table(
        path.parent / "mfc-helper-callers.tsv",
        "image_id",
        "caller_ls",
        "command_write_ls",
    )
    anchors = ev.table(
        path.parent / "ppu-policy-descriptors.tsv",
        "image_id",
        "builder_ppu",
        "source_line",
    )
    detail_verified = all(v is not None for v in (members, commands, helpers, anchors))
    if detail_verified:
        expected = {
            i: status for group, status in zip(groups, ("complete", "partial", "open")) for i in group
        }
        if (
            {int(r["image_id"]): r["field_audit"] for r in members} != expected
            or len(members) != len(jobs)
            or len({(r["image_id"], r["pc_ls"]) for r in commands}) != data["raw_command_words"]
            or sum(r["decoder_agreement"] == "confirmed" for r in commands)
            != data["ghidra_verified_command_words"]
            or len(helpers) != data["explicit_helper_call_sites"]
            or len(anchors) != data["ppu_policy_descriptor_anchors"]
        ):
            raise ValueError("SPU DMA role summary disagrees with its per-job or per-instruction records")
    return {
        "completed": measure(
            "job images",
            "corpus-wide field-level DMA-role audit",
            len(groups[0]),
            len(jobs),
            path,
        ),
        "complete_job_ids": sorted(groups[0]),
        "partial_job_ids": sorted(groups[1]),
        "open_job_ids": sorted(groups[2]),
        "source_commands": data["raw_command_words"],
        "ghidra_verified_command_words": data["ghidra_verified_command_words"],
        "explicit_helper_call_sites": data["explicit_helper_call_sites"],
        "ppu_policy_descriptor_anchors": data["ppu_policy_descriptor_anchors"],
        "verified_live": data["verified_against_live_execution"],
        "detail_tables_verified": detail_verified,
    }


def _receipt_files(root, path, source, ev):
    files = source.get("source_files")
    if not isinstance(files, list) or not files:
        raise ValueError(f"receipt has no pinned evidence source files: {path}")
    result = []
    for row in files:
        relative = Path(row["path"])
        member = (path.parent / relative).resolve()
        if relative.is_absolute() or not member.is_relative_to(root) or member == path.resolve():
            raise ValueError(f"receipt evidence path is outside its allowed scope: {member}")
        result.append(_assert_digest(ev, member, row["sha256"]))
    if len(set(result)) != len(result):
        raise ValueError(f"receipt has duplicate evidence sources: {path}")
    return result


def _dma_pass2(root, initial, ev):
    if initial is None:
        return None
    lane = root / "work/team/resume-20261129"
    receipts = (
        ("open", lane / "pass2-spu-open/coverage.json", False),
        ("partial", lane / "pass2-spu-partial/receipts.json", False),
        ("partial", lane / "pass2-spu-followup/receipts.json", True),
    )
    if not any(path.is_file() for _, path, _ in receipts):
        return None
    corpus = lane / "ghidra-spu-dma/corpus/jobs.tsv"
    members = ev.table(corpus, "image_id", "image_sha256", "field_audit")
    baseline = {
        image: status for status in ("complete", "partial", "open") for image in initial[status + "_job_ids"]
    }
    image_hashes = {int(row["image_id"]): row["image_sha256"] for row in members or []}
    if image_hashes.keys() != baseline.keys():
        raise ValueError("pass2 static DMA receipts require the exact baseline jobs.tsv identities")
    current, histories, files = dict(baseline), defaultdict(list), []
    rank = {"open": 0, "partial": 1, "complete": 2}
    for reviewed_prior, path, followup in receipts:
        if not path.is_file():
            continue
        receipt = ev.json(path)
        if receipt.get("schema_version") != 1 or not isinstance(receipt.get("jobs"), list):
            raise ValueError(f"unsupported static DMA receipt schema: {path}")
        files.extend([str(path), *_receipt_files(root, path, receipt, ev)])
        for row in receipt["jobs"]:
            image = row["image_id"]
            status = row["status"]
            prior = row.get("prior_status", row.get("baseline_status"))
            if (
                type(image) is not int
                or prior != reviewed_prior
                or (current if followup else baseline).get(image) != prior
                or row["image_sha256"] != image_hashes.get(image)
                or status not in rank
                or rank[status] < rank[prior]
                or followup != (image in histories)
                or (followup and rank[status] <= rank[prior])
                or not row.get("evidence")
                or row.get("verified_against_live_execution", False) is not False
            ):
                raise ValueError(
                    f"pass2 static DMA row contradicts the frozen image/status or evidence scope: {image}"
                )
            histories[image].append(dict(row, prior_status=prior, receipt=str(path)))
            current[image] = status
    result = {
        "completed": measure(
            "job images",
            "second static field-level DMA audit with frozen base and pinned sources",
            sum(status == "complete" for status in current.values()),
            len(baseline),
            corpus,
            *files,
        ),
        "reconciled_image_receipts": [
            history[-1] | {"baseline_status": baseline[image], "transitions": history}
            for image, history in sorted(histories.items())
        ],
        "new_complete_job_ids": sorted(image for image in histories if current[image] == "complete"),
        "baseline_partition_counts": dict(Counter(baseline.values())),
        "partition_counts": dict(Counter(current.values())),
        "verified_live": None,
    }
    for status in rank:
        result[status + "_job_ids"] = sorted(image for image, value in current.items() if value == status)
    return result


def _dma_final(root, intermediate, dispatch, ev):
    lane = root / "work/team/resume-20261129"
    snapshot = lane / "ghidra-coverage/pass2-dma-22-baseline.json"
    qualification = lane / "pass2-spu-final/audit-qualification.json"
    if not snapshot.is_file() and not qualification.is_file():
        return None
    _assert_digest(ev, snapshot, FROZEN_DMA_INTERMEDIATE_SHA256)
    saved = ev.json(snapshot)["domains"]
    historical_dispatch = saved["ppu"]["dispatch_evidence"]
    if intermediate != saved["spu"]["pass2_corpus_dma_roles"] or any(
        dispatch[key] != historical_dispatch[key] for key in ("225_226_union", "225_226_227_union")
    ):
        raise ValueError(
            "final DMA audit requires the exact intermediate count and authenticated dispatch unions"
        )
    if not qualification.is_file():
        return None

    audit = ev.json(qualification)
    if (
        audit.get("schema_version") != 1
        or not isinstance(audit.get("jobs"), list)
        or audit.get("verified_against_live_execution", False) is not False
    ):
        raise ValueError("unsupported final DMA qualification schema")
    guest = root / "work/team/target-0150/EBOOT-0150.elf"
    guest_bytes = ev.binary(guest)
    guest_hash = ev.files[ev.file(guest)].get("sha256")
    image_table = root / "work/re/full-pass/spu/spu-programs.tsv"
    images = ev.table(image_table, "id", "class", "stored_in", "size_bytes", "ls_base", "sha256")
    image_rows = {int(row["id"]): row for row in images if row["class"] == "job"}
    unfinished = set(intermediate["partial_job_ids"])
    if not unfinished <= image_rows.keys():
        raise ValueError("final DMA image scope falls outside the original job inventory")
    command_table = lane / "ghidra-spu-dma/corpus/mfc-command-sites.tsv"
    commands = defaultdict(dict)
    for row in ev.table(command_table, "image_id", "pc_ls", "word"):
        job, site = int(row["image_id"]), int(row["pc_ls"], 16)
        if site in commands[job]:
            raise ValueError(f"repeated original DMA command site for image {job}")
        commands[job][site] = int(row["word"], 16)
    qualified, reviewed, preflight = set(), {}, {}
    files = [snapshot, qualification, image_table, command_table, guest]
    if "review_sha256" in audit:
        files.extend(
            [
                _assert_digest(ev, qualification.with_name("audit-review.json"), audit["review_sha256"]),
                ev.file(qualification.with_name("audit_qualification.py")),
            ]
        )
    if "decoder_sha256" in audit:
        files.append(
            _assert_digest(ev, root / "work/port-0150/ps3recomp/tools/spu_disasm.py", audit["decoder_sha256"])
        )
    required_fields = ("all_transfer_families", "direction_ea_lsa_size", "producer_consumer_chain")
    for row in audit["jobs"]:
        job, status = row["job"], row["status"]
        if (
            type(job) is not int
            or job not in unfinished
            or job in reviewed
            or job in preflight
            or status not in ("qualified", "partial")
        ):
            raise ValueError(
                f"final DMA qualifier is outside the six-job review population or duplicated: {job}"
            )
        source = image_rows[job]
        image = row["image"]
        offset = int(source["stored_in"].rsplit(" ", 1)[-1], 16)
        size = int(source["size_bytes"])
        data = guest_bytes[offset : offset + size]
        if (
            Path(image["path"]).is_absolute()
            or (root / image["path"]).resolve() != guest.resolve()
            or type(image["image_offset"]) is not int
            or image["image_offset"] != offset
            or image["file_sha256"] != guest_hash
            or image["file_bytes"] != len(guest_bytes)
            or image["extent_bytes"] != size
            or len(data) != size
            or image["extent_sha256"] != source["sha256"]
            or hashlib.sha256(data).hexdigest() != source["sha256"]
        ):
            raise ValueError(f"final DMA qualifier does not match the pinned original image extent: {job}")
        sites = {int(site, 16) if isinstance(site, str) else site for site in row["verified_mfc_sites"]}
        known = commands[job]
        ls_base = int(source["ls_base"], 16)
        if (
            len(sites) != len(row["verified_mfc_sites"])
            or not sites <= known.keys()
            or image.get("ls_base", ls_base) != ls_base
            or sorted(row.get("decoded_mfc_sites", known)) != sorted(known)
            or any(
                not 0 <= site - ls_base <= size - 4
                or struct.unpack_from(">I", data, site - ls_base)[0] != known[site]
                for site in sites
            )
        ):
            raise ValueError(f"final DMA command evidence differs from the original LS image: {job}")
        proof = row["field_proof"]
        if (
            not isinstance(proof, dict)
            or any(type(proof.get(key)) is not bool for key in required_fields)
            or row.get("verified_against_live_execution", False) is not False
        ):
            raise ValueError(f"final DMA qualification has an invalid field or live proof scope: {job}")
        if not row["receipts"]:
            if status != "partial" or any(proof[key] for key in required_fields):
                raise ValueError(f"final DMA field evidence has no pinned worker receipts: {job}")
            preflight[job] = row
            continue
        files.extend(_receipt_files(root, qualification, {"source_files": row["receipts"]}, ev))
        if status == "qualified":
            if (
                not all(proof[key] for key in required_fields)
                or sites != known.keys()
                or not row["source_anchors"]
                or not row["consumer_anchors"]
            ):
                raise ValueError(f"complete DMA audit lacks full field and command evidence: {job}")
            qualified.add(job)
        reviewed[job] = row
    all_complete = set(intermediate["complete_job_ids"]) | qualified
    return {
        "completed": measure(
            "job images",
            "static DMA field audit after independent qualification",
            len(all_complete),
            intermediate["completed"]["denominator"],
            *dict.fromkeys(files),
        ),
        "intermediate_completed": intermediate["completed"]["numerator"],
        "qualified_new_job_ids": sorted(qualified),
        "complete_job_ids": sorted(all_complete),
        "partial_job_ids": sorted(unfinished - qualified),
        "awaiting_audit_job_ids": sorted(unfinished - reviewed.keys()),
        "auditor_reviewed_jobs": [reviewed[job] for job in sorted(reviewed)],
        "auditor_preflight_jobs": [preflight[job] for job in sorted(preflight)],
        "intermediate_manifest": {"source": str(snapshot), "sha256": FROZEN_DMA_INTERMEDIATE_SHA256},
        "verified_live": None,
    }


def _assert_digest(ev, path, expected):
    key = ev.file(path)
    if ev.files[key].get("sha256") != expected:
        raise ValueError(f"source does not match the declared SHA-256: {path}")
    return key


def _edge_captures(root, build, capture, ev, capture_226=None, capture_227=None):
    lane = root / "work/team/resume-20261129/ghidra-runtime-edges"
    guest = root / "work/team/target-0150/EBOOT-0150.elf"
    calls = root / "work/re/full-pass/decomp/calls.tsv"
    phases = ("attempted", "resolved", "invoked", "returned")
    earlier_attempts = None
    outcome = {
        "224": {"status": "unavailable", "stage_counts": None},
        "225": {
            "status": "awaiting_closed_capture",
            "stage_counts": None,
            "instrumentation": None,
        },
    }
    records = ev.table(calls, "kind", "site", "callee")
    baseline = (
        {int(r["site"], 16) for r in records if not r["callee"] and r["kind"] in DYNAMIC_CALLS}
        if records is not None
        else None
    )
    manifest = ev.json(lane / "capture-manifest.json")
    attempts = ev.table(
        lane / "runtime-dispatch-attempts.tsv",
        "image_sha256",
        "exe_sha256",
        "site",
        "target",
        "outcome",
        "occurrences",
        "artifact",
    )
    if manifest and attempts is not None and baseline is not None:
        bindings = [c for c in manifest["captures"] if Path(c["log"]).name == "run-224.log"]
        if bindings:
            pairs = set()
            sites = set()
            rows = 0
            occurrence_count = 0
            builds = {(c["image_sha256"], c["exe_sha256"]) for c in bindings}
            if len(builds) != 1:
                raise ValueError("run 224 contains conflicting guest/host builds")
            guest_hash, exe_hash = next(iter(builds))
            _assert_digest(ev, guest, guest_hash)
            for c in bindings:
                for source in ("log", "map", "exe"):
                    _assert_digest(ev, root / c[source], c[source + "_sha256"])
            eligible = {int(c["site"], 16) for c in bindings}
            for r in attempts:
                if Path(r["artifact"]).name != "run-224.log":
                    continue
                site = int(r["site"], 16)
                pair = (site, int(r["target"], 16))
                if (
                    (r["image_sha256"], r["exe_sha256"]) != (guest_hash, exe_hash)
                    or r["outcome"] != "pre_lookup_attempt"
                    or site not in eligible
                    or pair in pairs
                    or int(r["occurrences"]) <= 0
                ):
                    raise ValueError("invalid run 224 attempt evidence")
                sites.add(site)
                pairs.add(pair)
                rows += 1
                occurrence_count += int(r["occurrences"])
            if occurrence_count != sum(c["expected_occurrences"] for c in bindings):
                raise ValueError("run 224 native attempt totals disagree with pinned capture")
            earlier_attempts = pairs
            outcome["224"] = {
                "status": "closed_attempt_only",
                "guest_sha256": guest_hash,
                "exe_sha256": exe_hash,
                "sites_observed": len(sites),
                "sites_linked": len(eligible),
                "attempt_occurrences": occurrence_count,
                "stage_counts": {
                    "attempted": rows,
                    "resolved": None,
                    "invoked": None,
                    "returned": None,
                    "accessed": None,
                },
                "known_targetless_site_coverage": measure(
                    "guest sites",
                    "exact observed pre-lookup sites present in the frozen static targetless table",
                    len(sites & baseline),
                    len(baseline),
                    calls,
                    lane / "runtime-dispatch-attempts.tsv",
                ),
                "additional_observed_sites": sorted(f"0x{i:08X}" for i in sites - baseline),
                "source": str(lane / "capture-manifest.json"),
            }
    base_sites = None
    if build is not None and (build / "coverage-inputs.json").is_file():
        scope = ev.json(build / "coverage-inputs.json")
        _assert_digest(ev, guest, scope["elf_sha256"])
        _assert_digest(ev, calls, scope["calls_sha256"])
        source = build / "coverage-sites.tsv"
        _assert_digest(ev, source, scope["site_map_sha256"])
        locations = ev.table(source, "site", "ghidra_caller", "lift_owner", "unit")
        base_sites = {int(r["site"], 16) for r in locations}
        control = int(scope["descriptor_control_site"], 16)
        if (
            baseline is None
            or base_sites - {control} != baseline
            or control not in base_sites
            or len(base_sites) != scope["instrumented_sites"]
            or len(locations) != scope["placements"]
        ):
            raise ValueError(
                "instrumentation site map is not the declared targetless population plus control"
            )
        outcome["225"]["instrumentation"] = {
            "guest_sha256": scope["elf_sha256"],
            "source_manifest_sha256": ev.files[str((build / "coverage-inputs.json").resolve())]["sha256"],
            "static_targetless_sites": len(baseline),
            "extra_control_site": f"0x{control:08X}",
            "unique_instrumented_sites": len(base_sites),
            "lifted_placements": len(locations),
            "source": str(source),
        }
    captures = {}
    for run, override in (("225", capture), ("226", capture_226), ("227", capture_227)):
        if run != "225":
            outcome[run] = {"status": "awaiting_closed_capture", "stage_counts": None}
        receipt_path = Path(override) if override is not None else lane / f"run-{run}-manifest.json"
        observed = _authenticated_capture(
            root,
            run,
            receipt_path,
            guest,
            calls,
            baseline,
            base_sites,
            outcome[run],
            ev,
        )
        if observed is not None:
            sites, pairs, raw_returns = observed
            captures[run] = sites, pairs
            if (
                earlier_attempts is not None
                and outcome["224"]["guest_sha256"] == outcome[run]["guest_sha256"]
            ):
                outcome[run]["same_guest_pairs_from_224"] = measure(
                    "distinct guest site/raw-target pairs",
                    f"Pairs seen before lookup in run 224 whose selected implementation returned in run {run}",
                    len(earlier_attempts & raw_returns),
                    len(earlier_attempts),
                    receipt_path,
                    lane / "runtime-dispatch-attempts.tsv",
                )
    outcome["225_226_union"] = None
    identities = (
        "guest_sha256",
        "exe_sha256",
        "prepared_sha256",
        "site_map_sha256",
        "link_map_sha256",
    )
    if {"225", "226"} <= captures.keys():
        if any(outcome["225"][key] != outcome["226"][key] for key in identities):
            raise ValueError("cross-run dispatch union requires the same executable and instrumented scope")
        union = {}
        for phase in phases:
            sites_first, pairs_first = (part[phase] for part in captures["225"])
            sites_second, pairs_second = (part[phase] for part in captures["226"])
            union[phase] = {
                "unique_sites": len(sites_first | sites_second),
                "targetless_sites": measure(
                    "guest sites",
                    "union of original targetless guest sites",
                    len((sites_first | sites_second) & baseline),
                    len(baseline),
                    calls,
                ),
                "extra_targetless_sites_in_226": len((sites_second - sites_first) & baseline),
                "unique_pairs": len(pairs_first | pairs_second),
                "extra_pairs_in_226": len(pairs_second - pairs_first),
                "shared_pairs": len(pairs_first & pairs_second),
            }
        outcome["225_226_union"] = dict(
            guest_sha256=outcome["225"]["guest_sha256"],
            exe_sha256=outcome["225"]["exe_sha256"],
            phases=union,
            memory_access_coverage=None,
        )
        union_source = lane / "run-225-226-union.json"
        verified_union = ev.json(union_source) if union_source.exists() else None
        if verified_union:
            joined = ev.table(
                lane / "run-225-226-returned-union.tsv",
                "image_sha256",
                "site",
                "target",
                "phase",
                "runs",
            )
            earlier, later = (captures[k][1]["returned"] for k in ("225", "226"))
            if (
                joined is None
                or len(joined) != len(earlier | later)
                or {(int(r["site"], 16), int(r["target"], 16)) for r in joined} != earlier | later
                or any(
                    r["phase"] != "returned" or r["image_sha256"] != outcome["225"]["guest_sha256"]
                    for r in joined
                )
                or verified_union["unique_returned_edges"]["union"] != len(joined)
                or verified_union["raw_ghidra_sites_with_returned_target"]["union"]
                != union["returned"]["targetless_sites"]["numerator"]
                or any(
                    verified_union["source_trace_sha256"][k] != outcome[k]["trace_sha256"]
                    for k in ("225", "226")
                )
            ):
                raise ValueError("independent joined return ledger differs from the per-run guest edges")
            outcome["225_226_union"]["independent_returned_ledger"] = str(union_source)
        scenario = root / "work/team/lead-20261128/integration/run-226-receipt.json"
        if scenario.is_file():
            outcome["226"]["two_player_brackets"] = _two_player_brackets(
                scenario, outcome["226"], captures["225"], baseline, ev
            )
    outcome["225_226_227_union"] = None
    outcome["227"]["flight_bracket"] = None
    runs = ("225", "226", "227")
    if set(runs) <= captures.keys():
        if any(outcome["225"][k] != outcome["227"][k] for k in identities):
            raise ValueError(
                "run 227 requires the same guest, host, and instrumented population for a joint metric"
            )
        trace_hashes = {k: outcome[k]["trace_sha256"] for k in runs}
        if len(set(trace_hashes.values())) != len(runs):
            raise ValueError("three-run dispatch evidence must correspond to distinct captures")
        phases_union = {}
        for phase in phases:
            prior_sites = captures["225"][0][phase] | captures["226"][0][phase]
            prior_pairs = captures["225"][1][phase] | captures["226"][1][phase]
            sites_227, pairs_227 = (part[phase] for part in captures["227"])
            reached = (prior_sites | sites_227) & baseline
            phases_union[phase] = {
                "targetless_sites": measure(
                    "guest sites",
                    "union of original targetless guest sites across runs 225, 226 and 227",
                    len(reached),
                    len(baseline),
                    calls,
                ),
                "remaining_targetless_sites": len(baseline - reached),
                "unique_sites_including_controls": len(prior_sites | sites_227),
                "new_targetless_sites_in_227": len((sites_227 - prior_sites) & baseline),
                "shared_targetless_sites_with_227": len((sites_227 & prior_sites) & baseline),
                "unique_site_target_pairs": len(prior_pairs | pairs_227),
                "new_site_target_pairs_in_227": len(pairs_227 - prior_pairs),
                "shared_site_target_pairs_with_227": len(pairs_227 & prior_pairs),
            }
        outcome["225_226_227_union"] = {
            **{key: outcome["225"][key] for key in identities},
            "trace_sha256": trace_hashes,
            "phases": phases_union,
            "memory_access_coverage": None,
        }
        independent = lane / "run-225-226-227-union.json"
        if independent.is_file():
            _check_three_run_union(independent, captures, outcome, baseline, ev)
        flight = lane / "run-227-harness-receipt.json"
        if not flight.is_file():
            flight = root / "work/team/resume-20261129/harness/run227/run-227-receipt.json"
        if flight.is_file():
            outcome["227"]["flight_bracket"] = _flight_227_bracket(
                flight, lane, captures, outcome, baseline, ev
            )
    return outcome


def _check_three_run_union(source, captures, outcome, baseline, ev):
    independent = ev.json(source)
    union = outcome["225_226_227_union"]
    fields = {
        "image_sha256": "guest_sha256",
        "exe_sha256": "exe_sha256",
        "map_sha256": "link_map_sha256",
        "prepared_sha256": "prepared_sha256",
        "site_map_sha256": "site_map_sha256",
    }
    runs = ("225", "226", "227")
    if (
        independent["identity"] != {key: union[alias] for key, alias in fields.items()}
        or independent["trace_sha256"] != union["trace_sha256"]
        or independent["prepared_raw_ghidra_sites"] != len(baseline)
    ):
        raise ValueError("independent three-run dispatch evidence belongs to a different scope")
    phases = tuple(union["phases"])
    provenance = {}
    for run in runs:
        records = ev.table(
            Path(outcome[run]["source"]).parent / f"run-{run}-authenticated-phases.tsv",
            "phase",
            "site",
            "caller",
            "line",
            "raw_target",
            "resolved_target",
        )
        for row in records:
            phase = row["phase"]
            target = row["raw_target" if phase == "attempted" else "resolved_target"]
            key = phase, int(row["site"], 16), int(target, 16)
            caller = int(row["caller"], 16)
            expected, observed = provenance.setdefault(key, (caller, defaultdict(list)))
            if caller != expected:
                raise ValueError("three-run independent edge carries conflicting guest callers")
            observed[run].append(row["line"])
    typed = source.with_name("run-225-226-227-phase-union.tsv")
    rows = ev.table(
        typed,
        "phase",
        "site",
        "caller",
        "target",
        "target_kind",
        "image_sha256",
        "runs",
        *[f"run{run}_lines" for run in runs],
    )
    if rows is None or len(rows) != len(provenance):
        raise ValueError("independent three-run phase ledger is missing or incomplete")
    seen = set()
    for row in rows:
        phase = row["phase"]
        key = phase, int(row["site"], 16), int(row["target"], 16)
        if key in seen or key not in provenance:
            raise ValueError("independent three-run phase ledger contains duplicate or unknown edges")
        seen.add(key)
        caller, lines = provenance[key]
        if (
            row["image_sha256"] != union["guest_sha256"]
            or int(row["caller"], 16) != caller
            or row["target_kind"] != ("raw" if phase == "attempted" else "selected")
            or row["runs"] != ",".join(run for run in runs if run in lines)
            or any(row[f"run{run}_lines"] != ",".join(lines.get(run, ())) for run in runs)
        ):
            raise ValueError("independent three-run phase ledger has wrong raw provenance")
    for phase in phases:
        latest = union["phases"][phase]
        previous = outcome["225_226_union"]["phases"][phase]
        reported = independent["phases"][phase]
        expected = {
            "prior_union_pairs": previous["unique_pairs"],
            "run227_pairs": len(captures["227"][1][phase]),
            "new_pairs": latest["new_site_target_pairs_in_227"],
            "cumulative_pairs": latest["unique_site_target_pairs"],
            "prior_union_raw_sites": previous["targetless_sites"]["numerator"],
            "run227_raw_sites": len(captures["227"][0][phase] & baseline),
            "new_raw_sites": latest["new_targetless_sites_in_227"],
            "cumulative_raw_sites": latest["targetless_sites"]["numerator"],
            "remaining_raw_sites": latest["remaining_targetless_sites"],
            "cumulative_control_pairs": sum(key[0] == phase and key[1] not in baseline for key in provenance),
        }
        if reported != expected:
            raise ValueError("independent three-run phase totals disagree with the reconstructed union")
    union["independent_phase_ledger"] = {
        "summary": str(source),
        "typed_rows": str(typed),
        "rows": len(rows),
    }


def _aircraft_identity(sample):
    if sample is None or sample["round_phase"] != 11 or sample["round_live"] is not True:
        return None
    bound = []
    for p in sample["players"]:
        vehicle = p["vehicle"]
        if (
            p["state"] != "present"
            or p["alive"] is not True
            or p["health"] <= 0
            or not p["mounted"]
            or not vehicle
            or vehicle["role"] != 0
            or vehicle["model_id"] not in (64, 65)
        ):
            return None
        bound.append(
            (
                p["slot"],
                p["pad_port"],
                p["network_slot"],
                p["pawn_id"],
                vehicle["vehicle_id"],
                vehicle["seat_id"],
                vehicle["model_id"],
            )
        )
    if (
        len(bound) != 2
        or {p[:3] for p in bound} != {(0, 0, 0), (1, 1, 1)}
        or any(len({p[i] for p in bound}) != 2 for i in (3, 4, 5))
    ):
        return None
    return tuple(bound)


def _flight_227_bracket(source, lane, captures, outcome, baseline, ev):
    receipt = ev.json(source)
    current, prior_union = outcome["227"], lane / "run-225-226-returned-union.tsv"
    _assert_digest(ev, prior_union, receipt["prior_union_sha256"])
    raw = Path(current["raw_trace_path"])
    required = {
        "observer.jsonl",
        "pilot-recovered.jsonl",
        "recovered-phase-checkpoints.jsonl",
        "run-227-icall.jsonl",
        "run-227-graceful-close.json",
    }
    source_shas = receipt["source_sha256"]
    if (
        not required <= source_shas.keys()
        or source_shas[raw.name] != current["trace_sha256"]
        or receipt["footer"] != current["runtime_footer"]
    ):
        raise ValueError("flight receipt does not bind to the closed authenticated run 227")
    for name, digest in source_shas.items():
        if not re.fullmatch(r"[\w.-]+", name) or name in (".", ".."):
            raise ValueError("run 227 evidence has an invalid artifact path")
        _assert_digest(ev, raw.with_name(name), digest)

    def events(name):
        return [json.loads(line) for line in ev.read(raw.with_name(name)).splitlines()]

    closed = ev.json(raw.with_name("run-227-graceful-close.json"))
    if (
        closed["utc"] != receipt["close_utc"]
        or not closed["posted"]
        or not closed["exited"]
        or closed["exit_code"] != 0
    ):
        raise ValueError("run 227 flight requires the attested normal close")
    observer = [row for row in events("observer.jsonl") if row["kind"] == "sample"]
    samples = {row["flip"]: row for row in observer}
    if len(samples) != len(observer):
        raise ValueError("run 227 observer contains duplicate sample flips")
    pilot = events("pilot-recovered.jsonl")
    command = [(row["flip"], row["pad_port"]) for row in pilot if row["kind"] == "command"]
    adm = [(row["flip"], row["pad_port"]) for row in pilot if row["kind"] == "admission"]
    if command != adm or len(adm) != receipt["commands_admitted"] or any(port != 0 for _, port in adm):
        raise ValueError("run 227 controller motion lacks exact P1 command admission")
    for name, measured in receipt["motion"].items():
        begin, end = measured["flips"]
        if closed["pilot"]["flips"][name] != [begin, end] or (end - begin) % 3:
            raise ValueError("run 227 movement endpoints disagree with the saved pilot")
        actor = tuple(tuple(value) for value in measured["bound_actors"])
        covered = list(range(begin, end + 1, 3))
        if len(covered) != measured["samples"] or any(
            _aircraft_identity(samples.get(flip)) != actor for flip in covered
        ):
            raise ValueError("run 227 movement does not preserve two live aircraft identities")
        a, b = (samples[flip]["players"][0]["vehicle"] for flip in (begin, end))
        dx, dy = (b["position"][i] - a["position"][i] for i in range(2))
        fx, fy = a["forward"][:2]
        gx, gy = b["forward"][:2]
        checked = {
            "xy_ft": math.hypot(dx, dy),
            "signed_forward_ft": (dx * fx + dy * fy) / math.hypot(fx, fy),
            "yaw_deg": math.degrees(math.atan2(fx * gy - fy * gx, fx * gx + fy * gy)),
        }
        if any(not math.isclose(value, measured[key], abs_tol=1e-8) for key, value in checked.items()):
            raise ValueError(
                "run 227 measured aircraft movement disagrees with native positions and headings"
            )

    window = receipt["strict_phase"]
    first, last = (
        datetime.fromisoformat(window[key]) for key in ("first_checkpoint_utc", "last_checkpoint_utc")
    )
    brackets = [
        row
        for row in events("recovered-phase-checkpoints.jsonl")
        if first <= datetime.fromisoformat(row["utc"]) <= last
    ]
    low, high = window["actor_flips"]
    start, end = window["trace_seq_inclusive"]
    expected_flips = list(range(low, high + 1, 3))
    bound = _aircraft_identity(samples.get(low))
    if (
        not first < last < datetime.fromisoformat(closed["utc"])
        or not bound
        or (high - low) % 3
        or low <= max(row["flips"][1] for row in receipt["motion"].values())
        or len(expected_flips) != window["actor_samples"]
        or len(brackets) != window["checkpoints"]
        or (brackets[0]["trace_seq"], brackets[-1]["trace_seq"]) != (start - 1, end)
        or (brackets[0]["actor_before"]["flip"], brackets[-1]["actor_after"]["flip"]) != (low, high)
        or any(_aircraft_identity(samples.get(flip)) != bound for flip in expected_flips)
        or any(
            samples.get(row[key]["flip"]) != row[key]
            for row in brackets
            for key in ("actor_before", "actor_after")
        )
    ):
        raise ValueError(
            "run 227 bracket does not preserve both occupied seats at the native three-flip cadence"
        )
    stage_order = ["attempted", "resolved", "invoked", "returned"]
    dispatch = events(raw.name)[:-1]
    inside = [row for row in dispatch if start <= row["seq"] <= end]
    attempts = defaultdict(list)
    for row in inside:
        attempts[row["thread_id"], row["attempt_id"]].append(row)
    returned = {
        (rows[-1]["site"], rows[-1]["resolved_target"])
        for rows in attempts.values()
        if [row["phase"] for row in rows] == stage_order and len({row["site"] for row in rows}) == 1
    }
    prior = captures["225"][1]["returned"] | captures["226"][1]["returned"]
    unseen = {(site, target) for site, target in returned - prior if site in baseline}
    if (len(returned), len(unseen), len({s for s, _ in unseen} - {s for s, _ in prior})) != tuple(
        window[key] for key in ("four_stage_pairs", "new_targetless_pairs", "new_targetless_sites")
    ):
        raise ValueError("run 227 flight-bracket counts differ from authenticated trace and historic union")
    independent_source = lane / "run-227-dual-seated-summary.json"
    independent = ev.json(independent_source) if independent_source.is_file() else None
    independent_path = None
    if independent is not None:
        phases_path = lane / "run-227-dual-seated-phases.tsv"
        all_typed = Path(current["source"]).with_name("run-227-authenticated-phases.tsv")
        typed_rows = ev.table(all_typed, "seq")
        bracket_rows = ev.table(phases_path, "seq")
        phases = {}
        for phase in stage_order:
            target = "raw_target" if phase == "attempted" else "resolved_target"
            pairs = {
                (row["site"], row[target])
                for row in inside
                if row["phase"] == phase and row["site"] in baseline
            }
            old = captures["225"][1][phase] | captures["226"][1][phase]
            sites = {site for site, _ in pairs}
            phases[phase] = dict(
                pairs=len(pairs),
                raw_sites=len(sites),
                new_pairs=len(pairs - old),
                new_raw_sites=len(sites - {site for site, _ in old}),
            )
        if (
            bracket_rows != [r for r in typed_rows if start <= int(r["seq"]) <= end]
            or independent["harness_receipt_sha256"] != ev.files[str(source.resolve())]["sha256"]
            or independent["source_sha256"] != source_shas
            or independent["phases"] != phases
            or independent["trace_seq_bounds"] != [start, end]
            or independent["native_flip_bounds"] != [low, high]
            or independent["trace_rows"] != len(inside)
            or independent["native_actor_samples"] != len(expected_flips)
        ):
            raise ValueError("independent 227 flight evidence differs from the authenticated bracket")
        independent_path = str(independent_source)
    return {
        "source": str(source),
        "independent_bracket": independent_path,
        "native_sample_cadence_flips": 3,
        "checkpoint_scope": window,
        "motion": receipt["motion"],
        "commands_admitted_in_motion": len(adm),
        "records_in_bracket": len(inside),
        "contact_kill_or_results_proof": None,
    }


def _two_player_brackets(source, run, prior, baseline, ev):
    receipt = ev.json(source)
    trace = receipt["trace"]
    if trace["sha256"] != run["trace_sha256"]:
        raise ValueError("two-player bracket belongs to a different run trace")
    for key in ("phase_checkpoints", "observer_file", "trace"):
        _assert_digest(ev, receipt[key]["path"], receipt[key]["sha256"])
    markers = {
        r["utc"]: r for r in map(json.loads, ev.read(receipt["phase_checkpoints"]["path"]).splitlines())
    }
    samples = {
        r["flip"]: r
        for r in map(json.loads, ev.read(receipt["observer_file"]["path"]).splitlines())
        if r.get("kind") == "sample"
    }
    records = [
        r for r in map(json.loads, ev.read(trace["path"]).splitlines()) if r["kind"] == "indirect_coverage"
    ]
    result = []
    for window in receipt["two_player_brackets"]:
        for edge, seq in (("from", "seq_exclusive"), ("to", "seq_inclusive")):
            marker = markers[window[edge + "_utc"]]
            flip = window[edge + "_flip"]
            if marker["trace_seq"] != window[seq] or any(
                marker[k]["flip"] != flip for k in ("actor_before", "actor_after")
            ):
                raise ValueError("recorded two-player checkpoint has mismatched actor/trace endpoints")
        ticks = range(window["from_flip"], window["to_flip"] + 1)
        for tick in ticks:
            s = samples.get(tick)
            if (
                not s
                or s["round_phase"] != 11
                or s["round_live"] is not True
                or {
                    p["slot"]
                    for p in s["players"]
                    if p["alive"] is True and p["state"] == "present" and p["health"] > 0
                }
                != {0, 1}
            ):
                raise ValueError("two-player window lacks uninterrupted live actor samples")
        inside = [r for r in records if window["seq_exclusive"] < r["seq"] <= window["seq_inclusive"]]
        if len(inside) != window["rows"] or len(ticks) != window["all_flips_two_live"]:
            raise ValueError("two-player window has a different sample or event count")
        for phase, expected in window["targetless_per_phase"].items():
            pairs = {
                (
                    r["site"],
                    r["raw_target"] if phase == "attempted" else r["resolved_target"],
                )
                for r in inside
                if r["phase"] == phase and r["site"] in baseline
            }
            sites = {site for site, _ in pairs}
            if (
                len(sites),
                len(pairs),
                len(sites - prior[0][phase]),
                len(pairs - prior[1][phase]),
            ) != tuple(expected[k] for k in ("sites", "pairs", "new_sites_vs225", "new_pairs_vs225")):
                raise ValueError("two-player window differs from its source events")
        result.append(window)
    return {
        "source": str(source),
        "windows": result,
        "scope": "Host trace-sequence bounds bracketed by native actor samples. Individual dispatch records carry no guest flip.",
    }


def _mapped_offset(ranges, address, size):
    for base, end, offset in ranges:
        if base <= address and address + size <= end:
            return offset + address - base
    raise ValueError(f"address {address:#x} falls outside file-backed ranges")


def _elf_load_ranges(image, *, executable=False):
    if image[:6] != b"\x7fELF\x02\x02":
        raise ValueError("expected a big-endian ELF64 guest")
    (ph,) = struct.unpack_from(">Q", image, 32)
    width, count = struct.unpack_from(">HH", image, 54)
    ranges = []
    for i in range(count):
        kind, flags, offset, base, _, size = struct.unpack_from(">II4Q", image, ph + i * width)
        if kind == 1 and (not executable or flags & 1):
            ranges.append((base, base + size, offset))
    return ranges


def _verified_link_placements(guest, host, map_file, linked, sites, ev):
    """Independently recheck the 227 PPC bctrl and linked x86 argument/call."""
    ppu, pe = ev.binary(guest), ev.binary(host)
    if pe[:2] != b"MZ":
        raise ValueError("run 227 requires a PE32+ host")
    guest_ranges = _elf_load_ranges(ppu, executable=True)

    (nt,) = struct.unpack_from("<I", pe, 0x3C)
    if pe[nt : nt + 4] != b"PE\x00\x00" or struct.unpack_from("<H", pe, nt + 24)[0] != 0x20B:
        raise ValueError("run 227 host executable is not a PE32+ image")
    sections = struct.unpack_from("<H", pe, nt + 6)[0]
    optional = struct.unpack_from("<H", pe, nt + 20)[0]
    image_base = struct.unpack_from("<Q", pe, nt + 48)[0]
    host_ranges = []
    for i in range(sections):
        section = nt + 24 + optional + i * 40
        base, size, offset = struct.unpack_from("<III", pe, section + 12)
        (flags,) = struct.unpack_from("<I", pe, section + 36)
        if flags & 0x20000000:
            host_ranges.append((image_base + base, image_base + base + size, offset))

    symbols = {}
    owners = {row["lift_owner"] for row in linked}
    for line in ev.read(map_file).splitlines():
        parts = line.split()
        if len(parts) < 3 or not re.fullmatch(r"[0-9a-fA-F]{16}", parts[2]):
            continue
        if parts[1] == "port_icall_coverage_dispatch":
            symbols["wrapper"] = int(parts[2], 16)
        elif match := re.match(r"\?func_([0-9a-fA-f]{8})@@YAX", parts[1]):
            name = f"0x{int(match[1], 16):08X}"
            if name in owners:
                symbols[name] = int(parts[2], 16)
    prepared = {(row["site"], row["lift_owner"], row["unit"]) for row in sites}
    distinct_branches = set()
    for row in linked:
        site, arg, branch = (int(row[key], 16) for key in ("site", "host_site_arg_va", "host_call_va"))
        owner, wrapper = (int(row[key], 16) for key in ("host_owner_va", "host_wrapper_va"))
        guest_offset = _mapped_offset(guest_ranges, site, 4)
        argument_offset = _mapped_offset(host_ranges, arg, 5)
        branch_offset = _mapped_offset(host_ranges, branch, 5)
        if (
            (row["site"], row["lift_owner"], row["unit"]) not in prepared
            or struct.unpack_from(">I", ppu, guest_offset)[0] != 0x4E800421
            or not owner <= arg < branch
            or symbols.get(row["lift_owner"]) != owner
            or symbols.get("wrapper") != wrapper
            or branch in distinct_branches
            or pe[argument_offset] != 0xBA
            or struct.unpack_from("<I", pe, argument_offset + 1)[0] != site
            or pe[branch_offset] not in (0xE8, 0xE9)
            or branch + 5 + struct.unpack_from("<i", pe, branch_offset + 1)[0] != wrapper
        ):
            raise ValueError(
                f"linked PC evidence disagrees with guest bctrl or host site/branch at {site:#x}"
            )
        distinct_branches.add(branch)
    return len(distinct_branches)


def _authenticated_capture(root, run, receipt_path, guest, calls, baseline, base_sites, result, ev):
    phases = ("attempted", "resolved", "invoked", "returned")
    phases_path = receipt_path.parent / f"run-{run}-authenticated-phases.tsv"
    summary_path = receipt_path.parent / f"run-{run}-summary.json"
    linked_path = receipt_path.parent / f"run-{run}-linked-sites.tsv"
    if not all(p.is_file() for p in (receipt_path, phases_path, summary_path, linked_path)):
        return None
    receipt = ev.json(receipt_path)
    summary = ev.json(summary_path)
    if receipt["version"] != 1:
        raise ValueError(f"unsupported capture manifest version in run {run}")
    _assert_digest(ev, guest, receipt["image_sha256"])
    _assert_digest(ev, root / receipt["exe"], receipt["exe_sha256"])
    for field in ("map", "site_map", "prepared"):
        _assert_digest(ev, root / receipt[field], receipt[field + "_sha256"])
    prepared = ev.json(root / receipt["prepared"])
    if (
        prepared["elf_sha256"] != receipt["image_sha256"]
        or prepared["site_map_sha256"] != receipt["site_map_sha256"]
    ):
        raise ValueError(f"run {run} belongs to a different instrumentation build")
    _assert_digest(ev, calls, prepared["calls_sha256"])
    site_rows = ev.table(root / receipt["site_map"], "site", "ghidra_caller")
    site_scope = {int(r["site"], 16) for r in site_rows}
    control = int(prepared["descriptor_control_site"], 16)
    if (
        baseline is None
        or control in baseline
        or site_scope != baseline | {control}
        or (base_sites is not None and site_scope != base_sites)
        or len(site_scope) != prepared["instrumented_sites"]
        or len(site_rows) != prepared["placements"]
    ):
        raise ValueError(f"run {run} source sites differ from the frozen instrumentation population")
    trace = root / receipt["artifact"]
    _assert_digest(ev, trace, receipt["trace_sha256"])
    if summary["verified_trace_sha256"] != receipt["trace_sha256"]:
        raise ValueError(f"run {run} authenticated summary does not bind to the raw trace")
    raw = ev.read(trace)
    lines = raw.splitlines()
    footer = json.loads(lines[-1]) if lines else {}
    if (
        footer.get("schema") != 1
        or footer.get("kind") != "indirect_coverage_summary"
        or footer != summary["source_summary"]
    ):
        raise ValueError(f"run {run} requires the verified closing runtime footer")
    verified = ev.table(
        phases_path,
        "image_sha256",
        "exe_sha256",
        "trace_sha256",
        "site",
        "raw_target",
        "resolved_target",
        "phase",
        "line",
        "seq",
        "attempt_id",
        "thread_id",
    )
    observed = {p: set() for p in phases}
    paths = {p: set() for p in phases}
    rows_per_phase = Counter()
    returned_by_raw_target = set()
    linked_rows = ev.table(linked_path, "site", "caller", "host_call_va", "guest_opcode")
    linked_sites = {int(r["site"], 16) for r in linked_rows}
    source_caller = {int(r["site"], 16): int(r["ghidra_caller"], 16) for r in site_rows}
    if linked_sites - site_scope or any(
        int(r["guest_opcode"], 16) != 0x4E800421 or source_caller[int(r["site"], 16)] != int(r["caller"], 16)
        for r in linked_rows
    ):
        raise ValueError(f"run {run} linked sites differ from the guest bctrl scope")
    for n, row in enumerate(verified, 1):
        phase = row["phase"]
        site = int(row["site"], 16)
        actual_line = int(row["line"])
        if (
            phase not in observed
            or site not in linked_sites
            or (base_sites is not None and site not in base_sites)
        ):
            raise ValueError(f"authenticated phase or site does not match its run {run} scope")
        if (
            any(row[k] != receipt[k] for k in ("image_sha256", "exe_sha256", "trace_sha256"))
            or actual_line != n
            or n >= len(lines)
        ):
            raise ValueError(f"run {run} phase provenance or raw line number mismatch")
        item = json.loads(lines[n - 1])
        raw_target = int(row["raw_target"], 16)
        selected = int(row["resolved_target"], 16) if row["resolved_target"] else None
        if (
            item.get("schema") != 1
            or item.get("kind") != "indirect_coverage"
            or item["phase"] != phase
            or (run == "227" and item["seq"] != n)
            or item["site"] != site
            or item["raw_target"] != raw_target
            or item["resolved_target"] != selected
            or any(item[k] != int(row[k]) for k in ("seq", "attempt_id", "thread_id"))
        ):
            raise ValueError(f"run {run} phase row disagrees with its native trace")
        observed[phase].add(site)
        paths[phase].add((site, raw_target if phase == "attempted" else selected))
        if phase == "returned":
            returned_by_raw_target.add((site, raw_target))
        rows_per_phase[phase] += 1
    if (
        len(verified) + 1 != len(lines)
        or footer["retained"] != len(verified)
        or set(footer["phases"]) != set(phases)
        or any(rows_per_phase[p] != footer["phases"][p]["written"] for p in phases)
        or dict(rows_per_phase) != summary["persisted_phase_rows"]
        or len(paths["returned"]) != summary["unique_returned_edges"]
        or set.union(*observed.values()) != linked_sites
        or len(linked_sites & baseline) != summary["observed_ghidra_raw_sites"]
        or len(observed["returned"] & baseline) != summary["returned_ghidra_raw_sites"]
    ):
        raise ValueError(f"run {run} authenticated totals disagree with the closed trace")
    if run == "227":
        returned = ev.table(receipt_path.parent / "run-227-returned-edges.tsv", "phase", "site", "line")
        if (
            returned is None
            or returned != [r for r in verified if r["phase"] == "returned"]
            or any(
                footer["phases"][phase].get(field) != 0
                for phase in phases
                for field in ("dropped_capacity", "dropped_sink")
            )
            or len(linked_rows) != summary["linked_site_placements"]
        ):
            raise ValueError(
                "run 227 requires exact returned rows, linked placements, and a trace with zero drops"
            )
        result["verified_binary_linked_placements"] = _verified_link_placements(
            guest, root / receipt["exe"], root / receipt["map"], linked_rows, site_rows, ev
        )
        result["raw_trace_path"] = str(trace)
    result.update(
        status="closed_authenticated",
        guest_sha256=receipt["image_sha256"],
        exe_sha256=receipt["exe_sha256"],
        trace_sha256=receipt["trace_sha256"],
        prepared_sha256=receipt["prepared_sha256"],
        site_map_sha256=receipt["site_map_sha256"],
        link_map_sha256=receipt["map_sha256"],
        denominator_targetless_sites=len(baseline),
        unique_linked_host_calls=len({r["host_call_va"] for r in linked_rows}),
        distinct_returned_control_targets=len(
            {target for site, target in paths["returned"] if site == control}
        ),
        stage_counts={p: len(paths[p]) for p in phases} | {"accessed": None},
        persisted_phase_rows=dict(rows_per_phase),
        distinct_sites_by_phase={p: len(observed[p]) for p in phases},
        observed_static_targetless_sites={p: len(observed[p] & baseline) for p in phases}
        if baseline is not None
        else None,
        scope="Distinct site/target pairs per phase; invocation is the pre-call boundary and return is after the first selected host implementation. Guest memory access is not measured.",
        source=str(receipt_path),
        runtime_footer=footer,
    )
    return observed, paths, returned_by_raw_target


def _workstreams(root, domains, ev):
    """Join machine-readable counts on their own denominators. Foreign scope has no credit."""
    lane = root / "work/team/resume-20261129"
    scripts = lane / "ghidra-scripts/dispatch.json"
    data = ev.json(scripts)
    if data:
        elf_sha = ev.files[domains["ppu"]["input"]].get("sha256")
        if elf_sha and data["elf_sha256"] != elf_sha:
            raise ValueError("TVM3 dispatch receipt is for a different PPU executable")
        total = sum(r["members"] for r in data["archives"].values())
        if total != len(data["scripts"]) or len({r["member"] for r in data["scripts"]}) != total:
            raise ValueError("TVM3 per-archive totals and script members disagree")
        domains["scripts"]["cross_archive_dispatch"] = {
            "members": total,
            "archive_members": {k: v["members"] for k, v in data["archives"].items()},
            "distinct_member_hashes": len({r["sha256"] for r in data["scripts"]}),
            "statically_reachable_natives": measure(
                "registered native IDs",
                "TVM3 static reachability across loaded base, update and two booster archives",
                data["distinct_reachable_native_ids"],
                data["registered_native_count"],
                scripts,
            ),
            "statically_reachable_opcodes": measure(
                "opcode cases",
                "observed reachable opcodes in six input archives and case table",
                data["distinct_reachable_opcodes"],
                len(data["opcode_cases"]),
                scripts,
            ),
        }
    session = lane / "ghidra-session/audit.json"
    data = ev.json(session)
    if data:
        domains["online"]["session_stage_audit"] = {
            "stages": data["stage_count"],
            "status": data["credit"],
            "guest_body_count": len(data["guest_bodies"]),
            "direct_or_import_sites": len(data["verified_direct_or_import_call_sites"]),
            "archive_witnesses": len(data["archive_refs"]),
            "source": str(session),
        }
    images = lane / "ghidra-images/executable-inventory.json"
    data = ev.json(images)
    if data:
        domains["prx"]["wider_image_identity_audit"] = {
            "distinct_title_images": len(data["game"]["distinct_images"]),
            "title_scopes": len(data["game"]["title_scopes"]),
            "firmware_copies": [
                {
                    "version": r["version"],
                    "module_paths": len(r["modules"]),
                    "root": r["root"],
                }
                for r in data["firmware"]
            ],
            "scan_errors": data["scan_errors"],
            "source": str(images),
        }
    disc = lane / "ghidra-images/disc-export-receipt.json"
    data = ev.json(disc)
    if data:
        disc_input = ev.file(root / "work/bin/EBOOT.elf")
        digest = ev.files[disc_input].get("sha256")
        if digest and digest != data["input_sha256"]:
            raise ValueError("Disc Ghidra export receipt is for a different retail EBOOT")
        output = Path(data["root"]) / "output"
        verified_outputs = {}
        expected_outputs = dict(data["files"])
        for fallback in data.get("decompile_fallbacks", {}).values():
            expected_outputs.update(fallback["files"])
        for name, expected in expected_outputs.items():
            if not name or Path(name).name != name:
                raise ValueError("disc output receipt requires a plain filename")
            key = ev.file(output / name)
            actual = ev.files[key]
            status = (
                "missing"
                if "sha256" not in actual
                else (
                    "matched"
                    if (actual["sha256"], actual["bytes"]) == (expected["sha256"], expected["bytes"])
                    else "mismatch"
                )
            )
            verified_outputs[name] = {"file": key, "status": status}
        available = (
            digest is not None
            and bool(data["files"])
            and all(verified_outputs[k]["status"] == "matched" for k in data["files"])
        )
        if not available:
            ev.gap(
                "ppu",
                "Retail-disc input or output did not match the saved export evidence. See verified_outputs.",
            )
        domains["ppu"]["retail_disc"] = {
            "input": disc_input,
            "receipt_input_sha256": data["input_sha256"],
            "ghidra_functions": data["functions"],
            "thunks": data["thunks"],
            "descriptor_matches": measure(
                "OPD entry points",
                "retail disc descriptors present in its exported Ghidra program",
                data["matched_opd"] if available else None,
                data["expected_opd"],
                disc,
            ),
            "pseudocode": measure(
                "non-thunk PPU entries",
                "nonempty Ghidra C text for attempted retail-disc functions",
                data["decompile_nonempty"] if available else None,
                data["decompile_attempts"],
                disc,
            ),
            "empty_outputs": data["decompile_empty"],
            "separate_fallbacks": data.get("decompile_fallbacks", {}),
            "output_files": data["files"],
            "verified_outputs": verified_outputs,
        }
    sound = lane / "ghidra-audio/census.json"
    data = ev.json(sound)
    if data:
        domains["audio"]["indexed_function_groups"] = {
            k: v["functions_with_pseudocode"] for k, v in data["functions"].items()
        }
        domains["audio"]["asset_digest_receipt"] = {
            "source": str(sound),
            "formats": {
                k: {
                    "paths": v["paths"],
                    "distinct": v["unique"],
                    "missing": v["missing"],
                    "mismatch": v["mismatch"],
                }
                for k, v in data["assets"].items()
            },
        }
    indirect = lane / "ghidra-indirect/count-summary.json"
    data = ev.json(indirect)
    if data:
        domains["ppu"]["indirect_site_sample"] = {
            "function_scope": data["scope_functions"],
            "before": data["before"],
            "after": data["after"],
            "source": str(indirect),
        }
        ledger = lane / "ghidra-indirect/site-ledger.tsv"
        source = root / "work/re/full-pass/decomp/calls.tsv"
        sites = ev.table(ledger, "caller", "site", "before", "after")
        calls = ev.table(source, "caller", "site", "kind", "callee")
        if sites is not None and calls is not None:
            cohort = {(int(r["caller"], 16), int(r["site"], 16)) for r in sites}
            population = {
                (int(r["caller"], 16), int(r["site"], 16))
                for r in calls
                if r["kind"] in DYNAMIC_CALLS and not r["callee"]
            }
            if (
                len(cohort) != len(sites)
                or not cohort <= population
                or len({pc for _, pc in population}) != len(population)
                or any(r["before"] != "unresolved CALLIND" for r in sites)
                or Counter(r["caller"] for r in sites) != data["scope_functions"]
                or Counter(r["after"] for r in sites) != data["after"]
                or data["before"]["unresolved"] != len(cohort)
            ):
                raise ValueError("indirect site sample fails caller/site lineage or outcome partition")
            domains["ppu"]["indirect_site_sample"]["nested_in_targetless_table"] = measure(
                "distinct guest call sites",
                "same caller and guest site in the original targetless dynamic-call table",
                len(cohort),
                len(population),
                ledger,
                source,
            )
    rsx = lane / "ghidra-rsx/program-index.json"
    data = ev.json(rsx)
    if data:
        per_stage = Counter(r["stage"] for r in data["payloads"])
        keys = {(r["stage"], r["sha256_payload"]) for r in data["payloads"]}
        if len(keys) != len(data["payloads"]):
            raise ValueError("duplicate stage/payload digest in RSX index")
        observed = Counter(p["status"] for capture in data["captured"] for p in capture["programs"])
        domains["rsx"]["archive_program_audit"] = {
            "distinct_stage_payloads": dict(per_stage),
            "archives": data["archives"],
            "errors": data["errors"],
            "capture_frames": len(data["captured"]),
            "capture_program_occurrences_by_status": dict(observed),
            "source": str(rsx),
        }
    render = lane / "ghidra-render/coverage.json"
    data = ev.json(render)
    if data:
        domains["rsx"]["ppu_render_analysis"] = {
            k: data[k]
            for k in (
                "scoped_render_rows",
                "combined_rows",
                "boundary_ledger_rows",
                "unresolved_indirect_calls",
                "class_tables_touched",
                "class_slot_rows",
                "historical_passes_with_matching_draw",
            )
        }
        domains["rsx"]["ppu_render_analysis"]["source"] = str(render)
    dma = lane / "ghidra-spu-dma/coverage.json"
    data = ev.json(dma)
    if data:
        domains["spu"]["job_dma_roles"] = {
            "source": str(dma),
            "current": data["current"],
            "scope": data["scope"],
            "verified_live": data["verified_against_live_execution"],
        }
    baseline = lane / "ghidra-spu/baseline/per-image.tsv"
    corrected = lane / "ghidra-spu/corrected/per-image.tsv"
    sums = (
        "ranges",
        "functions",
        "decompiled",
        "failed",
        "decoded",
        "undecoded",
        "userop",
        "no_pcode",
        "no_pcode_nonhint",
        "direct_pcode",
        "no_function",
        "headless_pcode_diagnostics",
    )
    base_rows = ev.table(baseline, "image", "sha256", *sums)
    changed_rows = ev.table(corrected, "image", "sha256", *sums)
    if base_rows is not None:
        known = set(domains["spu"]["embedded_hashes"] or [])
        snapshots = {row["sha256"]: row for row in base_rows}
        if len(snapshots) != len(base_rows) or set(snapshots) != known:
            raise ValueError("baseline SPU receipts disagree with original image identities")
        raw_summaries = domains["spu"].get("ghidra", {}).get("per_image_summary_counts") or {}
        if any(
            digest not in snapshots or any(int(snapshots[digest][k]) != v for k, v in values.items())
            for digest, values in raw_summaries.items()
        ):
            raise ValueError("baseline SPU table differs from its original per-image Ghidra summaries")
        pinned_source = root / "tools/regenerate_spu_manifest.json"
        pinned = ev.json(pinned_source)
        if pinned:
            baseline_ranges = {r["sha256"]: int(r["ranges"]) for r in base_rows}
            if baseline_ranges != {im["sha256"]: len(im["functions"]) for im in pinned["images"]}:
                raise ValueError("per-image SPU range counts differ from the pinned lifter input")
            words = {im["sha256"]: sum((b - a) // 4 for a, b in im["functions"]) for im in pinned["images"]}
            if any(
                int(r["decoded"]) + int(r["undecoded"]) != words.get(r["sha256"])
                for r in base_rows + (changed_rows or [])
            ):
                raise ValueError(
                    "per-image SPU decoded word population differs from the pinned instruction ranges"
                )
        for row in base_rows + (changed_rows or []):
            r = {k: int(row[k]) for k in sums}
            if (
                min(r.values()) < 0
                or r["decompiled"] + r["failed"] != r["functions"]
                or r["functions"] + r["no_function"] != r["ranges"]
                or r["userop"] + r["no_pcode"] + r["direct_pcode"] != r["decoded"]
                or r["no_pcode_nonhint"] > r["no_pcode"]
            ):
                raise ValueError("inconsistent per-image SPU result partitions")
        replacements = {}
        for row in changed_rows or []:
            key = row["sha256"]
            original = snapshots.get(key)
            if (
                not original
                or key in replacements
                or original["image"] != row["image"]
                or original["ranges"] != row["ranges"]
            ):
                raise ValueError("SPU recheck must replace a matching baseline image and ranges")
            replacements[key] = row
        latest = snapshots | replacements
        domains["spu"]["latest_per_image"] = {
            "scope": "each payload counted once; a completed corrected-processor rerun supersedes its matching baseline",
            "distinct_payloads": len(latest),
            "corrected_payloads": len(replacements),
            "baseline_only_payloads": len(latest) - len(replacements),
            "counts": {k: sum(int(r[k]) for r in latest.values()) for k in sums},
            "baseline_images_matched_to_original_ghidra_summaries": len(raw_summaries)
            if raw_summaries
            else None,
            "sources": [str(baseline)] + ([str(corrected)] if changed_rows is not None else []),
        }


def _check_pass2_baseline(root, domains, ev):
    path = root / "work/team/resume-20261129/ghidra-coverage/pass2-baseline.json"
    if not path.is_file():
        return None
    _assert_digest(ev, path, FROZEN_PASS2_SHA256)
    frozen = ev.json(path)
    sections = {
        "historical_dispatch_union": ("ppu", "dispatch_evidence", "225_226_union"),
        "historical_roles": ("ppu", "mechanical_role_overlays"),
        "historical_bookmark_readback": ("ppu", "reopened_bookmarks"),
        "historical_spu_dma": ("spu", "corpus_dma_roles"),
    }

    def descend(tree, keys):
        for key in keys:
            tree = tree.get(key) if tree is not None else None
        return tree

    verified, unavailable = [], []
    for label, keys in sections.items():
        current = descend(domains, keys)
        if current is None:
            unavailable.append(label)
        elif current == descend(frozen["domains"], keys):
            verified.append(label)
        else:
            raise ValueError(f"refreshed audit changed a frozen baseline section: {label}")
    return {
        "source": str(path),
        "sha256": FROZEN_PASS2_SHA256,
        "frozen_source_files": len(frozen["source_files"]),
        "frozen_missing_files": len(frozen["missing_files"]),
        "equal_sections": verified,
        "unavailable_sections": unavailable,
    }


def _verify_global_bank_binding(image, declaration, acquisition, calls, strings):
    """Recheck the two TOC-derived argument definitions at the first bank acquisition."""
    entry_label, colon, binding = declaration.partition(":")
    slot_label, arrow, bank = binding.partition("<-")
    if not (colon and arrow and bank.strip()):
        raise ValueError("invalid static sound bank binding receipt")
    entry = int(entry_label, 16)
    slot = int(slot_label.strip().rsplit("_", 1)[-1], 16)
    bank = bank.strip()
    caller = f"0x{entry:08X}"
    sites = [
        int(row["site"], 16)
        for row in calls
        if row["kind"] == "direct"
        and row["caller"] == caller
        and row["callee"]
        and int(row["callee"], 16) == acquisition
    ]
    if not sites or min(sites) - 20 <= entry + 12:
        raise ValueError("sound bank acquisition site has no verified argument window")
    site = min(sites)
    ranges = _elf_load_ranges(image)
    code_ranges = _elf_load_ranges(image, executable=True)

    def word(address, mapping=ranges):
        return struct.unpack_from(">I", image, _mapped_offset(mapping, address, 4))[0]

    def d_form(address, opcode, base, expected=None):
        insn = word(address, code_ranges)
        register = (insn >> 21) & 31
        if (
            insn >> 26 != opcode
            or (insn >> 16) & 31 != base[0]
            or (expected is not None and register != expected)
        ):
            raise ValueError("sound bank argument definition differs from the pinned PPC instruction layout")
        displacement = (insn & 0xFFFF) - ((insn & 0x8000) << 1)
        value = base[1] + displacement
        return register, word(value) if opcode == 32 else value

    def require_preserved(register, definition, use):
        for address in range(definition + 4, use, 4):
            insn = word(address, code_ranges)
            opcode = insn >> 26
            arithmetic = opcode in (24, 30) or (opcode == 31 and (insn >> 1) & 1023 == 444)
            if opcode in (14, 32):
                destination = (insn >> 21) & 31
            elif arithmetic or (opcode == 62 and insn & 3 == 1):
                destination = (insn >> 16) & 31
            elif (opcode == 62 and insn & 3 == 0) or (opcode == 18 and insn & 1 and register >= 14):
                continue
            else:
                raise ValueError("unsupported PPC instruction in the sound bank argument window")
            if destination == register:
                raise ValueError("a sound bank argument definition was overwritten before use")

    # The ELF entry is a function descriptor containing the module TOC.
    (descriptor,) = struct.unpack_from(">Q", image, 24)
    table = d_form(entry + 12, 32, (2, word(descriptor + 4)))
    origin = d_form(site - 20, 32, table)
    _, name_pointer = d_form(site - 16, 32, table, expected=5)
    slot_base = d_form(site - 12, 14, origin)
    _, slot_pointer = d_form(site - 4, 14, slot_base, expected=4)
    require_preserved(table[0], entry + 12, site - 16)
    require_preserved(origin[0], site - 20, site - 12)
    require_preserved(5, site - 16, site)
    require_preserved(slot_base[0], site - 12, site - 4)
    link = word(site, code_ranges)
    jump = (link & 0x03FFFFFC) - ((link & 0x02000000) << 1)
    name = bank.encode("ascii") + b"\x00"
    offset = _mapped_offset(ranges, name_pointer, len(name))
    if (
        link & 0xFC000003 != 0x48000001
        or site + jump != acquisition
        or slot_pointer != slot
        or image[offset : offset + len(name)] != name
        or (caller, f"0x{name_pointer:08X}", bank) not in strings
    ):
        raise ValueError("original sound bank call does not bind the declared slot and name")


def _sound_pass2(root, ev):
    lane = root / "work/team/resume-20261129/pass2-sound"
    receipt = lane / "summary.json"
    if not receipt.is_file():
        return None
    summary = ev.json(receipt)
    source = lane / "global-direct-cues.tsv"
    _assert_digest(ev, source, summary["output_tsv_sha256"])
    rows = ev.table(
        source,
        "function",
        "cue",
        "c_line",
        "elf_string",
        "disc_index",
        "update_0150_index",
        "indexed_direct_play_sites_in_function",
    )
    full = root / "work/re/full-pass/decomp"
    guest = root / "work/team/target-0150/EBOOT-0150.elf"
    calls, strings = full / "calls.tsv", full / "strings.tsv"
    call_rows = ev.table(calls, "caller", "callee", "kind", "site")
    direct = Counter(
        row["caller"] for row in call_rows if row["kind"] == "direct" and row["callee"] == "0x003CB928"
    )
    xrefs = {
        (row["function"], row["string"], row["text"])
        for row in ev.table(strings, "function", "string", "text", "via")
        if row["via"] == "direct"
    }
    _verify_global_bank_binding(ev.binary(guest), summary["bank_slot_binding"], 0x003E4450, call_rows, xrefs)
    banks = {
        "disc": root / "Game/BCES00008/PS3_GAME/USRDIR/sound/scream/global.bnk",
        "update_0150": Path(
            "D:/Tools/RPCS3-claude-0150/dev_hdd0/game/BCES00008/USRDIR/sound/scream/global.bnk"
        ),
    }
    for version, path in banks.items():
        key = _assert_digest(ev, path, summary["bank_inputs"][version]["sha256"])
        if ev.files[key]["bytes"] != summary["bank_inputs"][version]["bytes"]:
            raise ValueError("global sound bank length differs from the source receipt")
    found = Counter(row["function"] for row in rows)
    before = [row for row in rows if row["disc_index"]]
    after = [row for row in rows if row["update_0150_index"]]
    inventory = {
        "direct_literal_calls": len(rows),
        "consumer_functions": len(found),
        "distinct_cues": len({row["cue"] for row in rows}),
        "disc_present_calls": len(before),
        "update_present_calls": len(after),
    }
    if (
        any(summary[key] != value for key, value in inventory.items())
        or len({(row["function"], int(row["c_line"])) for row in rows}) != len(rows)
        or any(found[pc] > direct[pc] for pc in found)
        or any(
            (row["function"], row["elf_string"], row["cue"]) not in xrefs
            or int(row["indexed_direct_play_sites_in_function"]) != direct[row["function"]]
            for row in rows
        )
        or any(
            not 0 <= int(row[version + "_index"]) < summary["bank_inputs"][version]["sound_count"]
            for version, matches in (("disc", before), ("update_0150", after))
            for row in matches
        )
    ):
        raise ValueError("literal global cue summary diverges from its decompiled call/string/asset joins")
    return {
        **inventory,
        "disc_matches": measure(
            "literal calls",
            "scoped static global cue references present in the retail bank",
            len(before),
            len(rows),
            receipt,
            source,
            guest,
            calls,
            strings,
            banks["disc"],
        ),
        "update_matches": measure(
            "literal calls",
            "scoped static global cue references present in the update bank",
            len(after),
            len(rows),
            receipt,
            source,
            guest,
            calls,
            strings,
            banks["update_0150"],
        ),
        "runtime_receipts": None,
    }


def _render_pass2(root, ev):
    source = root / "work/team/resume-20261129/pass2-render/cloud-footprint.json"
    if not source.is_file():
        return None
    receipt = ev.json(source)
    if receipt["schema_version"] != 1:
        raise ValueError("unsupported archived cloud footprint receipt")
    study = receipt["source"]
    index = root / study["program_index"]
    programs = {
        (row["stage"], row["runtime_hash"], row["sha256_payload"]): row for row in ev.json(index)["payloads"]
    }
    for row in study["programs"]:
        program = programs.get((row["stage"], row["runtime_hash"], row["sha256_payload"]))
        if (
            program is None
            or row["decoded_instructions"] != program["instruction_count"]
            or not any(
                all(
                    candidate.get(key) == value
                    for key, value in row["representative_origin"].items()
                    if not key.startswith("static_bind_scene_copy_")
                )
                for candidate in program["sources"]
            )
        ):
            raise ValueError("archived cloud footprint uses a different shader source")
    frames, directories, totals, atlas_paths = (
        receipt["frames"],
        set(),
        Counter(),
        Counter(),
    )
    measured_paths = Counter()
    for frame in frames:
        directory = (CAPTURE_ROOT / frame["capture"]).resolve()
        if not directory.is_relative_to(CAPTURE_ROOT.resolve()) or directory in directories:
            raise ValueError("invalid or duplicated archived cloud frame path")
        directories.add(directory)
        _assert_digest(ev, directory / "manifest.txt", frame["manifest_sha256"])
        atlas_paths.update(frame["atlas_binding_paths"])
        totals["draws"] += frame["cloud_draws"]
        for draw in frame["adjacent"]:
            if draw["status"] != "measured":
                continue
            if (
                draw["before"] != f"op{draw['op'] - 1:03d}_rt_0C210000.bmp"
                or draw["after"] != f"op{draw['op']:03d}_rt_0C210000.bmp"
            ):
                raise ValueError(
                    "cloud footprint RGB measurements require adjacent snapshots of the same target"
                )
            for key in ("before", "after"):
                _assert_digest(ev, directory / draw[key], draw[key + "_sha256"])
            measured_paths[draw["atlas"]["path"]] += 1
            sample = draw["thresholds"]["6"]
            totals["within"] += sample["changed_pixels"] > 0 and sample["changed_beyond_1px_support"] == 0
            totals["near_fill"] += sample["inside_changed_fraction"] >= 0.99
    if (
        len(frames) != receipt["capture_manifest_count"]
        or totals["draws"] != receipt["cloud_draw_count"]
        or sum(atlas_paths.values()) != totals["draws"]
        or dict(measured_paths) != receipt["measured_by_atlas_path"]
        or sum(measured_paths.values()) != receipt["measured_draw_count"]
        or totals["within"] != receipt["measured_cloud_changes_gt_6_within_1px_support"]
        or totals["near_fill"] != receipt["measured_draws_with_at_least_99pct_support_changed"]
    ):
        raise ValueError("cloud footprint receipt counts do not agree with per-draw evidence")
    return {
        "saved_manifest_count": len(frames),
        "cloud_draw_count": totals["draws"],
        "atlas_binding_paths": dict(atlas_paths),
        "measured_draws_by_atlas_path": dict(measured_paths),
        "within_projected_support": measure(
            "cloud draws",
            "archived adjacent scene snapshots with six vertices and RGB delta >6 within projected support plus one pixel",
            totals["within"],
            sum(measured_paths.values()),
            source,
            index,
        ),
        "draws_filling_99pct_of_support": totals["near_fill"],
        "run_221_image_parity": None,
        "adjacent_color_upload_control": None,
    }


def _vehicle_samplers_pass2(root, base, dlc, ev):
    path = root / "work/team/resume-20261129/pass2-models/vehicle-samplers.json"
    if not path.is_file():
        return None
    receipt = ev.json(path)
    if receipt["schema_version"] != 1:
        raise ValueError("unsupported vehicle sampler receipt")
    directories = {"data00": base, "booster01": Path(dlc), "booster02": Path(dlc)}
    totals, assets, members, programs = Counter(), [], set(), 0
    source_counts = {
        ("material", "resolved_texture"): "material_sampled_resolved",
        ("program_runtime", "runtime_texture"): "program_runtime_sampled",
        ("vehicle_chroma", "runtime_chroma_texture"): "vehicle_chroma_sampled",
    }
    for model in receipt["members"]:
        files = model["sources"]
        if set(files) != {"ngp", "ptr", "vram"}:
            raise ValueError("vehicle sampler audit requires complete NGP/PTR/VRAM identities")
        stem = files["ngp"]["member"].removesuffix(".ngp")
        if (
            not re.fullmatch(r"(?:data00|booster01|booster02)/globals/db/vehicles/\w+", stem)
            or stem in members
        ):
            raise ValueError("vehicle sampler receipt has an invalid or duplicated vehicle path")
        members.add(stem)
        catalog = directories[stem.split("/", 1)[0]]
        for suffix, row in files.items():
            if row["member"] != f"{stem}.{suffix}":
                raise ValueError("vehicle member identity does not match its triplet scope")
            member = next(
                (
                    catalog / group / "files" / row["member"]
                    for group in ("all", "ngp")
                    if (catalog / group / "files" / row["member"]).is_file()
                ),
                None,
            )
            if member is None:
                raise ValueError(f"vehicle sampler source is unavailable: {row['member']}")
            key = _assert_digest(ev, member, row["sha256"])
            if ev.files[key]["bytes"] != row["bytes"]:
                raise ValueError("vehicle sampler member length differs from receipt")
            assets.append(key)
        programs += len(model["programs"])
        scoped_passes = model["counts"]["draw_item_passes"]
        serialized_passes = len(model["object_item_passes"])
        if scoped_passes < serialized_passes:
            raise ValueError("vehicle sampler totals omit passes with serialized bindings")
        counts = Counter(draw_item_passes=scoped_passes, serialized_passes=serialized_passes)
        for draw in model["object_item_passes"]:
            for unit in draw["units"]:
                if not unit["sampled"]:
                    continue
                counts["sampled_unit_rows"] += 1
                bindings = unit["bindings"]
                if len(bindings) != 1:
                    raise ValueError("vehicle draw samples need exactly one encoded source")
                binding = bindings[0]
                key = source_counts.get((binding["scope"], binding["status"]))
                if key is None:
                    raise ValueError("vehicle sampler status is outside the declared static categories")
                counts[key] += 1
        if any(
            model["counts"].get(key, 0) != counts[key]
            for key in ("sampled_unit_rows", *source_counts.values())
        ):
            raise ValueError("vehicle sampler count disagrees with per-pass units")
        totals.update(counts)
    if any(receipt["counts"][key] != value for key, value in totals.items() if key != "serialized_passes"):
        raise ValueError("aggregate vehicle sampler counts disagree with the verified members")
    return {
        "vehicle_source_triplets": len(members),
        "fragment_programs": programs,
        "reachable_considered_draw_passes": totals["draw_item_passes"],
        "draw_passes_with_serialized_sampler_rows": totals["serialized_passes"],
        "sampled_units_with_one_encoded_source": measure(
            "sampled units",
            "static scene-template draw-pass samples in the scoped disc, Omega and Broken Mirror vehicle assets",
            sum(totals[key] for key in source_counts.values()),
            totals["sampled_unit_rows"],
            path,
            *assets,
        ),
        "encoded_sources": {key: totals[key] for key in source_counts.values()},
        "live_vehicle_texture_parity": None,
    }


def audit(
    root=ROOT,
    *,
    decode=DECODE,
    firmware=FIRMWARE,
    fresh=FRESH,
    spu_dir=SPU_EXPORT,
    dlc_decode=DLC_DECODE,
    map_atlas=None,
    flow_copy=None,
    edge_build=None,
    edge_capture=None,
    edge_capture_226=None,
    edge_capture_227=None,
):
    root, decode, firmware, fresh, spu_dir = (
        Path(p).resolve() for p in (root, decode, firmware, fresh, spu_dir)
    )
    ev = Evidence()
    ppu, spu = _native(root, fresh, ev)
    spu["ghidra"] = _spu_exports(root, spu_dir, ev)
    rows, corpus = _archives(root, decode, ev)
    models, maps = _models(root, ev, decode, dlc_decode)
    models["pass2_vehicle_samplers"] = _vehicle_samplers_pass2(root, decode, dlc_decode, ev)
    media = ev.json(decode / "media/check-results.json")
    loc = ev.json(decode / "loc/coverage.json")
    audio = {
        "streams": {
            k: {p: m.get(p) for p in ("files", "unique_files", "t4_container_files")}
            for k, m in media["summary"].items()
            if k in ("mp3", "xvag", "at3")
        }
        if media
        else None,
        "sound_data": {k: corpus["formats"].get(k) for k in ("bnk", "smp", "xfx")},
        "runtime_mix_and_playback_coverage": None,
        "pass2_global_cues": _sound_pass2(root, ev),
    }
    ui = {
        "localization": measure(
            "LOC member paths",
            "localization data in the baseline decode corpus",
            loc and loc.get("t4_files"),
            loc and loc.get("files"),
            decode / "loc/coverage.json",
        ),
        "menu_screen_and_transition_denominator": None,
    }
    packs = {}
    lane = root / "work/team/resume-20261129"
    discovered = {
        d.name.removeprefix("ghidra-")
        for d in lane.glob("ghidra-*")
        if d.is_dir() and d.name != "ghidra-coverage"
    }
    for label in sorted(set(PACKS) | discovered):
        folder = root / f"work/team/resume-20261129/ghidra-{label}"
        paths = set(folder.glob("*"))
        paths.update(folder.glob("*/coverage.json"))
        paths.update(folder.glob("*/per-image.tsv"))
        packs[label] = [
            ev.file(p)
            for p in sorted(paths)
            if p.is_file() and p.suffix.lower() in (".json", ".jsonl", ".tsv", ".csv", ".md")
        ]
    geometry_comparison = None
    if map_atlas is not None:
        outside = Path(map_atlas).resolve()
        names = (
            "ghidra-geometry/REPORT.md",
            "ghidra-geometry/probe-comparison.txt",
            "sidecar-sha256.json",
            "verification.txt",
        )
        for name in names:
            source = ev.file(outside / name)
            if ev.files[source].get("sha256"):
                packs["geometry"].append(source)
        terrain_receipt = ev.read(outside / "verification.txt")
        comparisons = ev.read(outside / "ghidra-geometry/probe-comparison.txt")
        if terrain_receipt is not None and comparisons is not None:
            terrain = {
                k: int(v) for k, v in re.findall(r"^(multi\d+) collision (\d+) tris;", terrain_receipt, re.M)
            }
            lines = re.findall(
                r"^log line \d+, flip \d+: max ray delta ([\d.]+) ft;",
                comparisons,
                re.M,
            )
            geometry_comparison = {
                "recorded_collision_triangles": terrain,
                "compared_guest_poses": len(lines),
                "maximum_reported_ray_delta_ft": max(map(float, lines)) if lines else None,
                "sources": [
                    str(outside / "verification.txt"),
                    str(outside / "ghidra-geometry/probe-comparison.txt"),
                ],
            }
    ev.gap(
        "rsx",
        "Captured draw passes and loose builtin shader paths do not bound every embedded material or generated runtime shader variant.",
    )
    ev.gap(
        "ui",
        "Localization byte coverage does not enumerate every interactable UI state, transition or rendered screen.",
    )
    ev.gap(
        "audio",
        "Container decoding does not measure the live game's mixer, spatialization and output fidelity.",
    )
    ev.gap(
        "online",
        "Client import and function tables do not establish remote service implementations or live online parity.",
    )
    domains = dict(
        ppu=ppu,
        spu=spu,
        prx=_modules(root, firmware, ev),
        assets=corpus,
        scripts=_scripts(root, decode, rows, ev),
        rsx=_graphics(root, decode, ev),
        models=models,
        maps={
            "worlds": maps,
            "geometry_comparison_receipt": geometry_comparison,
            "geometry": measure(
                "shipped multiplayer worlds",
                "raw world NGP bytes rehashed and matched against their base or recovered booster atlas",
                sum(bool(r["verified_sha256"]) for r in maps.values()) if maps else None,
                len(MAPS),
                *[
                    root / "work/team/resume-20261129/model-atlas" / s
                    for s in ("atlas.json", "dlc/dlc-model-atlas.json")
                ],
            ),
        },
        audio=audio,
        ui=ui,
        online=_online(root, ev),
    )
    _workstreams(root, domains, ev)
    domains["rsx"]["pass2_cloud_footprint"] = _render_pass2(root, ev)
    _role_overlays(root, domains, ev)
    domains["spu"]["corpus_dma_roles"] = _dma_corpus(root, ev)
    domains["spu"]["pass2_corpus_dma_roles"] = _dma_pass2(root, domains["spu"]["corpus_dma_roles"], ev)
    domains["ppu"]["corrected_working_copy"] = (
        _flow_copy(Path(flow_copy).resolve(), ev) if flow_copy is not None else None
    )
    domains["ppu"]["dispatch_evidence"] = _edge_captures(
        root,
        Path(edge_build).resolve() if edge_build is not None else None,
        edge_capture,
        ev,
        edge_capture_226,
        edge_capture_227,
    )
    domains["spu"]["final_corpus_dma_roles"] = _dma_final(
        root, domains["spu"]["pass2_corpus_dma_roles"], domains["ppu"]["dispatch_evidence"], ev
    )
    baseline = _check_pass2_baseline(root, domains, ev)
    for key, world in maps.items():
        if not world["geometry_sha256"]:
            ev.gap(
                "maps",
                f"{world['name']} ({key}) has no exact world geometry payload in the loaded atlases.",
            )
    return {
        "schema": 1,
        "target": "Warhawk BCES00008 retail disc and 01.50 update, with identified offline booster sources",
        "domains": domains,
        "workstream_receipts": packs,
        "workstreams_without_receipts": [label for label, files in packs.items() if not files],
        "definitions": {
            "numerator": "qualifying counted items in this metric's stated evidence scope",
            "denominator": "population of the same units within the stated scope; null means not established",
            "unavailable": "null distinguishes unavailable evidence from an observed empty set",
            "executable_identity": "whole-file SHA-256 for game binaries and separate SHA-256 for embedded SPU ranges",
            "asset_identity": "source archive and member path for occurrences, SHA-256 for distinct content",
            "runtime": "observation in a named log or capture; static exports and byte round trips have separate metrics",
        },
        "source_files": ev.files,
        "evidence_gaps": ev.gaps,
        "missing_files": [p for p, s in ev.files.items() if s.get("status") == "missing"],
        "pass2_frozen_baseline": baseline,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for opt, default in (
        ("root", ROOT),
        ("decode", DECODE),
        ("dlc-decode", DLC_DECODE),
        ("map-atlas", DEFAULT_NAVIGATION_ROOT.parent),
        ("flow-copy", FLOW_EXPORT),
        ("edge-build", EDGE_BUILD),
        ("firmware", FIRMWARE),
        ("fresh", FRESH),
        ("spu-dir", SPU_EXPORT),
    ):
        parser.add_argument("--" + opt, type=Path, default=default)
    parser.add_argument("--output", type=Path, help="write JSON to this path instead of stdout")
    parser.add_argument(
        "--edge-capture",
        type=Path,
        help="optional finalized run-225 manifest, alongside its authenticated phase TSV and summary",
    )
    parser.add_argument(
        "--edge-capture-226",
        type=Path,
        help="Optional run 226 authenticated capture manifest",
    )
    parser.add_argument(
        "--edge-capture-227",
        type=Path,
        help="Optional run 227 authenticated capture manifest",
    )
    args = parser.parse_args(argv)
    try:
        result = audit(
            args.root,
            decode=args.decode,
            firmware=args.firmware,
            fresh=args.fresh,
            spu_dir=args.spu_dir,
            dlc_decode=args.dlc_decode,
            map_atlas=args.map_atlas,
            flow_copy=args.flow_copy,
            edge_build=args.edge_build,
            edge_capture=args.edge_capture,
            edge_capture_226=args.edge_capture_226,
            edge_capture_227=args.edge_capture_227,
        )
        doc = json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
        if args.output:
            if str(args.output.resolve()) in result["source_files"]:
                raise ValueError("output must be distinct from all source evidence")
            with tempfile.NamedTemporaryFile(
                dir=args.output.parent, delete=False, mode="w", encoding="utf-8"
            ) as stream:
                pending = Path(stream.name)
                try:
                    stream.write(doc)
                except OSError:
                    stream.close()
                    pending.unlink(missing_ok=True)
                    raise
            try:
                os.replace(pending, args.output)
            finally:
                pending.unlink(missing_ok=True)
        else:
            sys.stdout.write(doc)
        return 0
    except (OSError, ValueError, KeyError, csv.Error, struct.error) as error:
        print(f"coverage audit failed: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
