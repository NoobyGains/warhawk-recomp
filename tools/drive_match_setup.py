"""Drive an open Game Options tab using fresh screenshots and a dedicated PAD_FILE."""
import argparse
from dataclasses import asdict
from heapq import nlargest
from io import BytesIO
import json
from pathlib import Path
import re
import time

from read_match_setup import inspect
from game_control.menu_viewport import LEGACY_MENU_RECTS, MenuViewport, same_menu_viewport, select_menu_viewport


ROWS = ("rotation", "map", "mode", "layout", "score", "time", "rounds")
KEYS = {"open": 0x4000, "close": 0x2000, "down": 0x0040, "up": 0x0010,
        "right": 0x0020, "left": 0x0080}
SPLIT_POLICIES = {"same-team": (True, True), "allow-opposing": (True, False), "disabled": (False, None)}
SIGNATURE_FIELDS = ("tab", "editing", "row", "map", "mode", "layout", "time_limit_minutes",
                    "rotation_slot", "split_flags")
FRESH_NS = 8_000_000_000


def next_action(state, targets, *, options_verified=False):
    split_policy = targets.get("split_policy")
    if options_verified and split_policy and state.get("tab") == "Start Game":
        flags = state.get("split_flags")
        if flags is None:
            return "wait"
        allow_split, same_team = SPLIT_POLICIES[split_policy]
        matches = flags[0] is allow_split and (same_team is None or flags[1] is same_team)
        return "ready" if matches else "split-policy-mismatch"
    if (state.get("tab") != "Game Options" or state.get("time_limit_minutes") is None
            or type(state.get("editing")) is not bool):
        return "wait"
    wanted_slot = targets.get("rotation_slot")
    if wanted_slot is not None:
        observed_slot = state.get("rotation_slot")
        if observed_slot is None:
            return "wait"
        if observed_slot != wanted_slot:
            return "rotation-slot-mismatch"
    for field in ("map", "mode", "layout", "time"):
        desired = targets.get(field)
        current = state.get("time_limit_minutes" if field == "time" else field)
        if desired is None:
            continue
        if current is None or current == "":
            return "wait"
        if str(current).casefold() == str(desired).casefold():
            continue
        if not state.get("editing"):
            return "open"
        row = state.get("row")
        if row not in ROWS:
            return "wait"
        delta = ROWS.index(field) - ROWS.index(row)
        if delta < 0:
            return "up"
        if delta > 0:
            return "down"
        return "left" if field == "time" and desired < current else "right"
    if split_policy:
        if not options_verified:
            return "verify-options"
        return "close" if state.get("editing") else "right"
    return "ready"


def parse_rotation_slot(value):
    match = re.fullmatch(r"([1-9]\d*)\s*(?:of|/)\s*([1-9]\d*)", value.strip(), re.IGNORECASE)
    if match:
        index, count = map(int, match.groups())
        if index <= count:
            return index, count
    return None


def _recognize(image, reader, box, min_score):
    output = reader(image.crop(box), use_det=False, use_cls=False)
    return output.txts[0].strip() if output.txts and output.scores[0] >= min_score else ""


def read_split_flags(image, reader):
    """Read checked boxes on the verified Start Game summary in a native capture."""
    if image.size != (1296, 759):
        return None
    flags = []
    for label, origin in (("allow split screen", 479), ("split same team", 508)):
        if _recognize(image, reader, (200, origin - 9, 480, origin + 17), 0.90).casefold().rstrip(":") != label:
            return None
        mark = image.crop((497, origin, 508, origin + 10)).convert("L")
        lit = sum(mark.histogram()[151:]) / (mark.width * mark.height)
        if 0.04 < lit < 0.12:
            return None
        flags.append(lit >= 0.12)
    return tuple(flags)


def measure_menu_viewport(image):
    """Measure the caption and picture from a complete RGB port screenshot."""
    import numpy as np

    pixels = np.asarray(image)
    white = np.min(pixels[:48], axis=2) > 225
    non_caption_rows = np.flatnonzero(white.mean(axis=1) <= 0.5)
    caption_height = int(non_caption_rows[0]) if len(non_caption_rows) else len(white)
    if caption_height < 10:
        return None
    caption_width = int(np.flatnonzero(white[5])[-1]) + 1
    above_black = np.max(pixels[caption_height:, :caption_width], axis=2) > 24
    columns = np.flatnonzero(above_black.sum(axis=0) > 6)
    rows = np.flatnonzero(above_black.sum(axis=1) > 6)
    measured = None
    if len(columns) > 1 and len(rows) > 1:
        measured = (int(columns[0]), caption_height + int(rows[0]),
                    int(columns[-1]) + 1, caption_height + int(rows[-1]) + 1)
    return select_menu_viewport(image.size, (caption_width, caption_height), measured,
                                LEGACY_MENU_RECTS.get(image.size))


def inspect_setup(frame, reader, targets):
    from PIL import Image

    with Image.open(frame) as raw:
        image = raw.convert("RGB")
    viewport = measure_menu_viewport(image)
    if viewport is None:
        return {"screen": "unknown", "reason": "viewport not established"}
    if image.size != (1296, 759) or viewport.rect not in ((40, 49, 1256, 733), (40, 48, 1256, 735)):
        picture = image.crop(viewport.rect).resize((1216, 685), Image.Resampling.BILINEAR)
        image = Image.new("RGB", (1296, 759))
        image.paste(picture, (40, 49))
    with BytesIO() as stream:
        image.save(stream, format="BMP")
        stream.seek(0)
        state = inspect(stream, reader)
    state["capture_viewport"] = asdict(viewport)
    if targets.get("rotation_slot") is not None and state.get("tab") == "Game Options":
        state["rotation_slot"] = parse_rotation_slot(_recognize(image, reader, (390, 253, 625, 288), 0.85))
    if targets.get("split_policy") and state.get("tab") == "Start Game":
        state["split_flags"] = read_split_flags(image, reader)
    return state


def _capture_viewport(state):
    geometry = state.get("capture_viewport")
    return MenuViewport(**geometry) if geometry is not None else None


def contradicts_options(state, targets, *, start_requested):
    """Return whether a later observation invalidates checked setup values."""
    tab = state.get("tab")
    if tab == "Start Game":
        return not start_requested
    if tab != "Game Options":
        return True
    for field in ("map", "mode", "layout", "time", "rotation_slot"):
        desired = targets.get(field)
        observed = state.get("time_limit_minutes" if field == "time" else field)
        if desired is not None and observed not in (None, "") and str(observed).casefold() != str(desired).casefold():
            return True
    return False


def recent_pair(directory, number, name_pattern, *, after_ns, now_ns):
    """Select the two latest distinct capture numbers, using only post-action frames."""
    frames = ((int(match[1]), path) for path in directory.glob(f"run-{number}-t*.png")
              if (match := name_pattern.fullmatch(path.name)))
    latest = nlargest(2, frames, key=lambda item: item[0])
    if len(latest) != 2 or latest[0][0] == latest[1][0]:
        return ()
    try:
        pair = tuple((path, path.stat().st_mtime_ns) for _, path in reversed(latest))
    except FileNotFoundError:
        return ()
    if not max(after_ns, now_ns - FRESH_NS) < pair[0][1] < pair[1][1] <= now_ns:
        return ()
    return pair


def drive(directory, number, pad, targets, timeout):
    from rapidocr import RapidOCR

    reader = RapidOCR(params={"Global.log_level": "error", "EngineConfig.onnxruntime.intra_op_num_threads": 2,
                              "EngineConfig.onnxruntime.inter_op_num_threads": 1})
    deadline = time.monotonic() + timeout
    after_ns = time.time_ns()
    last_pair = ()
    latest_state = None
    options_evidence = None
    start_requested = False
    sent = set()
    name_pattern = re.compile(rf"run-{number}-t(\d+)\.png$")
    while time.monotonic() < deadline:
        if pad.read_bytes().strip():
            time.sleep(0.1)
            continue
        pair = recent_pair(directory, number, name_pattern, after_ns=after_ns, now_ns=time.time_ns())
        if not pair or pair == last_pair:
            time.sleep(0.2)
            continue
        frame = pair[-1][0]
        try:
            before = latest_state if last_pair and pair[0] == last_pair[-1] else inspect_setup(pair[0][0], reader, targets)
            state = inspect_setup(frame, reader, targets)
            if any(path.stat().st_mtime_ns != timestamp for path, timestamp in pair):
                continue
        except OSError:  # The recorder may still be writing the image.
            time.sleep(0.1)
            continue
        if pair != recent_pair(directory, number, name_pattern, after_ns=after_ns, now_ns=time.time_ns()):
            continue
        last_pair, latest_state = pair, state
        if options_evidence is not None and any(
                contradicts_options(s, targets, start_requested=start_requested) for s in (before, state)):
            options_evidence = None
            start_requested = False
        signature = tuple(state.get(k) for k in SIGNATURE_FIELDS)
        if (tuple(before.get(k) for k in SIGNATURE_FIELDS) != signature
                or not same_menu_viewport(_capture_viewport(before), _capture_viewport(state))):
            continue
        action = next_action(state, targets, options_verified=options_evidence is not None)
        if action == "verify-options":
            options_evidence = {"verified_image": str(frame), **state}
            action = next_action(state, targets, options_verified=True)
        if action == "wait":
            continue
        if action in ("rotation-slot-mismatch", "split-policy-mismatch"):
            raise ValueError(f"{action} in {frame.name}: {state}")
        if action == "ready":
            if pair != recent_pair(directory, number, name_pattern, after_ns=after_ns, now_ns=time.time_ns()):
                continue
            evidence = {"verified_image": str(frame), **state}
            if options_evidence is not None:
                evidence["verified_options"] = options_evidence
            print(json.dumps(evidence))
            return
        if signature in sent:
            continue
        if pad.read_bytes().strip():
            last_pair = ()
            continue
        # One writer owns the pad file throughout the edit. Replace publishes
        # one complete command to the native reader between guest polls.
        pending = pad.with_suffix(pad.suffix + ".next")
        with pending.open("x", encoding="ascii") as stream:
            stream.write(f"0x{KEYS[action]:04X} 4")
        try:
            if pad.read_bytes().strip() or pair != recent_pair(
                    directory, number, name_pattern, after_ns=after_ns, now_ns=time.time_ns()):
                last_pair = ()
                continue
            pending.replace(pad)
            after_ns = time.time_ns()
            if action == "right" and state.get("editing") is False and options_evidence is not None:
                start_requested = True
        finally:
            pending.unlink(missing_ok=True)
        print(json.dumps({"frame": frame.name, "input": action, **state}), flush=True)
        sent.add(signature)
    raise TimeoutError("Match setup did not reach the requested visible options before the deadline.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screens", type=Path, required=True)
    parser.add_argument("--run", type=int, required=True)
    parser.add_argument("--pad", type=Path, required=True, help="dedicated port-zero PAD_FILE of this running test")
    for field in ("map", "mode", "layout"):
        parser.add_argument(f"--{field}")
    parser.add_argument("--minutes", type=int, choices=(5, 10, 15, 20, 25, 30), default=5)
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--rotation-slot", metavar="INDEX/COUNT",
                        help="require the selected rotation slot before editing")
    parser.add_argument("--split-policy", choices=SPLIT_POLICIES,
                        help="verify split options on Start Game, then stop before launching")
    args = parser.parse_args()
    rotation_slot = parse_rotation_slot(args.rotation_slot) if args.rotation_slot else None
    if args.rotation_slot and rotation_slot is None:
        parser.error("--rotation-slot requires a valid INDEX/COUNT")
    targets = dict(map=args.map, mode=args.mode, layout=args.layout, time=args.minutes,
                   rotation_slot=rotation_slot, split_policy=args.split_policy)
    drive(args.screens, args.run, args.pad, targets, args.timeout)


if __name__ == "__main__":
    main()
