from copy import deepcopy
from dataclasses import replace
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from .flight import FlightObservation
from .flight_atlas import AtlasHoverCycle, PadAtlas, Site, first_proposal, load_atlas, read_terrain


ATLAS = dict(schema=1, map_id="fixture", units="ft", hull_radius_ft=24.06, radial_clearance_ft=25,
             sites=[dict(source="reviewed-pad", position_ft=[0, 0, 13], native_heading_deg=0,
                         ground_ft=0, ceiling_ft=85)])


def native_fixture():
    frames, ground = [], []
    for flip in range(23):
        craft = dict(vehicle_id=5, role=0, model_id=64, seat_id=7, ship_state_id=1,
                     position=[0, 0, 13], forward=[1, 0, 0], hull_health=120, hull_max_health=120,
                     recent_wheel_contact=False, wheel_contact=dict(fresh=0, total=3))
        pilot = dict(slot=1, pad_port=1, alive=True, state="present", mounted=True, pawn_id=17, vehicle=craft)
        frames.append(dict(schema=1, seq=flip + 1, flip=flip, kind="sample", game_ms=flip * 50,
                           round_live=bool(flip), round_phase=11 if flip else 1, match_mode=1, players=[pilot]))
        ground.append(dict(schema=1, run="fixture-run", round=1, map_id="fixture", flip=flip, slot=1,
                           pawn_id=17, vehicle_id=5, position_ft=[0, 0, 13], ground_ft=0, ascent_clear=True))
    return frames, ground


def jsonl(rows):
    return "".join(json.dumps(row) + "\n" for row in rows)


def fixture_atlas():
    return PadAtlas((Site("reviewed-pad", (0, 0, 13), 0, 0, 85),), 24.06)


class FlightAtlasTests(unittest.TestCase):
    def test_module_plans_a_single_descent_from_synthetic_local_files(self):
        frames, ground = native_fixture()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            atlas, observer, terrain = (root / name for name in ("atlas.json", "frames.jsonl", "terrain.jsonl"))
            atlas.write_text(json.dumps(ATLAS), encoding="utf-8")
            observer.write_text(jsonl(frames), encoding="utf-8")
            terrain.write_text(jsonl(ground), encoding="utf-8")
            result = subprocess.run([sys.executable, "-B", "-m", "tools.game_control.flight_atlas",
                                     str(observer), "--atlas", str(atlas), "--terrain", str(terrain),
                                     "--run", "fixture-run"], check=True, capture_output=True, text=True)
            proposal = json.loads(result.stdout)["proposal"]
            self.assertEqual((proposal["site"], proposal["pad_port"], proposal["flip"]), ("reviewed-pad", 1, 22))
            self.assertEqual(proposal["planned_line"], "0x0100 3 128 128 128 128")
            self.assertEqual(set(root.iterdir()), {atlas, observer, terrain})

    def test_missing_or_wrong_pose_breaks_the_continuous_hover_plan(self):
        frames, terrain = native_fixture()
        for change in (dict(position_ft=[.1, 0, 13]), dict(pawn_id=18), dict(ascent_clear=False)):
            rows = deepcopy(terrain)
            rows[11].update(change)
            result = first_proposal(frames, read_terrain(io.StringIO(jsonl(rows)), run="fixture-run", map_id="fixture"),
                                    atlas=fixture_atlas(), map_id="fixture", run="fixture-run")
            self.assertIsNone(result)
        # A new seat must not inherit the first craft's accumulated hover evidence.
        frames[11]["players"][0]["vehicle"]["seat_id"] = 8
        self.assertIsNone(first_proposal(frames, {row["flip"]: row for row in terrain},
                                        atlas=fixture_atlas(), map_id="fixture", run="fixture-run"))

    def test_atlas_loader_checks_containment_and_terrain_identity(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "atlas.json"
            for atlas in (ATLAS | {"radial_clearance_ft": 24.9}, ATLAS | {"schema": True},
                          ATLAS | {"sites": [ATLAS["sites"][0] | {"ceiling_ft": 60}]}):
                path.write_text(json.dumps(atlas), encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_atlas(path)
        _, [first, *_] = native_fixture()
        for rows in ([first, first], [first | {"map_id": "other"}], [first | {"run": "other"}]):
            with self.assertRaises(ValueError):
                read_terrain(io.StringIO(jsonl(rows)), run="fixture-run", map_id="fixture")

    def test_full_cycle_waits_for_contact_and_aborts_on_hull_or_column_loss(self):
        atlas = fixture_atlas()
        policy = AtlasHoverCycle(atlas)

        def observe(ms, z=13, fresh=0):
            return FlightObservation("run", 1, ms, ms / 1000, 1, 17, "aircraft_pilot", 5,
                                     (0, 0, z), 0, 1, z, "decoded_static_collision", ascent_clear=True,
                                     ground_contact=bool(fresh), wheel_counts=(fresh, 3), hull_health=(120, 120))

        def act(obs):
            self.assertIsNone(policy.inspect_contact(obs))
            return policy.step(replace(obs, landing_site=atlas.approved(obs)))

        for ms in range(1000, 2050, 50):
            self.assertIsNone(act(observe(ms)).command)
        self.assertEqual(act(observe(2050)).command.line(), "0x0100 3 128 128 128 128")
        active = observe(2400, 12.5, 1)
        self.assertIsNotNone(policy.inspect_contact(replace(active, hull_health=(119, 120))))
        self.assertIsNotNone(policy.inspect_contact(replace(active, chassis=(1, 0, 12.5))))
        self.assertIsNotNone(policy.inspect_contact(replace(active, wheel_counts=None)))
        self.assertIsNone(act(active).command)
        for ms in range(2450, 3451, 50):
            self.assertIsNone(act(observe(ms, 12.5, 3)).command)
        self.assertEqual(act(observe(3500, 12.5, 3)).command.buttons, ("R2",))
        self.assertEqual(act(observe(3850, 28)).phase, "complete")
        self.assertEqual(policy.proof, {"landing": (2450, 3450), "takeoff": (3450, 3850)})


if __name__ == "__main__":
    unittest.main()
