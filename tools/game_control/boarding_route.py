"""Offline helpers for following an infantry route to a helipad.

Coordinates are world feet, with +Z up. Camera measurements are native
radians, while headings and turn rates are degrees and degrees per report.
The caller binds a pose to the same live infantry pawn before using a suggestion.
"""

import argparse
from dataclasses import dataclass
import json
from math import atan2, ceil, cos, degrees, dist, floor, isfinite, radians, sin
from pathlib import Path

from .boarding import _life
from .maps import resolve_map
from .observe import snapshot
from .pad import PadCommand
from .world import Route, XYZ, load_local_world


def _angle(value: float) -> float:
    return (value + 180) % 360 - 180


def nearest_spawn(position: XYZ, spawns, *, xy_limit_ft=18.0, dz_limit_ft=8.0):
    """Find a unique authored anchor, filtering deck height before XY distance."""
    ranked = []
    for spawn in spawns:
        xyz = spawn['x'], spawn['y'], spawn['z']
        distance = dist(position[:2], xyz[:2])
        dz = abs(position[2] - xyz[2])
        if distance <= xy_limit_ft and dz <= dz_limit_ft:
            ranked.append((distance, dz, spawn))
    ranked.sort(key=lambda item: item[:2])
    if not ranked or (len(ranked) > 1 and ranked[0][:2] == ranked[1][:2]):
        return None
    return ranked[0][2]


@dataclass(frozen=True)
class PadGoal:
    id: str
    feet: XYZ


def nearest_pad_route(world, start: XYZ, pads, *, allow_ladders=False,
                      candidates=3, max_expand=60_000) -> tuple[PadGoal, Route] | None:
    """Search caller-approved deck anchors without a spawn-territory restriction.

    A returned route is graph evidence. Validate actual approach chords and
    interaction separately. Ladder legs require a calibrated ladder handler.
    Neither drops nor uncertain legs qualify. None includes a bounded failure.
    """
    if not (type(candidates) is int and 1 <= candidates <= 3
            and type(max_expand) is int and 1 <= max_expand <= 120_000):
        raise ValueError('bounded planner accepts 1–3 candidates and 1–120,000 expansions per candidate')
    origin = world.project_spawn(start).waypoint
    if origin is None:
        return None
    ranked = sorted(pads, key=lambda pad: (dist(origin[:2], pad.feet[:2])
                                          + 2 * abs(origin[2] - pad.feet[2]), pad.id))
    for pad in ranked[:candidates]:
        route = world.route(origin, pad.feet, min_clear=1, fallback=True, max_expand=max_expand)
        if route is None or not route.waypoints:
            continue
        if not all(leg.mode == 'walk' or (allow_ladders and leg.mode == 'ladder') for leg in route.legs):
            continue
        if all(dist(expected, point) <= 2 for expected, point in
               ((origin, route.waypoints[0]), (pad.feet, route.waypoints[-1]))):
            return pad, route
    return None


@dataclass(frozen=True)
class Steering:
    kind: str  # arrived, turn, walk, or unavailable
    error_deg: float | None = None
    reports: int = 0
    turn_stick: int = 128


def steer(position: XYZ, goal: XYZ, camera_yaw_rad: float, *,
          tolerance_ft: float, facing_deg: float | None = None,
          yaw_offset_deg: float = 90.0, right_deg_per_report: float | None = None,
          ft_per_report: float = 0.48, facing_tolerance_deg: float = 10.0) -> Steering:
    """Plan one bounded movement pulse or a neutral confirmation boundary.

    At the goal, only rotate to attain any requested facing. A `walk` pulse
    requires the caller to validate the actual travel corridor before sending it.
    GOAL and POSITION are feet projected to the intended deck by the caller.
    """
    values = (*position, *goal, camera_yaw_rad, yaw_offset_deg, tolerance_ft,
              ft_per_report, facing_tolerance_deg)
    if (not all(map(isfinite, values)) or tolerance_ft <= 0 or ft_per_report <= 0
            or not 0 < facing_tolerance_deg <= 45
            or (facing_deg is not None and not isfinite(facing_deg))):
        return Steering('unavailable')
    length = dist(position[:2], goal[:2])
    at_goal = length <= tolerance_ft and abs(position[2] - goal[2]) <= 4.0
    if length <= tolerance_ft and not at_goal:
        return Steering('unavailable')
    if at_goal and facing_deg is None:
        return Steering('arrived')
    heading = facing_deg if at_goal else degrees(atan2(goal[1] - position[1], goal[0] - position[0]))
    error = _angle(heading - degrees(camera_yaw_rad) - yaw_offset_deg)
    limit = facing_tolerance_deg if at_goal else 13.0
    if abs(error) >= limit:
        known_rate = (right_deg_per_report is not None and isfinite(right_deg_per_report)
                      and 0.2 <= abs(right_deg_per_report) <= 12.0)
        right = not known_rate or error * right_deg_per_report > 0
        reports = max(6, min(26, round(abs(error) / abs(right_deg_per_report) * .88))) if known_rate else 12
        return Steering('turn', error, reports, 255 if right else 0)
    if at_goal:
        return Steering('arrived', error)
    reports = max(8, round(min(26.0, (length - tolerance_ft * .50) / ft_per_report)))
    return Steering('walk', error, reports)


def observed_right_rate(before_rad: float, after_rad: float, pulse: Steering) -> float | None:
    """Calibrate only from an acknowledged turn with actual camera displacement."""
    if (pulse.kind != 'turn' or pulse.turn_stick not in (0, 255) or not 1 <= pulse.reports <= 26
            or not all(map(isfinite, (before_rad, after_rad)))):
        return None
    delta = _angle(degrees(after_rad - before_rad))
    rate = delta / pulse.reports
    if not 0.2 <= abs(rate) <= 12.0:
        return None
    return rate if pulse.turn_stick == 255 else -rate


def sampled_static_walk(world, start: XYZ, end: XYZ, *, max_length_ft: float = 160) -> bool | None:
    """Probe static floor continuity and body clearance for a proposed walk chord.

    Samples three floor tracks at <=2 ft spacing. False means a sampled wall,
    missing support, or an excessive floor step. None means the query is outside
    the supported envelope or collision data is unavailable. This is a sampled
    static check. Graph connectivity and live obstructions are separate checks.
    """
    if not world.has_collision or not all(map(isfinite, (*start, *end, max_length_ft))):
        return None
    length = dist(start[:2], end[:2])
    if not 0 < length <= min(max_length_ft, 160):
        return None
    nx, ny = (start[1] - end[1]) / length, (end[0] - start[0]) / length
    steps = ceil(length / 2)
    for offset in (0.0, -1.2, 1.2):
        previous = None
        for index in range(steps + 1):
            t = index / steps
            x = start[0] + (end[0] - start[0]) * t + offset * nx
            y = start[1] + (end[1] - start[1]) * t + offset * ny
            expected = start[2] + (end[2] - start[2]) * t
            z = world.ground_height((x, y, expected + 3.0), max_drop_ft=18.0)
            if z is None or abs(z - expected) > 12.0:
                return False
            if index in (0, steps) and abs(z - expected) > 2.0:
                return False
            if previous is not None:
                if abs(z - previous[2]) > 1.5:
                    return False
                for height in (1.0, 3.0, 5.5):
                    ray_start = previous[0], previous[1], previous[2] + height
                    ray_end = x, y, z + height
                    clear = world.line_of_sight(ray_start, ray_end)
                    if clear is not True:
                        return clear
            previous = x, y, z
    return True


@dataclass(frozen=True)
class WalkingActor:
    flip: int
    game_ms: int
    slot: int
    life: tuple[int, int, int, int, int]
    map_id: str
    feet: XYZ
    camera_yaw_rad: float

    @property
    def pad_port(self) -> int:
        return self.life[2]


def _point(value) -> XYZ | None:
    if isinstance(value, (tuple, list)) and len(value) == 3 and all(
        type(v) in (int, float) and abs(v) < 1e6 for v in value
    ):
        return tuple(value)
    return None


def walking_actor(frame, *, slot: int, map_id: str, previous: WalkingActor | None = None) -> WalkingActor | None:
    """Bind one reported infantry pawn to an independent local pad and native epoch."""
    if (frame.get('schema') != 1 or frame.get('round_live') is not True or frame.get('round_phase') != 0x0B
            or frame.get('map_id', map_id) != map_id or type(slot) is not int or not 0 <= slot <= 3):
        return None
    flip, game_ms = frame.get('flip'), frame.get('game_ms')
    if type(flip) is not int or flip < 0 or type(game_ms) is not int or game_ms < 0:
        return None
    rows = frame.get('players')
    if (not isinstance(rows, list) or len(rows) > 4
            or any(not isinstance(row, dict) or type(row.get('slot')) is not int or not 0 <= row['slot'] <= 3
                   for row in rows)):
        return None
    roster = {row['slot']: row for row in rows}
    if len(roster) != len(rows) or slot not in roster:
        return None
    actor = roster[slot]
    life = _life(actor)
    if life is None or actor.get('mounted') is not False or actor.get('vehicle') is not None:
        return None
    if any(sum(row.get(field) == actor[field] for row in rows) != 1
           for field in ('pawn_id', 'network_slot', 'pad_port')):
        return None
    feet = _point(actor.get('position'))
    yaw = actor.get('camera_yaw_rad')
    if feet is None or type(yaw) not in (int, float) or not isfinite(yaw):
        return None
    if previous and ((previous.slot, previous.map_id, previous.life) != (slot, map_id, life)
                     or flip <= previous.flip or game_ms <= previous.game_ms):
        return None
    return WalkingActor(flip, game_ms, slot, life, map_id, feet, yaw)


@dataclass(frozen=True)
class WalkProposal:
    action: str
    command: PadCommand | None = None
    corridor_clear: bool | None = None


@dataclass(frozen=True)
class ApproachPreflight:
    map_id: str
    status: str
    direct_clear: bool | None
    waypoints: tuple[XYZ, ...] = ()
    blocked_leg: int | None = None
    grid_clearance_cells: int | None = None


def preflight_approach(world, start: XYZ, goal: XYZ, *, max_expand=8_000) -> ApproachPreflight:
    """Check a bounded walk-only graph route and its exact endpoint connections.

    `direct_clear` is an independent diagnostic for the endpoint chord. Route
    clearance is sampled static evidence. Use `propose_walk` on the live pose
    before each forward pulse to recheck the actual heading and fresh position.
    """
    if type(max_expand) is not int or not 1 <= max_expand <= 25_000:
        raise ValueError('approach preflight accepts 1–25,000 graph expansions')
    start, goal = _point(start), _point(goal)
    if start is None or goal is None or not world.has_collision:
        return ApproachPreflight(world.map_id, 'unavailable', None)
    direct = sampled_static_walk(world, start, goal)
    route = world.route(start, goal, max_expand=max_expand)
    if route is None or not route.waypoints or route.map_id != world.map_id:
        return ApproachPreflight(world.map_id, 'route_unresolved', direct)
    if any(leg.mode != 'walk' for leg in route.legs):
        return ApproachPreflight(world.map_id, 'non_walk_route', direct)
    points = []
    for point in (start, *route.waypoints, goal):
        if not points or dist(point, points[-1]) > .01:
            points.append(point)
    if not 2 <= len(points) <= 17:
        return ApproachPreflight(world.map_id, 'route_unresolved', direct)
    for index, (a, b) in enumerate(zip(points, points[1:])):
        state = sampled_static_walk(world, a, b)
        if state is not True:
            return ApproachPreflight(world.map_id, 'blocked_walk' if state is False else 'unavailable',
                                     direct, blocked_leg=index)
    return ApproachPreflight(world.map_id, 'clear_walk', direct, tuple(points),
                             grid_clearance_cells=route.clearance_cells)


def propose_walk(world, actor: WalkingActor, waypoint: XYZ, *, tolerance_ft=3.5, facing_deg=None,
                 right_deg_per_report=None, ft_per_report=0.48, yaw_offset_deg=90.0) -> WalkProposal:
    """Select one ordinary pulse from a fresh observed pose and a route waypoint."""
    if actor.map_id != world.map_id or (goal := _point(waypoint)) is None:
        return WalkProposal('unavailable')
    steering = steer(actor.feet, goal, actor.camera_yaw_rad, tolerance_ft=tolerance_ft,
                     facing_deg=facing_deg, right_deg_per_report=right_deg_per_report,
                     ft_per_report=ft_per_report, yaw_offset_deg=yaw_offset_deg)
    if steering.kind == 'turn':
        return WalkProposal('turn', PadCommand(reports=steering.reports, sticks=(128, 128, steering.turn_stick, 128)))
    if steering.kind != 'walk' or not world.has_collision:
        return WalkProposal('unavailable' if steering.kind == 'walk' else steering.kind)
    here = actor.feet
    remaining = dist(here[:2], goal[:2])
    # Observe actual pitchless forward heading. Measure clearance over a longer
    # distance than the typical pulse, leaving room for movement-rate variation.
    speed_bound = max(0.8, 1.25 * ft_per_report)
    reports = min(18, steering.reports, floor(remaining / speed_bound))
    if reports < 1:
        return WalkProposal('unavailable')
    advance = reports * speed_bound
    angle = actor.camera_yaw_rad + radians(yaw_offset_deg)
    x, y = here[0] + advance * cos(angle), here[1] + advance * sin(angle)
    expected = here[2] + (goal[2] - here[2]) * (advance / remaining)
    z = world.ground_height((x, y, expected + 3), max_drop_ft=6)
    clear = False if z is None else sampled_static_walk(world, here, (x, y, z))
    if clear is not True:
        return WalkProposal('blocked' if clear is False else 'unavailable', corridor_clear=clear)
    return WalkProposal('walk', PadCommand(reports=reports, sticks=(128, 0, 128, 128)), True)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Propose one offline walking or yaw pulse toward an approved route waypoint.')
    parser.add_argument('observer', type=Path, help='local native JSONL from a boarding-observer capture')
    parser.add_argument('--flip', required=True, type=int, help='exact guest flip to read')
    parser.add_argument('--slot', required=True, type=int, choices=range(4), help='zero-based native player slot')
    parser.add_argument('--map', required=True, help='map ID or name of the captured round')
    parser.add_argument('--waypoint', required=True, nargs=3, type=float, metavar=('X', 'Y', 'Z'),
                        help='next reviewed route waypoint in world feet')
    parser.add_argument('--data-dir', type=Path, help='optional directory of local decoded collision sidecars')
    parser.add_argument('--source-root', type=Path, help='optional checkout with the local collision adapter')
    parser.add_argument('--turn-rate', type=float, help='measured signed degrees per report for full right stick')
    parser.add_argument('--ft-per-report', type=float, default=0.48)
    parser.add_argument('--facing-deg', type=float, help='optional final heading counterclockwise from world +X')
    args = parser.parse_args(argv)
    try:
        map_id = resolve_map(args.map).map_id
        frame = snapshot(args.observer, at_flip=args.flip)
        actor = walking_actor(frame, slot=args.slot, map_id=map_id) if frame and frame['flip'] == args.flip else None
        decision = WalkProposal('unavailable')
        if actor is not None:
            world = load_local_world(map_id, data_dir=args.data_dir, source_root=args.source_root, load_navigation=False)
            decision = propose_walk(world, actor, args.waypoint, facing_deg=args.facing_deg,
                                    right_deg_per_report=args.turn_rate, ft_per_report=args.ft_per_report)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(dict(schema=1, map_id=map_id, flip=args.flip, slot=args.slot,
                          pad_port=actor.pad_port if actor else None, action=decision.action,
                          planned_line=decision.command.line() if decision.command else None,
                          corridor_clear=decision.corridor_clear), allow_nan=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
