"""Inspect a stationary first-round Warhawk pistol probe using local observations.

The functions propose one neutral-stick R1 report. Callers own the exclusive
pad writer, round binding, and once-per-run guard. This module issues no input.
"""

import argparse
from dataclasses import asdict, dataclass
import json
from math import cos, dist, isfinite, radians
from pathlib import Path

from .duel import DuelPair, STAGING_LIMIT_FT, _vector, read_pair
from .observe import native_records
from .pad import PadCommand


def _sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _unit(v):
    length = dist(v, (0, 0, 0))
    return tuple(x / length for x in v) if length > 0.001 else None


def _miss(delta, direction):
    depth = _dot(delta, direction)
    along_ray = tuple(x * depth for x in direction)
    return dist(delta, along_ray), depth


@dataclass(frozen=True)
class Geometry:
    eye: tuple[float, float, float]
    aim_point: tuple[float, float, float]
    target_chest: tuple[float, float, float]
    camera_miss_ft: float
    weapon_ray_miss_ft: float
    aim_point_depth_error_ft: float


@dataclass(frozen=True)
class FreeAimProbe:
    pair: DuelPair
    port: int
    command: PadCommand
    geometry: Geometry
    p1_kills: int | None


def _align(sample, pair, ray_clear):
    p1 = next(player for player in sample["players"] if player["slot"] == 0)
    shooter, target = pair.actors
    if (shooter.target is not None or 'crosshair_target' not in p1 or 'target_actor_id' not in p1
            or not 5 <= dist(shooter.feet, target.feet) <= STAGING_LIMIT_FT):
        return None
    eye, point = _vector(p1.get("camera_eye")), _vector(p1.get("aim_point"))
    if eye is None or point is None or not any(eye):
        return None
    aim, camera = _unit(shooter.aim), _unit(_sub(point, eye))
    if aim is None or camera is None:
        return None
    chest = (*target.feet[:2], target.feet[2] + 4)
    camera_miss, ahead = _miss(_sub(chest, eye), camera)
    weapon_miss, terminal = _miss(_sub(chest, point), aim)
    if (ahead <= 0 or camera_miss > 1.25 or weapon_miss > 1.25 or abs(terminal) > 2.0
            or dist(chest, point) > 2.25 or _dot(_sub(point, shooter.feet), aim) <= 0):
        return None
    nominal_muzzle = (*shooter.feet[:2], shooter.feet[2] + 4)
    segments = ((eye, chest), (eye, point), (nominal_muzzle, chest))
    results = [ray_clear(a, b) for a, b in segments]
    if any(result is not True for result in results):
        return None
    return Geometry(eye, point, chest, camera_miss, weapon_miss, terminal)


def aligned_free_aim(raw_sample, *, camera_flip, ray_clear):
    """Read one aligned sample so the route can wait for its following independent frame."""
    pair = read_pair(raw_sample, camera_flip=camera_flip)
    return _align(raw_sample, pair, ray_clear) if pair is not None else None


def ready_free_aim(previous_raw_sample, current_raw_sample, *, camera_flip, ray_clear):
    """Propose a pulse for stable aim and an exact, independently clear static segment.

    ``ray_clear(start, end)`` returns True for clear, False for blocked or
    None for unknown. Only True for every requested segment qualifies. The
    caller supplies the flip of its camera observation from the same run.
    """
    previous = read_pair(previous_raw_sample, camera_flip=camera_flip)
    current = read_pair(current_raw_sample, camera_flip=camera_flip)
    if previous is None or current is None or previous.bindings != current.bindings:
        return None
    if not (0 < current.flip - previous.flip <= 4 and previous.seq < current.seq
            and 0 < current.game_ms - previous.game_ms <= 150):
        return None
    if any(dist(a.feet, b.feet) > 1 for a, b in zip(previous.actors, current.actors)):
        return None
    old_aim, aim = _unit(previous.actors[0].aim), _unit(current.actors[0].aim)
    if _dot(old_aim, aim) < cos(radians(.5)):
        return None
    a = _align(previous_raw_sample, previous, ray_clear)
    b = _align(current_raw_sample, current, ray_clear)
    if a is None or b is None or dist(a.eye, b.eye) > 1 or dist(a.aim_point, b.aim_point) > 1.25:
        return None
    p1 = next(player for player in current_raw_sample["players"] if player["slot"] == 0)
    kills = p1.get("kills")
    return FreeAimProbe(current, current.actors[0].port,
                        PadCommand(buttons=("R1",), reports=1, sticks=(128, 128, 128, 128)), b,
                        kills if type(kills) is int and kills >= 0 else None)


def probe_outcomes(probe, rows, *, through_flip):
    """Collect ordered native evidence candidates following a qualified observation.

    Feed one run's ordered records, including sampled round and actor changes
    where available, through the independently bounded probe window. Pad
    admission and any final scoreboard review are supplied separately.
    """
    def matches(row, expected):
        return all(type(row.get(key)) is int and row[key] == value for key, value in expected.items())

    p1, p2 = probe.pair.actors
    shots, damage, credit = [], [], []
    last_seq, last_flip = probe.pair.seq, probe.pair.flip
    for row in rows:
        if (not isinstance(row, dict) or row.get("schema") != 1
                or type(row.get("seq")) is not int or type(row.get("flip")) is not int
                or not (row["seq"] > probe.pair.seq and probe.pair.flip <= row["flip"] <= through_flip)):
            continue
        if row["seq"] <= last_seq or row["flip"] < last_flip:
            break
        last_seq, last_flip = row["seq"], row["flip"]
        kind = row.get("kind")
        if kind == "sample":
            players = row.get("players", [])
            if (row.get("round_live") is not True or row.get("round_phase") != 11 or row.get("match_mode") != 0
                    or not isinstance(players, list) or len(players) != 2 or any(not any(isinstance(player, dict) and matches(player,
                       dict(slot=slot, pawn_id=actor.pawn, network_slot=actor.network_slot, pad_port=actor.port - 1))
                       for player in players) for slot, actor in enumerate((p1, p2)))):
                break
        if (kind == "pistol_shot" and matches(row, dict(slot=0, pawn_id=p1.pawn))
                and type(row.get("spawn_result")) is int and row["spawn_result"] > 0):
            shots.append(row)
        elif kind == "damage" and matches(row, dict(attacker_slot=0, attacker_network_slot=p1.network_slot,
                                                    victim_slot=1, victim_pawn_id=p2.pawn)):
            before, after = row.get("health_before"), row.get("health_after")
            if all(type(hp) in (int, float) and isfinite(hp) for hp in (before, after)) and 0 <= after < before:
                damage.append(row)
        elif (kind == "kill_credit" and probe.p1_kills is not None
              and matches(row, dict(killer_slot=0, killer_network_slot=p1.network_slot,
                                    victim_slot=1, victim_network_slot=p2.network_slot, kills=probe.p1_kills + 1))):
            credit.append(row)
    if len(shots) != 1:
        return dict(projectile_submissions=shots, attributed_hp_loss=[], credited_kill=[])
    damage = [row for row in damage if row["seq"] > shots[0]["seq"]]
    lethal = next((row for row in damage if row["health_after"] == 0), None)
    credit = [row for row in credit if lethal and row["seq"] > lethal["seq"]]
    return dict(projectile_submissions=shots, attributed_hp_loss=damage, credited_kill=credit)


def _ray_results(path):
    results = {}
    if path is None:
        return results
    with path.open(encoding='utf-8') as stream:
        for number, line in enumerate(stream, start=1):
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError(f'ray result on line {number} must be an object')
            start, end = _vector(row.get('start')), _vector(row.get('end'))
            clear = row.get('clear')
            if start is None or end is None or type(clear) is not bool:
                raise ValueError(f'ray result on line {number} needs start, end, and a Boolean clear')
            key = start, end
            if key in results and results[key] != clear:
                raise ValueError(f'conflicting ray result on line {number}')
            results[key] = clear
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description='Review an offline Warhawk observer trace for a pistol probe.')
    parser.add_argument('trace', type=Path, help='observer JSONL for one run')
    parser.add_argument('--flip', type=int, required=True, help='guest flip around which to inspect observations')
    parser.add_argument('--radius', type=int, default=8, help='inclusive number of flips on either side')
    parser.add_argument('--ray-results', type=Path,
                        help='optional JSONL of exact rays with start, end, and a Boolean clear')
    args = parser.parse_args(argv)
    if min(args.flip, args.radius) < 0:
        parser.error('flip and radius must be nonnegative')
    try:
        results = _ray_results(args.ray_results)
        previous = None
        first, last = args.flip - args.radius, args.flip + args.radius
        with args.trace.open(encoding='utf-8') as stream:
            for row in native_records(stream):
                flip = row.get('flip')
                if type(flip) is not int:
                    raise ValueError('observer records need integer flips')
                if row.get('kind') != 'sample' or flip < first - 4:
                    continue
                if flip > last:
                    break
                if flip >= first:
                    unresolved = {}

                    def ray_clear(start, end):
                        if (start, end) not in results:
                            unresolved[start, end] = {'start': start, 'end': end}
                        return results.get((start, end))

                    probe = ready_free_aim(previous, row, camera_flip=flip, ray_clear=ray_clear)
                    print(json.dumps(dict(flip=flip, qualified=probe is not None,
                                          proposal=asdict(probe) if probe else None,
                                          unresolved_rays=list(unresolved.values())), allow_nan=False))
                previous = row
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
