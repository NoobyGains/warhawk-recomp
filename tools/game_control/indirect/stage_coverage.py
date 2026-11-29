"""Stage literal guest-site instrumentation over the verified candidate-8b observer."""

import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess


HERE = Path(__file__).resolve().parent
ELF_SHA = "f8da164d6a2b5baf9b71f5b8cad3f8d1cec01ec6be182f093cf59babe5d520ab"
CALLS_SHA = "942f37d5cbecc7e7585b863da56abf649b80ead9dcc8517084bf233d05377b84"
BASE_SHA = "30999dfa77eaa6f7a19a6d8f806bf706876765f7384934a3df4f1e06fc183990"
LOADER_SHA = "fbd352910ed2219040e291d26f82efe20e7fc16485fb9d880cc0c99352834498"
BASE_COMMIT = "5f4491d66ebe69ec38bb3d4dd2b1771a6cd73817"
GCM = "toolkit/libs/video/cellGcmSys.c"
LOADER = "toolkit/runtime/ppu/ppu_loader.cpp"
HOOKS = ("port_icall_coverage.h", "port_icall_coverage.cpp")
SITE_COUNT = 7918
CONTROL_SITE = 0x00012588
CONTROL_CALLER = 0x00012548

CALLSITE = re.compile(rb"ctx->lr = 0x([0-9a-fA-F]{8});[ \t]+(?:if \([^;\r\n]+\) \{[ \t]+)?(ps3_indirect_call\(ctx\))")
OWNER = re.compile(rb"^void func_([0-9a-fA-F]{8})\(", re.M)
DECLARATION = b'extern "C" void port_icall_coverage_dispatch(ppu_context*, uint32_t);'


def sha(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def require_hash(path, expected):
    if sha(path) != expected:
        raise ValueError(f"Source SHA-256 mismatch: {path}")


def git(folder, *args):
    return subprocess.check_output(["git", "-C", str(folder), *args], text=True).strip()


def linked_ctr(word):
    return word >> 26 == 19 and (word >> 1) & 0x3FF == 528 and (word & 1) == 1


def extract_sites(elf, calls):
    require_hash(elf, ELF_SHA)
    require_hash(calls, CALLS_SHA)
    image = elf.read_bytes()
    header = struct.unpack_from(">16sHHIQQQIHHHHHH", image)
    if header[0][:6] != b"\x7fELF\x02\x02" or header[2] != 21 or header[9] != 56:
        raise ValueError("Expected big-endian ELF64 PowerPC")
    regions = []
    for index in range(header[10]):
        kind, flags, offset, address, _, length, _, _ = struct.unpack_from(">IIQQQQQQ", image, header[5] + header[9] * index)
        if kind == 1 and flags & 1:
            regions.append((address, address + length, offset))
    sites = {}
    with calls.open(encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file, delimiter="\t"):
            if row["kind"] == "descriptor" and int(row["site"], 16) == CONTROL_SITE:
                if int(row["caller"], 16) != CONTROL_CALLER or not row["callee"]:
                    raise ValueError("Invalid known descriptor control row")
                if CONTROL_SITE in sites:
                    continue  # One instruction has several statically resolved descriptor targets.
            elif row["kind"] != "indirect" or row["callee"]:
                continue
            site, caller = int(row["site"], 16), int(row["caller"], 16)
            offsets = [offset + site - start for start, end, offset in regions if start <= site <= end - 4]
            if site in sites or len(offsets) != 1 or site & 3:
                raise ValueError(f"Ambiguous site 0x{site:08X}")
            word = struct.unpack_from(">I", image, offsets[0])[0]
            if not linked_ctr(word):
                raise ValueError(f"Not a linked CTR dispatch: 0x{site:08X}")
            sites[site] = (caller, word)
    if len(sites) != SITE_COUNT + 1 or CONTROL_SITE not in sites:
        raise ValueError(f"Expected {SITE_COUNT} targetless sites and one descriptor control")
    return sites


def instrument_lift(raw, sites):
    found = []
    owners = iter(OWNER.finditer(raw))
    pending = next(owners, None)
    current = None
    chunks = []
    cursor = 0
    for match in CALLSITE.finditer(raw):
        site = int(match[1], 16) - 4
        if site not in sites:
            continue
        while pending and pending.start() < match.start():
            current = int(pending[1], 16)
            pending = next(owners, None)
        if current is None:
            raise ValueError(f"Missing owner for site {site:08X}")
        chunks.extend((raw[cursor:match.start(2)], f"port_icall_coverage_dispatch(ctx, 0x{site:08X}u)".encode()))
        cursor = match.end(2)
        found.append((site, current))
    if not found:
        return raw, found
    newline = b"\r\n" if b"\r\n" in raw else b"\n"
    include = b'#include "ppu_recomp.h"' + newline
    if raw.count(include) != 1:
        raise ValueError("Missing unique lift header include")
    chunks.append(raw[cursor:])
    return b"".join(chunks).replace(include, include + DECLARATION + newline, 1), found


def replace(text, old, new, count=1):
    actual = text.count(old)
    if actual != count:
        raise ValueError(f"Expected {count} anchors for {old!r}, found {actual}")
    return text.replace(old, new)


def instrument_loader(raw):
    text = raw.decode("latin-1").replace("\r\n", "\n")
    impl = "static void ps3_indirect_call_impl(ppu_context* ctx"
    text = replace(text, impl + ")", impl + ", uint32_t coverage_site)", 2)
    text = replace(text, 'extern "C" void ps3_indirect_call(ppu_context* ctx)\n{',
                   "static void indirect_call_checked(ppu_context* ctx, uint32_t coverage_site)\n{")
    text = replace(text, "ps3_indirect_call_impl(ctx);", "ps3_indirect_call_impl(ctx, coverage_site);", 3)
    start = impl + ", uint32_t coverage_site)\n{"
    wrappers = '''extern "C" void ps3_indirect_call(ppu_context* ctx)
{
    indirect_call_checked(ctx, 0);
}

extern "C" void port_icall_coverage_dispatch(ppu_context* ctx, uint32_t site)
{
    indirect_call_checked(ctx, site);
}

'''
    text = replace(text, start, wrappers + start)
    incoming = "    if (g_icall_target_set) { addr = g_icall_target; g_icall_target_set = 0; }"
    text = replace(text, incoming, incoming + "\n"
                   "    const auto coverage = coverage_site && port_icall_coverage_enabled\n"
                   "        ? port_icall_coverage_begin(coverage_site, addr, ctx->thread_id) : PortIcallAttempt{};")
    resolution = "    if (fn) {\n        /* Recursion-depth guard:"
    text = replace(text, resolution, "    if (fn) {\n"
                   "        if (coverage.site) port_icall_coverage_event(coverage, PortIcallPhase::resolved, addr);\n"
                   "        /* Recursion-depth guard:")
    invocation = "        g_vcall_sp++;\n        fn(ctx);"
    text = replace(text, invocation, "        g_vcall_sp++;\n"
                   "        if (coverage.site) port_icall_coverage_event(coverage, PortIcallPhase::invoked, addr);\n"
                   "        fn(ctx);\n"
                   "        if (coverage.site) port_icall_coverage_event(coverage, PortIcallPhase::returned, addr);")
    text = '#include "port_icall_coverage.h"\n' + text
    return (text.replace("\n", "\r\n") if b"\r\n" in raw else text).encode("latin-1")


def source_hashes(root):
    files = [root / GCM, root / LOADER]
    for group in ("project", "lifted"):
        files.extend(path for path in (root / group).rglob("*") if path.is_file())
    return {path.relative_to(root).as_posix(): sha(path) for path in sorted(files)}


def verify(root):
    manifest = json.loads((root / "coverage-inputs.json").read_text(encoding="utf-8"))
    expected_diffs = {GCM.removeprefix("toolkit/"), LOADER.removeprefix("toolkit/")}
    toolkit = root / "toolkit"
    if git(toolkit, "rev-parse", "HEAD") != BASE_COMMIT or set(git(toolkit, "diff", "HEAD", "--name-only").splitlines()) != expected_diffs:
        raise ValueError("Unexpected toolkit revision or changes")
    if git(toolkit, "ls-files", "--others", "--exclude-standard"):
        raise ValueError("Unexpected untracked toolkit files")
    if source_hashes(root) != manifest["files"]:
        raise ValueError("Prepared coverage source hashes differ")
    require_hash(root / "coverage-sites.tsv", manifest["site_map_sha256"])
    require_hash(root / "coverage-missing.tsv", manifest["missing_sha256"])
    for filename in HOOKS:
        require_hash(HERE / filename, manifest["files"]["lifted/" + filename])
    print(json.dumps({key: value for key, value in manifest.items() if key != "files"}, indent=2))


def stage(base, elf, calls, output):
    if output.exists() or output.is_relative_to(base):
        raise ValueError("Choose a new private output directory")
    require_hash(base / "observer-inputs.json", BASE_SHA)
    expected = json.loads((base / "observer-inputs.json").read_text(encoding="utf-8"))
    for relative, digest in expected.items():
        require_hash(base / relative, digest)
    require_hash(base / LOADER, LOADER_SHA)
    sites = extract_sites(elf, calls)
    changes = {}
    placements = []
    for path in sorted((base / "lifted").glob("ppu_recomp_[0-9]*.cpp")):
        transformed, matches = instrument_lift(path.read_bytes(), sites)
        if matches:
            changes[path.name] = transformed
            placements.extend((site, owner, path.name) for site, owner in matches)
    covered = {site for site, _, _ in placements}
    if not {0x00012588, 0x0068B270} <= covered:
        raise ValueError("Known positive-control sites did not map to the lift")

    output.mkdir(parents=True)
    subprocess.run(["git", "clone", "--no-local", "--no-checkout", "--single-branch",
                    "--config", "core.autocrlf=true", "--config", "core.longpaths=true",
                    str(base / "toolkit"), str(output / "toolkit")], check=True)
    git(output / "toolkit", "checkout", "--detach", BASE_COMMIT)
    for group in ("project", "lifted"):
        shutil.copytree(base / group, output / group)
    shutil.copyfile(base / GCM, output / GCM)
    (output / LOADER).write_bytes(instrument_loader((base / LOADER).read_bytes()))
    main = output / "project/main.cpp"
    source = main.read_bytes()
    newline = b"\r\n" if b"\r\n" in source else b"\n"
    source = replace(source, b'#include "port_split_observer.h"',
                     b'#include "port_split_observer.h"' + newline + b'#include "port_icall_coverage.h"')
    main.write_bytes(replace(source, b"    port_split_observer_init();",
                             b"    port_split_observer_init();" + newline + b"    port_icall_coverage_init();"))
    for name, data in changes.items():
        (output / "lifted" / name).write_bytes(data)
    for name in HOOKS:
        shutil.copyfile(HERE / name, output / "lifted" / name)

    rows = ["site\tghidra_caller\tlift_owner\tunit\n"]
    rows.extend(f"0x{site:08X}\t0x{sites[site][0]:08X}\t0x{owner:08X}\t{unit}\n" for site, owner, unit in sorted(placements))
    (output / "coverage-sites.tsv").write_text("".join(rows), encoding="utf-8", newline="\n")
    missing = sorted(sites.keys() - covered)
    (output / "coverage-missing.tsv").write_text("site\tghidra_caller\n" + "".join(
        f"0x{site:08X}\t0x{sites[site][0]:08X}\n" for site in missing), encoding="utf-8", newline="\n")
    manifest = dict(elf_sha256=ELF_SHA, calls_sha256=CALLS_SHA, base_manifest_sha256=BASE_SHA,
                    prepared_targetless_sites=SITE_COUNT, descriptor_control_site=f"0x{CONTROL_SITE:08X}",
                    instrumented_sites=len(covered), placements=len(placements),
                    uninstrumented_sites=len(missing), translated_units=len(changes),
                    site_map_sha256=sha(output / "coverage-sites.tsv"), missing_sha256=sha(output / "coverage-missing.tsv"),
                    files=source_hashes(output))
    (output / "coverage-inputs.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    verify(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--base", type=Path)
    parser.add_argument("--elf", type=Path)
    parser.add_argument("--calls", type=Path)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if args.verify:
        verify(args.output.resolve())
    elif not args.base or not args.elf or not args.calls:
        parser.error("staging requires --base, --elf and --calls")
    else:
        stage(args.base.resolve(), args.elf, args.calls, args.output.resolve())
