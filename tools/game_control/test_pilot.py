import io
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from . import pilot
from .pad import PadTransport


class World:
    has_collision = True
    map_id = "multi02"

    def altitude_agl(self, p):
        return p[2]

    def line_of_sight(self, start, end):
        return True


def sample(n, **extra):
    import math
    x, y, heading = [(0, 0, 0), (15, 0, 0), (35, 0, 0), (47, -4, -18), (59, -10, -25)][min(n, 4)]
    vehicle = dict(vehicle_id=23, role=0, model_id=64, seat_id=31, ship_state_id=3,
                   position=[x, y, 50], forward=[math.cos(math.radians(heading)), math.sin(math.radians(heading)), 0])
    player = dict(slot=0, pad_port=1, alive=True, state="present", mounted=True, pawn_id=11, vehicle=vehicle)
    flip = extra.get("flip", n * 30 + 1)
    return dict(schema=1, kind="sample", seq=(flip-1)//30+1, flip=flip, game_ms=n * 1000, players=[player],
                round_live=True, round_phase=11) | extra


class LiveFixture:
    def __init__(self, folder):
        self.root = Path(folder)
        self.observer = self.root / "observer.jsonl"
        self.obs(sample(0))
        self.game = self.root / "game.log"
        self.pad = self.root / "pad2.txt"
        self.game.touch()
        self.pad.touch()
        self.manifest = self.root / "managed.json"
        self.record = dict(format=1, run_id=1, pad_root=folder, loopback_ip="127.0.0.2",
                           game_log=str(self.game), pad_files={"PAD_FILE_2": str(self.pad)}, pad_writer="game-control",
                           flight_handoff=dict(round=1, map_id="multi02", layout="Dogfight", setup_admitted=True,
                                               observer=str(self.observer), end_marker=str(self.root / "run.meta.txt")))
        self.save()
        self.rows = []
        self.clock = 0
        self.log = []
        self.sent = []
        self.during_ack = []

    def save(self):
        self.manifest.write_text(json.dumps(self.record))

    def obs(self, row):
        with self.observer.open("ab") as stream:
            stream.write(json.dumps(row).encode() + b"\n")

    def monotonic(self):
        return self.clock

    def time(self):
        return time.time()

    def sleep(self, sec):
        self.clock += sec
        if self.rows:
            self.obs(self.rows.pop(0))

    def run(self, *, timeout=1, **options):
        original = PadTransport.wait_for_ack
        def native_read(transport, receipt, **kwargs):
            cmd, port = receipt.command, receipt.slot
            self.sent.append((port, self.pad.read_text()))
            self.pad.write_text("")
            with self.game.open("ab") as stream:
                stream.write(f"[cellPad] PAD_FILE press 0x{cmd.mask:04X} port {port} reports {cmd.reports}\n".encode())
            for row in self.during_ack:
                self.obs(row)
            self.during_ack = []
            return original(transport, receipt, **kwargs)
        with (patch.object(pilot, "time", self), patch.object(pilot, "load_local_world", return_value=World()),
              patch.object(PadTransport, "wait_for_ack", native_read)):
            return pilot.fly(self.manifest, timeout=timeout, log=self.log.append, **options)


class PilotTests(unittest.TestCase):
    def test_partial_tail_and_nonframes(self):
        stream = io.BytesIO(b'{"a":1}\n{"b"')
        self.assertEqual(list(pilot.native_rows(stream)), [{"a": 1}])
        at = stream.tell()
        stream.seek(0, 2)
        stream.write(b':2}\n')
        stream.seek(at)
        self.assertEqual(list(pilot.native_rows(stream)), [{"b": 2}])
        self.assertFalse(pilot.FirstRound().sample({"schema": 1, "kind": "pistol_shot", "seq": 1, "flip": 1}))

    def test_native_first_round_is_sticky(self):
        gate = pilot.FirstRound()
        self.assertFalse(gate.sample(sample(0, round_live=False, round_phase=3)))
        self.assertTrue(gate.sample(sample(1)))
        with self.assertRaisesRegex(pilot.FlightStopped, "ended"):
            gate.sample(sample(2, round_live=False, round_phase=12))
        for row in [sample(1), sample(2, round_live=None), sample(2, round_phase=10)]:
            gate = pilot.FirstRound()
            gate.sample(sample(0))
            gate.sample(sample(1))
            with self.assertRaises(pilot.FlightStopped):
                gate.sample(row)
        with self.assertRaisesRegex(pilot.FlightStopped, "consecutive"):
            pilot.FirstRound().sample(sample(3))

    def test_live_act_waits_for_an_observed_post_admission_frame_and_claims_manifest_once(self):
        with tempfile.TemporaryDirectory() as directory:
            run = LiveFixture(directory)
            # The historical flip is consumed only for round validation. Five new frames drive the policy.
            run.rows = [sample(i, flip=31+i*30, game_ms=1000+i*1000) for i in range(5)]
            result = run.run()
            self.assertEqual(result["flips"], {"forward": (31, 91), "turn": (91, 151)})
            self.assertEqual([p for p, _ in run.sent], [1, 1, 1, 1])
            self.assertEqual([e["flip"] for e in run.log if e["kind"] == "admission"], [31, 61, 91, 121])
            self.assertTrue(all(e["recent_wheel_contact"] is None for e in run.log if e["kind"] == "observation"))
            self.assertTrue(all(e["payload"]["airborne"] is None for e in run.log if e["kind"] == "motion"))
            with self.assertRaises(FileExistsError):
                run.run()

    def test_no_backlog_action_and_no_publish_with_unknown_actor_port_or_phase(self):
        for variant in ("backlog", "port", "phase", "duplicate_port", "health"):
            with self.subTest(variant=variant), tempfile.TemporaryDirectory() as directory:
                run = LiveFixture(directory)
                frame = sample(1)
                if variant == "port":
                    frame["players"][0]["pad_port"] = None
                if variant == "health":
                    frame["players"][0]["alive"] = None
                if variant == "duplicate_port":
                    frame["players"].append(dict(slot=1, pad_port=1))
                if variant == "phase":
                    frame.pop("round_live")
                run.rows = [] if variant == "backlog" else [frame]
                with self.assertRaises(pilot.FlightStopped):
                    run.run()
                self.assertEqual(run.sent, [])

    def test_coherence_loss_stops_an_active_pilot_even_if_it_reappears(self):
        with tempfile.TemporaryDirectory() as directory:
            run = LiveFixture(directory)
            lost = sample(2)
            lost["players"][0]["vehicle"]["vehicle_id"] = 60
            run.rows = [sample(1), lost, sample(3)]
            with self.assertRaisesRegex(pilot.FlightStopped, "binding lost"):
                run.run()
            self.assertEqual(len(run.sent), 1)

    def test_buffered_inputs_during_ack_cannot_trigger_another_command(self):
        with tempfile.TemporaryDirectory() as directory:
            run = LiveFixture(directory)
            run.rows = [sample(1)]
            run.during_ack = [sample(2), sample(3), sample(4)]
            with self.assertRaisesRegex(pilot.FlightStopped, "observation window"):
                run.run()
            self.assertEqual(len(run.sent), 1)
            self.assertFalse(any(row["kind"] == "measured" for row in run.log))

    def test_live_contact_cycle_uses_feedback_and_keeps_normal_pad_receipts(self):
        with tempfile.TemporaryDirectory() as directory:
            run = LiveFixture(directory)
            initial = sample(0)
            initial["players"][0]["slot"] = 1
            run.observer.write_text(json.dumps(initial) + "\n")
            def hover(ms, z=13, fresh=3):
                row = sample(0, flip=len(run.rows) + 2, seq=len(run.rows) + 2, game_ms=ms)
                player = row["players"][0]
                player["slot"] = 1
                player["vehicle"].update(ship_state_id=1, position=[0, 0, z], hull_health=120,
                                         hull_max_health=120, recent_wheel_contact=bool(fresh),
                                         wheel_contact=dict(fresh=fresh, total=3))
                run.rows.append(row)
            for ms in range(1000, 2051, 50):
                hover(ms)
            hover(2400, z=30, fresh=0)
            hover(2750)
            for ms in range(2800, 3851, 50):
                hover(ms)
            hover(4200, z=30, fresh=0)
            result = run.run(timeout=10, slot=1, hover_pad=lambda obs: obs.chassis[:2] == (0, 0))
            self.assertEqual(result["outcome"], "landing_then_takeoff")
            self.assertEqual(set(result["flips"]), {"initial_climb", "landing", "takeoff"})
            self.assertEqual([line.split()[0] for _, line in run.sent], ["0x0200", "0x0100", "0x0200"])
            self.assertEqual([e["pad_port"] for e in run.log if e["kind"] == "admission"], [1, 1, 1])

    def test_unknown_clearance_and_setup_writer_cannot_publish(self):
        with tempfile.TemporaryDirectory() as directory:
            run = LiveFixture(directory)
            run.record["pad_writer"] = "harness"
            run.save()
            with self.assertRaisesRegex(pilot.FlightStopped, "transferred"):
                run.run()
            run.record["pad_writer"] = "game-control"
            run.save()
            run.rows = [sample(1), sample(2)]
            with patch.object(World, "altitude_agl", return_value=None), self.assertRaises(pilot.FlightStopped):
                run.run()
            self.assertEqual(run.sent, [])



if __name__ == "__main__":
    unittest.main()
