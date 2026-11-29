"""Rank reviewed aircraft staging points from a bound on-foot observation.

Results describe the static map and a bounded walk search. A runner must still
read the current vacant native pilot seat before proposing a boarding input.
"""

import argparse
from dataclasses import asdict, dataclass
import json
from math import dist
from pathlib import Path

from .boarding_route import WalkingActor, _point, preflight_approach, walking_actor
from .maps import resolve_map
from .observe import native_records
from .world import XYZ, load_local_world


CERTIFIED_ISLAND_SOURCE = 'data00:tdm1.tvm3@2494'


@dataclass(frozen=True)
class AircraftApproach:
    map_id: str
    layout_id: str
    source: str
    feet: XYZ

    def __post_init__(self):
        position = _point(self.feet)
        if position is None or not all(isinstance(v, str) and v for v in
                                      (self.map_id, self.layout_id, self.source)):
            raise ValueError('expected a map-bound authored source and reviewed staging coordinates')
        object.__setattr__(self, 'feet', position)


@dataclass(frozen=True)
class RankedApproach:
    approach: AircraftApproach
    status: str
    lower_bound_ft: float
    length_ft: float | None = None
    waypoints: tuple[XYZ, ...] = ()
    direct_clear: bool | None = None
    grid_clearance_cells: int | None = None
    blocked_leg: int | None = None


@dataclass(frozen=True)
class AircraftRouteRanking:
    status: str
    candidates: tuple[RankedApproach, ...] = ()

    @property
    def best(self) -> RankedApproach | None:
        return next((result for result in self.candidates if result.status == 'static_walk_ready'), None)


def rank_aircraft_approaches(world, actor: WalkingActor, layout_id: str, approaches, *,
                             allowed_sources=None, max_walk_ft=320.0, max_candidates=6,
                             max_expand=8_000) -> AircraftRouteRanking:
    """Filter experiment eligibility before ranking complete checked routes.

    `approaches` are owner-reviewed static foot staging points from a named
    placement, not the aircraft chassis origin. Supply only permissible faction
    or neutral targets. A null best can include node/candidate budgets or a
    non-walk graph path. The scan ranks only the evaluated candidates.
    """
    if (type(max_walk_ft) not in (int, float) or not 0 < max_walk_ft <= 800
            or type(max_candidates) is not int or not 1 <= max_candidates <= 8
            or type(max_expand) is not int or not 1 <= max_expand <= 25_000):
        raise ValueError('aircraft route budget is outside the supported bounds')
    if actor.map_id != world.map_id or _point(actor.feet) is None or not isinstance(layout_id, str) or not layout_id:
        return AircraftRouteRanking('invalid_actor_context')
    if not world.has_navigation or not world.has_collision:
        return AircraftRouteRanking('terrain_unavailable')
    if world.project_spawn(actor.feet).waypoint is None:
        return AircraftRouteRanking('source_attachment_unresolved')
    permitted = None if allowed_sources is None else frozenset(allowed_sources)
    result = []
    shortlist = []
    for approach in set(approaches):
        distance = dist(actor.feet, approach.feet)
        if (approach.map_id, approach.layout_id) != (actor.map_id, layout_id):
            result.append(RankedApproach(approach, 'wrong_map_or_layout', distance))
        elif permitted is not None and approach.source not in permitted:
            result.append(RankedApproach(approach, 'outside_experiment_scope', distance))
        elif distance > max_walk_ft:
            result.append(RankedApproach(approach, 'outside_walk_budget', distance))
        else:
            shortlist.append((distance, approach))
    count = 0
    for distance, approach in sorted(shortlist, key=lambda item: (item[0], item[1].source, item[1].feet)):
        if count >= max_candidates:
            result.append(RankedApproach(approach, 'candidate_budget_unresolved', distance))
            continue
        count += 1
        if distance <= .01:
            result.append(RankedApproach(approach, 'static_walk_ready', distance, 0.0, (actor.feet,)))
            continue
        plan = preflight_approach(world, actor.feet, approach.feet, max_expand=max_expand)
        length = sum(dist(a, b) for a, b in zip(plan.waypoints, plan.waypoints[1:])) if plan.waypoints else None
        status = plan.status
        if status == 'clear_walk':
            status = 'static_walk_ready' if length <= max_walk_ft else 'outside_walk_budget'
        result.append(RankedApproach(approach, status, distance, length, plan.waypoints,
                                     plan.direct_clear, plan.grid_clearance_cells, plan.blocked_leg))
    result.sort(key=lambda row: (row.status != 'static_walk_ready',
                                 row.length_ft if row.status == 'static_walk_ready' else row.lower_bound_ft,
                                 row.approach.source, row.approach.feet, row.approach.map_id, row.approach.layout_id))
    return AircraftRouteRanking('ranked' if any(row.status == 'static_walk_ready' for row in result)
                                else 'no_verified_approach', tuple(result))


def read_approaches(path):
    """Load owner-reviewed static staging coordinates for exactly one layout."""
    data = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    if not isinstance(data, dict) or type(data.get('schema')) is not int or data['schema'] != 1:
        raise ValueError('expected a schema-1 aircraft approach manifest')
    scope = data.get('map_id'), data.get('layout_id')
    if not all(isinstance(value, str) and value for value in scope) or resolve_map(scope[0]).map_id != scope[0]:
        raise ValueError('expected canonical map and exact layout IDs')
    rows = data.get('approaches')
    if not isinstance(rows, list) or not 1 <= len(rows) <= 64:
        raise ValueError('expected 1–64 reviewed aircraft staging records')
    if any(not isinstance(row, dict) for row in rows):
        raise ValueError('expected aircraft approach record objects')
    goals = tuple(AircraftApproach(*scope, row.get('source'), row.get('feet')) for row in rows)
    return scope, goals


def observed_aircraft_start(path, *, flip, slot, map_id, layout_id):
    """Read one distinct, exact, live on-foot snapshot from a saved capture."""
    selected = None
    last = -1
    with Path(path).open(encoding='utf-8-sig') as stream:
        for frame in native_records(stream):
            if 'players' not in frame:
                continue
            seen = frame.get('flip')
            if type(seen) is not int or seen < 0 or seen < last:
                raise ValueError('expected ordered native samples from one capture')
            last = seen
            if seen > flip:
                break
            if seen != flip:
                continue
            if selected is not None:
                raise ValueError('ambiguous duplicate native sample at the requested flip')
            selected = frame
    if selected is None or selected.get('layout_id', layout_id) != layout_id:
        return None
    return walking_actor(selected, slot=slot, map_id=map_id)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Plan one aircraft approach from a saved native infantry pose.')
    parser.add_argument('observer', type=Path, help='local native observer JSONL')
    parser.add_argument('--flip', required=True, type=int, help='exact observed guest flip')
    parser.add_argument('--slot', required=True, type=int, choices=range(4), help='native player slot')
    parser.add_argument('--approaches', required=True, type=Path, help='reviewed schema-1 staging manifest')
    parser.add_argument('--required-source', default=CERTIFIED_ISLAND_SOURCE,
                        help='exact required aircraft placement, defaults to certified Island Battle @2494')
    parser.add_argument('--allow-alternate', action='append', default=[], metavar='SOURCE',
                        help='report one separately reviewed alternate without changing the required result')
    parser.add_argument('--data-dir', type=Path, help='directory with locally decoded navigation and collision sidecars')
    parser.add_argument('--source-root', type=Path, help='trusted checkout with local navigation and collision adapters')
    parser.add_argument('--walk-limit-ft', type=float, default=320.0)
    args = parser.parse_args(argv)
    try:
        (map_id, layout_id), approaches = read_approaches(args.approaches)
        required = {args.required_source}
        alternates = set(args.allow_alternate)
        sources = {goal.source for goal in approaches}
        if not (required | alternates) <= sources or required & alternates:
            raise ValueError('required and alternate sources must be distinct members of the reviewed manifest')
        if args.required_source == CERTIFIED_ISLAND_SOURCE and (map_id, layout_id) != ('multi02', 'tdm1'):
            raise ValueError('certified @2494 is scoped to Island Battle')
        if args.flip < 0 or not 0 < args.walk_limit_ft <= 800:
            raise ValueError('invalid flip or walking limit')
        actor = observed_aircraft_start(args.observer, flip=args.flip, slot=args.slot,
                                        map_id=map_id, layout_id=layout_id)
        report = {'schema': 1, 'map_id': map_id, 'layout_id': layout_id, 'slot': args.slot, 'flip': args.flip,
                  'actor': asdict(actor) if actor else None, 'required_source': args.required_source,
                  'required': {'status': 'native_actor_unavailable', 'best': None, 'candidates': []},
                  'alternates': None}
        if actor is not None:
            world = load_local_world(map_id, data_dir=args.data_dir, source_root=args.source_root)
            for key, allowed in (('required', required), ('alternates', alternates)):
                if not allowed:
                    continue
                ranking = rank_aircraft_approaches(world, actor, layout_id, approaches,
                                                  allowed_sources=allowed, max_walk_ft=args.walk_limit_ft)
                report[key] = {**asdict(ranking), 'best': asdict(ranking.best) if ranking.best else None}
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, allow_nan=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
