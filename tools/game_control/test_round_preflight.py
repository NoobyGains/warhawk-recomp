from pathlib import Path
import unittest

from tools.game_control.round_preflight import RoundCase, _frame_time, _native_log, evaluate


CASE = RoundCase.from_labels("multi01", "tdm", "Example Layout")
OVERVIEW = {
    "map": "Eucadia", "mode": "Team Death Match", "layout": "Example Layout",
    "time_limit": "5:00", "time_played": "5:00", "number_players": "2", "end_condition": "Time Expired",
}
OPTIONS = {
    "tab": "Game Options", "map": "Eucadia", "mode": "Team Deathmatch", "layout": "Example Layout",
    "time_limit_minutes": 5,
}


class RoundPreflightTests(unittest.TestCase):
    def test_normalizes_aliases_and_deduplicates_prior_result(self):
        alias = RoundCase.from_labels(" 4 ", "team_deathmatch", " EXAMPLE   Layout  ")
        self.assertEqual(alias, CASE)
        self.assertEqual(evaluate(CASE, OVERVIEW, True, OPTIONS)[0], "review_ready")
        self.assertEqual(evaluate(CASE, OVERVIEW, True, OPTIONS, [alias])[0], "repeat")

    def test_training_is_outside_the_multiplayer_round_scope(self):
        with self.assertRaisesRegex(ValueError, "unknown mode"):
            RoundCase.from_labels("Eucadia", "Training", "Example Layout")

    def test_setup_cannot_correct_a_wrong_result(self):
        for change in ({"map": "multi02"}, {"mode": "Death Match"}, {"layout": "Example Layout*"}):
            with self.subTest(change=change):
                self.assertEqual(evaluate(CASE, OVERVIEW | change, True, OPTIONS)[0], "rejected")

    def test_options_must_agree_if_provided(self):
        self.assertEqual(evaluate(CASE, OVERVIEW, True, OPTIONS | {"map": "multi02"})[0], "rejected")
        self.assertEqual(evaluate(CASE, OVERVIEW, True, OPTIONS | {"time_limit_minutes": 10})[0], "rejected")

    def test_partial_short_ten_minute_and_one_player_rounds_fail(self):
        for change in ({"time_limit": "10:00", "time_played": "10:00"}, {"time_played": "2:13"},
                       {"end_condition": "Score Limit Reached"}, {"number_players": "1"}):
            with self.subTest(change=change):
                self.assertEqual(evaluate(CASE, OVERVIEW | change, True)[0], "rejected")
        incomplete = dict(OVERVIEW)
        del incomplete["layout"]
        self.assertEqual(evaluate(CASE, incomplete, True, OPTIONS)[0], "rejected")

    def test_configured_host_text_cannot_supply_native_evidence(self):
        host = b"[HOST] map=multi01, mode=tdm, layout=1\n"
        boot = (b"=== ps3recomp game runner ===\n[boot] dispatching entry OPD 0x0\n"
                b"[sys_net] PS3_NET_LOOPBACK: host sockets confined to 127.0.0.0/8\n")
        p1 = b"[cellPad] PAD_FILE press 0x0008 port 0\n"
        p2 = b"[cellPad] PAD_FILE press 0x0008 port 1 reports 4\n"
        self.assertFalse(_native_log(host + p1 + p2))
        self.assertFalse(_native_log(boot + host + p1))
        self.assertTrue(_native_log(boot + host + p1 + p2))
        self.assertEqual(evaluate(CASE, OVERVIEW, False, OPTIONS)[0], "rejected")

    def test_frame_must_carry_the_expected_run_number(self):
        self.assertEqual(_frame_time(Path("example/run-12-t502.png"), 12), 502)
        with self.assertRaisesRegex(ValueError, "run-12"):
            _frame_time(Path("example/run-21-t502.png"), 12)


if __name__ == "__main__":
    unittest.main()
