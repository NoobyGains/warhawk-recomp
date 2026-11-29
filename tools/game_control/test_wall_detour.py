import unittest
from dataclasses import replace

from .wall_detour import FootPose, WallFace, verify_wall_detour


WALL = WallFace(((0, 0), (0, 4)), (0, 6), frozenset({42}))
PATH = [(-3, 2, 0), (-2, 3, 0), (-1, 4, 0), (-1, 6, 0), (1, 6, 0),
        (2, 5, 0), (2, 3, 0), (3, 2, 0)]


def poses(points):
    return [FootPose(i, i*32, (11, 1, 2), p) for i,p in enumerate(points, 1)]


def wall_hit(start, end):
    if start[0]*end[0] > 0 or start[0] == end[0]:
        return None
    frac = start[0] / (start[0] - end[0])
    y, z = (a+frac*(b-a) for a,b in zip(start[1:], end[1:]))
    return (frac, 42) if 0 <= y <= 4 and 0 <= z <= 6 else None


class WallDetourTests(unittest.TestCase):
    def test_finite_wall_detour(self):
        evidence = verify_wall_detour(poses(PATH), WALL, wall_hit)
        self.assertEqual(evidence.status, 'observed_static_detour')
        self.assertEqual(evidence.direct_hit, (3.0, 42))
        self.assertEqual(evidence.crossing_flips, (4,5))
        self.assertEqual(evidence.crossing, (0,6,0))
        self.assertEqual(evidence.beyond_end_ft, 2)
        self.assertEqual(evidence.max_lateral_ft, 4)
        self.assertGreater(evidence.walk_ft, evidence.direct_ft)

    def test_clear_chord_is_not_a_wall_detour(self):
        self.assertEqual(verify_wall_detour(poses(PATH), WALL, lambda *_: None).status,
                         'direct_chord_not_blocked_by_wall')

    def test_short_walk_with_visibility_change_can_remain_on_one_side(self):
        self.assertEqual(verify_wall_detour(poses(PATH[:4]), WALL, wall_hit).status,
                         'no_opposite_side_endpoints')

    def test_walk_too_close_to_end_does_not_pass(self):
        shallow = [(-3, 2, 0), (-2, 3, 0), (-1, 4, 0), (-1, 4.5, 0), (1, 4.5, 0),
                   (2, 4, 0), (2, 3, 0), (3, 2, 0)]
        self.assertEqual(verify_wall_detour(poses(shallow), WALL, wall_hit).status,
                         'crossing_does_not_clear_wall_end')

    def test_pose_gap_and_replacement_actor_break_evidence(self):
        steps = poses(PATH)
        self.assertEqual(verify_wall_detour(steps[:3]+steps[4:], WALL, wall_hit).status,
                         'discontinuous_samples')
        changed = steps[:4]+[replace(steps[4], binding=(12,1,2))]+steps[5:]
        self.assertEqual(verify_wall_detour(changed, WALL, wall_hit).status, 'identity_changed')

    def test_binding_requires_real_identifiers_and_accepts_zero_roster_slot(self):
        for binding in ((0, 0, 0), (None, 0, 1), (True, 0, 1), (11, -1, 1), (11, 0, 5), (11, 0)):
            with self.subTest(binding=binding):
                steps = [replace(p, binding=binding) for p in poses(PATH)]
                self.assertEqual(verify_wall_detour(steps, WALL, wall_hit).status, 'invalid_binding')
        real_p1 = [replace(p, binding=(11, 0, 1)) for p in poses(PATH)]
        self.assertEqual(verify_wall_detour(real_p1, WALL, wall_hit).status, 'observed_static_detour')

    def test_game_clock_must_advance_during_the_interval(self):
        for frozen_clock in (0, 100):
            with self.subTest(clock=frozen_clock):
                steps = [replace(p, game_ms=frozen_clock) for p in poses(PATH)]
                self.assertEqual(verify_wall_detour(steps, WALL, wall_hit).status, 'invalid_clock')

    def test_direct_hit_requires_a_finite_segment_fraction(self):
        for hit in ((-1, 42), (1.01, 42), (float('nan'), 42), (float('inf'), 42), (True, 42), (0.5, True), (0.5,)):
            with self.subTest(hit=hit):
                self.assertEqual(verify_wall_detour(poses(PATH), WALL, lambda *_: hit).status, 'invalid_direct_hit')

    def test_direct_hit_must_lie_on_the_finite_wall_face(self):
        result = verify_wall_detour(poses(PATH), WALL, lambda *_: (0.25, 42))
        self.assertEqual(result.status, 'inconsistent_wall_hit')

    def test_collision_on_actual_sampled_path_rejects(self):
        def also_block_approach(a, b):
            return (0.5, 44) if a == (-2,3,2) and b == (-1,4,2) else wall_hit(a, b)
        self.assertEqual(verify_wall_detour(poses(PATH), WALL, also_block_approach).status,
                         'sampled_body_path_blocked')


if __name__ == '__main__':
    unittest.main()
