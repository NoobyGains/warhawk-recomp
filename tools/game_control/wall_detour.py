"""Validate a sampled same-life walking detour around a finite static wall face."""

from dataclasses import dataclass
from math import dist, hypot, isfinite


XYZ = tuple[float, float, float]
BODY_RAY_HEIGHTS = (2.0, 3.0, 4.0, 5.0)
WALL_FACE_TOLERANCE_FT = 0.01


@dataclass(frozen=True)
class FootPose:
    flip: int
    game_ms: int
    binding: tuple[int, int, int]  # Native pawn pointer, roster slot and one-based pad port.
    feet: XYZ


@dataclass(frozen=True)
class WallFace:
    ends: tuple[tuple[float, float], tuple[float, float]]
    vertical_range: tuple[float, float]
    triangle_ids: frozenset[int]


@dataclass(frozen=True)
class DetourEvidence:
    status: str
    samples: int
    walk_ft: float | None = None
    direct_ft: float | None = None
    max_lateral_ft: float | None = None
    crossing_flips: tuple[int, int] | None = None
    crossing: XYZ | None = None
    beyond_end_ft: float | None = None
    direct_hit: tuple[float, int] | None = None  # Distance along the direct ray and triangle ID.


def _valid_binding(binding):
    if not isinstance(binding, tuple) or len(binding) != 3 or any(type(value) is not int for value in binding):
        return False
    pawn, roster, port = binding
    return 0 < pawn <= 0xFFFFFFFF and 0 <= roster <= 255 and 1 <= port <= 4


def verify_wall_detour(poses, wall: WallFace, first_hit, *, end_clearance_ft=1.5, max_step_ft=2.0):
    """Compare a native walk with its blocked start-to-finish chord.

    Supply poses already extracted from one live on-foot round and a wall
    identified in the same map, coordinate units and collision data.
    `first_hit(a, b)` must cover the local static triangle geometry and return
    an intersection fraction and triangle ID, or None if clear. Supply None
    for an unavailable backend. The proof checks centerline rays at four
    heights and clearance past the supplied wall edge in the wall plane.
    It is not a continuous swept-body or runtime collision solver.
    """
    poses = tuple(poses)
    n = len(poses)
    if first_hit is None or n < 3:
        return DetourEvidence('insufficient_evidence', n)
    ox, oy = wall.ends[0]
    dx, dy = wall.ends[1][0]-ox, wall.ends[1][1]-oy
    wall_length = hypot(dx, dy)
    low, high = wall.vertical_range
    limits = (ox, oy, dx, dy, low, high, end_clearance_ft, max_step_ft, wall_length)
    if (not all(isfinite(v) for v in limits) or wall_length == 0
            or not wall.triangle_ids or any(type(index) is not int or index < 0 for index in wall.triangle_ids)
            or low >= high or end_clearance_ft <= 0 or max_step_ft <= 0):
        raise ValueError('invalid wall face or clearance limits')

    if any(len(p.feet) != 3 or not all(isfinite(v) for v in p.feet) for p in poses):
        return DetourEvidence('invalid_position', n)
    if (any(type(p.flip) is not int or type(p.game_ms) is not int or min(p.flip, p.game_ms) < 0 for p in poses)
            or poses[-1].game_ms <= poses[0].game_ms):
        return DetourEvidence('invalid_clock', n)
    if any(not _valid_binding(p.binding) for p in poses):
        return DetourEvidence('invalid_binding', n)
    if any(p.binding != poses[0].binding for p in poses):
        return DetourEvidence('identity_changed', n)
    links = tuple(zip(poses, poses[1:]))
    if any(b.flip != a.flip + 1 or b.game_ms < a.game_ms for a, b in links):
        return DetourEvidence('discontinuous_samples', n)
    if any(dist(a.feet, b.feet) > max_step_ft for a, b in links):
        return DetourEvidence('implausible_step', n)

    def coordinates(p):
        x, y = p[0]-ox, p[1]-oy
        return ((dx * y - dy * x) / wall_length, (dx * x + dy * y) / wall_length)

    def trace(a, b, up):
        return first_hit((a[0], a[1], a[2]+up), (b[0], b[1], b[2]+up))

    start, finish = poses[0].feet, poses[-1].feet
    sides = [coordinates(p.feet)[0] for p in poses]
    if sides[0]*sides[-1] >= 0 or min(abs(sides[0]), abs(sides[-1])) < end_clearance_ft:
        return DetourEvidence('no_opposite_side_endpoints', n)
    transitions = [i for i, (a, b) in enumerate(zip(sides, sides[1:])) if (a < 0) != (b < 0)]
    if len(transitions) != 1:
        return DetourEvidence('ambiguous_wall_crossing', n)

    # A torso-height hit must belong to the identified finite face.
    direct = trace(start, finish, 4.0)
    if direct is None:
        return DetourEvidence('direct_chord_not_blocked_by_wall', n)
    if (not isinstance(direct, (tuple, list)) or len(direct) != 2
            or type(direct[0]) not in (int, float) or not 0 <= direct[0] <= 1
            or type(direct[1]) is not int or direct[1] < 0):
        return DetourEvidence('invalid_direct_hit', n)
    fraction, triangle_id = direct
    if triangle_id not in wall.triangle_ids:
        return DetourEvidence('direct_chord_not_blocked_by_wall', n)
    contact = tuple(x + fraction * (y-x) for x, y in zip(start, finish))
    contact_side, contact_along = coordinates(contact)
    tolerance = WALL_FACE_TOLERANCE_FT
    if (abs(contact_side) > tolerance or not -tolerance <= contact_along <= wall_length+tolerance
            or not low-tolerance <= contact[2]+4.0 <= high+tolerance):
        return DetourEvidence('inconsistent_wall_hit', n)
    i = transitions[0]
    a, b = links[i]
    t = sides[i] / (sides[i] - sides[i+1])
    cross = tuple(x + t*(y-x) for x, y in zip(a.feet, b.feet))
    _, along = coordinates(cross)
    beyond_end = max(-along, along-wall_length)
    if beyond_end < end_clearance_ft or not low <= cross[2]+BODY_RAY_HEIGHTS[0] <= high:
        return DetourEvidence('crossing_does_not_clear_wall_end', n)
    if trace(b.feet, finish, 4.0) is not None:
        return DetourEvidence('fixed_destination_still_blocked', n)
    if any(a.feet != b.feet and trace(a.feet, b.feet, up) is not None
           for a, b in links for up in BODY_RAY_HEIGHTS):
        return DetourEvidence('sampled_body_path_blocked', n)

    horizontal = dist(start[:2], finish[:2])
    dx, dy = finish[0]-start[0], finish[1]-start[1]
    lateral = max(abs(dx*(p.feet[1]-start[1]) - dy*(p.feet[0]-start[0])) / horizontal for p in poses)
    return DetourEvidence('observed_static_detour', n, sum(dist(a.feet, b.feet) for a, b in links),
                          dist(start, finish), lateral, (a.flip, b.flip), cross, beyond_end,
                          (fraction*dist(start, finish), triangle_id))
