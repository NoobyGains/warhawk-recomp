import math
import unittest

from tools.game_control import duel


def sample(flip):
    return dict(schema=1, kind='sample', flip=flip, seq=flip, round_phase=11,
                round_live=True, match_mode=0, game_ms=1000 + flip * 32,
                players=[dict(slot=slot, viewport=slot, pad_port=slot, state='present',
                              pawn_id=100 + slot, network_slot=10 + 4 * slot,
                              alive=True, mounted=False, health=150,
                              position=[slot * 100, 0, 10], aim_valid=True,
                              crosshair_target=101 if slot == 0 else None,
                              target_actor_id=21 if slot == 0 else None,
                              aim_direction=[1, 0, 0]) for slot in (0, 1)])


class NativeAimTests(unittest.TestCase):
    def test_fresh_exact_target_allows_only_bound_pistol_port(self):
        old = duel.read_pair(sample(100), camera_flip=100)
        new = duel.read_pair(sample(130), camera_flip=120)
        self.assertEqual(duel.ready_to_fire(old, new), 1)

    def test_wrong_missing_or_duplicate_target_withholds_fire(self):
        old = duel.read_pair(sample(100), camera_flip=100)
        for target, actor in ((None, None), (100, 21), (101, None), (101, 22), (999, 21)):
            with self.subTest(target=target, actor=actor):
                row = sample(130)
                row['players'][0].update(crosshair_target=target, target_actor_id=actor)
                self.assertIsNone(duel.ready_to_fire(old, duel.read_pair(row, camera_flip=130)))
        self.assertIsNone(duel.ready_to_fire(old, old))

    def test_no_fire_on_round_death_mount_stale_or_control_change(self):
        old = duel.read_pair(sample(100), camera_flip=100)
        for change in (dict(round_live=False), dict(match_mode=1), dict(round_phase=12), dict(game_ms=1)):
            with self.subTest(change=change):
                self.assertIsNone(duel.ready_to_fire(old, duel.read_pair(sample(130) | change, camera_flip=130)))
        for change in (dict(pad_port=0), dict(viewport=0), dict(network_slot=10), dict(pawn_id=102),
                       dict(health=0), dict(alive=False), dict(mounted=True), dict(aim_valid=False)):
            with self.subTest(change=change):
                row = sample(130)
                row['players'][1].update(change)
                self.assertIsNone(duel.ready_to_fire(old, duel.read_pair(row, camera_flip=130)))
        self.assertIsNone(duel.read_pair(sample(130), camera_flip=81))
        self.assertIsNone(duel.read_pair(sample(130), camera_flip=179))

    def test_native_aim_vector_supplies_signed_yaw_and_pitch(self):
        row = sample(100)
        row['players'][0]['aim_direction'] = [0, -1, 0]
        pair = duel.read_pair(row, camera_flip=100)
        yaw, pitch = duel.aim_error(pair)
        self.assertAlmostEqual(yaw, 90)
        self.assertAlmostEqual(pitch, math.degrees(math.atan2(-2, 100)))

    def test_target_motion_between_observations_withholds_fire(self):
        old = duel.read_pair(sample(100), camera_flip=100)
        row = sample(130)
        row['players'][1]['position'] = [108, 0, 10]
        self.assertIsNone(duel.ready_to_fire(old, duel.read_pair(row, camera_flip=130)))


class TwoPlatforms:
    cell, F_WATER = 10, 1

    def __init__(self):
        self.points = {(0, 0, 0): (0, 0, 100), (0, 0, 1): (20, 0, 100),
                       (0, 0, 4): (120, 0, 70), (0, 0, 5): (160, 0, 70)}
        self.clear = dict.fromkeys(self.points, 1)
        self.flags = dict.fromkeys(self.points, 0)
        self.links = {self.start: self.shooter, self.target: self.other}

    start, shooter, other, target = ((0, 0, i) for i in (0, 1, 4, 5))

    def span_at(self, *point):
        return next((s for s, p in self.points.items() if p == point), None)

    def is_open(self, span):
        return span in self.points

    def wide_enough(self, span):
        return self.is_open(span)

    def centre(self, *span):
        return self.points[span]

    def neighbours(self, span):
        if span in self.links:
            yield self.links[span], 1

    def is_ladder(self, start, end):
        return False

    def is_drop(self, start, end):
        return False


class StagingTests(unittest.TestCase):
    def setUp(self):
        self.grid = TwoPlatforms()
        self.starts = tuple(self.grid.points[q] for q in (self.grid.start, self.grid.target))
        self.meeting = tuple(self.grid.points[q] for q in (self.grid.shooter, self.grid.other))

    def test_different_ground_regions_support_joint_clear_sightline_beyond_old_range(self):
        plan = duel.plan_staging(self.grid, self.starts, lambda a, b: (a, b) == self.meeting, tuple)
        self.assertIsNotNone(plan)
        self.assertEqual(tuple(leg[-1] for leg in plan.routes), self.meeting)
        self.assertAlmostEqual(plan.range_ft, math.sqrt(10_900))

    def test_unknown_visibility_never_creates_a_route(self):
        self.assertIsNone(duel.plan_staging(self.grid, self.starts, lambda a, b: None, tuple))

    def test_tighter_distance_limit_excludes_an_otherwise_valid_join(self):
        self.assertIsNone(duel.plan_staging(self.grid, self.starts, lambda a, b: (a, b) == self.meeting,
                                            tuple, max_range_ft=95))

    def test_directed_edge_cannot_be_traversed_backwards(self):
        self.grid.links = {self.grid.shooter: self.grid.start, self.grid.target: self.grid.other}
        self.assertIsNone(duel.plan_staging(self.grid, self.starts, lambda a, b: (a, b) == self.meeting, tuple))

    def test_ladders_and_water_are_not_admitted(self):
        self.grid.is_ladder = lambda a, b: b == self.grid.shooter
        self.assertIsNone(duel.plan_staging(self.grid, self.starts, lambda a, b: (a, b) == self.meeting, tuple))
        self.grid.is_ladder = lambda a, b: False
        self.grid.flags[self.grid.shooter] = self.grid.F_WATER
        self.assertIsNone(duel.plan_staging(self.grid, self.starts, lambda a, b: (a, b) == self.meeting, tuple))


if __name__ == '__main__':
    unittest.main()
