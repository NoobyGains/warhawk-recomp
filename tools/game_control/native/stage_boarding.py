"""Prepare a separate, pinned observer overlay with boarding hooks."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import stage_observer as base_stage

HERE = Path(__file__).resolve().parent
MANIFEST = "boarding-inputs.json"
INPUTS = {
    "ppu_recomp_015.cpp": "6e951f4164a4bc3dccbcac0fdde156b75d81fb7edc76c3b586bf2586fc7dd64a",
    "ppu_recomp_030.cpp": "b4a45600b4f3fd226b2f8848b27e6da5f65e29ccedf8054bc11484be2743391d",
}
SUPPORT = ("boarding_hooks.h", "boarding_observer.inc")
SPAWN = ("001C07D8", "001C2FC0", "001C37D0")
SELECTOR = "0033A188"
RETURNS = ("0033A234", "0033A2F8")
CALLEE = "00339C68"


def replace_once(text: str, old: str, new: str) -> str:
    if text.count(old) != 1:
        raise ValueError(f"Expected one observer anchor, found {text.count(old)}")
    return text.replace(old, new, 1)


def observer_source(text: str) -> str:
    pairs = (
        ('#include "port_split_observer.h"', '#include "port_split_observer.h"\n#include "boarding_hooks.h"'),
        ('bool port_split_observer_enabled = false;', 'bool port_split_observer_enabled = false;\nbool port_boarding_observer_enabled = false;'),
        ('    if (ptr(hero + 0x7D4) != seat || ptr(seat + 8) != hero) return {};',
         '    if ((hero && ptr(hero + 0x7D4) != seat) || read_word(seat + 8) != hero) return {};'),
        ('std::string line_header(const char* kind)', 'std::string line_header(const char* kind, std::optional<unsigned long long> sample_us = std::nullopt)'),
        ('    number(line, std::chrono::duration_cast<std::chrono::microseconds>(Clock::now() - start).count());',
         '    if (sample_us) number(line, *sample_us);\n    else number(line, std::chrono::duration_cast<std::chrono::microseconds>(Clock::now() - start).count());'),
        ('void player_json(std::string& line, int seat)',
         'Vehicle vehicle(uint32_t hero, uint32_t seat, std::optional<uint32_t>) { return vehicle(hero, seat); }\n'
         '#include "boarding_observer.inc"\n\nvoid player_json(std::string& line, int seat, std::optional<uint32_t> game_ms)'),
        ('else mounted = vehicle(p.hero, *seat);', 'else mounted = vehicle(p.hero, *seat, game_ms);'),
        (r'    line += ",\"vehicle\":"; vehicle_json(line, mounted);',
         r'''    line += ",\"vehicle\":"; vehicle_json(line, mounted);
    if (port_boarding_observer_enabled)
        boarding_json(line, seat, p, is_mounted == false && hp && *hp > 0, game_ms);'''),
        ('    auto line = line_header("sample");',
         '''    const auto sample_us = static_cast<unsigned long long>(
        std::chrono::duration_cast<std::chrono::microseconds>(Clock::now() - start).count());
    if (port_boarding_observer_enabled) {
        std::fprintf(stdout, "[boarding-flip] %llu at %llu us\\n", flip, sample_us);
        std::fflush(stdout);
    }
    auto line = line_header("sample", sample_us);'''),
        (r'    line += ",\"game_ms\":"; maybe_number(line, read_word(kGameMilliseconds));',
         r'''    const auto game_ms = read_word(kGameMilliseconds);
    const bool live = ptr(kSessionState) > 2 && phase == 0x0B;
    const auto boarding_clock = live ? game_ms : std::nullopt;
    line += ",\"game_ms\":"; maybe_number(line, game_ms);'''),
        (r'    line += ptr(kSessionState) > 2 && phase == 0x0B ? ",\"round_live\":true" : ",\"round_live\":false";',
         r'    line += live ? ",\"round_live\":true" : ",\"round_live\":false";'),
        ('    player_json(line, 0);', '    player_json(line, 0, boarding_clock);'),
        ('    player_json(line, 1);', '    player_json(line, 1, boarding_clock);'),
        ('    port_split_observer_enabled = true;',
         '    port_boarding_observer_enabled = every == 1 && env_value("PORT_BOARDING_OBSERVER") == "1";\n    port_split_observer_enabled = true;'),
    )
    for old, new in pairs:
        text = replace_once(text, old, new)
    return text + '''
void port_boarding_observer_selection(uint32_t attachment, uint32_t result)
{
    const std::lock_guard lock(output_mutex);
    record_boarding_selection(attachment, result);
}

void port_boarding_observer_respawn(uint32_t network_slot)
{
    if (network_slot >= boarding_lives.size()) return;
    const std::lock_guard lock(output_mutex);
    if (output) ++boarding_lives[network_slot];
}
'''


def inject(text: str, unit: str) -> str:
    if "boarding_hooks.h" in text:
        raise ValueError("Boarding hooks already present")
    if unit not in INPUTS:
        raise ValueError(f"Unexpected translation unit: {unit}")
    changes = []
    if unit.endswith("015.cpp"):
        for address in SPAWN:
            start, body = base_stage.function_section(text, address)
            anchor = base_stage.one(r"^[ \t]*PPU_MM_SNAP\b[^\n]*$", body)
            changes.append((start + anchor.end(),
                "\n    if (port_boarding_observer_enabled) "
                "port_boarding_observer_respawn(uint32_t(ctx->gpr[4]));"))
    else:
        start, body = base_stage.function_section(text, SELECTOR)
        for pc in RETURNS:
            anchor = base_stage.one(
                rf"^[ \t]*(?=[^\n]*\b0x{pc}\b)(?=[^\n]*\bfunc_{CALLEE}\b)[^\n]+$", body)
            changes.append((start + anchor.end(),
                "\n    if (port_boarding_observer_enabled) "
                "port_boarding_observer_selection(uint32_t(ctx->gpr[31]), uint32_t(ctx->gpr[3] & 0xff));"))
    for position, insertion in sorted(changes, reverse=True):
        text = text[:position] + insertion + text[position:]
    return '#include "boarding_hooks.h"\n' + text


def git_readonly(toolkit: Path, *args: str) -> str:
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0")
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES"):
        env.pop(name, None)
    return subprocess.check_output(["git", "-C", str(toolkit), *args], env=env, text=True).strip()


def verify_toolkit(toolkit: Path) -> None:
    gitdir = toolkit / ".git"
    if (not gitdir.is_dir() or gitdir.is_symlink() or (gitdir / "objects").is_symlink()
            or (gitdir / "objects/info/alternates").exists() or (gitdir / "commondir").exists()):
        raise ValueError("Expected a self-contained toolkit checkout")
    if (Path(git_readonly(toolkit, "rev-parse", "--show-toplevel")).resolve() != toolkit.resolve()
            or git_readonly(toolkit, "rev-parse", "HEAD") != base_stage.ANCHORS["toolkit_commit"]
            or git_readonly(toolkit, "rev-parse", "HEAD^{tree}") != base_stage.ANCHORS["toolkit_tree"]
            or git_readonly(toolkit, "diff", "--cached", "--name-only")
            or git_readonly(toolkit, "diff", "--name-only") != base_stage.GCM_FILE.removeprefix("toolkit/")
            or git_readonly(toolkit, "ls-files", "--others", "--exclude-standard")):
        raise ValueError("Unexpected staged toolkit revision or changes")


def verify_base(base: Path) -> None:
    verify_toolkit(base / "toolkit")
    saved = json.loads((base / "observer-inputs.json").read_text(encoding="utf-8"))
    if base_stage.manifest(base) != saved:
        raise ValueError("Observer source files changed after staging")
    for name in base_stage.OBSERVER_FILES:
        if saved["lifted/" + name] != base_stage.sha256(HERE / name):
            raise ValueError(f"Installed observer source differs: {name}")


def verify(output: Path) -> None:
    saved = json.loads((output / MANIFEST).read_text(encoding="utf-8"))
    verify_toolkit(output / "toolkit")
    if base_stage.manifest(output) != saved["files"]:
        raise ValueError("Boarding overlay source hashes differ")
    for name in ("port_split_observer.h", *SUPPORT):
        if saved["files"]["lifted/" + name] != base_stage.sha256(HERE / name):
            raise ValueError(f"Canonical observer source changed: {name}")
    expected = observer_source((HERE / "port_split_observer.cpp").read_text(encoding="utf-8"))
    if saved["files"]["lifted/port_split_observer.cpp"] != hashlib.sha256(expected.encode()).hexdigest():
        raise ValueError("Boarding observer differs from canonical transformation")
    print(f"Verified {len(saved['files'])} staged boarding inputs in {output}")


def stage(base: Path, output: Path) -> None:
    if output.exists() or output.is_relative_to(base) or base.is_relative_to(output):
        raise ValueError("Choose a new output path outside the source tree")
    verify_base(base)
    edits = {}
    for name, expected in INPUTS.items():
        path = base / "lifted" / name
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != expected:
            raise ValueError(f"Unexpected generated source SHA-256: {name}")
        text = raw.decode("latin-1").replace("\r\n", "\n")
        text = inject(text, name)
        edits[name] = (text.replace("\n", "\r\n") if b"\r\n" in raw else text).encode("latin-1")
    for name in SUPPORT:
        if not (HERE / name).is_file():
            raise ValueError(f"Missing canonical source: {name}")
    observer = observer_source((HERE / "port_split_observer.cpp").read_text(encoding="utf-8"))
    output.mkdir(parents=True)
    for name in ("toolkit", "project", "lifted"):
        shutil.copytree(base / name, output / name)
    for name, raw in edits.items():
        (output / "lifted" / name).write_bytes(raw)
    (output / "lifted/port_split_observer.cpp").write_bytes(observer.encode())
    for name in SUPPORT:
        shutil.copyfile(HERE / name, output / "lifted" / name)
    receipt = {"base_manifest_sha256": base_stage.sha256(base / "observer-inputs.json"),
               "files": base_stage.manifest(output)}
    (output / MANIFEST).write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    verify(output)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if args.verify:
        verify(args.output.resolve())
    elif args.base:
        stage(args.base.resolve(), args.output.resolve())
    else:
        parser.error("staging requires --base")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error)) from error
