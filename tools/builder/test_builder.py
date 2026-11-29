import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import build

sys.path.insert(0, str(build.ROOT / "tools"))
import prepare_host_project
import regenerate_spu


class PublicBuilderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = self.root / "upstream"
        build.git("init", "-q", self.source)
        build.git("-C", self.source, "config", "core.autocrlf", "false")
        template = self.source / "example.txt"
        self.before = b"before\n"
        self.after = b"after\n"
        template.write_bytes(self.before)
        build.git("-C", self.source, "add", "example.txt")
        build.git("-C", self.source, "-c", "user.name=Test", "-c", "user.email=test@example.org",
                  "-c", "commit.gpgSign=false", "commit", "-qm", "fixture")
        self.base = build.git("-C", self.source, "rev-parse", "HEAD")
        template.write_bytes(self.after)
        patch_dir = self.root / "patches"
        patch_dir.mkdir()
        self.patch = patch_dir / "change.patch"
        self.patch.write_bytes(subprocess.check_output(["git", "-C", self.source, "diff", "--no-ext-diff"]))
        build.git("-C", self.source, "add", "example.txt")
        self.tree = build.git("-C", self.source, "write-tree")
        entry = dict(path="patches/change.patch", sha256=build.file_hash(self.patch))
        self.record = dict(toolkit_patches=[entry], project_patch=entry, final_tree=self.tree,
                           project_files={"example.txt": hashlib.sha256(self.after).hexdigest()})
        self.manifest = dict(pinned_commit=self.base, candidates={"test": self.record})
        self.dest = self.root / "destination"

    def replay(self):
        return build.replay(self.root, self.manifest, "test", str(self.source), self.dest)

    def test_pins_tree_and_preserves_base_commit(self):
        self.assertEqual(self.replay(), self.tree)
        self.assertEqual(build.git("-C", self.dest, "rev-parse", "HEAD"), self.base)
        self.assertEqual((self.dest / "example.txt").read_bytes(), self.after)
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.replay()

    def test_tamper_rejected_before_clone(self):
        self.patch.write_bytes(self.patch.read_bytes() + b"changed")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.replay()
        self.assertFalse(self.dest.exists())

    def test_wrong_final_tree_is_not_published(self):
        self.record["final_tree"] = "0" * 40
        with self.assertRaisesRegex(ValueError, "Toolkit tree"):
            self.replay()
        self.assertFalse(self.dest.exists())

    def test_host_patch_preserves_and_checks_all_file_pins(self):
        self.dest.mkdir()
        (self.dest / "example.txt").write_bytes(self.before)
        (self.dest / "unchanged.txt").write_bytes(b"constant")
        manifest = self.root / "host.json"
        original = {p.name: build.file_hash(p) for p in self.dest.iterdir()}
        manifest.write_text(json.dumps(dict(files=original)), encoding="utf-8")
        build.patch_project(self.root, self.record, self.dest, manifest)
        result = json.loads(manifest.read_bytes())
        self.assertEqual(result["files"], {**original, **self.record["project_files"]})
        self.assertEqual(result["project_patch"], self.record["project_patch"])

    def test_public_manifest_covers_each_numbered_patch(self):
        manifest = json.loads(build.MANIFEST.read_bytes())
        record = manifest["candidates"]["candidate4"]
        listed = [build.checked_patch(build.ROOT, entry) for entry in record["toolkit_patches"]]
        self.assertEqual(listed, sorted((build.ROOT / "patches/ps3recomp").glob("*.patch")))
        self.assertEqual([build.checked_patch(build.ROOT, record["project_patch"])],
                         sorted((build.ROOT / "patches/project").glob("*.patch")))

    def test_unchanged_host_drift_is_rejected(self):
        self.dest.mkdir()
        (self.dest / "example.txt").write_bytes(self.before)
        (self.dest / "unchanged.txt").write_bytes(b"changed")
        manifest = self.root / "host.json"
        manifest.write_text(json.dumps(dict(files={"unchanged.txt": "0" * 64})), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "host file set or hashes"):
            build.patch_project(self.root, self.record, self.dest, manifest)

    def test_windows_template_line_endings_are_deterministic(self):
        for original in (b"text\n", b"text\r\n"):
            self.assertEqual(prepare_host_project.transformed("README.md", original), b"text\r\n")

    def test_spu_python_pin_accepts_lf_and_crlf_but_rejects_other_bytes(self):
        script = self.root / "example.py"
        manifest = {"tool_sha256": {script.name: hashlib.sha256(b"x = 1\r\n").hexdigest()}}
        for original in (b"x = 1\n", b"x = 1\r\n"):
            script.write_bytes(original)
            regenerate_spu.verify_toolkit(self.root, manifest)
        script.write_bytes(b"x = 2\n")
        with self.assertRaisesRegex(ValueError, "differs"):
            regenerate_spu.verify_toolkit(self.root, manifest)


if __name__ == "__main__":
    unittest.main()
