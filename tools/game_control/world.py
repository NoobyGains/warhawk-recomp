"""Map queries in Warhawk world coordinates: feet, x/y horizontal, z up.

`World` accepts optional backends and imports only the standard library. Use
`load_local_world` to opt into the checkout's private decoders and local data.
Queries without the required backend or coverage return None.
"""

from dataclasses import dataclass
from importlib.util import module_from_spec, spec_from_file_location
from math import isfinite
from pathlib import Path

from .maps import DEFAULT_NAVIGATION_ROOT, MAPS, resolve_map


XYZ = tuple[float, float, float]
Span = tuple[int, int, int]
MAP_NAMES = {definition.map_id: definition.name for definition in MAPS}
DEFAULT_NAV_DATA = Path('D:/tmp/wh-decode/ngp/nav')


@dataclass(frozen=True)
class Location:
    map_id: str
    position: XYZ
    surface_position: XYZ
    span: Span
    component_id: int | None
    clearance_cells: int | None
    walkable: bool


@dataclass(frozen=True)
class RouteLeg:
    start: XYZ
    end: XYZ
    mode: str  # walk, ladder, drop, or unknown


@dataclass(frozen=True)
class Route:
    map_id: str
    waypoints: tuple[XYZ, ...]
    legs: tuple[RouteLeg, ...]
    clearance_cells: int | None
    start_component: int | None
    goal_component: int | None


def _xyz(value) -> XYZ:
    x, y, z = (float(v) for v in value)
    if not all(isfinite(v) for v in (x, y, z)):
        raise ValueError('world coordinates must be finite')
    return x, y, z


def _component(grid, span):
    """Component IDs identify connected map regions in this grid only."""
    comp = getattr(grid, 'comp', None)
    if comp is not None:
        value = int(comp[span])
        return value if value >= 0 else None
    return None


class World:
    """Static queries for one map.

    `nav_grid` uses the interface of the local NavGrid, a multi-layer hero
    walkability graph. `collision` supplies `first_hit(start, end)`, returning
    `(segment_fraction, triangle_index)` or None for a clear segment. The local
    triangles cover static hero collision. They do not track dynamic geometry,
    water on all maps, or the collision shape of an aircraft.
    """

    units = 'feet'
    up_axis = 'z'

    def __init__(self, map_id: str, *, nav_grid=None, collision=None):
        self.map_id = map_id
        self.map_name = MAP_NAMES.get(map_id, map_id)
        self._grid = nav_grid
        self._collision = collision

    @property
    def has_navigation(self) -> bool:
        return self._grid is not None

    @property
    def has_collision(self) -> bool:
        return self._collision is not None

    def locate(self, position: XYZ) -> Location | None:
        """Locate a nearby floor on the hero graph using its span snap window."""
        pos = _xyz(position)
        grid = self._grid
        if grid is None or (span := grid.span_at(*pos)) is None:
            return None
        clearance = getattr(grid, 'clear', None)
        return Location(self.map_id, pos, _xyz(grid.centre(*span)), span,
                        _component(grid, span), int(clearance[span]) if clearance is not None else None,
                        grid.is_open(span))

    def project_spawn(self, position: XYZ, *, max_move_ft: float = 6.0):
        """Check an authored ground spawn against the grid and local static collision."""
        from .spatial import StaticPatch, project_spawn, spawn_query_box

        position = _xyz(position)

        def patch():
            lo, hi = spawn_query_box(position, max_move_ft)
            return StaticPatch.from_collision(self._collision, lo, hi)

        return project_spawn(self._grid, patch, position, max_move_ft=max_move_ft)

    def route(self, start: XYZ, goal: XYZ, *, min_clear: int = 1,
              fallback: bool = True, max_expand: int = 50_000) -> Route | None:
        """Plan on the infantry graph; routes may include ladders and one-way drops.

        Waypoints include the snapped start and goal spans. Compare their
        positions with the requested positions when goal precision matters.
        Clearance is the backend's effective clearance in link steps. It can
        be lower than requested when the route uses narrow cells. A null result
        also covers a search that exhausts its expansion budget.
        """
        start, goal = _xyz(start), _xyz(goal)
        grid = self._grid
        if grid is None:
            return None
        points = grid.waypoints(start, goal, min_clear=min_clear,
                                fallback=fallback, max_expand=max_expand)
        if not points:
            return None
        waypoints = tuple(_xyz(point) for point in points)
        spans = getattr(grid, 'last_spans', ())
        special = {}
        for a, b in zip(spans, spans[1:]):
            mode = 'ladder' if grid.is_ladder(a, b) else 'drop' if grid.is_drop(a, b) else None
            if mode:
                special[_xyz(grid.centre(*a)), _xyz(grid.centre(*b))] = mode
        legs = tuple(RouteLeg(a, b, special.get((a, b), 'walk' if spans else 'unknown'))
                     for a, b in zip(waypoints, waypoints[1:]))
        clearance = getattr(grid, 'last_clear', None)
        return Route(self.map_id, waypoints, legs, clearance,
                     _component(grid, spans[0]) if spans else None,
                     _component(grid, spans[-1]) if spans else None)

    def line_of_sight(self, start: XYZ, end: XYZ) -> bool | None:
        """Check the exact segment for static collision. A clear ray has no width."""
        start, end = _xyz(start), _xyz(end)
        if self._collision is None:
            return None
        return self._collision.first_hit(start, end) is None

    def ground_height(self, position: XYZ, *, max_drop_ft: float = 2_000.0) -> float | None:
        """First static collision surface straight down from current xyz.

        A surface above the craft cannot win this query. Return None if no
        triangle is hit within the search distance. The grid's approximate
        cell-centre floor is available through `locate` for ground travel.
        """
        x, y, z = _xyz(position)
        if not isfinite(max_drop_ft) or max_drop_ft <= 0:
            raise ValueError('max_drop_ft must be finite and positive')
        if self._collision is None:
            return None
        hit = self._collision.first_hit((x, y, z), (x, y, z - max_drop_ft))
        if hit is None:
            return None
        fraction, _ = hit
        return z - fraction * max_drop_ft

    def altitude_agl(self, position: XYZ, *, max_drop_ft: float = 2_000.0) -> float | None:
        """Height above the first static collision surface at the current xy."""
        pos = _xyz(position)
        height = self.ground_height(pos, max_drop_ft=max_drop_ft)
        return None if height is None else pos[2] - height


def _load_local(source: Path, data_roots: tuple[Path, ...], filename: str, class_name: str):
    if not source.is_file():
        return None
    data = next((path for root in data_roots if (path := root / filename).is_file()), None)
    if data is None:
        return None
    spec = spec_from_file_location(f'_warhawk_game_control_{source.stem}', source)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return getattr(module, class_name).load(data)


def load_local_world(map_id: str | int, *, data_dir: str | Path | None = None,
                     source_root: str | Path | None = None, load_navigation: bool = True,
                     load_collision: bool = True) -> World:
    """Load optional local grids/triangles for any shipped map or its aliases.

    `source_root` is the trusted project checkout containing the private
    `navgrid.py` and `los.py` helpers. Each backend first looks for its exact
    filename in the atlas cache and then in the legacy cache. An explicit
    `data_dir` replaces that search for both files. Missing files leave the
    backend unavailable. An invalid selected file raises its loader's error.
    """
    canonical = resolve_map(map_id).map_id
    source = Path(source_root) if source_root is not None else Path(__file__).resolve().parents[2]
    data_roots = (Path(data_dir),) if data_dir is not None else (DEFAULT_NAVIGATION_ROOT, DEFAULT_NAV_DATA)
    grid = collision = None
    if load_navigation:
        grid = _load_local(source / 'work/re/data-pass/ngp/navgrid.py', data_roots,
                           f'{canonical}_nav.npz', 'NavGrid')
    if load_collision:
        collision = _load_local(source / 'work/team/lead-20261128/harness/los.py',
                                data_roots, f'{canonical}_tris.npy', 'LineOfSight')
    return World(canonical, nav_grid=grid, collision=collision)
