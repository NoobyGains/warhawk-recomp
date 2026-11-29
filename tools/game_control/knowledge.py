"""Build and query an offline, provenance-bearing index of Warhawk 01.50 metadata."""

import argparse
import ast
import csv
from dataclasses import asdict
from datetime import datetime
import hashlib
from io import BytesIO, TextIOWrapper
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import tempfile
from collections import defaultdict
from urllib.parse import quote


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB = Path('D:/tmp/wh-knowledge-20261129/knowledge.sqlite')
DEFAULT_RUN_DB = DEFAULT_DB.with_name('native-evidence.sqlite')
DECODED = Path('D:/tmp/wh-decode')
ATLAS = 'work/team/resume-20261129/model-atlas/atlas.json'
DLC_ATLAS = 'work/team/resume-20261129/model-atlas/dlc/combined-model-atlas.json'
RUNTIME_EDGES = 'work/team/resume-20261129/ghidra-runtime-edges'
GAMEPLAY_ROLES = 'work/team/resume-20261129/ghidra-roles/gameplay/roles.jsonl'
DISPATCH_PHASES = {
    'attempted':('observed_raw_dispatch_target','dispatcher_received_branch'),
    'resolved':('observed_lookup_target','registered_implementation_selected'),
    'invoked':('observed_invocation_boundary','invocation_committed'),
    'returned':('observed_implementation_return','selected_implementation_returned'),
}
VERSION = 1

SCHEMA = """
CREATE TABLE nodes (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, label TEXT NOT NULL, confidence TEXT NOT NULL,
    source TEXT NOT NULL, source_row TEXT NOT NULL, details TEXT NOT NULL
);
CREATE TABLE edges (
    src TEXT NOT NULL REFERENCES nodes(id), relation TEXT NOT NULL,
    dst TEXT NOT NULL REFERENCES nodes(id), confidence TEXT NOT NULL,
    source TEXT NOT NULL, source_row TEXT NOT NULL, details TEXT NOT NULL
);
CREATE TABLE counts (key TEXT PRIMARY KEY, n INTEGER NOT NULL);
CREATE VIRTUAL TABLE node_search USING fts5(id, kind, label, content='nodes', content_rowid='rowid');
"""


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def _rows(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream, delimiter='\t')
        for row in reader:
            yield reader.line_num, row


def _load(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))

def _file_hash(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def _addr(raw):
    return f'0x{int(raw, 16):08X}'

def _pointer(key):
    return str(key).replace('~','~0').replace('/','~1')


def _literal_lines(path):
    """Map quoted identifiers to the first physical line that declares them."""
    tree = ast.parse(Path(path).read_text(encoding='utf-8-sig'))
    lines = {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            for word in n.value.split():
                lines.setdefault(word,n.lineno)
    return lines


class _Writer:
    def __init__(self, conn, root):
        self.conn = conn
        self.root = Path(root).resolve()
        self.counts = {}
        self.symbols = {}
        self.preload_origin = None
        self.placement_classes = {}
        self.backups = {}

    def path(self, path):
        path = Path(path).resolve()
        return (path.relative_to(self.root) if path.is_relative_to(self.root) else path).as_posix()

    def count(self, key, n=1):
        self.counts[key] = self.counts.get(key, 0) + n

    def node(self, key, kind, label, source, row, confidence='observed', details=None):
        self.conn.execute('INSERT INTO nodes VALUES(?,?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING',
                          (key, kind, label, confidence, source, str(row), _json(details or {})))
        return key

    def edge(self, src, rel, dst, source, row, confidence='observed', details=None):
        self.conn.execute('INSERT INTO edges VALUES(?,?,?,?,?,?,?)',
                          (src, rel, dst, confidence, source, str(row), _json(details or {})))

    def code(self, functions, calls):
        source = self.path(functions)
        for line, row in _rows(functions):
            address = _addr(row['address'])
            kind = row['row_kind']
            node = f'{kind}:{address}'
            if address in self.symbols:
                raise ValueError(f'Duplicate symbol address {address} at {source}:{line}')
            self.symbols[address] = node
            self.node(node, kind, row['name'] or address, source, line, row['name_confidence'] or 'unknown',
                      {k: row[k] for k in ('address','end','size','insns','subsystem','c_identifier') if row.get(k)})
            if row.get('subsystem'):
                name = row['subsystem']
                sub = self.node(f'subsystem:{name}', 'subsystem', name, source, line)
                self.edge(node, 'in_subsystem', sub, source, line, row.get('subsystem_confidence') or 'unknown')
            self.count('inventory_rows')
        source = self.path(calls)
        for line, row in _rows(calls):
            caller, site = _addr(row['caller']), _addr(row['site'])
            a = self.symbols.get(caller) or self.node(f'address:{caller}', 'address', caller, source, line, 'unknown')
            b = None
            confidence = 'observed'
            if row['callee']:
                addr = _addr(row['callee'])
                b = self.symbols.get(addr) or self.node(f'address:{addr}', 'address', addr, source, line, 'unknown')
            else:
                b = self.node(f'unresolved-call:{caller}:{site}', 'unresolved-call',
                              f'Unknown target at {site}', source, line, 'unknown')
                confidence = 'unknown'
            self.edge(a, 'calls', b, source, line, confidence, {'site': site, 'kind': row['kind']})
            self.count('callsites')

    def placements(self, base):
        index = _load(base / 'index.json')
        indexed = set()
        groups = {'vehicles':'vehicle', 'spawn_points':'spawn', 'pickups':'pickup',
                  'territories':'territory', 'dependent_territories':'dependent-territory',
                  'collection':'collection', 'objectives':'objective', 'lights':'light'}
        for item in index:
            map_id, layout_id = item['map'], item['layout']
            path = base / map_id / (layout_id + '.json')
            if not path.resolve().is_relative_to(base.resolve()) or (map_id, layout_id) in indexed:
                raise ValueError(f'Invalid or duplicated placement manifest: {map_id}/{layout_id}')
            indexed.add((map_id, layout_id))
            source, data = self.path(path), _load(path)
            if (data['map'], data['layout']) != (map_id, layout_id):
                raise ValueError(f'Placement manifest identity mismatch in {source}')
            m = self.node(f'map:{map_id}', 'map', data.get('map_name') or map_id, source, '/map')
            layout = self.node(f'layout:{map_id}:{layout_id}', 'layout', f'{map_id} {layout_id}', source, '/layout',
                               details={'mode': data.get('mode_name'), 'map':map_id, 'layout':layout_id,
                                        'script_sources':data.get('sources',[])})
            self.edge(m, 'has_layout', layout, source, '/layout')
            for group, kind in groups.items():
                for i, record in enumerate(data.get(group, [])):
                    ptr = f'/{group}/{i}'
                    site = record.get('src', '')
                    label = record.get('asset') or record.get('name') or kind
                    # The script's instruction location survives array reordering.
                    # An index disambiguates records when a placement has no source location.
                    loc = quote(site, safe='') if site else str(i)
                    key = f'placement:{map_id}:{layout_id}:{kind}:{loc}'
                    details = {k:record[k] for k in ('x','y','z','heading_deg','kind','type','zone','id','team','min_level','src') if k in record}
                    affected = self.conn.total_changes
                    self.node(key, kind, str(label), source, ptr, details=details)
                    if self.conn.total_changes == affected:
                        key += f':{i}'
                        self.node(key, kind, str(label), source, ptr, details=details)
                    self.edge(layout, 'has_' + kind.replace('-','_'), key, source, ptr)
                    for field, name_field, relation in (('model','asset','uses_model'),('paired_model','paired_asset','paired_model')):
                        if field in record and record[field] is not None:
                            value, name = record[field], record.get(name_field)
                            model = self.node(f'placement-model:{value}', 'placement-model', name or f'Model {value}',
                                              source, ptr + '/' + field, 'decoded' if name else 'unknown',
                                              {'model_id':value})
                            self.edge(key, relation, model, source, ptr + '/' + field, 'decoded')
                            role = 'placed' if field == 'model' else 'team_pair'
                            group_key = (layout,model,role)
                            count = self.placement_classes.get(group_key,(None,None,0))[2]
                            self.placement_classes[group_key] = (source,'/'+group,count+1)
                    self.count('placement_' + group)
            self.count('placement_manifests')

    def assets(self, inventory):
        source = self.path(inventory)
        for line, row in _rows(inventory):
            if row['ext'].lower().lstrip('.') != 'ngp':
                continue
            path = row['path'].replace('\\','/')
            previous = self.conn.execute('SELECT details FROM nodes WHERE id=?',('asset:'+path,)).fetchone()
            if previous and json.loads(previous[0])['sha256'] != row['sha256']:
                raise ValueError(f'Conflicting SHA256 for asset path {path}')
            asset = self.node('asset:' + path, 'asset', Path(path).stem, source, line,
                              details={'path':path,'sha256':row['sha256'],'bytes':int(row['bytes'])})
            digest = row['sha256']
            blob = self.node('digest:' + digest, 'digest', digest, source, line)
            self.edge(asset, 'has_digest', blob, source, line)
            self.count('asset_manifest_rows')

    def backup_inventory(self, path):
        doc, source = _load(path), self.path(path)
        scope = quote(Path(doc['backup']).name,safe='')
        for archive, record in doc['archives'].items():
            ptr = '/archives/' + archive
            archive_id = f'backup-archive:{scope}:{archive}'
            self.backups[archive] = archive_id
            self.node(archive_id,'backup-archive',archive,source,ptr,'backup_inventory',
                      {'capture_scope':'backup only','backup_root':doc['backup'],'path':record['path'],
                       'bytes':record['bytes'],'members':record['members']})
            for map_id, observed in record['maps'].items():
                if not any(observed.get('extensions',{}).values()):
                    continue
                if not self.conn.execute('SELECT 1 FROM nodes WHERE id=?',('map:'+map_id,)).fetchone():
                    continue
                self.edge('map:'+map_id,'backup_contains_map_files',archive_id,source,ptr+'/maps/'+map_id,
                          'backup_inventory',{'world_triplet':observed.get('world_triplet',{}),
                                              'extensions':observed['extensions']})
            for j, member in enumerate(record.get('format_triples',())):
                ref = f'{ptr}/format_triples/{j}'
                key = 'backup-member:' + scope + ':' + archive + ':' + member['path']
                self.node(key,'backup-member',Path(member['path']).name,source,ref,'backup_inventory',
                          {'member':member['path'],'bytes':member['bytes']})
                self.edge(archive_id,'lists_backup_member',key,source,ref,'backup_inventory')
            self.count('backup_archives')

    def map_catalog(self, decoded):
        from .maps import MAPS, MapAtlas
        catalog = MapAtlas(decode_root=decoded, source_root=self.root)
        source = 'tools/game_control/maps.py'
        lines = _literal_lines(self.root/source)
        for definition in MAPS:
            map_id = definition.map_id
            key = self.node('map:' + map_id, 'map', definition.name, source, lines[map_id])
            info = catalog.map_info(map_id)
            self.conn.execute('UPDATE nodes SET label=?, details=json_patch(details,?) WHERE id=?',
                              (definition.name,_json({'engine_id':definition.engine_id, 'content':info.content,
                                      'geometry_files':info.geometry_files, 'navigation_file':info.navigation_file,
                                      'collision_file':info.collision_file, 'navigation_cell_ft':info.navigation_cell_ft,
                                      'aliases':definition.aliases,'catalog_source':source + ':' + str(lines[map_id])}),key))
            for item in catalog.layouts(map_id):
                lid = f'layout:{map_id}:{item.layout_id}'
                ptr = f'MapAtlas.layouts/{map_id}/{item.layout_id}'
                exists = self.conn.execute('SELECT 1 FROM nodes WHERE id=?', (lid,)).fetchone()
                self.node(lid, 'layout', item.name or item.layout_id, source, ptr,
                          'decoded' if item.status == 'decoded' else item.status)
                if not exists:
                    self.edge(key, 'has_layout', lid, source, ptr)
                self.conn.execute('UPDATE nodes SET label=coalesce(?,label), details=json_patch(details,?) WHERE id=?',
                                  (item.name, _json({'catalog_status':item.status,'display_name':item.name,
                                   'catalog_source':source + '#' + ptr, 'manifests':item.manifests,
                                   'shells':item.shells,'scripts':item.scripts}), lid))
            self.count('catalog_maps')

    def model_atlas(self, path):
        doc, source = _load(path), self.path(path)
        for i, asset in enumerate(doc['assets']):
            key = 'asset:' + asset['path']
            info = self.conn.execute('SELECT details FROM nodes WHERE id=?',(key,)).fetchone()
            if not info or json.loads(info[0])['sha256'] != asset['sha256']:
                raise ValueError(f"Asset atlas does not match inventory: {asset['path']}")
            ptr = f'/assets/{i}'
            self.conn.execute('UPDATE nodes SET details=json_patch(details,?) WHERE id=?',
                              (_json({k:asset.get(k) for k in ('container_object_id','status','aspects','aliases')}), key))
            for j, origin in enumerate(asset.get('sources',())):
                if origin.get('source_kind') == 'recovered_backup' and asset['archive'] in self.backups:
                    self.edge(self.backups[asset['archive']],'contains_recovered_asset',key,source,
                              f'{ptr}/sources/{j}','backup_inventory',
                              {'archives':origin['archives'],'runtime_mount_verified':False})
            for map_id, reasons in asset.get('map_evidence', {}).items():
                for j, reason in enumerate(reasons):
                    self.edge('map:'+ map_id,'references_asset',key,source,f'{ptr}/map_evidence/{map_id}/{j}',
                              'derived',{'basis':reason})
            for j, obj in enumerate(asset.get('object_table', ())):
                ref = f'{ptr}/object_table/{j}'
                oid = f"model-object:{asset['path']}:{obj['index']}"
                label = obj.get('name') or f"{asset['name']} object {obj['index']}"
                self.node(oid, 'model-object', label, source, ref, 'decoded', obj)
                self.edge(key, 'has_object', oid, source, ref, 'decoded')
            self.count('atlas_assets')
        for i, model in enumerate(doc['model_classes']):
            n = model['model_id']
            ref = f'/model_classes/{i}'
            kind = self.node(f'placement-model:{n}', 'placement-model', ', '.join(model['names']) or f'Model {n}',
                             source, ref, 'decoded' if model['names'] else 'unknown')
            self.conn.execute('UPDATE nodes SET details=json_patch(details,?) WHERE id=?',
                              (_json({'atlas_status':model['status'],'names':model['names'],'atlas_source':source+'#'+ref}),kind))
            for j, member in enumerate(model['assets']):
                self.edge(kind,'names_asset','asset:' + member,source,f'{ref}/assets/{j}','derived',
                          {'basis':'decoded placement class asset name matched to archive member by model atlas'})
            # The private TVM3 decoder documents where its runtime vehicle
            # dictionary and pairing rules were read. Link this provenance
            # separately from the asset-name and placement assertions.
            decoder = self.root/'work/re/data-pass/tvm3/placement.py'
            if model['status'] != 'identity_unresolved' and model['names'] and self.preload_origin is not None:
                self.edge(kind,'model_dictionary_source',self.symbols['0x0024F7C0'],self.path(decoder),
                          self.preload_origin,'static',{'basis':'decoder model dictionary attribution'})
            for j, placement in enumerate(model['placements']):
                lid = f"layout:{placement['map']}:{placement['layout']}"
                group_key = (lid,kind,placement['role'])
                actual = self.placement_classes.get(group_key)
                if actual and actual[2] == placement['rows']:
                    self.edge(lid,'has_model_class',kind,source,f'{ref}/placements/{j}','derived',
                              {'role':placement['role'],'rows':placement['rows']})
                    del self.placement_classes[group_key]
            self.count('atlas_classes')
        return {'/'.join(Path(a.get('extracted_ngp') or '').parts[2:]).replace('\\','/') : a
                for a in doc['assets'] if a.get('extracted_ngp')}

    def model_structures(self, base, assets):
        manifest = _load(base/'summary.json')
        for entry in manifest['members']:
            member = entry['member']
            path = (base/(member + '.json')).resolve()
            if not path.is_relative_to(base.resolve()):
                raise ValueError('model-link manifest path outside input directory')
            data = _load(path)
            asset = assets.get(member)
            if (asset is None or data['member'] != member or data['sha256'] != asset['sha256']
                    or entry['sha256'] != data['sha256'] or asset['container_object_id'] != data['object_id']):
                raise ValueError(f'Model structure identity mismatch: {member}')
            source = self.path(path)
            for i, obj in enumerate(data['objects']):
                idx = obj['index']
                scope = f"{asset['path']}:{idx}"
                oid = 'model-object:' + scope
                ref = f'/objects/{i}'
                for j, bank in enumerate(obj['banks']):
                    bscope = f"{scope}:{bank['record_offset']}"
                    bid = 'animation-bank:' + bscope
                    br = f'{ref}/banks/{j}'
                    self.node(bid,'animation-bank',f"{asset['name']} bank {bank['record_offset']}",source,br,'decoded',
                              {k:bank.get(k) for k in ('asset_id','bank_offset','record_offset','asset_type')})
                    self.edge(oid,'has_bank',bid,source,br,'decoded')
                    for k, parent in enumerate(bank['parents']):
                        tid = f'transform:{bscope}:{k}'
                        self.node(tid,'transform',f"{asset['name']} transform {k}",source,f'{br}/parents/{k}','decoded')
                        self.edge(bid,'has_transform',tid,source,f'{br}/parents/{k}','decoded')
                    for k, parent in enumerate(bank['parents']):
                        if isinstance(parent,int) and 0 <= parent < len(bank['parents']) and parent != k:
                            self.edge(f'transform:{bscope}:{k}','parent_transform',f'transform:{bscope}:{parent}',
                                      source,f'{br}/parents/{k}','decoded')
                    for k, clip in enumerate(bank['clips']):
                        cid = f"clip:{bscope}:{clip['index']}"
                        self.node(cid,'clip',f"{asset['name']} clip {clip['index']}",source,f'{br}/clips/{k}','decoded',
                                  {'bank_local_id':clip['id'], 'offset':clip['offset'], 'frames':clip.get('frames')})
                        self.edge(bid,'has_clip',cid,source,f'{br}/clips/{k}','decoded')
                        for v, index in enumerate(clip.get('sampled_local_transforms', ())):
                            self.edge(cid,'samples_local_transform',f'transform:{bscope}:{index}',source,
                                      f'{br}/clips/{k}/sampled_local_transforms/{v}','decoded')
                for j, mesh in enumerate(obj['skinned_meshes']):
                    mscope = f"{scope}:{mesh['item_offset']}"
                    mesh_id = 'skinned-mesh:' + mscope
                    mr = f'{ref}/skinned_meshes/{j}'
                    self.node(mesh_id,'skinned-mesh',f"{asset['name']} mesh {mesh['item_offset']}",source,mr,'decoded',
                              {k:mesh.get(k) for k in ('vertices','node_offset','item_offset')})
                    self.edge(oid,'has_skinned_mesh',mesh_id,source,mr,'decoded')
                    for k, slot in enumerate(mesh['slots']):
                        sr = f'{mr}/slots/{k}'
                        sid = f"palette-slot:{mscope}:{slot['slot']}"
                        self.node(sid,'palette-slot',f"{asset['name']} slot {slot['slot']}",source,sr,slot['status'],
                                  {'influence_count':slot['influence_count'],'matrix_offset':slot['matrix_offset']})
                        self.edge(mesh_id,'has_palette_slot',sid,source,sr,'decoded')
                        for z, writer in enumerate(slot['writers']):
                            tid = f"transform:{scope}:{writer['bank_record']}:{writer['transform']}"
                            self.edge(sid,'written_by_transform',tid,source,f'{sr}/writers/{z}',slot['status'],
                                      {'gather_slot':writer['gather_slot']})
            self.count('structure_members')

    def script_dispatch(self, path):
        doc, source = _load(path), self.path(path)
        executor = self.symbols[doc['interpreter']]
        registry = self.node('tvm3-registry:0150','tvm3-registry','TVM3 native registry 01.50',source,
                             '/natives','static',{'elf_sha256':doc['elf_sha256']})
        return_sites = {}
        for returns, site in doc['native_dispatch_sites'].items():
            ref = '/native_dispatch_sites/' + returns
            call = f"unresolved-call:{doc['interpreter']}:{site['descriptor_call']}"
            return_sites[returns] = call
            self.edge(call,'looks_up_native_registry',registry,source,ref,'static',dict(site,return_class=returns))
        for opcode, case in doc['opcode_cases'].items():
            ref = '/opcode_cases/' + opcode
            key = self.node('tvm3-opcode:'+opcode,'tvm3-opcode',case['name'],source,ref,'static',case)
            self.edge(executor,'implements_opcode',key,source,ref,'static',{'switch_pc':doc['switch_pc']})
        for number, native in doc['natives'].items():
            ref = '/natives/' + number
            detail = {k:native[k] for k in ('id','descriptor','descriptor_slot','toc','registration_site',
                                             'registration_line','reachable_callsites','confidence')}
            key = self.node('tvm3-native:'+number,'tvm3-native',native['name'] or number,source,ref,'static',detail)
            self.edge(registry,'has_registration',key,source,ref,'static')
            self.edge(self.symbols[native['registrar']],'registers_native',key,source,ref+'/registration_site','static',
                      {'site':native['registration_site']})
            self.edge(key,'native_implementation',self.symbols[native['target']],source,ref+'/target','static')
            for returns, count in native['reachable_return_modes'].items():
                if count > 0:
                    self.edge(return_sites[returns],'script_dispatch_candidate',key,source,
                              ref+'/reachable_return_modes/'+returns,'static_cfg',{'reachable_callsites':count})
        for i, script in enumerate(doc['scripts']):
            ref = f'/scripts/{i}'
            member = script['member']
            details = {k:script.get(k) for k in ('sha256','bytes','archive_index','instructions','reachable',
                                                  'declared_functions','reachable_functions')}
            key = self.node('tvm3-member:'+member,'tvm3-member',member,source,ref,'decoded',details)
            self.edge('map:'+script['map'],'has_script_member',key,source,ref+'/map','archive_path')
            for j, entry in enumerate(script['handlers']):
                point = f'{ref}/handlers/{j}'
                handler = self.node(f"tvm3-handler:{member}:{entry['word_pc']}",'tvm3-handler',
                                    entry['name'],source,point,'static_cfg',
                                    {'word_pc':entry['word_pc'],'instructions':entry['instructions']})
                self.edge(key,'has_script_entry',handler,source,point,'decoded')
                for j_id, number in enumerate(entry['native_ids']):
                    self.edge(handler,'reachable_native','tvm3-native:'+str(number),source,
                              f'{point}/native_ids/{j_id}','static_cfg')
                for j_op, number in enumerate(entry['opcodes']):
                    self.edge(handler,'reachable_opcode',f'tvm3-opcode:0x{number:02X}',source,
                              f'{point}/opcodes/{j_op}','static_cfg')
            for number, pcs in script['call_word_pcs'].items():
                returns = script['native_return_counts'][number]
                if len(pcs) != len(set(pcs)) or len(pcs) != sum(returns.values()):
                    raise ValueError(f'Inconsistent native calls in {member} for ID {number}')
                self.edge(key,'script_native_calls','tvm3-native:'+number,source,ref+'/call_word_pcs/'+number,
                          'static_cfg',{'word_pcs':pcs,'count':len(pcs),'return_classes':returns,
                                        'return_counts_ref':ref+'/native_return_counts/'+number})
                self.count('tvm3_native_callsites',len(pcs))
            for j, item in enumerate(script['resource_indexes_naming_path']):
                point = f'{ref}/resource_indexes_naming_path/{j}'
                idx = self.node('resource-index:'+item['source'],'resource-index',item['source'],source,point,'decoded')
                self.edge(idx,'names_script_path',key,source,point,'path_reference',item)
        self.count('tvm3_scripts',len(doc['scripts']))
        self.count('tvm3_registered_natives',len(doc['natives']))

    def indirect_evidence(self, path):
        source = self.path(path)
        for line, row in _rows(path):
            caller, site, status = row['caller'], row['site'], row['after']
            ref = 'unresolved-call:'+caller+':'+site
            for item in row['entries'].split('; '):
                target = re.fullmatch(r'(.+?) (0x[0-9A-Fa-f]+) -> (0x[0-9A-Fa-f]+) (.+)',item)
                if not target:
                    raise ValueError(f'Unknown indirect target syntax at {source}:{line}')
                receiver, descriptor, address, _ = target.groups()
                self.edge(ref,'indirect_'+status,self.symbols[_addr(address)],source,line,status,
                          {'receiver_slot':receiver,'descriptor':descriptor,'proof':row['proof'],'boundary':row['boundary']})
            self.count('indirect_sites_'+status)

    def runtime_attempts(self, folder, run):
        """Accept qualified pre-lookup records with linked host-site evidence and a pinned log."""
        manifest = folder/'capture-manifest.json'
        ledger = folder/'runtime-dispatch-attempts.tsv'
        captures = [c for c in _load(manifest)['captures'] if Path(c['log']).name==f'run-{run}.log']
        if not captures:
            raise ValueError('Missing run-specific dispatch capture')
        header = captures[0]
        identity = ('log','log_sha256','exe_sha256','image_sha256')
        if any(any(c[k]!=header[k] for k in identity) for c in captures):
            raise ValueError('Conflicting dispatch capture identities')
        pins = {(_addr(c['caller']),_addr(c['site'])):c for c in captures}
        if len(pins)!=len(captures):
            raise ValueError('Duplicate host site evidence')
        log = self.root/header['log']
        if _file_hash(log)!=header['log_sha256'] or _file_hash(header['exe'])!=header['exe_sha256']:
            raise ValueError('Captured log or executable SHA256 mismatch')
        for pin in pins.values():
            if not (self.root/pin['proof']).is_file():
                raise ValueError('Missing linked host site proof')
        observed = defaultdict(list)
        call = re.compile(r'\[CALL\] -> (0x[\da-fA-F]{8})\b.*?\blr=(0x[\da-fA-F]{8}) '
                          r'from=func_([\da-fA-F]{8})\+(0x[\da-fA-F]+) tid=(\d+)\b')
        with log.open(encoding='utf8',errors='replace') as stream:
            for line,raw in enumerate(stream,1):
                for target,lr,caller,offset,tid in call.findall(raw):
                    observed[(_addr(caller),int(lr,16)-4,int(offset,16),_addr(target))].append((line,int(tid)))
        verified = []
        for line,row in _rows(ledger):
            if row['artifact']!=header['log']:
                continue
            caller,site,target = (_addr(row[k]) for k in ('caller','site','target'))
            pin = pins[(caller,site)]
            hits = observed.get((caller,int(site,16),int(pin['host_return_offset'],16),target))
            if (not hits or (len(hits),hits[0][0],hits[-1][0]) != tuple(int(row[k]) for k in
                    ('occurrences','first_line','last_line')) or sorted({t for _,t in hits})!=sorted(map(int,row['tids'].split(',')))
                    or row['kind']!='computed_call' or row['outcome']!='pre_lookup_attempt' or row['opd']
                    or _addr(row['raw_target'])!=target or row['proof']!=pin['proof']
                    or int(row['host_return_offset'],16)!=int(pin['host_return_offset'],16)
                    or any(row[k]!=header[k] for k in ('exe_sha256','image_sha256'))):
                raise ValueError(f'Dispatch qualification disagrees with original log at ledger line {line}')
            verified.append((caller,site,target,row,line,hits))
        if not verified or len({(a,b,c) for a,b,c,*_ in verified})!=len(verified):
            raise ValueError('Missing or duplicated qualified runtime dispatch attempts')
        corroborating_file = self.root/f'work/team/lead-20261128/integration/run-{run}-edge-evidence.tsv'
        corroboration = {}
        if corroborating_file.is_file():
            for number, record in _rows(corroborating_file):
                point = (record['caller'],record['site'],record['target'],int(record['log_line']))
                if (int(record['run'])!=run or record['observation']!='observed_dispatch_attempt'
                        or point in corroboration):
                    raise ValueError('Invalid independent runtime dispatch observation')
                corroboration[point] = number
            if set(corroboration)!={(a,b,c,i) for a,b,c,_,_,hits in verified for i,_ in hits}:
                raise ValueError('Independent runtime dispatch observations differ')
        source = self.path(ledger)
        details = {k:header[k] for k in identity} | {'run':run,'manifest':self.path(manifest),
                  'qualified_rows_sha256':hashlib.sha256(_json([v[3] for v in verified]).encode()).hexdigest(),
                  'scope':'recorded pre-lookup dispatch attempts in this capture'}
        capture_id = 'runtime-capture:'+str(run)
        present = self.conn.execute('SELECT details FROM nodes WHERE id=?',(capture_id,)).fetchone()
        if present:
            if json.loads(present[0])!=details:
                raise ValueError('Previously indexed runtime dispatch receipt differs')
            return 0
        self.node(capture_id,'runtime-capture',f'Run {run} dispatch attempts',self.path(manifest),'/captures',
                  'observed_pre_lookup',details)
        sites = {}
        for caller,site,target,row,line,hits in verified:
            if (caller,site) not in sites:
                if not self.conn.execute("""SELECT 1 FROM edges WHERE src=? AND relation='calls'
                         AND json_extract(details,'$.site')=? LIMIT 1""",(self.symbols[caller],site)).fetchone():
                    raise ValueError('Runtime callsite has no static caller/site evidence')
                key = f'unresolved-call:{caller}:{site}'
                if not self.conn.execute('SELECT 1 FROM nodes WHERE id=?',(key,)).fetchone():
                    key = self.node(f'guest-callsite:{caller}:{site}','guest-callsite',f'{caller} call at {site}',
                                    source,line,'static',{'caller':caller,'site':site})
                    self.edge(self.symbols[caller],'has_guest_callsite',key,source,line,'static')
                self.edge(capture_id,'records_dispatch_at',key,source,line,'observed_pre_lookup')
                sites[(caller,site)] = key
            detail = {k:row[k] for k in ('static_opd','host_return_offset','proof','descriptor_basis','descriptor_evidence_line')
                      if row.get(k)}
            detail.update(run=run,caller=caller,site=site,target=target,log=header['log'],
                          log_sha256=header['log_sha256'],build_sha256=header['exe_sha256'],image_sha256=header['image_sha256'],
                          source_lines=[i for i,_ in hits],thread_ids=sorted({t for _,t in hits}),
                          occurrences=len(hits),outcome='pre_lookup_attempt',capture=capture_id)
            if corroboration:
                detail.update(independent_source=self.path(corroborating_file),
                              independent_rows=[corroboration[(caller,site,target,i)] for i,_ in hits])
            self.edge(sites[(caller,site)],'observed_dispatch_attempt',self.symbols[target],source,line,
                      'observed_pre_lookup',detail)
        return len(verified)

    def runtime_phases(self, folder, run):
        """Append individual witnessed dispatch phases. Deduplicated trace records are observations."""
        manifest_path = folder/f'run-{run}-manifest.json'
        receipt = _load(manifest_path)
        ledger = folder/f'run-{run}-authenticated-phases.tsv'
        summary = _load(folder/f'run-{run}-summary.json')
        trace = self.root/receipt['artifact']
        site_map = Path(receipt['site_map'])
        linked_path = folder/f'run-{run}-linked-sites.tsv'
        if (receipt['version']!=1 or _file_hash(trace)!=receipt['trace_sha256']
                or _file_hash(receipt['exe'])!=receipt['exe_sha256']
                or _file_hash(site_map)!=receipt['site_map_sha256']
                or summary['verified_trace_sha256']!=receipt['trace_sha256']):
            raise ValueError('Dispatch phase capture is not bound to its trace and executable')
        source = self.path(ledger)
        identity = {k:receipt[k] for k in ('image_sha256','exe_sha256','trace_sha256','artifact')}
        details = identity | {'run':run,'manifest':self.path(manifest_path),'manifest_sha256':_file_hash(manifest_path),
                              'ledger':source,'ledger_sha256':_file_hash(ledger),'observer_summary':summary['source_summary'],
                              'linked_site_sha256':_file_hash(linked_path),'site_map_sha256':receipt['site_map_sha256'],
                              'scope':'first recorded occurrences of each site/raw target/resolved target/phase tuple'}
        capture = f'runtime-capture:{run}'
        existing = self.conn.execute('SELECT details FROM nodes WHERE id=?',(capture,)).fetchone()
        if existing:
            if json.loads(existing[0])!=details:
                raise ValueError('Previously indexed dispatch phase receipt differs')
            return 0
        self.node(capture,'runtime-capture',f'Run {run} dispatch coverage',self.path(manifest_path),'',
                  'runtime_coverage',details)
        prepared = {(_addr(r['site']),_addr(r['ghidra_caller'])) for _,r in _rows(site_map)}
        linked = defaultdict(list)
        for line,pin in _rows(linked_path):
            site,caller = _addr(pin['site']),_addr(pin['caller'])
            if (site,caller) not in prepared:
                raise ValueError('Linked dispatch site is absent from prepared site map')
            if linked[site] and linked[site][0][1]!=caller:
                raise ValueError('Conflicting static caller for linked dispatch site')
            linked[site].append((line,caller))
        site_keys = {}
        counts = defaultdict(int)
        source_row = iter(_rows(ledger))
        summary_seen = False
        static_sites = {(src,addr) for src,addr in self.conn.execute(
            "SELECT src,json_extract(details,'$.site') FROM edges WHERE relation='calls'") if addr in linked}
        with trace.open(encoding='utf-8-sig') as stream:
            for line,raw in enumerate(stream,1):
                record = json.loads(raw)
                if summary_seen or record.get('schema')!=1:
                    raise ValueError('Invalid dispatch coverage sequence or schema')
                if record['kind']=='indirect_coverage_summary':
                    if record!=summary['source_summary']:
                        raise ValueError('Dispatch coverage summary disagrees with source')
                    summary_seen = True
                    continue
                if record['kind']!='indirect_coverage':
                    raise ValueError('Unknown coverage record kind')
                pos,row = next(source_row,(None,None))
                phase = record['phase']
                raw_target = f"0x{record['raw_target']:08X}"
                selected = record['resolved_target']
                if (phase not in DISPATCH_PHASES or (selected is None)!=(phase=='attempted')
                        or selected is not None and (type(selected)!=int or selected<=0 or selected%4)):
                    raise ValueError('Invalid dispatch phase or destination')
                target = raw_target if selected is None else f'0x{selected:08X}'
                site = f"0x{record['site']:08X}"
                site_evidence = linked.get(site)
                if not site_evidence:
                    raise ValueError('Observed branch has no linked host-site proof')
                caller = site_evidence[0][1]
                relation,strength = DISPATCH_PHASES[phase]
                if (row is None or any(row[k]!=v for k,v in identity.items())
                        or (int(row['line']),row['site'],row['caller'],row['phase'],row['raw_target'],row['resolved_target'],
                            row['evidence_strength'],row['linked_site_proof'])!=(line,site,caller,phase,raw_target,
                            '' if selected is None else target,strength,linked_path.name)
                        or int(row['linked_sites'])!=len(site_evidence)
                        or any(int(row[k])!=record[k] for k in ('seq','attempt_id','thread_id'))):
                    raise ValueError(f'Qualified dispatch phase differs from raw trace at line {line}')
                if site not in site_keys:
                    if (self.symbols[caller],site) not in static_sites:
                        raise ValueError('Missing static caller/site or linked instrumentation evidence')
                    key = f'unresolved-call:{caller}:{site}'
                    if not self.conn.execute('SELECT 1 FROM nodes WHERE id=?',(key,)).fetchone():
                        key = f'guest-callsite:{caller}:{site}'
                        if not self.conn.execute('SELECT 1 FROM nodes WHERE id=?',(key,)).fetchone():
                            self.node(key,'guest-callsite',f'{caller} call at {site}',source,pos,'static',{'caller':caller,'site':site})
                            self.edge(self.symbols[caller],'has_guest_callsite',key,source,pos,'static')
                    self.edge(capture,'records_dispatch_at',key,source,pos,'runtime_coverage')
                    site_keys[site] = key
                # A raw dispatch value (including a descriptor address) is a typed raw value.
                # Only a successful implementation lookup establishes a relation to guest code.
                dst = self.symbols.get(target) if selected is not None else None
                if dst is None:
                    kind = 'dispatch-raw-value' if selected is None else 'guest-code-address'
                    dst = self.node(kind+':'+target,kind,target,source,pos,
                                    'observed_value' if selected is None else 'static_symbol_unknown')
                facts = {k:record[k] for k in ('seq','attempt_id','thread_id','phase')}
                facts.update(run=run,caller=caller,site=site,raw_target=raw_target,resolved_target=None if selected is None else target,
                             capture=capture,source_line=line,linked_site_proof=self.path(linked_path),
                             linked_proof_rows=[i for i,_ in site_evidence],**identity)
                self.edge(site_keys[site],relation,dst,source,pos,strength,facts)
                counts[phase] += 1
        if not summary_seen or next(source_row,None) is not None or dict(counts)!=summary['persisted_phase_rows']:
            raise ValueError('Dispatch coverage source and qualified phase counts differ')
        return sum(counts.values())

    def live_windows(self, path, run):
        doc = _load(path)
        windows = doc.get('two_player_brackets',[])
        if not windows:
            return 0
        capture = f'runtime-capture:{run}'
        saved = self.conn.execute('SELECT details FROM nodes WHERE id=?',(capture,)).fetchone()
        if not saved or json.loads(saved[0])['trace_sha256']!=doc['trace']['sha256']:
            raise ValueError('Live interval is not bound to the indexed dispatch trace')
        for name in ('phase_checkpoints','observer_file'):
            if _file_hash(doc[name]['path'])!=doc[name]['sha256']:
                raise ValueError('Independent live-interval receipt changed')
        with Path(doc['phase_checkpoints']['path']).open(encoding='utf-8-sig') as stream:
            checkpoints = {r['utc']:r for r in map(json.loads,stream)}
        source = self.path(path)
        added = 0
        for i,w in enumerate(windows):
            first,last = w['from_flip'],w['to_flip']
            low,high = w['seq_exclusive'],w['seq_inclusive']
            for utc,flip,seq in [(w['from_utc'],first,low),(w['to_utc'],last,high)]:
                bracket = checkpoints[utc]
                if bracket['trace_seq']!=seq or not bracket['actor_before']['flip']<=flip<=bracket['actor_after']['flip']:
                    raise ValueError('Live-interval endpoint disagrees with independent checkpoint')
            expected,roster = first,None
            with Path(doc['observer_file']['path']).open(encoding='utf-8-sig') as stream:
                for r in map(json.loads,stream):
                    if r['flip']>last:
                        break
                    if r['kind']!='sample' or r['flip']<first:
                        continue
                    actors = sorted((p['slot'],p['pad_port'],p['pawn_id']) for p in r['players'] if p['alive'] is True)
                    if (r['flip']!=expected or r['round_phase']!=11 or not r['round_live']
                            or [(slot,pad) for slot,pad,_ in actors]!=[(0,0),(1,1)]
                            or not all(pawn for _,_,pawn in actors) or actors[0][2]==actors[1][2]
                            or roster is not None and actors!=roster):
                        raise ValueError('Live interval lost two stable local actors or a native sample')
                    roster = actors
                    expected += 1
            if expected!=last+1 or expected-first!=w['all_flips_two_live']:
                raise ValueError('Live interval does not contain every observer flip')
            rows = self.conn.execute("""SELECT src,json_extract(details,'$.phase'),json_extract(details,'$.source_line'),
                         json_extract(details,'$.seq') FROM edges WHERE json_extract(details,'$.run')=?
                         AND json_extract(details,'$.seq') BETWEEN ? AND ? ORDER BY 4""",(run,low+1,high)).fetchall()
            if [r[3] for r in rows]!=list(range(low+1,high+1)) or len(rows)!=w['rows']:
                raise ValueError('Indexed phase rows disagree with the closed live interval')
            ref = f'/two_player_brackets/{i}'
            key = f'runtime-window:{run}:{low+1}:{high}'
            facts = dict(run=run,first_flip=first,last_flip=last,first_seq=low+1,last_seq=high,
                         first_line=rows[0][2],last_line=rows[-1][2],flips=expected-first,
                         observer=doc['observer_file'],checkpoints=doc['phase_checkpoints'],capture=capture,
                         scope='two stable local players alive during active round',roster=roster)
            present = self.conn.execute('SELECT details FROM nodes WHERE id=?',(key,)).fetchone()
            if present:
                if json.loads(present[0])!=json.loads(_json(facts)):
                    raise ValueError('Previously indexed live interval differs')
                continue
            self.node(key,'runtime-window',f'Run {run} two-player live interval, flips {first} to {last}',
                      source,ref,'bracketed_runtime',facts)
            self.edge(capture,'has_observed_window',key,source,ref,'bracketed_runtime',{'run':run})
            sites = defaultdict(lambda:defaultdict(list))
            for site,phase,line,_ in rows:
                sites[site][phase].append(line)
            for site,phases in sites.items():
                self.edge(key,'window_observed_callsite',site,source,ref,'bracketed_runtime',
                          {'run':run,'trace_lines_by_phase':dict(phases)})
            added+=1
        return added

    def indirect_corpus(self, folder):
        summary = _load(folder/'summary.json')
        seen = {}
        path = folder/'site-triage.tsv'
        source = self.path(path)
        for line,row in _rows(path):
            site = 'unresolved-call:'+row['caller']+':'+row['site']
            if site in seen:
                raise ValueError(f'Duplicate indirect site at {source}:{line}')
            seen[site] = row['decision']
            shape = self.node('dispatch-shape:'+row['dispatch_kind'],'dispatch-shape',row['dispatch_kind'],
                              source,line,'static_register_flow')
            self.edge(site,'indirect_dispatch_shape',shape,source,line,'static_register_flow',
                      {k:row[k] for k in ('decision','receiver_origin','slot_offset','ctr_definition','path_scope','path_count')})
        if len(seen) != summary['targetless_sites']:
            raise ValueError('Indirect triage site count disagrees with summary')
        self.count('triaged_indirect_sites',len(seen))
        for filename,count_key,relation in [('targets-exact.tsv','exact_rows','triage_exact_target'),
                                            ('candidate-sets.tsv','candidate_rows','triage_candidate')]:
            source = self.path(folder/filename)
            count = 0
            for line,row in _rows(folder/filename):
                site = 'unresolved-call:'+row['caller']+':'+row['site']
                decision = seen[site]
                edge_kind = relation
                if relation == 'triage_exact_target' and decision != 'exact_static':
                    if decision != 'reviewed_owner_exact' or not row['scope']:
                        raise ValueError('Target lacks static or receiver-scoped proof in triage ledger')
                    edge_kind = 'triage_receiver_exact_target'
                facts = {k:val for k,val in row.items() if k not in ('caller','target','site') and val}
                self.edge(site,edge_kind,self.symbols[_addr(row['target'])],source,line,decision,facts)
                count += 1
            if count != summary[count_key]:
                raise ValueError(f'Indirect triage {filename} disagrees with summary')

    def session_receipts(self, path):
        source = self.path(path)
        for line, stage in _rows(path):
            detail = {k:stage[k] for k in ('path','credit','archive_witness','windows_anchor','limit','call_sites')}
            key = self.node('session-stage:'+stage['stage'],'session-stage',stage['stage'].replace('_',' '),
                            source,line,stage['credit'],detail)
            for anchor in filter(None,stage['guest_anchors'].split(',')):
                self.edge(key,'stage_guest_anchor',self.symbols[_addr(anchor)],source,line,'static',
                          {'stage_credit':stage['credit']})

    def render_receipts(self, path):
        doc, source = _load(path), self.path(path)
        for name, capture in doc['captures'].items():
            self.node('render-capture:'+name,'render-capture',name,source,'/captures/'+_pointer(name),
                      'captured',capture)
        groups = [(str(p['prior']['order']),p['prior']['pass_as_captured'],p,f'/prior_passes/{i}')
                  for i,p in enumerate(doc['prior_passes'])]
        groups.extend((name,name,p,'/supplemental/'+_pointer(name)) for name,p in doc['supplemental'].items())
        for name,label,entry,ref in groups:
            key = self.node('render-pass:'+name,'render-pass',label,source,ref,entry['attribution'],
                            {'signature':entry.get('signature'),'attribution':entry['attribution']})
            for capture, hit in (entry.get('matches') or {}).items():
                if hit['count'] > 0:
                    self.edge('render-capture:'+capture,'matches_pass_signature',key,source,
                              ref+'/matches/'+_pointer(capture),entry['attribution'],
                              {'count':hit['count'],'operations':hit['operations']})
            for address, evidence in (entry.get('emitter_exports') or {}).items():
                if address in self.symbols:
                    self.edge(key,'pass_emitter_evidence',self.symbols[address],source,
                              ref+'/emitter_exports/'+address,'static',{'export':evidence})

    def audio_receipts(self, path):
        doc, source = _load(path), self.path(path)
        symbols = dict(self.conn.execute("SELECT label,id FROM nodes WHERE kind='import'"))
        for group, entries in doc.items():
            section = self.node('audio-census:'+group,'audio-census','Audio '+group,source,'/'+group,'inventory')
            for name, observation in entries.items():
                ref = '/'+group+'/'+_pointer(name)
                key = self.node('audio-census:'+group+':'+name,'audio-census-item',name,source,ref,
                                'inventory',observation)
                self.edge(section,'has_census_item',key,source,ref,'inventory')
                for j, symbol in enumerate(observation.get('symbols',())):
                    if symbol in symbols:
                        self.edge(key,'has_audio_import',symbols[symbol],source,f'{ref}/symbols/{j}','static')

    def gameplay_roles(self, path):
        summary = _load(path.with_name('summary.json'))
        if _file_hash(path)!=summary['outputs_sha256'][path.name]:
            raise ValueError('Supplemental gameplay role receipt SHA256 differs')
        receipts = [(line,json.loads(raw)) for line,raw in enumerate(path.read_bytes().splitlines(),1) if raw.strip()]
        if len({row['address'] for _,row in receipts})!=len(receipts) or len(receipts)!=summary['scope_basis']['supplemental']:
            raise ValueError('Supplemental gameplay role count mismatch')
        added = 0
        source = self.path(path)
        for line,row in receipts:
            address = _addr(row['address'])
            if (row['basis'],row['status'])!=('supplemental','matched'):
                raise ValueError('Role lacks a matched supplemental witness')
            proof = row['proof']
            key = 'gameplay-role:'+address
            detail = {'address':address,'scope':'supplemental','subsystem':row['subsystem'],'role':proof['role'],
                      'rule':proof['rule'],'source_refs':proof['source'],'elf_sha256':summary['elf_sha256'],
                      'frozen_role_catalog_sha256':summary['frozen_roles_sha256']}
            present = self.conn.execute('SELECT details FROM nodes WHERE id=?',(key,)).fetchone()
            if present:
                if json.loads(present[0])!=detail:
                    raise ValueError('Supplemental gameplay role evidence changed')
                continue
            self.node(key,'gameplay-role',row['recorded_name']+' — '+proof['role'],source,line,'reviewed_static',detail)
            self.edge(self.symbols[address],'supported_gameplay_role',key,source,line,'reviewed_static')
            added += 1
        return added

    def mode_receipts(self, path):
        source = self.path(path)
        key = None
        for line, text in enumerate(path.read_text(encoding='utf-8-sig').splitlines(),1):
            if text.startswith('## '):
                heading = text[3:].strip()
                mode = re.fullmatch(r'(.+) / mode ([0-9]+)',heading)
                if mode or heading == 'Shared spawn / round flow':
                    identifier = mode[2] if mode else 'shared-spawn'
                    key = self.node('mode-review:'+identifier,'mode-review',heading,source,line,'static_review')
                else:
                    key = None
            elif key and not text.startswith('Discriminating test'):
                for address in dict.fromkeys(re.findall(r'(0x[0-9A-Fa-f]{8})\.c\b',text)):
                    self.edge(key,'review_cites_export',self.symbols[_addr(address)],source,line,'static_review')

    def behaviors(self):
        from .behaviors import behavior_catalog
        path = 'tools/game_control/behaviors.py'
        catalog = behavior_catalog(self.root)
        cap_path = 'tools/game_control/capabilities.py'
        code_lines = _literal_lines(self.root/path)
        cap_lines = _literal_lines(self.root/cap_path)
        tree = ast.parse((self.root/path).read_text(encoding='utf-8-sig'))
        generated = next(n.lineno for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='behavior_catalog')
        site_lines = {}
        for call in ast.walk(tree):
            if (isinstance(call,ast.Call) and isinstance(call.func,ast.Name) and call.func.id=='_map'
                    and call.args and isinstance(call.args[0],ast.Constant)):
                for name in call.args[0].value.split():
                    for site in call.args[2:]:
                        if isinstance(site,ast.Tuple) and isinstance(site.elts[0],ast.Constant):
                            site_lines[name,site.elts[0].value] = site.lineno
        for row in catalog['behaviors']:
            name = row['id']
            ref = code_lines.get(name,generated)
            key = self.node('behavior:' + name, 'behavior', name, path, ref, row['confidence'],
                            {'status':row['status'], 'evidence':row['evidence'], 'limits':row['limits']})
            if row['capability_id']:
                cap = row['capability_id']
                capability = self.node('capability:' + cap, 'capability', cap, cap_path, cap_lines[cap])
                self.edge(capability, 'has_behavior', key, path, ref, row['confidence'])
            for sym in row['symbols']:
                addr = _addr(sym['address'])
                dest = self.symbols.get(addr) or self.node('address:' + addr, 'address', addr, path, ref, 'unknown')
                self.edge(key,'implemented_at',dest,path,site_lines.get((name,int(addr,16)),ref),row['confidence'],
                          {'role':sym['role'], 'anchor':sym.get('anchor'), 'evidence':row['evidence']})
            self.count('behaviors')


def build_index(db_path, *, root=ROOT, placement_dir=None, asset_inventory=None, atlas=None,
                structure_dir=None, include_behaviors=True, supplemental_inventory=None,
                supplemental_structure_dir=None):
    """Build beside the destination, then atomically replace it after relational checks."""
    root, db_path = Path(root).resolve(), Path(db_path).resolve()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=db_path.name + '.', suffix='.tmp', dir=db_path.parent)
    os.close(fd)
    try:
        conn = sqlite3.connect(tmp)
        try:
            conn.execute('PRAGMA foreign_keys=ON')
            conn.execute('PRAGMA cache_size=-16384')
            conn.executescript(SCHEMA)
            writer = _Writer(conn, root)
            base = root / 'work/re/full-pass'
            writer.code(base/'functions.tsv', base/'decomp/calls.tsv')
            if placement_dir is None:
                from .maps import MapAtlas
                placement_dir_effective = MapAtlas(decode_root=DECODED,source_root=root).placement_root
            else:
                placement_dir_effective = Path(placement_dir)
            writer.placements(placement_dir_effective)
            writer.assets(Path(asset_inventory) if asset_inventory is not None else DECODED/'all/sha256.tsv')
            atlas_path = Path(atlas) if atlas is not None else root/ATLAS
            if atlas is None and (root/DLC_ATLAS).is_file() and asset_inventory is None:
                from .models import DEFAULT_DLC_DECODE_ROOT
                supplemental_inventory = DEFAULT_DLC_DECODE_ROOT/'all/sha256.tsv'
                if supplemental_structure_dir is None:
                    supplemental_structure_dir = DEFAULT_DB.parent/'dlc-model-links'
                atlas_path = root/DLC_ATLAS
            if supplemental_inventory is not None:
                writer.assets(Path(supplemental_inventory))
            if (root/'tools/game_control/maps.py').is_file():
                writer.map_catalog(Path(placement_dir).parent.parent if placement_dir else DECODED)
            backup = root/'work/team/resume-20261129/content-provenance/dlc-backup-metadata.json'
            if backup.is_file():
                writer.backup_inventory(backup)
            structure_path = Path(structure_dir) if structure_dir is not None else Path('D:/tmp/wh-model-links-20261129')
            if atlas_path.is_file():
                decoder = root/'work/re/data-pass/tvm3/placement.py'
                writer.preload_origin = None
                if decoder.is_file() and '0x0024F7C0' in writer.symbols:
                    writer.preload_origin = next((n for n,line in enumerate(decoder.read_text(encoding='utf8').splitlines(),1)
                                                  if '0x0024F7C0' in line and 'Vehicle model ids' in line),None)
                members = writer.model_atlas(atlas_path)
                if (structure_path/'summary.json').is_file():
                    writer.model_structures(structure_path, members)
                else:
                    writer.count('missing_structure_manifest')
                if supplemental_structure_dir is not None and (Path(supplemental_structure_dir)/'summary.json').is_file():
                    writer.model_structures(Path(supplemental_structure_dir),members)
            else:
                writer.count('missing_model_atlas')
            for (layout,model,role),(source,ptr,count) in writer.placement_classes.items():
                writer.edge(layout,'has_model_class',model,source,ptr,'derived',{'role':role,'rows':count})
            if include_behaviors:
                writer.behaviors()
            receipts = root/'work/team/resume-20261129'
            if (receipts/'ghidra-scripts/dispatch.json').is_file():
                writer.script_dispatch(receipts/'ghidra-scripts/dispatch.json')
            if (receipts/'ghidra-indirect/site-ledger.tsv').is_file():
                writer.indirect_evidence(receipts/'ghidra-indirect/site-ledger.tsv')
            corpus_dir = receipts/'ghidra-indirect/corpus'
            for corpus in (corpus_dir/'with-reviewed',corpus_dir/'baseline'):
                if (corpus/'summary.json').is_file():
                    writer.indirect_corpus(corpus)
                    break
            for rel, ingest in [('ghidra-session/session-map.tsv',writer.session_receipts),
                                ('ghidra-render/pass-evidence.json',writer.render_receipts),
                                ('ghidra-audio/census.json',writer.audio_receipts),
                                ('ghidra-modes/REPORT.md',writer.mode_receipts)]:
                if (receipts/rel).is_file():
                    ingest(receipts/rel)
            runtime_dir = root/RUNTIME_EDGES
            if (root/GAMEPLAY_ROLES).is_file():
                writer.count('supplemental_gameplay_roles',writer.gameplay_roles(root/GAMEPLAY_ROLES))
            if (runtime_dir/'capture-manifest.json').is_file():
                runs = {int(re.fullmatch(r'run-(\d+)\.log',Path(c['log']).name)[1])
                        for c in _load(runtime_dir/'capture-manifest.json')['captures']}
                for run in sorted(runs):
                    count = writer.runtime_attempts(runtime_dir,run)
                    writer.count('runtime_dispatch_attempt_pairs',count)
            for file in sorted(runtime_dir.glob('run-*-authenticated-phases.tsv')):
                run = int(re.fullmatch(r'run-(\d+)-authenticated-phases\.tsv',file.name)[1])
                writer.count('runtime_dispatch_phase_rows',writer.runtime_phases(runtime_dir,run))
                receipt = root/f'work/team/lead-20261128/integration/run-{run}-receipt.json'
                if receipt.is_file():
                    count = writer.live_windows(receipt,run)
                    if count:
                        writer.count('verified_live_windows',count)
            conn.executescript("""
                CREATE INDEX outgoing ON edges(src,relation,dst);
                CREATE INDEX incoming ON edges(dst,relation,src);
                CREATE INDEX by_kind ON nodes(kind,id);
                INSERT INTO node_search(node_search) VALUES('rebuild');
            """)
            conn.executemany('INSERT INTO counts VALUES(?,?)', sorted(writer.counts.items()))
            conn.execute(f'PRAGMA user_version={VERSION}')
            conn.commit()
            if conn.execute('PRAGMA foreign_key_check').fetchone() or conn.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                raise RuntimeError('Database integrity check failed')
        finally:
            conn.close()
        os.replace(tmp, db_path)
        return writer.counts
    finally:
        Path(tmp).unlink(missing_ok=True)


def _append_graph(db_path, root, count_key, apply):
    """Add a verified receipt atomically and refresh only new FTS rows."""
    db = Path(db_path).resolve()
    conn = sqlite3.connect(db.as_uri()+'?mode=rw',uri=True)
    try:
        if conn.execute('PRAGMA user_version').fetchone()[0] != VERSION:
            raise ValueError('Unsupported knowledge database schema')
        conn.execute('PRAGMA foreign_keys=ON')
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            last_node = conn.execute('SELECT coalesce(max(rowid),0) FROM nodes').fetchone()[0]
            writer = _Writer(conn,root)
            writer.symbols = dict(conn.execute("""SELECT substr(id,instr(id,':')+1),id FROM nodes
                WHERE kind IN ('function','fragment','import','thunk')"""))
            added = apply(writer)
            if added:
                conn.execute("""INSERT INTO node_search(rowid,id,kind,label)
                                SELECT rowid,id,kind,label FROM nodes WHERE rowid>?""",(last_node,))
                conn.execute("""INSERT INTO counts VALUES(?,?)
                             ON CONFLICT(key) DO UPDATE SET n=n+excluded.n""",(count_key,added))
        return added
    finally:
        conn.close()

def index_dispatch(run, *, db_path=DEFAULT_DB, root=ROOT):
    added = _append_graph(db_path,root,'runtime_dispatch_attempt_pairs',
                          lambda writer:writer.runtime_attempts(Path(root)/RUNTIME_EDGES,run))
    return {'run':run,'new_dispatch_attempt_pairs':added}


def index_gameplay_roles(*, db_path=DEFAULT_DB, root=ROOT):
    added = _append_graph(db_path,root,'supplemental_gameplay_roles',
                          lambda writer:writer.gameplay_roles(Path(root)/GAMEPLAY_ROLES))
    return {'new_supplemental_roles':added}

def index_dispatch_phases(run, *, db_path=DEFAULT_DB, root=ROOT):
    added = _append_graph(db_path,root,'runtime_dispatch_phase_rows',
                          lambda writer:writer.runtime_phases(Path(root)/RUNTIME_EDGES,run))
    return {'run':run,'new_dispatch_phase_rows':added}


def index_live_windows(run, *, db_path=DEFAULT_DB, root=ROOT):
    receipt = Path(root)/f'work/team/lead-20261128/integration/run-{run}-receipt.json'
    added = _append_graph(db_path,root,'verified_live_windows',lambda writer:writer.live_windows(receipt,run))
    return {'run':run,'new_live_windows':added}


class Knowledge:
    """Read-only query handle. Edges preserve one row per assertion or callsite."""
    def __init__(self, db_path=DEFAULT_DB):
        uri = Path(db_path).resolve().as_uri() + '?mode=ro'
        self.conn = sqlite3.connect(uri, uri=True)
        self.conn.row_factory = sqlite3.Row
        if self.conn.execute('PRAGMA user_version').fetchone()[0] != VERSION:
            self.conn.close()
            raise ValueError('Unsupported knowledge database schema')

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.conn.close()

    @staticmethod
    def _node(row):
        if row is None:
            return None
        return dict(row) | {'details':json.loads(row['details'])}

    def get(self, node_id):
        return self._node(self.conn.execute('SELECT * FROM nodes WHERE id=?',(node_id,)).fetchone())

    def browse(self, kind=None, limit=25, offset=0):
        sql = 'SELECT * FROM nodes' + (' WHERE kind=?' if kind else '') + ' ORDER BY kind,id LIMIT ? OFFSET ?'
        params = (kind,) if kind else ()
        return [self._node(r) for r in self.conn.execute(sql,(*params,*_page(limit,offset)))]

    def search(self, text, kind=None, limit=25, offset=0):
        words = re.findall(r'[^\W_]+', text, re.UNICODE)
        if not words:
            return []
        query = ' AND '.join('"' + w + '"*' for w in words)
        sql = """SELECT n.* FROM node_search JOIN nodes n ON n.rowid=node_search.rowid
                 WHERE node_search MATCH ? AND (? IS NULL OR n.kind=?)
                 ORDER BY lower(n.label) = lower(?) DESC,
                 n.kind IN ('map','placement-model','behavior','asset') DESC, bm25(node_search), n.id
                 LIMIT ? OFFSET ?"""
        return [self._node(r) for r in self.conn.execute(sql,(query,kind,kind,text,*_page(limit,offset)))]

    def neighbors(self, node_id, relation=None, direction='both', limit=50, offset=0, *, run=None):
        if direction not in ('in','out','both'):
            raise ValueError('direction must be in, out, or both')
        selects, params = [], []
        for side, key, peer in [('out','src','dst'),('in','dst','src')]:
            if direction not in (side,'both'):
                continue
            selects.append(f"""SELECT '{side}' AS direction,relation,{peer} AS peer,confidence,source,source_row,details,
                               rowid AS sequence FROM edges WHERE {key}=? AND (? IS NULL OR relation=?)""")
            params.extend((node_id,relation,relation))
            if run is not None:
                selects[-1]+=" AND json_extract(details,'$.run')=?"
                params.append(run)
        sql = ' UNION ALL '.join(selects) + ' ORDER BY direction,relation,peer,sequence LIMIT ? OFFSET ?'
        out = []
        for row in self.conn.execute(sql,(*params,*_page(limit,offset))):
            out.append({'direction':row['direction'], 'relation':row['relation'], 'node':self.get(row['peer']),
                        'confidence':row['confidence'], 'source':row['source'], 'source_row':row['source_row'],
                        'details':json.loads(row['details'])})
        return out

    def why(self, node_id, limit=25):
        return {'node':self.get(node_id), 'evidence':self.neighbors(node_id,limit=limit)}

    def _phase_captures(self, runs):
        numbers = list(dict.fromkeys(runs))
        if not numbers or any(type(n)!=int or n<1 for n in numbers):
            raise ValueError('Provide at least one positive phase-capture run number')
        result = {}
        for n in numbers:
            info = self.get(f'runtime-capture:{n}')
            if not info or 'trace_sha256' not in info['details']:
                raise ValueError(f'Run {n} has no indexed dispatch phase capture')
            result[n] = info['details']
        if len({(data['exe_sha256'],data['image_sha256']) for data in result.values()})!=1:
            raise ValueError('Dispatch captures use different executable or guest images')
        return result

    def unseen_dispatch(self, runs, *, subsystem=None, limit=25, offset=0):
        """Rank static targetless call sites with no recorded successful return in the specified captures."""
        limit,offset = _page(limit,offset)
        captures = self._phase_captures(runs)
        params = ','.join('?' for _ in captures)
        observed = defaultdict(set)
        phase_relations = {r:p for p,(r,_) in DISPATCH_PHASES.items()}
        qualified = ','.join('?' for _ in phase_relations)
        for site,relation in self.conn.execute(f"""SELECT DISTINCT src,relation FROM edges
                WHERE relation IN ({qualified}) AND json_extract(details,'$.run') IN ({params})""",
                                                (*phase_relations,*captures)):
            observed[site].add(phase_relations[relation])
        sql = """SELECT DISTINCT s.id,c.id,c.label,coalesce(json_extract(c.details,'$.subsystem'),'unassigned'),
                       s.source,s.source_row,c.source,c.source_row
                 FROM nodes s JOIN edges e ON e.dst=s.id AND e.relation='calls'
                 JOIN nodes c ON c.id=e.src WHERE s.kind='unresolved-call' ORDER BY s.id"""
        groups = {}
        examples = []
        names = {}
        for site,caller,name,group,source,line,fn_source,fn_line in self.conn.execute(sql):
            counts = groups.setdefault(group,{'subsystem':group,'static_sites':0,'observed_return':0,
                                             'unseen':0,'observed_without_return':0,'no_observed_phase':0,
                                             'callers':defaultdict(int)})
            counts['static_sites']+=1
            phases = observed.get(site,())
            if 'returned' in phases:
                counts['observed_return']+=1
                continue
            counts['unseen']+=1
            counts['observed_without_return' if phases else 'no_observed_phase']+=1
            counts['callers'][caller]+=1
            names[caller] = name
            if subsystem==group:
                examples.append({'site':site,'caller':caller,'caller_name':name,'source':source,'source_row':line,
                                 'caller_source':fn_source,'caller_source_row':fn_line,
                                 'observed_phases':[phase for phase in DISPATCH_PHASES if phase in phases]})
        rank = []
        for counts in groups.values():
            callers = counts.pop('callers')
            if subsystem==counts['subsystem']:
                examples.sort(key=lambda r:(-callers[r['caller']],r['caller'],r['site']))
            top = sorted(callers,key=lambda c:(-callers[c],c))[:3]
            counts['unseen_callers']=len(callers)
            counts['leading_callers']=[{'id':c,'label':names[c],'unseen_sites':callers[c]} for c in top]
            rank.append(counts)
        rank.sort(key=lambda r:(-r['unseen'],r['subsystem']))
        result = {'runs':list(captures),'image_sha256':next(iter(captures.values()))['image_sha256'],
                  'scope':'original targetless guest call sites, grouped by the containing function subsystem',
                  'static_sites':sum(r['static_sites'] for r in rank),'unseen':sum(r['unseen'] for r in rank),
                  'observed_without_return':sum(r['observed_without_return'] for r in rank),
                  'no_observed_phase':sum(r['no_observed_phase'] for r in rank),
                  'observed_return':sum(r['observed_return'] for r in rank),'subsystem_count':len(rank)}
        if subsystem is None:
            return result | {'ranked_subsystems':rank[offset:offset+limit]}
        if subsystem not in groups:
            raise ValueError(f'Unknown caller subsystem: {subsystem}')
        return result | {'group':groups[subsystem],'sites':examples[offset:offset+limit]}

    def compare_dispatch(self, run, baseline, *, phase='returned', limit=25, offset=0,
                         start_line=1, end_line=None, window=None):
        """Compare positive observations under the same build, one phase at a time."""
        limit,offset = _page(limit,offset)
        if window is not None:
            info = self.get(window)
            if (not info or info['kind']!='runtime-window' or info['details']['run']!=run
                    or start_line!=1 or end_line is not None):
                raise ValueError('Verified window must belong to current run and determine its line range')
            start_line,end_line = info['details']['first_line'],info['details']['last_line']
        if type(start_line)!=int or start_line<1 or end_line is not None and (type(end_line)!=int or end_line<start_line):
            raise ValueError('Invalid current trace line interval')
        baselines = [baseline] if type(baseline)==int else list(dict.fromkeys(baseline))
        if not baselines or phase not in DISPATCH_PHASES:
            raise ValueError('Comparison requires a baseline capture and known phase')
        first = self._phase_captures([run,*baselines])[run]
        relation = DISPATCH_PHASES[phase][0]
        sql = """SELECT src,dst,json_extract(details,'$.source_line') FROM edges
                 WHERE relation=? AND json_extract(details,'$.run')=?"""
        observed,previous = {},set()
        for src,dst,line in self.conn.execute(sql,(relation,run)):
            if line>=start_line and (end_line is None or line<=end_line):
                key = (src,dst)
                observed[key] = min(line,observed.get(key,line))
        for n in baselines:
            for src,dst,_ in self.conn.execute(sql,(relation,n)):
                previous.add((src,dst))
        new = sorted(observed.keys()-previous)
        present_sites = {src for src,_ in observed}
        past_sites = {src for src,_ in previous}
        present_targetless = {site for site in present_sites if site.startswith('unresolved-call:')}
        past_targetless = {site for site in past_sites if site.startswith('unresolved-call:')}
        return {'run':run,'baseline':baselines[0] if len(baselines)==1 else baselines,'phase':phase,
                'relation':relation,'image_sha256':first['image_sha256'],
                'current_pairs':len(observed),'baseline_pairs':len(previous),'shared_pairs':len(observed.keys()&previous),
                'new_pairs':len(new),'union_pairs':len(observed.keys()|previous),'new_sites':len(present_sites-past_sites),
                'union_sites':len(present_sites|past_sites),
                'current_targetless_sites':len(present_targetless),'baseline_targetless_sites':len(past_targetless),
                'new_targetless_sites':len(present_targetless-past_targetless),
                'union_targetless_sites':len(present_targetless|past_targetless),
                'scope':'current selected rows compared with entire baseline',
                'current_trace_lines':[start_line,end_line],'verified_window':window,
                'pairs':[{'site':src,'target':dst,'source':first['artifact'],'source_line':observed[(src,dst)],
                          'new_site':src not in past_sites} for src,dst in new[offset:offset+limit]]}

    def stats(self):
        return {'sources':dict(self.conn.execute('SELECT key,n FROM counts')),
                'nodes':dict(self.conn.execute('SELECT kind,count(*) FROM nodes GROUP BY kind')),
                'edges':dict(self.conn.execute('SELECT relation,count(*) FROM edges GROUP BY relation'))}


def _page(limit, offset):
    if not 1 <= limit <= 500 or offset < 0:
        raise ValueError('limit must be 1..500 and offset must be nonnegative')
    return limit, offset


_RUN_APP_ID = 0x57485231
_BUCKET_FLIPS = 300
_MAX_RECORD_BYTES = 64 * 1024
_OBSERVER_BUILD = '3B098165144C6B9E52BAF624B3204ADDA966D04F54F187176B7596FBF512879B'
_HOOKS = {
    'pistol_shot': ('0x00303920', 'function:0x00303488', None,
                    ('slot', 'pawn_id', 'crosshair_target', 'spawn_result')),
    'damage': ('0x001459F4', 'function:0x001457E8', None,
               ('victim_slot', 'victim_pawn_id', 'attacker_slot', 'attacker_network_slot',
                'damage_type', 'amount', 'health_before', 'health_after')),
    'kill_credit': ('0x000EF0D4', 'function:0x000EE760', 'fragment:0x000EE7D8',
                    ('killer_slot', 'victim_slot', 'killer_network_slot', 'victim_network_slot', 'kills')),
}
_ANCHORS = 'tools/game_control/native/anchors.json'


def _run_schema(conn):
    app = conn.execute('PRAGMA application_id').fetchone()[0]
    if app == _RUN_APP_ID:
        return
    if app or conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
        raise ValueError('Refusing to write native evidence into a different database')
    conn.executescript(f"""
        BEGIN IMMEDIATE;
        CREATE TABLE IF NOT EXISTS runs(
            run INTEGER PRIMARY KEY, observer TEXT, build_manifest TEXT, environment TEXT,
            build_hash TEXT, file_id TEXT, offset INTEGER DEFAULT 0, lines INTEGER DEFAULT 0,
            last_seq INTEGER DEFAULT -1, last_flip INTEGER DEFAULT -1, last_us INTEGER DEFAULT -1,
            last_sample_flip INTEGER DEFAULT -1, tail_hash TEXT DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS events(
            run INTEGER, seq INTEGER, flip INTEGER, monotonic_us INTEGER, kind TEXT, guest_pc TEXT,
            symbol TEXT, fragment TEXT, source_line INTEGER, byte_start INTEGER, byte_end INTEGER,
            payload TEXT, PRIMARY KEY(run,seq)
        );
        CREATE INDEX IF NOT EXISTS events_by_flip ON events(run,flip,seq);
        CREATE INDEX IF NOT EXISTS events_by_symbol ON events(symbol,run,flip);
        CREATE TABLE IF NOT EXISTS sample_buckets(
            run INTEGER, bucket INTEGER, records INTEGER, first_flip INTEGER, last_flip INTEGER,
            first_line INTEGER, last_line INTEGER, first_offset INTEGER, end_offset INTEGER,
            first_sample TEXT, last_sample TEXT, PRIMARY KEY(run,bucket)
        );
        PRAGMA application_id={_RUN_APP_ID};
        COMMIT;
    """)


def _tail_hash(stream, offset):
    start = max(0, offset - 4096)
    stream.seek(start)
    return hashlib.sha256(stream.read(offset - start)).hexdigest()


def _run_binding(run_id, observer_path, build_manifest, environment_path):
    if type(run_id) != int or run_id < 1:
        raise ValueError('Native run ID must be a positive integer')
    build = _load(build_manifest)
    if (build_manifest.name != f'run-{run_id}-build.json' or
            'run' in build and (type(build['run']) != int or build['run'] != run_id)):
        raise ValueError('Build manifest does not identify the requested run')
    digest = str(build.get('sha256','')).upper()
    if not re.fullmatch('[A-F0-9]{64}',digest):
        raise ValueError('Invalid executable SHA256')
    configured = None
    if 'environment' in build:
        configured = [l.partition('=')[2].strip() for l in build['environment'] if l.startswith('PORT_SPLIT_OBSERVER=')]
        if len(configured) != 1 or Path(configured[0]).resolve() != observer_path:
            raise ValueError('Observer file differs from the build manifest launch environment')
    if environment_path == build_manifest:
        if not configured:
            raise ValueError('Build manifest has no observer launch environment')
        return digest
    markers = [l.partition('=')[2].strip() for l in environment_path.read_text(encoding='utf-8-sig').splitlines()
               if l.startswith('PORT_SPLIT_OBSERVER=')]
    if (len(markers) != 1 or Path(markers[0]).resolve() != observer_path or
            configured is None and observer_path.name != f'run-{run_id}-observer.jsonl'):
        raise ValueError('Observer file is not bound to the requested run and launch environment')
    return digest


def _sample_summary(row):
    players = row.get('players')
    if not isinstance(players, list) or len(players) > 2 or any(not isinstance(p,dict) for p in players):
        raise ValueError('Invalid observer sample roster')
    keys = ('slot','network_slot','team','state','pawn_id','position','health','alive',
            'target_actor_id','kills','deaths','mounted')
    return _json({'seq':row['seq'], 'monotonic_us':row['monotonic_us'], 'game_ms':row.get('game_ms'),
                  'round_phase':row.get('round_phase'), 'round_live':row.get('round_live'),
                  'match_mode':row.get('match_mode'),
                  'players':[{k:p[k] for k in keys if k in p} for p in players]})


def ingest_run(run_id, observer_path, build_manifest, environment_path=None, *, db_path=DEFAULT_RUN_DB,
               max_records=50000, through_flip=None):
    """Consume complete, append-only schema-1 rows in one transaction. A partial final line waits."""
    observer, build, environment, db = (Path(p).resolve() for p in
                                        (observer_path, build_manifest, environment_path or build_manifest, db_path))
    digest = _run_binding(run_id, observer, build, environment)
    if type(max_records) != int or not 1 <= max_records <= 100000 or (
            through_flip is not None and (type(through_flip) != int or through_flip < 0)):
        raise ValueError('Invalid ingestion bound')
    db.parent.mkdir(parents=True, exist_ok=True)
    with observer.open('rb') as stream:
        info = os.fstat(stream.fileno())
        file_id = f'{info.st_dev}:{info.st_ino}'
        binding = (str(observer),str(build),str(environment),digest,file_id)
        conn = sqlite3.connect(db,timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            _run_schema(conn)
            conn.execute('BEGIN IMMEDIATE')
            if conn.execute('SELECT 1 FROM runs WHERE file_id=? AND run<>?',(file_id,run_id)).fetchone():
                raise ValueError('Observer file is already bound to another run')
            conn.execute("""INSERT INTO runs(run,observer,build_manifest,environment,build_hash,file_id)
                            VALUES(?,?,?,?,?,?) ON CONFLICT(run) DO NOTHING""",(run_id,*binding))
            saved = conn.execute('SELECT * FROM runs WHERE run=?',(run_id,)).fetchone()
            if tuple(saved[k] for k in ('observer','build_manifest','build_hash','file_id')) != (
                    str(observer),str(build),digest,file_id):
                raise ValueError('Run is already bound to a different source or executable')
            offset, lines = saved['offset'], saved['lines']
            last_seq, last_flip, last_us, last_sample = (saved[k] for k in
                                                        ('last_seq','last_flip','last_us','last_sample_flip'))
            if offset > info.st_size or offset and _tail_hash(stream,offset) != saved['tail_hash']:
                raise ValueError('Observer source was truncated or rewritten at the checkpoint')
            stream.seek(offset)
            consumed = 0
            while consumed < max_records and offset < info.st_size:
                # Snapshot size prevents reading past what existed at entry.
                raw = stream.readline(min(_MAX_RECORD_BYTES + 1, info.st_size - offset))
                if len(raw) > _MAX_RECORD_BYTES:
                    raise ValueError(f'Oversized observer record at line {lines + 1}')
                if not raw.endswith(b'\n'):
                    break
                record = json.loads(raw)
                if not isinstance(record,dict) or type(record.get('schema')) != int or record['schema'] != 1:
                    raise ValueError(f'Unsupported observer schema at line {lines + 1}')
                if 'run' in record and (type(record['run']) != int or record['run'] != run_id):
                    raise ValueError('Event belongs to a different run')
                seq, flip, us = (record.get(k) for k in ('seq','flip','monotonic_us'))
                if not all(type(v) == int and 0 <= v <= 2**63-1 for v in (seq,flip,us)):
                    raise ValueError(f'Invalid observer counters at line {lines + 1}')
                if seq <= last_seq or flip < last_flip or us < last_us:
                    raise ValueError(f'Observer clock or sequence restarted at line {lines + 1}')
                if through_flip is not None and flip > through_flip:
                    break
                kind = record.get('kind')
                line, end = lines + 1, offset + len(raw)
                if kind == 'sample':
                    if flip <= last_sample:
                        raise ValueError('Duplicate or regressing observer sample')
                    fields = _sample_summary(record)
                    conn.execute("""INSERT INTO sample_buckets VALUES(?,?,1,?,?,?,?,?,?,?,?)
                       ON CONFLICT(run,bucket) DO UPDATE SET records=records+1,
                       last_flip=excluded.last_flip,last_line=excluded.last_line,
                       end_offset=excluded.end_offset,last_sample=excluded.last_sample""",
                                 (run_id, flip//_BUCKET_FLIPS, flip, flip, line, line, offset, end, fields, fields))
                    last_sample = flip
                elif isinstance(kind,str) and kind in _HOOKS:
                    pc, symbol, fragment, fields = _HOOKS[kind]
                    if digest != _OBSERVER_BUILD:
                        pc = symbol = fragment = None
                    payload = {key:record[key] for key in fields if key in record}
                    conn.execute('INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                                 (run_id,seq,flip,us,kind,pc,symbol,fragment,line,offset,end,_json(payload)))
                else:
                    raise ValueError(f'Unknown observer record kind at line {line}')
                offset, lines, last_seq, last_flip, last_us = end, line, seq, flip, us
                consumed += 1
            conn.execute("""UPDATE runs SET offset=?,lines=?,last_seq=?,last_flip=?,last_us=?,
                         last_sample_flip=?,tail_hash=? WHERE run=?""",
                         (offset,lines,last_seq,last_flip,last_us,last_sample,_tail_hash(stream,offset),run_id))
            conn.commit()
            return {'run':run_id,'new_records':consumed,'lines':lines,'offset':offset,'last_flip':last_flip,
                    'bytes_available_at_start':info.st_size,'source':str(observer),'build_hash':digest}
        finally:
            conn.close()


class NativeEvidence:
    """Read-only companion to Knowledge. Sample rows summarize overlapping flip buckets."""
    def __init__(self, path=DEFAULT_RUN_DB):
        self.conn = sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True)
        self.conn.row_factory = sqlite3.Row
        if self.conn.execute('PRAGMA application_id').fetchone()[0] != _RUN_APP_ID:
            self.conn.close()
            raise ValueError('Not a native run evidence database')

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.conn.close()

    def run(self, run_id):
        row = self.conn.execute('SELECT * FROM runs WHERE run=?',(run_id,)).fetchone()
        if row is None:
            return None
        return dict(row) | {'code_mapping':'matched build manifest' if row['build_hash'] == _OBSERVER_BUILD
                            else 'unknown executable mapping',
            'hook_counts':dict(self.conn.execute(
            'SELECT kind,count(*) FROM events WHERE run=? GROUP BY kind',(run_id,))),
            'sample_count':self.conn.execute('SELECT coalesce(sum(records),0) FROM sample_buckets WHERE run=?',
                                             (run_id,)).fetchone()[0],
            'boarding_outcomes':[dict(outcome=record['outcome'], button=record['admitted_button'],
                                      flip=record['admission_after_flip']) for record in self.boarding(run_id)]}

    def events(self, run_id, *, start_flip=0, end_flip=None, kind=None, symbol=None, limit=50, offset=0):
        end = _end_flip(start_flip,end_flip)
        sql = """SELECT e.*,r.observer AS source,r.build_hash FROM events e JOIN runs r USING(run)
                 WHERE run=? AND flip BETWEEN ? AND ? AND (? IS NULL OR kind=?)
                 AND (? IS NULL OR symbol=? OR fragment=? OR guest_pc=?) ORDER BY seq LIMIT ? OFFSET ?"""
        args = (run_id,start_flip,end,kind,kind,symbol,symbol,symbol,symbol,*_page(limit,offset))
        return [dict(row) | {'payload':json.loads(row['payload']),
                              'anchor_source':_ANCHORS+'#/hooks/'+row['kind'] if row['guest_pc'] else None,
                              'interpretation':'raw observer hook; round and actor qualification separate'}
                for row in self.conn.execute(sql,args)]

    def samples(self, run_id, *, start_flip=0, end_flip=None, limit=50, offset=0):
        end = _end_flip(start_flip,end_flip)
        sql = """SELECT b.*,r.observer AS source FROM sample_buckets b JOIN runs r USING(run)
                 WHERE run=? AND b.last_flip>=? AND b.first_flip<=? ORDER BY bucket LIMIT ? OFFSET ?"""
        return [dict(row) | {'first_sample':json.loads(row['first_sample']),'last_sample':json.loads(row['last_sample']),
                             'guest_pc':None, 'scope':'whole overlapping sample bucket'}
                for row in self.conn.execute(sql,(run_id,start_flip,end,*_page(limit,offset)))]

    def sample(self, run_id, flip):
        """Read one exact sample from the original sidecar, using the index to seek."""
        _end_flip(flip,flip)
        record = self.conn.execute("""SELECT b.*,r.observer,r.file_id,r.build_hash,r.offset,r.tail_hash
                    FROM sample_buckets b JOIN runs r USING(run)
                    WHERE b.run=? AND b.bucket=? AND ? BETWEEN b.first_flip AND b.last_flip""",
                                   (run_id,flip//_BUCKET_FLIPS,flip)).fetchone()
        if record is None:
            return None
        with Path(record['observer']).open('rb') as stream:
            info = os.fstat(stream.fileno())
            if (record['file_id'] != f'{info.st_dev}:{info.st_ino}' or info.st_size < record['offset']
                    or _tail_hash(stream,record['offset']) != record['tail_hash']):
                raise ValueError('Observer file identity or checkpoint changed')
            stream.seek(record['first_offset'])
            for line in range(record['first_line'],record['last_line']+1):
                start = stream.tell()
                raw = stream.readline(min(record['end_offset']-start,_MAX_RECORD_BYTES+1))
                if len(raw) > _MAX_RECORD_BYTES or not raw.endswith(b'\n'):
                    raise ValueError('Invalid record in indexed observer bucket')
                row = json.loads(raw)
                if row['flip'] > flip:
                    break
                if row['flip'] == flip and row['kind'] == 'sample':
                    return {'run':run_id,'source':record['observer'],'source_line':line,'byte_start':start,
                            'byte_end':stream.tell(),'build_hash':record['build_hash'],'guest_pc':None,
                            'record':row}
        return None

    def measurements(self, run_id, *, symbol=None):
        references = {
            'function:0x00190E00':{'field':'chassis forward','source':'work/team/resume-20261129/aircraft-re/REPORT.md:10'},
            'function:0x00190D80':{'field':'chassis position','source':'work/team/resume-20261129/native-observer/REPORT.md:37'},
        }
        if symbol is not None and symbol not in references:
            return []
        if not self.conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='flight_measurements'").fetchone():
            return []
        return [dict(row) | {'measurement':json.loads(row['measurement']),'static_field_references':references,'guest_pc':None}
                for row in self.conn.execute('SELECT * FROM flight_measurements WHERE run=? ORDER BY start_flip',(run_id,))]

    def boarding(self, run_id):
        """Return separately replayed outcomes, without creating observer hook rows."""
        if not self.conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='boarding_attempts'").fetchone():
            return []
        return [json.loads(row['evidence']) for row in self.conn.execute(
            'SELECT evidence FROM boarding_attempts WHERE run=? ORDER BY ack_offset',(run_id,))]


def ingest_flight_measurement(run, receipt, *, db_path=DEFAULT_RUN_DB):
    """Index a specific recorded forward/turn calibration after checking the native samples."""
    receipt = Path(receipt).resolve()
    raw = receipt.read_bytes()
    doc = json.loads(raw)
    if doc['run'] != run or set(doc['spans']) != {'forward','turn'}:
        raise ValueError('Invalid flight calibration receipt')
    with NativeEvidence(db_path) as native:
        state = native.run(run)
        if state is None or state['build_hash'] != _OBSERVER_BUILD:
            raise ValueError('Missing indexed native observation for calibrated executable')
        start, middle = doc['spans']['forward']['flips']
        turn_start, end = doc['spans']['turn']['flips']
        if not start < middle == turn_start < end == doc['observer_prefix_through_flip']:
            raise ValueError('Calibration windows do not cover the stated prefix endpoint')
        ends = [native.sample(run,flip) for flip in (start,middle,end)]
        if not all(ends):
            raise ValueError('Flight calibration endpoints are missing from the indexed observations')
        digest = hashlib.sha256()
        with Path(state['observer']).open('rb') as src:
            remaining = ends[-1]['byte_end']
            while remaining:
                chunk = src.read(min(remaining,1024*1024))
                if not chunk:
                    raise ValueError('Observer prefix truncated')
                remaining -= len(chunk)
                digest.update(chunk)
            if digest.hexdigest() != doc['observer_prefix_sha256']:
                raise ValueError('Flight observation prefix does not match the receipt')
            src.seek(ends[0]['byte_start'])
            sample_count = 0
            while src.tell() < ends[-1]['byte_end']:
                sample = json.loads(src.readline(_MAX_RECORD_BYTES+1))
                if sample['kind'] != 'sample':
                    continue
                player = next((p for p in sample['players'] if p.get('slot')==doc['port']),{})
                vehicle = player.get('vehicle') or {}
                identity = [player.get('pawn_id'),vehicle.get('vehicle_id'),vehicle.get('seat_id'),player.get('pad_port')]
                if None in identity or identity != doc['bound_pawn_vehicle_seat_pad'] or not sample['round_live']:
                    raise ValueError('Flight interval lost actor, vehicle, seat, pad or live-round binding')
                sample_count += 1
            if sample_count != doc['verified_samples']:
                raise ValueError('Flight receipt sample count mismatch')
        results = []
        for index,span in enumerate(('forward','turn')):
            left,right = ends[index:index+2]
            pair = [edge['record'] for edge in (left,right)]
            vehicles = [next(p['vehicle'] for p in row['players'] if p['slot']==doc['port']) for row in pair]
            positions = [v['position'] for v in vehicles]
            a,b = [v['forward'] for v in vehicles]
            dx,dy,dz = (v-u for u,v in zip(*positions))
            seconds = (pair[1]['game_ms']-pair[0]['game_ms'])/1000
            computed = {'seconds':seconds,'xy_ft':math.hypot(dx,dy),'chassis_z_change_ft':dz,
                        'signed_forward_ft':(dx*a[0]+dy*a[1])/math.hypot(*a[:2]),
                        'turn_deg':math.degrees(math.atan2(a[0]*b[1]-a[1]*b[0],a[0]*b[0]+a[1]*b[1]))}
            claimed = doc['spans'][span]
            if (positions != claimed['positions_ft'] or [v['ship_state_id'] for v in vehicles]!=claimed['ship_states']
                    or any(not math.isclose(value,claimed[k],abs_tol=1e-6) for k,value in computed.items())):
                raise ValueError(f'Flight calibration disagrees with native samples for {span}')
            facts = dict(computed,positions_ft=positions,ship_states=claimed['ship_states'],
                         pawn_vehicle_seat_pad=doc['bound_pawn_vehicle_seat_pad'],port=doc['port'],round=doc['round'],
                         source=state['observer'],byte_start=left['byte_start'],byte_end=right['byte_end'],
                         observer_prefix_sha256=digest.hexdigest(),field_source='tools/game_control/native/port_split_observer.cpp',
                         scope='observed chassis motion within this run and flip interval')
            results.append((run,span,*claimed['flips'],str(receipt),hashlib.sha256(raw).hexdigest(),_json(facts)))
    conn = sqlite3.connect(db_path)
    try:
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            conn.execute("""CREATE TABLE IF NOT EXISTS flight_measurements(run INTEGER,span TEXT,start_flip INTEGER,
                        end_flip INTEGER,receipt TEXT,receipt_sha256 TEXT,measurement TEXT,
                        PRIMARY KEY(run,span,start_flip,end_flip))""")
            for result in results:
                found = conn.execute('SELECT * FROM flight_measurements WHERE run=? AND span=? AND start_flip=? AND end_flip=?',
                                     result[:4]).fetchone()
                if found is not None and found != result:
                    raise ValueError('Previously indexed flight calibration differs')
                conn.execute('INSERT OR IGNORE INTO flight_measurements VALUES(?,?,?,?,?,?,?)',result)
        return {'run':run,'new_spans':conn.total_changes,'samples_verified':sample_count}
    finally:
        conn.close()


def _boarding_sources(hashes, paths):
    """Snapshot original archived files and check them against the owner's SHA list."""
    root = hashes.parent.resolve()
    manifest = hashes.read_bytes()
    pins = {}
    for line in manifest.decode('utf-8-sig').splitlines():
        match = re.fullmatch(r'([a-fA-F0-9]{64})\s+(.+)',line.strip())
        if not match or match[2] in pins:
            raise ValueError('Invalid or duplicate entry in the boarding SHA manifest')
        pins[match[2]] = match[1].lower()
    data = {}
    sources = {'hashes':{'path':str(hashes),'sha256':hashlib.sha256(manifest).hexdigest()}}
    for name,path in paths.items():
        member = path.resolve().relative_to(root).as_posix()
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if pins.get(member) != digest:
            raise ValueError(f'Boarding source fingerprint differs for {name}')
        data[name] = raw
        sources[name] = {'path':str(path),'sha256':digest}
    return data,sources


def _boarding_setup_images(run, setup_gate, expected_sha256):
    """Bind two distinct originals to the independently pinned run gate."""
    raw = setup_gate.read_bytes()
    gate_digest = hashlib.sha256(raw).hexdigest()
    if not isinstance(expected_sha256,str) or gate_digest != expected_sha256.lower():
        raise ValueError('Setup gate differs from the independently pinned SHA-256')
    doc = json.loads(raw)
    lists = [doc[key] for key in ('matches','frames') if key in doc]
    if (type(doc.get('run')) is not int or doc['run'] != run or len(lists) != 1
            or not isinstance(lists[0],list) or len(lists[0]) < 2):
        raise ValueError('Setup gate must identify this run and at least two original captures')
    paths,indices,digests = set(),set(),set()
    images = []
    for match in lists[0]:
        path = Path(match['path']).resolve()
        frame = re.fullmatch(rf'run-{run}-t(\d+)\.png',path.name)
        if frame is None:
            raise ValueError('Setup capture filename identifies a different run')
        index = int(frame[1])
        if 'elapsed' in match and (type(match['elapsed']) is not int or match['elapsed'] != index):
            raise ValueError('Setup capture index disagrees with the original gate evidence')
        image = path.read_bytes()
        digest = hashlib.sha256(image).hexdigest()
        if digest != match['sha256'].lower():
            raise ValueError('Setup capture bytes disagree with the original gate evidence')
        if path in paths or index in indices or digest in digests:
            raise ValueError('Setup captures must have distinct paths, indices and digests')
        rect = match.get('rect')
        if rect is not None and (not isinstance(rect,list) or len(rect)!=4 or any(type(n) is not int for n in rect)):
            raise ValueError('Invalid setup capture rectangle')
        paths.add(path)
        indices.add(index)
        digests.add(digest)
        images.append((image,rect,{'path':str(path),'sha256':digest,'capture_index':index}))
    return images,gate_digest


def _boarding_scene(run, setup_gate, expected_sha256):
    """Read matching original Game Options captures, never configured host fields."""
    from rapidocr import RapidOCR
    from .round_preflight import RoundCase, _options, _picture

    images,gate_digest = _boarding_setup_images(run,setup_gate,expected_sha256)
    reader = RapidOCR(params={'Global.log_level':'error','EngineConfig.onnxruntime.intra_op_num_threads':2,
                              'EngineConfig.onnxruntime.inter_op_num_threads':1})
    shots = []
    fields = []
    for image,rect,source in images:
        observed = _options(_picture(image,rect),reader)
        if observed.get('tab') != 'Game Options' or type(observed.get('time_limit_minutes')) is not int:
            raise ValueError('Setup capture does not establish the observed Game Options')
        case = RoundCase.from_labels(observed['map'],observed['mode'],observed['layout'])
        fields.append({'map_id':case.map_id,'mode_id':case.mode_id,'map':observed['map'],
                       'mode':observed['mode'],'layout':observed['layout'],
                       'time_limit_minutes':observed['time_limit_minutes']})
        shots.append(source)
    if any(scene != fields[0] for scene in fields[1:]):
        raise ValueError('Original Game Options captures disagree')
    return fields[0] | {'scope':'observed Game Options','captures':shots,'receipt':str(setup_gate),
                        'receipt_sha256':gate_digest}


def _boarding_actor(record, attempt, precommit, launch, close):
    from .boarding import _vacant_target

    players = [player for player in record['players'] if player.get('slot') == attempt.slot]
    if len(players) != 1:
        raise ValueError('Boarding actor is ambiguous in the original observer')
    player = players[0]
    keys = ('pawn_id','life_epoch','network_slot','pad_port','deaths')
    actor = {key:player.get(key) for key in keys}
    if precommit is not None:
        expected = {key:getattr(attempt,key) for key in ('run','round','slot','receipt_port','pre_flip','command')}
        expected |= {'native_sequence':record['seq'],'guest_ms':record['game_ms'],
                     'native_monotonic_us':record['monotonic_us'],'life':list(actor.values()),
                     'pre_position':player['position'],'actual_team':player['team'],'candidate':player['boarding_target']}
        provided = {key:precommit.get(key) for key in expected}
        if json.dumps(provided,sort_keys=True,allow_nan=False) != json.dumps(expected,sort_keys=True,allow_nan=False):
            raise ValueError('Boarding precommit disagrees with the actor, target or pre-action sample')
        if attempt.expected_target is not None:
            intended = asdict(attempt.expected_target)
            declared = precommit.get('expected_target')
            if declared is None:
                candidate = _vacant_target(player,attempt.pre_flip)
                declared = asdict(candidate) if candidate is not None else None
            if json.dumps(declared,sort_keys=True,allow_nan=False) != json.dumps(intended,sort_keys=True,allow_nan=False):
                raise ValueError('Archived declaration does not bind the intended pilot seat')
        stamp = datetime.fromisoformat(precommit['precommit_utc'])
        launched = datetime.fromisoformat(launch['launched_utc'])
        closed = datetime.fromisoformat(close['requested_utc'])
        if any(value.utcoffset() is None for value in (stamp,launched,closed)) or not launched <= stamp < closed:
            raise ValueError('Declared boarding timestamp is outside the pinned launch and close interval')
    return actor | {'team':player.get('team')}


def ingest_boarding(run, receipt, hashes, setup_gate, round_start_flip, *, setup_gate_sha256,
                    precommit=None, expected_button=None, round_end_flip=None, db_path=DEFAULT_RUN_DB):
    """Replay a closed native boarding attempt before indexing its scoped outcome."""
    from .boarding import BoardingAttempt, PilotSeat, verify_boarding
    from .native_events import RoundBounds
    from .observe import native_records

    hashes,receipt,setup_gate = (Path(path).resolve() for path in (hashes,receipt,setup_gate))
    root = hashes.parent
    if setup_gate.parent != root:
        raise ValueError('Setup gate must come from the sealed run archive')
    paths = {'observer':root/'observer.jsonl','native_log':root/'native.log','launch':root/'launch.json',
             'close':root/'normal-close.json','receipt':receipt}
    if precommit is not None:
        paths['precommit'] = Path(precommit).resolve()
    data,sources = _boarding_sources(hashes,paths)
    try:
        doc = json.loads(data['receipt'])
        if expected_button is not None and doc.setdefault('expected_button',expected_button) != expected_button:
            raise ValueError('Expected button disagrees with the archived boarding receipt')
        if doc.get('expected_target') is not None:
            doc['expected_target'] = PilotSeat(**doc['expected_target'])
        attempt = BoardingAttempt(**doc)
        if type(attempt.run) is not int or attempt.run != run or type(run) is not int or run < 1:
            raise ValueError('Boarding receipt identifies a different run')
        if attempt.expected_target is not None and 'precommit' not in data:
            raise ValueError('Caller-declared target needs its archived precommit')
        plan = json.loads(data['precommit']) if 'precommit' in data else None
        if 'precommit' in data and not isinstance(plan,dict):
            raise ValueError('Expected a boarding precommit object')
        launch = json.loads(data['launch'])
        close = json.loads(data['close'])
        digest = launch['sha256']
        if (type(launch.get('run')) is not int or launch['run'] != run
                or Path(launch['observer']).resolve() != paths['observer'] or not re.fullmatch('[A-Fa-f0-9]{64}',digest)):
            raise ValueError('Boarding capture and executable disagree with the launch receipt')
        if type(close.get('run')) is not int or close['run'] != run or close.get('exited') is not True:
            raise ValueError('Boarding capture is missing its closed run receipt')
        bounds = RoundBounds(run,attempt.round,round_start_flip,round_end_flip)
        with NativeEvidence(db_path) as native:
            state = native.run(run)
            if (state is None or state['build_hash'] != digest.upper()
                    or Path(state['observer']).resolve() != paths['observer']
                    or state['last_sample_flip'] < attempt.through_flip):
                raise ValueError('Index the matching native observer and executable before boarding')
            sample = native.sample(run,attempt.pre_flip)
            if sample is None:
                raise ValueError('Boarding pre-action flip is missing from the run index')
            start = native.sample(run,round_start_flip)
            before_start = native.sample(run,round_start_flip-1) if round_start_flip else None
            if (start is None or start['record'].get('round_live') is not True
                    or start['record'].get('round_phase') != 11
                    or start['record'].get('match_mode') != sample['record'].get('match_mode')
                    or before_start is None or before_start['record'].get('round_live') is not False):
                raise ValueError('Boarding round start disagrees with the native phase boundary')
        record = json.loads(data['observer'][sample['byte_start']:sample['byte_end']])
        if record != sample['record']:
            raise ValueError('Indexed pre-action sample disagrees with the sealed observer')
        actor = _boarding_actor(record,attempt,plan,launch,close)
        with TextIOWrapper(BytesIO(data['observer']),encoding='utf-8-sig') as observer:
            result = verify_boarding(native_records(observer),BytesIO(data['native_log']),attempt,bounds)
        if result.outcome == 'unknown' or result.requested_hold_met is False and result.outcome != 'stayed_on_foot':
            raise ValueError('Boarding verifier did not establish the claimed observation')
        scene = _boarding_scene(run,setup_gate,setup_gate_sha256)
    except (AttributeError,KeyError,TypeError) as error:
        raise ValueError(f'Malformed boarding evidence: {error}') from error

    evidence = asdict(result) | {
        'run':run,'round':attempt.round,'slot':attempt.slot,'actor':actor,'scene':scene,
        'build_hash':digest.upper(),'command':attempt.command,'ack_log_offset':attempt.ack_log_offset,
        'pre_flip':attempt.pre_flip,'through_flip':attempt.through_flip,'round_start_flip':round_start_flip,
        'round_end_flip':round_end_flip,'sources':sources,
        'round_start_source_line':start['source_line'],
        'target_intent':'caller_declared' if attempt.expected_target is not None else 'native_selection',
        'precommit':None if plan is None else {'declared_utc':plan['precommit_utc'],'timing_verified':False,
            'association':plan.get('association'),
            'scope':'Archived identity matches the native sample. The host timestamp has no authenticated publication clock join.'},
        'scope':'Bounded native boarding observation. Approach and occupied-seat controls are separate.',
    }
    row = (run,sources['native_log']['sha256'],attempt.ack_log_offset,_json(evidence))
    conn = sqlite3.connect(db_path,timeout=15)
    try:
        with conn:
            conn.execute('BEGIN IMMEDIATE')
            if conn.execute('PRAGMA application_id').fetchone()[0] != _RUN_APP_ID:
                raise ValueError('Expected the same native evidence database at commit')
            binding = conn.execute('SELECT observer,build_hash,file_id,last_sample_flip FROM runs WHERE run=?',
                                   (run,)).fetchone()
            if (not binding or binding[:3] != (state['observer'],state['build_hash'],state['file_id'])
                    or binding[3] < attempt.through_flip):
                raise ValueError('Native observer binding changed before boarding commit')
            conn.execute("""CREATE TABLE IF NOT EXISTS boarding_attempts(run INTEGER, log_sha256 TEXT,
                ack_offset INTEGER, evidence TEXT, PRIMARY KEY(run,ack_offset), UNIQUE(log_sha256,ack_offset))""")
            prior = conn.execute("""SELECT * FROM boarding_attempts WHERE (run=? OR log_sha256=?)
                                     AND ack_offset=?""",row[:3]).fetchall()
            if prior and prior != [row]:
                raise ValueError('Boarding admission is already indexed with different evidence or another run')
            if not prior:
                conn.execute('INSERT INTO boarding_attempts VALUES(?,?,?,?)',row)
        return {'run':run,'new_attempts':conn.total_changes,'outcome':result.outcome}
    finally:
        conn.close()


def _end_flip(start, end):
    if type(start) != int or start < 0 or end is not None and (type(end) != int or end < start):
        raise ValueError('Invalid flip range')
    return 2**63-1 if end is None else end


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db',type=Path,default=DEFAULT_DB)
    parser.add_argument('--run-db',type=Path,default=DEFAULT_RUN_DB)
    commands = parser.add_subparsers(dest='cmd',required=True)
    commands.add_parser('stats')
    commands.add_parser('build')
    commands.add_parser('index-dispatch').add_argument('run',type=int)
    commands.add_parser('index-dispatch-phases').add_argument('run',type=int)
    commands.add_parser('index-live-windows').add_argument('run',type=int)
    commands.add_parser('index-gameplay-roles')
    delta = commands.add_parser('compare-dispatch')
    delta.add_argument('run',type=int)
    delta.add_argument('baseline',type=int,nargs='+',help='one or more runs whose observed pairs form the baseline')
    delta.add_argument('--phase',choices=tuple(DISPATCH_PHASES),default='returned')
    delta.add_argument('--limit',type=int,default=25)
    delta.add_argument('--offset',type=int,default=0)
    delta.add_argument('--start-line',type=int,default=1,help='inclusive source line in the current trace')
    delta.add_argument('--end-line',type=int,help='inclusive source line in the current trace')
    delta.add_argument('--window',help='verified runtime-window node from the current run')
    gaps = commands.add_parser('unseen-dispatch')
    gaps.add_argument('runs',type=int,nargs='+')
    gaps.add_argument('--subsystem',help='list the specific unseen sites for one caller subsystem')
    gaps.add_argument('--limit',type=int,default=25)
    gaps.add_argument('--offset',type=int,default=0)
    importer = commands.add_parser('ingest-run')
    importer.add_argument('run',type=int)
    importer.add_argument('--observer',type=Path,required=True)
    importer.add_argument('--build-manifest',type=Path,required=True)
    importer.add_argument('--environment',type=Path,help='optional separate launch environment log')
    importer.add_argument('--through-flip',type=int)
    importer.add_argument('--max-records',type=int,default=50000)
    commands.add_parser('run').add_argument('run',type=int)
    measurements = commands.add_parser('measurements')
    measurements.add_argument('run',type=int)
    measurements.add_argument('--symbol',help='static field correspondence')
    flight = commands.add_parser('ingest-flight-measurement')
    flight.add_argument('run',type=int)
    flight.add_argument('--receipt',type=Path,required=True)
    commands.add_parser('boarding',help='list verified native boarding attempts').add_argument('run',type=int)
    boarding = commands.add_parser('ingest-boarding',help='replay the sealed sources of a boarding attempt')
    boarding.add_argument('run',type=int)
    boarding.add_argument('--receipt',type=Path,required=True)
    boarding.add_argument('--hashes',type=Path,required=True,help='run archive sha256.txt')
    boarding.add_argument('--setup-gate',type=Path,required=True,help='reviewed original Game Options captures')
    boarding.add_argument('--setup-gate-sha256',required=True,help='independently pinned setup gate digest')
    boarding.add_argument('--precommit',type=Path)
    boarding.add_argument('--expected-button',choices=('SQUARE','CIRCLE'),help='declare the button of an older receipt')
    boarding.add_argument('--round-start-flip',type=int,required=True)
    boarding.add_argument('--round-end-flip',type=int)
    sample = commands.add_parser('sample')
    sample.add_argument('run',type=int)
    sample.add_argument('flip',type=int)
    for name in ('events','samples'):
        sub = commands.add_parser(name)
        sub.add_argument('run',type=int)
        sub.add_argument('--start-flip',type=int,default=0)
        sub.add_argument('--end-flip',type=int)
        sub.add_argument('--limit',type=int,default=50)
        sub.add_argument('--offset',type=int,default=0)
        if name == 'events':
            sub.add_argument('--kind',choices=tuple(_HOOKS))
            sub.add_argument('--symbol')
    for command in ('search','browse','neighbors','why'):
        sub = commands.add_parser(command)
        if command != 'browse':
            sub.add_argument('query')
        sub.add_argument('--limit',type=int,default=25)
        if command != 'why':
            sub.add_argument('--offset',type=int,default=0)
        if command in ('search','browse'):
            sub.add_argument('--kind')
        if command == 'neighbors':
            sub.add_argument('--run',type=int)
            sub.add_argument('--relation')
            sub.add_argument('--direction', choices=['in','out','both'],default='both')
    args = parser.parse_args(argv)
    if args.cmd == 'index-dispatch':
        result = index_dispatch(args.run,db_path=args.db)
    elif args.cmd == 'index-dispatch-phases':
        result = index_dispatch_phases(args.run,db_path=args.db)
    elif args.cmd == 'index-live-windows':
        result = index_live_windows(args.run,db_path=args.db)
    elif args.cmd == 'index-gameplay-roles':
        result = index_gameplay_roles(db_path=args.db)
    elif args.cmd == 'ingest-run':
        result = ingest_run(args.run,args.observer,args.build_manifest,args.environment,
                            db_path=args.run_db,max_records=args.max_records,through_flip=args.through_flip)
    elif args.cmd == 'ingest-flight-measurement':
        result = ingest_flight_measurement(args.run,args.receipt,db_path=args.run_db)
    elif args.cmd == 'ingest-boarding':
        result = ingest_boarding(args.run,args.receipt,args.hashes,args.setup_gate,args.round_start_flip,
                                 setup_gate_sha256=args.setup_gate_sha256,precommit=args.precommit,expected_button=args.expected_button,
                                 round_end_flip=args.round_end_flip,db_path=args.run_db)
    elif args.cmd in ('run','events','samples','sample','measurements','boarding'):
        with NativeEvidence(args.run_db) as native:
            if args.cmd == 'run':
                result = native.run(args.run)
            elif args.cmd == 'sample':
                result = native.sample(args.run,args.flip)
            elif args.cmd == 'measurements':
                result = native.measurements(args.run,symbol=args.symbol)
            elif args.cmd == 'boarding':
                result = native.boarding(args.run)
            else:
                filters = dict(start_flip=args.start_flip,end_flip=args.end_flip,limit=args.limit,offset=args.offset)
                if args.cmd == 'events':
                    result = native.events(args.run,kind=args.kind,symbol=args.symbol,**filters)
                else:
                    result = native.samples(args.run,**filters)
    elif args.cmd == 'build':
        result = build_index(args.db)
    else:
        with Knowledge(args.db) as kb:
            if args.cmd == 'search':
                result = kb.search(args.query,args.kind,args.limit,args.offset)
            elif args.cmd == 'unseen-dispatch':
                result = kb.unseen_dispatch(args.runs,subsystem=args.subsystem,limit=args.limit,offset=args.offset)
            elif args.cmd == 'compare-dispatch':
                result = kb.compare_dispatch(args.run,args.baseline,phase=args.phase,limit=args.limit,offset=args.offset,
                                             start_line=args.start_line,end_line=args.end_line,window=args.window)
            elif args.cmd == 'browse':
                result = kb.browse(args.kind,args.limit,args.offset)
            elif args.cmd == 'neighbors':
                result = kb.neighbors(args.query,args.relation,args.direction,args.limit,args.offset,run=args.run)
            elif args.cmd == 'why':
                result = kb.why(args.query,args.limit)
            else:
                result = kb.stats()
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__ == '__main__':
    main()
