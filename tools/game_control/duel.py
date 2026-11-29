"""Read-only infantry duel planning and native target admission for offline Death Match.

Planning uses decoded static collision. Admission uses the live schema-1
observer for the caller's first-round window. Neither is a shot, hit, or score.
"""

from dataclasses import dataclass
from heapq import heappop, heappush
from math import atan2, degrees, dist, floor, hypot, isfinite


# Pistol constructors 0x00300AD0/0x00300C38 set +0x78 to 150 ft.
# UpdateLocalHeroAimTarget 0x003467E8 compares squared 3D actor distance.
PISTOL_AIM_LIMIT_FT = 150.0
STAGING_LIMIT_FT = PISTOL_AIM_LIMIT_FT - 10.0
MAX_CAMERA_FLIP_DELTA = 45
MAX_SELECTION_FLIP_GAP = 100
MAX_WALK_COST_FT = 450.0
MAX_DROP_FT = 55.0
MAX_SPANS_PER_PLAYER = 12_000
MAX_STATIONS_PER_PLAYER = 160
MAX_SHOT_RAYS = 192


@dataclass(frozen=True)
class DuelActor:
    pawn: int
    network_slot: int
    port: int
    feet: tuple[float, float, float]
    aim: tuple[float, float, float]
    target: int | None
    target_actor_id: int | None

    @property
    def binding(self):
        return self.pawn, self.network_slot, self.port


@dataclass(frozen=True)
class DuelPair:
    flip: int
    seq: int
    game_ms: int
    actors: tuple[DuelActor, DuelActor]

    @property
    def bindings(self):
        return tuple(actor.binding for actor in self.actors)


@dataclass(frozen=True)
class StagingPlan:
    routes: tuple[tuple[tuple[float, float, float], ...], ...]
    range_ft: float
    path_lengths_ft: tuple[float, float]
    rays_checked: int


def _uint(value, lower, upper):
    return type(value) is int and lower <= value <= upper


def _vector(value):
    if isinstance(value, (list, tuple)) and len(value) == 3 and all(
        type(v) in (int, float) and -100_000 <= v <= 100_000 for v in value
    ):
        return tuple(float(v) for v in value)
    return None


def read_pair(sample, *, camera_flip):
    """Accept a nearby live on-foot sample with independent pad/viewport bindings.

    `camera_flip` comes from the same runner's fresh paired camera observation.
    This controller expects the normal two-local-player mapping and DM mode 0.
    The caller supplies current run and first-round scope by selecting its input.
    """
    if not isinstance(sample, dict) or (sample.get('schema'), sample.get('kind')) != (1, 'sample'):
        return None
    flip, seq, game_ms = (sample.get(k) for k in ('flip', 'seq', 'game_ms'))
    if not all(_uint(n, 0, (1 << 63) - 1) for n in (flip, seq, game_ms, camera_flip)):
        return None
    if (abs(flip - camera_flip) > MAX_CAMERA_FLIP_DELTA or sample.get('round_live') is not True
            or sample.get('round_phase') != 11 or type(sample.get('match_mode')) is not int
            or sample['match_mode'] != 0):
        return None
    rows = sample.get('players')
    if not isinstance(rows, list) or len(rows) != 2 or not all(isinstance(row, dict) for row in rows):
        return None
    actors = {}
    for row in rows:
        slot, pad, viewport = (row.get(k) for k in ('slot', 'pad_port', 'viewport'))
        if (not all(_uint(n, 0, 1) for n in (slot, pad, viewport)) or slot != pad or slot != viewport
                or slot in actors or row.get('state') != 'present' or row.get('alive') is not True
                or row.get('mounted') is not False or row.get('aim_valid') is not True):
            return None
        pawn, roster, hp = (row.get(k) for k in ('pawn_id', 'network_slot', 'health'))
        if not (_uint(pawn, 1, (1 << 32) - 1) and _uint(roster, 0, 255)
                and type(hp) in (int, float) and 0 < hp <= 1_000_000):
            return None
        feet, aim = _vector(row.get('position')), _vector(row.get('aim_direction'))
        if feet is None or aim is None or (not any(feet) and row.get('camera_eye') == [0, 0, 0]):
            return None
        if not .95 <= dist(aim, (0, 0, 0)) <= 1.05:
            return None
        target, actor_id = row.get('crosshair_target'), row.get('target_actor_id')
        if target is not None or actor_id is not None:
            if not (_uint(target, 1, (1 << 32) - 1) and _uint(actor_id, 0, 65535)):
                return None
        actors[slot] = DuelActor(pawn, roster, pad + 1, feet, aim, target, actor_id)
    first, second = actors[0], actors[1]
    if first.pawn == second.pawn or first.network_slot == second.network_slot:
        return None
    return DuelPair(flip, seq, game_ms, (first, second))


def ready_to_fire(previous, current):
    """Return P1's ordinary pad port after two distinct matching selections."""
    if previous is None or current is None or previous.bindings != current.bindings:
        return None
    if not (0 < current.flip - previous.flip <= MAX_SELECTION_FLIP_GAP
            and previous.seq < current.seq and previous.game_ms <= current.game_ms):
        return None
    if any(dist(before.feet, after.feet) > 4 for before, after in zip(previous.actors, current.actors)):
        return None
    old_shooter, old_target = previous.actors
    shooter, target = current.actors
    if (old_shooter.target == old_target.pawn and shooter.target == target.pawn
            and old_shooter.target_actor_id == shooter.target_actor_id):
        return shooter.port
    return None


def aim_error(pair):
    """Estimate signed yaw and pitch corrections from P1's observed aim vector."""
    shooter, target = pair.actors
    x, y, z = (b - a for a, b in zip(shooter.feet, target.feet))
    dx, dy, dz = shooter.aim
    yaw = degrees(atan2(y, x) - atan2(dy, dx))
    pitch = degrees(atan2(z - 2, hypot(x, y)) - atan2(dz, hypot(dx, dy)))
    return (yaw + 180) % 360 - 180, pitch


def _stations(grid, origin, other):
    start = grid.span_at(*origin)
    if start is None or not grid.is_open(start) or grid.flags[start] & grid.F_WATER:
        return (), {}
    if dist(origin, grid.centre(*start)) > 6.0:
        return (), {}
    costs = {start: 0.0}
    parents = {}
    queue = [(0.0, 0.0, start)]
    station_cells = {}
    visited = 0
    while queue and visited < MAX_SPANS_PER_PLAYER:
        _, cost, span = heappop(queue)
        if cost != costs[span]:
            continue
        visited += 1
        point = origin if span == start else grid.centre(*span)
        cell = (floor(point[0] / 16), floor(point[1] / 16), floor(point[2] / 5))
        if grid.clear[span] >= 1 or span == start:
            prior = station_cells.get(cell)
            if prior is None or cost < prior[0]:
                station_cells[cell] = (cost, span, point)
        for neighbour, edge in grid.neighbours(span):
            if grid.flags[neighbour] & grid.F_WATER or grid.is_ladder(span, neighbour):
                continue
            narrow = grid.clear[neighbour] < 1
            if narrow and not grid.wide_enough(neighbour):
                continue
            position = grid.centre(*neighbour)
            if point[2] - position[2] > MAX_DROP_FT:
                continue
            next_cost = cost + edge + (2 if narrow else 0)
            if next_cost >= costs.get(neighbour, float('inf')) or next_cost * grid.cell > MAX_WALK_COST_FT:
                continue
            costs[neighbour] = next_cost
            parents[neighbour] = span
            bias = 2 * max(0, dist(position, other) - 85) / grid.cell
            heappush(queue, (next_cost + bias, next_cost, neighbour))
    stations = sorted(station_cells.values(), key=lambda item: item[0] * grid.cell + dist(item[2], other))
    return stations[:MAX_STATIONS_PER_PLAYER], parents


def _waypoints(grid, smooth_path, parents, span, end):
    chain = [span]
    while chain[-1] in parents:
        chain.append(parents[chain[-1]])
    if len(chain) == 1:
        return (end,)
    return tuple(grid.centre(*item) for item in smooth_path(chain[::-1]))


def plan_staging(grid, origins, shot_clear, smooth_path, *, max_range_ft=STAGING_LIMIT_FT):
    """Find bounded directed ground routes to a shared clear firing lane.

    `origins` are native P1/P2 foot positions. `shot_clear` must return True
    for the static P1 muzzle to P2 chest ray, and `smooth_path` must preserve
    the directed graph's legal edges. A smaller `max_range_ft` allows a caller
    to search a different firing lane after unsuccessful acquisition. A null
    result includes exhausted budgets.
    """
    if type(max_range_ft) not in (int, float) or not 18 <= max_range_ft <= STAGING_LIMIT_FT:
        raise ValueError('staging range must be between 18 and 140 feet')
    first, second = (_vector(origin) for origin in origins)
    if first is None or second is None:
        return None
    first_spots, first_parents = _stations(grid, first, second)
    second_spots, second_parents = _stations(grid, second, first)
    pairs = []
    for first_cost, first_span, source in first_spots:
        for second_cost, second_span, target in second_spots:
            distance = dist(source, target)
            if not 18 <= distance <= max_range_ft or abs(source[2] - target[2]) > min(.4 * distance, 33):
                continue
            score = first_cost + second_cost + max(0, distance - 65) * .11
            pairs.append((score, distance, first_span, second_span, source, target))
    for count, (_, distance, first_span, second_span, source, target) in enumerate(sorted(pairs)[:MAX_SHOT_RAYS], 1):
        if shot_clear(source, target) is not True:
            continue
        routes = (_waypoints(grid, smooth_path, first_parents, first_span, source),
                  _waypoints(grid, smooth_path, second_parents, second_span, target))
        lengths = tuple(sum(dist(a, b) for a, b in zip(route, route[1:])) for route in routes)
        if all(isfinite(length) for length in lengths):
            return StagingPlan(routes, distance, lengths, count)
    return None
