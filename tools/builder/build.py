"""Replay the public candidate's pinned toolkit and host project patches."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]
MANIFEST = Path(__file__).with_name("manifest.json")


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def checked_patch(root, entry):
    path = (root / entry["path"]).resolve()
    if not path.is_relative_to((root / "patches").resolve()) or path.suffix != ".patch":
        raise ValueError(f"Expected a patch under patches/: {path}")
    if file_hash(path) != entry["sha256"]:
        raise ValueError(f"Patch SHA-256 differs: {path.name}")
    return path


def git(*args, env=None):
    return subprocess.run(["git", *map(str, args)], check=True, stdout=subprocess.PIPE,
                          text=True, env=env).stdout.strip()


def replay(root, manifest, candidate, source, destination):
    record = manifest["candidates"][candidate]
    patches = [checked_patch(root, patch) for patch in record["toolkit_patches"]]
    checked_patch(root, record["project_patch"])
    if destination.exists():
        raise ValueError(f"Toolkit destination already exists: {destination}")
    with tempfile.TemporaryDirectory(dir=destination.parent) as scratch:
        kit = Path(scratch) / "toolkit"
        git("clone", "--quiet", "--no-hardlinks", "--no-checkout", "--", source, kit)
        git("-C", kit, "config", "core.autocrlf", "false")
        git("-C", kit, "-c", "advice.detachedHead=false", "checkout", "--quiet", manifest["pinned_commit"])
        for path in patches:
            git("-C", kit, "apply", "--index", "--whitespace=nowarn", path)
        tree = git("-C", kit, "write-tree")
        if tree != record["final_tree"]:
            raise ValueError(f"Toolkit tree {tree} differs from {record['final_tree']}")
        kit.rename(destination)
    return tree


def patch_project(root, record, host, host_manifest):
    patch = checked_patch(root, record["project_patch"])
    report = json.loads(host_manifest.read_bytes())
    expected = dict(report["files"])
    expected.update(record["project_files"])
    # Ignore any enclosing repository when the owner puts their build inside another checkout.
    env = dict(os.environ, GIT_CEILING_DIRECTORIES=str(host.resolve().parent))
    git("-c", "core.autocrlf=false", "-C", host, "apply", "--whitespace=nowarn", patch, env=env)
    actual = {p.relative_to(host).as_posix(): file_hash(p) for p in host.rglob("*") if p.is_file()}
    if expected != actual:
        raise ValueError("Patched host file set or hashes differ from the source manifest")
    report.update(files=actual, project_patch=record["project_patch"])
    host_manifest.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", required=True)
    sub = parser.add_subparsers(dest="step", required=True)
    toolkit = sub.add_parser("toolkit")
    toolkit.add_argument("--source")
    toolkit.add_argument("--destination", required=True, type=Path)
    project = sub.add_parser("project")
    project.add_argument("--host", required=True, type=Path)
    project.add_argument("--host-manifest", required=True, type=Path)
    args = parser.parse_args()
    manifest = json.loads(MANIFEST.read_bytes())
    if args.candidate not in manifest["candidates"]:
        parser.error(f"Unknown public candidate: {args.candidate}")
    if args.step == "toolkit":
        tree = replay(ROOT, manifest, args.candidate, args.source or manifest["toolkit_url"], args.destination)
        print(f"Verified toolkit tree {tree}")
    else:
        patch_project(ROOT, manifest["candidates"][args.candidate], args.host, args.host_manifest)
        print("Verified patched host project")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(error, file=sys.stderr)
        sys.exit(1)
