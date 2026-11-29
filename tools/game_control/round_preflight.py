"""Check original native five-minute round evidence before crediting a case.

The overview identifies the observed map, mode and layout. Options, when
provided, corroborate the setup. A reviewer still checks that the first
overview and two active local views belong to the one native game instance.
"""

import argparse
from dataclasses import asdict, dataclass
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re

from tools.read_match_setup import inspect as inspect_setup

from .capabilities import layout_cases
from .maps import MODES, MapAtlas, resolve_map
from .pad import MAX_REPORTS


FIELDS = {
    "level": "map",
    "mode": "mode",
    "layout": "layout",
    "time limit": "time_limit",
    "time played": "time_played",
    "number players": "number_players",
    "end game condition": "end_condition",
}
PAD = re.compile(rb"\[cellPad\] PAD_FILE press 0x([0-9A-Fa-f]{1,4}) port ([01])(?: reports ([0-9]{1,3}))?\s*\Z")
PICTURE_SIZE = (1216, 684)
STOCK_RECTS = {(1296, 759): (40, 49, 1256, 733), (1296, 688): (40, 48, 1256, 664)}


def _words(text):
    return " ".join(text.casefold().split())


def _mode(text):
    token = re.sub(r"[\s_-]", "", text.casefold())
    for key, label in MODES.items():
        if key != "train" and token in (key, label.casefold().replace(" ", "")):
            return key
    raise ValueError(f"unknown mode {text!r}")


@dataclass(frozen=True)
class RoundCase:
    map_id: str
    mode_id: str
    layout: str

    @classmethod
    def from_labels(cls, map_label, mode_label, layout_label):
        name = _words(layout_label)
        if not name:
            raise ValueError("layout label is missing")
        return cls(resolve_map(map_label).map_id, _mode(mode_label), name)


def _loaded_cases():
    return {RoundCase.from_labels(row["map"], row["mode"], row["name"])
            for row in layout_cases() if row.get("qualifying_run") and row.get("name")}


def _screen_case(fields):
    try:
        labels = (fields["map"], fields["mode"], fields["layout"])
        return RoundCase.from_labels(*labels) if all(isinstance(label, str) for label in labels) else None
    except (KeyError, ValueError):
        return None


def _authorized_case(case, atlas):
    named = [row for row in layout_cases() if _screen_case(row | {
        'layout':row.get('name') or row.get('reference_name')
    }) == case]
    if named:
        return len(named) == 1
    try:
        matches = [row for row in (atlas or MapAtlas()).layouts(case.map_id)
                   if row.name and row.scripts and row.shells
                   and _screen_case({'map':row.map_id,'mode':row.mode,'layout':row.name}) == case]
    except FileNotFoundError:
        return False
    return len(matches) == 1


def evaluate(case, overview, native, options=None, covered=(), *, atlas=None):
    """Reconcile observed fields. `review_ready` still needs a gameplay review."""
    if not native:
        return "rejected", "native loopback log and both local pad admissions are required"
    if not set(FIELDS.values()) <= overview.keys():
        return "rejected", "first Game Over Overview fields were not established"
    if _screen_case(overview) != case:
        return "rejected", "Overview does not match the planned map, mode and layout"
    if (overview["time_limit"], overview["time_played"], _words(overview["end_condition"])) != (
        "5:00", "5:00", "time expired"
    ):
        return "rejected", "Overview must show a five-minute time expiry"
    if overview["number_players"] != "2":
        return "rejected", "Overview must show two players"
    if options is not None and (options.get("tab") != "Game Options" or _screen_case(options) != case
                                or options.get("time_limit_minutes") != 5):
        return "rejected", "observed Game Options contradict or fail to establish the planned setup"
    if not _authorized_case(case, atlas):
        return "rejected", "case is missing or ambiguous in the named base roster and local atlas"
    if case in covered:
        return "repeat", "the same case already has a qualifying native result"
    return "review_ready", "the original result matches the planned five-minute case"


def _picture(raw, supplied_rect):
    from PIL import Image

    with Image.open(BytesIO(raw)) as image:
        rect = supplied_rect or STOCK_RECTS.get(image.size)
        if (rect is None or not 0 <= rect[0] < rect[2] <= image.width
                or not 0 <= rect[1] < rect[3] <= image.height):
            raise ValueError("capture requires a measured picture rectangle within the image")
        return image.convert("RGB").crop(rect).resize(PICTURE_SIZE, Image.Resampling.BILINEAR)


def _entries(reader, picture):
    import numpy as np

    result = reader(np.asarray(picture))
    if result.boxes is None or result.txts is None or result.scores is None:
        return []
    return [(box.mean(axis=0), text.strip()) for box, text, confidence in zip(
        result.boxes, result.txts, result.scores, strict=True
    ) if confidence >= 0.90]


def read_overview(picture, reader):
    title = {text.casefold() for _, text in _entries(reader, picture.crop((340, 20, 875, 100)))}
    if "game over" not in title:
        return {}
    fields = {}
    summary = _entries(reader, picture.crop((145, 145, 603, 495)))
    if not any(text.casefold() == "overview" for _, text in summary):
        return {}
    for entries in (summary, _entries(reader, picture.crop((605, 145, 1080, 495)))):
        for (x, y), label in entries:
            field = FIELDS.get(label.casefold().rstrip(":"))
            if x > 180 or field is None:
                continue
            row = [text for (right, height), text in entries if right > 225 and abs(height - y) <= 8]
            if len(row) != 1 or field in fields:
                return {}
            fields[field] = row[0]
    return fields


def _options(picture, reader):
    from PIL import Image

    canvas = Image.new("RGB", (1296, 759))
    canvas.paste(picture, (40, 49))
    encoded = BytesIO()
    canvas.save(encoded, format="PNG")
    encoded.seek(0)
    return inspect_setup(encoded, reader)


def _native_log(raw):
    lines = raw.splitlines()
    header = lines[:32]
    return (b"=== ps3recomp game runner ===" in header
            and any(line.startswith(b"[boot] dispatching entry OPD ") for line in header)
            and any(line.startswith(b"[sys_net] PS3_NET_LOOPBACK: host sockets confined to 127.0.0.0/8")
                    for line in header)
            and {match[2] for line in lines if (match := PAD.fullmatch(line)) and int(match[1],16) > 0
                 and (match[3] is None or 1 <= int(match[3]) <= MAX_REPORTS)} == {b"0", b"1"})


def _frame_time(path, run):
    match = re.fullmatch(rf"run-{run}-t(\d+)\.png", path.name, re.IGNORECASE)
    if not match:
        raise ValueError(f"expected an original run-{run}-tNNN.png capture")
    return int(match[1])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=int)
    parser.add_argument("--map", required=True)
    parser.add_argument("--mode", required=True)
    parser.add_argument("--layout", required=True)
    parser.add_argument("--log", required=True, type=Path)
    parser.add_argument("--overview", required=True, type=Path, help="original first Game Over Overview PNG")
    parser.add_argument("--options", type=Path, help="original Create Game Game Options PNG")
    parser.add_argument("--overview-rect", nargs=4, type=int, metavar=("LEFT", "TOP", "RIGHT", "BOTTOM"))
    parser.add_argument("--options-rect", nargs=4, type=int, metavar=("LEFT", "TOP", "RIGHT", "BOTTOM"))
    parser.add_argument("--covered", nargs=3, action="append", default=[], metavar=("MAP", "MODE", "LAYOUT"))
    parser.add_argument("--decode-root", type=Path, help="local layout atlas decode tree")
    parser.add_argument("--recovery-root", type=Path, help="local atlas recovery root")
    args = parser.parse_args(argv)
    try:
        from rapidocr import RapidOCR

        if args.run <= 0:
            raise ValueError("run number must be positive")
        case = RoundCase.from_labels(args.map, args.mode, args.layout)
        covered = _loaded_cases() | {RoundCase.from_labels(*values) for values in args.covered}
        if not (args.log.name == f"run-{args.run}.log"
                or (args.log.name == "native.log" and args.log.parent.name == f"run-{args.run}")):
            raise ValueError("native log filename does not match the requested run")
        first_result = _frame_time(args.overview, args.run)
        if args.options and _frame_time(args.options, args.run) >= first_result:
            raise ValueError("Game Options capture must precede the Overview")
        source = {key: path.read_bytes() for key, path in (
            ("log", args.log), ("overview", args.overview), ("options", args.options)
        ) if path is not None}
        reader = RapidOCR(params={"Global.log_level": "error", "EngineConfig.onnxruntime.intra_op_num_threads": 2,
                                  "EngineConfig.onnxruntime.inter_op_num_threads": 1})
        overview = read_overview(_picture(source["overview"], args.overview_rect), reader)
        options = _options(_picture(source["options"], args.options_rect), reader) if args.options else None
        atlas = MapAtlas(**{name:value for name,value in (('decode_root',args.decode_root),
                                                        ('recovery_root',args.recovery_root)) if value is not None})
        status, reason = evaluate(case, overview, _native_log(source["log"]), options, covered, atlas=atlas)
    except (ImportError, OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps({"run": args.run, "case": asdict(case), "status": status, "reason": reason,
                      "overview": overview, "options": options,
                      "sha256": {name: hashlib.sha256(raw).hexdigest() for name, raw in source.items()},
                      "review_required": ["first overview", "two active local views", "one native game instance"]},
                     sort_keys=True))
    return {"review_ready": 0, "repeat": 1, "rejected": 2}[status]


if __name__ == "__main__":
    raise SystemExit(main())
