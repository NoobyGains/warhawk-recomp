"""Compare saved Warhawk cloud draws and native texture binding paths."""

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

from .render_evidence import compare_images, read_capture


CLOUD_FP = 0x875DBC02
ATLAS = 0x00CA2E80
ATLAS_SCRATCH = 0x00DA2E80
SCENE_COLOR = 0x0C210000
SCENE_DEPTH = 0x0D110000


def _hex(value):
    return f"0x{value:08X}"


def _address(value):
    return int(value, 16) if value else None


def _binding(draw, unit):
    texture = next((row for row in draw.textures if row["unit"] == unit), {})
    source = texture.get("host_binding")
    path = "unrecorded"
    if source:
        prefix = source.casefold()
        path = "other"
        for text, match in (("depth conversion", "depth_conversion"),
                            ("host render target", "host_color_target"),
                            ("uploaded guest texture", "guest_texture_upload")):
            if prefix.startswith(text):
                path = match
                break
    return {"path": path, "source": source, "guest_address": texture.get("guest_address"),
            "offset": texture.get("offset") or draw.header.get(f"t{unit}"),
            "format": texture.get("format"), "descriptor": texture.get("descriptor")}


def _cloud_draw(draw, target):
    return (draw.kind == "DRAW" and draw.target == target
            and _address(draw.header.get("fph")) == CLOUD_FP
            and _address(draw.header.get("t0")) == ATLAS
            and _address(draw.header.get("t1")) == SCENE_DEPTH)


def _pixels(capture, draw, before, after, rect, intervening):
    if rect is None:
        return {"status": "not_requested"}
    if before is None or after is None:
        return {"status": "missing_bracketing_snapshots"}
    before_op, before_snap = before
    if before_snap.size != after.size:
        return {"status": "target_size_changed"}
    before_path, after_path = capture.folder / before_snap.file, capture.folder / after.file
    if not before_path.is_file() or not after_path.is_file():
        return {"status": "missing_snapshot_file"}
    comparison = compare_images(before_path, after_path, rect)
    return {
        "status": "measured",
        "attribution": "adjacent_operations" if before_op + 1 == draw.index else "interval",
        "before_op": before_op, "after_op": draw.index,
        "candidate_color_writer_count": intervening,
        "before_luma": comparison["before"]["mean_luma"], "after_luma": comparison["after"]["mean_luma"],
        "channel_delta": comparison["screen_coordinate_delta"],
    }


def inspect_clouds(folder, *, target=SCENE_COLOR, rect=None, limit=8):
    """Identify sampled atlas/depth binding paths and optional pixel deltas in one saved frame."""
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("sample limit must be an integer between 1 and 50")
    folder = Path(folder)
    if not (folder / "manifest.txt").is_file():
        return {"capture": str(folder), "status": "missing_manifest"}
    capture = read_capture(folder)
    paths = {"atlas": Counter(), "depth": Counter()}
    shader_pairs = set()
    samples, atlas_producers = [], []
    cloud_count = producer_count = writer_count = 0
    previous = None
    for draw in capture.draws:
        if draw.target in (ATLAS, ATLAS_SCRATCH) and draw.writes_color(draw.target):
            producer_count += 1
            if len(atlas_producers) < limit:
                atlas_producers.append({"op": draw.index, "target": _hex(draw.target), "kind": draw.kind,
                                        "fp_hash": draw.header.get("fph"),
                                        "snapshots": [item.file for item in draw.snapshots if item.target == draw.target]})
        after = next((item for item in draw.snapshots if item.target == target), None)
        if draw.writes_color(target):
            writer_count += 1
        if _cloud_draw(draw, target):
            cloud_count += 1
            atlas, depth = _binding(draw, 0), _binding(draw, 1)
            paths["atlas"][atlas["path"]] += 1
            paths["depth"][depth["path"]] += 1
            vertex = draw.state.get("vertex_hash")
            if vertex:
                shader_pairs.add((_hex(CLOUD_FP), vertex))
            if len(samples) < limit:
                samples.append({
                    "op": draw.index, "viewport": draw.header.get("vp"), "scissor": draw.state.get("scissor"),
                    "vp_hash": vertex, "fp": draw.header.get("fp"), "fp_hash": _hex(CLOUD_FP),
                    "zeta": draw.header.get("zeta"), "depth_state": draw.state.get("depth"),
                    "samples_bound_zeta": _address(draw.header.get("zeta")) == SCENE_DEPTH,
                    "atlas": atlas, "depth": depth,
                    "pixels": _pixels(capture, draw, previous, after, rect, writer_count),
                })
        if after:
            previous, writer_count = (draw.index, after), 0

    return {
        "capture": str(folder), "status": "observed" if cloud_count else "no_matching_cloud_draw",
        "frame": capture.metadata.get("frame_count"), "target": _hex(target),
        "cloud_draw_count": cloud_count,
        "path_counts": {field: dict(counter) for field, counter in paths.items()},
        "shader_pairs": sorted(shader_pairs), "samples": samples,
        "atlas_producer_count": producer_count, "atlas_producers": atlas_producers,
        "matched_camera_established": False,
    }


def compare_captures(left, right, *, target=SCENE_COLOR, rect=None, limit=8):
    """Compare archive evidence while leaving camera equivalence and causation open."""
    one = inspect_clouds(left, target=target, rect=rect, limit=limit)
    two = inspect_clouds(right, target=target, rect=rect, limit=limit)
    both_observed = one["status"] == two["status"] == "observed"
    return {
        "left": one, "right": two,
        "shared_shader_pairs": sorted(set(one["shader_pairs"]) & set(two["shader_pairs"])) if both_observed else [],
        "atlas_paths_differ": set(one["path_counts"]["atlas"]) != set(two["path_counts"]["atlas"]) if both_observed else None,
        "depth_paths_differ": set(one["path_counts"]["depth"]) != set(two["path_counts"]["depth"]) if both_observed else None,
        "matched_camera_established": False,
        "scope": "Texture bindings and pixel checkpoints describe the recorded draws. Match camera and sky coverage "
                 "separately before attributing a visual difference to a setting.",
    }


def add_arguments(parser):
    parser.add_argument("capture", type=Path, help="saved frame directory containing manifest.txt")
    parser.add_argument("--against", type=Path, help="second saved frame directory to compare")
    parser.add_argument("--target", type=lambda value: int(value, 16), default=SCENE_COLOR,
                        help="RSX color target in hex (default 0x0C210000)")
    parser.add_argument("--rect", nargs=4, type=int, metavar=("LEFT", "TOP", "RIGHT", "BOTTOM"),
                        help="optional native BMP region with exclusive right/bottom edges")
    parser.add_argument("--limit", type=int, default=8, help="maximum detailed records per kind and frame")


def run_query(args):
    options = {"target": args.target, "rect": args.rect, "limit": args.limit}
    if args.against is not None:
        return compare_captures(args.capture, args.against, **options)
    return inspect_clouds(args.capture, **options)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    add_arguments(parser)
    try:
        result = run_query(parser.parse_args(argv))
    except (OSError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
