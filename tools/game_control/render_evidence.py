"""Read saved RSX draw manifests and images without interacting with a game."""

import argparse
from collections import Counter
from dataclasses import asdict, dataclass, field
import json
from pathlib import Path
import re

import numpy as np
from PIL import Image


_HEADER = re.compile(r"op(\d+) (DRAW|CLEAR)\s+rt=(0x[0-9a-f]+)\b", re.I)
_KV = re.compile(r"\b([a-z0-9_]+)=(\S+)", re.I)
_SNAPSHOT = re.compile(r"target after this op: (op(\d+)_rt_([0-9a-f]+)\.bmp) \((\d+)x(\d+)\)", re.I)
_SURFACE = re.compile(r"offrt\[(\d+)\] off=(0x[0-9a-f]+) (\d+)x(\d+) dxgi=(\d+)(?: (.*))?$", re.I)
_TEXTURE = re.compile(r"t(\d+) off=(0x[0-9a-f]+) raw=(0x[0-9a-f]+) fmt=(0x[0-9a-f]+) (.*)", re.I)
_VP = re.compile(r"vp: .*?hash (0x[0-9a-f]+), vs cache slot (\d+)", re.I)
_FP_CONSTANT = re.compile(r"fp_constants\[(\d+)\] = \((.*)\)")
_INFO_QUEUE = re.compile(r"^\[D3D12-IQ\]\[sev=(\d+) id=(\d+)\]", re.I)
_DROPS = ("not_ready", "bad_count", "no_vp_resources", "prim_unwired", "upload_empty", "records_full")
_DIAGNOSTIC = (
    ("drop_sample", re.compile(r"^\[(?:DSDROP|RTDROP|TEXDROP|VBCUT)\]|^\[TEXSLOT\] drop\b", re.I)),
    ("pso_error", re.compile(r"(?:\bPSO\b|CreateGraphicsPipelineState).*\b(?:fail|failed|failure|error)\b|D3D12 ERROR:.*CreateGraphicsPipelineState", re.I)),
    ("shader_compile_error", re.compile(r"^\[(?:FP|VP|D3D12)\].*(?:compil\w+.*fail|D3DCompile.*error)", re.I)),
    ("device_removed", re.compile(r"\b(?:device[ _-]removed|device[ _-]hung|0x887A000[567])\b", re.I)),
    ("present_error", re.compile(r"\bPresent\b.*(?:\bfailed\b|\bhr=0x[89a-f][0-9a-f]{7}\b)", re.I)),
    ("debug_layer_error", re.compile(r"D3D12 (?:ERROR|CORRUPTION)\s*:", re.I)),
)
_STATE_LINES = ("blend:", "colour target:", "depth:", "scissor:", "viewport:",
                "depth clip:", "backend vp_posscale", "viewport transform, guest:")


def _address(value):
    return f"0x{value:08X}"


@dataclass(frozen=True)
class Snapshot:
    file: str
    target: int
    size: tuple[int, int]


@dataclass
class Draw:
    index: int
    kind: str
    target: int
    header: dict
    state: dict = field(default_factory=dict)
    textures: list = field(default_factory=list)
    snapshots: list[Snapshot] = field(default_factory=list)

    def writes_color(self, target):
        if target != self.target:
            # MRT offsets are hex strings with variable digit count.
            offsets = tuple(int(x, 16) for x in self.header.get("mrt", "").split("/") if x)
            if not target or target not in offsets:
                return False
        mask = self.header.get("cmask" if self.kind == "DRAW" else "mask")
        if mask is None:
            return True
        return bool(int(mask, 16) & (0xF if self.kind == "DRAW" else 0xF0))

    def describe(self):
        return {
            "index": self.index, "kind": self.kind, "target": _address(self.target),
            "mrt": self.header.get("mrt"), "viewport": self.header.get("vp"),
            "guest_fragment_address": self.header.get("fp"), "guest_fragment_hash": self.header.get("fph"),
            "guest_vertex_hash": self.state.get("vertex_hash"), "host_vs_cache_slot": self.state.get("vs_cache_slot"),
            "vertex_count": int(self.header["n"]) if "n" in self.header else None,
            "blend_key": self.header.get("bk"), "zeta": self.header.get("zeta"),
            "color_mask": self.header.get("cmask", self.header.get("mask")),
            "state": {key: value for key, value in self.state.items() if key not in ("vertex_hash", "vs_cache_slot")},
            "texture_bindings": self.textures,
            "snapshots": [asdict(sample) for sample in self.snapshots],
        }


@dataclass
class Capture:
    folder: Path
    metadata: dict
    surfaces: list
    draws: list[Draw]

    def op(self, index):
        for draw in self.draws:
            if draw.index == index:
                return draw.describe()
        raise KeyError(f"operation {index} is absent from this capture")


def read_capture(folder):
    folder = Path(folder)
    metadata, surfaces, draws = {}, [], []
    draw = None
    active_texture = None
    with (folder / "manifest.txt").open(encoding="utf-8", errors="replace") as stream:
        for raw in stream:
            line = raw.strip()
            if line.startswith(("frame_count=", "capture:")):
                metadata.update((name, int(value) if value.isdecimal() else value)
                                for name, value in _KV.findall(line.partition("  note:")[0]))
            elif match := _SURFACE.fullmatch(line):
                slot, offset, width, height, dxgi, kind = match.groups()
                surfaces.append(dict(slot=int(slot), target=_address(int(offset, 16)), size=(int(width), int(height)),
                                     dxgi=int(dxgi), kind=kind or "color"))
            elif match := _HEADER.match(line):
                index = int(match[1])
                if draws and index <= draws[-1].index:
                    raise ValueError(f"operation sequence out of order at {index}")
                draw = Draw(index, match[2].upper(), int(match[3], 16), dict(_KV.findall(line)))
                draws.append(draw)
                active_texture = None
            elif draw is None:
                continue
            elif match := _SNAPSHOT.fullmatch(line):
                if int(match[2]) != draw.index:
                    raise ValueError(f"image {match[1]} does not match operation {draw.index}")
                draw.snapshots.append(Snapshot(match[1], int(match[3], 16), (int(match[4]), int(match[5]))))
            elif match := _TEXTURE.fullmatch(line):
                active_texture = dict(unit=int(match[1]), guest_address=match[2], offset=match[3],
                                      format=match[4], descriptor=match[5], host_binding=None)
                draw.textures.append(active_texture)
            elif line.startswith("bound:") and active_texture is not None:
                active_texture["host_binding"] = line.removeprefix("bound:").strip()
                active_texture = None
            elif match := _VP.match(line):
                draw.state.update(vertex_hash=match[1], vs_cache_slot=int(match[2]))
            elif match := _FP_CONSTANT.fullmatch(line):
                draw.state.setdefault("fragment_constants", {})[int(match[1])] = match[2]
            elif line.startswith(_STATE_LINES):
                draw.state[line.partition(":")[0]] = line
    if not draws:
        raise ValueError(f"no DRAW/CLEAR operations found in {folder / 'manifest.txt'}")
    return Capture(folder, metadata, surfaces, draws)


def _read_pixels(path, rect=None, expected_size=None):
    with Image.open(path) as image:
        if expected_size is not None and image.size != expected_size:
            raise ValueError(f"{path.name}: image size {image.size} differs from manifest {expected_size}")
        if rect is not None:
            left, top, right, bottom = rect
            if not (0 <= left < right <= image.width and 0 <= top < bottom <= image.height):
                raise ValueError(f"{path.name}: rectangle {rect} outside {image.size}")
            image = image.crop(rect)
        return np.asarray(image.convert("RGB"))


def _stats(pixels):
    rgb = pixels.reshape(-1, 3)
    luma = rgb @ np.array([0.2126, 0.7152, 0.0722])
    return {
        "size": (pixels.shape[1], pixels.shape[0]),
        "mean_rgb": [round(float(ch), 3) for ch in rgb.mean(axis=0)],
        "mean_luma": round(float(luma.mean()), 3),
        "luma_percentiles": [round(float(x), 3) for x in np.percentile(luma, (10, 50, 90))],
    }


def _mean_rgb(pixels):
    return [round(float(channel), 3) for channel in pixels.mean(axis=(0, 1))]


def _delta(before, after, threshold, origin=(0, 0)):
    integer_delta = after.astype(np.int16) - before.astype(np.int16)
    magnitude = np.abs(integer_delta)
    mask = magnitude.max(axis=2) > threshold
    ys, xs = np.nonzero(mask)
    extent = None if xs.size == 0 else (
        origin[0] + int(xs.min()), origin[1] + int(ys.min()),
        origin[0] + int(xs.max()) + 1, origin[1] + int(ys.max()) + 1,
    )
    return {
        "changed_pixels": int(mask.sum()), "changed_fraction": round(float(mask.mean()), 6),
        "mean_absolute_channel_delta": round(float(magnitude.mean()), 3),
        "maximum_channel_delta": int(magnitude.max()),
        "changed_bounds": extent,
        "before_rgb": _mean_rgb(before), "after_rgb": _mean_rgb(after),
    }


def _validate_threshold(threshold):
    if not 0 <= threshold < 255:
        raise ValueError("threshold must be between 0 and 254 inclusive")


def trace_target(capture, target, rect=None, *, threshold=6):
    """Compare RGB8 images separated by consecutive observed target checkpoints."""
    _validate_threshold(threshold)
    if not 0 <= target <= 0xFFFFFFFF:
        raise ValueError("target must be a 32-bit render-target offset")
    content_origin = (0, 0) if rect is None else rect[:2]
    previous = None
    baseline = None
    samples = 0
    changes, breaks, missing = [], [], []
    last = None
    for row, draw in enumerate(capture.draws):
        for snapshot in draw.snapshots:
            if snapshot.target != target:
                continue
            path = capture.folder / snapshot.file
            if not path.is_file():
                missing.append(snapshot.file)
                continue
            new = _read_pixels(path, rect, snapshot.size)
            samples += 1
            last = {"op": draw.index, "file": snapshot.file}
            if baseline is None:
                baseline = {**last, **_stats(new)}
            if previous is not None:
                old_row, old_index, old_snapshot, old = previous
                if old_snapshot.size != snapshot.size:
                    breaks.append({"before_op": old_index, "after_op": draw.index, "reason": "size_changed"})
                else:
                    delta = _delta(old, new, threshold, content_origin)
                    if delta["changed_pixels"]:
                        writers = [candidate.index for candidate in capture.draws[old_row + 1:row + 1]
                                   if candidate.writes_color(target)]
                        changes.append({
                            "before_op": old_index, "after_op": draw.index,
                            "before_file": old_snapshot.file, "after_file": snapshot.file,
                            "attribution": "adjacent_recorded_ops" if old_index + 1 == draw.index else "observed_interval",
                            "candidate_target_writers": writers, "ending_op": draw.describe(), **delta,
                        })
            previous = (row, draw.index, snapshot, new)
    status = "unmeasured" if samples < 2 or samples - len(breaks) < 2 else "measured"
    return {
        "status": status, "capture": str(capture.folder), "metadata": capture.metadata,
        "target": _address(target), "target_entries": [x for x in capture.surfaces if x["target"] == _address(target)],
        "rectangle": rect, "channel_threshold": threshold, "sample_count": samples, "baseline": baseline,
        "last_sample": last, "missing_snapshots": missing, "sample_breaks": breaks,
        "first_observed_change": changes[0] if changes else None, "changes": changes,
        "limits": "RGB8 capture comparisons. Initial target state, intermediate writes and producer identity "
                  "may be missing. Guest hashes and host VS slots do not identify HLSL dump cache keys.",
    }


def compare_images(before, after, rect=None, after_rect=None, *, threshold=6):
    """Return independent ROI summaries and an optional same-size screen-space delta."""
    _validate_threshold(threshold)
    after_rect = rect if after_rect is None else after_rect
    one, two = _read_pixels(Path(before), rect), _read_pixels(Path(after), after_rect)
    return {
        "before": {"file": str(before), "rectangle": rect, **_stats(one)},
        "after": {"file": str(after), "rectangle": after_rect, **_stats(two)},
        "channel_threshold": threshold,
        "screen_coordinate_delta": _delta(one, two, threshold, (0, 0) if rect is None else rect[:2])
        if one.shape == two.shape else None,
        "matched_camera_established": False,
        "limits": "RGB8 and BT.709 code-value luma statistics are descriptive. "
                  "A causal comparison needs matched camera, scene/time and build settings.",
    }


def read_diagnostics(path):
    """Read explicit backend signals, preserving cumulative counters as maxima."""
    counts, counters, severe_ids = Counter(), Counter(), Counter()
    examples, rt_inits = {}, []
    rows = 0

    def record(kind, number, line):
        counts[kind] += 1
        if len(examples.setdefault(kind, [])) < 12:
            examples[kind].append({"line": number, "text": line})

    with Path(path).open(encoding="utf-8", errors="replace") as log:
        for number, raw in enumerate(log, 1):
            line = raw.rstrip()
            if line.startswith("[D3D12 drops]"):
                rows += 1
                for key, value in _KV.findall(line):
                    if key in _DROPS + ("vp_fallback_ps", "deferred_no_offset0_draw") and value.isdecimal():
                        counters[key] = max(counters[key], int(value))
            if line.startswith("[RTINIT]"):
                rt_inits.append({"line": number, "text": line})
            match = _INFO_QUEUE.match(line)
            severe = match is not None and int(match[1]) <= 1
            if severe:
                record("debug_layer_error", number, line)
                severe_ids[match[2]] += 1
            for kind, pattern in _DIAGNOSTIC:
                if severe and kind == "debug_layer_error":
                    continue
                if pattern.search(line):
                    record(kind, number, line)
    return {
        "log": str(path), "drop_summary_rows": rows,
        "cumulative_counters_max": dict(counters.most_common()),
        "observed_line_counts": dict(counts), "severe_info_queue_ids": dict(severe_ids.most_common()),
        "examples": examples, "rt_initialization_rows": rt_inits,
        "limits": "Markers can be disabled, rate-limited or absent. Empty counts are silence in this log.",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    cmd = parser.add_subparsers(dest="command", required=True)
    trace = cmd.add_parser("trace", help="trace a target pixel or rectangle through saved operations")
    trace.add_argument("capture", type=Path)
    trace.add_argument("--target", type=lambda text: int(text, 0), required=True)
    crop = trace.add_mutually_exclusive_group()
    crop.add_argument("--pixel", nargs=2, type=int, metavar=("X", "Y"))
    crop.add_argument("--rect", nargs=4, type=int, metavar=("LEFT", "TOP", "RIGHT", "BOTTOM"))
    trace.add_argument("--threshold", type=int, default=6)
    operation = cmd.add_parser("op", help="inspect one manifest operation and its guest/host metadata")
    operation.add_argument("capture", type=Path)
    operation.add_argument("index", type=int)
    compare = cmd.add_parser("compare", help="measure saved screen regions")
    compare.add_argument("before", type=Path)
    compare.add_argument("after", type=Path)
    compare.add_argument("--rect", nargs=4, type=int)
    compare.add_argument("--after-rect", nargs=4, type=int)
    compare.add_argument("--threshold", type=int, default=6)
    diag = cmd.add_parser("diagnostics", help="show recorded D3D12 drops, errors and RT init evidence")
    diag.add_argument("log", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "trace":
            rect = args.rect
            if args.pixel is not None:
                x, y = args.pixel
                rect = (x, y, x + 1, y + 1)
            result = trace_target(read_capture(args.capture), args.target, rect, threshold=args.threshold)
        elif args.command == "op":
            result = read_capture(args.capture).op(args.index)
        elif args.command == "compare":
            result = compare_images(args.before, args.after, args.rect, args.after_rect, threshold=args.threshold)
        else:
            result = read_diagnostics(args.log)
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
