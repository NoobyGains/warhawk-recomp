import unittest

from tools.game_control.experiments import compare


class ExperimentTests(unittest.TestCase):
    def test_archive_wins_when_it_answers_the_same_question(self):
        predictions = {"bad_aim": "off_target", "damage": "on_target"}
        probes = [
            {"id": "repeat", "game_seconds": 600, "predictions": predictions},
            {"id": "replay", "game_seconds": 0, "predictions": predictions, "requires": ["recording"]},
        ]
        self.assertEqual(compare(predictions, probes, available=["recording"])["next_probe"], "replay")
        self.assertEqual(compare(predictions, probes)["next_probe"], "repeat")

    def test_unknown_remains_possible_after_observation(self):
        probes = [{"id": "reticle", "game_seconds": 0, "predictions": {"steering": "miss", "damage": "lock"}}]
        result = compare(["steering", "damage", "other"], probes, observations={"reticle": "miss"})
        self.assertEqual(result["remaining"], ["steering", "other"])
        self.assertIsNone(result["next_probe"])

    def test_indistinguishable_predictions_do_not_select_a_test(self):
        probes = [{"id": "movement", "game_seconds": 60, "predictions": {"a": "moves", "b": "moves"}}]
        self.assertIsNone(compare(["a", "b"], probes)["next_probe"])
