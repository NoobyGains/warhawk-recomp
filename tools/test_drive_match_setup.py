import unittest

from drive_match_setup import next_action


class MatchSetupTests(unittest.TestCase):
    def setUp(self):
        self.state = {"tab": "Game Options", "editing": True, "row": "mode", "map": "Island Outpost",
                      "mode": "Team Death Match", "layout": "Island Battle", "time_limit_minutes": 30}

    def test_enter_adjust_and_recheck(self):
        self.assertEqual(next_action({**self.state, "editing": False}, {"time": 5}), "open")
        self.assertEqual(next_action(self.state, {"time": 5}), "down")
        self.assertEqual(next_action({**self.state, "row": "time"}, {"time": 5}), "left")
        self.assertEqual(next_action({**self.state, "time_limit_minutes": 5}, {"time": 5}), "ready")
        self.assertEqual(next_action(self.state, {"mode": "Death Match", "time": 5}), "right")
        self.assertEqual(next_action({**self.state, "row": "time"}, {"mode": "Death Match"}), "up")

    def test_unknown_screen_or_unreadable_target_never_sends_input(self):
        self.assertEqual(next_action({"tab": "Start Game"}, {"time": 5}), "wait")
        self.assertEqual(next_action({**self.state, "mode": ""}, {"mode": "Death Match"}), "wait")
        self.assertEqual(next_action({**self.state, "row": None}, {"time": 5}), "wait")
