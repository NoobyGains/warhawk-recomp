"""Synthetic safety checks for the public read-only controls extractor."""

from __future__ import annotations

import json
import os
import subprocess
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.game_control import persisted_controls as controls


def synthetic_whpref() -> bytes:
    """Build a synthetic WHPREF with a private marker in an ignored section."""
    data = bytearray(controls.WHPREF_MAGIC)
    private_marker = b"synthetic-user-and-account-marker"
    data += struct.pack("<HH", 0x20, len(private_marker)) + private_marker
    for mode in range(4):
        record = bytearray(controls.CONTROL_RECORD_SIZE)
        record[0] = mode
        record[1:6] = bytes((0, 0, 1, 0, 0))
        struct.pack_into("<fff", record, 6, 0.5, 0.5, 0.5)
        record[18:20] = b"\x00\x00"
        data += struct.pack("<HH", controls.CONTROL_TAG, len(record)) + record
    data += struct.pack("<HH", 0xFFFF, 0xFFFF)
    data.extend(b"\0" * (controls.WHPREF_SIZE - len(data)))
    return bytes(data)


class PersistedControlsTests(unittest.TestCase):
    def test_synthetic_fixture_returns_only_aircraft_control_flags(self) -> None:
        result = controls.extract_control_flags(
            synthetic_whpref(), controls.PINNED_ELF_SHA256
        )
        self.assertEqual(result["status"], "known")
        self.assertEqual(
            result["modes"],
            [
                {
                    "mode": "aircraft_flight",
                    "motion_sensor_enabled": False,
                    "invert_lr": False,
                    "invert_ud": True,
                    "swap_analog_sticks": False,
                    "pro_flight": False,
                },
                {
                    "mode": "aircraft_hover",
                    "motion_sensor_enabled": False,
                    "invert_lr": False,
                    "invert_ud": True,
                    "swap_analog_sticks": False,
                    "r2_ascend": True,
                },
            ],
        )
        output = json.dumps(result)
        self.assertNotIn("synthetic-user-and-account-marker", output)
        self.assertNotIn("aim_sensitivity", output)
        self.assertNotIn("motion_sensor_sensitivity", output)

    def test_unknown_elf_and_malformed_fixture_fail_closed(self) -> None:
        self.assertEqual(
            controls.extract_control_flags(synthetic_whpref(), "0" * 64)["status"],
            "unknown",
        )
        malformed = bytearray(synthetic_whpref())
        malformed[10:12] = b"\xff\xff"
        self.assertEqual(
            controls.extract_control_flags(bytes(malformed), controls.PINNED_ELF_SHA256)["status"],
            "unknown",
        )

    def test_path_api_is_strict_and_never_echoes_paths(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "dev_hdd0" / "home" / "00000001" / "savedata"
            save = root / controls.SAVE_DIRECTORY
            save.mkdir(parents=True)
            (save / "WHPREF").write_bytes(synthetic_whpref())
            with patch.object(controls, "sha256", return_value=controls.PINNED_ELF_SHA256):
                allowed = controls.read_supported_profile(
                    root, Path(temporary) / "synthetic-private-elf-location"
                )
            self.assertEqual(allowed["status"], "known")
            self.assertNotIn(temporary, json.dumps(allowed))
            self.assertNotIn("synthetic-private-elf-location", json.dumps(allowed))

            wrong_layout = Path(temporary) / "savedata-copy"
            wrong_layout.mkdir()
            rejected = controls.inspect_profile(wrong_layout, True)
            self.assertEqual(rejected["status"], "unknown")
            self.assertNotIn(temporary, json.dumps(rejected))

    def test_redirected_title_folder_and_wpref_file_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            real_savedata = root / "real" / "savedata"
            real_save = real_savedata / controls.SAVE_DIRECTORY
            real_save.mkdir(parents=True)
            real_profile = real_save / "WHPREF"
            real_profile.write_bytes(synthetic_whpref())

            redirected_savedata = root / "redirected" / "home" / "00000001" / "savedata"
            redirected_savedata.mkdir(parents=True)
            title_link = redirected_savedata / controls.SAVE_DIRECTORY
            try:
                title_link.symlink_to(real_save, target_is_directory=True)
            except OSError as exc:
                self.skipTest(f"directory symlinks unavailable: {type(exc).__name__}")
            self.assertEqual(
                controls.inspect_profile(redirected_savedata, True)["reason"],
                "unsupported save layout",
            )

            file_root = root / "file-link" / "home" / "00000001" / "savedata"
            file_save = file_root / controls.SAVE_DIRECTORY
            file_save.mkdir(parents=True)
            (file_save / "WHPREF").symlink_to(real_profile)
            self.assertEqual(
                controls.inspect_profile(file_save / "WHPREF", True)["reason"],
                "unsupported save layout",
            )

    @unittest.skipUnless(os.name == "nt" and hasattr(Path, "is_junction"), "junction checks require Windows")
    def test_junctioned_title_folder_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            real_save = root / "real" / controls.SAVE_DIRECTORY
            real_save.mkdir(parents=True)
            (real_save / "WHPREF").write_bytes(synthetic_whpref())
            savedata = root / "junctioned" / "home" / "00000001" / "savedata"
            savedata.mkdir(parents=True)
            junction = savedata / controls.SAVE_DIRECTORY
            environment = os.environ.copy()
            environment["CONTROL_TEST_LINK"] = str(junction)
            environment["CONTROL_TEST_TARGET"] = str(real_save)
            result = subprocess.run(
                [
                    "powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command",
                    "New-Item -ItemType Junction -Path $env:CONTROL_TEST_LINK -Target $env:CONTROL_TEST_TARGET | Out-Null",
                ],
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )
            if result.returncode != 0:
                self.skipTest("junction creation unavailable")
            self.assertTrue(junction.is_junction())
            self.assertEqual(
                controls.inspect_profile(savedata, True)["reason"],
                "unsupported save layout",
            )


if __name__ == "__main__":
    unittest.main()
