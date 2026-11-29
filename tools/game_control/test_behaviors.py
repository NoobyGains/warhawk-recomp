import csv
import json
import tempfile
import unittest
from pathlib import Path

from tools.game_control import behaviors
from tools.game_control.capabilities import CAPABILITIES


ROOT = Path(__file__).resolve().parents[2]
TABLE_HEADER = 'address\tend\trow_kind\tname\tname_confidence\n'
KILL_ENTRY = '0x000EE760\t0x000F0794\tfunction\tNetStats::RecordKillAndDeath\tmedium\n'


class BehaviorCatalogTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def write_index(self, contents):
        table = self.root / behaviors.INDEX
        table.parent.mkdir(parents=True, exist_ok=True)
        table.write_text(contents, encoding='utf-8')

    def test_every_capability_has_one_crosswalk_record(self):
        catalog = behaviors.behavior_catalog(self.root)
        linked = [row['capability_id'] for row in catalog['behaviors'] if row['capability_id']]
        self.assertEqual(len(linked), len(set(linked)))
        self.assertEqual(set(linked), {capability.id for capability in CAPABILITIES})
        self.assertEqual(behaviors.behaviors_for_capability('combat.kill'), ('combat.kill',))
        self.assertEqual(behaviors.behaviors_for_capability('engine.spu_job_wait'), ())

    def test_missing_private_index_still_returns_scoped_symbol_metadata(self):
        catalog = behaviors.behavior_catalog(self.root)
        self.assertEqual(catalog['index']['status'], 'missing')
        self.assertEqual(catalog['target']['title_id'], 'BCES00008')
        self.assertEqual(catalog['target']['update'], '01.50')
        self.assertEqual(len(catalog['target']['elf_sha256']), 64)
        json.dumps(catalog, allow_nan=False)
        role = behaviors.behavior_detail('combat.kill', self.root)
        self.assertEqual(role['status'], 'mapped')
        self.assertEqual(role['confidence'], 'static')
        self.assertIn('events[]', role['observables'])
        self.assertTrue(role['actions'])
        self.assertEqual(role['symbols'][0]['index_status'], 'unavailable')
        self.assertEqual(behaviors.validate_behavior_catalog(self.root)['status'], 'unverified')

    def test_unknown_unmapped_and_engine_contracts(self):
        with self.assertRaises(KeyError):
            behaviors.behavior_detail('unknown.capability', self.root)
        for id in ('training.flight_practice.complete', 'save.local_stats', 'install.fresh_windows'):
            with self.subTest(id=id):
                row = behaviors.behavior_detail(id, self.root)
                self.assertEqual(row['status'], 'unmapped')
                self.assertEqual(row['confidence'], 'unknown')
                self.assertFalse(row['symbols'])
                self.assertTrue(row['limits'])
        wait = behaviors.behavior_detail('engine.spu_job_wait', self.root)
        self.assertIsNone(wait['capability_id'])
        self.assertEqual(wait['scope'], 'engine')
        self.assertIn('runtime.spu_job_marker', wait['observables'])
        self.assertEqual(wait['actions'][0]['kind'], 'observe')

    def test_reverse_map_identifies_entries_and_exact_anchors_only(self):
        self.assertIn('combat.kill', behaviors.behaviors_for_symbol('0x000EE760'))
        self.assertIn('combat.kill', behaviors.behaviors_for_symbol(0x000EF0D4))
        self.assertNotIn('combat.kill', behaviors.behaviors_for_symbol(0x000EF0D8))
        self.assertEqual(behaviors.behaviors_for_symbol(0), ())
        for value in (None, True, -1, 0x100000000, 'wrong'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                behaviors.behaviors_for_symbol(value)

    def test_load_crosschecks_exact_function_and_anchor_bounds(self):
        self.write_index(TABLE_HEADER + KILL_ENTRY)
        role = behaviors.behavior_detail('combat.kill', self.root)
        site = role['symbols'][0]
        self.assertEqual(site['name'], 'NetStats::RecordKillAndDeath')
        self.assertEqual(site['name_confidence'], 'medium')
        self.assertEqual(site['index_status'], 'function')
        self.assertEqual(site['anchor'], '0x000EF0D4')
        self.assertEqual(role['symbols'][1]['index_status'], 'unmatched')
        self.write_index(TABLE_HEADER + KILL_ENTRY.replace('0x000F0794', '0x000EF0D4'))
        role = behaviors.behavior_detail('combat.kill', self.root)
        self.assertEqual(role['symbols'][0]['index_status'], 'invalid_anchor')
        self.assertEqual(behaviors.validate_behavior_catalog(self.root)['status'], 'invalid')

    def test_wrong_table_or_duplicate_address_cannot_pass(self):
        self.write_index('unexpected\tcolumns\n')
        with self.assertRaisesRegex(ValueError, 'Invalid columns'):
            behaviors.behavior_catalog(self.root)
        self.write_index(TABLE_HEADER + KILL_ENTRY + KILL_ENTRY)
        with self.assertRaisesRegex(ValueError, 'Duplicate function index address'):
            behaviors.behavior_catalog(self.root)

    @unittest.skipUnless((ROOT / behaviors.INDEX).is_file(), 'Private 01.50 function index unavailable')
    def test_private_index_verifies_every_explicit_address(self):
        result = behaviors.validate_behavior_catalog(ROOT)
        self.assertEqual(result['status'], 'valid', result['errors'])
        catalog = behaviors.behavior_catalog(ROOT)
        for row in catalog['behaviors']:
            self.assertGreaterEqual(len(row['evidence']), 2, row['id'])
            for path in row['evidence']:
                if '://' not in path:
                    self.assertTrue((ROOT / path).is_file(), path)

    @unittest.skipUnless((ROOT / behaviors.RE / 'decomp/calls.tsv').is_file(), 'Private call index unavailable')
    def test_two_exact_call_anchors_match_independent_call_index(self):
        expected = {
            ('0x001457E8', '0x0014C580', '0x001459F4'),
            ('0x00303488', '0x002AF4B8', '0x00303920'),
        }
        self.assertIn('combat.health_loss', behaviors.behaviors_for_symbol('0x001459F4'))
        self.assertIn('infantry.fire_ammo', behaviors.behaviors_for_symbol('0x00303920'))
        with (ROOT / behaviors.RE / 'decomp/calls.tsv').open(encoding='utf-8-sig', newline='') as stream:
            for row in csv.DictReader(stream, delimiter='\t'):
                expected.discard((row['caller'], row['callee'], row['site']))
        self.assertFalse(expected)


if __name__ == '__main__':
    unittest.main()
