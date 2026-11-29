import io
import json
import tempfile
import unittest
from pathlib import Path

from tools.game_control.observe import legacy_frames, native_records, snapshot


class ObservationTests(unittest.TestCase):
    def test_legacy_is_flip_scoped_and_preserves_unknowns(self):
        rows = list(legacy_frames([
            "[peekp] flip 2 0x00BBF020->0x1000+0x2D0: 00000000(0) 00000000(0) 00000000(0) 00000000(0) 3F800000(1) 40000000(2) 40400000(3)",
            "[peekp] flip 2 0x0097AD84->0x2000+0xD90: 00003000(0) 00000000(0)",
            "[peekp] flip 2 0x0097B734->0x3000+0x8C0: 3F800000(1) 40000000(2) 40400000(3)",
            "[peekp] flip 3 0x0097AD84->0x0 null",
        ]))
        p1, p2 = rows[0]["players"]
        self.assertEqual(p1["camera_eye"], [1, 2, 3])
        self.assertEqual(p1["crosshair_target"], p2["pawn_id"])
        self.assertIsNone(p2["position"])
        self.assertEqual(p2["position_candidate"], [1, 2, 3])
        self.assertIsNone(rows[1]["players"][0]["camera_eye"])
        self.assertIsNone(rows[1]["players"][0]["crosshair_target"])

    def test_vehicle_requires_matching_occupant(self):
        data = "[peekp] flip 1 0x0097AD84->0x2000+0x7D4->0x3000+0x0: " + " ".join(
            "%08X(0)" % n for n in (9, 0x4000, 0x2000, 0, 0, 0, 0, 0, 0))
        p1 = next(legacy_frames([data]))["players"][0]
        self.assertEqual(p1["seat"]["role"], "pilot")
        self.assertEqual(p1["vehicle"]["id"], 0x4000)
        mismatch = data.replace("00002000(0)", "00002800(0)")
        self.assertIsNone(next(legacy_frames([mismatch]))["players"][0]["seat"])

    def test_sentinels_never_become_positions(self):
        fill = " ".join(["BDBDBDBD(-0.0926471)"] * 7)
        p1 = next(legacy_frames([f"[peekp] flip 1 0x00BBF020->0x1000+0x2D0: {fill}"]))["players"][0]
        self.assertIsNone(p1["camera_eye"])

    def test_native_partial_record_and_as_of_selection(self):
        first = {"schema": 1, "flip": 4, "players": []}
        second = dict(first, flip=7)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.jsonl"
            path.write_text(json.dumps(first) + "\n" + json.dumps(second) + '\n{"sch', encoding="utf-8")
            self.assertEqual(snapshot(path), second)
            self.assertEqual(snapshot(path, at_flip=5), first)
            self.assertIsNone(snapshot(path, at_flip=1))
        with self.assertRaises(ValueError):
            list(native_records(io.StringIO("broken\n")))
