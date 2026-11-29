"""Inventory Warhawk model evidence from a local decode tree, without exporting assets.

Placement class IDs, NGP header object IDs, and NGP object-table indices are
separate namespaces. `python -m tools.game_control.models --help` lists queries.
"""

import argparse
import ast
from collections import Counter, defaultdict
from copy import deepcopy
import csv
import hashlib
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path, PurePosixPath
import posixpath
import re
import struct
import sys


DEFAULT_DECODE_ROOT = Path('D:/tmp/wh-decode')
DEFAULT_DLC_DECODE_ROOT = Path('D:/tmp/wh-decode-dlc-model-20261129')
DEFAULT_DECODER = Path(__file__).resolve().parents[2] / 'work/re/data-pass/ngp/decode_ngp.py'
ARCHIVE_NAMES = {'disc': 'data00', '0150': 'data00p'}
EXTRACT_NAMES = {name: tag for tag, name in ARCHIVE_NAMES.items()}
ASPECTS = ('objects', 'mesh_nodes', 'render_items', 'static_mesh_items', 'skinned_mesh_items',
           'material_records', 'material_passes', 'texture_records', 'animation_banks',
           'animation_clips', 'rig_transforms', 'skin_bind_matrix_slots', 'collision_meshes',
           'collision_instances', 'collision_volumes')


def _json(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def _sha256_bytes(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _norm(value):
    return value.replace('\\', '/').casefold().lstrip('/')


def _source_name(value):
    name = value.casefold().removesuffix('.psarc')
    return ARCHIVE_NAMES.get(name, name)


def _local_module(path):
    if not path.is_file():
        raise FileNotFoundError(f'Local decoder missing: {path}; supply --decoder or use --index')
    spec = spec_from_file_location('_warhawk_atlas_' + path.stem, path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _object_meshes(doc, decoder, root):
    """Follow actual scene children and keep subtrees owned by other object roots separate."""
    seen, mesh_nodes, items = set(), set(), set()
    todo = [root]
    buf = doc.b
    while todo:
        node = todo.pop()
        if node in seen or node not in doc.scene.seen:
            continue
        seen.add(node)
        op = buf.u8(node)
        if op == 0x08 and node != root:
            continue
        if op == 0x0A:
            mesh_nodes.add(node)
            for i in range(buf.u8(node + 9)):
                item = buf.rel(node + 0x24 + 4 * i)
                if item in doc.scene.items:
                    items.add(item)
        if op in decoder.SCENE_CHILDREN:
            first, stride = decoder.SCENE_CHILDREN[op]
            links = (node + first + stride * i for i in range(buf.u8(node + 1)))
        elif op in decoder.SCENE_SINGLE:
            links = (node + decoder.SCENE_SINGLE[op],)
        else:
            links = ()
        todo.extend(buf.rel(field) for field in links if buf.s32(field))
    return mesh_nodes, items


def _animation_banks(doc, obj):
    buf = doc.b
    start, instance = obj['assets_28'], obj['instance_2c']
    banks = set()
    if start and instance:
        for i in range(buf.u16(start)):
            record = instance + buf.s32(start + 8 + 8 * i)
            if 0 <= record <= len(doc.data) - 16 and buf.u32(record + 8) == 0x18:
                bank = buf.rel(record + 12)
                if bank in doc.anim_banks:
                    banks.add(bank)
    return banks


def _inspect_ngp(path, expected, decoder):
    doc = decoder.load(str(path))
    if hashlib.sha256(doc.data).hexdigest() != expected:
        raise ValueError('NGP does not match the archive index SHA-256')
    doc.parse_all()
    buf = doc.b
    transforms = {bank: buf.u16(buf.rel(bank + 0x18)) if buf.s32(bank + 0x18) and buf.u16(bank + 6) else 0
                  for bank in doc.anim_banks}
    clips = {bank: len(record['clips']) for bank, record in doc.anim_banks.items()}
    items = doc.scene.items
    skin_slots = {identity: buf.u16(identity + 0x30) for identity, item in items.items()
                  if item['kind'] == 2 and buf.s32(identity + 0x1c)}
    counts = Counter(item['kind'] for item in items.values())
    material = dict(getattr(doc, 'materials', ()))
    objects = []
    for obj in doc.objects:
        mesh_nodes, render_items = _object_meshes(doc, decoder, obj['offset'])
        banks = _animation_banks(doc, obj)
        refs = {items[i]['material'] for i in render_items if 'material' in items[i]}
        objects.append({'index': obj['index'], 'offset': obj['offset'], 'node_kind': obj['kind'], 'name': None,
                        'mesh_nodes': len(mesh_nodes), 'render_items': len(render_items),
                        'material_references': len(refs), 'material_records': len(refs & material.keys()),
                        'skinned_mesh_items': sum(items[i]['kind'] == 2 for i in render_items),
                        'skin_bind_matrix_slots': sum(skin_slots.get(i, 0) for i in render_items),
                        'animation_banks': len(banks), 'animation_clips': sum(clips[i] for i in banks),
                        'rig_transforms': sum(transforms[i] for i in banks),
                        'collision_root': obj['collision'] or None})
    return {'container_object_id': doc.header['object_id'], 'format_stamp': doc.header['format_stamp'],
            'object_table': objects, 'render_item_kinds': dict(sorted(counts.items())),
            'ptr_parsed': bool(doc.ptr and doc.ptr['size_ok'] and doc.ptr['ident_matches_ngp']),
            'ptr_extracted_sha256': hashlib.sha256(doc.ptr_data).hexdigest() if doc.ptr_data is not None else None,
            'aspects': {'objects': len(objects), 'mesh_nodes': doc.scene.ops.get(0x0a, 0),
                        'render_items': len(items), 'static_mesh_items': counts[1], 'skinned_mesh_items': counts[2],
                        'material_records': len(material), 'material_passes': sum(material.values()),
                        'texture_records': len(doc.textures), 'animation_banks': len(clips),
                        'animation_clips': sum(clips.values()), 'rig_transforms': sum(transforms.values()),
                        'skin_bind_matrix_slots': sum(skin_slots.values()),
                        'collision_meshes': len(doc.collision.meshes),
                        'collision_instances': len(doc.collision.instances),
                        'collision_volumes': len(doc.collision.volumes)}}


def _members(root):
    path = root / 'all/sha256.tsv'
    with path.open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream, delimiter='\t'))
    return sorted(rows, key=lambda row: (row['source'], row['path']))


def _declared_classes(path):
    if not path.is_file():
        return {}, {}
    tree = ast.parse(path.read_text(encoding='utf-8-sig'))
    declarations, pairs = {}, {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'VEHICLES' for t in node.targets):
            declarations.update(ast.literal_eval(node.value))
        if not isinstance(node, ast.For):
            continue
        tables = {target.value.id for target in ast.walk(node) if isinstance(target, ast.Subscript)
                  and isinstance(target.ctx, ast.Store) and isinstance(target.value, ast.Name)}
        if 'PAIR' in tables:
            for a, b in ast.literal_eval(node.iter):
                pairs[a], pairs[b] = b, a
        if 'VEHICLES' in tables and isinstance(node.target, ast.Name) and isinstance(node.iter, ast.Call):
            # The checked decoder adds the turret range as (kind, odd_name if id % 2 else even_name).
            if not isinstance(node.iter.func, ast.Name) or node.iter.func.id != 'range' or node.iter.keywords:
                continue
            assignment = node.body[0]
            if not isinstance(assignment, ast.Assign) or not isinstance(assignment.value, ast.Tuple) or len(assignment.value.elts) != 2:
                continue
            kind, variants = assignment.value.elts
            if not isinstance(variants, ast.IfExp) or ast.unparse(variants.test) != node.target.id + ' % 2':
                continue
            for model_id in range(*(ast.literal_eval(arg) for arg in node.iter.args)):
                name = variants.body if model_id % 2 else variants.orelse
                declarations[model_id] = ast.literal_eval(kind), ast.literal_eval(name)
    return declarations, pairs


def _placement_classes(root, declarations, declared_pairs):
    base = root / 'tvm3/placement'
    index = base / 'index.json'
    uses = defaultdict(Counter)
    names, kinds, sources = defaultdict(set), defaultdict(set), defaultdict(set)
    pairs = defaultdict(set)
    layouts, gaps = [], []
    for model_id, (kind, name) in declarations.items():
        names[model_id].add(name)
        kinds[model_id].add(kind)
    for model_id, other in declared_pairs.items():
        pairs[model_id].add(other)
    entries = _json(index) if index.is_file() else ()
    for entry in sorted(entries, key=lambda row: (row['map'], row['layout'])):
        map_id, layout = entry['map'], entry['layout']
        path = base / map_id / (layout + '.json')
        if not path.is_file():
            gaps.append(path.relative_to(root).as_posix())
            continue
        data = _json(path)
        layouts.append({'map': map_id, 'layout': layout, 'map_name': data.get('map_name'),
                        'placement_rows': len(data['vehicles'])})
        for row in data['vehicles']:
            for id_key, asset_key, role in (('model', 'asset', 'placed'), ('paired_model', 'paired_asset', 'team_pair')):
                model_id = row.get(id_key)
                if type(model_id) is not int:
                    continue
                name = row.get(asset_key) or ''
                if name:
                    names[model_id].add(name)
                if row.get('kind'):
                    kinds[model_id].add(row['kind'])
                if row.get('src'):
                    sources[model_id].add(row['src'])
                other = row.get('paired_model' if role == 'placed' else 'model')
                if type(other) is int:
                    pairs[model_id].add(other)
                uses[model_id][map_id, layout, role] += 1
    classes = [{'model_id': key, 'names': sorted(names[key]), 'kinds': sorted(kinds[key]),
                'identity_sources': (['placement_scripts'] if uses[key] else []) + (['decoder_declarations'] if key in declarations else []),
                'pair_ids': sorted(pairs[key]), 'script_sites': sorted(sources[key]),
                'placements': [{'map': m, 'layout': layout, 'role': role, 'rows': count}
                               for (m, layout, role), count in sorted(uses[key].items())]}
               for key in sorted(uses.keys() | declarations.keys())]
    return classes, layouts, gaps


def _list_references(root):
    refs = defaultdict(list)
    base = root / 'lst/files'
    for path in sorted(base.rglob('*.lst')):
        source = path.relative_to(base).as_posix()
        folder = '/' + source.split('/', 1)[1].rsplit('/', 1)[0] if source.count('/') > 1 else '/'
        for no, entry in enumerate(path.read_text(encoding='latin-1').split(), 1):
            if entry.lower().endswith('.ngp'):
                member = _norm(posixpath.normpath(posixpath.join(folder, entry)))
                refs[member].append({'list': source, 'entry': no})
    return refs


def _folder_references(root, decoder_path):
    base = root / 'dat/files'
    decoder_path = decoder_path.parent.parent / 'dat/decode_dat.py'
    refs = defaultdict(list)
    if not decoder_path.is_file() or not base.is_dir():
        return refs
    decoder = _local_module(decoder_path)
    for path in sorted(base.rglob('contents.dat')):
        source = path.relative_to(base).as_posix()
        folder = '/' + source.split('/', 1)[1].rsplit('/', 1)[0] if source.count('/') > 1 else '/'
        externals = path.with_name('externalpaths.dat')
        lookup = decoder.parse(externals.name, externals.read_bytes())['paths'] if externals.is_file() else ()
        for no, (name, extension, ext_index, size, _, _) in enumerate(decoder.parse(path.name, path.read_bytes())['records']):
            if extension.casefold() != 'ngp':
                continue
            if name.startswith('!'):
                if not 0 <= ext_index < len(lookup):
                    continue
                member = '/' + lookup[ext_index] + name[1:] + '.ngp'
            else:
                member = posixpath.join(folder, name + '.ngp')
            refs[_norm(member)].append({'contents': source, 'record_index': no, 'declared_bytes': size or None})
    return refs


def _candidate_paths(member):
    archive, rel = member['source'], member['path'].split('/', 1)[-1]
    return (f'ngp/files/{EXTRACT_NAMES.get(archive, archive)}/{rel}', 'all/files/' + member['path'])


def _decode_member(root, member, by_path, cache, decoder):
    archive, path, digest = (member[k] for k in ('source', 'path', 'sha256'))
    rel = path.split('/', 1)[-1]
    namesake = PurePosixPath(rel).stem
    paths = _candidate_paths(member)
    extracted = next((r for r in paths if (root / r).is_file()), None)
    data, error = None, None
    if extracted:
        try:
            ptr_path = (root / extracted).with_suffix('.ptr')
            ptr_hash = _sha256_bytes(ptr_path) if ptr_path.is_file() else None
            key = digest, ptr_hash
            if key in cache:
                if _sha256_bytes(root / extracted) != digest:
                    raise ValueError('NGP does not match the archive index SHA-256')
                data = cache[key]
            else:
                data = _inspect_ngp(root / extracted, digest, decoder)
                cache[key] = data
        except (OSError, ValueError, IndexError, KeyError, OverflowError, struct.error) as exc:
            error = f'{type(exc).__name__}: {exc}'
    result = {'archive': archive, 'path': path, 'member': rel, 'name': namesake, 'sha256': digest,
              'bytes': int(member['bytes']), 'extracted_ngp': extracted,
              'status': 'decoded' if data else 'decode_error' if error else 'indexed_only',
              'aspects': {aspect: None for aspect in ASPECTS},
              'companions': {extension: by_path.get(path.removesuffix('.ngp') + extension, {}).get('sha256')
                             for extension in ('.ptr', '.vram')}}
    if data:
        result.update(data)
        result['ptr_inventory_match'] = result['ptr_extracted_sha256'] == result['companions']['.ptr'] if result['companions']['.ptr'] else None
    elif error:
        result['error'] = error
    return result


def _attach_evidence(root, assets, decoder_path):
    vram_path = root / 'vram/check_results.json'
    vram = _json(vram_path)['per_path'] if vram_path.is_file() else {}
    collision_path = root / 'ngp-collision/nonlevel.json'
    collision = _json(collision_path)['files'] if collision_path.is_file() else {}
    references = _list_references(root)
    folder_refs = _folder_references(root, decoder_path)
    check_path = decoder_path.with_name('check_results.json')
    checks = {(row['archive'], _norm(row['path'])): row for row in _json(check_path)['files']} if check_path.is_file() else {}
    manifest = root / 'ngp/files/manifest.tsv'
    with_manifest = {}
    if manifest.is_file():
        with manifest.open(encoding='utf-8-sig', newline='') as stream:
            with_manifest = {(row['archive'], _norm(row['path'])): row['sha256'] for row in csv.DictReader(stream, delimiter='\t')}
    # The compact indexes report metadata and references; bulk round-trip JSON contains payloads.
    for row in assets:
        archive, member = row['archive'], row['member']
        extracted_name = EXTRACT_NAMES.get(archive, archive) + '/' + member
        row['list_references'] = references.get(_norm(member), [])
        row['contents_references'] = folder_refs.get(_norm(member), [])
        row['indexes'] = {}
        key = EXTRACT_NAMES.get(archive, archive), _norm(member)
        if key in with_manifest:
            row['indexes']['ngp_manifest'] = {'source': 'ngp/files/manifest.tsv', 'sha256_matches': with_manifest[key] == row['sha256']}
        if key in checks:
            check = checks[key]
            row['indexes']['ngp_check'] = {'source': 'decode_ngp sibling check_results.json',
                                           'sha256_matches': check['sha256'] == row['sha256'],
                                           'decoder_accepted': check['t2'], 'unknown_bytes': check.get('unknown')}
        for key, rel in (('instance_fields', f'ngp-instances/{extracted_name}.instances.json'),
                         ('scene_records', f'ngp-records/{extracted_name}.records.json'),
                         ('scene_node_ids', f'ngp-items/node6/{extracted_name}.node6.json')):
            path = root / rel
            if path.is_file():
                index = _json(path)
                row['indexes'][key] = {'source': rel, 'sha256_matches': index.get('sha256') == row['sha256'],
                                       'fields': len(index['fields']) if isinstance(index.get('fields'), list) else None}
        check = vram.get(row['path'].removesuffix('.ngp') + '.vram')
        if check and check['sha256'] == row['companions']['.vram'] and not check.get('error'):
            row['indexes']['vram'] = {'source': 'vram/check_results.json', 'tier': check['tier'], 'segments': check['segments']}
        if row['path'] in collision:
            entry = collision[row['path']]
            row['indexes']['nonlevel_collision'] = {'source': 'ngp-collision/nonlevel.json',
                                                   'root_candidates': len(entry['roots']),
                                                   'object_indices': entry['objects'],
                                                   'mesh_checks': entry['meshes']}
    known = {_norm(row['member']) for row in assets}
    return ({name: sources for name, sources in sorted(references.items()) if name not in known},
            {name: sources for name, sources in sorted(folder_refs.items()) if name not in known})


class ModelAtlas:
    """An indexed corpus. Every row remains tied to its archive/member or TVM3 evidence."""

    def __init__(self, index, *, decode_root=None, index_path=None):
        if index.get('schema') != 1:
            raise ValueError('Unsupported model atlas schema')
        self.index = index
        self.decode_root, self.index_path = decode_root, index_path

    def search(self, *, model_id=None, name=None, asset=None, archive=None, map_id=None, object_index=None, sha256=None):
        """Filter member variants and placement classes; `asset` is an exact stem or path."""
        def matches(row_name, aliases):
            words = [row_name, *aliases]
            return name is None or any(_norm(name) in _norm(word) for word in words)

        rows = self.index['assets']
        class_matches = []
        selected_paths = set()
        for row in rows:
            asset_keys = {_norm(row[key]) for key in ('path', 'member', 'name')}
            asset_keys.add(PurePosixPath(row['member']).name.casefold())
            if (asset is None or _norm(asset) in asset_keys) and (sha256 is None or sha256.casefold() == row['sha256'].casefold()):
                if archive is None or _source_name(archive) == row['archive']:
                    selected_paths.add(row['path'])
        for row in self.index['model_classes']:
            if model_id is not None and model_id != row['model_id']:
                continue
            if sha256 is not None and not selected_paths.intersection(row['assets']):
                continue
            if not matches(str(row['model_id']), row['names'] + row['kinds']):
                continue
            if (asset is not None and not selected_paths.intersection(row['assets'])
                    and _norm(asset) not in [_norm(word) for word in row['names']]):
                continue
            if archive is not None and not (selected_paths.intersection(row['assets']) or
                    any(_source_name(site.split(':', 1)[0]) == _source_name(archive) for site in row['script_sites'])):
                continue
            if map_id is None or any(_norm(map_id) == r['map'] for r in row['placements']):
                class_matches.append(row)
        matched_class_paths = {path for row in class_matches for path in row['assets']}
        asset_matches = []
        for row in rows:
            if row['path'] not in selected_paths or (sha256 is not None and sha256.casefold() != row['sha256'].casefold()):
                continue
            if model_id is not None and model_id != row.get('container_object_id') and row['path'] not in matched_class_paths:
                continue
            if not matches(row['name'], [row['path'], *row['aliases']]) and row['path'] not in matched_class_paths:
                continue
            if map_id is not None and _norm(map_id) not in row['maps']:
                continue
            if object_index is not None:
                table = [obj for obj in row.get('object_table', ()) if obj['index'] == object_index]
                if not table:
                    continue
                row = {**row, 'object_table': table}
            asset_matches.append(row)
        return {'assets': asset_matches, 'model_classes': class_matches if object_index is None else []}


def _summarize(assets, classes, layouts):
    unique = {}
    for row in assets:
        if row['status'] == 'decoded':
            unique.setdefault(row['sha256'], row)
    audits = [row['indexes']['nonlevel_collision'] for row in assets if 'nonlevel_collision' in row['indexes']]
    return {'archive_members': len(assets), 'distinct_ngp_contents': len({r['sha256'] for r in assets}),
            'decoded_archive_members': sum(row['status'] == 'decoded' for row in assets),
            'decoded_distinct_ngp_contents': len(unique), 'placement_layouts': len(layouts),
            'placement_maps': len({row['map'] for row in layouts}),
            'tvm3_vehicle_rows': sum(r['placement_rows'] for r in layouts),
            'placement_classes': sum(bool(row['placements']) for row in classes), 'known_model_class_ids': len(classes),
            'class_status': dict(sorted(Counter(row['status'] for row in classes).items())),
            'aspects_unique_content': {key: sum(row['aspects'][key] for row in unique.values()) for key in ASPECTS},
            'verified_ptr_companions': sum(row.get('ptr_inventory_match') is True for row in assets),
            'vram_companions_with_audit': sum('vram' in row['indexes'] for row in assets),
            'nonlevel_collision_audit': {'members': len(audits), 'root_candidates': sum(r['root_candidates'] for r in audits),
                                         'mesh_records': sum(r['mesh_checks']['meshes'] for r in audits)}}


def load_model_atlas(decode_root=DEFAULT_DECODE_ROOT, decoder_path=DEFAULT_DECODER):
    root = Path(decode_root)
    members = _members(root)
    decoder_path = Path(decoder_path)
    decoder = _local_module(decoder_path)
    by_path = {row['path']: row for row in members}
    cache = {}
    assets = [_decode_member(root, row, by_path, cache, decoder) for row in members if row['ext'] == 'ngp']
    by_digest, by_name = defaultdict(list), defaultdict(list)
    for row in assets:
        by_digest[row['sha256']].append(row['path'])
        if row['member'].startswith('globals/db/vehicles/'):
            by_name[row['name'].casefold()].append(row['path'])
        map_member = re.fullmatch(r'levels/multi/(multi\d+)/(\1)\.ngp', row['member'], re.I)
        row['map_evidence'] = {map_member[1].casefold(): ['level_member']} if map_member else {}
    declarations_path = decoder_path.parent.parent / 'tvm3/placement.py'
    declarations, declared_pairs = _declared_classes(declarations_path)
    classes, layouts, gaps = _placement_classes(root, declarations, declared_pairs)
    maps_by_asset = defaultdict(set)
    for row in classes:
        row['assets'] = sorted({path for name in row['names'] for path in by_name[name.casefold()]})
        row['status'] = ('linked' if row['assets'] else 'identity_unresolved' if not row['names'] or
                         all(name.casefold().startswith('model ') for name in row['names']) else 'named_asset_unavailable')
        for path in row['assets']:
            maps_by_asset[path].update(use['map'] for use in row['placements'])
    unresolved_list_members, unresolved_contents_members = _attach_evidence(root, assets, decoder_path)
    for row in assets:
        row['aliases'] = [path for path in by_digest[row['sha256']] if path != row['path']]
        for map_id in sorted(maps_by_asset[row['path']]):
            row['map_evidence'].setdefault(map_id, []).append('vehicle_placements')
        for ref in row['list_references']:
            use = re.search(r'/levels/multi/(multi\d+)(?:shell)?/', ref['list'], re.I)
            if use and 'archive_list' not in row['map_evidence'].get(use[1].casefold(), ()):
                row['map_evidence'].setdefault(use[1].casefold(), []).append('archive_list')
        row['maps'] = sorted(row['map_evidence'])
    return ModelAtlas({'schema': 1, 'summary': _summarize(assets, classes, layouts), 'assets': assets,
                       'model_classes': classes, 'layouts': layouts,
                       'missing_placement_files': gaps, 'unresolved_list_members': unresolved_list_members,
                       'unresolved_contents_members': unresolved_contents_members,
                       'provenance': {'archive_census': 'all/sha256.tsv', 'decoder_sha256': _sha256_bytes(decoder_path),
                                      'placement_index': 'tvm3/placement/index.json' if layouts or gaps else None,
                                      'declared_classes': 'tvm3/placement.py:VEHICLES' if declarations else None,
                                      'deep_member_links_cli': 'python -m tools.game_control.model_links <member.ngp> -o <json>',
                                      'archives': [row for row in members if row['ext'] == 'psarc'],
                                      'builds': [row for row in members if row['path'].casefold().endswith(('eboot.bin', 'eboot.elf'))]}},
                      decode_root=root.resolve())


def _archive_evidence(archives, archive, supplemental):
    rows = [row for row in archives if _source_name(PurePosixPath(row['path']).name) == archive]
    origins = {row['source'] for row in rows}
    kind = ('recovered_backup' if 'recovered-dlc' in origins else 'mounted_archive_census' if 'mounted-archive' in origins
            else 'supplemental_census' if supplemental else 'baseline_census')
    return {'source_kind': kind,
            'archives': rows, 'runtime_mount_verified': False}


def _merged_asset(copies):
    # At equal coverage, preserve the first catalog's interpretation of the same bytes.
    row = deepcopy(next((r for r, _ in copies if r['status'] == 'decoded'), copies[0][0]))
    row['path'] = copies[0][0]['path']
    row['sha256'] = row['sha256'].casefold()
    row['sources'] = [source for _, source in copies]
    row['map_evidence'] = {}
    for member, _ in copies:
        for name, evidence in member.get('map_evidence', {}).items():
            labels = row['map_evidence'].setdefault(name, [])
            labels.extend(label for label in evidence if label not in labels)
    return row


def _merge_classes(indexes, assets):
    classes = defaultdict(list)
    for catalog_id, index in enumerate(indexes):
        for row in index['model_classes']:
            classes[row['model_id']].append((catalog_id, row))
    vehicles = defaultdict(list)
    for row in assets:
        if _norm(row['member']).startswith('globals/db/vehicles/'):
            vehicles[_norm(row['name'])].append(row)
    result = []
    for model_id, copies in sorted(classes.items()):
        row = deepcopy(copies[0][1])
        for key in ('names', 'kinds', 'pair_ids', 'script_sites', 'identity_sources'):
            row[key] = sorted({item for _, copy in copies for item in copy.get(key, ())})
        observations = defaultdict(dict)
        for catalog_id, copy in copies:
            for placement in copy['placements']:
                key = tuple(placement[k] for k in ('map', 'layout', 'role'))
                observations[key].setdefault(placement['rows'], []).append(catalog_id)
        row['placements'] = []
        row['placement_conflicts'] = []
        for (map_id, layout, role), counts in sorted(observations.items()):
            placement = {'map': map_id, 'layout': layout, 'role': role, 'rows': next(iter(counts))}
            row['placements'].append(placement)
            if len(counts) > 1:
                row['placement_conflicts'].append({**placement, 'variants': [
                    {'rows': count, 'catalog_ids': sources} for count, sources in counts.items()]})
        links = [asset for name in row['names'] for asset in vehicles[_norm(name)]]
        row['assets'] = sorted({asset['path'] for asset in links})
        row['asset_variants'] = [{'path': path, 'sha256': sha} for path, sha in sorted({(x['path'], x['sha256']) for x in links})]
        if row['assets']:
            row['status'] = 'linked'
        for asset in links:
            for placement in row['placements']:
                labels = asset['map_evidence'].setdefault(placement['map'], [])
                if 'vehicle_placements' not in labels:
                    labels.append('vehicle_placements')
        result.append(row)
    return result


def merge_model_atlases(baseline, *supplements):
    """Union local model evidence by archive path and NGP SHA-256.

    A matching path with different bytes remains a separate variant. Artifact
    provenance does not establish a runtime mount. For conflicting placement
    totals, the first catalog wins and alternate observations are kept.
    """
    if not supplements:
        return baseline
    atlases = (baseline, *supplements)
    indexes = [atlas.index for atlas in atlases]
    if any('catalogs' in index.get('provenance', {}) for index in indexes):
        raise ValueError('Use the original baseline and supplemental atlases when building a union')
    catalogs, member_groups, layout_groups = [], defaultdict(list), defaultdict(list)
    for catalog_id, (atlas, index) in enumerate(zip(atlases, indexes)):
        archives = index.get('provenance', {}).get('archives', [])
        location = {'decode_root': str(atlas.decode_root) if atlas.decode_root else None,
                    'index_path': str(atlas.index_path) if atlas.index_path else None}
        catalogs.append({'catalog_id': catalog_id, 'role': 'supplemental' if catalog_id else 'baseline',
                         **location, 'summary': deepcopy(index['summary']), 'provenance': deepcopy(index.get('provenance', {}))})
        for row in index['assets']:
            evidence = _archive_evidence(archives, row['archive'], bool(catalog_id))
            source = {'catalog_id': catalog_id, **location, **evidence, 'extracted_ngp': row.get('extracted_ngp'),
                      'companions': deepcopy(row.get('companions', {})), 'status': row['status'],
                      'indexes': deepcopy(row.get('indexes', {}))}
            member_groups[_norm(row['path']), row['sha256'].casefold()].append((row, source))
        for row in index['layouts']:
            layout_groups[row['map'], row['layout']].append((catalog_id, row))
    assets = [_merged_asset(copies) for _, copies in sorted(member_groups.items())]
    classes = _merge_classes(indexes, assets)
    layouts = [deepcopy(copies[0][1]) for _, copies in sorted(layout_groups.items())]
    conflicts = [{'map': map_id, 'layout': layout, 'variants': [
        {'catalog_id': catalog_id, 'placement_rows': row['placement_rows']} for catalog_id, row in copies]}
        for (map_id, layout), copies in sorted(layout_groups.items()) if len({r['placement_rows'] for _, r in copies}) > 1]
    aliases = defaultdict(set)
    for row in assets:
        aliases[row['sha256']].add(row['path'])
    for row in assets:
        row['aliases'] = sorted(aliases[row['sha256']] - {row['path']})
        row['maps'] = sorted(row['map_evidence'])
    summary = _summarize(assets, classes, layouts)
    summary['baseline'] = catalogs[0]['summary']
    summary['catalogs'] = [{'catalog_id': row['catalog_id'], 'role': row['role'],
                            'archive_members': row['summary']['archive_members']} for row in catalogs]
    known_members = {_norm(row['member']) for row in assets}
    combined = {'schema': 1, 'summary': summary, 'assets': assets, 'model_classes': classes, 'layouts': layouts,
                'layout_conflicts': conflicts, 'provenance': {'catalogs': catalogs, 'runtime_mount_verified': False},
                'missing_placement_files': sorted({p for index in indexes for p in index.get('missing_placement_files', ())})}
    combined['resolved_catalog_dependencies'] = {}
    for key in ('unresolved_list_members', 'unresolved_contents_members'):
        refs, resolved = defaultdict(list), defaultdict(list)
        for catalog_id, index in enumerate(indexes):
            for member, references in index.get(key, {}).items():
                table = resolved if _norm(member) in known_members else refs
                table[member].extend({'catalog_id': catalog_id, **ref} for ref in references)
        combined[key] = dict(refs)
        combined['resolved_catalog_dependencies'][key] = dict(resolved)
    return ModelAtlas(combined)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--decode-root', default=DEFAULT_DECODE_ROOT, type=Path)
    parser.add_argument('--decoder', default=DEFAULT_DECODER, type=Path)
    parser.add_argument('--index', type=Path, help='read an already generated local JSON atlas')
    parser.add_argument('--include-dlc', action='store_true', help=f'include locally recovered DLC at {DEFAULT_DLC_DECODE_ROOT}')
    parser.add_argument('--supplemental-decode-root', action='append', type=Path, default=[], help='add a separate local decode corpus (repeatable)')
    parser.add_argument('--supplemental-index', action='append', type=Path, default=[], help='add a separate local JSON model atlas (repeatable)')
    parser.add_argument('--output', type=Path, help='write the full asset metadata atlas locally')
    parser.add_argument('--summary', action='store_true')
    parser.add_argument('--id', type=lambda value: int(value, 16 if value.lower().startswith('0x') else 10),
                        help='TVM3 placement class ID or NGP header object ID (decimal or 0x hex)')
    parser.add_argument('--name', help='case-insensitive text search')
    parser.add_argument('--asset', help='exact file stem, member path, or archive path')
    parser.add_argument('--archive', help='filter by archive, e.g. data00 or disc')
    parser.add_argument('--map', help='filter known references by map ID, e.g. multi02')
    parser.add_argument('--object-index', type=int, help='one local object-table index, typically paired with --asset')
    parser.add_argument('--sha256', help='filter on the full NGP SHA-256')
    args = parser.parse_args(argv)
    if args.sha256 is not None and not re.fullmatch(r'[0-9A-Fa-f]{64}', args.sha256):
        parser.error('--sha256 requires a full 64-digit hexadecimal digest')
    try:
        atlas = ModelAtlas(_json(args.index), index_path=args.index.resolve()) if args.index else load_model_atlas(args.decode_root, args.decoder)
        roots = ([DEFAULT_DLC_DECODE_ROOT] if args.include_dlc else []) + args.supplemental_decode_root
        supplements = [load_model_atlas(root, args.decoder) for root in dict.fromkeys(path.resolve() for path in roots)]
        supplements.extend(ModelAtlas(_json(path), index_path=path) for path in dict.fromkeys(p.resolve() for p in args.supplemental_index))
        atlas = merge_model_atlases(atlas, *supplements)
        if args.output:
            args.output.write_text(json.dumps(atlas.index, sort_keys=True, indent=2) + '\n', encoding='utf-8', newline='\n')
        filters = {'model_id': args.id, 'name': args.name, 'asset': args.asset, 'archive': args.archive,
                   'map_id': args.map, 'object_index': args.object_index, 'sha256': args.sha256}
        result = atlas.index['summary'] if args.summary or not any(v is not None for v in filters.values()) else atlas.search(**filters)
        print(json.dumps(result, sort_keys=True, ensure_ascii=True, indent=2))
    except (OSError, ValueError, KeyError) as exc:
        print(f'Model atlas: {exc}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
