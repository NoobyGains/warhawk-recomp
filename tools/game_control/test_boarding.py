from dataclasses import asdict, replace
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from .boarding import BoardingAttempt, PilotSeat, verify_boarding
from .native_events import RoundBounds


TARGET = PilotSeat(0x48020000, 203, 0x48040000, 64)
WRONG_TARGET = replace(TARGET, entity_id=204)
BOUNDS = RoundBounds("run-boarding", 1, 99, 140)
ACK = b"[cellPad] PAD_FILE press 0x2000 port 0 reports 4\r\n"


def pilot(target=TARGET, role=0):
    return {**asdict(target), "role": role}


def player(slot, *, vehicle=None):
    return {"slot": slot, "network_slot": 3 + slot, "pad_port": slot,
            "state": "present", "pawn_id": 0x48010000 + 4 * slot,
            "life_epoch": 1, "alive": True, "health": 150, "deaths": 0,
            "mounted": vehicle is not None, "vehicle": vehicle,
            "boarding_target_valid": False, "boarding_target": None}


def trace(*, occupied=False, after=103, target=TARGET):
    rows = []
    for flip in range(100, 109):
        boarder = player(0, vehicle=pilot(target) if not occupied and after < flip else None)
        if not occupied and flip <= after:
            boarder["boarding_target"] = {**pilot(), "occupant_id": 0, "selection_flip": flip}
            boarder["boarding_target_valid"] = True
        rows.append({"schema": 1, "kind": "sample", "flip": flip, "seq": flip,
                     "game_ms": 33 * flip, "monotonic_us": 33000 * flip,
                     "round_live": True, "round_phase": 11,
                     "match_mode": 1, "players": [boarder, player(1, vehicle=pilot() if occupied else None)]})
    return rows


def pad_log(*, after=103, ack=ACK, other=None, gap_at=None):
    log = BytesIO()
    receipt_offset = offset = None
    for flip in range(99, 111):
        if flip == gap_at:
            continue
        log.write(f"[boarding-flip] {flip} at {flip * 33000} us\r\n".encode("ascii"))
        if flip == 101:
            receipt_offset = log.tell()
        if flip == after:
            offset = log.tell()
            log.write(ack)
        if other and other[0] == flip:
            log.write(other[1])
    log.seek(0)
    return log, BoardingAttempt(BOUNDS.run, BOUNDS.round_id, 0, 0, 101, 108,
                                receipt_offset, offset, "0x2000 4 128 128 128 128", "CIRCLE", TARGET)


class BoardingTests(unittest.TestCase):
    def evaluate(self, rows=None, *, bounds=BOUNDS, planned=TARGET, log_kwargs=None):
        log, attempt = pad_log(**(log_kwargs or {}))
        return verify_boarding(trace() if rows is None else rows, log,
                               replace(attempt, expected_target=planned), bounds)

    def test_ack_and_exact_preplanned_pilot_transition(self):
        result = self.evaluate()
        self.assertEqual((result.outcome, result.target, result.admission_after_flip, result.confirmed_flip),
                         ("boarded", TARGET, 103, 105))

    def test_native_selection_reports_a_distinct_outcome_from_independent_intent(self):
        self.assertEqual(self.evaluate(planned=None).outcome, "native_boarded")
        self.assertEqual(self.evaluate(planned=WRONG_TARGET).outcome, "unknown")

    def test_declared_square_has_its_own_native_mask(self):
        log, circle = pad_log()
        with self.assertRaisesRegex(ValueError, "independently declared"):
            replace(circle, expected_button="SQUARE")
        square = replace(circle, command="0x8000 4 128 128 128 128", expected_button="SQUARE")
        self.assertEqual(verify_boarding(trace(), log, square, BOUNDS).outcome, "unknown")
        log, _ = pad_log(ack=ACK.replace(b"0x2000", b"0x8000"))
        result = verify_boarding(trace(), log, square, BOUNDS)
        self.assertEqual((result.outcome, result.admitted_button), ("boarded", "SQUARE"))

    def test_admitted_button_followed_by_unbroken_on_foot_is_an_observed_result(self):
        rows = trace()
        for frame in rows[4:]:
            frame["players"][0].update(mounted=False, vehicle=None)
        result = self.evaluate(rows)
        self.assertEqual((result.outcome, result.admitted_button, result.confirmed_until, result.entered_flip),
                         ("stayed_on_foot", "CIRCLE", 108, None))
        self.assertEqual(self.evaluate(rows[:-1]).outcome, "unknown")
        rows[7]["players"][0]["mounted"] = None
        self.assertEqual(self.evaluate(rows).outcome, "unknown")

    def test_wrong_generation_different_pointer_and_passenger_do_not_count(self):
        for wrong in (WRONG_TARGET, replace(TARGET, vehicle_id=0x48030000),
                      replace(TARGET, seat_id=0x48050000), replace(TARGET, model_id=65)):
            with self.subTest(wrong=wrong):
                self.assertEqual(self.evaluate(trace(target=wrong)).outcome, "unknown")
        rows = trace()
        for row in rows[4:]:
            row["players"][0]["vehicle"]["role"] = 2
        self.assertEqual(self.evaluate(rows).outcome, "unknown")

    def test_occupied_observed_with_independent_seat_identity(self):
        result = self.evaluate(trace(occupied=True))
        self.assertEqual((result.outcome, result.target, result.confirmed_flip), ("occupied", TARGET, 108))
        self.assertEqual(self.evaluate(trace(occupied=True), planned=None).outcome, "unknown")

    def test_vacancy_field_must_be_current_and_proven(self):
        for field, value in (("selection_flip", 101), ("occupant_id", False), ("occupant_id", 0x48010004)):
            with self.subTest(field=field, value=value):
                rows = trace()
                rows[3]["players"][0]["boarding_target"][field] = value
                self.assertEqual(self.evaluate(rows).outcome, "unknown")
        rows = trace()
        rows[3]["players"][0]["boarding_target_valid"] = False
        self.assertEqual(self.evaluate(rows).outcome, "unknown")

    def test_no_occupied_outcome_on_nullable_candidate_alone_or_changed_occupant(self):
        for replacement in (player(1), player(1, vehicle=pilot(WRONG_TARGET)),
                            {**player(1, vehicle=pilot()), "life_epoch": 2}):
            rows = trace(occupied=True)
            rows[4]["players"][1] = replacement
            self.assertEqual(self.evaluate(rows).outcome, "unknown")
        rows = trace(occupied=True)
        rows[5]["players"][0].update(mounted=True, vehicle=pilot(role=2))
        self.assertEqual(self.evaluate(rows).outcome, "unknown")

    def test_malformed_wrong_port_or_stale_native_ack_fails_closed(self):
        for ack in (b"unsupported\n", ACK.replace(b"port 0", b"port 1"),
                    ACK.replace(b"reports 4", b"reports 5"), ACK.replace(b"0x2000", b"0x6000")):
            with self.subTest(ack=ack):
                self.assertEqual(self.evaluate(log_kwargs={"ack": ack}).outcome, "unknown")
        self.assertEqual(self.evaluate(log_kwargs={"gap_at": 104}).outcome, "unknown")
        log, attempt = pad_log()
        self.assertEqual(verify_boarding(trace(), log, replace(attempt, ack_log_offset=attempt.ack_log_offset + 1),
                                         BOUNDS).outcome, "unknown")
        self.assertEqual(verify_boarding(trace(), log, replace(attempt, receipt_log_offset=0), BOUNDS).outcome, "unknown")

    def test_native_actor_port_matches_the_independent_receipt_port(self):
        rows = trace()
        for row in rows:
            row["players"][0]["pad_port"], row["players"][1]["pad_port"] = 1, 0
        pad_one = ACK.replace(b"port 0", b"port 1")
        log, attempt = pad_log(ack=pad_one)
        self.assertEqual(verify_boarding(rows, log, attempt, BOUNDS).outcome, "unknown")
        self.assertEqual(verify_boarding(rows, log, replace(attempt, receipt_port=1), BOUNDS).outcome, "boarded")

    def test_native_marker_rewind_frozen_clock_and_unbound_sidecar_reject(self):
        for old, new in ((b"107 at 3531000", b"102 at 3531000"),
                         (b"107 at 3531000", b"107 at 3498000"),
                         (b"107 at 3531000", b"107 at 3531001")):
            log, attempt = pad_log()
            amended = log.getvalue().replace(old, new)
            self.assertNotEqual(log.getvalue(), amended)
            self.assertEqual(verify_boarding(trace(), BytesIO(amended), attempt, BOUNDS).outcome, "unknown")
        rows = trace()
        for row in rows:
            row["game_ms"] = 42
        self.assertEqual(self.evaluate(rows).outcome, "unknown")

    def test_legacy_sparse_flip_log_without_joined_native_marker_fails(self):
        log, attempt = pad_log()
        legacy = log.getvalue().replace(b"[boarding-flip]", b"[flip]         ")
        self.assertEqual(verify_boarding(trace(), BytesIO(legacy), attempt, BOUNDS).outcome, "unknown")

    def test_competing_input_before_confirmation_and_safe_later_neutral(self):
        neutral = b"[cellPad] PAD_FILE press 0x0000 port 0 reports 2\n"
        self.assertEqual(self.evaluate(log_kwargs={"other": (104, neutral)}).outcome, "unknown")
        self.assertEqual(self.evaluate(log_kwargs={"other": (105, neutral)}).outcome, "boarded")
        self.assertEqual(self.evaluate(log_kwargs={"other": (102, ACK)}).outcome, "unknown")
        self.assertEqual(self.evaluate(trace(occupied=True), log_kwargs={"other": (105, neutral)}).outcome, "unknown")

    def test_observer_sample_or_sequence_gap_and_missing_post_pass_fail_closed(self):
        rows = trace()
        self.assertEqual(self.evaluate(rows[:4] + rows[5:]).outcome, "unknown")
        self.assertEqual(self.evaluate(rows[:-1]).outcome, "unknown")
        for row in rows[4:]:
            row["seq"] += 1
        self.assertEqual(self.evaluate(rows).outcome, "unknown")

    def test_sequenced_non_sample_records_do_not_interrupt_dense_samples(self):
        rows = trace()
        for row in rows[4:]:
            row["seq"] += 1
        rows.insert(4, {"schema": 1, "kind": "damage", "flip": 103, "seq": 104})
        self.assertEqual(self.evaluate(rows).outcome, "boarded")

    def test_epoch_deaths_pawn_or_pad_changes_fail_even_if_after_mount(self):
        for field, value in (("life_epoch", 2), ("life_epoch", None), ("deaths", 1),
                             ("pawn_id", 0x48010020), ("network_slot", 13), ("pad_port", 2)):
            with self.subTest(field=field):
                rows = trace()
                rows[-1]["players"][0][field] = value
                self.assertEqual(self.evaluate(rows).outcome, "unknown")

    def test_conflicting_seat_pointer_or_missing_roster_row_rejects(self):
        for vehicle in (pilot(WRONG_TARGET), pilot(role=2)):
            rows = trace()
            rows[5]["players"][1] = player(1, vehicle=vehicle)
            self.assertEqual(self.evaluate(rows).outcome, "unknown")
        rows = trace()
        rows[-1]["players"].pop()
        self.assertEqual(self.evaluate(rows).outcome, "unknown")

    def test_entry_and_sustained_hold_are_distinct(self):
        rows = trace()
        for row in rows[6:]:
            row["players"][0]["vehicle"] = pilot(role=2)
        log, attempt = pad_log()
        result = verify_boarding(rows, log, replace(attempt, hold_until_flip=108), BOUNDS)
        self.assertEqual((result.outcome, result.entered_flip, result.confirmed_until, result.requested_hold_met),
                         ("boarded", 104, 105, False))
        result = verify_boarding(trace(), log, replace(attempt, hold_until_flip=108), BOUNDS)
        self.assertEqual((result.outcome, result.confirmed_until, result.requested_hold_met), ("boarded", 108, True))

    def test_preboard_mount_and_round_reset_fail_closed(self):
        self.assertEqual(self.evaluate(trace(after=101)).outcome, "unknown")
        rows = trace()
        rows[5]["round_live"] = False
        self.assertEqual(self.evaluate(rows).outcome, "unknown")
        self.assertEqual(self.evaluate(bounds=replace(BOUNDS, end_flip=105)).outcome, "unknown")
        self.assertEqual(self.evaluate(bounds=replace(BOUNDS, run="other")).outcome, "unknown")
        rows = trace()
        rows[5]["round"] = "other"
        self.assertEqual(self.evaluate(rows).outcome, "unknown")
        rows = trace()
        rows[5]["run"] = "other"
        with self.assertRaisesRegex(ValueError, "another run"):
            self.evaluate(rows)

    def test_real_offline_cli_reads_binary_log_source_and_json_observer(self):
        with TemporaryDirectory() as root:
            directory = Path(root)
            observer, native, receipt = (directory / name for name in ("observer.jsonl", "native.log", "receipt.json"))
            log, attempt = pad_log()
            observer.write_text("".join(json.dumps(row) + "\n" for row in trace()), encoding="utf-8")
            native.write_bytes(log.getvalue())
            receipt.write_text(json.dumps(asdict(attempt)), encoding="utf-8")
            command = [sys.executable, "-B", "-m", "tools.game_control.boarding", str(observer), str(native),
                       str(receipt), "--round-start-flip", "99", "--round-end-flip", "140"]
            output = subprocess.run(command, check=True, capture_output=True, text=True)
            self.assertEqual(json.loads(output.stdout)["outcome"], "boarded")
            wrong_button = subprocess.run(command + ["--expected-button", "SQUARE"], capture_output=True, text=True)
            self.assertEqual(wrong_button.returncode, 2)
            self.assertIn("disagrees with the receipt", wrong_button.stderr)
            archived = asdict(attempt)
            del archived["expected_button"]
            receipt.write_text(json.dumps(archived), encoding="utf-8")
            command += ["--expected-button", "CIRCLE"]
            output = subprocess.run(command, check=True, capture_output=True, text=True)
            self.assertEqual(json.loads(output.stdout)["admitted_button"], "CIRCLE")
            native.write_bytes(log.getvalue().replace(b"0x2000", b"0x1000"))
            output = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual((output.returncode, json.loads(output.stdout)["outcome"]), (2, "unknown"))


if __name__ == "__main__":
    unittest.main()
