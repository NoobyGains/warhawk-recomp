"""Static placement projection on the local hero navigation lattice.

The exact placement stays separate from the proposed grid span. A nearby span
is accepted only with continuous walkable triangle support and a clear
conservative body envelope. Dynamic blockers and global routes are separate.
"""

import math
from dataclasses import dataclass


XYZ = tuple[float, float, float]
EPS = 1e-7
HERO_STEP = 1.0
HERO_HEIGHT = 7.0
HERO_RADIUS = 1.5
HERO_SLOPE_COS = 0.643


@dataclass(frozen=True)
class Projection:
    status: str
    surface: XYZ | None = None
    waypoint: XYZ | None = None
    span: tuple[int, int, int] | None = None


def _limits(points):
    return tuple(map(min, zip(*points))), tuple(map(max, zip(*points)))


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _weights(xy, triangle, area):
    a, b, c = triangle
    x, y = xy[:2]
    u = ((b[0] - x) * (c[1] - y) - (c[0] - x) * (b[1] - y)) / area
    v = ((c[0] - x) * (a[1] - y) - (a[0] - x) * (c[1] - y)) / area
    return u, v, 1.0 - u - v


def _height(weights, triangle):
    return sum(weight * p[2] for weight, p in zip(weights, triangle))


def _nonnegative_intersection(values_at_start, values_at_end):
    low, high = 0.0, 1.0
    for a, b in zip(values_at_start, values_at_end):
        if a < 0 and b < 0:
            return None
        if a < 0:
            low = max(low, -a / (b - a))
        elif b < 0:
            high = min(high, a / (a - b))
    return (low, high) if low <= high else None


def _triangle_intersects_box(triangle, lo, hi):
    """Clip the triangle to the closed box using six plane half-spaces."""
    polygon = list(triangle)
    for axis in range(3):
        for boundary, sign in ((lo[axis], 1), (hi[axis], -1)):
            clipped = []
            for a, b in zip(polygon[-1:] + polygon, polygon):
                da, db = (a[axis] - boundary) * sign, (b[axis] - boundary) * sign
                if (da >= 0) != (db >= 0):
                    t = da / (da - db)
                    clipped.append(tuple(x + t * (y - x) for x, y in zip(a, b)))
                if db >= 0:
                    clipped.append(b)
            if not clipped:
                return False
            polygon = clipped
    return True


class StaticPatch:
    """An exact local subset of decoded, default-state hero collision triangles."""

    def __init__(self, triangles):
        self._meshes = []
        self._floors = []
        for raw in triangles:
            triangle = tuple(tuple(float(v) for v in p) for p in raw)
            lo, hi = _limits(triangle)
            self._meshes.append((triangle, lo, hi))
            a, b, c = triangle
            normal = _cross(tuple(v - u for u, v in zip(a, b)), tuple(v - u for u, v in zip(a, c)))
            if normal[2] > EPS and normal[2] >= HERO_SLOPE_COS * math.hypot(*normal):
                self._floors.append((triangle, lo, hi, normal[2]))

    @classmethod
    def from_collision(cls, collision, lo: XYZ, hi: XYZ):
        """Read a bounded triangle subset from the local LineOfSight backend."""
        if not all(hasattr(collision, name) for name in ('lo', 'hi', 'v0', 'e1', 'e2')):
            return None
        indices = (collision.lo <= hi).all(axis=1) & (collision.hi >= lo).all(axis=1)
        v0, e1, e2 = (getattr(collision, name)[indices] for name in ('v0', 'e1', 'e2'))
        return cls(zip(v0, v0 + e1, v0 + e2))

    def floor(self, x, y, low, high, *, prefer_low=False) -> float | None:
        candidates = []
        for tri, lo, hi, area in self._floors:
            if not (lo[0] - EPS <= x <= hi[0] + EPS and lo[1] - EPS <= y <= hi[1] + EPS):
                continue
            weights = _weights((x, y), tri, area)
            if min(weights) >= -EPS:
                z = _height(weights, tri)
                if low - EPS <= z <= high + EPS:
                    candidates.append(z)
        return (min if prefer_low else max)(candidates) if candidates else None

    def _blocked_box(self, lo: XYZ, hi: XYZ) -> bool:
        return any(all(a <= d and b >= c for a, b, c, d in zip(tlo, thi, lo, hi))
                   and _triangle_intersects_box(t, lo, hi) for t, tlo, thi in self._meshes)

    def source_body_intersection(self, p: XYZ) -> bool:
        """Check a box wholly inside the infantry standing footprint."""
        x, y, z = p
        size = HERO_RADIUS / math.sqrt(2)
        return self._blocked_box((x - size, y - size, z + HERO_STEP + EPS),
                                 (x + size, y + size, z + HERO_HEIGHT - EPS))

    def _supported_segment(self, a: XYZ, b: XYZ) -> bool:
        intervals = []
        for triangle, _, _, area in self._floors:
            start, end = _weights(a, triangle, area), _weights(b, triangle, area)
            dz_a, dz_b = _height(start, triangle) - a[2], _height(end, triangle) - b[2]
            interval = _nonnegative_intersection(
                (*[v + EPS for v in start], .25 - dz_a, .25 + dz_a),
                (*[v + EPS for v in end], .25 - dz_b, .25 + dz_b))
            if interval is not None:
                intervals.append(interval)
        covered = 0.0
        for low, high in sorted(intervals):
            if low > covered + EPS:
                return False
            covered = max(covered, high)
            if covered >= 1.0 - EPS:
                return True
        return False

    def clear_ground_connection(self, a: XYZ, b: XYZ) -> bool:
        if abs(a[2] - b[2]) > HERO_STEP + EPS or not self._supported_segment(a, b):
            return False
        lo, hi = _limits((a, b))
        return not self._blocked_box((lo[0] - HERO_RADIUS, lo[1] - HERO_RADIUS, lo[2] + HERO_STEP + EPS),
                                     (hi[0] + HERO_RADIUS, hi[1] + HERO_RADIUS, hi[2] + HERO_HEIGHT))


def _checked_attach(grid, patch: StaticPatch, p: XYZ, max_move: float) -> Projection:
    if patch.source_body_intersection(p):
        return Projection('source_body_intersection', p)
    j, i = grid.cell_of(*p[:2])
    reach = math.ceil(max_move / grid.cell)
    candidates = []
    water = getattr(grid, 'F_WATER', 0)
    for y in range(j - reach, j + reach + 1):
        for x in range(i - reach, i + reach + 1):
            for k, z, flags in grid.spans(y, x):
                span = (k, y, x)
                if abs(z - p[2]) > HERO_STEP + EPS or not grid.is_open(span) or flags & water:
                    continue
                waypoint = grid.centre(*span)
                distance = math.dist(p[:2], waypoint[:2])
                if distance <= max_move + EPS:
                    candidates.append((distance, abs(z - p[2]), span, waypoint))
    for _, _, span, waypoint in sorted(candidates):
        if patch.clear_ground_connection(p, waypoint):
            return Projection('verified_local_attachment', p, waypoint, span)
    return Projection('surface_without_verified_attachment', p)


def spawn_query_box(position: XYZ, max_move_ft: float) -> tuple[XYZ, XYZ]:
    x, y, z = position
    side = max_move_ft + HERO_RADIUS + EPS
    return ((x - side, y - side, z - 2 - EPS),
            (x + side, y + side, z + 2 * HERO_STEP + HERO_HEIGHT + EPS))


def project_spawn(grid, patch, position: XYZ, *, max_move_ft: float = 6.0) -> Projection:
    """Preserve an open authored grid snap or test a local off-grid attachment."""
    if not math.isfinite(max_move_ft) or max_move_ft < 0:
        raise ValueError('max_move_ft must be finite and nonnegative')
    if grid is None:
        return Projection('navigation_unavailable')
    x, y, z = position
    span = grid.span_at(x, y, z)
    if span is not None and grid.is_open(span):
        return Projection('native_grid_snap', None, grid.centre(*span), span)
    if callable(patch):
        patch = patch()
    if patch is None:
        return Projection('collision_geometry_unavailable')
    ground = patch.floor(x, y, z - 2.0, z + HERO_STEP)
    if ground is None:
        return Projection('no_support_in_spawn_window')
    return _checked_attach(grid, patch, (x, y, ground), max_move_ft)


def _sample_axis(bounds):
    lo, hi = bounds
    # Midpoints avoid assigning an endpoint that only touches the volume boundary.
    n = min(8, max(1, math.ceil(hi - lo)))
    return tuple(lo + (i + 0.5) * (hi - lo) / n for i in range(n))


def project_ladder_end(grid, patch: StaticPatch, matrix, bounds, *, top: bool,
                       max_move_ft: float = 6.0) -> Projection:
    """Sample the decoded local climb/landing volume, then verify a floor approach."""
    if not math.isfinite(max_move_ft) or max_move_ft < 0:
        raise ValueError('max_move_ft must be finite and nonnegative')
    if bounds is None:
        return Projection('missing_landing_volume')
    right, inward, up, origin = matrix
    if (max(abs(right[2]), abs(inward[2]), abs(up[0]), abs(up[1])) > .01 or up[2] <= 0 or
            any(not (-500 < lo < hi < 500) for lo, hi in bounds)):
        return Projection('unsupported_volume_transform')
    xr, yr, zr = bounds
    low = origin[2] + up[2] * zr[0] - 1
    high = origin[2] + up[2] * zr[1] + 1 if top else origin[2] - 3
    if not top:
        yr = (yr[0], min(yr[1], 0))
    if low > high or yr[0] >= yr[1]:
        return Projection('unsupported_volume_transform')
    surfaces = []
    for u in _sample_axis(xr):
        for v in _sample_axis(yr):
            x = origin[0] + right[0] * u + inward[0] * v
            y = origin[1] + right[1] * u + inward[1] * v
            z = patch.floor(x, y, low, high, prefer_low=not top)
            if z is not None:
                surfaces.append((x, y, z))
    if not surfaces:
        return Projection('no_sampled_surface_in_volume')
    outcomes = [_checked_attach(grid, patch, p, max_move_ft) for p in surfaces]
    attached = [o for o in outcomes if o.span is not None]
    if attached:
        return min(attached, key=lambda o: math.dist(o.surface, o.waypoint))
    return next((o for o in outcomes if o.status == 'surface_without_verified_attachment'), outcomes[0])
