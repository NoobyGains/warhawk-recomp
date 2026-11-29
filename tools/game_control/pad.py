"""Local PS3 PAD_FILE transport for an explicitly bound, managed run.

The mailbox is one pending command per port. A native press line and a drained
mailbox prove admission only. The runtime counts positive guest reports and
offers no acknowledgement of hold completion or of an in-game effect.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import stat
import tempfile
import time
from typing import Callable


PAD_ENV = ("PAD_FILE", "PAD_FILE_2", "PAD_FILE_3", "PAD_FILE_4")
BUTTONS = (
    "SELECT", "L3", "R3", "START", "UP", "RIGHT", "DOWN", "LEFT",
    "L2", "R2", "L1", "R1", "TRIANGLE", "CIRCLE", "CROSS", "SQUARE",
)
BUTTON_MASK = {name: 1 << bit for bit, name in enumerate(BUTTONS)}
MAX_REPORTS = 600
NEUTRAL = (128, 128, 128, 128)
PRESS = re.compile(rb"\[cellPad\] PAD_FILE press 0x([0-9a-fA-F]{4}) port ([0-3]) reports ([0-9]+)")
INVALID = re.compile(rb"\[cellPad\] PAD_FILE invalid command on port ([0-3])")
_NUMBER = re.compile(r"(?:0[xX][0-9a-fA-F]+|0[0-7]*|[1-9][0-9]*)")


class PadError(RuntimeError):
    """A managed pad cannot safely complete the operation."""


class PadBusy(PadError):
    """Another writer has the lock or the mailbox holds pending input."""


@dataclass(frozen=True)
class PadCommand:
    """Digital buttons and optional unsigned lx, ly, rx, ry (neutral 128)."""

    buttons: tuple[str, ...] = ()
    reports: int = 1
    sticks: tuple[int, int, int, int] | None = None

    def __post_init__(self):
        if type(self.reports) is not int or not 1 <= self.reports <= MAX_REPORTS:
            raise ValueError(f"reports must be an integer from 1 to {MAX_REPORTS}")
        if not isinstance(self.buttons, (tuple, list)):
            raise ValueError("buttons must be a sequence of named controller buttons")
        if any(not isinstance(name, str) or name.upper() not in BUTTON_MASK for name in self.buttons):
            raise ValueError(f"unknown controller button in {self.buttons!r}")
        names = tuple(name.upper() for name in self.buttons)
        if len(set(names)) != len(names):
            raise ValueError("duplicate controller button")
        object.__setattr__(self, "buttons", names)
        if self.sticks is not None:
            if not isinstance(self.sticks, (list, tuple)) or len(self.sticks) != 4 or any(
                type(value) is not int or not 0 <= value <= 255 for value in self.sticks
            ):
                raise ValueError("sticks must contain four integer bytes in lx, ly, rx, ry order")
            object.__setattr__(self, "sticks", tuple(self.sticks))
        elif not names:
            raise ValueError("button-only commands require a button. Use neutral() to center the sticks")

    @property
    def mask(self) -> int:
        return sum(BUTTON_MASK[name] for name in self.buttons)

    def line(self) -> str:
        mask = f"0x{self.mask:04X}" if self.mask else "0"
        fields = (mask, self.reports, *(self.sticks or ()))
        return " ".join(map(str, fields))

    @classmethod
    def neutral(cls, reports: int = 1) -> PadCommand:
        return cls(reports=reports, sticks=NEUTRAL)

    @classmethod
    def from_line(cls, line: str) -> PadCommand:
        """Validate an existing driver line before publishing through this transport."""
        if not isinstance(line, str) or len(line) > 127 or "\r" in line or "\n" in line:
            raise ValueError("expected one PAD_FILE command line")
        fields = line.split()
        if len(fields) not in (1, 2, 6) or any(not _NUMBER.fullmatch(field) for field in fields):
            raise ValueError("expected mask, optional reports, and optional four stick bytes")
        values = [int(field, 16 if field.lower().startswith("0x") else
                      8 if field.startswith("0") else 10) for field in fields]
        mask = values[0]
        if mask > 0xFFFF:
            raise ValueError("button mask is outside the ordinary 16-bit pad report")
        buttons = tuple(name for name in BUTTONS if mask & BUTTON_MASK[name])
        return cls(buttons, values[1] if len(values) > 1 else 40, tuple(values[2:]) or None)


@dataclass(frozen=True)
class PadReceipt:
    run_id: str
    slot: int
    command: PadCommand
    mailbox: Path
    game_log: Path
    log_identity: tuple[int, int]
    log_offset: int
    mailbox_identity: tuple[int, int]


@dataclass(frozen=True)
class PadAck:
    receipt: PadReceipt
    log_offset: int
    status: str = "admitted"


def _identity(info: os.stat_result) -> tuple[int, int]:
    return info.st_dev, info.st_ino


def _path(base: Path, value: object) -> Path:
    if not isinstance(value, str) or not value:
        raise ValueError("run manifests require nonempty path strings")
    return (base / value).resolve(strict=True)


def _mailbox_stat(path: Path) -> os.stat_result:
    result = path.stat(follow_symlinks=False)
    if not stat.S_ISREG(result.st_mode) or result.st_nlink != 1:
        raise PadError(f"mailbox must be a private regular file: {path}")
    return result


def _loopback(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("managed run requires an IPv4 loopback address")
    address = ipaddress.IPv4Address(value)
    if not address.is_loopback:
        raise ValueError("managed run requires an IPv4 loopback address")
    return str(address)


def harness_manifest(run_id: str | int, environment: list[str], pad_root: Path, game_log: Path) -> dict:
    """Translate the integration runner's environment list without transferring its ownership."""
    settings = {}
    for setting in environment:
        key, separator, value = setting.partition("=")
        if not separator or key in settings:
            raise ValueError("runner environment requires unique NAME=value entries")
        settings[key] = value
    if settings.get("PS3_NET_LOOPBACK") != "1" or settings.get("PS3_NET_ONLINE") not in (None, "", "0"):
        raise ValueError("runner must be offline in loopback mode")
    return {
        "format": 1,
        "run_id": run_id,
        "pad_root": str(Path(pad_root).resolve(strict=True)),
        "pad_files": {key: settings[key] for key in PAD_ENV if settings.get(key)},
        "loopback_ip": _loopback(settings.get("PS3_NET_LOOPBACK_IP")),
        "game_log": str(Path(game_log).resolve(strict=True)),
        "pad_writer": "harness",
    }


def harness_writer(emit: Callable[[int, str, str], None], ready: Callable[[], bool]) -> Callable[[int, PadCommand], None]:
    """Bridge to the existing one-based Driver.emit once its action window opens."""
    def write(slot: int, command: PadCommand) -> None:
        if not ready():
            raise PadBusy("the existing harness writer is outside its action window")
        emit(slot + 1, command.line(), "game-control API")
    return write


@contextmanager
def _writer_lock(mailbox: Path):
    # Keep the lock file in place. Removing it can make two writers lock different files.
    lock_path = mailbox.with_name(f".{mailbox.name}.pad-writer.lock")
    with lock_path.open("a+b") as stream:
        if os.name == "nt":
            import msvcrt
            stream.seek(0)
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as error:
                raise PadBusy(f"writer lock is unavailable for {mailbox}") from error
        else:
            import fcntl
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise PadBusy(f"writer lock is held for {mailbox}") from error
        yield


class PadTransport:
    """Bind to a manifest the runner maintains for its active lifetime.

    The runner must stop any legacy producer before transferring the writer
    role. A harness-owned run must opt in via an in-process writer bridge.
    """

    def __init__(self, manifest: Path, *, writer: Callable[[int, PadCommand], None] | None = None):
        manifest = Path(manifest).resolve(strict=True)
        self._manifest = manifest
        self._manifest_bytes = manifest.read_bytes()
        record = json.loads(self._manifest_bytes.decode("utf-8-sig"))
        if not isinstance(record, dict) or type(record.get("format")) is not int or record["format"] != 1:
            raise ValueError("expected a format 1 managed run manifest")
        run_id = record.get("run_id")
        if type(run_id) not in (str, int) or not str(run_id).strip():
            raise ValueError("managed run manifest requires run_id")
        self.run_id = str(run_id)
        self.loopback_ip = _loopback(record.get("loopback_ip"))
        self.pad_writer = record.get("pad_writer")
        if self.pad_writer not in ("game-control", "harness") or (
            writer is not None and (self.pad_writer != "harness" or not callable(writer))
        ):
            raise ValueError("invalid managed pad_writer or writer bridge")
        self._writer = writer
        self.game_log = _path(manifest.parent, record.get("game_log"))
        if not self.game_log.is_file():
            raise ValueError("managed run requires a native game log file")
        root = _path(manifest.parent, record.get("pad_root"))
        if not root.is_dir() or root == root.parent:
            raise ValueError("pad_root must be a dedicated directory")
        files = record.get("pad_files")
        if not isinstance(files, dict) or not files or set(files) - set(PAD_ENV):
            raise ValueError("pad_files must map known PAD_FILE environment names to private mailboxes")
        self._pads = {}
        for key, value in files.items():
            path = _path(root, value)
            if not path.is_relative_to(root) or path in (manifest, self.game_log) or path in self._pads.values():
                raise ValueError("managed pad files must be distinct and inside pad_root")
            _mailbox_stat(path)
            self._pads[PAD_ENV.index(key)] = path

    @classmethod
    def from_manifest(cls, path: Path, **kwargs) -> PadTransport:
        return cls(path, **kwargs)

    def _mailbox(self, slot: int) -> Path:
        if type(slot) is not int or slot not in self._pads:
            raise ValueError(f"managed run {self.run_id} has no zero-based slot {slot!r}")
        return self._pads[slot]

    def plan(self, slot: int, command: PadCommand) -> dict:
        """Describe a validated command without writing or reserving anything."""
        path = self._mailbox(slot)
        if not isinstance(command, PadCommand):
            raise TypeError("expected PadCommand")
        return {
            "run_id": self.run_id,
            "slot": slot,
            "pad_env": PAD_ENV[slot],
            "mailbox": str(path),
            "pad_writer": self.pad_writer,
            "line": command.line(),
            "reports": command.reports,
            "loopback_ip": self.loopback_ip,
        }

    def publish(self, slot: int, command: PadCommand) -> PadReceipt:
        """Queue one command. A harness bridge is synchronous and owns the native write."""
        path = self._mailbox(slot)
        self.plan(slot, command)
        if self.pad_writer == "harness" and self._writer is None:
            raise PadError("the managed run belongs to the harness; use its writer bridge")
        with _writer_lock(path):
            try:
                current_manifest = self._manifest.read_bytes()
            except OSError as error:
                raise PadError("managed run manifest is no longer available") from error
            if current_manifest != self._manifest_bytes:
                raise PadError("managed run manifest changed; explicitly rebind before publishing")
            if _mailbox_stat(path).st_size:
                raise PadBusy(f"previous input is still pending on slot {slot}")
            with self.game_log.open("rb") as stream:
                log = os.fstat(stream.fileno())
            if self._writer is None:
                self._replace_empty(path, command)
            else:
                self._writer(slot, command)
            return PadReceipt(
                self.run_id, slot, command, path, self.game_log,
                _identity(log), log.st_size, _identity(_mailbox_stat(path)),
            )

    @staticmethod
    def _replace_empty(path: Path, command: PadCommand) -> None:
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(command.line().encode("ascii"))
            deadline = time.monotonic() + 0.35
            while True:
                if _mailbox_stat(path).st_size:
                    raise PadBusy(f"mailbox acquired pending input before publish: {path}")
                try:
                    os.replace(temporary, path)
                    return
                except PermissionError as error:
                    if os.name != "nt" or time.monotonic() >= deadline:
                        raise PadError(f"could not atomically publish to {path}") from error
                    time.sleep(0.02)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def wait_for_ack(self, receipt: PadReceipt, *, timeout: float = 20.0) -> PadAck:
        """Wait for both the corresponding native log entry and mailbox drain."""
        if (receipt.run_id, receipt.game_log, receipt.mailbox) != (
            self.run_id, self.game_log, self._mailbox(receipt.slot)
        ):
            raise ValueError("receipt belongs to a different managed run")
        _validate_timeout(timeout)
        deadline = time.monotonic() + timeout
        expected = (receipt.command.mask, receipt.slot, receipt.command.reports)
        line_offset = receipt.log_offset
        acknowledged = None
        with self.game_log.open("rb") as stream:
            stream.seek(receipt.log_offset)
            while True:
                log = self.game_log.stat()
                if _identity(log) != receipt.log_identity or log.st_size < stream.tell():
                    raise PadError("native game log was replaced or truncated while waiting for acknowledgement")
                if acknowledged is None:
                    # Bound reads even if a stopped controller accumulates a large game log.
                    for _ in range(2048):
                        line_offset = stream.tell()
                        line = stream.readline(65536)
                        if not line or (len(line) < 65536 and not line.endswith(b"\n")):
                            stream.seek(line_offset)
                            break
                        line = line.strip()
                        if (match := INVALID.fullmatch(line)) and int(match[1]) == receipt.slot:
                            raise PadError(f"native runtime rejected input on slot {receipt.slot}")
                        if (match := PRESS.fullmatch(line)) and (int(match[1], 16), int(match[2]), int(match[3])) == expected:
                            acknowledged = line_offset
                            break
                mailbox = _mailbox_stat(receipt.mailbox)
                if acknowledged is not None and (mailbox.st_size == 0 or _identity(mailbox) != receipt.mailbox_identity):
                    return PadAck(receipt, acknowledged)
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"input admission is unconfirmed on slot {receipt.slot}; do not automatically retry")
                time.sleep(min(0.025, max(0.0, deadline - time.monotonic())))

    def send(self, slot: int, command: PadCommand, *, timeout: float = 20.0) -> PadAck:
        """Publish once and wait. A timeout leaves the mailbox and the game state alone."""
        _validate_timeout(timeout)
        return self.wait_for_ack(self.publish(slot, command), timeout=timeout)


def _validate_timeout(timeout: float) -> None:
    if type(timeout) not in (int, float) or not 0 < timeout <= 60 or not math.isfinite(timeout):
        raise ValueError("timeout must be a finite number of seconds in (0, 60]")
