"""Measure visible frame changes in timestamped Warhawk test screenshots.

Usage:
    python -I tools/check_frame_progress.py --glob 'work/port-0150/logs/run-123-t*.png' --start-seconds 90 --output work/team/resume16/run-123-progress.json

Names such as run-128-t184.png and reference t0268k.png supply seconds.

The output is JSON on stdout and, when --output is supplied, in that file.
Requires Pillow. Matching hashes establish repeated captured pixels at the
sample times, not every frame between captures. Static menus, loading screens,
still cameras and occluded windows may also repeat. The default crop assumes
a Windows titlebar; use --content-box when capture geometry differs. Dark and
white classifications are heuristics that need scene context.
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import re
from pathlib import Path

from PIL import Image


VERSION = "1.2"
TIME_PATTERN = re.compile(r"(?:^|[-_])t(?P<seconds>\d+(?:\.\d+)?)", re.IGNORECASE)
REGION_NAMES = ("full", "left", "right")


def parse_box(value: str) -> tuple[int, int, int, int]:
    try:
        box = tuple(int(part) for part in value.split(","))
    except ValueError as error:
        raise argparse.ArgumentTypeError("box must be left,top,right,bottom") from error
    if len(box) != 4 or box[0] >= box[2] or box[1] >= box[3]:
        raise argparse.ArgumentTypeError("box must be left,top,right,bottom with positive area")
    return box


def content_box(size: tuple[int, int], override: tuple[int, int, int, int] | None) -> tuple[int, int, int, int]:
    width, height = size
    if override is not None:
        left, top, right, bottom = override
        if left < 0 or top < 0 or right > width or bottom > height:
            raise ValueError(f"content box {override} is outside image {size}")
        return override
    # The test runner captures a Windows titlebar. Exclude it and window edges.
    return (round(width * 0.03), round(height * 0.07),
            round(width * 0.97), round(height * 0.965))


def measured_region(content: Image.Image, name: str) -> Image.Image:
    half_width = content.width // 2
    if name == "left":
        panel = content.crop((0, 0, half_width, content.height))
    elif name == "right":
        panel = content.crop((half_width, 0, content.width, content.height))
    else:
        panel = content
    # Focus on the world below the top HUD and above the bottom prompt bar.
    return panel.crop((round(panel.width * 0.07), round(panel.height * 0.18),
                       round(panel.width * 0.93), round(panel.height * 0.82)))


def image_metrics(region: Image.Image) -> tuple[dict[str, object], bytes]:
    sample = region.resize((min(region.width, 160), min(region.height, 90)),
                           Image.Resampling.BOX)
    count = sample.width * sample.height
    luma_sum = 0
    dark = 0
    bright = 0
    colours = set()
    pixels = sample.tobytes()
    for index in range(0, len(pixels), 3):
        red, green, blue = pixels[index:index + 3]
        luma = (77 * red + 150 * green + 29 * blue) // 256
        luma_sum += luma
        dark += luma <= 12
        bright += luma >= 243
        colours.add((red, green, blue))
    dark_fraction = dark / count
    bright_fraction = bright / count
    if dark_fraction >= 0.97:
        classification = "black"
    elif dark_fraction >= 0.90:
        classification = "mostly_black"
    elif dark_fraction >= 0.50:
        classification = "partly_black"
    elif bright_fraction >= 0.97:
        classification = "white"
    elif bright_fraction >= 0.90:
        classification = "mostly_white"
    elif len(colours) <= 4:
        classification = "flat"
    else:
        classification = "visible"
    return {
        "sha256": hashlib.sha256(region.tobytes()).hexdigest(),
        "mean_luma": round(luma_sum / count, 2),
        "dark_fraction": round(dark_fraction, 4),
        "bright_fraction": round(bright_fraction, 4),
        "sample_unique_colours": len(colours),
        "classification": classification,
        "black_like": dark_fraction >= 0.90,
        "dark_dominant": dark_fraction >= 0.50,
        "blank_like": classification != "visible",
    }, pixels


def changed_fraction(previous: bytes, current: bytes) -> float:
    changed = 0
    count = len(current) // 3
    for index in range(0, len(current), 3):
        if max(abs(previous[index + channel] - current[index + channel])
               for channel in range(3)) >= 8:
            changed += 1
    return round(changed / count, 4)


def repeated_intervals(frames: list[dict[str, object]], region: str, field: str,
                       min_seconds: float, max_gap_seconds: float) -> list[dict[str, object]]:
    intervals = []
    start = 0
    for position in range(1, len(frames) + 1):
        same = False
        if position < len(frames):
            previous = frames[position - 1]
            current = frames[position]
            previous_hash = previous[field] if region == "content" else previous["regions"][region][field]
            current_hash = current[field] if region == "content" else current["regions"][region][field]
            same = (current_hash == previous_hash and
                    current["seconds"] - previous["seconds"] <= max_gap_seconds)
        if same:
            continue
        end = position - 1
        duration = frames[end]["seconds"] - frames[start]["seconds"]
        if end > start and duration >= min_seconds:
            digest = frames[start][field] if region == "content" else frames[start]["regions"][region][field]
            intervals.append({
                "start_seconds": frames[start]["seconds"],
                "end_seconds": frames[end]["seconds"],
                "duration_seconds": duration,
                "sample_count": end - start + 1,
                "sha256": digest,
            })
        start = position
    return intervals


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("images", nargs="*", help="timestamped PNG paths")
    parser.add_argument("--glob", dest="pattern", help="glob for timestamped PNG paths")
    parser.add_argument("--start-seconds", type=float, default=0.0)
    parser.add_argument("--end-seconds", type=float)
    parser.add_argument("--content-box", type=parse_box,
                        help="explicit left,top,right,bottom crop in screenshot pixels")
    parser.add_argument("--min-freeze-seconds", type=float, default=10.0)
    parser.add_argument("--max-gap-seconds", type=float, default=15.0)
    parser.add_argument("--output", type=Path, help="write a second copy of the JSON report")
    args = parser.parse_args()
    if args.min_freeze_seconds < 0 or args.max_gap_seconds <= 0:
        parser.error("freeze duration must be nonnegative and maximum sample gap positive")

    paths = [Path(path) for path in args.images]
    if args.pattern:
        paths.extend(Path(path) for path in glob.glob(args.pattern))
    if not paths:
        parser.error("supply timestamped image paths or --glob")
    selected = []
    for path in set(paths):
        match = TIME_PATTERN.search(path.stem)
        if match is None:
            parser.error(f"image lacks tSECONDS timestamp: {path}")
        seconds = float(match.group("seconds"))
        if seconds >= args.start_seconds and (args.end_seconds is None or seconds <= args.end_seconds):
            selected.append((seconds, path))
    selected.sort(key=lambda item: (item[0], str(item[1])))
    if len(selected) < 2:
        parser.error("at least two timestamped images must remain after time filtering")

    frames = []
    expected_size = None
    box = None
    previous_samples = {}
    for seconds, path in selected:
        try:
            with Image.open(path) as opened:
                image = opened.convert("RGB")
        except (OSError, ValueError) as error:
            parser.error(f"cannot read image {path}: {error}")
        if expected_size is None:
            expected_size = image.size
            try:
                box = content_box(expected_size, args.content_box)
            except ValueError as error:
                parser.error(str(error))
            if box[2] - box[0] < 32 or box[3] - box[1] < 32:
                parser.error("content box must be at least 32 pixels wide and tall")
        elif image.size != expected_size:
            parser.error(f"image size differs from first screenshot: {path} {image.size} != {expected_size}")
        content = image.crop(box)
        regions = {}
        for name in REGION_NAMES:
            metrics, sample = image_metrics(measured_region(content, name))
            metrics["changed_fraction_since_previous"] = (
                changed_fraction(previous_samples[name], sample)
                if name in previous_samples else None
            )
            regions[name] = metrics
            previous_samples[name] = sample
        frames.append({
            "seconds": seconds,
            "path": str(path.resolve()),
            "content_sha256": hashlib.sha256(content.tobytes()).hexdigest(),
            "regions": regions,
        })

    freezes = {name: repeated_intervals(frames, name, "sha256", args.min_freeze_seconds,
                                        args.max_gap_seconds) for name in REGION_NAMES}
    report = {
        "schema_version": 1,
        "tool_version": VERSION,
        "limitations": [
            "Identical captures establish repeated sampled pixels only; intervals between captures are unobserved.",
            "A static menu, loading screen, still camera or occluded window can appear frozen without a renderer fault.",
            "HUD or title changes can occur while world content is frozen; the scene crop reduces but cannot remove every overlay.",
            "Black and white classifications use pixel thresholds and require scene context.",
        ],
        "configuration": {
            "content_box": box,
            "image_size": expected_size,
            "start_seconds": args.start_seconds,
            "end_seconds": args.end_seconds,
            "min_freeze_seconds": args.min_freeze_seconds,
            "max_gap_seconds": args.max_gap_seconds,
            "classification_thresholds": {"black_luma_max": 12, "white_luma_min": 243,
                                          "dark_dominant_fraction": 0.50,
                                          "mostly_fraction": 0.90, "solid_fraction": 0.97,
                                          "pixel_change_threshold": 8},
        },
        "summary": {
            "sample_count": len(frames),
            "first_seconds": frames[0]["seconds"],
            "last_seconds": frames[-1]["seconds"],
            "scene_freeze_intervals": freezes,
            "exact_content_freeze_intervals": repeated_intervals(
                frames, "content", "content_sha256", args.min_freeze_seconds,
                args.max_gap_seconds),
            "black_like_samples": {name: sum(frame["regions"][name]["black_like"] for frame in frames)
                                   for name in REGION_NAMES},
            "dark_dominant_samples": {name: sum(frame["regions"][name]["dark_dominant"] for frame in frames)
                                      for name in REGION_NAMES},
        },
        "frames": frames,
    }
    encoded = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(encoded, encoding="utf-8")
    print(encoded, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
