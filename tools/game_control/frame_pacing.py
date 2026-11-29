"""Measure saved guest flip cadence and check a requested cap in a selected scene."""

from __future__ import annotations

import argparse
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import re


FLIP = re.compile(r"^\[flip\]\s+(\d+) at (\d+) ms(?:\s|$)")
NUMBER = r"[+-]?\d+(?:\.\d+)?"
STARTUP = re.compile(rf"^\[fps0140\] PORT_FPS_LIMIT=(.+?): host limiter at ({NUMBER}) fps \(({NUMBER}) ms\)")
STATS = re.compile(
    rf"^\[fps0140\] ({NUMBER}) s: (\d+) frames, ({NUMBER}) fps, frame ms mean ({NUMBER}) "
    rf"p1 ({NUMBER}) p50 ({NUMBER}) p99 ({NUMBER}) worst ({NUMBER}); "
    rf"limiter wait ({NUMBER}) ms/frame, work ({NUMBER}) ms/frame \(([^)]+)\)"
)
EXE = re.compile(r"^exe sha256:\s+([\da-f]{64})(?:\s|$)", re.I | re.M)
GRAPHICS_KEYS = ("PORT_FPS_LIMIT", "PORT_FPS_LOG", "D3D12_VSYNC", "PORT_POKE", "PORT_POKE_AFTER",
                 "GCM_FLIPCOUNT", "D3D12_ASYNC_SHADERS", "D3D12_ASYNC_SKIP", "RSX_D3D12_WARP", "PERF")


@dataclass(frozen=True)
class Flip:
    line: int
    ordinal: int
    ms: int


@dataclass(frozen=True)
class PacerStats:
    line: int
    seconds: float
    frames: int
    fps: float
    mean_ms: float
    p1_ms: float
    p50_ms: float
    p99_ms: float
    worst_ms: float
    wait_ms: float
    work_ms: float
    mode: str


def parse(lines):
    flips, pacer, startup = [], [], []
    for number, line in enumerate(lines, 1):
        if match := FLIP.match(line):
            ordinal, ms = map(int, match.groups())
            if ordinal < 1 or flips and (ordinal <= flips[-1].ordinal or ms < flips[-1].ms):
                raise ValueError(f"line {number}: unordered guest flip trace")
            flips.append(Flip(number, ordinal, ms))
        elif match := STATS.match(line):
            seconds, frames, *rest = match.groups()
            values = list(map(float, rest[:-1]))
            row = PacerStats(number, float(seconds), int(frames), *values, rest[-1])
            if (not all(math.isfinite(n) for n in [row.seconds, *values])
                    or min(row.seconds, row.frames, row.fps, row.mean_ms) <= 0
                    or not 0 <= row.p1_ms <= row.p50_ms <= row.p99_ms <= row.worst_ms
                    or row.mean_ms > row.worst_ms or min(row.wait_ms, row.work_ms) < 0):
                raise ValueError(f"line {number}: invalid pacer summary")
            pacer.append(row)
        elif match := STARTUP.match(line):
            requested = match[1]
            rate, period = map(float, match.groups()[1:])
            if not (math.isfinite(rate) and math.isfinite(period) and min(rate, period) > 0):
                raise ValueError(f"line {number}: invalid limiter startup rate or period")
            startup.append({"line": number, "requested": requested, "fps": rate, "period_ms": period})
    if len(flips) < 2:
        raise ValueError("missing guest flip timestamps")
    return flips, pacer, startup


def _nearest_rank(values, percentile):
    return sorted(values)[math.ceil(percentile * len(values)) - 1]


def _window_pacer(flips, rows, start_ms, end_ms):
    """Use enclosed buckets and retain the part each one is guaranteed to cover."""
    line_numbers = [sample.line for sample in flips]
    selected = []
    for row in rows:
        index = bisect_left(line_numbers, row.line)
        if not 0 < index < len(flips):
            continue
        before, after = flips[index - 1], flips[index]
        duration_ms = row.seconds * 1000
        if before.ms - duration_ms - 50 < start_ms or after.ms > end_ms:
            continue
        latest_start = after.ms - duration_ms + 50
        if latest_start < before.ms:
            selected.append((row, latest_start, before.ms))
    return selected


def _union_ms(buckets):
    covered = 0.0
    previous_end = -math.inf
    for _, start, end in sorted(buckets, key=lambda bucket: bucket[1]):
        covered += max(0, end - max(start, previous_end))
        previous_end = max(previous_end, end)
    return covered


def _disjoint_rows(buckets):
    """Take the largest set of non-overlapping intervals by earliest finish."""
    rows = []
    previous_end = -math.inf
    for row, start, end in sorted(buckets, key=lambda bucket: bucket[2]):
        if start >= previous_end:
            rows.append(row)
            previous_end = end
    return rows


def _one_second_floor(samples):
    rates = []
    times = [sample.ms for sample in samples]
    for index, start in enumerate(samples):
        stop_index = bisect_left(times, start.ms + 1000, lo=index + 1)
        if stop_index < len(samples):
            stop = samples[stop_index]
            rates.append(1000 * (stop.ordinal - start.ordinal) / (stop.ms - start.ms))
    return min(rates, default=None)


def analyze(trace, window, *, phase, expected_cap=None):
    flips, pacer, startup = trace
    start, end = window
    if not 0 <= start < end or not math.isfinite(end):
        raise ValueError("expected a finite increasing guest timestamp window")
    if expected_cap is not None and not (math.isfinite(expected_cap) and expected_cap > 0):
        raise ValueError("expected a positive finite cap")
    times = [sample.ms for sample in flips]
    if start * 1000 < times[0] or end * 1000 > times[-1]:
        raise ValueError("guest flip timestamps do not enclose the complete requested window")
    samples = flips[bisect_left(times, start * 1000):bisect_right(times, end * 1000)]
    if len(samples) < 2 or samples[-1].ms == samples[0].ms:
        raise ValueError("insufficient guest flip timestamps in the requested window")
    left, right = samples[0], samples[-1]
    seconds = (right.ms - left.ms) / 1000
    frames = right.ordinal - left.ordinal
    fps = frames / seconds
    ordinal_gaps = [b.ordinal - a.ordinal for a, b in zip(samples, samples[1:])]
    timestamp_gaps = [b.ms - a.ms for a, b in zip(samples, samples[1:])]
    intervals = timestamp_gaps if max(ordinal_gaps) == 1 else []
    max_timestamp_gap = max(timestamp_gaps)
    buckets = _window_pacer(flips, pacer, left.ms, right.ms)
    rows = [row for row, _, _ in buckets]
    independent_rows = _disjoint_rows(buckets)
    coverage = _union_ms(buckets) / (right.ms - left.ms)
    one_second_floor = _one_second_floor(samples)

    selected_cap = startup[0] if len(startup) == 1 else None
    confirmed = (selected_cap is not None and math.isclose(selected_cap["fps"], expected_cap, abs_tol=0.01)
                 and math.isclose(selected_cap["period_ms"], 1000 / expected_cap, abs_tol=0.002)) if expected_cap else None
    tolerance = max(0.5, expected_cap * 0.02) if expected_cap else None
    if expected_cap is None:
        cap = None
    elif not confirmed or seconds < 15 or len(independent_rows) < 2 or any(row.mode != "host limiter" for row in rows):
        cap = "insufficient_evidence"
    elif abs(fps - expected_cap) > tolerance or any(abs(row.fps - expected_cap) > tolerance for row in rows):
        cap = "outside_target_band"
    elif not any(row.wait_ms >= 0.5 for row in independent_rows):
        cap = "no_material_limiter_wait"
    else:
        cap = "verified_numeric_cap"

    guest_p99 = _nearest_rank(intervals, 0.99) if intervals else None
    guest_worst = max(intervals) if intervals else None
    pacer_p99 = max((row.p99_ms for row in rows), default=None)
    pacer_worst = max((row.worst_ms for row in rows), default=None)
    phase_eligible = phase in {"training", "match"}
    p99 = guest_p99 if guest_p99 is not None else pacer_p99 if coverage >= 0.80 else None
    worst = guest_worst if guest_worst is not None else pacer_worst if coverage >= 0.80 else None
    if not phase_eligible:
        sixty = "outside_gameplay_scope"
    elif seconds < 30:
        sixty = "insufficient_steady_duration"
    elif not (59 <= fps <= 61) or one_second_floor is None or one_second_floor < 57:
        sixty = "below_required_cadence" if fps < 59 or (one_second_floor is not None and one_second_floor < 57) else "outside_60_fps_band"
    elif max_timestamp_gap > 250:
        sixty = "insufficient_flip_resolution"
    elif p99 is None or worst is None:
        sixty = "insufficient_frame_detail"
    elif p99 > 18.333 or worst > 50:
        sixty = "outside_frame_time_limits"
    else:
        sixty = "verified_numeric_60_fps"

    return {"phase": phase, "requested_guest_seconds": [start, end],
            "observed_guest_seconds": [left.ms / 1000, right.ms / 1000], "observed_seconds": seconds,
            "flips": frames, "flip_rows": len(samples), "first_flip": left.ordinal, "last_flip": right.ordinal,
            "guest_fps": fps, "min_rate_over_at_least_one_second": one_second_floor,
            "max_flip_ordinal_gap": max(ordinal_gaps), "max_flip_timestamp_gap_ms": max_timestamp_gap,
            "guest_interval_p99_ms": guest_p99, "guest_interval_worst_ms": guest_worst,
            "pacer_sample_fraction_lower_bound": coverage, "pacer_disjoint_windows": len(independent_rows),
            "pacer_window_max_p99_ms": pacer_p99,
            "pacer_window_worst_ms": pacer_worst,
            "pacer_windows": [vars(row) for row in rows], "startup": startup,
            "expected_cap": expected_cap, "cap_startup_matches": confirmed, "numeric_cap_result": cap,
            "numeric_gameplay_60_result": sixty}


def _read_text(path):
    body = path.read_bytes()
    encoding = "utf-16" if body.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    return body.decode(encoding, errors="replace"), hashlib.sha256(body).hexdigest()


def _metadata(path):
    body, digest = _read_text(path)
    exe = EXE.search(body)
    environment = next((line[5:] for line in body.splitlines() if line.startswith("env: ")), "")
    env = dict(field.split("=", 1) for field in environment.split("; ") if "=" in field)
    return {"sha256": digest, "build_sha256": exe[1].upper() if exe else None,
            "settings": {key: env[key] for key in GRAPHICS_KEYS if key in env}}


def _parse_window(value):
    try:
        start, end = map(float, value.split(":"))
        if 0 <= start < end and math.isfinite(end):
            return start, end
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("expected START:END in seconds from the first logged guest flip")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("--window", required=True, type=_parse_window, help="START:END on the guest flip clock")
    parser.add_argument("--phase", required=True, choices=("menu", "training", "match", "unknown"),
                        help="phase classification supplied by the caller")
    parser.add_argument("--expected-cap", type=float)
    parser.add_argument("--meta", type=Path)
    parser.add_argument("--scene-evidence", type=Path, action="append", default=[],
                        help="hash a screenshot or phase receipt reviewed by the caller")
    args = parser.parse_args(argv)
    try:
        log, digest = _read_text(args.log)
        result = analyze(parse(log.splitlines()), args.window, phase=args.phase, expected_cap=args.expected_cap)
        result["log"] = str(args.log)
        result["log_sha256"] = digest
        result["launch"] = _metadata(args.meta) if args.meta else None
        result["scene_evidence"] = [{"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                                    for path in args.scene_evidence]
    except (OSError, ValueError) as error:
        parser.exit(2, f"{error}\n")
    print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
