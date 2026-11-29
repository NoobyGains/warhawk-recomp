"""Read native observer JSONL or older Warhawk PORT_PEEKP captures.

One snapshot covers exactly one guest flip. Unobserved values stay null. Raw
avatar coordinates from the legacy peek are only candidates; run 220 showed
that this field can freeze while the soldier continues moving.
"""

import json
import math
import re
import struct
from pathlib import Path


CAMERA = {0xBBF020: 0, 0xBBF024: 1}
AVATAR = {0x97AD84: 0, 0x97B734: 1}
INVALID_WORDS = {0xBDBDBDBD, 0xCDCDCDCD, 0xDDDDDDDD, 0xFFFFFFFF}
PEEK = re.compile(r"^\[peekp\] flip (\d+) (0x[0-9a-f]+)->(0x[0-9a-f]+)(.*)$", re.I)
ONE = re.compile(r"^\+0x([0-9a-f]+):\s*(.*)$", re.I)
TWO = re.compile(r"^\+0x([0-9a-f]+)->(0x[0-9a-f]+)\+0x([0-9a-f]+):\s*(.*)$", re.I)
WORD = re.compile(r"\b([0-9a-f]{8})\(", re.I)


def _player(slot):
    return dict(slot=slot, state="unavailable", pawn_id=None, position=None,
                position_candidate=None, camera_eye=None, camera_pitch_rad=None,
                camera_yaw_rad=None, camera_forward=None, crosshair_target=None,
                health=None, alive=None, seat=None, vehicle=None)


def _pointer(value):
    return value if value and value not in INVALID_WORDS else None


def _float(word):
    if word in INVALID_WORDS:
        return None
    number = struct.unpack(">f", word.to_bytes(4, "big"))[0]
    return number if math.isfinite(number) else None


def _vec(words):
    values = [_float(word) for word in words]
    if len(values) == 3 and all(x is not None and abs(x) < 1e6 for x in values):
        return values
    return None


def _legacy_field(players, address, base, suffix):
    if address not in CAMERA and address not in AVATAR:
        return
    is_camera = address in CAMERA
    player = players[(CAMERA if is_camera else AVATAR)[address]]
    pointer = _pointer(base)
    if not is_camera:
        player["pawn_id"] = pointer
        player["state"] = "present" if pointer else "unavailable"
    if not pointer:
        return
    chain = TWO.match(suffix)
    if chain and not is_camera and int(chain[1], 16) == 0x7D4 and int(chain[3], 16) == 0:
        seat_id = _pointer(int(chain[2], 16))
        words = [int(value, 16) for value in WORD.findall(chain[4])]
        if seat_id and len(words) >= 9 and words[2] == pointer:
            player["seat"] = dict(id=seat_id, occupant_id=pointer, role_code=words[8],
                                  role={0: "pilot", 1: "driver", 2: "gunner"}.get(words[8]))
            vid = _pointer(words[1])
            if vid:
                player["vehicle"] = {"id": vid}
        return
    row = ONE.match(suffix)
    if not row:
        return
    offset = int(row[1], 16)
    raw = [int(value, 16) for value in WORD.findall(row[2])]
    if is_camera and offset == 0x2D0 and len(raw) >= 7:
        eye = _vec(raw[4:7])
        if eye is not None and any(eye):
            player.update(camera_eye=eye, camera_pitch_rad=_float(raw[0]), camera_yaw_rad=_float(raw[2]))
    elif not is_camera:
        def field(byte_offset, count):
            start = byte_offset - offset
            return raw[start // 4:start // 4 + count] if start >= 0 and start % 4 == 0 else []

        player_pos = field(0x8C0, 3)
        if len(player_pos) == 3:
            player["position_candidate"] = _vec(player_pos)
        target = field(0xD90, 1)
        if target:
            player["crosshair_target"] = _pointer(target[0])
        hp = field(0x20, 1)
        if hp:
            value = _float(hp[0])
            player["health"] = value if value is not None and value >= 0 else None


def legacy_frames(source):
    """Decode complete peek groups in input order, never borrowing another flip's slot."""
    current = None
    for line in source:
        match = PEEK.match(line)
        if not match:
            continue
        flip = int(match[1])
        if current is None or flip != current["flip"]:
            if current is not None:
                if flip < current["flip"]:
                    raise ValueError("guest flip went backwards; supply one run per trace")
                yield current
            current = {"schema": 1, "source": "legacy_peek", "flip": flip,
                       "players": [_player(0), _player(1)]}
        _legacy_field(current["players"], int(match[2], 16), int(match[3], 16), match[4])
    if current is not None:
        yield current


def native_records(source):
    """Read complete JSONL records. A partial trailing write can be read on the next poll."""
    for index, line in enumerate(source, start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            if not line.endswith("\n"):
                return
            raise ValueError(f"invalid observer JSON on line {index}") from None
        if not isinstance(row, dict) or row.get("schema") != 1:
            raise ValueError(f"unsupported observer record on line {index}")
        yield row


def snapshot(path, *, source="native", at_flip=None):
    """Return the latest sampled frame at or before at_flip, or None before the first sample."""
    reader = {"native": native_records, "legacy": legacy_frames}[source]
    if at_flip is not None and at_flip < 0:
        raise ValueError("flip must be nonnegative")
    latest = None
    with Path(path).open(encoding="utf-8", errors="strict" if source == "native" else "replace") as stream:
        for row in reader(stream):
            if not isinstance(row.get("players"), list):
                continue
            flip = row.get("flip")
            if type(flip) is not int or flip < 0:
                raise ValueError("snapshot has no valid guest flip")
            if latest is not None and flip < latest["flip"]:
                raise ValueError("out-of-order snapshots; supply one run per stream")
            if at_flip is not None and flip > at_flip:
                break
            latest = row
    return latest
