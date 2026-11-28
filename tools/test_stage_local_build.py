import hashlib
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import stage_local_build as staging


class LocalPackageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for name in ("bin", "disc/PS3_GAME", "hdd/game/BCES00008", "flash/data/font", "hdd/home"):
            (self.root / name).mkdir(parents=True)
        for name in ("bin/game.exe", "input.elf", "disc/PS3_DISC.SFB", "hdd/home/private"):
            (self.root / name).write_bytes(b"fixture")
        for name in staging.DLLS:
            (self.root / "bin" / name).write_bytes(b"fixture")
        self.inputs = [self.root / name for name in ("bin/game.exe", "input.elf", "disc", "hdd", "flash")]
        self.final = self.root / "output"

    @patch.object(staging, "ELF_SHA256", hashlib.sha256(b"fixture").hexdigest())
    def test_private_save_exclusion_and_failed_stage(self):
        failure = subprocess.CalledProcessError(2, "preflight")
        with patch.object(staging.subprocess, "run", side_effect=failure):
            with self.assertRaises(subprocess.CalledProcessError):
                staging.stage(*self.inputs, self.final)
        self.assertFalse(self.final.exists())
        self.assertFalse(list(self.root.glob(".warhawk-stage-*")))
        with patch.object(staging.subprocess, "run") as preflight:
            staging.stage(*self.inputs, self.final)
        self.assertEqual(preflight.call_count, 1)
        self.assertTrue((self.final / "inputs/EBOOT-0150.elf").is_file())
        self.assertFalse((self.final / "vfs/dev_hdd0/home").exists())
        with self.assertRaises(FileExistsError):
            staging.stage(*self.inputs, self.final)

    def test_reject_wrong_input_before_creating_output(self):
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            staging.stage(*self.inputs, self.final)
        self.assertFalse(self.final.exists())
        with self.assertRaisesRegex(ValueError, "inside copied data"):
            staging.stage(*self.inputs, self.root / "disc/PS3_GAME/new")
