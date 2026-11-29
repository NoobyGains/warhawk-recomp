import csv
from collections import Counter
from dataclasses import asdict, replace
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from . import knowledge
from .knowledge import (Knowledge, NativeEvidence, build_index, ingest_run, ingest_flight_measurement, ingest_boarding,
                        index_dispatch, index_dispatch_phases, DISPATCH_PHASES, RUNTIME_EDGES, _OBSERVER_BUILD,
                        _boarding_setup_images)
from .test_boarding import pad_log, trace


def tsv(path, fields, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', newline='', encoding='utf8') as stream:
        writer = csv.writer(stream, delimiter='\t')
        writer.writerow(fields.split())
        writer.writerows(rows)


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data),encoding='utf8')


class IndexTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root/'kb.sqlite'
        self.calls = self.root/'work/re/full-pass/decomp/calls.tsv'
        tsv(self.root/'work/re/full-pass/functions.tsv','address row_kind name name_confidence',
            [('0x10','function','FireWeapon','high'),('0x20','function','AimAtTarget','low')])
        tsv(self.calls,'caller callee site kind',
            [('0x10','0x20','0x11','direct'),('0x10','','0x12','indirect'),('0x10','0x20','0x13','direct')])
        self.places = self.root/'placements'
        write_json(self.places/'index.json',[{'map':'multi02','layout':'tdm1'}])
        write_json(self.places/'multi02/tdm1.json',
                   {'map':'multi02','map_name':'Island Outpost','layout':'tdm1',
                    'vehicles':[{'model':64,'asset':'warhawk','paired_model':65,'paired_asset':'nemesis','src':'tdm1@1'}],
                    'spawn_points':[{'x':1.0,'y':2.0,'z':3.0,'src':'tdm1@2'}]})
        self.asset = self.root/'inventory.tsv'
        tsv(self.asset,'ext path sha256 bytes',[('ngp','base/warhawk.ngp','hash',10),('txt','base/readme.txt','other',4)])
        self.atlas = self.root/'atlas.json'
        write_json(self.atlas, {'assets':[{'path':'base/warhawk.ngp','name':'warhawk','sha256':'hash',
                   'container_object_id':64,'object_table':[{'index':64,'name':None}]}],
                   'model_classes':[{'model_id':64,'names':['warhawk'],'assets':['base/warhawk.ngp'],
                   'status':'linked','placements':[{'map':'multi02','layout':'tdm1','role':'placed','rows':1}]}]})
        self.build()

    def build(self):
        return build_index(self.db, root=self.root, placement_dir=self.places, asset_inventory=self.asset,
                           atlas=self.atlas, structure_dir=self.root/'no_structure', include_behaviors=False)

    def test_typed_joins_both_directions_with_provenance(self):
        with Knowledge(self.db) as kb:
            m = kb.search('Island Outpost')[0]
            self.assertEqual(m['id'],'map:multi02')
            layout = kb.neighbors(m['id'],'has_layout')[0]['node']
            model = kb.neighbors(layout['id'],'has_model_class')[0]['node']
            self.assertEqual(model['id'],'placement-model:64')
            member = kb.neighbors(model['id'],'names_asset')[0]['node']
            obj = kb.neighbors(member['id'],'has_object')[0]['node']
            self.assertEqual(obj['id'],'model-object:base/warhawk.ngp:64')
            reverse = kb.neighbors(member['id'],'names_asset','in')[0]
            self.assertEqual(reverse['node']['id'],model['id'])
            self.assertEqual(reverse['source_row'],'/model_classes/0/assets/0')
            self.assertEqual(kb.neighbors(layout['id'],'has_vehicle')[0]['node']['details']['src'],'tdm1@1')
            self.assertEqual(kb.neighbors(layout['id'],'has_spawn')[0]['node']['details']['z'],3)
            self.assertEqual(kb.get('asset:base/readme.txt'),None)

    def test_unknown_calls_and_pagination_preserve_every_callsite(self):
        with Knowledge(self.db) as kb:
            rows = kb.neighbors('function:0x00000010','calls','out')
            indirect = next(e for e in rows if e['confidence']=='unknown')
            self.assertEqual(indirect['node']['id'],'unresolved-call:0x00000010:0x00000012')
            incoming = kb.neighbors('function:0x00000020','calls','in')
            self.assertEqual([e['details']['site'] for e in incoming],['0x00000011','0x00000013'])
            self.assertEqual(kb.neighbors('function:0x00000020','calls','in',1,1),incoming[1:])
            self.assertEqual(kb.why(indirect['node']['id'])['evidence'][0]['source_row'],'3')
            self.assertEqual(kb.search('warhawk','placement-model')[0]['id'],'placement-model:64')
            self.assertEqual([r['id'] for r in kb.browse('placement-model',1,1)],['placement-model:65'])
            self.assertEqual(kb.search('" OR * ;',kind='no-kind'),[])
            with self.assertRaises(ValueError):
                kb.neighbors('anything',direction='sideways')

    def test_failure_preserves_existing_database_and_cleans_staging(self):
        original = self.db.read_bytes()
        write_json(self.atlas,{'assets':[{'path':'base/warhawk.ngp','sha256':'wrong'}]})
        with self.assertRaisesRegex(ValueError,'does not match'):
            self.build()
        self.assertEqual(self.db.read_bytes(),original)
        self.assertEqual(list(self.db.parent.glob(self.db.name+'.*.tmp')),[])
        with Knowledge(self.db) as kb:
            with self.assertRaises(sqlite3.OperationalError):
                kb.conn.execute('DELETE FROM nodes')
            self.assertEqual(kb.stats()['sources']['callsites'],3)

    def test_backup_asset_and_placement_role_provenance(self):
        doc = json.loads(self.atlas.read_text())
        asset = doc['assets'][0]
        asset['archive'] = 'b1'
        asset['sources'] = [{'source_kind':'recovered_backup','archives':[{'path':'b1.psarc'}]}]
        write_json(self.atlas,doc)
        backup = self.root/'work/team/resume-20261129/content-provenance/dlc-backup-metadata.json'
        write_json(backup,{'backup':'private/snapshot','archives':{'b1':{
            'path':'b1.psarc','bytes':10,'members':1,'maps':{
                'multi02':{'extensions':{'.ngp':1},'world_triplet':{'.ngp':10}},
                'multi09':{'extensions':{'.ngp':0}}},
            'format_triples':[{'path':'base/warhawk.ngp','bytes':10,'prefix_hex':'ignore-me'}]}}})
        self.build()
        with Knowledge(self.db) as kb:
            archive = kb.neighbors('map:multi02','backup_contains_map_files')[0]['node']['id']
            evidence = kb.neighbors(archive,'contains_recovered_asset')[0]
            self.assertEqual(evidence['node']['id'],'asset:base/warhawk.ngp')
            self.assertFalse(evidence['details']['runtime_mount_verified'])
            self.assertEqual(kb.neighbors('map:multi09','backup_contains_map_files'),[])
            member = kb.neighbors(archive,'lists_backup_member')[0]['node']
            self.assertNotIn('prefix_hex',member['details'])
            roles = kb.neighbors('layout:multi02:tdm1','has_model_class')
            self.assertEqual([(r['node']['id'],r['details']['role']) for r in roles],
                             [('placement-model:64','placed'),('placement-model:65','team_pair')])

    def test_dispatch_requires_run_bound_site_target_and_preserves_static_edges(self):
        tsv(self.calls,'caller callee site kind',[('0x10','','0x14','indirect')])
        self.build()
        folder = self.root/RUNTIME_EDGES
        folder.mkdir(parents=True)
        proof = folder/'proof.txt'
        proof.write_text('Fixture site mapping',encoding='utf8')
        log = self.root/'run-42.log'
        log.write_text('renderer [CALL] -> 0x00000020 r3=0 lr=0x00000018 from=func_00000010+0x3A0 tid=1\n',
                       encoding='utf8')
        exe = self.root/'sample.bin'
        exe.write_bytes(b'fixture')
        digest = hashlib.sha256(exe.read_bytes()).hexdigest()
        identities = {'exe_sha256':digest,'image_sha256':'1'*64}
        pin = dict(log=log.name,log_sha256=hashlib.sha256(log.read_bytes()).hexdigest(),exe=str(exe),
                   caller='0x00000010',site='0x00000014',host_return_offset='0x3a0',proof=str(proof),**identities)
        write_json(folder/'capture-manifest.json',{'captures':[pin]})
        fields = ('image_sha256 caller site target kind raw_target opd outcome occurrences artifact first_line '
                  'last_line exe_sha256 static_opd host_return_offset tids proof')
        row = ('1'*64,pin['caller'],pin['site'],'0x00000020','computed_call','0x00000020','',
               'pre_lookup_attempt',1,log.name,1,1,digest,'0x12345678','0x3a0',1,str(proof))
        ledger = folder/'runtime-dispatch-attempts.tsv'
        tsv(ledger,fields,[row])
        self.assertEqual(index_dispatch(42,db_path=self.db,root=self.root)['new_dispatch_attempt_pairs'],1)
        self.assertEqual(index_dispatch(42,db_path=self.db,root=self.root)['new_dispatch_attempt_pairs'],0)
        site = 'unresolved-call:0x00000010:0x00000014'
        with Knowledge(self.db) as kb:
            edge = kb.neighbors(site,'observed_dispatch_attempt','out')[0]
            self.assertEqual(edge['confidence'],'observed_pre_lookup')
            self.assertEqual(edge['details']['source_lines'],[1])
            self.assertEqual(kb.neighbors('function:0x00000020','observed_dispatch_attempt','in')[0]['node']['id'],site)
            self.assertEqual(kb.neighbors(site,'calls','in')[0]['confidence'],'unknown')
            self.assertEqual(kb.search('Run 42 dispatch attempts','runtime-capture')[0]['id'],'runtime-capture:42')
        changed = list(row)
        changed[10] = 2
        tsv(ledger,fields,[changed])
        with self.assertRaisesRegex(ValueError,'disagrees'):
            index_dispatch(42,db_path=self.db,root=self.root)
        log.write_text('new content',encoding='utf8')
        with self.assertRaisesRegex(ValueError,'SHA256'):
            index_dispatch(42,db_path=self.db,root=self.root)
        with Knowledge(self.db) as kb:
            self.assertEqual(kb.stats()['edges']['observed_dispatch_attempt'],1)

    def test_dispatch_phases_bind_raw_line_and_separate_success(self):
        tsv(self.calls,'caller callee site kind',[('0x10','','0x14','indirect'),
            ('0x10','','0x18','indirect'),('0x10','','0x18','indirect')])
        self.build()
        folder = self.root/RUNTIME_EDGES
        folder.mkdir(parents=True)
        exe = self.root/'fixture'
        exe.write_bytes(b'fixture')
        trace = self.root/'trace.jsonl'
        terminal = {'schema':1,'kind':'indirect_coverage_summary','count':4}
        records = [dict(schema=1,kind='indirect_coverage',site=20,raw_target=4096,thread_id=1,attempt_id=1,
                        seq=i,phase=phase,resolved_target=None if phase=='attempted' else 32)
                   for i,phase in enumerate(DISPATCH_PHASES,1)]
        trace.write_text(''.join(json.dumps(r)+'\n' for r in [*records,terminal]),encoding='utf8')
        identity = dict(image_sha256='1'*64,exe_sha256=hashlib.sha256(exe.read_bytes()).hexdigest(),
                        trace_sha256=hashlib.sha256(trace.read_bytes()).hexdigest(),artifact=trace.name)
        site = dict(caller='0x00000010',site='0x00000014',kind='computed_call',
                    linked_sites=1,linked_site_proof='run-42-linked-sites.tsv')
        site_map = self.root/'site-map.tsv'
        tsv(site_map,'site ghidra_caller',[(site['site'],site['caller'])])
        tsv(folder/site['linked_site_proof'],'site caller',[(site['site'],site['caller'])])
        write_json(folder/'run-42-manifest.json',dict(version=1,exe=str(exe),site_map=str(site_map),
                   site_map_sha256=hashlib.sha256(site_map.read_bytes()).hexdigest(),**identity))
        write_json(folder/'run-42-summary.json',dict(verified_trace_sha256=identity['trace_sha256'],
                   source_summary=terminal,persisted_phase_rows={p:1 for p in DISPATCH_PHASES}))
        rows = [dict(identity,**site,line=i,seq=i,attempt_id=1,thread_id=1,raw_target='0x00001000',
                    resolved_target='' if i==1 else '0x00000020',phase=r['phase'],
                    evidence_strength=DISPATCH_PHASES[r['phase']][1]) for i,r in enumerate(records,1)]
        headers = list(rows[0])
        ledger = folder/'run-42-authenticated-phases.tsv'
        def ledger_write():
            tsv(ledger,' '.join(headers),[[r[h] for h in headers] for r in rows])
        rows[1]['resolved_target']='0x00000024'
        ledger_write()
        with self.assertRaisesRegex(ValueError,'differs'):
            index_dispatch_phases(42,db_path=self.db,root=self.root)
        rows[1]['resolved_target']='0x00000020'
        ledger_write()
        self.assertEqual(index_dispatch_phases(42,db_path=self.db,root=self.root)['new_dispatch_phase_rows'],4)
        self.assertEqual(index_dispatch_phases(42,db_path=self.db,root=self.root)['new_dispatch_phase_rows'],0)
        with Knowledge(self.db) as kb:
            key = 'unresolved-call:0x00000010:0x00000014'
            for phase,(relation,strength) in DISPATCH_PHASES.items():
                edge = kb.neighbors(key,relation,'out')[0]
                wanted = 'dispatch-raw-value:0x00001000' if phase=='attempted' else 'function:0x00000020'
                self.assertEqual((edge['node']['id'],edge['confidence']),(wanted,strength))
                self.assertEqual(kb.neighbors(wanted,relation,'in')[0]['node']['id'],key)
            ranking = kb.unseen_dispatch([42],subsystem='unassigned')
            self.assertEqual((ranking['static_sites'],ranking['observed_return'],ranking['unseen']),(2,1,1))
            self.assertEqual([row['site'] for row in ranking['sites']],['unresolved-call:0x00000010:0x00000018'])


class NativeIndexTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root/'observed.sqlite'
        self.obs = self.root/'run-42-observer.jsonl'
        self.obs.touch()
        self.manifest = self.root/'run-42-build.json'
        self.env = self.root/'launch.txt'
        self.marker = 'PORT_SPLIT_OBSERVER=' + str(self.obs)
        self.env.write_text(self.marker+'\n',encoding='utf8')
        write_json(self.manifest,{'sha256':_OBSERVER_BUILD,'environment':[self.marker]})

    def append(self, seq, flip, kind='sample', **fields):
        row = {'schema':1,'seq':seq,'flip':flip,'monotonic_us':seq*100,'kind':kind} | fields
        if kind == 'sample':
            row.setdefault('players',[])
        with self.obs.open('ab') as stream:
            stream.write(json.dumps(row).encode('utf8')+b'\n')

    def ingest(self, **kwargs):
        return ingest_run(42,self.obs,self.manifest,self.env,db_path=self.db,**kwargs)

    def test_append_bounds_replay_exact_hook_and_sample_summaries(self):
        self.append(1,298)
        self.append(2,299)
        self.append(3,299,'pistol_shot',slot=0,pawn_id=123,spawn_result=1)
        self.append(4,299,'damage',victim_slot=1,health_before=100,health_after=75)
        self.append(5,299,'kill_credit',killer_slot=0,victim_slot=1,kills=1)
        self.append(6,300)
        self.assertEqual(self.ingest(max_records=1)['new_records'],1)
        self.assertEqual(self.ingest(through_flip=299)['new_records'],4)
        self.assertEqual(self.ingest(through_flip=299)['new_records'],0)
        self.assertEqual(self.ingest()['new_records'],1)
        data = self.obs.read_bytes()
        with self.obs.open('ab') as stream:
            stream.write(b'{"schema":1,')
        self.assertEqual(self.ingest()['offset'],len(data))
        with self.obs.open('ab') as stream:
            stream.write(b'"seq":7,"flip":301,"monotonic_us":700,"kind":"sample","players":[]}\n')
        self.assertEqual(self.ingest()['new_records'],1)
        self.assertEqual(self.ingest()['new_records'],0)
        with NativeEvidence(self.db) as kb:
            self.assertEqual(kb.run(42)['sample_count'],4)
            self.assertEqual(kb.events(43),[])
            for event, pc, fn in zip(kb.events(42),('0x00303920','0x001459F4','0x000EF0D4'),
                                     ('0x00303488','0x001457E8','0x000EE760'),strict=True):
                actual = json.loads(data[event['byte_start']:event['byte_end']])
                self.assertEqual((actual['kind'],actual['seq'],actual['flip']),
                                 (event['kind'],event['seq'],event['flip']))
                self.assertEqual(kb.events(42,symbol='function:'+fn),[event])
                self.assertEqual(kb.events(42,symbol=pc,start_flip=299,end_flip=299),[event])
                self.assertEqual(event['guest_pc'],pc)
            self.assertEqual(kb.events(42,symbol='fragment:0x000EE7D8')[0]['payload']['kills'],1)
            self.assertEqual(kb.events(42,start_flip=300),[])
            buckets = kb.samples(42)
            self.assertEqual([(b['records'],b['first_flip'],b['last_flip']) for b in buckets],
                             [(2,298,299),(2,300,301)])
            self.assertEqual(kb.samples(42,start_flip=299,end_flip=299),buckets[:1])
            self.assertIsNone(buckets[0]['guest_pc'])
            sample = kb.sample(42,299)
            self.assertEqual(sample['record'],json.loads(data[sample['byte_start']:sample['byte_end']]))
            self.assertEqual(sample['source_line'],2)
            self.assertIsNone(kb.sample(42,297))
            with self.assertRaises(sqlite3.OperationalError):
                kb.conn.execute('DELETE FROM runs')

    def test_unknown_build_mismatched_environment_and_foreign_db(self):
        self.append(1,1,'pistol_shot',slot=0)
        write_json(self.manifest,{'sha256':'0'*64,'environment':[self.marker]})
        self.ingest()
        with NativeEvidence(self.db) as kb:
            row = kb.events(42)[0]
            self.assertIsNone(row['symbol'])
            self.assertIsNone(row['guest_pc'])
            self.assertIsNone(row['anchor_source'])
        write_json(self.manifest,{'sha256':_OBSERVER_BUILD,'environment':[self.marker]})
        with self.assertRaisesRegex(ValueError,'already bound'):
            self.ingest()
        self.env.write_text('PORT_SPLIT_OBSERVER=different.log',encoding='utf8')
        with self.assertRaisesRegex(ValueError,'not bound'):
            self.ingest()
        self.env.write_text(self.marker,encoding='utf8')
        self.db = self.root/'catalog.sqlite'
        with sqlite3.connect(self.db) as existing:
            existing.execute('CREATE TABLE nodes(id TEXT)')
        existing.close()
        saved = self.db.read_bytes()
        with self.assertRaisesRegex(ValueError,'different database'):
            self.ingest()
        self.assertEqual(self.db.read_bytes(),saved)

    def test_flight_measurement_binds_manifest_chassis_and_prefix(self):
        self.obs = self.root/'observer.jsonl'
        positions = [[0,0,1],[1,0,1],[2,0,1]]
        turns = [[1,0,0],[1,0,0],[0,-1,0]]
        for i in range(3):
            vehicle = dict(vehicle_id=20,seat_id=30,ship_state_id=3,position=positions[i],forward=turns[i])
            self.append(i+1,3*i+1,players=[dict(slot=0,pawn_id=10,pad_port=0,vehicle=vehicle)],
                        round_live=True,game_ms=i*1000)
        write_json(self.manifest,{'sha256':_OBSERVER_BUILD,'environment':['PORT_SPLIT_OBSERVER='+str(self.obs)]})
        ingest_run(42,self.obs,self.manifest,db_path=self.db)
        spans = {}
        for i,span in enumerate(('forward','turn')):
            spans[span] = dict(flips=[3*i+1,3*i+4],seconds=1,xy_ft=1,signed_forward_ft=1,turn_deg=-90*i,
                               chassis_z_change_ft=0,positions_ft=positions[i:i+2],ship_states=[3,3])
        doc = dict(run=42,round=1,port=0,observer_prefix_through_flip=7,verified_samples=3,
                   observer_prefix_sha256=hashlib.sha256(self.obs.read_bytes()).hexdigest(),
                   bound_pawn_vehicle_seat_pad=[10,20,30,0],spans=spans)
        receipt = self.root/'receipt.json'
        write_json(receipt,doc)
        self.assertEqual(ingest_flight_measurement(42,receipt,db_path=self.db)['new_spans'],2)
        self.assertEqual(ingest_flight_measurement(42,receipt,db_path=self.db)['new_spans'],0)
        with NativeEvidence(self.db) as reader:
            result = reader.measurements(42,symbol='function:0x00190E00')
            self.assertEqual(len(result),2)
            self.assertTrue(all(v['guest_pc'] is None for v in result))
            self.assertFalse(reader.events(42))
            self.assertFalse(reader.measurements(42,symbol='function:0x00303488'))
        doc['spans']['turn']['turn_deg'] = 90
        write_json(receipt,doc)
        with self.assertRaisesRegex(ValueError,'disagrees'):
            ingest_flight_measurement(42,receipt,db_path=self.db)
        doc['bound_pawn_vehicle_seat_pad'][1] = 1
        write_json(receipt,doc)
        with self.assertRaisesRegex(ValueError,'binding'):
            ingest_flight_measurement(42,receipt,db_path=self.db)
        doc['observer_prefix_sha256'] = '0'*64
        write_json(receipt,doc)
        with self.assertRaisesRegex(ValueError,'prefix'):
            ingest_flight_measurement(42,receipt,db_path=self.db)

    def boarding_fixture(self, run=42):
        folder = self.root/f'run-{run}'
        folder.mkdir()
        observer = folder/'observer.jsonl'
        build = folder/f'run-{run}-build.json'
        launch = folder/'launch.json'
        log = folder/'native.log'
        receipt = folder/'attempt.json'
        precommit = folder/'precommit.json'
        hashes = folder/'sha256.txt'
        gate = folder/'setup-gate.json'
        pad,attempt = pad_log()
        attempt = replace(attempt,run=run)
        records = trace()
        for row in records:
            row['players'][0].update(team=0,position=[1,2,3])
        inactive = records[0] | {'flip':99,'seq':99,'monotonic_us':99*33000,'round_live':False,'round_phase':4}
        observer.write_text(''.join(json.dumps(row)+'\n' for row in [inactive,*records]),encoding='utf8')
        log.write_bytes(pad.getvalue())
        doc = asdict(attempt)
        write_json(receipt,doc)
        readout = records[1]
        actor = readout['players'][0]
        commit = {key:doc[key] for key in ('run','round','slot','receipt_port','pre_flip','command')}
        commit |= {'native_sequence':readout['seq'],'guest_ms':readout['game_ms'],
                   'native_monotonic_us':readout['monotonic_us'],'candidate':actor['boarding_target'],
                   'life':[actor[key] for key in ('pawn_id','life_epoch','network_slot','pad_port','deaths')],
                   'actual_team':actor['team'],'pre_position':actor['position'],
                   'precommit_utc':'2001-01-01T00:00:00+00:00'}
        write_json(precommit,commit)
        write_json(launch,{'run':run,'sha256':_OBSERVER_BUILD,'observer':str(observer),
                           'launched_utc':'2000-12-31T23:59:59+00:00'})
        write_json(folder/'normal-close.json',{'run':run,'exited':True,'requested_utc':'2001-01-01T00:00:10+00:00'})
        write_json(build,{'run':run,'sha256':_OBSERVER_BUILD,'environment':['PORT_SPLIT_OBSERVER='+str(observer)]})
        self.boarding_pins(folder)
        ingest_run(run,observer,build,db_path=self.db)
        return receipt,hashes,gate,precommit

    @staticmethod
    def boarding_pins(folder):
        sources = ('observer.jsonl','native.log','launch.json','normal-close.json','attempt.json','precommit.json')
        (folder/'sha256.txt').write_text(''.join(f'{hashlib.sha256((folder/name).read_bytes()).hexdigest()}  {name}\n'
                                               for name in sources),encoding='utf8')

    def test_boarding_ingest_replay_dispute_and_copied_source(self):
        receipt,hashes,gate,precommit = self.boarding_fixture()
        settings = {'setup_gate_sha256':'0'*64,'db_path':self.db}
        with patch.object(knowledge, '_boarding_scene', return_value={'map_id':'multi01'}) as scene:
            args = (42,receipt,hashes,gate,100)
            self.assertEqual(ingest_boarding(*args,precommit=precommit,**settings)['new_attempts'],1)
            self.assertEqual(ingest_boarding(*args,precommit=precommit,**settings)['new_attempts'],0)
            with NativeEvidence(self.db) as query:
                result, = query.boarding(42)
                self.assertEqual((result['outcome'],result['admitted_button'],result['entered_flip']),
                                 ('boarded','CIRCLE',104))
                self.assertEqual(result['actor']['life_epoch'],1)
                self.assertEqual(result['target_intent'],'caller_declared')
                self.assertFalse(result['precommit']['timing_verified'])
                self.assertEqual(result['scene']['map_id'],'multi01')
                self.assertEqual(result['sources']['receipt']['path'],str(receipt))
                self.assertEqual(query.run(42)['boarding_outcomes'],[{'outcome':'boarded','button':'CIRCLE','flip':103}])
                self.assertEqual(query.events(42),[])
            scene.return_value = {'map_id':'multi03'}
            with self.assertRaisesRegex(ValueError,'already indexed'):
                ingest_boarding(*args,precommit=precommit,**settings)
            copied_receipt,copied_hashes,copied_gate,copied_precommit = self.boarding_fixture(run=43)
            with self.assertRaisesRegex(ValueError,'another run'):
                ingest_boarding(43,copied_receipt,copied_hashes,copied_gate,100,
                                precommit=copied_precommit,**settings)
            with NativeEvidence(self.db) as query:
                self.assertEqual(query.boarding(42),[result])
                self.assertEqual(query.boarding(43),[])

    def test_boarding_rejects_bad_source_bad_precommit_and_unsupported_button(self):
        receipt,hashes,gate,precommit = self.boarding_fixture()
        args = (42,receipt,hashes,gate,100)
        settings = {'setup_gate_sha256':'0'*64,'db_path':self.db}
        with self.assertRaisesRegex(ValueError,'archived precommit'):
            ingest_boarding(*args,**settings)
        with self.assertRaisesRegex(ValueError,'Expected button disagrees'):
            ingest_boarding(*args,precommit=precommit,expected_button='SQUARE',**settings)
        with self.assertRaisesRegex(ValueError,'native phase boundary'):
            ingest_boarding(42,receipt,hashes,gate,99,precommit=precommit,**settings)
        doc = json.loads(precommit.read_bytes())
        attempt = json.loads(receipt.read_bytes())
        other_target = attempt['expected_target'] | {'entity_id':123}
        write_json(receipt,attempt | {'expected_target':other_target})
        self.boarding_pins(precommit.parent)
        with self.assertRaisesRegex(ValueError,'does not bind the intended pilot seat'):
            ingest_boarding(*args,precommit=precommit,**settings)
        write_json(receipt,attempt)
        write_json(precommit,doc | {'precommit_utc':'2001-01-02T00:00:00+00:00'})
        self.boarding_pins(precommit.parent)
        with self.assertRaisesRegex(ValueError,'outside the pinned launch and close interval'):
            ingest_boarding(*args,precommit=precommit,**settings)
        write_json(precommit,doc)
        self.boarding_pins(precommit.parent)
        doc['life'][1] += 1
        write_json(precommit,doc)
        with self.assertRaisesRegex(ValueError,'source fingerprint'):
            ingest_boarding(*args,precommit=precommit,**settings)
        self.boarding_pins(precommit.parent)
        with self.assertRaisesRegex(ValueError,'precommit disagrees'):
            ingest_boarding(*args,precommit=precommit,**settings)
        doc = json.loads(receipt.read_bytes())
        doc['receipt_port'] = 'bad'
        write_json(receipt,doc)
        self.boarding_pins(precommit.parent)
        with self.assertRaisesRegex(ValueError,'native pad receipt port|PadReceipt port'):
            ingest_boarding(*args,precommit=precommit,**settings)
        with NativeEvidence(self.db) as query:
            self.assertEqual(query.boarding(42),[])

    def test_boarding_gate_uses_two_distinct_pinned_originals(self):
        def capture(name, contents):
            path = self.root/name
            path.write_bytes(contents)
            return {'path':str(path),'sha256':hashlib.sha256(contents).hexdigest()}

        first = capture('run-42-t020.png',b'synthetic first capture')
        second = capture('run-42-t021.png',b'synthetic second capture')
        mixed = capture('run-43-t022.png',b'synthetic other run')
        relabel = capture('run-42-t022.png',b'synthetic first capture')
        gate = self.root/'setup-proof.json'

        def pin(key, frames):
            write_json(gate,{'run':42,key:frames})
            return hashlib.sha256(gate.read_bytes()).hexdigest()

        for key in ('matches','frames'):
            sha256 = pin(key,[first,second])
            images,digest = _boarding_setup_images(42,gate,sha256)
            self.assertEqual(digest,sha256)
            self.assertEqual([row[2]['capture_index'] for row in images],[20,21])
        for candidates,error in (([first],'at least two'),([first,first],'distinct'),([first,relabel],'distinct'),
                                 ([first,mixed],'different run'),([first,second | {'elapsed':22}],'index')):
            with self.subTest(error=error), self.assertRaisesRegex(ValueError,error):
                _boarding_setup_images(42,gate,pin('frames',candidates))
        sha256 = pin('matches',[first,second])
        pin('matches',[first,first])
        with self.assertRaisesRegex(ValueError,'independently pinned SHA-256'):
            _boarding_setup_images(42,gate,sha256)

    def test_transaction_rolls_back_incomplete_batch_and_rejects_rewritten_checkpoint(self):
        self.append(1,1)
        self.ingest()
        self.append(2,2)
        self.append(3,1)
        with self.assertRaisesRegex(ValueError,'restarted'):
            self.ingest()
        with NativeEvidence(self.db) as kb:
            self.assertEqual((kb.run(42)['lines'],kb.run(42)['sample_count']),(1,1))
        self.obs.write_bytes(self.obs.read_bytes().replace(b'"seq": 1',b'"seq": 0',1))
        with self.assertRaisesRegex(ValueError,'rewritten'):
            self.ingest()


@unittest.skipUnless(os.environ.get('WARHAWK_VERIFY_LOCAL_KNOWLEDGE') == '1','requires a local decoded corpus')
class LocalIndexTests(unittest.TestCase):
    def test_unseen_dispatch_matches_independent_static_corpus_and_frozen_returns(self):
        from .knowledge import ROOT
        sources = ROOT/RUNTIME_EDGES
        calls = ROOT/'work/re/full-pass/decomp/calls.tsv'
        functions = ROOT/'work/re/full-pass/functions.tsv'
        with functions.open(encoding='utf8') as stream:
            groups = {r['address']:r['subsystem'] or 'unassigned' for r in csv.DictReader(stream,delimiter='\t')}
        with calls.open(encoding='utf8') as stream:
            sites = {(r['caller'],r['site']) for r in csv.DictReader(stream,delimiter='\t') if not r['callee']}
        self.assertEqual(len(sites),7918)

        def observed_phases(runs):
            phases = {phase:set() for phase in DISPATCH_PHASES}
            for run in runs:
                with (sources/f'run-{run}-authenticated-phases.tsv').open(encoding='utf-8-sig') as stream:
                    for r in csv.DictReader(stream,delimiter='\t'):
                        phases[r['phase']].add((r['caller'],r['site']))
            return phases

        run_sets = [[225,226]]
        if (sources/'run-227-authenticated-phases.tsv').is_file():
            run_sets.append([225,226,227])
        with Knowledge() as kb:
            for candidates in run_sets:
                phases = observed_phases(candidates)
                returned = sites & phases['returned']
                missing = sites - returned
                ranking = kb.unseen_dispatch(candidates,limit=500)
                self.assertEqual((ranking['static_sites'],ranking['observed_return'],ranking['unseen']),
                                 (len(sites),len(returned),len(missing)))
                no_phase = missing - set().union(*phases.values())
                self.assertEqual((ranking['observed_without_return'],ranking['no_observed_phase']),
                                 (len(missing)-len(no_phase),len(no_phase)))
                expected = Counter(groups.get(caller,'unassigned') for caller,_ in missing)
                order = [(r['subsystem'],r['unseen']) for r in ranking['ranked_subsystems'] if r['unseen']]
                self.assertEqual(order,sorted(expected.items(),key=lambda row:(-row[1],row[0])))
                for name in ('vehicles','weapons'):
                    examples = kb.unseen_dispatch(candidates,subsystem=name,limit=500)['sites']
                    callers = Counter(caller for caller,_ in missing if groups.get(caller,'unassigned')==name)
                    ranked = sorted((item for item in missing if groups.get(item[0],'unassigned')==name),
                                    key=lambda item:(-callers[item[0]],*item))
                    for example,(caller,site) in zip(examples,ranked,strict=False):
                        self.assertEqual(example['site'],f'unresolved-call:{caller}:{site}')
                        self.assertEqual(example['observed_phases'],[phase for phase,seen in phases.items()
                                                                    if (caller,site) in seen])
                        self.assertTrue(example['source_row'] and example['caller_source_row'])
                    self.assertEqual(len(examples),min(500,len(ranked)))

    def test_cumulative_dispatch_uses_frozen_union_by_phase(self):
        from .knowledge import ROOT
        directory = ROOT/RUNTIME_EDGES
        if not (directory/'run-227-authenticated-phases.tsv').is_file():
            self.skipTest('requires the frozen run 227 capture')
        groups = {}
        for run in (225,226,227):
            with (directory/f'run-{run}-authenticated-phases.tsv').open(encoding='utf-8-sig') as stream:
                groups[run] = list(csv.DictReader(stream,delimiter='\t'))
        with Knowledge() as kb:
            for phase,(relation,strength) in DISPATCH_PHASES.items():
                def pairs(run):
                    return {(r['caller'],r['site'],r['raw_target'] if phase=='attempted' else r['resolved_target'])
                            for r in groups[run] if r['phase']==phase}
                previous = pairs(225)|pairs(226)
                current = pairs(227)
                combined = previous|current
                comparison = kb.compare_dispatch(227,[225,226,225],phase=phase)
                self.assertEqual(comparison['baseline'],[225,226])
                self.assertEqual((comparison['current_pairs'],comparison['baseline_pairs'],comparison['shared_pairs'],
                                  comparison['new_pairs'],comparison['union_pairs']),
                                 (len(current),len(previous),len(previous&current),len(current-previous),len(combined)))
                self.assertEqual(comparison['new_sites'],len({(caller,site) for caller,site,_ in current}-
                                                             {(caller,site) for caller,site,_ in previous}))
                columns = "src,dst,json_extract(details,'$.source_line'),confidence"
                predicate = "WHERE relation=? AND json_extract(details,'$.run')=227"
                fwd = list(map(tuple,kb.conn.execute(f'SELECT {columns} FROM edges INDEXED BY outgoing {predicate}',(relation,))))
                rev = list(map(tuple,kb.conn.execute(f'SELECT {columns} FROM edges INDEXED BY incoming {predicate}',(relation,))))
                self.assertEqual(Counter(fwd),Counter(rev))
                expected = {int(r['line']):r for r in groups[227] if r['phase']==phase}
                for src,dst,line,confidence in fwd:
                    row = expected.pop(line)
                    prefix = 'guest-callsite:' if row['site']=='0x00012588' else 'unresolved-call:'
                    self.assertEqual(src,prefix+row['caller']+':'+row['site'])
                    self.assertEqual(confidence,strength)
                    if phase=='attempted':
                        self.assertEqual(dst,'dispatch-raw-value:'+row['raw_target'])
                    else:
                        self.assertEqual(dst.split(':',1)[1],row['resolved_target'])
                self.assertFalse(expected)

    def test_run226_and_strict_gameplay_window_are_separate(self):
        from .knowledge import ROOT,RUNTIME_EDGES
        directory = ROOT/RUNTIME_EDGES
        with (directory/'run-226-authenticated-phases.tsv').open(encoding='utf8') as stream:
            source = {int(r['line']):r for r in csv.DictReader(stream,delimiter='\t')}
        with Knowledge() as kb:
            for phase,(relation,strength) in DISPATCH_PHASES.items():
                cols="src,dst,json_extract(details,'$.source_line'),confidence"
                filters="WHERE relation=? AND json_extract(details,'$.run')=226"
                fwd = set(map(tuple,kb.conn.execute(f'SELECT {cols} FROM edges INDEXED BY outgoing {filters}',(relation,))))
                rev = set(map(tuple,kb.conn.execute(f'SELECT {cols} FROM edges INDEXED BY incoming {filters}',(relation,))))
                self.assertEqual(fwd,rev)
                for src,dst,line,confidence in fwd:
                    row = source.pop(line)
                    idx = 'guest-callsite:' if row['site']=='0x00012588' else 'unresolved-call:'
                    self.assertEqual(src,idx+row['caller']+':'+row['site'])
                    self.assertEqual(confidence,strength)
                    self.assertEqual((phase,dst),(row['phase'],'dispatch-raw-value:'+row['raw_target']
                                            if phase=='attempted' else 'function:'+row['resolved_target']))
            self.assertFalse(source)
            overall = kb.compare_dispatch(226,225)
            self.assertEqual((overall['new_pairs'],overall['new_sites'],overall['union_pairs']),(1523,1132,3066))
            window = kb.neighbors('runtime-capture:226','has_observed_window','out')[0]['node']
            self.assertEqual(len(kb.neighbors(window['id'],'window_observed_callsite','out',500)),27)
            for phase in DISPATCH_PHASES:
                delta = kb.compare_dispatch(226,225,window=window['id'],phase=phase)
                self.assertEqual((delta['new_pairs'],delta['new_sites'],delta['shared_pairs']),(31,27,0))
            self.assertEqual(window['details']['flips'],727)
            with self.assertRaises(ValueError):
                kb.compare_dispatch(225,226,window=window['id'])

    def test_run225_phases_round_trip_to_frozen_ledger(self):
        from .knowledge import ROOT,RUNTIME_EDGES
        directory = ROOT/RUNTIME_EDGES
        path = directory/'run-225-authenticated-phases.tsv'
        with path.open(encoding='utf-8-sig') as stream:
            source = {int(r['line']):r for r in csv.DictReader(stream,delimiter='\t')}
        expected = json.loads((directory/'run-225-summary.json').read_bytes())['persisted_phase_rows']
        with Knowledge() as kb:
            capture = kb.get('runtime-capture:225')
            self.assertEqual(capture['details']['trace_sha256'],next(iter(source.values()))['trace_sha256'])
            sets = {}
            for phase,(relation,strength) in DISPATCH_PHASES.items():
                columns = "src,dst,source_row,confidence,json_extract(details,'$.source_line')"
                forward = list(kb.conn.execute(f"""SELECT {columns} FROM edges INDEXED BY outgoing
                            WHERE relation=? AND json_extract(details,'$.run')=225""",(relation,)))
                backward = list(kb.conn.execute(f"""SELECT {columns} FROM edges INDEXED BY incoming
                            WHERE relation=? AND json_extract(details,'$.run')=225""",(relation,)))
                self.assertEqual(set(map(tuple,forward)),set(map(tuple,backward)))
                self.assertEqual(len(forward),expected[phase])
                sets[phase] = set()
                for src,dst,_,confidence,line in forward:
                    row = source.pop(line)
                    site = row['site']
                    prefix = 'guest-callsite:' if site=='0x00012588' else 'unresolved-call:'
                    self.assertEqual(src,prefix+row['caller']+':'+site)
                    self.assertEqual(confidence,strength)
                    dest = ('dispatch-raw-value:'+row['raw_target'] if phase=='attempted' else
                            'function:'+row['resolved_target'])
                    self.assertEqual(dst,dest)
                    self.assertEqual(phase,row['phase'])
                    sets[phase].add((site,dst))
            self.assertFalse(source)
            self.assertEqual(sets['invoked']-sets['returned'],{('0x0056971C','function:0x005510A8')})
            self.assertEqual(len({site for site,_ in sets['returned'] if site!='0x00012588'}),945)
            scoped = kb.compare_dispatch(225,225,start_line=1,end_line=4,limit=1)
            self.assertEqual((scoped['current_pairs'],scoped['shared_pairs'],scoped['new_pairs']),(1,1,0))
            self.assertEqual(scoped['union_pairs'],len(sets['returned']))

    def test_frozen_run224_and_supplemental_roles(self):
        from .knowledge import ROOT,GAMEPLAY_ROLES
        path = ROOT/'work/team/lead-20261128/integration/run-224-edge-evidence.tsv'
        with path.open(encoding='utf8') as stream:
            records = list(csv.DictReader(stream,delimiter='\t'))
        with Knowledge() as kb:
            pairs = kb.conn.execute("""SELECT src,dst,confidence,details FROM edges
                       WHERE relation='observed_dispatch_attempt' AND json_extract(details,'$.run')=224""")
            observed = {}
            for src,dst,confidence,data in pairs:
                self.assertEqual(confidence,'observed_pre_lookup')
                detail = json.loads(data)
                self.assertEqual(detail['outcome'],'pre_lookup_attempt')
                reverse = kb.neighbors(dst,'observed_dispatch_attempt','in',500)
                self.assertTrue(any(r['node']['id']==src and r['details']==detail for r in reverse))
                for line in detail['source_lines']:
                    observed[line] = (detail['caller'],detail['site'],dst,detail['static_opd'])
            expected = {int(r['log_line']):(r['caller'],r['site'],'function:'+r['target'],r['opd']) for r in records}
            self.assertEqual(observed,expected)
            groups = kb.neighbors('runtime-capture:224','records_dispatch_at','out')
            self.assertEqual(len(groups),2)
            self.assertEqual(sum(len(kb.neighbors(r['node']['id'],'observed_dispatch_attempt','out',500))
                                 for r in groups),len(expected))
            supplements = [json.loads(s) for s in (ROOT/GAMEPLAY_ROLES).read_bytes().splitlines()]
            for row in supplements:
                evidence = kb.neighbors('function:'+row['address'],'supported_gameplay_role','out')
                self.assertEqual(len(evidence),1)
                self.assertEqual(evidence[0]['node']['details']['role'],row['proof']['role'])
            self.assertEqual(kb.stats()['sources']['supplemental_gameplay_roles'],len(supplements))

    def test_script_dispatch_coverage_and_receivers(self):
        from .knowledge import ROOT
        root = ROOT/'work/team/resume-20261129'
        dispatch = json.loads((root/'ghidra-scripts/dispatch.json').read_bytes())
        with Knowledge() as kb:
            observations = kb.conn.execute("""SELECT src,dst,source_row,details FROM edges
                                               WHERE relation='script_native_calls'""")
            total = 0
            actual_return_counts = Counter()
            for member, native, pointer, details in observations:
                _,_,index,kind,num = pointer.split('/')
                script = dispatch['scripts'][int(index)]
                data = json.loads(details)
                self.assertEqual(member,'tvm3-member:'+script['member'])
                self.assertEqual(native,'tvm3-native:'+num)
                self.assertEqual(data['word_pcs'],script[kind][num])
                self.assertEqual(data['return_classes'],script['native_return_counts'][num])
                self.assertEqual(data['count'],len(data['word_pcs']))
                for mode,n in data['return_classes'].items():
                    actual_return_counts[(native,mode)] += n
                total += data['count']
            self.assertEqual(total,sum(sum(map(len,s['call_word_pcs'].values())) for s in dispatch['scripts']))
            for mode,site in dispatch['native_dispatch_sites'].items():
                call = f"unresolved-call:{dispatch['interpreter']}:{site['descriptor_call']}"
                edges = kb.neighbors(call,'script_dispatch_candidate','out',500)
                self.assertEqual({x['node']['id']:x['details']['reachable_callsites'] for x in edges},
                                 {key:n for (key,m),n in actual_return_counts.items() if m==mode})
            for number,row in dispatch['natives'].items():
                key = 'tvm3-native:'+number
                edge = kb.neighbors(key,'native_implementation','out')[0]
                self.assertEqual(edge['node']['id'],'function:'+row['target'])
                self.assertTrue(any(e['node']['id']==key for e in kb.neighbors(edge['node']['id'],
                                                                                 'native_implementation','in',500)))
            negative = 'tvm3-member:booster02/levels/multi/multi08/modeler_test.tvm3'
            self.assertTrue(kb.neighbors(negative,'script_native_calls','out'))
            self.assertFalse(kb.neighbors(negative,'names_script_path','in'))
            with (root/'ghidra-indirect/site-ledger.tsv').open(encoding='utf8') as stream:
                for row in csv.DictReader(stream,delimiter='\t'):
                    site = 'unresolved-call:'+row['caller']+':'+row['site']
                    hits = kb.neighbors(site,'indirect_'+row['after'],'out')
                    self.assertTrue(hits)
                    if row['after'] != 'exact':
                        self.assertFalse(kb.neighbors(site,'indirect_exact','out'))
                    self.assertTrue(all(e['details']['boundary']==row['boundary'] for e in hits))
            corpus = root/'ghidra-indirect/corpus'
            fold = next((d for d in (corpus/'with-reviewed',corpus/'baseline') if (d/'summary.json').is_file()),None)
            if fold:
                summary = json.loads((fold/'summary.json').read_bytes())
                saved = kb.stats()
                self.assertEqual(saved['edges']['indirect_dispatch_shape'],summary['targetless_sites'])
                self.assertEqual(saved['edges'].get('triage_candidate',0),summary['candidate_rows'])
                self.assertEqual(sum(saved['edges'].get(relation,0) for relation in
                                     ('triage_exact_target','triage_receiver_exact_target')),summary['exact_rows'])

    def test_all_layout_model_aggregates_match_decoded_rows(self):
        from .maps import MapAtlas
        directory = MapAtlas().placement_root
        index = json.loads((directory/'index.json').read_bytes())
        expected = Counter()
        for row in index:
            manifest = json.loads((directory/row['map']/(row['layout']+'.json')).read_bytes())
            layout = f"layout:{row['map']}:{row['layout']}"
            for placement in manifest['vehicles']:
                for field,role in (('model','placed'),('paired_model','team_pair')):
                    if placement.get(field) is not None:
                        expected[(layout,'placement-model:'+str(placement[field]),role)] += 1
        with Knowledge() as kb:
            observed = kb.conn.execute("""SELECT src,dst,json_extract(details,'$.role'),
                       json_extract(details,'$.rows') FROM edges WHERE relation='has_model_class'""").fetchall()
            self.assertEqual(len(observed),len(expected))
            self.assertEqual({(a,b,role):count for a,b,role,count in observed},expected)
            self.assertEqual(len(index),kb.stats()['sources']['placement_manifests'])
            self.assertEqual(kb.conn.execute('PRAGMA integrity_check').fetchone()[0],'ok')
            self.assertIsNone(kb.conn.execute('PRAGMA foreign_key_check').fetchone())


if __name__ == '__main__':
    unittest.main()
