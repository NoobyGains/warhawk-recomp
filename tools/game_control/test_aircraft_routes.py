from dataclasses import replace
from types import SimpleNamespace
import unittest

from .aircraft_routes import AircraftApproach, rank_aircraft_approaches
from .boarding_route import WalkingActor
from .world import Route, RouteLeg


class World:
    map_id = 'multi02'
    has_navigation = has_collision = True

    def __init__(self):
        self.goals = []

    def project_spawn(self, position):
        return SimpleNamespace(waypoint=position)

    def route(self, a, b, **_):
        self.goals.append(b)
        if b == (8, 0, 0):
            return None
        if b == (10, 0, 0):
            points = (a, (0, 9, 0), (10, 9, 0), b)
        else:
            points = (a, b)
        mode = 'ladder' if b == (9, 0, 0) else 'walk'
        legs = tuple(RouteLeg(p, q, mode) for p, q in zip(points, points[1:]))
        return Route(self.map_id, points, legs, 1, 7, 7)

    def ground_height(self, point, *, max_drop_ft):
        return 0.0 if point[2]-max_drop_ft <= 0 <= point[2] else None

    def line_of_sight(self, start, end):
        return not (start[0] < 5 <= end[0] and abs(start[1]) < 4)


class AircraftRouteTests(unittest.TestCase):
    actor = WalkingActor(1, 100, 1, (0x10000, 4, 2, 0, 1), 'multi02', (0, 0, 0), 0)

    def approach(self, source, x, y=0, *, map_id='multi02', layout_id='tdm1'):
        return AircraftApproach(map_id, layout_id, source, (x, y, 0))

    def test_filters_exact_experiment_scope_before_search(self):
        world = World()
        close = self.approach('close-off-scope', 4)
        goal = self.approach('reviewed-selected-craft', 0, 12)
        wrong = self.approach(goal.source, 1, layout_id='tdm2')
        report = rank_aircraft_approaches(world, self.actor, 'tdm1', (close, goal, wrong),
                                        allowed_sources=[goal.source], max_candidates=1)
        self.assertEqual(world.goals, [goal.feet])
        self.assertEqual(report.best.approach, goal)
        self.assertEqual(report.best.grid_clearance_cells, 1)
        self.assertEqual({r.status for r in report.candidates},
                         {'static_walk_ready', 'wrong_map_or_layout', 'outside_experiment_scope'})

    def test_ranks_accepted_routes_by_distance_walked(self):
        detour = self.approach('near-by-air', 10)
        straight = self.approach('shorter-walk', 0, 12)
        result = rank_aircraft_approaches(World(), self.actor, 'tdm1', (detour, straight))
        self.assertEqual([r.approach for r in result.candidates], [straight, detour])
        self.assertEqual(result.candidates[1].length_ft, 28)
        self.assertFalse(result.candidates[1].direct_clear)

    def test_unknown_and_nonwalk_are_separate_from_outside_budget(self):
        world = World()
        choices = (self.approach('missing', 8), self.approach('ladder', 9), self.approach('outside', 50),
                   self.approach('unsearched', 0, 15))
        result = rank_aircraft_approaches(world, self.actor, 'tdm1', choices, max_walk_ft=30, max_candidates=2)
        self.assertIsNone(result.best)
        self.assertEqual({r.status for r in result.candidates},
                         {'route_unresolved', 'non_walk_route', 'candidate_budget_unresolved', 'outside_walk_budget'})

    def test_on_staging_point_needs_no_walk_and_wrong_map_is_refused(self):
        world = World()
        here = self.approach('this-staging-point', 0)
        result = rank_aircraft_approaches(world, self.actor, 'tdm1', (here, here))
        self.assertEqual(result.best.length_ft, 0)
        self.assertEqual(len(result.candidates), 1)
        self.assertFalse(world.goals)
        wrong = rank_aircraft_approaches(world, replace(self.actor, map_id='multi01'), 'tdm1', (here,))
        self.assertEqual(wrong.status, 'invalid_actor_context')


if __name__ == '__main__':
    unittest.main()
