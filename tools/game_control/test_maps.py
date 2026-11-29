import json
from pathlib import Path
import tempfile
import unittest

from tools.game_control.maps import MapAtlas, resolve_map


class MapAtlasTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.decode = self.root / "decode"
        self.atlas = MapAtlas(decode_root=self.decode, source_root=self.root, install_root=self.root / "install")

    def write(self, relative, text=""):
        path = self.decode / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def placement_fixture(self):
        layout = {
            "map": "multi02", "layout": "tdm1", "on_foot_spawn_byte": 1,
            "territories": [{"id": 3, "team": 0, "x": 0, "y": 0, "z": 0, "src": "base@1"}],
            "dependent_territories": [{"id": 4, "parent": 3, "x": 1, "y": 0, "z": 0, "src": "base@2"}],
            "spawn_points": [{"zone": 4, "x": 1, "y": 0, "z": 0, "src": "base@3"}],
            "vehicles": [
                {"kind": "aircraft", "asset": "warhawk", "paired_asset": "nemesis", "zone": 3,
                 "x": 0, "y": 0, "z": 30, "src": "base@4"},
                {"kind": "aircraft", "asset": "dropship", "zone": 99,
                 "x": 3, "y": 4, "z": 0, "src": "base@5"},
            ],
            "pickups": [{"name": "Example Pickup", "x": 0, "y": 0, "z": 0, "src": "base@6",
                         "min_capture_level": 2}],
        }
        self.write("tvm3/placement/multi02/tdm1.json", json.dumps(layout))
        self.write("tvm3/files/data00/levels/multi/multi02/tdm1.tvm3")
        self.write("tvm3/files/data00p/levels/multi/multi02/tdm1patch.tvm3")
        self.write("lst/files/data00p/levels/multi/multi02shell/multi02shell.lst", "mark1shell.tvm3\ndm2shell.tvm3\n")
        return layout

    def test_shipped_catalogue_and_known_aliases(self):
        self.assertEqual(len(self.atlas.maps()), 8)
        for alias in ("ISLANDOUTPOST", "island_outpost", "multi02", 6):
            self.assertEqual(resolve_map(alias).map_id, "multi02")
        self.assertEqual(resolve_map("OMEGA").map_id, "multi06")
        self.assertEqual(resolve_map("13").name, "Vaporfield Glacier")
        self.assertEqual(resolve_map("Operation: Fallen Star").map_id, "multi09")
        for unknown in ("multi04", "training-fiction", -6):
            with self.assertRaisesRegex(ValueError, "unknown Warhawk map"):
                resolve_map(unknown)

    def test_base_archive_patch_and_geometry_are_independent(self):
        self.write("ngp/files/disc/levels/multi/multi01/multi01.ngp")
        collision = self.write("ngp/nav/multi01_tris.npy")
        install = self.root / "install"
        install.mkdir()
        patch = install / "booster01p.psarc"
        patch.touch()
        records = {info.map_id: info for info in self.atlas.maps()}
        self.assertEqual(records["multi01"].content, "geometry_decoded")
        self.assertEqual(records["multi01"].collision_file, str(collision))
        self.assertIsNone(records["multi01"].navigation_file)
        self.assertEqual(records["multi06"].content, "missing_archive")
        self.assertEqual(records["multi06"].patch_archive_path, str(patch))
        self.assertIsNone(records["multi06"].archive_path)

    def test_recovered_provenance_is_separate_from_native_archive(self):
        recovery = self.root / "recovery"
        backup = self.root / "backup"
        install = self.root / "install"
        (backup / "USRDIR").mkdir(parents=True)
        archive = backup / "USRDIR/booster01.psarc"
        archive.write_bytes(b"ordinary archive sample")
        manifest = self.root / "work/team/resume-20261129/content-provenance/dlc-backup-metadata.json"
        manifest.parent.mkdir(parents=True)
        manifest.write_text(json.dumps({"backup": str(backup), "archives": {
            "booster01": {"bytes": archive.stat().st_size}, "booster02": {"bytes": 32},
        }}), encoding="utf-8")
        (backup / "USRDIR/booster02.psarc").touch()
        atlas = MapAtlas(decode_root=self.decode, source_root=self.root, install_root=install,
                         recovery_root=recovery)
        omega = atlas.map_info("Omega")
        self.assertEqual(omega.content, "backup_archive_present")
        self.assertEqual(omega.backup_archive_path, str(archive))
        self.assertEqual(omega.native_mount_status, "archive_absent")
        self.assertIsNone(omega.archive_path)
        self.assertIsNone(atlas.map_info("Vaporfield Glacier").backup_archive_path,
                          "receipt byte counts must agree with the recovered archive")
        self.assertIsNone(atlas.map_info("Tau Crater").backup_archive_path)

        geometry = recovery / "dlc-source/multi06/multi06.ngp"
        geometry.parent.mkdir(parents=True)
        geometry.touch()
        info = atlas.map_info("multi06")
        self.assertEqual(info.geometry_files, {"ngp": str(geometry)})
        self.assertEqual(info.native_mount_status, "archive_absent")
        install.mkdir()
        native = install / "booster01.psarc"
        native.touch()
        info = atlas.map_info("multi06")
        self.assertEqual(info.archive_path, str(native))
        self.assertEqual(info.native_mount_status, "unverified")
        self.assertEqual(info.backup_archive_path, str(archive))

    def test_recovered_layouts_combine_source_layers_and_use_complete_export(self):
        recovery = self.root / "recovery"
        self.write("tvm3/files/booster01p/levels/multi/multi06/tdm1patch.tvm3")
        folders = recovery / "dlc-tables"
        script = folders / "tvm3/files/booster01/levels/multi/multi06/tdm1.tvm3"
        script.parent.mkdir(parents=True)
        script.touch()
        layouts = folders / "tvm3/placement"
        omega = layouts / "multi06/tdm1.json"
        omega.parent.mkdir(parents=True)
        omega.write_text(json.dumps({"map": "multi06", "layout": "tdm1"}), encoding="utf-8")
        options = {"decode_root": self.decode, "source_root": self.root, "recovery_root": recovery}
        atlas = MapAtlas(**options)
        self.assertEqual(atlas.layout("Omega Factory", "tdm1").info.status, "placement_missing")
        (layouts / "index.json").write_text(json.dumps([{"map": "multi06", "layout": "tdm1",
            "territories": 0, "spawn_points": 0, "vehicles": 0, "pickups": 0, "aircraft": 0}]), encoding="utf-8")
        atlas = MapAtlas(**options)
        place = atlas.layout("Omega Factory", "tdm1")
        self.assertEqual(place.info.scripts, ("booster01:/levels/multi/multi06/tdm1.tvm3",))
        self.assertEqual(place.info.patches, ("booster01p:/levels/multi/multi06/tdm1patch.tvm3",))
        self.assertEqual(place.placements, ())
        self.assertEqual(atlas.audit()["errors"], ())

    def test_layouts_keep_hero_alias_and_missing_placement_explicit(self):
        self.placement_fixture()
        self.write("tvm3/files/data00p/levels/multi/multi02/train3.tvm3")
        layouts = {info.layout_id: info for info in self.atlas.layouts("Island Outpost")}
        self.assertEqual(layouts["tdm1"].status, "decoded")
        self.assertIn("data00p:/levels/multi/multi02/tdm1patch.tvm3", layouts["tdm1"].patches)
        self.assertEqual(layouts["mark1"].mode, "Hero")
        self.assertEqual(layouts["mark1"].script_id, "tdm1")
        self.assertEqual(self.atlas.layout("multi02", "hero1").info.layout_id, "mark1")
        self.assertEqual(layouts["dm2"].status, "manifest_only")
        self.assertIsNone(self.atlas.near("multi02", "dm2", (0, 0, 0)))
        self.assertEqual(layouts["train3"].status, "script_only")
        self.assertIsNone(self.atlas.layout("multi02", "train3").placements)

    def test_near_and_find_use_spatial_distance_and_script_roles(self):
        self.placement_fixture()
        near = self.atlas.near("6", "tdm1", (0, 0, 0), kind="aircraft", role="vehicle")
        self.assertEqual([hit.distance_ft for hit in near], [5, 30])
        self.assertIsNone(near[0].placement.team)
        self.assertEqual(near[1].placement.team, "blue")
        self.assertEqual(len(self.atlas.near("multi02", "tdm1", (0, 0, 0), radius_ft=5, kind="aircraft")), 1)
        self.assertEqual(self.atlas.find("multi02", "tdm1", "Nemesis")[0].id, "vehicle:1")
        self.assertEqual(self.atlas.find("multi02", "tdm1", "vehicle:1")[0].source, "base@4")
        self.assertEqual(self.atlas.find("multi02", "tdm1", "spawn:1")[0].team, "blue")
        pickup = self.atlas.find("multi02", "tdm1", "example pickup")[0]
        self.assertEqual(pickup.attributes["min_capture_level"], 2)
        self.assertEqual(self.atlas.find("multi02", "tdm1", "unknown object"), ())
        with self.assertRaisesRegex(ValueError, "three finite"):
            self.atlas.near("multi02", "tdm1", (1, 2, float("nan")))

    def test_audit_counts_unique_documents_and_reports_bad_index(self):
        self.placement_fixture()
        entry = {"map": "multi02", "layout": "tdm1", "territories": 1, "spawn_points": 1, "vehicles": 2,
                 "pickups": 1, "aircraft": 2}
        summary = self.write("tvm3/placement/index.json", json.dumps([entry]))
        audit = self.atlas.audit()
        self.assertEqual(audit["placement_documents"], 1)
        self.assertEqual(audit["known_layouts"], 3)
        self.assertEqual(audit["errors"], ())
        layouts = audit["maps"][1]["layouts"]
        hero = next(record for record in layouts if record["info"].layout_id == "mark1")
        self.assertEqual(hero["counts"]["vehicle_kinds"], {"aircraft": 2})
        entry["aircraft"] = 3
        summary.write_text(json.dumps([entry, dict(entry, layout="tdm99")]), encoding="utf-8")
        errors = self.atlas.audit()["errors"]
        self.assertTrue(any("aircraft" in error for error in errors))
        self.assertTrue(any("tdm99" in error for error in errors))


if __name__ == "__main__":
    unittest.main()
