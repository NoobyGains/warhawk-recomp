"""Read-only inventory of graphics settings from explicitly selected source trees."""

from __future__ import annotations

import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import re
import subprocess


_LANGUAGES = {".c", ".cpp", ".cc", ".h", ".hpp", ".inc", ".m", ".mm", ".cmake"}
_NAME = r"[A-Z][A-Z0-9_]*"
_GRAPHICS = re.compile(
    r"^(?:RSX_|D3D12_|GCM_|PS3_WINDOW_|PORT_FOV|PORT_FPS|PORT_CLOCK|PORT_ASPECT|"
    r"PS3RECOMP_(?:RSX_|VK_|ENG_|METAL_|FULLSCREEN|HOST_SURFACES)|"
    r"PS3_(?:UPSCALE|AA|SHARPEN|VIBRANCE|CONTRAST|TITLE)|SCREEN_AS_TEX|VTX_WILD|"
    r"RENDERDOC_|PLAY_WATCHER|PORT_SPLIT_OBSERVER|PORT_PEEK|CMAKE_BUILD_TYPE|PS3RECOMP_FFMPEG_RUNTIME)"
)
_COMMENTS = re.compile(r'("(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\')|/\*.*?\*/|//[^\n]*', re.S)
_CALL = re.compile(
    rf'\b(?P<reader>[\w]*env[\w]*|GetEnvironmentVariable[AW]?|SetEnvironmentVariable[AW]?|'
    rf'LD_DIAG_ENABLED|eng_parse_hash_list|eng_on_default)\s*'
    rf'\(\s*(?:L?"(?P<literal>{_NAME})"|(?P<argument>\w+))(?=\s*[,\)])'
)
_DEFINE = re.compile(rf'^\s*#\s*define\s+(\w+)\s+"({_NAME})"\s*$', re.M)
_CMAKE = re.compile(
    rf'\boption\s*\(\s*({_NAME})\s+"([^"]*)"\s+(ON|OFF)\s*\)', re.I
)
_CMAKE_CACHE = re.compile(rf'^({_NAME}):(?:BOOL|STRING|PATH|FILEPATH)=(.*)$')
_CMAKE_ARG = re.compile(rf'-D({_NAME})=(?:"([^"\r\n]*)"|([^"\s^]+))')
_TOML = re.compile(r"^\s*([a-zA-Z_][\w-]*)\s*=\s*(.*)$")
_BATCH = re.compile(rf'^\s*set\s+"?({_NAME})=([^"\r\n]*)"?\s*$', re.I)
_BATCH_INLINE = re.compile(rf'\bset\s+"({_NAME})=([^"\r\n]*)"', re.I)
_POWER = re.compile(rf"^\s*(?:\$env:)?({_NAME})\s*=\s*(.*?)\s*(?:;\s*)?$", re.I)
_META = re.compile(rf'^({_NAME})=(.*)$')
_ENV_WRITE = frozenset(("setenv", "unsetenv", "_putenv", "_putenv_s", "SetEnvironmentVariableA", "SetEnvironmentVariableW"))
_PUTENV = re.compile(rf'\b(?:_?putenv)\s*\(\s*"({_NAME})=([^"\r\n]*)"')
_FUNCTION = re.compile(
    r"^(?:[A-Za-z_]\w*[ \t*&]+)+(?P<name>[A-Za-z_]\w*)\s*"
    r"\([^;{}]*\)\s*(?:const\s*)?\{", re.M
)
_PASS_HINTS = (
    (r"WINDOW|FULLSCREEN|(^|_)DPI", "window-placement"),
    (r"RTINIT|RENDER_TARGET|WRITEBACK|ZETA_ALIAS", "render-target-lifetime"),
    (r"DEPTH|ZETA|STENCIL", "depth-stencil"),
    (r"RESIZE|UPSCALE|SMAA|VIBRANCE|CONTRAST|BLIT", "postprocess-or-scanout"),
    (r"TEX|SAMPLER", "texture-or-sampler"),
    (r"VERTEX|VTX|(^|_)VP_", "vertex-input-or-shader"),
    (r"PIXEL|FRAGMENT|(^|_)FP_|SHADER|PSO", "shader-or-pipeline"),
    (r"FPS|VSYNC|PRESENT|FLIP", "pacing-or-present"),
    (r"SCISSOR|CLIP|CULL|VIEWPORT|FOV|ASPECT", "viewport-or-raster"),
    (r"TRACE|DUMP|DEBUG|DIAG|CAPTURE|_CAP|PEEK|RENDERDOC", "diagnostics"),
)


@dataclass(frozen=True, order=True)
class Reference:
    source: str
    line: int
    kind: str
    backend: str
    reader: str
    value: str | None = None
    symbol: str | None = None


def _without_comments(text: str) -> str:
    return _COMMENTS.sub(lambda m: m[0] if m[1] else re.sub(r"[^\n]", " ", m[0]), text)


def _backend(source: str) -> str:
    path = source.lower()
    if "d3d12" in path or "dxgi" in path:
        return "d3d12"
    if "vulkan" in path:
        return "vulkan"
    if "metal" in path:
        return "metal"
    if "rsx_null" in path:
        return "null"
    if "rsx_live_draw" in path:
        return "alternate-live-draw"
    if "rsx_draw_engine" in path:
        return "shared-draw-engine"
    if "libs/video/" in path:
        return "shared-video"
    if path.startswith("lifted/"):
        return "guest-hook"
    return "host"


def _relevant(name: str, source: str) -> bool:
    return source.startswith("toolkit/libs/video/") or bool(_GRAPHICS.match(name))


def _category(name: str, refs: list[Reference]) -> str:
    if name.startswith("graphics."):
        return "template-config"
    if name.startswith("menu."):
        return "game-menu"
    if name.startswith("launcher."):
        return "launcher-config"
    if any(ref.kind.startswith("cmake-") for ref in refs):
        return "build"
    if re.search(r"(?:DBG|TRACE|_LOG|_DUMP|_CAP(?:_|$)|PEEK|RENDERDOC|_MARKERS|_DRED|_IQ$)", name):
        return "diagnostic-candidate"
    if re.search(r"WINDOW|FULLSCREEN|PS3_TITLE", name):
        return "window-candidate"
    return "unclassified"


def _pass_hint(name: str, refs: list[Reference]) -> str | None:
    labels = " ".join([name, *(ref.symbol or "" for ref in refs)]).upper()
    return next((pass_name for pattern, pass_name in _PASS_HINTS if re.search(pattern, labels)), None)


def _source_files(root: Path, patterns: list[str], tracked: set[str] | None = None) -> dict[str, str]:
    sources = {}
    for pattern in patterns:
        paths = sorted(root.glob(pattern))
        if not paths:
            raise ValueError(f"source pattern matched no files: {root / pattern}")
        for file in paths:
            path = file.relative_to(root).as_posix()
            if file.is_file() and (tracked is None or path in tracked) and (
                file.suffix in _LANGUAGES or file.name == "CMakeLists.txt" or file.suffix == ".toml"
            ):
                sources[path] = file.read_text(encoding="utf-8-sig", errors="replace")
    return sources


def _check_git(root: Path, expected: str, changes: set[str]) -> set[str]:
    command = ["git", "--no-optional-locks", "-C", str(root)]
    tree = subprocess.check_output(command + ["rev-parse", "HEAD^{tree}"], text=True).strip()
    modified = set(subprocess.check_output(command + ["diff", "--name-only", "HEAD", "--"], text=True).splitlines())
    if tree != expected or modified != changes:
        raise ValueError(f"checkout differs from the pinned source tree {expected}: {root} (HEAD tree {tree})")
    return set(subprocess.check_output(command + ["ls-files", "-z"], text=True).split("\0"))


def _source_hint(text: str, match: re.Match) -> tuple[str | None, str | None]:
    """Recognize only local env-parser idioms whose absent result is explicit."""
    reader = match["reader"]
    if reader in ("env_on", "LD_DIAG_ENABLED"):
        return "presence", None  # LD_DIAG_ENABLED may be compiled out.
    left = text[max(0, match.start() - 100):match.start()].split("\n")[-1]
    tail = text[match.end():match.end() + 200].split("\n")[0]
    if re.search(r'\bif\s*\(\s*!?\s*$', left):
        return "presence", None
    if re.search(r'\bcap_when_env_u32\(\s*$', left):
        if params := re.match(r'\)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)', tail):
            return f"u32 {params[2]}..{params[3]} (bounded parser)", params[1]
    variable = re.search(r'\b(?P<name>\w+)\s*=\s*$', left)
    if variable:
        ident = re.escape(variable["name"])
        condition = rf'(?:\b{ident}|\(\s*{ident}\s*&&\s*\*{ident}\s*\))'
        if numeric := re.search(rf'{condition}\s*\?\s*ato[if]\(\s*{ident}\s*\)\s*:\s*(-?\d+(?:\.\d+)?)\b', tail):
            return "C numeric conversion (check parser/use for limits)", numeric[1]
        if re.search(rf"\b{ident}\s*&&\s*{ident}\[0\]\s*==\s*'0'\s*\)\s*\?\s*0\s*:\s*1", tail):
            return "first character 0 disables", "1"
    return None, None


def _inventory(documents: dict[str, str]) -> tuple[dict, list]:
    refs = defaultdict(list)
    hints = defaultdict(list)
    unresolved = []
    assignments = []
    definitions = defaultdict(set)
    cleaned = {}
    for source, raw in documents.items():
        if Path(source).suffix in (_LANGUAGES - {".cmake"}):
            clean = _without_comments(raw)
            cleaned[source] = clean
            for symbol, value in _DEFINE.findall(clean):
                definitions[symbol].add(value)
    for source, raw in sorted(documents.items()):
        backend = _backend(source)
        is_test = "tests" in source.split("/")
        if source in cleaned:
            clean = cleaned[source]
            functions = [(match.start(), match["name"]) for match in _FUNCTION.finditer(clean)]
            offsets = [position for position, _ in functions]
            for match in _CALL.finditer(clean):
                reader, name, argument = match["reader"], match["literal"], match["argument"]
                previous = bisect_right(offsets, match.start()) - 1
                symbol = functions[previous][1] if previous >= 0 else None
                if argument:
                    values = definitions.get(argument, ())
                    if len(values) == 1:
                        name = next(iter(values))
                    elif reader in ("getenv", "GetEnvironmentVariableA", "GetEnvironmentVariableW"):
                        if source.startswith(("toolkit/libs/video/", "lifted/")):
                            unresolved.append(Reference(source, clean.count("\n", 0, match.start()) + 1,
                                                        "dynamic-reader", backend, reader, argument))
                if not name or not _relevant(name, source):
                    continue
                kind = "writer" if reader in _ENV_WRITE else "reader"
                kind = f"{'test' if is_test else 'runtime'}-{kind}"
                ref = Reference(source, clean.count("\n", 0, match.start()) + 1, kind, backend, reader, symbol=symbol)
                refs[name].append(ref)
                accepted, default = _source_hint(clean, match)
                if accepted and kind == "runtime-reader":
                    hints[name].append({"source": source, "line": ref.line, "accepted_hint": accepted,
                                        "computed_on_unset": default})
            for match in _PUTENV.finditer(clean):
                name, value = match.groups()
                if _relevant(name, source):
                    refs[name].append(Reference(source, clean.count("\n", 0, match.start()) + 1,
                                                f"{'test' if is_test else 'runtime'}-writer", backend, "putenv", value))
        if Path(source).suffix == ".cmake" or source.endswith("CMakeLists.txt"):
            for match in _CMAKE.finditer(raw):
                name, description, value = match.groups()
                if _relevant(name, source):
                    refs[name].append(Reference(source, raw.count("\n", 0, match.start()) + 1,
                                                "cmake-option", "build", description, value))
        section = None
        for position, line in enumerate(raw.splitlines(), 1):
            match = None
            if source.endswith(".toml"):
                if line.startswith("[") and line.endswith("]"):
                    section = line[1:-1]
                if section == "graphics" and (match := _TOML.fullmatch(line)):
                    name, value = match.groups()
                    refs[f"graphics.{name}"].append(Reference(source, position, "template-config", "host", "toml", value))
                continue
            if source.endswith(".cmd"):
                if line.lstrip().lower().startswith(("rem ", "::")):
                    continue
                for arg in _CMAKE_ARG.finditer(line):
                    name, quoted, plain = arg.groups()
                    if _relevant(name, source):
                        refs[name].append(Reference(source, position, "cmake-argument", "build", "-D", quoted or plain))
                matches = (_BATCH.fullmatch(line),) if _BATCH.fullmatch(line) else tuple(_BATCH_INLINE.finditer(line))
            elif source.endswith(".ps1"):
                matches = (_POWER.fullmatch(line),)
            elif source.endswith("CMakeCache.txt"):
                matches = (_CMAKE_CACHE.fullmatch(line),)
            elif source.endswith(".cfg"):
                matches = (_META.fullmatch(line),)
            else:
                continue
            for match in matches:
                if match is not None:
                    raw_name, value = match.groups()
                    name = raw_name.upper()
                    kind = "cmake-cache" if source.endswith("CMakeCache.txt") else "launcher-assignment"
                    assignments.append((name, Reference(source, position, kind, backend, "assignment", value)))
    for name, ref in assignments:
        if name in refs or _relevant(name, ref.source):
            refs[name].append(ref)
    return {
        name: {
            "name": name, "category": _category(name, locations),
            "references": [asdict(ref) for ref in sorted(
                set(locations), key=lambda ref: (ref.source, ref.line, ref.kind, ref.reader, ref.backend,
                                                  ref.value or "", ref.symbol or "")
            )],
            "parser_hints": hints[name],
            "pass_hint": _pass_hint(name, locations),
        } for name, locations in sorted(refs.items())
    }, [asdict(ref) for ref in unresolved]


def scan(catalog: Path, candidate: str) -> dict:
    """Build a reproducible inventory from a schema-1 source/override sidecar."""
    catalog = Path(catalog).resolve()
    recipe = json.loads(catalog.read_text(encoding="utf-8-sig"))
    if recipe.get("format") != 1:
        raise ValueError("expected a schema-1 graphics source sidecar")
    spec = recipe["candidates"][candidate]
    documents = {}
    pins = {}
    for label, group in spec["sources"].items():
        root = (catalog.parent / group["root"]).resolve(strict=True)
        tree = group.get("git_tree")
        changes = set(group.get("git_overlay", []))
        tracked = _check_git(root, tree, changes) if tree else None
        files = _source_files(root, group["patterns"], tracked)
        pins[label] = {"git_tree": tree, "files": len(files), "sha256": {}}
        if pin_file := group.get("sha256_sidecar"):
            recorded = json.loads((catalog.parent / pin_file).read_text(encoding="utf-8-sig"))
            for path in changes or files:
                actual = hashlib.sha256((root / path).read_bytes()).hexdigest()
                if actual != recorded.get(f"{label}/{path}"):
                    raise ValueError(f"overlay source hash differs from its pin: {root / path}")
        for path, content in files.items():
            pins[label]["sha256"][path] = hashlib.sha256((root / path).read_bytes()).hexdigest()
            documents[f"{label}/{path}"] = content
    for label, path in spec.get("files", {}).items():
        documents[label] = (catalog.parent / path).read_text(encoding="utf-8-sig", errors="replace")
    items, unresolved = _inventory(documents)
    if annotation_file := recipe.get("annotation_file"):
        annotations = json.loads((catalog.parent / annotation_file).read_text(encoding="utf-8-sig"))
    else:
        annotations = recipe.get("annotations", {})
    for name, evidence in annotations.items():
        if name in items or name.startswith(("menu.", "launcher.")):
            items.setdefault(name, {"name": name, "category": _category(name, []), "references": [], "parser_hints": []})
            items[name]["annotation"] = evidence
    for profile, path in spec.get("profiles", {}).items():
        lines = (catalog.parent / path).read_text(encoding="utf-8-sig").splitlines()
        for line_number, line in enumerate(lines, 1):
            if not line.startswith("env: "):
                continue
            for token in line[5:].split("; "):
                if (match := _META.fullmatch(token)) and (match[1] in items or _GRAPHICS.match(match[1])):
                    name, value = match.groups()
                    items.setdefault(name, {"name": name, "category": "unclassified", "references": [],
                                            "parser_hints": []})
                    items[name].setdefault("recorded_overrides", []).append({
                        "profile": profile, "source": path, "line": line_number, "value": value,
                    })
    for name, item in items.items():
        item.setdefault("recorded_overrides", [])
        item.setdefault("pass_hint", None)
        kind = {ref["kind"] for ref in item["references"]}
        if item["category"] in ("game-menu", "launcher-config"):
            item["support"] = "curated-evidence"
        elif not kind:
            item["support"] = "observed-assignment-no-reader"
        elif "runtime-reader" in kind:
            active = {ref["backend"] for ref in item["references"] if ref["kind"] == "runtime-reader"}
            if active - {"vulkan", "metal", "null", "alternate-live-draw", "shared-draw-engine"}:
                item["support"] = "candidate-source-reader"
            elif active & {"alternate-live-draw", "shared-draw-engine"}:
                item["support"] = "alternate-engine-reader"
            else:
                item["support"] = "other-backend-reader"
        else:
            item["support"] = "reference-only" if kind <= {"template-config", "test-reader"} else "assignment-or-build"
    return {
        "candidate": candidate, "source_pins": pins, "scope": spec.get("scope", ""),
        "settings": dict(sorted(items.items())), "unresolved_readers": unresolved,
        "counts": {
            "settings": len(items), "sources": len(documents), "unresolved_reader_sites": len(unresolved),
                            "categories": dict(sorted(Counter(row["category"] for row in items.values()).items())),
            "support": dict(sorted(Counter(row["support"] for row in items.values()).items())),
            "parser_hints": sum(bool(row["parser_hints"]) for row in items.values()),
            "annotated": sum("annotation" in row for row in items.values()),
            "accepted_values_or_hint": sum(bool(row.get("annotation", {}).get("values") or row["parser_hints"])
                                           for row in items.values()),
            "runtime_unset_result_or_annotated_engine_default": sum(
                row.get("annotation", {}).get("engine_default") is not None
                or any(hint["computed_on_unset"] is not None for hint in row["parser_hints"])
                for row in items.values()
            ),
        },
    }


def list_settings(result: dict) -> list[str]:
    return sorted(result["settings"])


def show(result: dict, name: str) -> dict:
    return result["settings"][name]


def compare(left: dict, right: dict) -> dict:
    before, after = left["settings"], right["settings"]

    def signature(item: dict) -> tuple:
        readers = sorted((ref["source"], ref["kind"], ref["backend"], ref["reader"], ref["value"] or "", ref["symbol"] or "")
                         for ref in item["references"])
        hints = sorted((hint["source"], hint["accepted_hint"], hint["computed_on_unset"] or "")
                       for hint in item["parser_hints"])
        return readers, hints

    shared = before.keys() & after.keys()
    source_changed = sorted(name for name in shared if signature(before[name]) != signature(after[name]))
    overrides_changed = sorted(name for name in shared if
                               {item["value"] for item in before[name]["recorded_overrides"]} !=
                               {item["value"] for item in after[name]["recorded_overrides"]})
    return {"left": left["candidate"], "right": right["candidate"], "added": sorted(after.keys() - before.keys()),
            "removed": sorted(before.keys() - after.keys()), "changed": source_changed,
            "recorded_overrides_changed": overrides_changed}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", required=True, type=Path)
    parser.add_argument("command", choices=("scan", "list", "show", "compare"))
    parser.add_argument("candidate")
    parser.add_argument("name_or_candidate", nargs="?")
    args = parser.parse_args(argv)
    if (args.name_or_candidate is None) != (args.command in ("scan", "list")):
        parser.error("show and compare require a setting name or second candidate")
    try:
        result = scan(args.catalog, args.candidate)
        if args.command == "list":
            result = list_settings(result)
        elif args.command == "show":
            result = show(result, args.name_or_candidate)
        elif args.command == "compare":
            result = compare(result, scan(args.catalog, args.name_or_candidate))
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as error:
        parser.exit(2, f"{error}\n")
    print(json.dumps(result, ensure_ascii=True, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
