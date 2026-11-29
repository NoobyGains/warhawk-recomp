"""Offline inventory tests with synthetic evidence and no game assets."""

from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
import csv
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import models


class ModelAtlasTests(unittest.TestCase):
    scene = 'globals/db/vehicles/car.ngp'

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.decoder = self.root / 'decoder/ngp/decode_ngp.py'
        self.write('decoder/ngp/decode_ngp.py', b'# synthetic decoder path\n')
        self.write('decoder/tvm3/placement.py', b'VEHICLES = {264: ("unknown", "model 264")}\nraise RuntimeError("do not import")\n')
        self.rows = []
        self.add_member('data00', self.scene, b'decoded contents', 'disc')
        self.add_member('data00', 'globals/globals/alias.ngp', b'decoded contents', 'disc')
        self.add_member('data00p', self.scene, b'different bytes', '0150')
        self.add_member('data00p', 'globals/db/vehicles/future.ngp', b'not extracted')
        self.add_member('data00p', 'globals/globals/corrupt.ngp', b'decoded contents', '0150', b'bad data')
        self.add_member('data00', self.scene.replace('.ngp', '.vram'), b'VRAM metadata')
        self.add_member('data00', 'levels/multi/multi02/multi02.ngp', b'level contents', 'disc')
        self.write('tvm3/placement/index.json', [{'map': 'multi02', 'layout': 'dm4'}, {'map': 'multi03', 'layout': 'dm1'}])
        self.write('tvm3/placement/multi02/dm4.json', {'map_name': 'Island Outpost', 'vehicles': [
            {'model': 200, 'asset': 'car', 'paired_model': 201, 'paired_asset': 'future', 'kind': 'jeep', 'src': 'data00:dm4.tvm3@123'},
            {'model': 200, 'asset': 'car', 'paired_model': 201, 'paired_asset': 'future', 'kind': 'jeep', 'src': 'data00:dm4.tvm3@124'},
            {'model': 240, 'asset': 'notinstalled', 'kind': 'tank', 'src': 'data00p:dm4.tvm3@125'},
        ]})
        self.write('lst/files/data00/levels/multi/multi02/level.lst', b'multi02.ngp\n/globals/db/vehicles/car.ngp\nmissing.ngp\n')
        self.write('vram/check_results.json', {'per_path': {'data00/' + self.scene.replace('.ngp', '.vram'): {
            'sha256': hashlib.sha256(b'VRAM metadata').hexdigest(), 'tier': 4, 'segments': {'texture': 5}}}})
        self.write('ngp-collision/nonlevel.json', {'files': {'data00/' + self.scene: {
            'roots': ['0x100', '0x110'], 'objects': [0, 1], 'meshes': {'meshes': 9, 'layout_ok': 9}}}})
        manifest = self.root / 'all/sha256.tsv'
        manifest.parent.mkdir()
        with manifest.open('w', newline='', encoding='utf-8') as stream:
            output = csv.DictWriter(stream, fieldnames=('source', 'path', 'bytes', 'sha256', 'ext'), delimiter='\t')
            output.writeheader()
            output.writerows(reversed(self.rows))

    def write(self, rel, value):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value if isinstance(value, bytes) else json.dumps(value).encode())

    def add_member(self, archive, rel, data, extraction=None, extracted_bytes=None):
        self.rows.append({'source': archive, 'path': f'{archive}/{rel}', 'bytes': len(data),
                          'sha256': hashlib.sha256(data).hexdigest(), 'ext': Path(rel).suffix[1:]})
        if extraction:
            self.write(f'ngp/files/{extraction}/{rel}', data if extracted_bytes is None else extracted_bytes)

    @staticmethod
    def inspect(path, digest, _decoder):
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError('mismatched hash')
        return {'container_object_id': 0x108 if data == b'decoded contents' else 0x123,
                'aspects': dict.fromkeys(models.ASPECTS, 3),
                'object_table': [{'index': 0, 'name': None}, {'index': 1, 'name': None}],
                'ptr_extracted_sha256': None}

    def load(self):
        with patch.object(models, '_inspect_ngp', side_effect=self.inspect):
            return models.load_model_atlas(self.root, self.decoder)

    def test_namespaces_aliases_and_archive_variants(self):
        atlas = self.load()
        by_id = atlas.search(model_id=200)
        self.assertEqual([r['model_id'] for r in by_id['model_classes']], [200])
        self.assertEqual(len(by_id['assets']), 2)
        self.assertEqual({r['archive'] for r in by_id['assets']}, {'data00', 'data00p'})
        row, = atlas.search(asset='car.ngp', archive='DISc')['assets']
        self.assertEqual(row['aliases'], ['data00/globals/globals/alias.ngp', 'data00p/globals/globals/corrupt.ngp'])
        self.assertEqual(row['indexes']['vram']['segments'], {'texture': 5})
        overlap = atlas.search(model_id=264, archive='data00')
        self.assertEqual([r['container_object_id'] for r in overlap['assets']], [0x108, 0x108])
        self.assertEqual(overlap['model_classes'], [])
        declared, = atlas.search(model_id=264)['model_classes']
        self.assertEqual(declared['status'], 'identity_unresolved')
        self.assertEqual(declared['identity_sources'], ['decoder_declarations'])

    def test_counts_and_missing_evidence_keep_distinct_units(self):
        atlas = self.load()
        summary = atlas.index['summary']
        self.assertEqual(summary['archive_members'], 6)
        self.assertEqual(summary['distinct_ngp_contents'], 4)
        self.assertEqual(summary['decoded_archive_members'], 4)
        self.assertEqual(summary['decoded_distinct_ngp_contents'], 3)
        self.assertEqual(summary['aspects_unique_content']['mesh_nodes'], 9)
        self.assertEqual(summary['tvm3_vehicle_rows'], 3)
        self.assertEqual(summary['placement_classes'], 3)
        self.assertEqual(summary['known_model_class_ids'], 4)
        self.assertEqual(summary['nonlevel_collision_audit'], {'members': 1, 'root_candidates': 2, 'mesh_records': 9})
        missing, = atlas.search(asset='future')['assets']
        self.assertEqual(missing['status'], 'indexed_only')
        self.assertIsNone(missing['aspects']['texture_records'])
        corrupt, = atlas.search(asset='corrupt')['assets']
        self.assertEqual(corrupt['status'], 'decode_error')
        self.assertEqual(atlas.index['missing_placement_files'], ['tvm3/placement/multi03/dm1.json'])

    def test_map_and_object_queries_use_named_placement_links(self):
        atlas = self.load()
        row, = atlas.search(model_id=201, map_id='multi02')['model_classes']
        self.assertEqual(row['placements'], [{'map': 'multi02', 'layout': 'dm4', 'role': 'team_pair', 'rows': 2}])
        self.assertEqual(row['pair_ids'], [200])
        self.assertEqual(row['script_sites'], ['data00:dm4.tvm3@123', 'data00:dm4.tvm3@124'])
        row, = atlas.search(model_id=200, archive='data00p.psarc', object_index=1)['assets']
        self.assertEqual(row['object_table'], [{'index': 1, 'name': None}])
        self.assertEqual(row['map_evidence'], {'multi02': ['vehicle_placements', 'archive_list']})
        unit, = atlas.search(asset='multi02.ngp', map_id='multi02')['assets']
        self.assertEqual(unit['map_evidence'], {'multi02': ['level_member', 'archive_list']})
        self.assertIn('levels/multi/multi02/missing.ngp', atlas.index['unresolved_list_members'])
        self.assertEqual(atlas.search(model_id=240)['model_classes'][0]['status'], 'named_asset_unavailable')

    def test_repeatable_index_and_json_cli(self):
        atlas = self.load()
        self.assertEqual(atlas.index, self.load().index)
        self.write('index.json', atlas.index)
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(models.main(['--index', str(self.root / 'index.json'), '--id', '0xc8', '--archive', 'disc']), 0)
        result = json.loads(out.getvalue())
        self.assertEqual(result['model_classes'][0]['model_id'], 200)
        self.assertEqual([r['archive'] for r in result['assets']], ['data00'])
        self.write('bad.json', {'schema': 2})
        with redirect_stderr(io.StringIO()) as err:
            self.assertEqual(models.main(['--index', str(self.root / 'bad.json')]), 2)
        self.assertIn('Unsupported model atlas schema', err.getvalue())

    def test_unplaced_range_entries_and_pairs_come_from_decoder_declarations(self):
        self.write('decoder/tvm3/placement.py', b'''VEHICLES = {264: ("unknown", "model 264"), 265: ("unknown", "model 265")}
for model_id in range(455, 457):
    VEHICLES[model_id] = ("turret", "odd" if model_id % 2 else "even")
PAIR = {}
for a, b in ((264, 265), (455, 456)):
    PAIR[a], PAIR[b] = b, a
raise RuntimeError("read the declarations without importing code")
''')
        atlas = self.load()
        left, = atlas.search(model_id=455)['model_classes']
        self.assertEqual((left['names'], left['pair_ids'], left['placements']), (['odd'], [456], []))
        right, = atlas.search(model_id=265)['model_classes']
        self.assertEqual((right['status'], right['pair_ids']), ('identity_unresolved', [264]))

    def supplement(self, baseline):
        supplemental = deepcopy(baseline.index)
        stock, = baseline.search(asset='car', archive='data00')['assets']
        same = deepcopy(stock)
        other = {**deepcopy(stock), 'sha256': 'f' * 64}
        dropship = {**deepcopy(stock), 'name': 'dropship', 'archive': 'booster01', 'sha256': 'a' * 64,
                    'path': 'booster01/globals/db/vehicles/dropship.ngp',
                    'member': 'globals/db/vehicles/dropship.ngp', 'map_evidence': {}}
        supplemental['assets'] = [same, other, dropship]
        supplemental['provenance'] = {'archives': [
            {'source': 'recovered-dlc', 'path': 'booster01.psarc', 'sha256': 'b' * 64},
            {'source': 'mounted-archive', 'path': 'data00.psarc', 'sha256': 'c' * 64},
        ]}
        supplemental['model_classes'] = [{**row, 'placements': [
            {**use, 'rows': use['rows'] + 1} for use in row['placements']]} for row in supplemental['model_classes']]
        supplemental['layouts'][0]['placement_rows'] = 4
        supplemental['unresolved_list_members'][dropship['member']] = [{'list': 'booster01/example.lst', 'entry': 1}]
        supplemental['summary'] = models._summarize(supplemental['assets'], supplemental['model_classes'], supplemental['layouts'])
        return models.ModelAtlas(supplemental, decode_root=self.root / 'separate')

    def test_union_deduplicates_path_sha_and_content_without_erasing_provenance(self):
        baseline = self.load()
        original = deepcopy(baseline.index)
        combined = models.merge_model_atlases(baseline, self.supplement(baseline))
        self.assertEqual(baseline.index, original)
        self.assertEqual(combined.index['summary']['baseline'], original['summary'])
        self.assertEqual(combined.index['summary']['archive_members'], original['summary']['archive_members'] + 2)
        self.assertEqual(combined.index['summary']['distinct_ngp_contents'], original['summary']['distinct_ngp_contents'] + 2)
        self.assertEqual(combined.index['summary']['placement_layouts'], original['summary']['placement_layouts'])
        self.assertEqual(combined.index['summary']['tvm3_vehicle_rows'], 3)
        self.assertEqual(len(combined.index['layout_conflicts']), 1)
        variants = combined.search(asset='car', archive='data00')['assets']
        self.assertEqual(len(variants), 2)
        self.assertEqual([len(row['sources']) for row in variants], [2, 1])
        self.assertEqual(variants[0]['sources'][1]['source_kind'], 'mounted_archive_census')
        self.assertFalse(variants[0]['sources'][1]['runtime_mount_verified'])
        explicit, = combined.search(asset='car', sha256='F' * 64)['assets']
        self.assertEqual(explicit['sha256'], 'f' * 64)
        self.assertNotIn('globals/db/vehicles/dropship.ngp', combined.index['unresolved_list_members'])
        self.assertEqual(combined.index['resolved_catalog_dependencies']['unresolved_list_members']['globals/db/vehicles/dropship.ngp'],
                         [{'catalog_id': 1, 'list': 'booster01/example.lst', 'entry': 1}])
        self.assertIs(models.merge_model_atlases(baseline), baseline)

    def test_union_relinks_base_placement_and_cli_requires_explicit_supplement(self):
        baseline = self.load()
        baseline.index['model_classes'].append({'model_id': 66, 'names': ['dropship'], 'kinds': ['aircraft'],
                                                'pair_ids': [], 'script_sites': ['data00:dm4.tvm3@129'],
                                                'placements': [{'map': 'multi02', 'layout': 'dm4', 'role': 'placed', 'rows': 1}],
                                                'assets': [], 'status': 'named_asset_unavailable'})
        supplement = self.supplement(baseline)
        self.write('base.json', baseline.index)
        self.write('dlc.json', supplement.index)
        flags = ['--index', str(self.root / 'base.json'), '--id', '66']
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(models.main(flags), 0)
        self.assertEqual(json.loads(out.getvalue())['assets'], [])
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(models.main(flags + ['--supplemental-index', str(self.root / 'dlc.json'), '--map', 'multi02']), 0)
        result = json.loads(out.getvalue())
        self.assertEqual(result['model_classes'][0]['status'], 'linked')
        self.assertEqual(result['model_classes'][0]['placements'][0]['rows'], 1)
        self.assertEqual(result['model_classes'][0]['placement_conflicts'][0]['variants'][1]['rows'], 2)
        row, = result['assets']
        self.assertEqual(row['sources'][0]['source_kind'], 'recovered_backup')
        self.assertEqual(row['sources'][0]['archives'][0]['path'], 'booster01.psarc')
        self.assertFalse(row['sources'][0]['runtime_mount_verified'])
        self.assertEqual(row['maps'], ['multi02'])


if __name__ == '__main__':
    unittest.main()
