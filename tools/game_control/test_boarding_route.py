import math
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from . import boarding_route
from .boarding_route import (PadGoal, main, nearest_pad_route, nearest_spawn, observed_right_rate,
                             preflight_approach, propose_walk, sampled_static_walk, steer, walking_actor)
from .world import Route, RouteLeg


class Floor:
    has_collision = True
    map_id = 'multi02'

    def __init__(self, *, wall=False, gap=False, offset_wall=False):
        self.wall = wall
        self.gap = gap
        self.offset_wall = offset_wall

    def ground_height(self, point, *, max_drop_ft):
        x, _, ceiling = point
        if self.gap and 4 <= x <= 6:
            return None
        z = min(2, x / 4)
        return z if ceiling - max_drop_ft <= z <= ceiling else None

    def line_of_sight(self, start, end):
        return not (start[0] < 5 <= end[0] and (self.wall or (self.offset_wall and start[1] > 1)))


def observed_frame(flip=20, *, slots=(0, 1, 2)):
    return dict(schema=1, flip=flip, game_ms=50 * flip, round_live=True, round_phase=11,
                players=[dict(slot=slot, pawn_id=0x10000+slot*4, life_epoch=1,
                              state='present', alive=True, health=100, network_slot=slot+4,
                              pad_port=(slot+1) % 4, deaths=0, mounted=False, vehicle=None,
                              position=[0, 0, 0], camera_yaw_rad=-math.pi/2) for slot in slots])


class BoardingRouteTests(unittest.TestCase):
    def test_spawn_filters_height_before_xy(self):
        upper = {'x': 0, 'y': 0, 'z': 15}
        lower = {'x': 1, 'y': 0, 'z': 0}
        self.assertIs(nearest_spawn((0, 0, 0), [upper, lower]), lower)
        self.assertIsNone(nearest_spawn((0, 0, 40), [upper, lower]))
        self.assertIsNone(nearest_spawn((0, 0, 0), [lower, dict(lower)]))

    def test_facing_gap_requests_turn_at_both_error_signs(self):
        for error in (-13, -11, 10, 12):
            with self.subTest(error=error):
                decision = steer((0, 0, 0), (0, 0, 0), 0, tolerance_ft=3,
                                 facing_deg=90 + error, right_deg_per_report=-1)
                self.assertEqual(decision.kind, 'turn')
                self.assertEqual(decision.turn_stick, 255 if error < 0 else 0)
        self.assertEqual(steer((0, 0, 0), (0, 0, 0), 0, tolerance_ft=3, facing_deg=99).kind, 'arrived')

    def test_wrong_deck_is_never_arrival(self):
        self.assertEqual(steer((0, 0, 15), (0, 0, 0), 0, tolerance_ft=3).kind, 'unavailable')

    def test_calibration_rejects_idle_and_handles_wrap(self):
        pulse = steer((0, 0, 0), (10, 0, 0), 0, tolerance_ft=3)
        self.assertEqual(pulse.turn_stick, 255)
        self.assertIsNone(observed_right_rate(1, 1, pulse))
        measured = observed_right_rate(math.radians(175), math.radians(-173), pulse)
        self.assertAlmostEqual(measured, 1)

    def test_forward_pulse_is_bounded(self):
        decision = steer((0, 0, 0), (50, 0, 1), -math.pi / 2, tolerance_ft=3)
        self.assertEqual((decision.kind, decision.reports), ('walk', 26))

    def test_sampled_climb_and_unsupported_gap(self):
        self.assertTrue(sampled_static_walk(Floor(), (0, 0, 0), (10, 0, 2)))
        self.assertFalse(sampled_static_walk(Floor(gap=True), (0, 0, 0), (10, 0, 2)))

    def test_static_wall_and_side_obstacle_reject_shortcut(self):
        for world in (Floor(wall=True), Floor(offset_wall=True)):
            self.assertFalse(sampled_static_walk(world, (0, 0, 0), (10, 0, 2)))

    def test_missing_or_unbounded_candidate_is_distinct(self):
        self.assertIsNone(sampled_static_walk(Floor(), (0, 0, 0), (161, 0, 2)))
        unavailable = Floor()
        unavailable.has_collision = False
        self.assertIsNone(sampled_static_walk(unavailable, (0, 0, 0), (10, 0, 2)))

    def test_replans_to_alternate_pad_without_dropping(self):
        start = (0, 0, 0)
        pads = (PadGoal('unreachable', (1, 0, 0)), PadGoal('drop', (2, 0, 0)),
                PadGoal('alternate_zone', (3, 0, 0)))

        def route(a, b, **options):
            self.assertEqual(options['max_expand'], 20)
            if b == pads[0].feet:
                return None
            mode = 'drop' if b == pads[1].feet else 'walk'
            return Route('test', (a, b), (RouteLeg(a, b, mode),), 1, 5, 5)

        world = SimpleNamespace(project_spawn=lambda p: SimpleNamespace(waypoint=p), route=route)
        selected, _ = nearest_pad_route(world, start, pads, max_expand=20)
        self.assertEqual(selected, pads[2])

    def test_missing_attachment_stops_before_search(self):
        world = SimpleNamespace(project_spawn=lambda p: SimpleNamespace(waypoint=None))
        self.assertIsNone(nearest_pad_route(world, (0, 0, 0), ()))

    def test_ladder_requires_explicit_opt_in(self):
        def route(a, b, **options):
            return Route('test', (a, b), (RouteLeg(a, b, 'ladder'),), 1, 5, 5)

        world = SimpleNamespace(project_spawn=lambda p: SimpleNamespace(waypoint=p), route=route)
        pads = (PadGoal('ladder', (0, 0, 20)),)
        self.assertIsNone(nearest_pad_route(world, (0, 0, 0), pads))
        self.assertIsNotNone(nearest_pad_route(world, (0, 0, 0), pads, allow_ladders=True))

    def test_feedback_routes_independently_bound_pad_in_two_and_three_player_rosters(self):
        for slots in ((0, 2), (0, 1, 2), (0, 1, 2, 3)):
            with self.subTest(slots=slots):
                actor = walking_actor(observed_frame(slots=slots), slot=2, map_id='multi02')
                self.assertEqual(actor.pad_port, 3)
                walk = propose_walk(Floor(), actor, (10, 0, 2))
                self.assertEqual((walk.action, walk.command.sticks), ('walk', (128, 0, 128, 128)))
                self.assertIs(walk.corridor_clear, True)

    def test_feedback_rejects_duplicate_pad_and_stale_or_replaced_life(self):
        before = walking_actor(observed_frame(), slot=2, map_id='multi02')
        pending = observed_frame(21)
        self.assertIsNotNone(walking_actor(pending, slot=2, map_id='multi02', previous=before))
        for change in ({'life_epoch': 2}, {'pad_port': 2}, {'mounted': True}):
            candidate = observed_frame(21)
            candidate['players'][2].update(change)
            self.assertIsNone(walking_actor(candidate, slot=2, map_id='multi02', previous=before))
        self.assertIsNone(walking_actor(observed_frame(), slot=2, map_id='multi02', previous=before))

    def test_feedback_turns_in_place_and_refuses_blocked_walk(self):
        actor = walking_actor(observed_frame(), slot=2, map_id='multi02')
        decision = propose_walk(Floor(wall=True), actor, (10, 0, 2))
        self.assertEqual((decision.action, decision.command), ('blocked', None))
        turn = propose_walk(Floor(), actor, (0, 0, 0), facing_deg=11, right_deg_per_report=-1)
        self.assertEqual((turn.action, turn.command.sticks), ('turn', (128, 128, 0, 128)))

    def test_cli_exact_flip_and_output(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'observer.jsonl'
            path.write_text(json.dumps(observed_frame()) + '\n', encoding='utf8')
            for flip, action in ((20, 'walk'), (21, 'unavailable')):
                out = io.StringIO()
                with patch.object(boarding_route, 'load_local_world', return_value=Floor()), redirect_stdout(out):
                    main([str(path), '--flip', str(flip), '--slot', '2', '--map', 'multi02',
                          '--waypoint', '10', '0', '2'])
                output = json.loads(out.getvalue())
                self.assertEqual((output['flip'], output['action']), (flip, action))
                self.assertEqual(output['pad_port'], 3 if flip == 20 else None)
                self.assertEqual(output['planned_line'] is not None, flip == 20)

    def test_preflight_keeps_clear_detour_when_direct_chord_hits_wall(self):
        class DetourFloor(Floor):
            def line_of_sight(self, a, b):
                return not (a[0] < 5 <= b[0] and abs(a[1]) <= 2)

            def route(self, a, b, **kwargs):
                points = (a, (0, 4, 0), (10, 4, 2), b)
                legs = tuple(RouteLeg(u, v, 'walk') for u, v in zip(points, points[1:]))
                return Route(self.map_id, points, legs, 1, 1, 1)

        result = preflight_approach(DetourFloor(), (0, 0, 0), (10, 0, 2))
        self.assertEqual((result.status, result.direct_clear), ('clear_walk', False))
        self.assertEqual(result.waypoints[1:3], ((0, 4, 0), (10, 4, 2)))

    def test_preflight_fails_if_graph_leg_or_exact_endpoint_seam_is_blocked(self):
        floor = Floor(wall=True)
        for mode, status in (('walk', 'blocked_walk'), ('drop', 'non_walk_route')):
            floor.route = lambda a, b, **_: Route(floor.map_id, (a, b), (RouteLeg(a, b, mode),), 1, 1, 1)
            self.assertEqual(preflight_approach(floor, (0, 0, 0), (10, 0, 2)).status, status)
        floor.route = lambda a, b, **_: Route(floor.map_id, ((6, 0, 1.5), b), (), 1, 1, 1)
        result = preflight_approach(floor, (0, 0, 0), (10, 0, 2))
        self.assertEqual((result.status, result.blocked_leg), ('blocked_walk', 0))
