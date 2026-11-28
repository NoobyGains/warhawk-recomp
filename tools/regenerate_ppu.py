"""Regenerate a PS3 PPU lift in a new, private output directory.

The input ELF must be supplied and is checked against the pinned Warhawk 01.50
hash by default. This script never
copies the ELF into its output and refuses to write into a nonempty directory.
It uses the toolkit's loader, function finder, HLE generator, and PPU lifter,
with the port's known inline jump-table split correction between finder/lifter.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time


TOOL_NAMES = ("ppu_loader.py", "find_functions.py", "gen_hle_nids.py", "ppu_lifter.py")
WARHAWK_0150_ELF_SHA256 = "f8da164d6a2b5baf9b71f5b8cad3f8d1cec01ec6be182f093cf59babe5d520ab"
WARHAWK_0150_CODE_END = "0x6d7f1c"
EXPECTED_JT_SPLITS = {0x0011CD70, 0x002D65F8, 0x00376A4C, 0x0041DEEC}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def function_starts(path: Path) -> set[int]:
    data = json.loads(path.read_text(encoding="utf-8"))
    functions = data["functions"] if isinstance(data, dict) else data
    return {int(row["start"], 0) if isinstance(row["start"], str)
            else int(row["start"]) for row in functions}


def run_stage(name: str, argv: list[str], log_dir: Path, env: dict[str, str]) -> None:
    started = time.monotonic()
    with (log_dir / f"{name}.out.log").open("w", encoding="utf-8") as stdout, (
        log_dir / f"{name}.err.log"
    ).open("w", encoding="utf-8") as stderr:
        result = subprocess.run(argv, stdout=stdout, stderr=stderr, env=env, check=False)
    elapsed = time.monotonic() - started
    print(f"{name}: exit={result.returncode} elapsed={elapsed:.1f}s", flush=True)
    if result.returncode:
        raise RuntimeError(f"{name} failed; inspect {log_dir / (name + '.err.log')}")


def copy_and_apply_diagnostic_hooks(output: Path, port_tools: Path, log_dir: Path) -> None:
    """Recreate the current port's opt-in probes, keeping includes relocatable.

    These hooks are not part of the release lift. They are offered for exact
    comparison with the existing diagnostic build, and require the port's
    diagnostic implementations at link time.
    """
    for filename in ("title_probe.h", "scream_probe.h", "music_probe.h"):
        shutil.copy2(port_tools / filename, output / filename)
    shutil.copy2(port_tools.parent / "lifted" / "port_diag_hooks.cpp", output / "port_diag_hooks.cpp")

    diag_path = port_tools / "diag_hooks.py"
    spec = importlib.util.spec_from_file_location("port_diag_hooks_injector", diag_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot import {diag_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.LIFTED = str(output)
    with (log_dir / "05-diag-hooks.out.log").open("w", encoding="utf-8") as log:
        with contextlib.redirect_stdout(log):
            module.edit("add")

    # Each probe script inserts its include immediately after ppu_recomp.h.
    # Applying music before scream reproduces the current include order.
    for name in ("title", "music", "scream"):
        run_stage(
            f"05-{name}-probes",
            [sys.executable, "-B", str(port_tools / f"{name}_probes.py"),
             "apply", str(output), f"{name}_probe.h"],
            log_dir,
            os.environ.copy(),
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--elf", type=Path, required=True, help="validated decrypted ELF")
    parser.add_argument("--expected-sha256", default=WARHAWK_0150_ELF_SHA256,
                        help="64-hex input ELF digest (default: pinned Warhawk 01.50 ELF)")
    parser.add_argument("--toolkit", type=Path, required=True, help="pinned ps3recomp checkout")
    parser.add_argument("--expected-toolkit-commit", help="optional 40-hex toolkit Git commit pin")
    parser.add_argument("--jt-splits", type=Path, default=Path(__file__).with_name("jt_splits.py"),
                        help="inline jump-table merge script (default: bundled tools/jt_splits.py)")
    parser.add_argument("--names", type=Path, help="optional Ghidra names, emitted only as comments")
    parser.add_argument("--code-end", default=WARHAWK_0150_CODE_END,
                        help="exclusive executable end address (default: Warhawk 01.50 0x6d7f1c)")
    parser.add_argument("--output-root", type=Path, required=True, help="new directory for analysis/lifted/logs")
    parser.add_argument("--pythonpath", type=Path, help="directory containing optional Python dependencies")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--chunks", type=int, default=64)
    parser.add_argument("--diagnostic-hooks", type=Path, metavar="PORT_TOOLS",
                        help="optionally recreate the current port's four diagnostic probe families")
    args = parser.parse_args()

    elf = args.elf.resolve(strict=True)
    toolkit = args.toolkit.resolve(strict=True)
    jt_splits = args.jt_splits.resolve(strict=True)
    names = args.names.resolve(strict=True) if args.names else None
    output_root = args.output_root.resolve()
    repo_root = Path(__file__).resolve().parent.parent
    expected = args.expected_sha256.lower()
    if len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected):
        parser.error("--expected-sha256 must be 64 hexadecimal characters")
    actual = sha256(elf)
    if actual != expected:
        parser.error(f"ELF SHA-256 mismatch: expected {expected}, found {actual}")
    if args.jobs < 1 or args.chunks < 1:
        parser.error("--jobs and --chunks must be positive")
    try:
        code_end = int(args.code_end, 0)
    except ValueError:
        parser.error("--code-end must be an integer such as 0x6d7f1c")
    if code_end <= 0:
        parser.error("--code-end must be positive")
    if (output_root == elf or output_root in elf.parents or output_root == toolkit
            or output_root in toolkit.parents or toolkit in output_root.parents):
        parser.error("output root may not contain the ELF or toolkit")
    if output_root == repo_root or repo_root in output_root.parents:
        parser.error(f"output root must be outside the repository: {repo_root}")
    if output_root.exists() and any(output_root.iterdir()):
        parser.error(f"output root is not empty: {output_root}")
    for filename in TOOL_NAMES:
        if not (toolkit / "tools" / filename).is_file():
            parser.error(f"missing toolkit tool: {filename}")
    if args.diagnostic_hooks:
        port_tools = args.diagnostic_hooks.resolve(strict=True)
        for filename in ("diag_hooks.py", "title_probes.py", "scream_probes.py", "music_probes.py"):
            if not (port_tools / filename).is_file():
                parser.error(f"missing diagnostic hook script: {port_tools / filename}")
        for filename in ("title_probe.h", "scream_probe.h", "music_probe.h"):
            if not (port_tools / filename).is_file():
                parser.error(f"missing diagnostic header: {port_tools / filename}")
        if not (port_tools.parent / "lifted" / "port_diag_hooks.cpp").is_file():
            parser.error(f"missing diagnostic implementation beside {port_tools}")
    dependency_path = args.pythonpath.resolve(strict=True) if args.pythonpath else None
    git = subprocess.run(["git", "-C", str(toolkit), "rev-parse", "HEAD"],
                         capture_output=True, text=True, check=False)
    toolkit_commit = git.stdout.strip() if git.returncode == 0 else "unknown"
    if args.expected_toolkit_commit:
        expected_commit = args.expected_toolkit_commit.lower()
        if len(expected_commit) != 40 or any(c not in "0123456789abcdef" for c in expected_commit):
            parser.error("--expected-toolkit-commit must be 40 hexadecimal characters")
        if toolkit_commit.lower() != expected_commit:
            parser.error(f"toolkit commit mismatch: expected {expected_commit}, found {toolkit_commit}")
    dirty = subprocess.run(["git", "-C", str(toolkit), "status", "--porcelain", "--untracked-files=no"],
                           capture_output=True, text=True, check=False)

    analysis = output_root / "analysis"
    lifted = output_root / "lifted"
    logs = output_root / "logs"
    temporary = output_root / "tmp"
    for directory in (analysis, lifted, logs, temporary):
        directory.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["TEMP"] = env["TMP"] = str(temporary)
    if dependency_path:
        env["PYTHONPATH"] = str(dependency_path) + os.pathsep + env.get("PYTHONPATH", "")
    stem = elf.stem
    metadata = {
        "elf_sha256": actual,
        "elf_filename": elf.name,
        "toolkit_commit": toolkit_commit,
        "toolkit_tracked_files_dirty": bool(dirty.stdout.strip()) if dirty.returncode == 0 else None,
        "tool_sha256": {filename: sha256(toolkit / "tools" / filename) for filename in TOOL_NAMES},
        "names_sha256": sha256(names) if names else None,
        "jt_splits_sha256": sha256(jt_splits),
        "code_end": hex(code_end),
        "jobs": args.jobs,
        "chunks": args.chunks,
        "diagnostic_hooks": bool(args.diagnostic_hooks),
    }
    (output_root / "regeneration.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    print(f"ELF {elf.name} SHA-256 {actual}; toolkit {metadata['toolkit_commit']}", flush=True)

    python = sys.executable
    tools = toolkit / "tools"
    run_stage("01-ppu-loader", [python, "-B", str(tools / "ppu_loader.py"),
              str(elf), "-o", str(analysis)], logs, env)
    functions_seed = analysis / f"{stem}.functions.json"
    imports = analysis / f"{stem}.imports.json"
    if not functions_seed.is_file() or not imports.is_file():
        raise RuntimeError("loader did not emit expected function/import JSON")
    full = analysis / "functions_full.json"
    merged = analysis / "functions_merged.json"
    run_stage("02-find-functions", [python, "-B", str(tools / "find_functions.py"),
              str(elf), "--seed-json", str(functions_seed), "-o", str(full)], logs, env)
    run_stage("03-jt-splits", [python, "-B", str(jt_splits), str(elf), str(full),
              "--out", str(merged)], logs, env)
    actual_splits = function_starts(full) - function_starts(merged)
    if actual_splits != EXPECTED_JT_SPLITS:
        got = ", ".join(hex(address) for address in sorted(actual_splits))
        want = ", ".join(hex(address) for address in sorted(EXPECTED_JT_SPLITS))
        raise RuntimeError(f"unexpected jump-table merges: got [{got}], expected [{want}]")
    metadata["jt_splits_merged"] = [hex(address) for address in sorted(actual_splits)]
    run_stage("04-gen-hle-nids", [python, "-B", str(tools / "gen_hle_nids.py"),
              "--all", "--out", str(lifted / "ppu_hle_nids.cpp")], logs, env)
    command = [python, "-B", str(tools / "ppu_lifter.py"), str(elf),
               "--functions", str(merged), "--hle-stubs", str(imports),
               "--code-end", hex(code_end), "--jobs", str(args.jobs),
               "--chunks", str(args.chunks), "--output", str(lifted)]
    if names:
        command.extend(("--names", str(names)))
    run_stage("05-ppu-lifter", command, logs, env)
    if args.diagnostic_hooks:
        copy_and_apply_diagnostic_hooks(lifted, port_tools, logs)

    files = sorted(lifted.glob("ppu_recomp_*.cpp"))
    if not (lifted / "ppu_recomp.h").is_file() or not (lifted / "ppu_recomp_table.cpp").is_file():
        raise RuntimeError("lifter did not emit header and function table")
    metadata["generated_cpp_count"] = len(files)
    metadata["generated_bytes"] = sum(f.stat().st_size for f in lifted.iterdir() if f.is_file())
    (output_root / "regeneration.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    print(f"output {lifted}: {len(files)} C++ files, {metadata['generated_bytes']:,} bytes", flush=True)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError) as error:
        print(f"regeneration failed: {error}", file=sys.stderr)
        raise SystemExit(1)
