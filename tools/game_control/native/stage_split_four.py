"""Stage a verified, opt-in three/four-player observer in a separate overlay."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

import stage_observer as base_stage
from stage_boarding import verify_base, verify_toolkit

SOURCE = Path(__file__).resolve().parent
PIN = "fd83f3fa63603296ba0edd5ce7d8feadc79c1aa1a3aa9b2a7a447b9a0b2494a5"
MANIFEST = "split-four-inputs.json"


def one(text, old, new, count=1):
    if text.count(old) != count:
        raise ValueError(f"Unexpected observer anchor count: expected {count}, got {text.count(old)}")
    return text.replace(old, new)


def transform(text):
    text = one(text, "unsigned every = 1;", "unsigned every = 1;\nint observed_players = 2;")
    for key in ("network_slot", "hero"):
        old = ("    for (int seat = 0; seat != 2; ++seat)\n"
               f"        if (player(seat).{key} == {key}) return seat;\n"
               "    return -1;")
        new = ("    int found = -1;\n"
               "    for (int seat = 0; seat != observed_players; ++seat) {\n"
               f"        if (player(seat).{key} == {key}) {{\n"
               "            if (found >= 0) return -1;\n"
               "            found = seat;\n"
               "        }\n"
               "    }\n"
               "    return found;")
        text = one(text, old, new)
    old = "    player_json(line, 0);\n    line += ',';\n    player_json(line, 1);"
    new = "    for (int slot = 0; slot < observed_players; ++slot) {\n        if (slot) line += ',';\n        player_json(line, slot);\n    }"
    text = one(text, old, new)
    old = '    const auto sample_every = env_value("PORT_SPLIT_OBSERVER_EVERY");'
    new = '''    const auto players = env_value("PORT_SPLIT_OBSERVER_PLAYERS");
    if (!players.empty()) {
        if (players != "2" && players != "3" && players != "4") {
            std::fputs("[split-observer] player count must be 2, 3 or 4\\n", stderr);
            return;
        }
        observed_players = players[0] - '0';
    }
    const auto sample_every = env_value("PORT_SPLIT_OBSERVER_EVERY");'''
    return one(text, old, new)


def expected_observer():
    raw = (SOURCE / "port_split_observer.cpp").read_bytes()
    if hashlib.sha256(raw).hexdigest() != PIN:
        raise ValueError("Observer revision differs from pinned input")
    return transform(raw.decode("utf8").replace("\r\n", "\n")).encode()


def verify(output):
    verify_toolkit(output / "toolkit")
    saved = json.loads((output / MANIFEST).read_text(encoding="utf8"))
    if base_stage.manifest(output) != saved["files"]:
        raise ValueError("Split observer build inputs differ")
    if saved["files"]["lifted/port_split_observer.cpp"] != hashlib.sha256(expected_observer()).hexdigest():
        raise ValueError("Split observer source differs from the pinned transformation")
    if saved["files"]["lifted/port_split_observer.h"] != base_stage.sha256(SOURCE / "port_split_observer.h"):
        raise ValueError("Observer header changed")
    print(f"Verified {len(saved['files'])} split observer inputs in {output}")


def stage(base, output):
    if output.exists() or output.is_relative_to(base) or base.is_relative_to(output):
        raise ValueError("Choose a new output path outside the input source tree")
    verify_base(base)
    converted = expected_observer()
    output.mkdir(parents=True, exist_ok=False)
    for name in ("toolkit", "project", "lifted"):
        shutil.copytree(base / name, output / name)
    (output / "lifted/port_split_observer.cpp").write_bytes(converted)
    saved = {"base_manifest_sha256": base_stage.sha256(base / "observer-inputs.json"),
             "files": base_stage.manifest(output)}
    (output / MANIFEST).write_text(json.dumps(saved, indent=2) + "\n", encoding="utf8")
    verify(output)


def main():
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
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        raise SystemExit(str(exc)) from exc
