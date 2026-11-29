import unittest
from dataclasses import replace

from .flight import FlightObservation, FlightPolicy, HoverCyclePolicy, from_snapshot, plan_frames, select_aircraft
from .world import Route


def sample(t=0, *, x=0, y=0, z=40, heading=0, mode=3, **changes):
    base = FlightObservation("run-a", 1, t * 30, t, 0, "life-a", "aircraft_pilot", 123,
                             (x, y, z), heading, mode, z, "fixture plane at z=0",
                             ascent_clear=True, ahead_clear=True, turn_clear=True)
    return replace(base, **changes)


def through_turn(policy):
    rows = [sample(0), sample(1, x=15), sample(2, x=35),
            sample(3, x=47, y=-4, heading=-18), sample(4, x=59, y=-10, heading=-25)]
    return [policy.step(row) for row in rows]


class FlatWorld:
    def altitude_agl(self, pos):
        return pos[2] - 10

    def line_of_sight(self, a, b):
        return True


class FlightTests(unittest.TestCase):
    def test_plan_filters_nonframes_and_enforces_round_scope(self):
        args = dict(slot=0, run="native", round_id=3, from_flip=10, through_flip=20)
        frame = dict(schema=1, flip=12, players=[], game_ms=123)
        items = list(plan_frames([{}, dict(frame, flip=5), frame, dict(frame, flip=25)], **args))
        self.assertEqual(len(items), 1)
        self.assertIsNone(items[0][1].command)
        with self.assertRaisesRegex(ValueError, "different run or round"):
            list(plan_frames([dict(frame, round=4)], **args))

    def test_selects_reachable_free_aircraft(self):
        class Grid:
            def route(self, start, end):
                return None if end[0] == 1 else Route("map", (start, end), (), 1, 1, 1)
        def craft(id_, x, model=64, free=True):
            return dict(vehicle_id=id_, pilot_free=free, model_id=model, approach=(x, 0, 0))
        candidates = [craft(10, 1), craft(20, 2, model=248), craft(30, 3, free=False),
                      craft(50, 40), craft(40, 4, model=65)]
        self.assertEqual(select_aircraft((0, 0, 0), candidates, Grid())[0], 40)

    def test_mount_lift_and_single_toggle(self):
        p = FlightPolicy()
        foot = sample(0, role="on_foot", vehicle=None, chassis=None, mode=None)
        self.assertIsNone(p.step(foot).command)
        mount = p.step(replace(foot, flip=30, game_s=1, mount_target=123)).command
        self.assertEqual(mount.buttons, ("SQUARE",))
        self.assertEqual(mount.line(), "0x8000 60 128 128 128 128")
        self.assertIsNone(p.step(replace(foot, flip=60, game_s=2, mount_target=123)).command)
        self.assertEqual(p.step(sample(3, z=12, mode=1, ground_contact=True)).command.buttons, ("R2",))
        self.assertEqual(p.step(sample(4, z=40, mode=1, ground_contact=False)).command.buttons, ("TRIANGLE",))
        self.assertIsNone(p.step(sample(5, z=41, mode=1)).command)
        self.assertIsNone(p.step(sample(6, z=42, mode=7)).command)
        self.assertEqual(p.step(sample(7, x=10)).command.buttons, ("R2",))
        self.assertEqual(p.proof, {"takeoff": (90, 120)})

    def test_native_mount_requires_exact_selection_and_keeps_life_and_seat(self):
        vehicle = dict(vehicle_id=0x20000, seat_id=0x20040, entity_id=17, role=0, model_id=65,
                       ship_state_id=1, position=[0, 0, 22], forward=[1, 0, 0], recent_wheel_contact=True)
        target = dict(vehicle, occupant_id=0, selection_flip=100)
        player = dict(slot=1, state="present", alive=True, health=100, pawn_id=0x10000,
                      network_slot=5, pad_port=1, deaths=0, life_epoch=1)

        def adapt(flip, *, mounted=False, actor=None, craft=None, selected=None, others=()):
            row = dict(player, mounted=mounted, vehicle=craft, boarding_target=selected,
                       boarding_target_valid=selected is not None) | (actor or {})
            frame = dict(schema=1, flip=flip, game_ms=flip * 100, players=[*others, row])
            return from_snapshot(frame, 1, run=10, round_id=1, world=FlatWorld(),
                                 mount_target=vehicle["vehicle_id"])

        for stale in (None, dict(target, selection_flip=99), dict(target, occupant_id=123),
                      dict(target, vehicle_id=0x21000)):
            self.assertIsNone(FlightPolicy(slot=1).step(adapt(100, selected=stale)).command)
        self.assertIsNone(FlightPolicy(slot=1).step(adapt(100, actor={"life_epoch": None}, selected=target)).command)

        for actor, craft in (({"life_epoch": 2, "pad_port": 0}, vehicle),
                             ({"life_epoch": 2}, vehicle), ({"pad_port": 0}, vehicle),
                             ({"life_epoch": None}, vehicle), ({"pad_port": None}, vehicle),
                             ({}, dict(vehicle, seat_id=0x20044)),
                             ({}, dict(vehicle, entity_id=18)), ({}, dict(vehicle, vehicle_id=0x21000))):
            with self.subTest(actor=actor, craft=craft):
                policy = FlightPolicy(slot=1)
                self.assertEqual(policy.step(adapt(100, selected=target)).command.buttons, ("SQUARE",))
                outcome = policy.step(adapt(101, mounted=True, actor=actor, craft=craft))
                self.assertIsNone(outcome.command)
                self.assertEqual(outcome.phase, "stopped")

        policy = FlightPolicy(slot=1)
        first = adapt(100, selected=target)
        self.assertEqual(first.life, 0x10000)
        self.assertEqual(policy.step(first).command.buttons, ("SQUARE",))
        exact = policy.step(adapt(101, mounted=True, craft=vehicle))
        self.assertEqual(exact.command.buttons, ("R2",))

        others = [dict(slot=s, pawn_id=0x10100 + 4 * s, network_slot=6 + s, pad_port=s,
                       state="present", mounted=True, vehicle=dict(vehicle, seat_id=0x30000 + 4 * s))
                  for s in (0, 2, 3)]
        for index, competitor in enumerate(others):
            conflict = [*others[:index], dict(competitor, vehicle=vehicle), *others[index + 1:]]
            policy = FlightPolicy(slot=1)
            blocked = policy.step(adapt(100, selected=target, others=conflict))
            self.assertIsNone(blocked.command)
            self.assertIn("same native pilot seat", blocked.reason)
            policy = FlightPolicy(slot=1)
            square = policy.step(adapt(100, selected=target, others=others[:2]))
            self.assertEqual(square.command.buttons, ("SQUARE",))
            blocked = policy.step(adapt(101, mounted=True, craft=vehicle, others=conflict))
            self.assertIsNone(blocked.command)
            self.assertIn("same native pilot seat", blocked.reason)
        policy = FlightPolicy(slot=1)
        self.assertEqual(policy.step(adapt(100, selected=target, others=others)).command.buttons, ("SQUARE",))
        self.assertEqual(policy.step(adapt(101, mounted=True, craft=vehicle, others=others)).command.buttons, ("R2",))

    def test_a_hover_climb_or_missing_contact_cannot_prove_takeoff(self):
        for rows in (
            [sample(0, z=19, mode=1, ground_contact=False), sample(1, z=40, mode=1, ground_contact=False)],
            [sample(0, z=12, mode=1, ground_contact=True), sample(1, z=40, mode=1)],
            [sample(0, z=12, mode=1, ground_contact=True), sample(1, z=20, mode=1),
             sample(2, z=40, mode=1, ground_contact=False)],
            [sample(0, z=12, mode=1, ground_contact=True), sample(4, z=40, mode=1, ground_contact=False)],
            [sample(0, z=12, mode=1, ground_contact=True), sample(1, z=13, mode=1, clearance_ft=40, ground_contact=False)],
        ):
            p = FlightPolicy()
            for row in rows:
                p.step(row)
            self.assertEqual(p.phase, "forward")
            self.assertNotIn("takeoff", p.proof)

    def test_forward_and_heading_turn_use_timed_vehicle_readback(self):
        p = FlightPolicy()
        a, b, c, d, e = through_turn(p)
        self.assertEqual(a.command.buttons, ("R2",))
        self.assertEqual(b.horizontal_ft_s, 15)
        self.assertEqual(c.command.sticks, (192, 128, 128, 128))
        self.assertEqual(d.phase, "turn")
        self.assertEqual(e.phase, "complete")
        self.assertEqual(p.proof, {"forward": (0, 60), "turn": (60, 120)})

    def test_time_gap_does_not_establish_forward_displacement(self):
        p = FlightPolicy()
        p.step(sample(0))
        p.step(sample(8, x=500))
        p.step(sample(9, x=508))
        self.assertEqual(p.step(sample(10, x=515)).phase, "forward")
        self.assertEqual(p.proof, {})
        self.assertIsNone(p.step(sample(9, x=600)).command)
        self.assertEqual(p.step(sample(11, x=2500)).phase, "stopped")

    def test_landing_requires_contact_and_settled_speed(self):
        p = FlightPolicy(land=True)
        self.assertIsNone(through_turn(p)[-1].command)
        self.assertEqual(p.step(sample(5, x=65, landing_site=True)).command.buttons, ("TRIANGLE",))
        self.assertIsNone(p.step(sample(6, x=66, landing_site=True)).command)
        self.assertEqual(p.step(sample(7, x=67, mode=1, z=15, landing_site=True)).command.buttons, ("L2",))
        for t in (8, 9, 10):
            p.step(sample(t, x=67, mode=1, z=13, landing_site=True, ground_contact=None))
        self.assertEqual(p.phase, "landing")
        for ms in range(11000, 12001, 50):
            p.step(sample(ms / 1000, flip=ms, x=67, mode=1, z=13, landing_site=True, ground_contact=True))
        self.assertEqual(p.phase, "complete")
        self.assertEqual(p.proof["landing"], (11000, 12000))

    def test_sparse_or_interrupted_wheel_contact_cannot_be_combined(self):
        for changes in (None, {"ground_contact": None}, {"mode": 7}, {"x": 66}, {"game_s": None}):
            p = FlightPolicy(land=True)
            through_turn(p)
            def landed(ms, **overrides):
                fields = dict(x=59, mode=1, z=13, landing_site=True, ground_contact=True) | overrides
                return sample(ms / 1000, flip=ms, **fields)
            p.step(landed(5000))
            for ms in range(5050, 5600, 50):
                p.step(landed(ms))
            if changes is not None:
                p.step(landed(5700, **changes))
            for ms in range(5800, 6500, 50):
                p.step(landed(ms))
            self.assertEqual(p.phase, "landing", changes)
            self.assertNotIn("landing", p.proof)

    def test_hover_cycle_waits_for_park_and_proves_landing_then_takeoff(self):
        p = HoverCyclePolicy()
        def on_pad(ms, z=13, wheels=3, **changes):
            fields = dict(slot=1, flip=ms, landing_site=True, ground_contact=wheels > 0,
                          wheel_counts=(wheels, 3), hull_health=(100, 100))
            return sample(ms / 1000, z=z, mode=1, **(fields | changes))

        for ms in range(1000, 2050, 50):
            self.assertIsNone(p.step(on_pad(ms)).command)
        self.assertEqual(p.step(on_pad(2050)).command.buttons, ("R2",))
        self.assertEqual(p.step(on_pad(2400, z=30, wheels=0)).command.buttons, ("L2",))
        self.assertIsNone(p.step(on_pad(2750)).command)
        for ms in range(2800, 3801, 50):
            self.assertIsNone(p.step(on_pad(ms)).command)
        self.assertEqual(p.phase, "takeoff")
        self.assertEqual(p.step(on_pad(3850)).command.buttons, ("R2",))
        self.assertEqual(p.step(on_pad(4200, z=30, wheels=0)).phase, "complete")
        self.assertEqual(p.proof, {"initial_climb": (2050, 2400), "landing": (2800, 3800), "takeoff": (3800, 4200)})

    def test_hover_cycle_cannot_start_on_wrong_pad_damaged_hull_or_missing_wheel_counts(self):
        for invalid in ({"landing_site": False}, {"hull_health": (90, 100)}, {"wheel_counts": None},
                        {"wheel_counts": (2, 3)}, {"ascent_clear": False}):
            p = HoverCyclePolicy()
            for ms in range(1000, 2500, 50):
                fields = dict(slot=1, flip=ms, landing_site=True, ground_contact=True,
                              wheel_counts=(3, 3), hull_health=(100, 100))
                self.assertIsNone(p.step(sample(ms / 1000, z=13, mode=1, **(fields | invalid))).command)
            self.assertFalse(p.proof)

    def test_wrong_seat_identity_mode_or_unclear_route(self):
        for field in ({"role": "ground_driver"}, {"role": "gunner"}):
            p = FlightPolicy()
            self.assertEqual(p.step(sample(0, **field)).phase, "stopped")
        for change in ({"clearance_ft": None}, {"ground_source": None}, {"ahead_clear": None},
                       {"ahead_clear": False}, {"mode": 2}, {"heading_deg": float("nan")}):
            p = FlightPolicy()
            self.assertIsNone(p.step(sample(0, **change)).command)
        for change in ({"run": "run-b"}, {"round": 2}, {"life": "new"}, {"vehicle": 456}):
            p = FlightPolicy()
            p.step(sample(0))
            self.assertEqual(p.step(sample(1, **change)).phase, "stopped")

    def test_controller_observes_direction_and_recovers_inverted_profile(self):
        p = FlightPolicy()
        for row in (sample(0), sample(1, x=15), sample(2, x=35)):
            p.step(row)
        wrong = p.step(sample(3, x=50, heading=15))
        self.assertEqual(wrong.command.sticks[0], 64)
        self.assertEqual(p.step(sample(4, x=65, heading=33)).phase, "stopped")

    def test_frame_adapter_prefers_chassis_never_camera_or_actor(self):
        craft = {"vehicle_id": 55, "seat_id": 44, "role": 0, "model_id": 64, "ship_state_id": 3,
                 "position": [1, 2, 50], "forward": [0, 1, 0], "recent_wheel_contact": False}
        player = {"slot": 0, "pawn_id": 22, "vehicle": craft, "position": [10, 0, 4],
                  "camera_eye": [50, 75, 500], "alive": True, "mounted": True}
        frame = {"schema": 1, "flip": 12, "game_ms": 2000, "players": [player]}
        def observe():
            return from_snapshot(frame, 0, run=4, round_id=1, world=FlatWorld())
        reading = observe()
        self.assertEqual((reading.chassis, reading.heading_deg, reading.game_s), ((1, 2, 50), 90, 2))
        self.assertEqual((reading.agl, reading.ground_source), (40, "decoded_static_collision"))
        self.assertEqual(reading.motion()["entity"], 55)
        self.assertTrue(reading.motion()["airborne"])
        craft["recent_wheel_contact"] = 0
        self.assertIsNone(observe().ground_contact)
        self.assertIsNone(observe().motion()["airborne"])
        del craft["recent_wheel_contact"]
        self.assertIsNone(observe().motion()["airborne"])
        del frame["game_ms"]
        self.assertIsNone(FlightPolicy().step(observe()).command)
        player["mounted"] = None
        self.assertIsNone(observe().motion())
        player["mounted"] = True
        del craft["position"]
        self.assertIsNone(observe().motion())
        del player["vehicle"]
        self.assertIsNone(observe().role)
        player["mounted"] = False
        self.assertEqual(observe().role, "on_foot")

    def test_camera_drift_hover_or_wrong_vehicle_cannot_complete_task(self):
        for t in range(4):
            obs = sample(t, heading=t * 40, mode=1, ground_contact=None)
            self.assertIsNone(obs.motion()["airborne"])
        p = FlightPolicy()
        for t in range(8):
            p.step(sample(t, heading=-t * 12))
        self.assertEqual(p.proof, {})


if __name__ == "__main__":
    unittest.main()
