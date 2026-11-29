"""Install the observer on a fresh private copy of an owned candidate-8b lift."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path


HERE = Path(__file__).resolve().parent
ANCHORS = json.loads((HERE / "anchors.json").read_text(encoding="utf-8"))
OBSERVER_FILES = ("port_split_observer.cpp", "port_split_observer.h")
INCLUDE = '#include "port_split_observer.h"\n'
GCM_FILE = "toolkit/libs/video/cellGcmSys.c"
MAIN_FILE = "project/main.cpp"


def sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def git(folder: Path, *args: str) -> str:
    return subprocess.check_output(["git", "-C", str(folder), *args], text=True).strip()


def one(pattern: str, text: str) -> re.Match[str]:
    matches = list(re.finditer(pattern, text, re.MULTILINE))
    if len(matches) != 1:
        raise ValueError(f"Expected one anchor for {pattern}, found {len(matches)}")
    return matches[0]


def insert_at(text: str, offset: int, insertion: str) -> str:
    return text[:offset] + insertion + text[offset:]


def instrument_gcm(text: str) -> str:
    declaration = one(r"^volatile [\w ]*\bg_port_gcm_flips\s*=.*$", text)
    text = insert_at(text, declaration.end(), "\nvoid (*g_port_split_observer_flip)(unsigned long long) = 0;")
    assignment = one(r"^([ \t]+)g_port_gcm_flips\s*=\s*(\w+);.*$", text)
    return insert_at(text, assignment.end(),
                     f"\n{assignment[1]}if (g_port_split_observer_flip) g_port_split_observer_flip({assignment[2]});")


def instrument_main(text: str) -> str:
    include = one(r'^#include\s+"port_extension\.h".*$', text)
    text = insert_at(text, include.start(), INCLUDE)
    banner = one(r'^(\s*)printf\("[^"\n]*ps3recomp game runner[^"\n]*"\);$', text)
    return insert_at(text, banner.end(), "\n    port_split_observer_init();")


def function_section(text: str, address: str) -> tuple[int, str]:
    start = one(rf"^void func_{address}\([^;\n]*\)\s*\{{", text)
    rest = text[start.start():]
    end = re.search(r"\n\}", rest)
    if not end:
        raise ValueError(f"Could not locate end of function {address}")
    return start.start(), rest[:end.end()]


def instrument_guest(text: str, kind: str, anchor: dict[str, str]) -> str:
    base, body = function_section(text, anchor["function"])
    if kind == "kill_credit":
        block = one(rf"^loc_{anchor['block']}:$", body)
        remaining = body[block.end() + 1:].splitlines(keepends=True)
        # The hash-pinned block emits one source line per guest instruction up to the store.
        delta = int(anchor["store_pc"], 16) - int(anchor["block"], 16)
        ordinal = delta // 4
        if delta < 0 or delta % 4 or ordinal >= len(remaining) or not re.match(r"^[ \t]+vm_write32\(", remaining[ordinal]):
            raise ValueError("Credited kill store is absent from the pinned guest-PC position")
        store_end = block.end() + sum(len(line) for line in remaining[:ordinal + 1])
        hook = ("\n        if (port_split_observer_enabled)\n"
                "            port_split_observer_kill(uint32_t(ctx->gpr[31]), vm_read32(ctx->gpr[1] + 0x98), uint32_t(ctx->gpr[9]));")
        return INCLUDE + insert_at(text, base + store_end, hook)

    call = one(rf"^([ \t]+)(?=[^\n]*\b0x{anchor['return_pc']}\b)(?=[^\n]*\bfunc_{anchor['callee']}\b)[^\n]+$", body)
    indentation = call[1]
    if kind == "pistol_shot":
        before = ("PortObserverShot observation{};", "if (port_split_observer_enabled)",
                  "    observation = port_split_observer_shot_begin(uint32_t(ctx->gpr[31]));")
        after = "if (observation.hero) port_split_observer_shot_end(observation, uint32_t(ctx->gpr[3]));"
    elif kind == "damage":
        before = ("PortObserverDamage observation{};", "if (port_split_observer_enabled)",
                  "    observation = port_split_observer_damage_begin(uint32_t(ctx->gpr[27]), uint32_t(ctx->gpr[31]), ctx->fpr[1]);")
        after = "if (observation.victim) port_split_observer_damage_end(observation);"
    else:
        raise ValueError(f"Unexpected anchor kind {kind}")
    guarded = ("{", *("    " + line for line in (*before, call[0].lstrip(), after)), "}")
    replacement = "\n".join(indentation + line for line in guarded)
    return INCLUDE + text[:base + call.start()] + replacement + text[base + call.end():]


def transform(relative: str, data: bytes) -> bytes:
    text = data.decode("latin-1").replace("\r\n", "\n")
    if relative == GCM_FILE:
        text = instrument_gcm(text)
    elif relative == MAIN_FILE:
        text = instrument_main(text)
    else:
        kind, anchor = next((kind, anchor) for kind, anchor in ANCHORS["hooks"].items()
                            if relative == "lifted/" + anchor["unit"])
        text = instrument_guest(text, kind, anchor)
    if b"\r\n" in data:
        text = text.replace("\n", "\r\n")
    return text.encode("latin-1")


def manifest(output: Path) -> dict[str, str]:
    paths = [output / GCM_FILE]
    for name in ("project", "lifted"):
        paths.extend(path for path in (output / name).rglob("*") if path.is_file())
    return {path.relative_to(output).as_posix(): sha256(path) for path in sorted(paths)}


def verify(output: Path) -> None:
    toolkit = output / "toolkit"
    if git(toolkit, "rev-parse", "HEAD") != ANCHORS["toolkit_commit"]:
        raise ValueError("Observer toolkit commit changed")
    if git(toolkit, "write-tree") != ANCHORS["toolkit_tree"]:
        raise ValueError("Observer toolkit index changed")
    if git(toolkit, "diff-files", "--name-only") != GCM_FILE.removeprefix("toolkit/"):
        raise ValueError("Unexpected changes in observer toolkit")
    if git(toolkit, "ls-files", "--others", "--exclude-standard"):
        raise ValueError("Unexpected untracked files in observer toolkit")
    saved = json.loads((output / "observer-inputs.json").read_text(encoding="utf-8"))
    if manifest(output) != saved:
        raise ValueError("Observer source files changed after staging")
    for filename in OBSERVER_FILES:
        if saved["lifted/" + filename] != sha256(HERE / filename):
            raise ValueError(f"Installed {filename} differs from the canonical source")
    print(f"Verified {len(saved)} staged source hashes in {output}")


def stage(sources: dict[str, Path], output: Path) -> None:
    if output.exists() or any(output.is_relative_to(source) for source in sources.values()):
        raise ValueError("Choose a new output path outside the input source trees")
    if not all(source.is_dir() for source in sources.values()):
        raise ValueError("Toolkit, project and lift inputs must be existing directories")
    if git(sources["toolkit"], "rev-parse", "HEAD") != ANCHORS["toolkit_commit"]:
        raise ValueError("Expected the pinned candidate-8b toolkit commit")

    edits = {}
    for relative, digest in ANCHORS["files"].items():
        name, file = relative.split("/", 1)
        data = (sources[name] / file).read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"Unexpected original SHA-256 for {relative}")
        edits[relative] = transform(relative, data)

    output.mkdir(parents=True)
    subprocess.run(["git", "clone", "--no-local", "--no-checkout", "--single-branch",
                    "--config", "core.autocrlf=true", "--config", "core.longpaths=true",
                    str(sources["toolkit"]), str(output / "toolkit")], check=True)
    git(output / "toolkit", "checkout", "--detach", ANCHORS["toolkit_commit"])
    for name in ("project", "lifted"):
        shutil.copytree(sources[name], output / name)
    for relative, contents in edits.items():
        (output / relative).write_bytes(contents)
    for filename in OBSERVER_FILES:
        shutil.copyfile(HERE / filename, output / "lifted" / filename)
    (output / "observer-inputs.json").write_text(json.dumps(manifest(output), indent=2) + "\n", encoding="utf-8")
    verify(output)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("toolkit", "project", "lifted", "output"):
        parser.add_argument("--" + name, type=Path, required=(name == "output"))
    parser.add_argument("--verify", action="store_true", help="verify a previously staged output")
    args = parser.parse_args()
    if args.verify:
        verify(args.output.resolve())
        return
    sources = {name: getattr(args, name) for name in ("toolkit", "project", "lifted")}
    if not all(sources.values()):
        parser.error("staging requires --toolkit, --project and --lifted")
    stage({name: root.resolve() for name, root in sources.items()}, args.output.resolve())


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error)) from error
