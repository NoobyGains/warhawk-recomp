"""Verify the observer's serialized records using an independent JSON parser."""

import json
from pathlib import Path
import sys


def main(path):
    first, shot, damage, kill, last = [json.loads(line) for line in path.read_text().splitlines()]
    rows = first, shot, damage, kill, last
    assert [r["seq"] for r in rows] == [1, 2, 3, 4, 5]
    assert [r["schema"] for r in rows] == [1] * 5
    assert [r["kind"] for r in rows] == ["sample", "pistol_shot", "damage", "kill_credit", "sample"]
    assert [r["flip"] for r in rows] == [1, 1, 1, 1, 2]
    assert [r["monotonic_us"] for r in rows] == sorted(r["monotonic_us"] for r in rows)
    assert first["round_live"] and first["game_ms"] == 4512 and not last["round_live"]
    left, right = first["players"]
    assert (left["slot"], left["network_slot"], left["viewport"], left["pad_port"]) == (0, 3, 1, 1)
    assert left["camera_eye"] == [-20, 30, 450] and left["camera_yaw_rad"] == 1.5
    assert not left["mounted"] and right["mounted"]
    assert left["crosshair_target"] == right["pawn_id"] and left["target_actor_id"] == 0x1234
    assert right["vehicle"]["model_id"] == 64 and right["vehicle"]["ship_state_id"] == 3
    assert right["vehicle"]["position"] == [-50, 30, 640] and right["vehicle"]["world_velocity"] == [71, 0, 0]
    assert shot["crosshair_target"] == right["pawn_id"] and shot["spawn_result"] == 99
    assert (damage["attacker_slot"], damage["victim_slot"], damage["health_before"], damage["health_after"]) == (0, 1, 100, 0)
    assert (kill["killer_slot"], kill["victim_slot"], kill["kills"]) == (0, 1, 1)
    assert last["players"][0]["kills"] == 1 and last["players"][1]["deaths"] == 1
    assert last["players"][1]["mounted"] is None and last["players"][1]["vehicle"] is None
    print("Observer native host test and JSONL fixture PASS")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
