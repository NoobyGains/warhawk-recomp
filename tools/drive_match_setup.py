"""Drive an already open Game Options tab using fresh screenshots and a dedicated PAD_FILE."""
import argparse
import json
from pathlib import Path
import re
import time

from read_match_setup import inspect


ROWS = ("rotation", "map", "mode", "layout", "score", "time", "rounds")
KEYS = {"open": 0x4000, "down": 0x0040, "up": 0x0010, "right": 0x0020, "left": 0x0080}


def next_action(state, targets):
    if state.get("tab") != "Game Options" or state.get("time_limit_minutes") is None:
        return "wait"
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
    return "ready"


def drive(directory, number, pad, targets, timeout):
    from rapidocr import RapidOCR

    reader = RapidOCR(params={"Global.log_level": "error", "EngineConfig.onnxruntime.intra_op_num_threads": 2,
                              "EngineConfig.onnxruntime.inter_op_num_threads": 1})
    deadline = time.monotonic() + timeout
    last_image = None
    last_signature = None
    sent = set()
    name_pattern = re.compile(rf"run-{number}-t(\d+)\.png$")
    while time.monotonic() < deadline:
        frames = ((int(m[1]), path) for path in directory.glob(f"run-{number}-t*.png")
                  if (m := name_pattern.fullmatch(path.name)))
        _, frame = max(frames, default=(-1, None))
        if frame is None or frame == last_image or time.time() - frame.stat().st_mtime > 8:
            time.sleep(0.25)
            continue
        try:
            state = inspect(frame, reader)
        except OSError:  # The recorder may still be writing the image.
            time.sleep(0.1)
            continue
        last_image = frame
        action = next_action(state, targets)
        signature = tuple(state.get(k) for k in ("tab", "editing", "row", "map", "mode", "layout", "time_limit_minutes"))
        if signature != last_signature or action == "wait":
            last_signature = signature
            continue
        if action == "ready":
            print(json.dumps({"verified_image": str(frame), **state}))
            return
        if signature in sent or pad.read_bytes().strip():
            continue
        # One writer owns the pad file throughout the edit. Replace publishes
        # one complete command to the native reader between guest polls.
        pending = pad.with_suffix(pad.suffix + ".next")
        with pending.open("x", encoding="ascii") as stream:
            stream.write(f"0x{KEYS[action]:04X} 4")
        try:
            pending.replace(pad)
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
    args = parser.parse_args()
    targets = dict(map=args.map, mode=args.mode, layout=args.layout, time=args.minutes)
    drive(args.screens, args.run, args.pad, targets, args.timeout)


if __name__ == "__main__":
    main()
