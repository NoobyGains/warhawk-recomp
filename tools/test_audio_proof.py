"""Synthetic controls for the optional captured-audio verifier."""

from contextlib import redirect_stderr
import importlib.util
import io
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from tools import audio_proof


class FormatGateTests(unittest.TestCase):
    def test_raw_frame_geometry_and_explicit_format(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "capture.f32"
            path.write_bytes(b"1234567")
            with self.assertRaisesRegex(audio_proof.AudioProofError, "whole f32le frame"):
                audio_proof.check_capture_format(path, "f32le", 48000, 2, 30)
            path.write_bytes(b"\0" * (48000 * 2 * 4))
            self.assertEqual(audio_proof.check_capture_format(path, "f32le", 48000, 2, 30), 1)
            with self.assertRaisesRegex(audio_proof.AudioProofError, "explicitly set"):
                audio_proof.check_capture_format(path, "s16le", 48000, 2, 30)

    def test_cli_gate_runs_without_optional_dsp_dependencies(self):
        with tempfile.TemporaryDirectory() as temp:
            reference = Path(temp) / "reference.wav"
            capture = Path(temp) / "capture.f32"
            reference.write_bytes(b"RIFF")
            capture.write_bytes(b"\0" * 8)
            error = io.StringIO()
            with redirect_stderr(error):
                status = audio_proof.main([
                    "--reference", str(reference), "--capture", str(capture),
                    "--capture-format", "s16le", "--capture-rate", "48000",
                    "--capture-channels", "2", "--window-start", "0",
                ])
            self.assertEqual(status, 2)
            self.assertIn("f32le", error.getvalue())

    def test_unreadable_input_after_decode_returns_invalid_receipt(self):
        with tempfile.TemporaryDirectory() as temp:
            reference = Path(temp) / "reference.wav"
            capture = Path(temp) / "capture.f32"
            reference.write_bytes(b"RIFF")
            capture.write_bytes(b"\0" * 8)
            error = io.StringIO()
            digests = ["original reference", "original capture", FileNotFoundError("input removed")]
            with (redirect_stderr(error),
                  patch.object(audio_proof, "_decode_with_ffmpeg", return_value=[]),
                  patch.object(audio_proof, "_sha256", side_effect=digests)):
                status = audio_proof.main([
                    "--reference", str(reference), "--capture", str(capture),
                    "--capture-format", "f32le", "--capture-rate", "48000",
                    "--capture-channels", "2", "--window-start", "0",
                ])
            self.assertEqual(status, 2)
            self.assertIn("input removed", error.getvalue())

    def test_reference_manifest_extension_rejected_before_decode(self):
        with tempfile.TemporaryDirectory() as temp:
            reference = Path(temp) / "reference.ffconcat"
            reference.write_text("ffconcat version 1.0\nfile companion.wav\n")
            (Path(temp) / "companion.wav").write_bytes(b"RIFF")
            capture = Path(temp) / "capture.f32"
            capture.write_bytes(b"\0" * 8)
            error = io.StringIO()
            with redirect_stderr(error):
                status = audio_proof.main([
                    "--reference", str(reference), "--capture", str(capture),
                    "--capture-format", "f32le", "--capture-rate", "48000",
                    "--capture-channels", "2", "--window-start", "0",
                    "--window-start", "1", "--window-start", "2",
                ])
            self.assertEqual(status, 2)
            self.assertIn("self-contained", error.getvalue())

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg is optional for default tests")
    def test_manifest_disguised_as_wav_rejected_by_explicit_demuxer(self):
        with tempfile.TemporaryDirectory() as temp:
            reference = Path(temp) / "reference.wav"
            reference.write_text("ffconcat version 1.0\nfile companion.wav\n")
            (Path(temp) / "companion.wav").write_bytes(b"RIFF")
            capture = Path(temp) / "capture.f32"
            capture.write_bytes(b"\0" * 8)
            error = io.StringIO()
            with redirect_stderr(error):
                status = audio_proof.main([
                    "--reference", str(reference), "--capture", str(capture),
                    "--capture-format", "f32le", "--capture-rate", "48000",
                    "--capture-channels", "2", "--window-start", "0",
                    "--window-start", "1", "--window-start", "2",
                ])
            self.assertEqual(status, 2)
            self.assertIn("could not decode", error.getvalue())


@unittest.skipUnless(importlib.util.find_spec("numpy"), "NumPy is optional for default tests")
class CorrelationControls(unittest.TestCase):
    def setUp(self):
        import numpy as np
        self.np = np
        self.rate = 8000

    def test_matching_mix_recovers_offset_and_pacing(self):
        np = self.np
        rng = np.random.default_rng(118)
        reference = rng.standard_normal(self.rate * 16)
        capture = 0.6 * reference[self.rate * 2:self.rate * 12] + 0.15 * rng.standard_normal(self.rate * 10)
        result = audio_proof.analyze(reference, capture, self.rate, [0, 3, 6], window_seconds=1)
        self.assertTrue(result["match"], result)
        self.assertTrue(all(abs(row["source_start_s"] - row["capture_start_s"] - 2) < 0.002
                            for row in result["windows"]))
        self.assertLess(abs(result["drift_ppm"]), 100)

    def test_wrong_track_rejected_by_content(self):
        np = self.np
        reference = np.random.default_rng(12).standard_normal(self.rate * 16)
        capture = np.random.default_rng(13).standard_normal(self.rate * 10)
        result = audio_proof.analyze(reference, capture, self.rate, [0, 3, 6], window_seconds=1)
        self.assertFalse(result["match"])
        self.assertTrue(any("low correlation" in reason for reason in result["failures"]))

    def test_clock_drift_rejected_even_when_content_matches(self):
        np = self.np
        rng = np.random.default_rng(214)
        noise = rng.standard_normal(self.rate * 20)
        reference = np.convolve(noise, np.ones(41) / 41, mode="same")
        seconds = np.arange(self.rate * 10) / self.rate
        capture = np.interp((2 + 1.002 * seconds) * self.rate,
                            np.arange(len(reference)), reference)
        result = audio_proof.analyze(reference, capture, self.rate, [0, 3, 6, 9],
                                     window_seconds=0.5, min_correlation=0.45,
                                     max_drift_ppm=500)
        self.assertFalse(result["match"], result)
        self.assertTrue(all(row["correlation"] > 0.45 for row in result["windows"]), result)
        self.assertIn("timing drift exceeds limit", result["failures"])

    def test_repeated_loop_and_pure_tone_have_ambiguous_source_times(self):
        np = self.np
        loop = np.random.default_rng(26).standard_normal(self.rate)
        for reference in (np.tile(loop, 16),
                          np.sin(2 * np.pi * 440 * np.arange(self.rate * 16) / self.rate)):
            capture = reference[self.rate * 2:self.rate * 9]
            result = audio_proof.analyze(reference, capture, self.rate, [0, 2, 4], window_seconds=1)
            self.assertFalse(result["match"], result)
            self.assertEqual(sum("ambiguous source alignment" in failure
                                 for failure in result["failures"]), 3, result)

    def test_brief_shared_jingles_do_not_identify_different_tracks(self):
        np = self.np
        rng = np.random.default_rng(57)
        reference = rng.standard_normal(self.rate * 12) * 0.22
        capture = rng.standard_normal(self.rate * 7) * 0.22
        for capture_start in (0, 2, 4):
            jingle = rng.standard_normal(self.rate // 10)
            reference[(capture_start + 2) * self.rate:(capture_start + 2) * self.rate + len(jingle)] += jingle
            capture[capture_start * self.rate:capture_start * self.rate + len(jingle)] += jingle
        result = audio_proof.analyze(reference, capture, self.rate, [0, 2, 4], window_seconds=1)
        self.assertFalse(result["match"], result)
        self.assertTrue(all(row["correlation"] > 0.65 for row in result["windows"]), result)
        self.assertTrue(any("brief content dominates" in failure for failure in result["failures"]), result)

    def test_near_silence_and_overlapping_windows_rejected(self):
        np = self.np
        reference = np.random.default_rng(9).standard_normal(self.rate * 10) * 1e-6
        result = audio_proof.analyze(reference, reference[self.rate:self.rate * 7],
                                     self.rate, [0, 2, 4], window_seconds=1)
        self.assertFalse(result["match"], result)
        self.assertTrue(any("silent window" in failure for failure in result["failures"]), result)
        with self.assertRaisesRegex(audio_proof.AudioProofError, "must not overlap"):
            audio_proof.analyze(reference, reference, self.rate, [0, 0.5, 2], window_seconds=1)
        with self.assertRaisesRegex(audio_proof.AudioProofError, "must not overlap"):
            audio_proof.analyze(reference, reference, self.rate, [0, 0.9999, 2], window_seconds=1)
        with self.assertRaisesRegex(audio_proof.AudioProofError, "thresholds are invalid"):
            audio_proof.analyze(reference, reference, self.rate, [0, 2, 4],
                                window_seconds=1, max_drift_ppm=float("nan"))

    def test_numpy_fft_fallback_when_scipy_unavailable(self):
        np = self.np
        reference = np.random.default_rng(41).standard_normal(self.rate * 3)
        segment = reference[1000:1800]
        original_import = __import__

        def import_without_scipy(name, *args, **kwargs):
            if name.startswith("scipy"):
                raise ImportError("simulated absent SciPy")
            return original_import(name, *args, **kwargs)

        with patch("builtins.__import__", side_effect=import_without_scipy):
            offset, correlation, _, _ = audio_proof.match_window(reference, segment)
        self.assertEqual(offset, 1000)
        self.assertAlmostEqual(correlation, 1.0, places=6)


if __name__ == "__main__":
    unittest.main()
