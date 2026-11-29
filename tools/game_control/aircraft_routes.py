"""Rank reviewed aircraft staging points from a bound on-foot observation.

Results describe the static map and a bounded walk search. A runner must still
read the current vacant native pilot seat before proposing a boarding input.
"""

from dataclasses import dataclass
from math import dist

from .boarding_route import WalkingActor, _point, preflight_approach
from .world import XYZ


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
