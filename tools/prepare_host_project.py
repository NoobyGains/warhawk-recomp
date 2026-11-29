#!/usr/bin/env python3
"""Prepare a fresh Warhawk host project from a toolkit project template.

The expected hashes pin the normalized project source used by the accepted
local build. An optional reference directory provides an additional exact
byte-for-byte comparison.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path


PROFILER_BLOCK = (
    b"    /* Warhawk first-lift: the toolkit's guest-PC sampling profiler\n"
    b"     * (runtime/ppu/ppu_loader.cpp), started from this thread so that\n"
    b"     * PS3_SAMPLE_MAIN=1 samples the main guest thread. Does nothing unless\n"
    b"     * PS3_SAMPLE=<ms> is set. boot_main.cpp starts it the same way. */\n"
    b"    { extern void ps3_sampler_start(void); ps3_sampler_start(); }\n"
    b"\n"
)
MAIN_ANCHOR = b"    int rc = run_guest(entry, STACK_TOP);"
EXPECTED_SHA256 = {
    "CMakeLists.txt": "76d523b090c54bc2dfc20e2b187b08a541f43a2f58400b340070a69e4ad27963",
    "README.md": "826e35925958e0bfc7a99ce87a1bd212939f51dd2b8c8cc4205a0b5b50e1911d",
    "cmake/PortExtensions.cmake": "12f7e896a526da4dffe450113a465390bb15c594b416ff48216b291115a6442c",
    "config.toml": "b8b13b95006e3138cae5cc5f770c5846087c5c4ce4b781819ce5ca8882dc956b",
    "guest_arena.h": "81fedff6412eb615ade500c9f60f63a3ecbaa7330980124582e018e79ab36bd5",
    "main.cpp": "ae7582aba162d51d801e59b80e58e45a14cb9fd4330e111b2cc47f432675b05a",
    "port_extension.cpp": "ef0d28713a569632e2e94bb4a1159fd330ee6c0299707ea6ead9287159174dfe",
    "port_extension.h": "a27a43a7786dc1a8e8f6067e45b6c62923c1a1f6aab52a0d2aec2005cb209f9c",
    "stubs.cpp": "dd76b2f6aa9c1f2a07f6856723392efb48d3b6021670a9accdbce8daf1482b36",
    "tests/test_port_extension.cpp": "9d0cd101b4fac1fe8e28f5e31846fc6d1512581711916784e1c2e466d4c61883",
}


def files_in(root: Path) -> dict[str, Path]:
    files: dict[str, Path] = {}
    for path in root.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"symlink in source tree: {path}")
        if path.is_file():
            files[path.relative_to(root).as_posix()] = path
    return files


def transformed(relative: str, data: bytes) -> bytes:
    # The accepted Windows host hashes pin CRLF for all ten text templates.
    data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    if relative == "CMakeLists.txt":
        before, after = b"project(MyGameRecomp", b"project(WarhawkRecomp"
        if data.count(before) != 1 or after in data:
            raise ValueError("unexpected CMakeLists.txt project declaration")
        return data.replace(before, after, 1)
    if relative == "main.cpp":
        if data.count(MAIN_ANCHOR) != 1 or b"ps3_sampler_start" in data:
            raise ValueError("unexpected main.cpp guest entry anchor or profiler")
        block = PROFILER_BLOCK.replace(b"\n", b"\r\n")
        return data.replace(MAIN_ANCHOR, block + MAIN_ANCHOR, 1)
    return data


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def validate_and_plan(template: Path, reference: Path | None) -> dict[str, bytes]:
    source = files_in(template)
    if source.keys() != EXPECTED_SHA256.keys():
        raise ValueError(
            f"file list differs: template-only={sorted(source.keys() - EXPECTED_SHA256.keys())}; "
            f"expected-only={sorted(EXPECTED_SHA256.keys() - source.keys())}"
        )
    if not {"CMakeLists.txt", "main.cpp"} <= source.keys():
        raise ValueError("template lacks required CMakeLists.txt or main.cpp")
    planned = {name: transformed(name, path.read_bytes()) for name, path in source.items()}
    differences = [name for name, data in planned.items() if sha256(data) != EXPECTED_SHA256[name]]
    if differences:
        raise ValueError(f"prepared source differs from pinned hashes: {', '.join(sorted(differences))}")
    if reference is not None:
        expected = files_in(reference)
        if expected.keys() != source.keys():
            raise ValueError("reference file list differs from template")
        differences = [name for name, data in planned.items() if data != expected[name].read_bytes()]
        if differences:
            raise ValueError(f"prepared source differs from reference: {', '.join(sorted(differences))}")
    return planned


def is_within(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


def prepare(template: Path, reference: Path | None, output: Path, manifest: Path | None) -> dict:
    template, output = template.resolve(), output.resolve()
    reference = reference.resolve() if reference is not None else None
    if not template.is_dir() or (reference is not None and not reference.is_dir()):
        raise ValueError("template and optional reference must be existing directories")
    if template == reference:
        raise ValueError("template and reference must be distinct directories")
    if output.exists():
        raise ValueError(f"output already exists: {output}")
    source_roots = [template] + ([reference] if reference is not None else [])
    if any(is_within(output, root) or is_within(root, output) for root in source_roots):
        raise ValueError("output must be separate from template and reference")
    if manifest is not None:
        manifest = manifest.resolve()
        if manifest.exists() or any(is_within(manifest, root) for root in [output] + source_roots):
            raise ValueError("manifest must be a new file outside output and source trees")
    planned = validate_and_plan(template, reference)
    shutil.copytree(template, output)
    for name, data in planned.items():
        (output / name).write_bytes(data)
    actual = files_in(output)
    if actual.keys() != planned.keys() or any(actual[name].read_bytes() != data for name, data in planned.items()):
        raise RuntimeError("output verification failed after copy")
    report = {
        "schema_version": 1,
        "output": str(output),
        "files": {name: sha256(data) for name, data in sorted(planned.items())},
        "transforms": ["CMakeLists.txt: MyGameRecomp to WarhawkRecomp", "main.cpp: guest profiler before run_guest"],
        "verified_pinned_sha256": True,
        "verified_against_reference": reference is not None,
    }
    if reference is not None:
        report["reference"] = str(reference)
    if manifest is not None:
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--template", type=Path, required=True, help="clean toolkit templates/project")
    parser.add_argument("--reference", type=Path, help="optional exact accepted host project source")
    parser.add_argument("--output", type=Path, required=True, help="new host project directory")
    parser.add_argument("--manifest", type=Path, help="optional JSON report outside the output")
    args = parser.parse_args()
    try:
        report = prepare(args.template, args.reference, args.output, args.manifest)
    except (OSError, ValueError, RuntimeError) as error:
        print(f"prepare_host_project: {error}", file=sys.stderr)
        return 1
    check = "pinned hashes and reference match" if args.reference else "pinned hashes match"
    print(f"Prepared {report['output']} ({len(report['files'])} files; {check})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
