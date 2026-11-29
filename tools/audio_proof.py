"""Compare an owner-provided reference track with a captured raw PCM mix.

This checks reference content and pacing in a capture. It does not prove that
speakers played the capture, or that every sound in a game's mix is correct.
"""

import argparse
import hashlib
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys


class AudioProofError(ValueError):
    """Invalid input or unavailable optional tooling."""


REFERENCE_DEMUXERS = {".wav": "wav", ".flac": "flac", ".mp3": "mp3"}


def _numpy():
    try:
        import numpy as np
    except ImportError as exc:
        raise AudioProofError("NumPy is required for audio matching: install numpy") from exc
    return np


def _sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def check_capture_format(path, sample_format, sample_rate, channels, max_seconds):
    """Require explicit geometry for raw PCM, which has no header or timestamps."""
    if sample_format != "f32le":
        raise AudioProofError("capture format must be explicitly set to f32le")
    if not 8000 <= sample_rate <= 192000:
        raise AudioProofError("capture rate must be between 8000 and 192000 Hz")
    if not 1 <= channels <= 8:
        raise AudioProofError("capture channels must be between 1 and 8")
    if not math.isfinite(max_seconds) or max_seconds <= 0:
        raise AudioProofError("max seconds must be positive")
    if not path.is_file():
        raise AudioProofError("capture file does not exist")
    frame_bytes = 4 * channels
    length = path.stat().st_size
    if length == 0 or length % frame_bytes:
        raise AudioProofError("capture byte length is empty or not a whole f32le frame")
    seconds = length / frame_bytes / sample_rate
    if seconds > max_seconds:
        raise AudioProofError(f"capture duration {seconds:.1f}s exceeds {max_seconds:.1f}s limit")
    return seconds


def _decode_with_ffmpeg(path, analysis_rate, ffmpeg, *, input_format=None,
                        raw_rate=None, raw_channels=None):
    if (input_format is None) == (raw_rate is None):
        raise AudioProofError("specify exactly one approved reference demuxer or raw capture format")
    if input_format is not None and input_format not in REFERENCE_DEMUXERS.values():
        raise AudioProofError("unsupported reference demuxer")
    if raw_rate is not None and raw_channels is None:
        raise AudioProofError("raw capture channels are required")
    if not shutil.which(ffmpeg):
        raise AudioProofError(f"FFmpeg executable not found: {ffmpeg}")
    command = [ffmpeg, "-nostdin", "-v", "error", "-protocol_whitelist", "file"]
    if raw_rate is not None:
        command += ["-f", "f32le", "-ar", str(raw_rate), "-ac", str(raw_channels)]
    elif input_format is not None:
        command += ["-f", input_format]
    command += ["-i", str(path.resolve()), "-map", "0:a:0", "-ac", "1", "-ar", str(analysis_rate),
                "-f", "f32le", "-acodec", "pcm_f32le", "pipe:1"]
    try:
        process = subprocess.run(command, capture_output=True, timeout=120, check=False)
    except subprocess.TimeoutExpired as exc:
        raise AudioProofError("FFmpeg decode exceeded 120 seconds") from exc
    if process.returncode:
        reason = process.stderr.decode("utf-8", errors="replace").strip().splitlines()
        raise AudioProofError("FFmpeg could not decode audio: " + (reason[-1][:240] if reason else "unknown error"))
    if not process.stdout or len(process.stdout) % 4:
        raise AudioProofError("FFmpeg produced no complete mono f32le samples")
    np = _numpy()
    data = np.frombuffer(process.stdout, dtype="<f4").astype(np.float64)
    if not np.all(np.isfinite(data)):
        raise AudioProofError("decoded audio contains non-finite PCM values")
    return data


def _valid_correlation(reference, segment, np):
    """FFT cross-correlation, with SciPy acceleration when installed."""
    try:
        from scipy.signal import correlate
    except ImportError:
        length = len(reference) + len(segment) - 1
        fft_length = 1 << (length - 1).bit_length()
        return np.fft.irfft(np.fft.rfft(reference, fft_length) *
                            np.conj(np.fft.rfft(segment, fft_length)), fft_length)[:len(reference) - len(segment) + 1]
    return correlate(reference, segment, mode="valid", method="fft")


def match_window(reference, segment):
    """Return best offset, score, signed score, and distinct runner-up score."""
    np = _numpy()
    if len(reference) < len(segment) or len(segment) < 2:
        raise AudioProofError("reference must be at least as long as each analysis window")
    reference = np.asarray(reference, dtype=np.float64)
    segment = np.asarray(segment, dtype=np.float64)
    if not np.all(np.isfinite(reference)) or not np.all(np.isfinite(segment)):
        raise AudioProofError("analysis input contains non-finite PCM values")
    segment = segment - segment.mean()
    segment_energy = float(np.dot(segment, segment))
    if segment_energy <= 1e-16:
        return 0, 0.0, 0.0, 0.0
    raw = _valid_correlation(reference, segment, np)
    cumulative = np.cumsum(np.r_[0.0, reference])
    energy = np.cumsum(np.r_[0.0, reference * reference])
    count = len(segment)
    sums = cumulative[count:] - cumulative[:-count]
    local_energy = energy[count:] - energy[:-count] - sums * sums / count
    denom = np.sqrt(np.maximum(local_energy, 0.0) * segment_energy)
    scores = np.divide(raw, denom, out=np.zeros_like(raw), where=denom > 1e-12)
    index = int(np.argmax(np.abs(scores)))
    signed = float(np.clip(scores[index], -1.0, 1.0))
    # Nearby lags describe the same alignment. A second distant peak means a
    # repeating loop or tone cannot identify which source time was captured.
    exclusion = max(1, round(len(segment) * 0.04))
    scores[max(0, index - exclusion):min(len(scores), index + exclusion + 1)] = 0
    runner_up = float(np.clip(np.max(np.abs(scores)), 0.0, 1.0)) if len(scores) else 0.0
    return index, abs(signed), signed, runner_up


def _energy_concentration(segment, rate, np):
    """Fraction of window energy held by its loudest 20% of 50 ms frames."""
    frame = max(1, round(rate * 0.05))
    energies = [float(np.dot(segment[i:i + frame], segment[i:i + frame]))
                for i in range(0, len(segment), frame)]
    count = max(1, math.ceil(len(energies) * 0.2))
    total = sum(energies)
    return sum(sorted(energies, reverse=True)[:count]) / total if total > 0 else 1.0


def analyze(reference, capture, rate, starts, *, window_seconds=6.0,
            min_correlation=0.65, max_drift_ppm=1500.0,
            max_residual_ms=100.0, min_rms=1e-4):
    """Match three or more windows and check consistent pacing.

    Offsets are source-track seconds corresponding to each capture window.
    A slope of one means no measurable speed drift. Long repeated passages
    can still create ambiguous offsets; inspect the returned windows.
    """
    np = _numpy()
    if rate < 8000 or len(starts) < 3:
        raise AudioProofError("analysis needs a rate >=8000 Hz and at least three window starts")
    if not all(math.isfinite(x) and x >= 0 for x in starts) or sorted(set(starts)) != list(starts):
        raise AudioProofError("window starts must be unique, increasing, finite, non-negative seconds")
    if (not all(math.isfinite(x) for x in (window_seconds, min_correlation,
                                           max_drift_ppm, max_residual_ms, min_rms))
            or not window_seconds > 0 or not 0 <= min_correlation <= 1
            or max_drift_ppm < 0 or max_residual_ms < 0 or min_rms < 0):
        raise AudioProofError("window length and thresholds are invalid")
    reference = np.asarray(reference, dtype=np.float64)
    capture = np.asarray(capture, dtype=np.float64)
    if not np.all(np.isfinite(reference)) or not np.all(np.isfinite(capture)):
        raise AudioProofError("analysis input contains non-finite PCM values")
    n = round(window_seconds * rate)
    if n < 2 or len(reference) < n:
        raise AudioProofError("window is shorter than two samples or longer than reference")
    if any(round(b * rate) - round(a * rate) < n for a, b in zip(starts, starts[1:])):
        raise AudioProofError("analysis windows must not overlap")
    rows = []
    failures = []
    for start in starts:
        first = round(start * rate)
        segment = capture[first:first + n]
        if len(segment) != n:
            raise AudioProofError(f"capture window at {start}s exceeds capture duration")
        rms = float(np.sqrt(np.mean(segment * segment)))
        index, score, signed, runner_up = match_window(reference, segment)
        concentration = _energy_concentration(segment, rate, np)
        source_concentration = _energy_concentration(reference[index:index + n], rate, np)
        if rms < min_rms:
            failures.append(f"silent window at {start:g}s")
        if score < min_correlation:
            failures.append(f"low correlation at {start:g}s")
        if runner_up >= max(min_correlation, score - 0.05):
            failures.append(f"ambiguous source alignment at {start:g}s")
        if max(concentration, source_concentration) > 0.60:
            failures.append(f"brief content dominates window at {start:g}s")
        rows.append({"capture_start_s": start, "source_start_s": index / rate,
                     "correlation": score, "signed_correlation": signed,
                     "runner_up_correlation": runner_up,
                     "top_20pct_capture_energy_fraction": concentration,
                     "top_20pct_source_energy_fraction": source_concentration,
                     "rms": rms})
    times = np.asarray([r["capture_start_s"] for r in rows], dtype=np.float64)
    offsets = np.asarray([r["source_start_s"] for r in rows], dtype=np.float64)
    slope, intercept = np.polyfit(times, offsets, 1)
    drift_ppm = float((slope - 1.0) * 1e6)
    residual_ms = float(np.max(np.abs(offsets - (slope * times + intercept))) * 1000)
    if abs(drift_ppm) > max_drift_ppm:
        failures.append("timing drift exceeds limit")
    if residual_ms > max_residual_ms:
        failures.append("window timing residual exceeds limit")
    return {"match": not failures, "scope": "reference content in captured PCM only",
            "analysis_rate_hz": rate, "window_seconds": window_seconds,
            "thresholds": {"min_correlation": min_correlation,
                           "max_drift_ppm": max_drift_ppm,
                           "max_residual_ms": max_residual_ms, "min_rms": min_rms},
            "drift_ppm": drift_ppm, "max_residual_ms": residual_ms,
            "source_offset_intercept_s": float(intercept), "windows": rows,
            "failures": failures}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, required=True, help="FFmpeg-decodable reference track")
    parser.add_argument("--capture", type=Path, required=True, help="raw captured PCM mix")
    parser.add_argument("--capture-format", required=True, help="required raw format: f32le")
    parser.add_argument("--capture-rate", type=int, required=True, help="raw capture sample rate, Hz")
    parser.add_argument("--capture-channels", type=int, required=True, help="raw capture channel count")
    parser.add_argument("--window-start", action="append", type=float, required=True,
                        help="capture-window start in seconds; provide at least three in increasing order")
    parser.add_argument("--window-seconds", type=float, default=6.0)
    parser.add_argument("--analysis-rate", type=int, default=8000)
    parser.add_argument("--min-correlation", type=float, default=0.65)
    parser.add_argument("--max-drift-ppm", type=float, default=1500.0)
    parser.add_argument("--max-residual-ms", type=float, default=100.0)
    parser.add_argument("--min-rms", type=float, default=1e-4)
    parser.add_argument("--max-capture-seconds", type=float, default=900.0)
    parser.add_argument("--ffmpeg", default="ffmpeg", help="FFmpeg executable or full path")
    args = parser.parse_args(argv)
    try:
        reference_path = args.reference.resolve(strict=False)
        capture_path = args.capture.resolve(strict=False)
        if not reference_path.is_file():
            raise AudioProofError("reference file does not exist")
        reference_format = REFERENCE_DEMUXERS.get(reference_path.suffix.lower())
        if reference_format is None:
            raise AudioProofError("reference must be a self-contained .wav, .flac or .mp3 file")
        if not 8000 <= args.analysis_rate <= 48000:
            raise AudioProofError("analysis rate must be between 8000 and 48000 Hz")
        seconds = check_capture_format(capture_path, args.capture_format,
                                       args.capture_rate, args.capture_channels,
                                       args.max_capture_seconds)
        reference_hash = _sha256(reference_path)
        capture_hash = _sha256(capture_path)
        reference = _decode_with_ffmpeg(reference_path, args.analysis_rate, args.ffmpeg,
                                        input_format=reference_format)
        capture = _decode_with_ffmpeg(capture_path, args.analysis_rate, args.ffmpeg,
                                     raw_rate=args.capture_rate, raw_channels=args.capture_channels)
        if _sha256(reference_path) != reference_hash or _sha256(capture_path) != capture_hash:
            raise AudioProofError("audio input changed during decoding")
        result = analyze(reference, capture, args.analysis_rate, args.window_start,
                         window_seconds=args.window_seconds,
                         min_correlation=args.min_correlation,
                         max_drift_ppm=args.max_drift_ppm,
                         max_residual_ms=args.max_residual_ms,
                         min_rms=args.min_rms)
        result["reference_sha256"] = reference_hash
        result["capture_sha256"] = capture_hash
        result["capture_raw_duration_s"] = seconds
    except (AudioProofError, OSError) as exc:
        print(f"audio_proof: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["match"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
