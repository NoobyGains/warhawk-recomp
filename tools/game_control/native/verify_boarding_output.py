"""Check the JSONL generated through the actual native observer on synthetic memory."""

import json
from pathlib import Path
import re
import sys


def verify(trace, stdout):
    records = [json.loads(line) for line in trace.read_text(encoding="utf-8").splitlines()]
    assert len(records) == 12
    assert [r["flip"] for r in records] == list(range(1, 13))
    markers = [(int(flip), int(us)) for flip, us in re.findall(
        r"^\[boarding-flip\] ([0-9]+) at ([0-9]+) us$", stdout.read_text(encoding="ascii"), re.M)]
    assert markers == [(r["flip"], r["monotonic_us"]) for r in records]
    players = [r["players"][0] for r in records]
    assert [p["life_epoch"] for p in players] == [1] * 6 + [2] * 6
    assert [p["boarding_target_valid"] for p in players] == [i in (8, 10) for i in range(1, 13)]
    assert all((p["boarding_target"] is not None) == p["boarding_target_valid"] for p in players)
    for flip in (8, 10):
        p = players[flip - 1]
        v = p["boarding_target"]
        assert p["mounted"] is False and p["alive"] is True and p["pad_port"] == 0
        assert v["selection_flip"] == flip and v["occupant_id"] == 0
        assert v["seat_index"] == v["role"] == 0 and v["model_id"] == 64 and v["entity_id"] == 19
        assert v["position"] == [20, 30, 40] and v["forward"] == [1, 0, 0]
        assert v["world_velocity"] == [0, 0, 0]
    before, after, broken = players[-3:]
    assert after["mounted"] is True and not after["boarding_target_valid"]
    assert before["pawn_id"] == after["pawn_id"] and before["life_epoch"] == after["life_epoch"]
    for key in ("seat_id", "vehicle_id", "role", "model_id", "entity_id"):
        assert before["boarding_target"][key] == after["vehicle"][key]
    assert broken["mounted"] is None and broken["vehicle"] is None
    assert all(r["players"][1]["life_epoch"] is None for r in records)
    print("Native observer fixture passed all 12 flips.")


if __name__ == "__main__":
    verify(Path(sys.argv[1]), Path(sys.argv[2]))
