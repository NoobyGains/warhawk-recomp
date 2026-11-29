"""Deterministic assertions over normalized game evidence."""

import unittest

from tools.game_control.proof import prove


def event(kind, flip, *, run='test', round='r1', actor=None, target=None, **payload):
    return {'kind': kind, 'run': run, 'round': round, 'flip': flip,
            'actor': actor, 'target': target, 'payload': payload}


def health(flip, value, *, life='p2-life', actor='p2', **scope):
    return event('health', flip, actor=actor, life=life, value=value, **scope)


def motion(flip, position, *, role='ground_driver', airborne=False,
           life='p1-life', entity='vehicle-1', **scope):
    return event('motion', flip, actor='p1', life=life, entity=entity,
                 role=role, airborne=airborne, position=position, **scope)


def coverage(outcome, *, actor=None, target=None, first=11, last=20):
    return event('coverage', last, actor=actor, target=target, outcome=outcome,
                 complete=True, from_flip=first)


class ProofTests(unittest.TestCase):
    def prove(self, events, outcome, **scope):
        return prove(events, outcome, run='test', **({'round': 'r1'} | scope))

    def test_health_lost_by_same_actor_on_same_life_in_order(self):
        events = [health(13, 30), health(11, 100), health(12, 90, actor='p1')]
        self.assertIs(self.prove(events, 'health_loss', actor='p2'), True)

    def test_stale_health_cannot_supply_baseline(self):
        events = [health(10, 100), health(18, 20), coverage('health_loss', actor='p2')]
        self.assertIsNone(self.prove(events, 'health_loss', actor='p2', after_flip=10, through_flip=20))

    def test_respawn_and_new_life_cannot_supply_damage(self):
        cases = [
            [health(11, 100), health(18, 10, life='p2-next-life')],
            [health(11, 100), event('respawn', 15, actor='p2'), health(18, 10)],
            [health(15, 100), event('respawn', 15, actor='p2'), health(18, 10)],
        ]
        for observations in cases:
            with self.subTest(observations=observations):
                self.assertIsNone(self.prove(observations, 'health_loss', actor='p2'))

    def test_health_is_not_compared_across_runs_rounds_or_players(self):
        for second in (health(18, 20, round='r2'), health(18, 20, run='old'), health(18, 20, actor='p1')):
            with self.subTest(second=second):
                self.assertIsNone(self.prove([health(11, 100), second], 'health_loss', actor='p2'))

    def test_conflicting_same_flip_can_neither_prove_nor_bridge_health(self):
        events = [health(11, 100), health(13, 100), health(13, 10), health(14, 80)]
        self.assertIsNone(self.prove(events, 'health_loss', actor='p2'))
        self.assertIsNone(self.prove(reversed(events), 'health_loss', actor='p2'))

    def test_health_no_drop_requires_valid_pair_and_bounded_coverage(self):
        events = [health(11, 90), health(18, 90), coverage('health_loss', actor='p2')]
        self.assertIsNone(self.prove(events, 'health_loss', actor='p2'))
        self.assertIs(self.prove(events, 'health_loss', actor='p2', after_flip=10, through_flip=20), False)

    def test_covered_health_remains_unknown_with_unreadable_or_conflicting_samples(self):
        baseline = [health(11, 100), health(12, 100)]
        for gap in ([health(13, None)], [health(13, 100), health(13, 10)],
                    [dict(health(13, 100), payload=None)]):
            with self.subTest(gap=gap):
                events = [*baseline, *gap, health(14, 10), health(15, 10), coverage('health_loss', actor='p2')]
                self.assertIsNone(self.prove(events, 'health_loss', actor='p2', after_flip=10, through_flip=20))
                events.append(health(16, 5))
                self.assertIs(self.prove(events, 'health_loss', actor='p2', after_flip=10, through_flip=20), True)

    def test_covered_motion_remains_unknown_across_unknown_contact(self):
        events = [motion(11, [0, 0, 0]), motion(12, [0, 0, 0]),
                  motion(13, [0, 0, 0], airborne=None), motion(14, [50, 0, 0]),
                  motion(15, [50, 0, 0]), coverage('drive', actor='p1')]
        self.assertIsNone(self.prove(events, 'drive', actor='p1', after_flip=10, through_flip=20))

    def test_kill_requires_exact_credited_pair(self):
        events = [event('kill', 12, actor='p1', target='p2', credited=True)]
        self.assertIs(self.prove(events, 'kill', actor='p1', target='p2'), True)
        self.assertIsNone(self.prove(events, 'kill', actor='p2', target='p1'))

    def test_kill_does_not_follow_fire_suicide_death_or_score_alone(self):
        events = [event('input', 11, actor='p1', action='fire'),
                  event('death', 13, actor='p2'),
                  event('kill', 13, actor='p2', target='p2', credited=True),
                  event('kill', 14, actor='p1', target='p2', credited=False),
                  event('score', 15, actor='p1', kills=1)]
        self.assertIsNone(self.prove(events, 'kill', actor='p1', target='p2'))

    def test_stale_kill_and_different_round_do_not_prove_current_kill(self):
        events = [event('kill', 10, actor='p1', target='p2', credited=True),
                  event('kill', 12, actor='p1', target='p2', round='r2', credited=True),
                  event('kill', 21, actor='p1', target='p2', credited=True)]
        self.assertIsNone(self.prove(events, 'kill', actor='p1', target='p2', after_flip=10, through_flip=20))

    def test_named_partial_round_is_read_after_an_earlier_round_start(self):
        old_start = event('round_start', 5, round='r0', ordinal=1)
        kill = event('kill', 12, actor='p1', target='p2', credited=True)
        self.assertIs(self.prove([old_start, kill], 'kill', actor='p1', target='p2'), True)
        self.assertIsNone(self.prove([old_start, kill], 'kill', round=None, actor='p1', target='p2'))
        self.assertIsNone(self.prove([old_start, dict(kill, run='elsewhere')], 'kill', actor='p1', target='p2'))

    def test_partial_round_rejects_observed_overlap_and_subsequent_round(self):
        kill = event('kill', 20, actor='p1', target='p2', credited=True)
        actor = {'actor': 'p1', 'target': 'p2'}
        for earlier in ([event('round_start', 20, round='r0', ordinal=1)],
                        [event('round_start', 5, round='r0', ordinal=1),
                         event('round_end', 22, round='r0', reason='time')],
                        [health(10, 100), event('round_start', 15, round='r2', ordinal=2)]):
            with self.subTest(earlier=earlier):
                self.assertIsNone(self.prove([*earlier, kill], 'kill', **actor))

    def test_partial_round_cannot_use_coverage_over_another_round_start(self):
        events = [event('round_start', 11, round='r0', ordinal=1), health(12, 100),
                  coverage('kill', actor='p1', target='p2')]
        self.assertIsNone(self.prove(events, 'kill', actor='p1', target='p2', after_flip=10, through_flip=20))

    def test_no_kill_can_be_conclusive_with_complete_matching_coverage(self):
        events = [coverage('kill', actor='p1', target='p2')]
        self.assertIs(self.prove(events, 'kill', actor='p1', target='p2', after_flip=10, through_flip=20), False)
        self.assertIsNone(self.prove(events, 'kill', actor='p1', target='p3', after_flip=10, through_flip=20))

    def test_first_round_time_and_score_completion(self):
        start = event('round_start', 5, ordinal=1)
        for reason in ('time', 'score'):
            with self.subTest(reason=reason):
                events = [event('round_end', 20, reason=reason), start]
                self.assertIs(self.prove(events, 'round_complete', round=None), True)

    def test_first_round_needs_start_and_its_own_end(self):
        later = [event('round_start', 30, round='r2', ordinal=2),
                 event('round_end', 35, round='r2', reason='time')]
        self.assertIsNone(self.prove(later, 'round_complete', round=None))
        first_and_later = [event('round_start', 5, ordinal=1), *later]
        self.assertIsNone(self.prove(first_and_later, 'round_complete', round=None))
        self.assertIsNone(self.prove(first_and_later, 'round_complete', round='r2'))

    def test_aborted_round_is_failed_and_later_results_do_not_override_it(self):
        events = [event('round_start', 5, ordinal=1), event('round_end', 15, reason='aborted'),
                  event('round_end', 20, reason='time')]
        self.assertIs(self.prove(events, 'round_complete'), False)
        self.assertIsNone(self.prove(events, 'round_complete', after_flip=15))

    def test_first_round_cannot_end_after_a_different_round_has_started(self):
        events = [event('round_start', 5, ordinal=1),
                  event('round_start', 15, round='r2', ordinal=2),
                  event('round_end', 20, reason='time'),
                  event('kill', 20, actor='p1', target='p2', credited=True)]
        self.assertIsNone(self.prove(events, 'round_complete'))
        self.assertIsNone(self.prove(events, 'kill', actor='p1', target='p2'))

    def test_reused_round_id_cannot_bridge_state_or_claim_first_round_end(self):
        events = [event('round_start', 5, ordinal=1), health(11, 100),
                  event('round_start', 15, ordinal=2), health(18, 10),
                  event('round_end', 20, reason='time')]
        self.assertIsNone(self.prove(events, 'round_complete'))
        self.assertIsNone(self.prove(events, 'health_loss', actor='p2'))

    def test_ground_drive_requires_driver_and_horizontal_vehicle_movement(self):
        start = motion(11, [1, 2, 3])
        self.assertIs(self.prove([start, motion(15, [4, 6, 3])], 'drive', actor='p1'), True)
        self.assertIsNone(self.prove([start, motion(15, [1, 2, 10])], 'drive', actor='p1'))
        self.assertIsNone(self.prove([start, motion(15, [4, 6, 3], entity='vehicle-2')], 'drive', actor='p1'))

    def test_flight_requires_airborne_pilot_and_altitude_change(self):
        start = motion(11, [1, 2, 3], role='aircraft_pilot', airborne=True)
        airborne = motion(15, [5, 6, 7], role='aircraft_pilot', airborne=True)
        taxi = motion(15, [5, 6, 7], role='aircraft_pilot', airborne=False)
        level = motion(15, [5, 6, 3], role='aircraft_pilot', airborne=True)
        self.assertIs(self.prove([start, airborne], 'flight', actor='p1'), True)
        self.assertIsNone(self.prove([start, taxi], 'flight', actor='p1'))
        self.assertIsNone(self.prove([start, level], 'flight', actor='p1'))

    def test_airborne_motion_retains_subthreshold_samples_in_one_segment(self):
        # Run 223 pilot trace, already airborne turn interval. Only z is relevant here.
        heights = [(8242, 234.74742), (8251, 234.75114), (8260, 234.7896),
                   (8269, 234.9598), (8278, 235.23999), (8290, 235.52702), (8302, 235.8237)]
        events = [motion(flip, [0, 0, z], role='aircraft_pilot', airborne=True) for flip, z in heights]
        self.assertIs(self.prove(events, 'flight', actor='p1', after_flip=8241, through_flip=8302), True)

    def test_ground_motion_retains_subthreshold_samples_in_one_segment(self):
        events = [motion(11 + i, [x, 0, 0]) for i, x in enumerate((0.0, 0.4, 0.8, 1.2))]
        self.assertIs(self.prove(events, 'drive', actor='p1'), True)

    def test_cumulative_motion_cannot_cross_a_spawn_vehicle_or_contact_boundary(self):
        def airborne(flip, z, **fields):
            return motion(flip, [0, 0, z], role='aircraft_pilot', **({'airborne': True} | fields))

        start = [airborne(11, 1.0), airborne(12, 1.4)]
        cases = [
            [event('respawn', 13, actor='p1'), airborne(14, 1.8), airborne(15, 2.2)],
            [airborne(14, 1.8, entity='new-vehicle'), airborne(15, 2.2, entity='new-vehicle')],
            [airborne(13, 1.6, airborne=False), airborne(14, 1.8), airborne(15, 2.2)],
            [motion(13, [0, 0, 1.6], role='aircraft_pilot', airborne=None),
             airborne(14, 1.8), airborne(15, 2.2)],
        ]
        for tail in cases:
            with self.subTest(tail=tail):
                self.assertIsNone(self.prove([*start, *tail], 'flight', actor='p1'))

    def test_repeated_position_noise_does_not_accumulate_into_motion(self):
        events = [motion(11 + i, [0, 0, z], role='aircraft_pilot', airborne=True)
                  for i, z in enumerate((1.0, 1.4, 1.0, 1.4, 1.0, 1.4))]
        self.assertIsNone(self.prove(events, 'flight', actor='p1'))

    def test_on_foot_altitude_movement_is_not_flight(self):
        events = [motion(11, [1, 2, 3], role='on_foot', airborne=True),
                  motion(15, [5, 6, 7], role='on_foot', airborne=True),
                  coverage('flight', actor='p1')]
        self.assertIs(self.prove(events, 'flight', actor='p1', after_flip=10, through_flip=20), False)

    def test_motion_events_cannot_cross_observed_role_change_round_or_end(self):
        start = motion(11, [1, 2, 3], role='aircraft_pilot', airborne=True)
        later = motion(15, [5, 6, 7], role='aircraft_pilot', airborne=True)
        foot = motion(13, [4, 5, 6], role='on_foot')
        result = event('round_end', 13, reason='time')
        self.assertIsNone(self.prove([start, foot, later], 'flight', actor='p1'))
        self.assertIsNone(self.prove([start, result, later], 'flight', actor='p1'))
        self.assertIsNone(self.prove([start, dict(later, round='r2')], 'flight', actor='p1'))


if __name__ == '__main__':
    unittest.main()
