"""Check the public capability catalogue against the published port inventory."""

from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import FrozenInstanceError
from io import StringIO
import json
from pathlib import Path
import re
import unittest

from .capabilities import CAPABILITIES, EVENT_FIELDS, catalogue, coverage, get_capability, layout_cases, main


class CapabilityTests(unittest.TestCase):
    def test_every_scenario_has_a_unique_stable_id_and_evidence(self):
        ids = [task.id for task in CAPABILITIES]
        self.assertEqual(len(ids), len(set(ids)))
        pattern = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+$")
        for row in CAPABILITIES:
            with self.subTest(task=row.id):
                self.assertRegex(row.id, pattern)
                self.assertTrue(row.required_observables and row.game_path and row.postcondition)
                self.assertTrue(row.evidence and row.gaps)
                self.assertIn(row.proof, ("verified", "mapped", "unknown"))
                self.assertEqual(bool(row.actions), row.proof != "unknown")
                self.assertTrue(all(action.kind and action.control for action in row.actions))
                if row.api_execution_verified:
                    self.assertTrue(row.api_action_verified and row.api_observation_verified)

    def test_baseline_counts_match_contracts_and_preserve_unknown_stats(self):
        baseline = coverage()["tasks"]["baseline"]
        self.assertEqual(baseline["known_tasks"], baseline["native_verified"] + baseline["mapped_pending"])
        self.assertEqual(baseline["declared_tasks"], baseline["known_tasks"] + len(baseline["unknown_surfaces"]))
        self.assertIn("save.local_stats", baseline["unknown_surfaces"])
        self.assertNotIn("network.online_fan_server", baseline["unknown_surfaces"])

    def test_historical_evidence_does_not_grant_api_credit(self):
        row = get_capability("flight.takeoff")
        self.assertEqual(row.proof, "verified")
        self.assertFalse(row.api_observation_verified)
        self.assertFalse(row.api_action_verified)
        self.assertFalse(row.api_execution_verified)
        self.assertEqual(row.outcomes, ("flight",))
        self.assertEqual(get_capability("combat.kill").proof, "mapped")
        self.assertEqual(get_capability("flight.dogfight").proof, "mapped")

    def test_contract_uses_public_event_and_player_keys(self):
        from .proof import OUTCOMES
        self.assertEqual(EVENT_FIELDS, ("kind", "run", "round", "flip", "actor", "target", "payload"))
        self.assertEqual(set(OUTCOMES), {outcome for row in CAPABILITIES for outcome in row.outcomes})
        hit = get_capability("combat.health_loss")
        self.assertIn("players[].health", hit.required_observables)
        self.assertIn("events[]", hit.required_observables)

    def test_all_four_installed_training_names_are_present(self):
        for suffix, name in (
            ("ground_combat", "Ground Combat"), ("vehicle_combat", "Vehicle Combat"),
            ("warhawk_combat", "Warhawk Combat"), ("flight_practice", "Flight Practice"),
        ):
            with self.subTest(mission=name):
                row = get_capability(f"training.{suffix}.complete")
                self.assertIn(name, row.game_path)
                self.assertEqual(row.proof, "mapped")

    def test_layout_inventory_matches_the_exact_published_triples(self):
        status = Path(__file__).resolve().parents[2] / "docs" / "STATUS.md"
        modes = ("Death Match", "Team Death Match", "Capture The Flag", "Zones", "Hero", "Collection")
        expected = set()
        table = status.read_text(encoding="utf-8").split("## Installed layout inventory", 1)[1]
        for line in table.splitlines():
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            if len(cells) == 7 and re.fullmatch(r"[0-9, ]+", cells[1]):
                for mode, values in zip(modes, cells[1:], strict=True):
                    expected.update((cells[0], mode, int(value)) for value in values.split(","))

        cases = layout_cases()
        self.assertEqual(len(cases), 147)
        self.assertEqual(len({case["id"] for case in cases}), len(cases))
        self.assertEqual({(case["map"], case["mode"], case["layout_number"]) for case in cases}, expected)
        self.assertEqual(Counter(case["map"] for case in cases),
                         {"Eucadia": 33, "Island Outpost": 29, "The Badlands": 30,
                          "Destroyed Capitol": 29, "Archipelago": 26})

    def test_nonqualifying_rounds_do_not_credit_layout_matrix(self):
        cases = {case["id"]: case for case in layout_cases()}
        self.assertEqual(cases["island_outpost.team_deathmatch.1"]["qualifying_run"], 168)
        self.assertEqual(cases["island_outpost.deathmatch.4"]["proof"], "mapped")
        self.assertIn(220, cases["island_outpost.deathmatch.4"]["other_observed_runs"])
        dogfight = cases["island_outpost.team_deathmatch.10"]
        self.assertEqual(dogfight["qualifying_run"], 221)
        self.assertEqual(dogfight["proof"], "verified")
        self.assertEqual(coverage()["offline_layouts"]["qualifying_native_results"], 2)
        # A completed layout and two airborne pilots do not prove an air kill.
        self.assertEqual(get_capability("flight.dogfight").proof, "mapped")

    def test_serialization_returns_an_isolated_snapshot(self):
        raw = catalogue()
        payload = json.loads(json.dumps(raw))
        self.assertEqual(payload["schema_version"], 1)
        self.assertEqual(payload["target"]["title_id"], "BCES00008")
        self.assertEqual(payload["target"]["update"], "01.50")
        self.assertIsInstance(payload["capabilities"][0]["actions"][0], dict)
        raw["capabilities"][0]["id"] = "edited"
        self.assertEqual(catalogue()["capabilities"][0]["id"], "boot.title")
        with self.assertRaises(FrozenInstanceError):
            get_capability("boot.title").id = "edited"

    def test_cli_id_and_coverage_output(self):
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(main(["--id", "vehicle.drive_tank"]), 0)
        self.assertEqual(json.loads(output.getvalue())["outcomes"], ["drive"])
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(main(["--coverage"]), 0)
        self.assertEqual(json.loads(output.getvalue())["offline_layouts"]["installed_cases"], 147)

    def test_unknown_id_is_an_explicit_cli_error(self):
        with self.assertRaises(KeyError):
            get_capability("missing.id")
        with redirect_stderr(StringIO()) as output, self.assertRaises(SystemExit) as exc:
            main(["--id", "missing.id"])
        self.assertEqual(exc.exception.code, 2)
        self.assertIn("unknown capability ID", output.getvalue())


if __name__ == "__main__":
    unittest.main()
