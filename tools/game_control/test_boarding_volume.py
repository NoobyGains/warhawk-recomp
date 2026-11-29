from copy import deepcopy
from math import sqrt
from sys import float_info
import unittest

from .boarding_volume import AuthoredSeat, BoardingVolume, ModelPose, NativeSeat, observe_seat


CUBE = ((1, 0, 0, 2), (-1, 0, 0, 2), (0, 1, 0, 2), (0, -1, 0, 2), (0, 0, 1, 2), (0, 0, -1, 2))
BASIS = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
ORDER = (AuthoredSeat(0, 0), AuthoredSeat(1, 2))
PILOT = NativeSeat(0x30000, 17, 0x31000, 64, 0)
GUNNER = NativeSeat(0x30000, 17, 0x32000, 64, 2)


def actor(slot, **changes):
    return {"slot": slot, "state": "present", "alive": True, "health": 100, "life_epoch": 1, "deaths": 0,
            "network_slot": slot, "pad_port": slot, "pawn_id": 0x40000 + 0x1000 * slot,
            "mounted": False, "vehicle": None, **changes}


def frame(*players):
    return {"schema": 1, "kind": "sample", "flip": 25, "round_live": True, "round_phase": 11,
            "players": list(players)}


class BoardingVolumeTest(unittest.TestCase):
    def test_cube_inside_boundary_and_outside(self):
        volume = BoardingVolume(CUBE, ORDER)
        pose = ModelPose((10, 20, 30), BASIS)
        cases = (((10, 20, 30), "inside", 2), ((12, 20, 30), "inside", 0), ((13, 20, 30), "outside", -1))
        for point, status, margin in cases:
            with self.subTest(point=point):
                value = volume.assess(point, pose)
                self.assertEqual((value.location, value.signed_margin_ft, value.seat_order), (status, margin, ORDER))
        self.assertEqual([seat.role_name for seat in ORDER], ["pilot", "gunner"])

    def test_rotated_basis_applies_inverse_pose(self):
        asymmetric = ((1, 0, 0, 3), *CUBE[1:])
        rotated = ModelPose((10, 20, 30), ((0, 1, 0), (-1, 0, 0), (0, 0, 1)))
        value = BoardingVolume(asymmetric).assess((10, 22.5, 30), rotated)
        self.assertEqual((value.location, value.model_point_ft, value.signed_margin_ft), ("inside", (2.5, 0, 0), 0.5))
        self.assertEqual(BoardingVolume(asymmetric).assess((10, 22.5, 30), ModelPose((10, 20, 30), BASIS)).location,
                         "outside")

    def test_forward_only_preserves_unknown_roll(self):
        value = BoardingVolume(CUBE, ORDER).assess((0, 0, 0), ModelPose((0, 0, 0), (None, (0, 1, 0), None)))
        self.assertEqual((value.location, value.signed_margin_ft, value.model_point_ft), ("unknown", None, None))
        self.assertEqual(value.seat_order, ORDER)

    def test_rejects_malformed_geometry_and_duplicate_indices(self):
        with self.assertRaisesRegex(ValueError, "unit normals"):
            BoardingVolume(((2, 0, 0, 1),))
        with self.assertRaisesRegex(ValueError, "finite numbers"):
            BoardingVolume(((1, 0, 0, float("inf")),))
        with self.assertRaisesRegex(ValueError, "orthonormal"):
            ModelPose((0, 0, 0), ((1, 0, 0), (1, 0, 0), None))
        with self.assertRaisesRegex(ValueError, "right-handed"):
            ModelPose((0, 0, 0), ((-1, 0, 0), *BASIS[1:]))
        with self.assertRaisesRegex(ValueError, "distinct authored seat indices"):
            BoardingVolume(CUBE, (ORDER[0], AuthoredSeat(0, 2)))
        with self.assertRaisesRegex(ValueError, "ordered numbers"):
            ModelPose({0: "x", 1: "y", 2: "z"}, BASIS)
        with self.assertRaisesRegex(ValueError, "ordered numbers"):
            BoardingVolume(CUBE).assess({0, 1, 2}, ModelPose((0, 0, 0), BASIS))
        with self.assertRaisesRegex(ValueError, "ordered model planes and authored seats"):
            BoardingVolume(CUBE, set(ORDER))

    def test_finite_extremes_and_overflow(self):
        limit = float_info.max
        origin = ModelPose((0, 0, 0), BASIS)
        value = BoardingVolume(((1, 0, 0, limit),)).assess((limit, 0, 0), origin)
        self.assertEqual((value.location, value.signed_margin_ft), ("inside", 0))
        with self.assertRaisesRegex(ValueError, "finite numbers"):
            BoardingVolume(CUBE).assess((10 ** 1000, 0, 0), origin)
        with self.assertRaisesRegex(ValueError, "point displacement"):
            BoardingVolume(CUBE).assess((limit, 0, 0), ModelPose((-limit, 0, 0), BASIS))
        with self.assertRaisesRegex(ValueError, "local point"):
            k = 1 / sqrt(2)
            BoardingVolume(CUBE).assess((limit, limit, 0), ModelPose((0, 0, 0), ((k, k, 0), (-k, k, 0), (0, 0, 1))))
        with self.assertRaisesRegex(ValueError, "margin exceeds finite range"):
            BoardingVolume(((1, 0, 0, limit),)).assess((-limit, 0, 0), origin)

    def test_pilot_and_gunner_use_separate_exact_native_evidence(self):
        telemetry = frame(actor(0, mounted=True, vehicle=vars(PILOT)),
                          actor(1, boarding_target_valid=True,
                                boarding_target=dict(vars(GUNNER), occupant_id=0, selection_flip=25)))
        pilot = observe_seat(telemetry, PILOT, at_flip=25)
        self.assertEqual((pilot.occupancy, pilot.occupant_slot, pilot.occupant_life), ("occupied", 0, (0x40000, 0, 0, 0, 1)))
        self.assertEqual(observe_seat(telemetry, GUNNER, at_flip=25).occupancy, "vacant")
        self.assertEqual(observe_seat(telemetry, GUNNER, at_flip=26).occupancy, "unknown")
        telemetry["players"][1] = actor(1, mounted=True, vehicle=vars(GUNNER))
        self.assertEqual(observe_seat(telemetry, GUNNER, at_flip=25).occupant_slot, 1)

    def test_missing_stale_and_contradictory_evidence_stays_unknown(self):
        self.assertEqual(observe_seat(frame(actor(0)), PILOT, at_flip=25).occupancy, "unknown")
        target = dict(vars(PILOT), occupant_id=0, selection_flip=25)
        telemetry = frame(actor(0, mounted=True, vehicle=vars(PILOT)),
                          actor(1, boarding_target_valid=True, boarding_target=target))
        self.assertEqual(observe_seat(telemetry, PILOT, at_flip=25).occupancy, "unknown")
        unbound_mount = deepcopy(telemetry)
        unbound_mount["players"][0]["life_epoch"] = None
        self.assertEqual(observe_seat(unbound_mount, PILOT, at_flip=25).occupancy, "unknown")
        contradictory = deepcopy(telemetry)
        contradictory["players"][0]["mounted"] = False
        contradictory["players"][1]["boarding_target"]["selection_flip"] -= 1
        self.assertEqual(observe_seat(contradictory, PILOT, at_flip=25).occupancy, "unknown")

    def test_same_pointer_with_different_identity_blocks_vacancy_and_occupancy(self):
        exact = dict(vars(PILOT), occupant_id=0, selection_flip=25)
        for key, value in (("model_id", 65), ("entity_id", 18), ("vehicle_id", 0x33000), ("role", 2)):
            conflict = {**vars(PILOT), key: value}
            mounted_conflict = actor(1, mounted=True, vehicle=conflict)
            selected_conflict = actor(1, boarding_target_valid=True,
                                      boarding_target=dict(conflict, selection_flip=25, occupant_id=0))
            for other in (mounted_conflict, selected_conflict):
                with self.subTest(wrong_field=key, mounted=other["mounted"]):
                    vacant = actor(0, boarding_target_valid=True, boarding_target=exact)
                    occupied = actor(0, mounted=True, vehicle=vars(PILOT))
                    self.assertEqual(observe_seat(frame(vacant, other), PILOT, at_flip=25).occupancy, "unknown")
                    self.assertEqual(observe_seat(frame(occupied, other), PILOT, at_flip=25).occupancy, "unknown")

        occupied_selection = actor(1, boarding_target_valid=True, boarding_target=dict(exact, occupant_id=0x50000))
        vacant_selection = actor(0, boarding_target_valid=True, boarding_target=exact)
        self.assertEqual(observe_seat(frame(vacant_selection, occupied_selection), PILOT, at_flip=25).occupancy, "unknown")

    def test_raw_pointer_claim_without_mounted_flag_blocks_larger_rosters(self):
        exact = dict(vars(PILOT), occupant_id=0, selection_flip=25)
        vacant = actor(0, boarding_target_valid=True, boarding_target=exact)
        occupied = actor(0, mounted=True, vehicle=vars(PILOT))
        for reported in (None, False):
            low = actor(2, mounted=reported, vehicle=dict(vars(PILOT), entity_id=77))
            high = actor(3, mounted=reported, vehicle=vars(PILOT))
            for claimant in (vacant, occupied):
                with self.subTest(reported=reported, expected_case=claimant["mounted"]):
                    sample3 = frame(claimant, actor(1), low)
                    sample4 = frame(claimant, actor(1), actor(2), high)
                    self.assertEqual(observe_seat(sample3, PILOT, at_flip=25).occupancy, "unknown")
                    self.assertEqual(observe_seat(sample4, PILOT, at_flip=25).occupancy, "unknown")


if __name__ == "__main__":
    unittest.main()
