"""Proof adapter regressions and replay of the optional native emitter host fixture."""

from pathlib import Path
import os
import unittest

from tools.game_control.native_events import RoundBounds, normalize_events
from tools.game_control.observe import native_records
from tools.game_control.proof import prove


RUN = 'native-test'
FIRST = RoundBounds(run=RUN, round_id='first', start_flip=10)
PAWNS = (0x48001000, 0x48002000)
NETWORKS = (3, 17)
HOST_FIXTURE = os.environ.get('WARHAWK_OBSERVER_HOST_FIXTURE')


def native(kind, flip, **fields):
    return {'schema': 1, 'kind': kind, 'flip': flip, **fields}


def player(slot, *, value=100, **fields):
    return {'slot': slot, 'network_slot': NETWORKS[slot], 'state': 'present',
            'pawn_id': PAWNS[slot], 'health': value, 'alive': value > 0,
            'kills': 0, 'deaths': 0, 'mounted': False, **fields}


def sample(flip, *players, live=True):
    return native('sample', flip, round_live=live, players=list(players))


def credited(flip, **fields):
    return native('kill_credit', flip, **({'killer_slot': 0, 'victim_slot': 1,
                                         'killer_network_slot': 3, 'victim_network_slot': 17,
                                         'kills': 1} | fields))


def damaged(flip, **fields):
    return native('damage', flip, **({'victim_slot': 1, 'victim_pawn_id': PAWNS[1],
                                    'health_before': 100, 'health_after': 65} | fields))


class NativeProofTests(unittest.TestCase):
    def proof(self, rows, outcome, *, bounds=FIRST, qualify_motion=None, **scope):
        events = normalize_events(rows, run=RUN, bounds=bounds, qualify_motion=qualify_motion)
        return prove(events, outcome, run=RUN, **scope)

    def test_round_live_alone_has_no_run_scoped_round_id(self):
        rows = [sample(10, player(1)), sample(12, player(1, value=75))]
        self.assertEqual(normalize_events(rows, run=RUN), [])
        self.assertIsNone(self.proof(rows, 'health_loss', bounds=None, actor=1))

    def test_inconsistent_live_phase_breaks_roster_and_health(self):
        rows = [sample(10, player(0), player(1)), dict(sample(11, player(0), player(1)), round_phase=10),
                credited(11), sample(12, player(0), player(1, value=75))]
        self.assertIsNone(self.proof(rows, 'health_loss', actor=1))
        self.assertIsNone(self.proof(rows, 'kill', actor=0, target=1))

    def test_explicit_start_and_verified_end_need_observer_coverage(self):
        rows = [sample(10, player(0), player(1)), sample(20, live=False)]
        self.assertIsNone(self.proof(rows, 'round_complete'))
        for reason in ('time', 'score'):
            bounds = RoundBounds(RUN, 'first', 10, 20, reason)
            self.assertIs(self.proof(rows, 'round_complete', bounds=bounds), True)
            self.assertIsNone(self.proof(rows[:1], 'round_complete', bounds=bounds))
            still_live = [rows[0], sample(20, player(0), player(1))]
            self.assertIsNone(self.proof(still_live, 'round_complete', bounds=bounds))

    def test_round_bounds_cannot_include_a_second_live_segment(self):
        rows = [sample(10, player(1)), sample(14, live=False),
                sample(16, player(1, value=25)), sample(20, live=False)]
        bounds = RoundBounds(RUN, 'first', 10, 20, 'time')
        self.assertIsNone(self.proof(rows, 'round_complete', bounds=bounds))
        self.assertIsNone(self.proof(rows, 'health_loss', bounds=bounds, actor=1))

    def test_raw_and_bounds_run_bindings_and_clock_reset_fail_closed(self):
        with self.assertRaisesRegex(ValueError, 'different run'):
            normalize_events([dict(sample(10, player(1)), run='old')], run=RUN, bounds=FIRST)
        with self.assertRaisesRegex(ValueError, 'different run'):
            normalize_events([], run='old', bounds=FIRST)
        with self.assertRaisesRegex(ValueError, 'nondecreasing'):
            self.proof([sample(11, player(1)), sample(10, player(1))], 'health_loss', actor=1)
        readings = [dict(sample(10, player(1)), seq=15), dict(sample(11, player(1)), seq=1)]
        with self.assertRaisesRegex(ValueError, 'sequence'):
            self.proof(readings, 'health_loss', actor=1)
        with self.assertRaisesRegex(ValueError, 'one sample'):
            self.proof([sample(10, player(1)), sample(10, player(1, value=42))], 'health_loss', actor=1)

    def test_snapshot_health_loss_preserves_life_and_scoped_freshness(self):
        rows = [sample(10, player(1)), sample(12, player(1, value=75))]
        self.assertIs(self.proof(rows, 'health_loss', actor=1), True)
        self.assertIsNone(self.proof(rows, 'health_loss', actor=0))
        self.assertIsNone(self.proof(rows, 'health_loss', actor=1, after_flip=10))

    def test_missing_changed_or_respawned_pawns_cannot_bridge_health(self):
        cases = [
            [sample(10, player(1)), sample(12, player(1, value=1, pawn_id=0x48004000))],
            [sample(10, player(1)), sample(11), sample(12, player(1, value=1))],
            [sample(10, player(1)), sample(12, player(1, value=1, network_slot=7))],
            [sample(10, player(1)), sample(11, player(1, value=0, health=None, alive=False)),
             sample(12, player(1, value=1))],
        ]
        for rows in cases:
            with self.subTest(rows=rows):
                self.assertIsNone(self.proof(rows, 'health_loss', actor=1))
        rows = [sample(10, player(1, value=0)), sample(12, player(1)), sample(15, player(1, value=50))]
        events = normalize_events(rows, run=RUN, bounds=FIRST)
        lives = [event['payload']['life'] for event in events if event['kind'] == 'health']
        self.assertNotEqual(lives[0], lives[-1])
        self.assertIsNone(prove(events, 'health_loss', run=RUN, actor=1))
        self.assertIs(self.proof([*rows, sample(17, player(1, value=45))], 'health_loss', actor=1), True)

    def test_same_flip_damage_has_a_direct_measured_outcome(self):
        rows = [sample(10, player(0), player(1)), damaged(10)]
        self.assertIs(self.proof(rows, 'health_loss', actor=1, after_flip=9, through_flip=10), True)
        self.assertIsNone(self.proof(rows, 'health_loss', actor=1, after_flip=10))
        self.assertIsNone(self.proof(rows, 'kill', actor=0, target=1))

    def test_damage_attacker_is_optional_and_must_match_the_roster(self):
        roster = sample(10, player(0), player(1))
        for network, expected in ((3, 0), (4, None)):
            with self.subTest(network=network):
                hit = damaged(10, attacker_slot=0, attacker_network_slot=network)
                events = normalize_events([roster, hit], run=RUN, bounds=FIRST)
                self.assertEqual(events[-1]['payload']['attacker'], expected)
                self.assertIs(prove(events, 'health_loss', actor=1, run=RUN), True)

    def test_bad_damage_or_stale_roster_cannot_prove_an_outcome(self):
        base = sample(10, player(0), player(1))
        for reading in (damaged(11), damaged(10, victim_pawn_id=PAWNS[0]),
                        damaged(10, health_before=None), damaged(10, health_after=100)):
            with self.subTest(reading=reading):
                self.assertIsNone(self.proof([base, reading], 'health_loss', actor=1))
        self.assertIsNone(self.proof([sample(10, player(0), player(1, value=0)), damaged(10)],
                                    'health_loss', actor=1))

    def test_snapshot_totals_do_not_credit_actor_victim_kill(self):
        alive = sample(10, player(0), player(1))
        scored = sample(12, player(0, kills=1), player(1, value=0, deaths=1))
        self.assertIsNone(self.proof([alive, scored], 'kill', actor=0, target=1))

    def test_kill_credit_binds_both_slots_at_same_flip(self):
        base = sample(10, player(0), player(1))
        credit = credited(10)
        self.assertIs(self.proof([base, credit], 'kill', actor=0, target=1), True)
        self.assertIsNone(self.proof([base, credit], 'kill', actor=1, target=0))
        for invalid in (credited(11), credited(10, victim_network_slot=3),
                        credited(10, victim_slot=None), credited(10, victim_slot=0), credited(10, kills=0)):
            with self.subTest(invalid=invalid):
                self.assertIsNone(self.proof([base, invalid], 'kill', actor=0, target=1))

    def test_hook_before_same_flip_snapshot_cannot_borrow_future_roster(self):
        base = dict(sample(10, player(0), player(1)), seq=1)
        kill = dict(credited(10), seq=2)
        self.assertIs(self.proof([base, kill], 'kill', actor=0, target=1), True)
        with self.assertRaisesRegex(ValueError, 'sequence'):
            self.proof([kill, base], 'kill', actor=0, target=1)
        self.assertIsNone(self.proof([dict(kill, seq=1), dict(base, seq=2)], 'kill', actor=0, target=1))

    def test_lethal_hooks_split_life_without_requiring_a_zero_hp_sample(self):
        initial = sample(10, player(0), player(1))
        later = sample(20, player(0), player(1, value=90))
        for hook in (credited(10), credited(11), damaged(11, health_after=0)):
            with self.subTest(hook=hook):
                self.assertIsNone(self.proof([initial, hook, later], 'health_loss', actor=1))

        self.assertIs(self.proof([initial, credited(10), later], 'kill', actor=0, target=1), True)
        self.assertIsNone(self.proof([initial, credited(11), later], 'kill', actor=0, target=1))
        self.assertIs(self.proof([initial, credited(10), later,
                                 sample(21, player(1, value=80)), sample(22, player(1, value=70))],
                                'health_loss', actor=1), True)

    def test_credited_victim_motion_does_not_cross_a_death(self):
        def driver(x):
            return player(1, mounted=True, vehicle={'role': 1, 'vehicle_id': 0x48004000,
                                                    'position': [x, 0, 0], 'recent_wheel_contact': True})

        initial, later = sample(10, player(0), driver(0)), sample(20, player(0), driver(50))
        self.assertIs(self.proof([initial, later], 'drive', actor=1), True)
        self.assertIsNone(self.proof([initial, credited(10), later], 'drive', actor=1))

    def test_lethal_boundary_requires_a_valid_bound_victim_and_valid_hook(self):
        initial = sample(10, player(0), player(1))
        later = sample(20, player(0), player(1, value=90))
        for hook in (credited(10, victim_network_slot=0), credited(11, killer_network_slot=7),
                     damaged(11, victim_pawn_id=PAWNS[0], health_after=0), damaged(11, health_before=None, health_after=0)):
            with self.subTest(hook=hook):
                self.assertIs(self.proof([initial, hook, later], 'health_loss', actor=1), True)

    def test_kill_before_damage_on_one_flip_retains_both_proofs(self):
        rows = [sample(10, player(0), player(1)), credited(10), damaged(10, health_after=0)]
        self.assertIs(self.proof(rows, 'kill', actor=0, target=1), True)
        self.assertIs(self.proof(rows, 'health_loss', actor=1), True)

    def test_ambiguous_roster_is_not_reused(self):
        base = sample(10, player(0), player(1, network_slot=NETWORKS[0]))
        self.assertIsNone(self.proof([base, credited(10)], 'kill', actor=0, target=1))
        base = sample(10, player(0), player(0), player(1))
        self.assertIsNone(self.proof([base, damaged(10)], 'health_loss', actor=1))

    def test_type_event_aliases_match_current_kind_format(self):
        base = sample(10, player(0), player(1))
        hit = damaged(10)
        base['type'] = base.pop('kind')
        hit['event'] = hit.pop('kind')
        hit['type'] = 'event'
        self.assertIs(self.proof([base, hit], 'health_loss', actor=1), True)
        self.assertIsNone(self.proof([base, dict(hit, kind='kill_credit')], 'health_loss', actor=1))

    def test_vehicle_observations_need_contact_or_qualified_altitude(self):
        def mounted(x, z, *, role=0, **extra):
            return player(0, mounted=True, vehicle={'role': role, 'model_id': 64, 'vehicle_id': 0x48004000,
                                                    'position': [x, 20, z], **extra})

        flight = [sample(10, mounted(10, 60)), sample(12, mounted(15, 75))]
        self.assertIsNone(self.proof(flight, 'flight', actor=0))

        def qualified(frame, row, life):
            vehicle = row['vehicle']
            return {'life': life, 'entity': vehicle['vehicle_id'], 'role': 'aircraft_pilot',
                    'position': vehicle['position'], 'airborne': True}

        self.assertIs(self.proof(flight, 'flight', actor=0, qualify_motion=qualified), True)
        self.assertIsNone(self.proof(flight, 'flight', actor=0,
                                    qualify_motion=lambda f, row, life: dict(qualified(f, row, life), entity=6)))
        driving = [sample(10, mounted(10, 60, role=1, recent_wheel_contact=True, entity_id=11)),
                   sample(12, mounted(15, 60, role=1, recent_wheel_contact=True, entity_id=11))]
        self.assertIs(self.proof(driving, 'drive', actor=0), True)
        unknown_health = dict(driving[-1]['players'][0], health=None, alive=None)
        self.assertIsNone(self.proof([driving[0], sample(12, unknown_health)], 'drive', actor=0))
        replacement = sample(12, mounted(15, 60, role=1, recent_wheel_contact=True, entity_id=12))
        self.assertIsNone(self.proof([driving[0], replacement], 'drive', actor=0))

    @unittest.skipUnless(HOST_FIXTURE, 'set WARHAWK_OBSERVER_HOST_FIXTURE to replay the native emitter fixture')
    def test_observe_actual_cpp_host_fixture(self):
        with Path(HOST_FIXTURE).open(encoding='utf-8') as source:
            rows = list(native_records(source))
        bounds = RoundBounds(RUN, 'first', 1, 2)
        events = normalize_events(rows, run=RUN, bounds=bounds)
        self.assertIs(prove(events, 'health_loss', actor=1, run=RUN), True)
        self.assertIs(prove(events, 'kill', actor=0, target=1, run=RUN), True)
        hit = next(event for event in events if event['kind'] == 'damage')
        self.assertEqual(hit['payload']['attacker'], 0)
        self.assertIsNone(prove(events, 'round_complete', run=RUN))
        self.assertIsNone(prove(events, 'flight', actor=1, run=RUN))


if __name__ == '__main__':
    unittest.main()
