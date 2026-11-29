from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest

from .free_aim import aligned_free_aim, main, probe_outcomes, ready_free_aim
from .test_duel import sample


def aligned_sample(flip):
    row = sample(flip)
    row['players'][0].update(crosshair_target=None, target_actor_id=None, kills=0,
                             camera_eye=[-8, 0, 14], aim_point=[100, 0, 14])
    return row


def clear(_start, _end):
    return True


class FreeAimTests(unittest.TestCase):
    def setUp(self):
        self.before, self.after = aligned_sample(48), aligned_sample(49)

    def assess(self, before, after, *, ray_clear=clear):
        return ready_free_aim(before, after, camera_flip=49, ray_clear=ray_clear)

    def test_aligned_no_selection_proposes_one_neutral_report(self):
        self.assertIsNotNone(aligned_free_aim(self.after, camera_flip=49, ray_clear=clear))
        probe = self.assess(self.before, self.after)
        self.assertEqual(probe.port, 1)
        self.assertEqual(probe.command.line(), '0x0800 1 128 128 128 128')
        self.assertEqual(probe.geometry.weapon_ray_miss_ft, 0)

    def test_missing_selected_actor_fields_do_not_mean_observed_null_selection(self):
        for key in ('crosshair_target', 'target_actor_id'):
            with self.subTest(key=key):
                after = aligned_sample(49)
                del after['players'][0][key]
                self.assertIsNone(self.assess(self.before, after))

    def test_identity_geometry_stale_sample_and_ambiguous_rays_withhold_proposal(self):
        for key, invalid in (('aim_point', [96, 0, 14]), ('camera_eye', None), ('aim_direction', [0, 1, 0]),
                             ('crosshair_target', 101), ('pawn_id', 330), ('aim_valid', False), ('mounted', True)):
            with self.subTest(key=key):
                after = aligned_sample(49)
                after['players'][0][key] = invalid
                self.assertIsNone(self.assess(self.before, after))
        self.assertIsNone(self.assess(self.after, self.after))
        self.assertIsNone(self.assess(aligned_sample(43), self.after))
        for state in (False, None):
            self.assertIsNone(self.assess(self.before, self.after, ray_clear=lambda *_: state))

    def test_native_spawn_damage_and_kill_candidates_remain_distinct(self):
        probe = self.assess(self.before, self.after)
        shot = dict(schema=1, kind='pistol_shot', seq=51, flip=50, slot=0, pawn_id=100, spawn_result=73)
        damage = dict(schema=1, kind='damage', seq=52, flip=50, attacker_slot=0, attacker_network_slot=10,
                      victim_slot=1, victim_pawn_id=101, health_before=150, health_after=0)
        credit = dict(schema=1, kind='kill_credit', seq=53, flip=50, killer_slot=0, killer_network_slot=10,
                      victim_slot=1, victim_network_slot=14, kills=1)

        def outcomes(*rows):
            return probe_outcomes(probe, rows, through_flip=52)

        self.assertEqual(outcomes(shot), dict(projectile_submissions=[shot], attributed_hp_loss=[], credited_kill=[]))
        self.assertEqual(outcomes(shot, damage, credit),
                         dict(projectile_submissions=[shot], attributed_hp_loss=[damage], credited_kill=[credit]))
        self.assertFalse(outcomes(shot, damage | {'attacker_slot': False}, credit)['credited_kill'])
        self.assertFalse(outcomes(shot | {'spawn_result': 0}, damage, credit)['attributed_hp_loss'])
        self.assertFalse(outcomes(shot, damage, credit, shot | {'seq': 54})['attributed_hp_loss'])
        replacement = aligned_sample(50) | {'seq': 52}
        replacement['players'][1]['pawn_id'] = 302
        self.assertFalse(outcomes(shot, replacement, damage | {'seq': 53}, credit | {'seq': 54})['attributed_hp_loss'])

    def test_cli_lists_unresolved_exact_rays_then_reuses_supplied_results(self):
        with tempfile.TemporaryDirectory() as directory:
            trace, rays = (Path(directory) / name for name in ('trace.jsonl', 'rays.jsonl'))
            trace.write_text(''.join(json.dumps(row) + '\n' for row in (self.before, self.after)), encoding='utf-8')

            def report(*options):
                output = StringIO()
                with redirect_stdout(output):
                    main([str(trace), '--flip', '49', '--radius', '0', *options])
                return json.loads(output.getvalue())

            initial = report()
            self.assertFalse(initial['qualified'])
            self.assertEqual(len(initial['unresolved_rays']), 2)
            rays.write_text(''.join(json.dumps(ray | {'clear': True}) + '\n' for ray in initial['unresolved_rays']),
                            encoding='utf-8')
            qualified = report('--ray-results', str(rays))
            self.assertTrue(qualified['qualified'])
            self.assertEqual(qualified['proposal']['command']['reports'], 1)
            self.assertEqual(qualified['unresolved_rays'], [])
