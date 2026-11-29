import unittest

from .duel_trace import action_records, diagnose, pad_admissions


def sample(seq, flip, *, live=True, p2=200, aim=200, kills=0):
    return {"schema": 1, "kind": "sample", "seq": seq, "flip": flip, "match_mode": 0, "round_live": live,
            "players": [{"slot": 0, "network_slot": 4, "pawn_id": 100, "alive": True, "aim_valid": True,
                         "crosshair_target": aim, "kills": kills},
                        {"slot": 1, "network_slot": 6, "pawn_id": p2, "alive": True}]}


def action(kind, flip, **fields):
    return {"kind": kind, "run": "222", "action": "fire", "action_id": 1, "port": 1, "pad": "0x0800 3",
            "los": {"clear": True}, "observation": {"flip": flip, "native_pawns": [100, 200]}, **fields}


def event(kind, seq, flip, **fields):
    return {"schema": 1, "kind": kind, "seq": seq, "flip": flip, **fields}


class DuelTraceTest(unittest.TestCase):
    def test_partial_capture_does_not_turn_missing_attempts_into_failed_combat(self):
        result = diagnose([sample(1, 20, aim=None)], [], run=222)
        self.assertEqual(result["next_probe"], "wait-for-controlled-shot-window")
        self.assertEqual(result["attempts"], [])
        self.assertEqual(result["native_events_in_scope"], {})
        self.assertIsNone(result["native_pad_admissions_by_port"])
        self.assertIsNone(result["last_live_score_sample"]["players"][1]["kills"])
        self.assertEqual(result["last_live_score_sample"]["players"][0]["kills"], 0)
        self.assertIsNone(result["independent_score_review"])

    def test_finish_without_fire_points_to_setup_and_keeps_port_evidence(self):
        actions = [{"kind": "action", "action": "port_probe", "action_id": 2, "port": 1, "run": 222},
                   {"kind": "verify", "action": "port_probe", "action_id": 2, "port_verified": True, "run": 222},
                   {"kind": "finish", "reason": "could not align", "run": 222, "bursts": 0}]
        result = diagnose([sample(1, 20)], actions, run=222)
        self.assertEqual(result["controller_verified_camera_ports"], [1])
        self.assertEqual(result["next_probe"], "establish-controlled-shot-window")
        self.assertEqual(result["controller_reported_fire_actions"], 0)
        actions[-1]["bursts"] = 1
        self.assertEqual(diagnose([sample(1, 20)], actions, run=222)["next_probe"], "capture-in-scope-fire-evidence")

    def test_positive_chain_uses_matching_sidecar_rows_and_existing_proof(self):
        shot = event("pistol_shot", 2, 10, slot=0, pawn_id=100, crosshair_target=200, spawn_result=4096)
        damage = event("damage", 3, 11, attacker_slot=0, attacker_network_slot=4, victim_slot=1,
                       victim_pawn_id=200, health_before=20, health_after=0)
        credit = event("kill_credit", 4, 11, killer_slot=0, victim_slot=1, killer_network_slot=4,
                       victim_network_slot=6, kills=1)
        rows = [sample(1, 10), shot, damage, credit, sample(5, 12, kills=1)]
        actions = [action("action", 10), action("verify", 12, native_shot=shot, native_damage=damage,
                                                native_credit=credit, p2_health_loss=True)]
        parsed = pad_admissions(["[flip] 10 at 123 ms\n", "[cellPad] PAD_FILE press 0x0800 port 0 reports 3\n"])
        result = diagnose(rows, actions, run=222, admissions=parsed)
        attempt = result["attempts"][0]
        self.assertEqual(attempt["pad_signature_match"]["mask"], 0x0800)
        self.assertEqual(attempt["target_selection"]["target_pawn"], 200)
        self.assertEqual(attempt["pistol_spawn"]["seq"], 2)
        self.assertEqual(attempt["attributed_health_loss"]["after"], 0)
        self.assertEqual(attempt["native_credit"]["kills"], 1)
        self.assertEqual(result["next_probe"], "review-first-round-score")
        reviewed = {"run": "222", "passed": True, "p1_credit_confirmed": True, "p1_credit_frames": ["run-222-t500.png"]}
        self.assertIs(diagnose(rows, actions, run=222, score_proof=reviewed)["independent_score_review"], True)

    def test_out_of_scope_and_identity_changes_do_not_complete_chain(self):
        shot = event("pistol_shot", 2, 10, slot=0, pawn_id=100, crosshair_target=200, spawn_result=4096)
        damage = event("damage", 4, 12, attacker_slot=0, attacker_network_slot=4, victim_slot=1,
                       victim_pawn_id=200, health_before=20, health_after=0)
        rows = [sample(1, 10), shot, sample(3, 11, p2=201), damage, sample(5, 15, live=False),
                sample(6, 18), event("kill_credit", 7, 18, killer_slot=0, victim_slot=1)]
        actions = [action("action", 10), action("verify", 11, native_shot=shot, native_damage=damage, p2_health_loss=True),
                   {**action("action", 18), "action_id": 2}]
        pad = {"flip": 10, "port": 0, "mask": 0x0800, "reports": 3}
        result = diagnose(rows, actions, run=222, admissions=[pad, pad])
        self.assertEqual(result["native_events_out_of_scope"], {"kill_credit": 1})
        self.assertEqual(result["fire_actions_out_of_scope"], 1)
        self.assertIsNone(result["attempts"][0]["attributed_health_loss"])
        self.assertIsNone(result["attempts"][0]["native_credit"])
        self.assertIsNone(result["attempts"][0]["pad_signature_match"])

    def test_parser_drops_only_incomplete_trailing_write(self):
        stream = ['12:01 DEBUG startup\n', '12:02 DUEL {"kind": "observe"}\n', '12:03 DUEL {']
        self.assertEqual(list(action_records(stream)), [{"kind": "observe"}])
        with self.assertRaises(ValueError):
            list(action_records(stream[:-1] + ["12:03 DUEL {\n"]))

    def test_a_raw_event_without_matching_action_verification_remains_unattributed(self):
        shot = event("pistol_shot", 2, 10, slot=0, pawn_id=100, crosshair_target=200, spawn_result=4096)
        rows = [sample(1, 10), shot, sample(3, 11)]
        result = diagnose(rows, [action("action", 10)], run=222)
        self.assertEqual(result["native_events_in_scope"], {"pistol_shot": 1})
        self.assertIsNone(result["attempts"][0]["pistol_spawn"])
        self.assertEqual(result["next_probe"], "await-existing-fire-verification")
        self.assertEqual(diagnose(rows, [action("action", 20)], run=222)["next_probe"],
                         "capture-in-scope-fire-evidence")
        with self.assertRaisesRegex(ValueError, "duplicate duel action"):
            diagnose(rows, [action("action", 10), action("action", 11)], run=222)


if __name__ == "__main__":
    unittest.main()
