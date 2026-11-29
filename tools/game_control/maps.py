"""Warhawk map and layout inventory backed by optional private local decodes."""

from collections import Counter
from dataclasses import dataclass
from functools import cached_property
from importlib.util import module_from_spec, spec_from_file_location
import json
import math
from pathlib import Path
import re
import sys


DEFAULT_DECODE_ROOT = Path("D:/tmp/wh-decode")
DEFAULT_NAVIGATION_ROOT = Path("D:/tmp/wh-map-atlas-20261129/nav")
DEFAULT_RECOVERY_ROOT = DEFAULT_NAVIGATION_ROOT.parent
ARCHIVES = ("data00", "data00p", "booster01", "booster01p", "booster02", "booster02p", "booster03", "booster03p")
MODES = {"dm": "Deathmatch", "tdm": "Team Deathmatch", "ctf": "Capture the Flag",
         "terr": "Zones", "coll": "Collection", "mark": "Hero", "train": "Training"}
LAYOUT_ID = re.compile(r"(tdm|dm|ctf|terr|coll|mark|train)([1-9]\d*)\Z")
TVM3_NAME = re.compile(r"((?:tdm|dm|ctf|terr|coll|mark|train)[1-9]\d*)(shell|patch)?\.tvm3\Z")


@dataclass(frozen=True)
class MapDefinition:
    map_id: str
    name: str
    slug: str
    engine_id: int
    archive: str
    expansion: str | None = None
    aliases: tuple[str, ...] = ()


# NetWH::GetMapFolderById (0x000702C8) and the shipped world/archive inventory.
MAPS = (
    MapDefinition("multi01", "Eucadia", "eucadia", 4, "data00"),
    MapDefinition("multi02", "Island Outpost", "island-outpost", 6, "data00"),
    MapDefinition("multi03", "The Badlands", "badlands", 8, "data00"),
    MapDefinition("multi05", "Destroyed Capitol", "destroyed-capitol", 11, "data00", aliases=("capitol",)),
    MapDefinition("multi07", "Archipelago", "archipelago", 12, "data00"),
    MapDefinition("multi06", "Omega Factory", "omega-factory", 10, "booster01", "Operation: Omega Dawn", ("omega", "omega dawn")),
    MapDefinition("multi08", "Vaporfield Glacier", "vaporfield-glacier", 13, "booster02", "Operation: Broken Mirror", ("vaporfield", "broken mirror")),
    MapDefinition("multi09", "Tau Crater", "tau-crater", 14, "booster03", "Operation: Fallen Star", ("tau", "fallen star")),
)


def _key(text):
    return re.sub(r"[^a-z0-9]", "", str(text).casefold())


def resolve_map(value: str | int | MapDefinition) -> MapDefinition:
    """Resolve a level folder, display name, slug or numeric engine map ID."""
    if isinstance(value, MapDefinition):
        value = value.map_id
    if any(part in str(value) for part in ("/", "\\", "..")):
        raise ValueError(f"unknown Warhawk map: {value!r}")
    key = _key(value)
    for definition in MAPS:
        labels = (definition.map_id, definition.name, definition.slug,
                  definition.expansion or "", *definition.aliases)
        if str(value).strip() == str(definition.engine_id) or (key and key in map(_key, labels)):
            return definition
    raise ValueError(f"unknown Warhawk map: {value!r}")


@dataclass(frozen=True)
class MapInfo:
    definition: MapDefinition
    content: str
    archive_path: str | None
    geometry_files: dict[str, str]
    navigation_file: str | None
    collision_file: str | None
    navigation_cell_ft: float | None
    patch_archive_path: str | None
    backup_archive_path: str | None
    native_mount_status: str

    @property
    def map_id(self):
        return self.definition.map_id

    @property
    def name(self):
        return self.definition.name


@dataclass(frozen=True)
class LayoutInfo:
    map_id: str
    layout_id: str
    mode: str
    name: str | None
    script_id: str
    status: str
    placement_file: str | None
    scripts: tuple[str, ...]
    patches: tuple[str, ...]
    shells: tuple[str, ...]
    manifests: tuple[str, ...]
    minimap: str | None


@dataclass(frozen=True)
class Placement:
    id: str
    role: str
    kind: str
    name: str
    position: tuple[float, float, float]
    source: str
    team: str | None
    zone: int | None
    attributes: dict


@dataclass(frozen=True)
class Layout:
    info: LayoutInfo
    placements: tuple[Placement, ...] | None
    on_foot_spawn_byte: int | None = None


@dataclass(frozen=True)
class PlacementHit:
    placement: Placement
    distance_ft: float


@dataclass(frozen=True)
class _ShellRegistration:
    script_id: str
    name_key: int
    minimap: str | None


def _layout_order(layout_id):
    mode, number = LAYOUT_ID.fullmatch(layout_id).groups()
    return mode, int(number)


def _position(values):
    point = tuple(float(value) for value in values)
    if len(point) != 3 or not all(math.isfinite(value) for value in point):
        raise ValueError("world position must contain three finite coordinates")
    return point


def _load_decoder(path):
    if not path.is_file():
        return None
    name = f"_warhawk_atlas_{path.stem}"
    spec = spec_from_file_location(name, path)
    module = module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module.parse


def _shell_registration(path, parse):
    if parse is None:
        return None
    script = parse(path.read_bytes())
    for row in script["code"]:
        if row[0] == "call_native" and row[1] in (1726, 1738):
            values = [script["constants"][value][1] if kind == "const" else None for kind, value in row[2]]
            if len(values) >= 5 and isinstance(values[1], str) and LAYOUT_ID.fullmatch(values[1]):
                return _ShellRegistration(values[1], values[2], values[4] if row[1] == 1726 else None)
    return None


def _navigation_cell(path):
    if path is None:
        return None
    try:
        import numpy
    except ImportError:
        return None
    with numpy.load(path, allow_pickle=False) as grid:
        if "meta" not in grid.files:
            return None
        size = float(json.loads(grid["meta"].item())["cell"])
    if not math.isfinite(size) or size <= 0:
        raise ValueError(f"invalid navigation cell size in {path}")
    return size


class MapAtlas:
    """Read-only inventory, layout and spatial queries over a local decode tree.

    Coordinates are feet, z up. Placement points represent script poses. A zone
    team is the scripted zone team. Vehicle pairs and conditional pickups stay in
    the placement attributes for callers that need to distinguish them at runtime.
    """

    def __init__(self, *, decode_root=DEFAULT_DECODE_ROOT, navigation_root=None,
                 source_root=None, install_root=None, recovery_root=None, backup_root=None):
        self.decode_root = Path(decode_root)
        self.recovery_root = (Path(recovery_root) if recovery_root is not None else
                              DEFAULT_RECOVERY_ROOT if self.decode_root == DEFAULT_DECODE_ROOT else None)
        self.backup_root = Path(backup_root) if backup_root is not None else None
        tables = self.recovery_root / "dlc-tables" if self.recovery_root is not None else None
        self.table_roots = (self.decode_root, tables) if tables is not None else (self.decode_root,)
        recovered_placements = tables / "tvm3" / "placement" if tables is not None else None
        self.placement_root = (recovered_placements if recovered_placements is not None and
                               (recovered_placements / "index.json").is_file() else
                               self.decode_root / "tvm3" / "placement")
        self.source_root = Path(source_root) if source_root is not None else Path(__file__).resolve().parents[2]
        self.install_root = Path(install_root) if install_root is not None else self.source_root / (
            "work/port-0150/vfs/dev_hdd0/game/BCES00008/USRDIR")
        self._layout_cache = {}
        cache_nav = self.decode_root / "ngp" / "nav"
        if navigation_root is not None:
            self.navigation_roots = (Path(navigation_root),)
        elif self.recovery_root is not None:
            self.navigation_roots = (self.recovery_root / "nav", cache_nav)
        else:
            self.navigation_roots = (cache_nav,)

    def _nav_file(self, map_id, suffix):
        return next((str(path) for root in self.navigation_roots
                     if (path := root / f"{map_id}_{suffix}").is_file()), None)

    @cached_property
    def _backup_inventory(self):
        receipt = self.source_root / ("work/team/resume-20261129/content-provenance/dlc-backup-metadata.json")
        if receipt.is_file():
            return json.loads(receipt.read_text(encoding="utf-8"))
        return {}

    def _backup_archive(self, definition):
        if definition.expansion is None:
            return None
        filename = f"{definition.archive}.psarc"
        if self.backup_root is not None:
            path = self.backup_root / filename
            return str(path) if path.is_file() else None
        inventory = self._backup_inventory
        record = inventory.get("archives", {}).get(definition.archive)
        if record is None:
            return None
        path = Path(inventory["backup"]) / "USRDIR" / filename
        return str(path) if path.is_file() and path.stat().st_size == record["bytes"] else None

    def _map_info(self, definition):
        directory = definition.map_id
        obj_dir = self.decode_root / "ngp" / "files"
        geometry = {}
        layers = ("disc", "data00", "0150", *ARCHIVES[1:])
        for layer in layers:
            for ext in ("ngp", "ptr", "vram"):
                path = obj_dir / layer / "levels" / "multi" / directory / f"{directory}.{ext}"
                if path.is_file():
                    geometry[ext] = str(path)
        if self.recovery_root is not None and definition.expansion is not None:
            for ext in ("ngp", "ptr", "vram"):
                path = self.recovery_root / "dlc-source" / directory / f"{directory}.{ext}"
                if ext not in geometry and path.is_file():
                    geometry[ext] = str(path)
        archive = self.install_root / f"{definition.archive}.psarc"
        archive_path = str(archive) if archive.is_file() else None
        patch = self.install_root / f"{definition.archive}p.psarc"
        patch_path = str(patch) if patch.is_file() else None
        backup = self._backup_archive(definition)
        local_nav = self._nav_file(directory, "nav.npz")
        collision = self._nav_file(directory, "tris.npy")
        if "ngp" in geometry:
            content = "geometry_decoded"
        elif archive_path:
            content = "archive_present"
        else:
            content = "backup_archive_present" if backup else "missing_archive"
        return MapInfo(definition, content, archive_path, geometry, local_nav, collision,
                       _navigation_cell(local_nav), patch_path, backup,
                       "unverified" if archive_path else "archive_absent")

    def maps(self) -> tuple[MapInfo, ...]:
        """List the eight shipped maps with separate file and archive evidence."""
        return tuple(self._map_info(definition) for definition in MAPS)

    def map_info(self, map_value) -> MapInfo:
        return self._map_info(resolve_map(map_value))

    @cached_property
    def _localized_titles(self):
        parse = _load_decoder(self.source_root / "work/re/data-pass/loc/decode_loc.py")
        titles = {}
        if parse is None:
            return titles
        for archive in ARCHIVES:
            root = self.decode_root / "loc" / "files" / archive / "globals/rt/localization"
            for layer in ("", "patch", "patch2", "patch3", "patch4"):
                path = root / layer / "us-english.loc"
                if path.is_file():
                    groups = parse(path.read_bytes())
                    titles.update((entry.key, entry.text) for group in groups if group.name == "levels"
                                  for entry in group.entries)
        return titles

    @cached_property
    def _tvm3_parser(self):
        return _load_decoder(self.source_root / "work/re/data-pass/tvm3/decode_tvm3.py")

    def _read_catalogue(self, map_id):
        catalogue = {}
        for archive in ARCHIVES:
            for root in self.table_roots:
                self._read_archive_catalogue(catalogue, root, archive, map_id)
        for path in sorted((self.placement_root / map_id).glob("*.json")):
            if LAYOUT_ID.fullmatch(path.stem):
                catalogue.setdefault(path.stem, {})["placement"] = str(path)
        return catalogue

    @staticmethod
    def _read_archive_catalogue(catalogue, root, archive, map_id):
        script_root = root / "tvm3" / "files" / archive / "levels" / "multi"
        manifest = (root / "lst" / "files" / archive / "levels" / "multi" /
                    f"{map_id}shell" / f"{map_id}shell.lst")
        for folder in (map_id, f"{map_id}shell"):
            for path in sorted((script_root / folder).glob("*.tvm3")):
                match = TVM3_NAME.fullmatch(path.name)
                if match is None:
                    continue
                layout_id, variant = match.groups()
                row = catalogue.setdefault(layout_id, {})
                member = f"{archive}:/levels/multi/{folder}/{path.name}"
                row.setdefault(variant or "base", []).append(member)
                if variant == "shell":
                    row["shell_path"] = path
        if manifest.is_file():
            for member in manifest.read_text(encoding="ascii").splitlines():
                match = TVM3_NAME.fullmatch(member.strip())
                if match and match[2] == "shell":
                    row = catalogue.setdefault(match[1], {})
                    row.setdefault("manifest", []).append(str(manifest))

    def layouts(self, map_value) -> tuple[LayoutInfo, ...]:
        """Return decoded and referenced layouts, including Hero and Training."""
        map_id = resolve_map(map_value).map_id
        if map_id not in self._layout_cache:
            self._layout_cache[map_id] = self._map_layouts(map_id)
        return self._layout_cache[map_id]

    def _map_layouts(self, map_id):
        catalogue = self._read_catalogue(map_id)
        layouts = []
        for layout_id in sorted(catalogue, key=_layout_order):
            row = catalogue[layout_id]
            mode, number = _layout_order(layout_id)
            registration = _shell_registration(row["shell_path"], self._tvm3_parser) if "shell_path" in row else None
            script_id = registration.script_id if registration else f"tdm{number}" if mode == "mark" else layout_id
            script = catalogue.get(script_id, {})
            placement = script.get("placement")
            if placement:
                status = "decoded"
            elif script.get("base"):
                status = "script_only" if mode == "train" else "placement_missing"
            elif script.get("patch"):
                status = "patch_only"
            else:
                status = "shell_only" if row.get("shell") else "manifest_only"
            layouts.append(LayoutInfo(map_id, layout_id, MODES[mode],
                                      self._localized_titles.get(registration.name_key) if registration else None,
                                      script_id, status, placement, tuple(script.get("base", ())),
                                      tuple(script.get("patch", ())), tuple(row.get("shell", ())),
                                      tuple(row.get("manifest", ())), registration.minimap if registration else None))
        return tuple(layouts)

    def layout(self, map_value, layout_value: str) -> Layout:
        """Resolve a script ID or unambiguous localized name on a map."""
        key = _key(layout_value)
        if re.fullmatch(r"hero[1-9]\d*", key):
            key = "mark" + key[4:]
        layouts = self.layouts(map_value)
        info = next((value for value in layouts if value.layout_id == key), None)
        if info is None:
            same_name = [value for value in layouts if key and _key(value.name or "") == key]
            if len(same_name) != 1:
                detail = ", ".join(value.layout_id for value in same_name)
                if detail:
                    raise ValueError(f"ambiguous layout {layout_value!r}: {detail}")
                raise ValueError(f"unknown layout {layout_value!r} for {resolve_map(map_value).name}")
            info = same_name[0]
        if info.placement_file is None:
            return Layout(info, None)
        raw = _load_placement(info.placement_file, info.map_id, info.script_id)
        return Layout(info, _placements(raw), raw.get("on_foot_spawn_byte"))

    def near(self, map_value, layout_value, xyz, *, radius_ft=None, limit=10,
             role=None, kind=None, team=None) -> tuple[PlacementHit, ...] | None:
        """Find script points by Euclidean distance, including vertical separation."""
        center = _position(xyz)
        if type(limit) is not int or limit < 1:
            raise ValueError("limit must be a positive integer")
        if radius_ft is not None and (not math.isfinite(radius_ft) or radius_ft < 0):
            raise ValueError("radius_ft must be finite and nonnegative")
        points = self.layout(map_value, layout_value).placements
        if points is None:
            return None
        hits = []
        for point in points:
            if any(wanted is not None and _key(wanted) != _key(actual)
                   for wanted, actual in ((role, point.role), (kind, point.kind), (team, point.team or ""))):
                continue
            distance = math.dist(center, point.position)
            if radius_ft is None or distance <= radius_ft:
                hits.append(PlacementHit(point, distance))
        return tuple(sorted(hits, key=lambda hit: (hit.distance_ft, hit.placement.id))[:limit])

    def find(self, map_value, layout_value, name) -> tuple[Placement, ...] | None:
        """Look up named/typed objects, script markers or paired vehicle assets."""
        key = _key(name)
        if not key:
            raise ValueError("placement name must not be empty")
        points = self.layout(map_value, layout_value).placements
        if points is None:
            return None
        exact_ids = tuple(point for point in points if key == _key(point.id))
        if exact_ids:
            return exact_ids
        return tuple(point for point in points if any(key in _key(label) for label in (
            point.id, point.role, point.kind, point.name, point.source,
            point.attributes.get("paired_asset") or "")))

    def audit(self) -> dict:
        """Compare each discovered placement document once against the local index."""
        index_file = self.placement_root / "index.json"
        indexed = {}
        has_index = index_file.is_file()
        if has_index:
            for row in json.loads(index_file.read_text(encoding="utf-8")):
                key = (row["map"], row["layout"])
                if key in indexed:
                    raise ValueError(f"duplicate placement index entry: {key}")
                indexed[key] = row
        consumed = set()
        errors = []
        rows = []
        details = {}
        for info in self.maps():
            layouts = self.layouts(info.map_id)
            for layout in layouts:
                key = (layout.map_id, layout.script_id)
                if layout.placement_file is None or key in consumed:
                    continue
                consumed.add(key)
                try:
                    raw = _load_placement(layout.placement_file, *key)
                    placements = _placements(raw)
                    details[key] = _count_placements(placements)
                    details[key]["source_rows"] = {field: len(values) for field, values in raw.items()
                                                  if isinstance(values, list) and field != "sources"}
                    if has_index and key not in indexed:
                        errors.append(f"unindexed placement document: {key}")
                    if key in indexed:
                        for field in ("territories", "spawn_points", "vehicles", "pickups", "aircraft"):
                            count = (sum(point.kind == "aircraft" and point.role == "vehicle" for point in placements)
                                     if field == "aircraft" else len(raw.get(field, [])))
                            if indexed[key].get(field) != count:
                                errors.append(f"index count mismatch: {key} {field}")
                except (OSError, ValueError, KeyError, TypeError) as error:
                    errors.append(f"{key}: {error}")
            breakdown = Counter(layout.status for layout in layouts)
            base_entries = [layout for layout in layouts if
                            any(source.startswith(("data00:", "data00p:")) for source in layout.scripts) and
                            any(source.startswith(("data00:", "data00p:")) for source in layout.shells)]
            rows.append({"map": info, "known_layouts": len(layouts), "statuses": dict(sorted(breakdown.items())),
                         "base_script_and_shell_entries": len(base_entries),
                         "base_placement_documents": len({layout.script_id for layout in base_entries
                                                          if layout.placement_file is not None}),
                         "layouts": tuple({"info": layout, "counts": details.get((layout.map_id, layout.script_id))}
                                          for layout in layouts)})
        if has_index:
            for key in sorted(set(indexed) - consumed):
                errors.append(f"indexed placement document is missing: {key}")
        map_infos = [row["map"] for row in rows]
        return {"maps": tuple(rows), "known_layouts": sum(row["known_layouts"] for row in rows),
                "world_sources": sum(bool(info.geometry_files.get("ngp") or info.archive_path or
                                          info.backup_archive_path) for info in map_infos),
                "native_archive_maps": sum(info.archive_path is not None for info in map_infos),
                "backup_archive_maps": sum(info.backup_archive_path is not None for info in map_infos),
                "collision_maps": sum(info.collision_file is not None for info in map_infos),
                "navigation_maps": sum(info.navigation_file is not None for info in map_infos),
                "base_script_and_shell_entries": sum(row["base_script_and_shell_entries"] for row in rows),
                "base_placement_documents": sum(row["base_placement_documents"] for row in rows),
                "placement_documents": len(details), "placement_index_entries": len(indexed),
                "placement_index": str(index_file) if has_index else None, "errors": tuple(errors)}


def _load_placement(file, map_id, layout_id):
    raw = json.loads(Path(file).read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or (raw.get("map"), raw.get("layout")) != (map_id, layout_id):
        raise ValueError(f"placement document identity differs from {map_id}/{layout_id}: {file}")
    return raw


def _placements(raw):
    roles = {"territories": "territory", "dependent_territories": "dependent_territory", "spawn_points": "spawn",
             "vehicles": "vehicle", "pickups": "pickup", "objectives": "objective", "collection": "collection"}
    teams = {0: "blue", 1: "red", 3: "neutral"}
    zone_team = {item["id"]: teams.get(item.get("team")) for item in raw.get("territories", [])}
    for item in raw.get("dependent_territories", []):
        zone_team.setdefault(item["id"], zone_team.get(item.get("parent")))
    points = []
    for field, role in roles.items():
        for i, item in enumerate(raw.get(field, []), 1):
            zone = item.get("zone", item.get("id") if role in {"territory", "dependent_territory"} else None)
            team = teams.get(item.get("team"), zone_team.get(zone))
            kind = item.get("kind", item.get("op", role))
            name = item.get("name") or item.get("asset") or f"{role.replace('_', ' ')} {item.get('id', i)}"
            point = _position(item[axis] for axis in ("x", "y", "z"))
            points.append(Placement(f"{role}:{i}", role, kind, name, point, item["src"], team, zone, item))
    return tuple(points)


def _count_placements(placements):
    role_teams = {}
    for placement in placements:
        role_teams.setdefault(placement.role, Counter())[placement.team or "unknown"] += 1
    return {"total": len(placements), "by_role": dict(sorted(Counter(p.role for p in placements).items())),
            "vehicle_kinds": dict(sorted(Counter(p.kind for p in placements if p.role == "vehicle").items())),
            "by_team": dict(sorted(Counter(p.team or "unknown" for p in placements).items())),
            "by_role_and_team": {role: dict(sorted(team.items())) for role, team in sorted(role_teams.items())}}
