"""Synthetic mailbox checks and optional replay of a saved native run."""

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from tools.game_control.pad import (
    MAX_REPORTS, PRESS, PadBusy, PadCommand, PadError, PadTransport,
    _writer_lock, harness_manifest, harness_writer,
)


class PadTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.pad_root = self.root / "private pads"
        self.pad_root.mkdir()
        self.pads = tuple(self.pad_root / name for name in ("player1.txt", "player2.txt"))
        for path in self.pads:
            path.touch()
        self.log = self.root / "native.log"
        self.log.touch()
        self.manifest = self.root / "run.json"
        self.record = {
            "format": 1, "run_id": 220, "pad_root": self.pad_root.name,
            "pad_files": {"PAD_FILE": self.pads[0].name, "PAD_FILE_2": self.pads[1].name},
            "loopback_ip": "127.0.0.2", "game_log": self.log.name,
            "pad_writer": "game-control",
        }
        self.transport = self.bind()
        self.cross = PadCommand(("cross",), 4)

    def bind(self, **kwargs):
        self.manifest.write_text(json.dumps(self.record), encoding="utf-8")
        return PadTransport.from_manifest(self.manifest, **kwargs)

    def append(self, line):
        with self.log.open("ab") as stream:
            stream.write(line)

    def admit(self, slot, command):
        self.append(f"[cellPad] PAD_FILE press 0x{command.mask:04X} port {slot} reports {command.reports}\n".encode())
        self.pads[slot].write_bytes(b"")

    def test_commands_and_legacy_driver(self):
        self.assertEqual(self.cross.line(), "0x4000 4")
        self.assertEqual(PadCommand(("L1", "R2"), 30, (128, 0, 255, 128)).line(), "0x0600 30 128 0 255 128")
        self.assertEqual(PadCommand.neutral().line(), "0 1 128 128 128 128")
        self.assertEqual(PadCommand.from_line("0x4000").line(), "0x4000 40")
        self.assertEqual(PadCommand.from_line("0x0240 010").line(), "0x0240 8")
        for args in (
            {"buttons": "CROSS"}, {"buttons": ("CROSS", "cross")}, {"buttons": ("PS",)},
            {"buttons": ("CROSS&pause",)}, {"buttons": ("CROSS",), "reports": True},
            {"buttons": ("CROSS",), "reports": MAX_REPORTS + 1}, {"sticks": (0, -1, 255, 1)},
            {"sticks": (128.0, 128, 128, 128)},
        ):
            with self.subTest(args=args), self.assertRaises(ValueError):
                PadCommand(**args)
        for line in ("0009 4", "0 1", "0x10000 1", "0x4000 8\n0x1", "0x4000 0", "0 2 0 0 0"):
            with self.subTest(line=line), self.assertRaises(ValueError):
                PadCommand.from_line(line)

    def test_plan_slot_and_scope_do_not_write(self):
        before = tuple(self.pad_root.iterdir())
        plan = self.transport.plan(1, self.cross)
        self.assertEqual(plan["pad_env"], "PAD_FILE_2")
        self.assertEqual(plan["mailbox"], str(self.pads[1]))
        self.assertEqual(plan["line"], "0x4000 4")
        self.assertEqual(tuple(self.pad_root.iterdir()), before)
        self.assertEqual(self.pads[1].read_bytes(), b"")
        for slot in (-1, 2, True):
            with self.subTest(slot=slot), self.assertRaises(ValueError):
                self.transport.plan(slot, self.cross)

    def test_manifest_rejects_external_online_and_duplicate_paths(self):
        for address in ("192.0.2.1", 2130706433, "::1", None):
            self.record["loopback_ip"] = address
            with self.subTest(address=address), self.assertRaises(ValueError):
                self.bind()
        self.record["loopback_ip"] = "127.0.0.2"
        self.record["pad_files"]["PAD_FILE_2"] = self.pads[0].name
        with self.assertRaises(ValueError):
            self.bind()
        external = self.root / "other.txt"
        external.touch()
        self.record["pad_files"]["PAD_FILE_2"] = str(external)
        with self.assertRaises(ValueError):
            self.bind()

    def test_preserves_pending_bytes_and_other_slot(self):
        existing = b"0x0200 13"
        self.pads[0].write_bytes(existing)
        with self.assertRaises(PadBusy):
            self.transport.publish(0, self.cross)
        receipt = self.transport.publish(1, self.cross)
        self.assertEqual(receipt.slot, 1)
        self.assertEqual(self.pads[0].read_bytes(), existing)
        self.assertEqual(self.pads[1].read_bytes(), b"0x4000 4")

    def test_manifest_edit_or_removal_revokes_publication(self):
        earlier = self.transport
        self.record["pad_writer"] = "harness"
        current = self.bind()
        with self.assertRaisesRegex(PadError, "changed"):
            earlier.publish(0, self.cross)
        with self.assertRaisesRegex(PadError, "belongs to the harness"):
            current.publish(0, self.cross)
        self.manifest.unlink()
        with self.assertRaisesRegex(PadError, "no longer available"):
            earlier.publish(0, self.cross)
        self.assertEqual(self.pads[0].read_bytes(), b"")

    def test_writer_lock_excludes_another_process(self):
        program = (
            "import sys; from tools.game_control.pad import PadTransport, PadCommand, PadBusy\n"
            "try: PadTransport.from_manifest(sys.argv[1]).publish(0, PadCommand(('CROSS',), 4))\n"
            "except PadBusy: sys.exit(17)\n"
        )
        with _writer_lock(self.pads[0]):
            result = subprocess.run([sys.executable, "-B", "-c", program, str(self.manifest)],
                                    cwd=Path(__file__).resolve().parents[2], capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 17, result.stderr.decode(errors="replace"))
        self.assertEqual(self.pads[0].read_bytes(), b"")
        self.transport.publish(0, self.cross)

    def test_ack_requires_fresh_matching_log_and_mailbox_drain(self):
        self.admit(1, self.cross)
        receipt = self.transport.publish(1, self.cross)
        self.admit(0, self.cross)
        self.append(b"[cellPad] PAD_FILE press 0x4000 port 1 reports 5\n")
        with self.assertRaises(TimeoutError):
            self.transport.wait_for_ack(receipt, timeout=0.05)
        self.append(b"[cellPad] PAD_FILE press 0x4000 port 1 reports 4\r\n")
        with self.assertRaises(TimeoutError):
            self.transport.wait_for_ack(receipt, timeout=0.05)
        self.assertEqual(self.pads[1].read_bytes(), b"0x4000 4")
        self.pads[1].write_bytes(b"")
        self.assertEqual(self.transport.wait_for_ack(receipt, timeout=0.2).status, "admitted")

    def test_ack_remains_available_after_next_publish(self):
        first = self.transport.publish(0, self.cross)
        self.admit(0, self.cross)
        next_command = PadCommand(("CIRCLE",), 4)
        self.transport.publish(0, next_command)
        self.assertEqual(self.transport.wait_for_ack(first, timeout=0.2).status, "admitted")
        self.assertEqual(self.pads[0].read_bytes(), b"0x2000 4")

    def test_send_with_partial_native_line_then_drain(self):
        def consume():
            deadline = time.monotonic() + 1
            while not self.pads[0].stat().st_size and time.monotonic() < deadline:
                time.sleep(0.005)
            self.append(b"[cellPad] PAD_FILE press 0x4000 port 0")
            time.sleep(0.035)
            self.append(b" reports 4\n")
            time.sleep(0.035)
            self.pads[0].write_bytes(b"")

        worker = threading.Thread(target=consume)
        worker.start()
        try:
            self.assertEqual(self.transport.send(0, self.cross, timeout=1).status, "admitted")
        finally:
            worker.join(timeout=2)

    def test_runtime_rejection_and_log_truncation(self):
        receipt = self.transport.publish(0, self.cross)
        self.append(b"[cellPad] PAD_FILE invalid command on port 0\n")
        with self.assertRaisesRegex(PadError, "rejected"):
            self.transport.wait_for_ack(receipt, timeout=0.2)
        self.pads[0].write_bytes(b"")
        second = self.transport.publish(0, self.cross)
        self.log.write_bytes(b"")
        with self.assertRaisesRegex(PadError, "truncated"):
            self.transport.wait_for_ack(second, timeout=0.2)

    def test_harness_ownership_and_existing_writer_bridge(self):
        environment = [
            "PS3_NET_LOOPBACK=1", "PS3_NET_LOOPBACK_IP=127.0.0.3",
            f"PAD_FILE={self.pads[0]}", f"PAD_FILE_2={self.pads[1]}",
        ]
        self.record = harness_manifest(220, environment, self.pad_root, self.log)
        unowned = self.bind()
        with self.assertRaisesRegex(PadError, "belongs to the harness"):
            unowned.publish(1, self.cross)
        with self.assertRaises(ValueError):
            harness_manifest(220, environment + ["PS3_NET_ONLINE=1"], self.pad_root, self.log)
        ready = False
        calls = []

        def emit(port, line, why):
            calls.append((port, line, why))
            self.pads[port - 1].write_text(line, encoding="ascii")

        owned = self.bind(writer=harness_writer(emit, lambda: ready))
        with self.assertRaises(PadBusy):
            owned.publish(1, self.cross)
        self.assertEqual(calls, [])
        ready = True
        receipt = owned.publish(1, self.cross)
        self.assertEqual(calls, [(2, "0x4000 4", "game-control API")])
        self.admit(1, self.cross)
        self.assertEqual(owned.wait_for_ack(receipt, timeout=0.2).status, "admitted")

    def test_invalid_timeout_leaves_pad_empty(self):
        for timeout in (0, 61, True, float("inf")):
            with self.subTest(timeout=timeout), self.assertRaises(ValueError):
                self.transport.send(0, self.cross, timeout=timeout)
        self.assertEqual(self.pads[0].read_bytes(), b"")


def replay(route_log: Path, game_log: Path) -> int:
    """Replay saved actions and ordered native admissions through scratch mailboxes."""
    actions = re.compile(r"\bACTION port ([1-4]): '([^']+)'")
    expected = []
    admitted = {slot: [] for slot in range(4)}
    for line in route_log.read_text(encoding="utf-8", errors="replace").splitlines():
        if match := actions.search(line):
            command = PadCommand.from_line(match[2])
            converted = PadCommand.from_line(command.line())
            if (converted.mask, converted.reports, converted.sticks) != (command.mask, command.reports, command.sticks):
                raise AssertionError("round trip changed a recorded command")
            expected.append((int(match[1]) - 1, command))
    with game_log.open("rb") as stream:
        for line in stream:
            if match := PRESS.fullmatch(line.strip()):
                admitted[int(match[2])].append(((int(match[1], 16), int(match[3])), line))
    if not expected:
        raise AssertionError("saved trace contains no supported action lines")
    native = {slot: iter(lines) for slot, lines in admitted.items()}
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        mailbox = root / "private"
        mailbox.mkdir()
        replay_log = root / "replay.log"
        replay_log.touch()
        files = {"PAD_FILE": "0.txt", **{f"PAD_FILE_{slot + 1}": f"{slot}.txt" for slot in range(1, 4)}}
        for name in files.values():
            (mailbox / name).touch()
        manifest = root / "run.json"
        manifest.write_text(json.dumps({
            "format": 1, "run_id": "saved-trace", "pad_root": mailbox.name, "pad_files": files,
            "loopback_ip": "127.0.0.2", "game_log": replay_log.name, "pad_writer": "game-control",
        }), encoding="utf-8")
        transport = PadTransport.from_manifest(manifest)
        for slot, command in expected:
            target = (command.mask, command.reports)
            line = next((text for actual, text in native[slot] if actual == target), None)
            if line is None:
                raise AssertionError(f"missing later native admission for slot {slot}: {target!r}")
            receipt = transport.publish(slot, command)
            with replay_log.open("ab") as stream:
                stream.write(line)
            receipt.mailbox.write_bytes(b"")
            transport.wait_for_ack(receipt, timeout=0.2)
    return len(expected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", nargs=2, metavar=("ROUTE_LOG", "NATIVE_LOG"), type=Path)
    args = parser.parse_args()
    if args.replay:
        print(f"Replayed {replay(*args.replay)} saved actions against native admission logs.")
    else:
        unittest.main(argv=[sys.argv[0]])
