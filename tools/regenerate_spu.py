"""Rebuild the Warhawk 01.50 SPU v2 sources from a user-supplied decrypted ELF.

The adjacent manifest contains addresses and expected hashes, never game code.
Generated C, including verified-region bytes, stays in the requested output
directory. Use an empty/new output directory and a matching ps3recomp toolkit.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys


MANIFEST = Path(__file__).with_name("regenerate_spu_manifest.json")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def number(value: str) -> int:
    return int(value, 0)


def set_newlines(path: Path, crlf: bool) -> None:
    # v2 used LF for lifted image pairs and CRLF for registration/metadata.
    # Preserve the published bytes even if this script runs on another OS.
    data = path.read_bytes().replace(b"\r\n", b"\n")
    path.write_bytes(data.replace(b"\n", b"\r\n") if crlf else data)


def verify_elf(path: Path, manifest: dict) -> bytes:
    data = path.read_bytes()
    if digest(data) != manifest["elf_sha256"]:
        raise ValueError("ELF SHA-256 differs from the validated BCES00008 01.50 input")
    if (len(data) < 64 or data[:6] != b"\x7fELF\x02\x02" or
            data[16:20] != b"\x00\x02\x00\x15"):
        raise ValueError("input is not the expected big-endian PPC64 executable ELF")
    for image in manifest["images"]:
        offset, size = number(image["file_offset"]), number(image["bytes"])
        raw = data[offset:offset + size]
        if len(raw) != size or digest(raw) != image["sha256"]:
            raise ValueError(f"{image['image']}: raw SPU image digest mismatch")
    return data


def verify_toolkit(tools: Path, manifest: dict) -> None:
    for name, expected in manifest["tool_sha256"].items():
        path = tools / name
        # These five Python source pins were recorded on a CRLF checkout.
        data = path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        if digest(data) != expected:
            raise ValueError(f"toolkit file differs from the v2 lifter: {path}")


def run_lifter(tools: Path, raw: bytes, image: dict, scratch: Path,
               output: Path, debase_includes) -> None:
    name = image["image"]
    base = number(image["ls_base"])
    ranges = image["functions"]
    if not ranges or any(start < base or end > base + len(raw) or
                         start >= end or (start | end) & 3
                         for start, end in ranges):
        raise ValueError(f"{name}: invalid function bounds")
    if any(a[1] > b[0] for a, b in zip(ranges, ranges[1:])):
        raise ValueError(f"{name}: overlapping function bounds")
    image_bin = scratch / f"{name}.bin"
    bounds = scratch / f"{name}_bounds.json"
    report = scratch / f"{name}_report.json"
    image_bin.write_bytes(raw)
    bounds.write_text(json.dumps([{"start": a, "end": b} for a, b in ranges]),
                      encoding="utf-8")
    target = output / image["lift"]
    command = [sys.executable, "-B", str(tools / "spu_lifter.py"), str(image_bin),
               "--base", hex(base), "--functions", str(bounds), "--symbol-prefix",
               image["lift"] + "_", "-o", str(target), "--report", str(report)]
    log_path = scratch / f"{name}.log"
    with log_path.open("wb") as log:
        result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT,
                                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1",
                                     "PYTHONUTF8": "1", "OMP_NUM_THREADS": "1"})
    if result.returncode:
        tail = "\n".join(log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-12:])
        raise RuntimeError(f"{name}: lifter exited {result.returncode}\n{tail}")
    diagnostics = json.loads(report.read_text(encoding="utf-8"))
    if diagnostics["functions"] != ranges or diagnostics["unsupported"]:
        raise ValueError(f"{name}: lifter boundaries or instruction coverage changed")
    for ext in ("c", "h"):
        source = target / f"spu_recomp.{ext}"
        debase_includes(source)
        set_newlines(source, crlf=False)


def write_registration(output: Path, scratch: Path, elf: bytes,
                       manifest: dict, jobs, fnv1a64) -> None:
    image_by_lift = {image["lift"]: image for image in manifest["images"]}
    code = {}
    for key, base, first_id, prefix in (
        ("jobmods_manifest", 0x4000, 200, "warhawk0150"),
        ("alternate_jobmods_manifest", 0x7000, 226, "warhawk0150_alt"),
    ):
        modules = [dict(module) for module in manifest[key]]
        for index, module in enumerate(modules):
            image = image_by_lift[module["name"]]
            offset = number(image["file_offset"])
            size = number(image["bytes"])
            if module["base"] != base or module["ea"] != offset + 0x10000:
                raise ValueError(f"{module['name']}: registration address/base mismatch")
            if module["entry"] != number(image["entry"]) or ("size" in module and module["size"] != size):
                raise ValueError(f"{module['name']}: registration entry/size mismatch")
            if base == 0x4000:
                # Keep the stock manifest field order so its JSON is reproducible.
                signature = elf[offset:offset + 16].hex()
                module = dict(list(module.items())[:5] + [("sig", signature)] +
                              list(module.items())[5:])
                modules[index] = module
            code[module["name"]] = elf[offset + 0x30:offset + module["code_end"] - base]
            if len(code[module["name"]]) != module["code_end"] - base - 0x30:
                raise ValueError(f"{module['name']}: invalid verified code span")
        manifest_path = output / f"{key}.json"
        manifest_path.write_text(json.dumps(modules, indent=2) + "\n", encoding="utf-8")
        set_newlines(manifest_path, crlf=True)
        jobs.BASE, jobs.JOBMOD_IMAGE_BASE = base, first_id
        destination = output / "jobmods_register.c" if base == 0x4000 else scratch / "alternate.c"
        jobs.emit_register_verified(modules, code, str(destination), prefix)
    registration = output / "jobmods_register.c"
    with registration.open("a", encoding="utf-8") as file:
        file.write("\n" + (scratch / "alternate.c").read_text(encoding="utf-8")
                   .replace("LS 0x4000", "LS 0x7000"))
    set_newlines(registration, crlf=True)

    policy = image_by_lift["wh0150_policy"]
    start, size = number(policy["file_offset"]), number(policy["bytes"])
    fingerprint = fnv1a64(elf[start:start + size])
    workloads = output / "spu_workloads.c"
    workloads.write_text(
        "/* Warhawk 01.50 raw AddWorkload policy registration. */\n"
        '#include "spu_workload.h"\n\n'
        "extern void spu_begin_image(int image_id);\n"
        "extern void wh0150_policy_spu_recomp_register(void);\n"
        "extern void wh0150_policy_spu_func_00000A00(spu_context *);\n\n"
        "void warhawk0150_spu_register_all(void)\n{\n"
        "    spu_begin_image(2);\n"
        "    wh0150_policy_spu_recomp_register();\n"
        f"    spu_workload_register_img(0x{fingerprint:016X}ULL, wh0150_policy_spu_func_00000A00, 2,\n"
        '                              "warhawk0150_policy");\n'
        "    spu_begin_image(0);\n}\n\n"
        "__attribute__((constructor)) static void warhawk0150_spu_register_ctor(void)\n"
        "{\n    warhawk0150_spu_register_all();\n}\n",
        encoding="utf-8")
    set_newlines(workloads, crlf=True)


def verify_output(output: Path, manifest: dict, compare: Path | None) -> None:
    expected = manifest["expected_output_sha256"]
    found = {p.relative_to(output).as_posix(): digest(p.read_bytes())
             for p in output.rglob("*") if p.is_file()}
    if found != expected:
        missing = sorted(expected.keys() - found.keys())
        extra = sorted(found.keys() - expected.keys())
        changed = sorted(k for k in expected.keys() & found.keys() if found[k] != expected[k])
        raise ValueError(f"generated package differs: missing={missing}, extra={extra}, changed={changed}")
    if compare:
        existing = {p.relative_to(compare).as_posix(): digest(p.read_bytes())
                    for p in compare.rglob("*") if p.is_file()}
        if found != existing:
            raise ValueError("generated package differs from --compare tree")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--elf", type=Path, required=True, help="validated decrypted 01.50 EBOOT ELF")
    parser.add_argument("--toolkit", type=Path, required=True, help="ps3recomp checkout root")
    parser.add_argument("--out", type=Path, required=True, help="new output directory")
    parser.add_argument("--compare", type=Path, help="optional existing 64-file SPU tree")
    args = parser.parse_args()
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    if manifest.get("format") != 1 or len(manifest["images"]) != 30:
        raise ValueError("unsupported SPU regeneration manifest")
    output = args.out.resolve()
    if output.is_relative_to(MANIFEST.parent.parent.resolve()):
        raise ValueError("--out must be outside the source checkout")
    if output.exists() and any(output.iterdir()):
        raise ValueError("--out must be a new or empty directory")
    elf = verify_elf(args.elf.resolve(), manifest)
    tools = (args.toolkit.resolve() / "tools")
    verify_toolkit(tools, manifest)
    if args.compare and not args.compare.is_dir():
        raise ValueError("--compare must be an existing directory")
    sys.path.insert(0, str(tools))
    import lift_jobmods as jobs
    from build_spu_workloads import debase_includes, fnv1a64

    output.mkdir(parents=True, exist_ok=True)
    scratch = output / ".regeneration-work"
    scratch.mkdir()
    try:
        for image in manifest["images"]:
            start, size = number(image["file_offset"]), number(image["bytes"])
            run_lifter(tools, elf[start:start + size], image, scratch, output,
                       debase_includes)
            print(f"Lifted {image['image']} ({len(image['functions'])} functions)", flush=True)
        write_registration(output, scratch, elf, manifest, jobs, fnv1a64)
    finally:
        # The scratch directory is a fixed child of the resolved output root.
        if scratch.resolve().parent != output:
            raise RuntimeError("scratch path escaped output directory")
        shutil.rmtree(scratch)
    verify_output(output, manifest, args.compare.resolve() if args.compare else None)
    print(f"Verified {len(manifest['expected_output_sha256'])} generated files in {output}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, RuntimeError) as error:
        print(f"SPU regeneration failed: {error}", file=sys.stderr)
        raise SystemExit(1)
