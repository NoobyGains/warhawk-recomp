"""Exercise the PowerShell launcher's process boundary without opening the game."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(os.name == "nt" and shutil.which("pwsh"), "requires Windows PowerShell 7")
class LauncherTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "package with spaces"
        self.root.mkdir()
        launcher = self.root / "launcher"
        launcher.mkdir()
        self.script = launcher / "play.ps1"
        shutil.copyfile(Path(__file__).resolve().parents[1] / "launcher/play.ps1", self.script)
        tools = self.root / "tools"
        tools.mkdir()
        self.preflight = tools / "preflight.ps1"
        self.preflight.write_text("exit 0\n")
        self.probe = self.root / "child probe.py"
        self.probe.write_text(
            "import json, os, pathlib\n"
            "p = pathlib.Path('probe.json')\n"
            "keys = ['PS3_NET_ONLINE', 'PS3_NET_LOOPBACK', 'PS3_VFS_ROOT', 'PAD_FILE_2',\n"
            "    'PORT_FOV', 'PORT_FOV_SCALE', 'PORT_FPS_LIMIT', 'PORT_FPS_LOG',\n"
            "    'PS3RECOMP_GCM_FLIP_PACING', 'PS3RECOMP_GCM_FLIP_PACING_TEST']\n"
            "p.write_text(json.dumps({k:os.environ.get(k) for k in keys}))\n"
            "raise SystemExit(23)\n"
        )

    def make_option_probe(self, marker_bytes):
        exe = self.root / "option probe.exe"
        python = Path(sys.base_prefix)
        shutil.copyfile(python / "python.exe", exe)
        for dll in python.glob("*.dll"):
            shutil.copyfile(dll, self.root / dll.name)
        with exe.open("ab") as stream:
            # Exercise a marker that straddles a binary reader block boundary.
            stream.write(bytes((65532 - stream.tell()) % 65536))
            stream.write(marker_bytes)
        return exe

    def invoke(self, *args, exe=sys.executable):
        env = dict(os.environ, PS3_NET_ONLINE="1", PAD_FILE_2="inherited", PORT_FOV="110",
                   PORT_FOV_SCALE="2", PORT_FPS_LIMIT="uncapped", PORT_FPS_LOG="1",
                   PYTHONHOME=sys.base_prefix)
        pacing_key = "pS3rEcOmP_GcM_fLiP_PaCiNg"
        for key in list(env):
            if key.casefold() == pacing_key.casefold():
                del env[key]
        env[pacing_key] = "adaptive"
        env["PS3RECOMP_GCM_FLIP_PACING_TEST"] = "unrelated"
        return subprocess.run(
            ["pwsh", "-NoProfile", "-File", str(self.script), "-PackageRoot", str(self.root),
             "-ExePath", str(exe), "-ElfPath", self.probe.name, *args],
            cwd=self.root.parent, env=env, capture_output=True, text=True, timeout=20
        )

    def test_runtime_environment_and_child_exit(self):
        run = self.invoke()
        self.assertEqual(run.returncode, 23, run.stderr)
        data = json.loads((self.root / "vfs/cwd/probe.json").read_text())
        for key in ("PS3_NET_ONLINE", "PAD_FILE_2", "PORT_FOV", "PORT_FOV_SCALE",
                    "PORT_FPS_LIMIT", "PORT_FPS_LOG", "PS3RECOMP_GCM_FLIP_PACING"):
            self.assertIsNone(data[key], key)
        self.assertEqual(data["PS3_NET_LOOPBACK"], "1")
        self.assertEqual(data["PS3RECOMP_GCM_FLIP_PACING_TEST"], "unrelated")
        self.assertEqual(Path(data["PS3_VFS_ROOT"]), self.root / "vfs/bdvd")

    def test_pc_options_reach_child_and_exact_30_uses_the_host_limiter(self):
        exe = self.make_option_probe(b"\0PORT_FOV\0\0PORT_FPS_LIMIT\0")
        for cap, expected in (("30", "true30"), ("59.94", "59.94"), ("Refresh", "refresh")):
            with self.subTest(frame_cap=cap):
                run = self.invoke("-FieldOfView", "100.5", "-FrameCap", cap, exe=exe)
                self.assertEqual(run.returncode, 23, run.stderr)
                data = json.loads((self.root / "vfs/cwd/probe.json").read_text())
                self.assertEqual(data["PORT_FOV"], "100.5")
                self.assertEqual(data["PORT_FPS_LIMIT"], expected)
                self.assertIsNone(data["PORT_FOV_SCALE"])
                self.assertIsNone(data["PORT_FPS_LOG"])
                self.assertIsNone(data["PS3RECOMP_GCM_FLIP_PACING"])

    def test_invalid_or_unsupported_pc_options_fail_before_save_creation(self):
        exe = self.make_option_probe(b"\0NOT_PORT_FOV\0\0PORT_FOV_SCALE\0\0PORT_FPS_LIMIT\0")
        run = self.invoke("-FieldOfView", "100", "-FrameCap", "60", exe=exe)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("(PORT_FOV)", run.stderr)
        run = self.invoke("-FieldOfView", "130")
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("FieldOfView", run.stderr)
        for cap in ("NaN", "Infinity", "14", "1001", "junk"):
            with self.subTest(frame_cap=cap):
                run = self.invoke("-FrameCap", cap)
                self.assertNotEqual(run.returncode, 0)
                self.assertIn("FrameCap must be", run.stderr)
        self.assertFalse((self.root / "vfs").exists())

    def test_check_only_validates_opt_in_capabilities_without_launching(self):
        exe = self.make_option_probe(b"\0PORT_FOV\0\0PORT_FPS_LIMIT\0")
        run = self.invoke("-CheckOnly", "-FieldOfView", "100", "-FrameCap", "uncapped", exe=exe)
        self.assertEqual(run.returncode, 0, run.stderr)
        run = self.invoke("-CheckOnly", "-FrameCap", "60")
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("(PORT_FPS_LIMIT)", run.stderr)
        self.assertFalse((self.root / "vfs").exists())

    def test_check_only_and_preflight_failure_leave_save_directory_untouched(self):
        self.assertEqual(self.invoke("-CheckOnly").returncode, 0)
        self.preflight.write_text("exit 2\n")
        self.assertEqual(self.invoke().returncode, 2)
        self.assertFalse((self.root / "vfs").exists())

    def test_link_transitions_and_is_removed_after_exit(self):
        self.probe.write_text(
            "import os, pathlib, time\n"
            "link = pathlib.Path(os.environ['PS3_NET_LOOPBACK_LINK'])\n"
            "assert not link.exists()\n"
            "for _ in range(60):\n"
            "    if link.is_file(): break\n"
            "    time.sleep(0.1)\n"
            "assert link.read_text() == 'up'\n"
        )
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(list((self.root / "vfs/cwd").glob("netlink-*.up")))

    def test_external_development_hold(self):
        hold = self.root / "test.hold"
        hold.touch()
        self.assertNotEqual(self.invoke("-HoldFile", str(hold)).returncode, 0)
        self.assertFalse((self.root / "vfs").exists())
