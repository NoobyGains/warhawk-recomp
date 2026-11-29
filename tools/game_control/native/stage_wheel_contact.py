"""Stage the wheel-contact reader over the pinned, private exact-callsite build sources."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess


HERE = Path(__file__).resolve().parent
BASE_SHA = "c6a954e04bb990c61d6bdf963b1c5e1976a62b9886187182f69e8e12ea12ec6c"
MANIFEST = "wheel-inputs.json"
OBSERVER = "lifted/port_split_observer.cpp"
HEADER = "lifted/aircraft_wheel_contact.h"
BASE_VERIFY = HERE.parent / "indirect/stage_coverage.py"


def sha(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def once(source, before, after):
    if source.count(before) != 1:
        raise ValueError(f"Expected one observer source anchor: {before!r}")
    return source.replace(before, after, 1)


def observe_wheels(path, hull_health):
    source = path.read_text(encoding="utf-8")
    replacements = (
        ('#include "port_split_observer.h"', '#include "port_split_observer.h"\n#include "aircraft_wheel_contact.h"'),
        ('bool port_split_observer_enabled = false;',
         'bool port_split_observer_enabled = false;\n\n'
         '__declspec(noinline) std::optional<warhawk::WheelContact> port_aircraft_wheel_contact(\n'
         '    std::optional<uint32_t> (*read)(uint32_t), uint32_t pilot, uint32_t game_ms)\n'
         '{\n    return warhawk::read_wheel_contact(read, pilot, game_ms);\n}'),
        ('    std::optional<uint16_t> model_id, entity_id;', '    std::optional<uint16_t> model_id, entity_id;\n'
         '    std::optional<warhawk::WheelContact> wheels;'),
        ('Vehicle vehicle(uint32_t hero, uint32_t seat)',
         'Vehicle vehicle(uint32_t hero, uint32_t seat, std::optional<uint32_t> game_ms)'),
        ('        uint8_t velocity[12];',
         '        if (game_ms && result.state && (result.model_id == 64 || result.model_id == 65)) {\n'
         '            result.wheels = port_aircraft_wheel_contact(read_word, seat, *game_ms);\n'
         '            if (read_word(kGameMilliseconds) != game_ms || ptr(seat + 0x1C18) != active_state)\n'
         '                result.wheels.reset();\n'
         '        }\n        uint8_t velocity[12];'),
        (r'    line += ",\"world_velocity\":"; vec(line, v.world_velocity);',
         r'''    line += ",\"world_velocity\":"; vec(line, v.world_velocity);
    line += ",\"recent_wheel_contact\":";
    line += !v.wheels ? "null" : v.wheels->fresh ? "true" : "false";
    line += ",\"wheel_contact\":";
    if (v.wheels) {
        line += "{\"fresh\":"; number(line, v.wheels->fresh);
        line += ",\"total\":"; number(line, v.wheels->total);
        line += '}';
    } else {
        line += "null";
    }'''),
        ('void player_json(std::string& line, int seat)',
         'void player_json(std::string& line, int seat, std::optional<uint32_t> game_ms)'),
        ('else mounted = vehicle(p.hero, *seat);',
         'else mounted = vehicle(p.hero, *seat, hp && *hp > 0 ? game_ms : std::nullopt);'),
        (r'    line += ",\"game_ms\":"; maybe_number(line, read_word(kGameMilliseconds));',
         r'''    const auto game_ms = read_word(kGameMilliseconds);
    const bool live = ptr(kSessionState) > 2 && phase == 0x0B;
    const auto wheel_clock = live ? game_ms : std::nullopt;
    line += ",\"game_ms\":"; maybe_number(line, game_ms);'''),
        (r'    line += ptr(kSessionState) > 2 && phase == 0x0B ? ",\"round_live\":true" : ",\"round_live\":false";',
         r'    line += live ? ",\"round_live\":true" : ",\"round_live\":false";'),
        ('    player_json(line, 0);', '    player_json(line, 0, wheel_clock);'),
        ('    player_json(line, 1);', '    player_json(line, 1, wheel_clock);'),
    )
    for before, after in replacements:
        source = once(source, before, after)
    if hull_health:
        source = once(source, "    std::optional<warhawk::WheelContact> wheels;",
                      "    std::optional<warhawk::WheelContact> wheels;\n    std::optional<float> hull_health, hull_max_health;")
        source = once(source, "            result.wheels = port_aircraft_wheel_contact(read_word, seat, *game_ms);",
                      "            uint8_t hull[12];\n"
                      "            if (read_guest(object + 0x20, hull, sizeof hull)) {\n"
                      "                const auto maximum = f32(hull), current = f32(hull + 8);\n"
                      "                if (maximum && current && *maximum > 0 && *current >= 0 && *current <= *maximum) {\n"
                      "                    result.hull_health = current;\n"
                      "                    result.hull_max_health = maximum;\n"
                      "                }\n"
                      "            }\n"
                      "            result.wheels = port_aircraft_wheel_contact(read_word, seat, *game_ms);")
        source = once(source, "            if (read_word(kGameMilliseconds) != game_ms || ptr(seat + 0x1C18) != active_state)\n"
                      "                result.wheels.reset();",
                      "            if (read_word(kGameMilliseconds) != game_ms || ptr(seat + 0x1C18) != active_state) {\n"
                      "                result.wheels.reset();\n"
                      "                result.hull_health.reset();\n"
                      "                result.hull_max_health.reset();\n"
                      "            }")
        source = once(source, r'    line += ",\"recent_wheel_contact\":";',
                      r'''    line += ",\"hull_health\":"; maybe_number(line, v.hull_health);
    line += ",\"hull_max_health\":"; maybe_number(line, v.hull_max_health);
    line += ",\"recent_wheel_contact\":";''')
    path.write_text(source, encoding="utf-8", newline="\n")


def verify(root):
    manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    for relative, digest in manifest["files"].items():
        if sha(root / relative) != digest:
            raise ValueError(f"Staged source hash mismatch: {relative}")
    if sha(HERE / Path(HEADER).name) != manifest["files"][HEADER]:
        raise ValueError("Canonical wheel reader source differs from the staged copy")
    print(f"Verified {len(manifest['files'])} wheel observer build inputs. Manifest SHA-256 {sha(root / MANIFEST)}")


def stage(base, output, hull_health):
    if output.exists() or output.is_relative_to(base):
        raise ValueError("Choose a new external stage directory")
    source_manifest = base / "coverage-inputs.json"
    if sha(source_manifest) != BASE_SHA:
        raise ValueError("Different exact-callsite source revision")
    subprocess.run(["python", "-B", str(BASE_VERIFY), "--verify", "--output", str(base)], check=True)
    output.mkdir(parents=True)
    for name in ("toolkit", "project", "lifted"):
        shutil.copytree(base / name, output / name)
    observe_wheels(output / OBSERVER, hull_health)
    shutil.copyfile(HERE / Path(HEADER).name, output / HEADER)
    files = json.loads(source_manifest.read_text(encoding="utf-8"))["files"]
    files[OBSERVER] = sha(output / OBSERVER)
    files[HEADER] = sha(output / HEADER)
    (output / MANIFEST).write_text(json.dumps(dict(base_manifest_sha256=BASE_SHA, files=files), indent=2) + "\n",
                                  encoding="utf-8")
    verify(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--base", type=Path)
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--with-hull-health", action="store_true")
    args = parser.parse_args()
    if args.verify:
        verify(args.output.resolve())
    elif args.base:
        stage(args.base.resolve(), args.output.resolve(), args.with_hull_health)
    else:
        parser.error("staging requires --base")
