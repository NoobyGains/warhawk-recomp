import unittest

from .approach_budget import ApproachBudget, FirstRoundClock
from .duel import read_pair
from .test_duel import sample


def clock_row(seq, flip, *, live, game_ms, monotonic_us):
    return dict(schema=1, kind='sample', seq=seq, flip=flip, round_live=live,
                round_phase=11 if live else 4, match_mode=0, game_ms=game_ms, monotonic_us=monotonic_us)


class FirstRoundClockTests(unittest.TestCase):
    def setUp(self):
        self.clock = FirstRoundClock()
        self.clock.feed(clock_row(1, 1, live=False, game_ms=2_000, monotonic_us=8_000))
        self.clock.feed(clock_row(2, 2, live=True, game_ms=2_000, monotonic_us=10_000))

    def test_uses_earlier_of_guest_and_monotonic_deadlines(self):
        self.assertEqual(self.clock.remaining, 600)
        self.clock.feed(clock_row(3, 3, live=True, game_ms=302_000, monotonic_us=320_010_000))
        self.assertEqual(self.clock.remaining, 280)
        self.clock.feed(clock_row(4, 4, live=True, game_ms=332_000, monotonic_us=321_010_000))
        self.assertEqual(self.clock.remaining, 270)

    def test_accepts_ordered_events_on_their_sample_flip(self):
        self.clock.feed(dict(schema=1, kind='pistol_shot', seq=3, flip=2))
        self.clock.feed(clock_row(4, 3, live=True, game_ms=3_000, monotonic_us=1_010_000))
        self.assertEqual(self.clock.remaining, 599)

    def test_phase_exit_is_latched_across_later_rounds(self):
        self.clock.feed(clock_row(3, 3, live=False, game_ms=3_000, monotonic_us=1_010_000))
        self.clock.feed(clock_row(4, 4, live=True, game_ms=4_000, monotonic_us=2_010_000))
        self.assertIsNone(self.clock.remaining)

    def test_partial_prefix_gap_and_guest_clock_reset_fail_closed(self):
        late = FirstRoundClock()
        late.feed(clock_row(8, 8, live=True, game_ms=2_000, monotonic_us=10_000))
        self.assertIsNone(late.remaining)
        self.clock.feed(clock_row(3, 3, live=True, game_ms=1_000, monotonic_us=1_010_000))
        self.assertIsNone(self.clock.remaining)
        gap = FirstRoundClock()
        gap.feed(clock_row(1, 1, live=False, game_ms=2_000, monotonic_us=8_000))
        gap.feed(clock_row(3, 2, live=True, game_ms=2_000, monotonic_us=10_000))
        self.assertIsNone(gap.remaining)


class ApproachBudgetTests(unittest.TestCase):
    def setUp(self):
        self.budget = ApproachBudget()

    def walk(self, at, before, after, *, pawn=None, other_motion=0):
        flip = int(at * 20)
        start, end = sample(flip), sample(flip + 1)
        start['players'][1]['position'][0] = before
        end['players'][1]['position'][0] = after
        end['players'][0]['position'][1] = other_motion
        if pawn is not None:
            end['players'][1]['pawn_id'] = pawn
        previous, current = read_pair(start, camera_flip=flip), read_pair(end, camera_flip=flip + 1)
        self.budget.verified_walk(at, previous, current, port=2)
        return current

    def check(self, pair, *, now=270, elapsed=270, observed_at=268, remaining=300):
        return self.budget.stop_reason(now=now, elapsed=elapsed, pair=pair,
                                       observed_at=observed_at, round_remaining=remaining)

    def test_recent_same_pair_closure_can_extend_the_checkpoint(self):
        self.walk(248, 185, 171)
        pair = self.walk(256, 171, 165)
        self.assertIsNone(self.check(pair))
        self.assertIn('progress', self.check(pair, now=305, observed_at=304))

    def test_walks_with_net_oscillation_and_rotation_cannot_extend(self):
        self.walk(248, 185, 171)
        self.walk(255, 171, 164)
        self.walk(260, 164, 184)
        pair = self.walk(268, 184, 184)
        self.assertIn('progress', self.check(pair))

    def test_identity_change_and_independent_opponent_motion_do_not_count(self):
        self.walk(248, 185, 171)
        self.walk(256, 171, 160, other_motion=7)
        pair = self.walk(267, 160, 145, pawn=231)
        self.assertIn('progress', self.check(pair))

    def test_freshness_clock_reserve_and_absolute_limit_are_independent(self):
        self.walk(248, 185, 171)
        pair = self.walk(256, 171, 165)
        self.assertIsNone(self.check(None, elapsed=269))
        self.assertIn('fresh', self.check(pair, observed_at=265))
        for remaining in (None, 16, float('nan'), float('inf')):
            with self.subTest(remaining=remaining):
                self.assertIn('round', self.check(pair, remaining=remaining))
        self.assertIn('absolute', self.check(pair, elapsed=420))

    def test_invalid_host_times_do_not_extend_the_checkpoint(self):
        self.walk(248, 185, 171)
        pair = self.walk(256, 171, 165)
        self.assertIn('clock', self.check(pair, now=float('nan')))
        self.assertIn('clock', self.check(pair, elapsed=-1))
        self.assertIn('fresh', self.check(pair, observed_at='268'))
