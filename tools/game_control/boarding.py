"""Verify a single ordinary aircraft boarding attempt from saved local evidence.

The run owner binds the observer and native pad log to the receipt and supplies
verified round bounds. Raw schema-1 observer output may lack run and round tags.
Only dense observer captures and logged native pad admissions can qualify.
"""

import argparse
from dataclasses import asdict, dataclass
import json
from math import isfinite
from pathlib import Path
import re

from .native_events import RoundBounds
from .observe import native_records
from .pad import INVALID, NEUTRAL, PRESS, PadCommand


MAX_PRE_ADMISSION_FLIPS = 8
MAX_ATTEMPT_FLIPS = 180
BOARDING_FLIP = re.compile(rb"\[boarding-flip\] (\d+) at (\d+) us")
BOARDING_BUTTONS = ("SQUARE", "CIRCLE")


def _uint(value, maximum=None):
    return type(value) is int and value >= 0 and (maximum is None or value <= maximum)


def _address(value):
    return _uint(value, 0x7FFE0000) and value >= 0x10000 and value % 4 == 0


def _same(left, right):
    return type(left) is type(right) and left == right


@dataclass(frozen=True)
class PilotSeat:
    vehicle_id: int
    entity_id: int
    seat_id: int
    model_id: int

    def __post_init__(self):
        if (not _address(self.vehicle_id) or not _address(self.seat_id)
                or not _uint(self.entity_id, 0xFFFE)
                or type(self.model_id) is not int or self.model_id not in (64, 65)):
            raise ValueError("expected a native Warhawk or Nemesis pilot-seat identity")


@dataclass(frozen=True)
class BoardingAttempt:
    """Local runner receipt; offsets are bytes from PadReceipt and PadAck.

    ``expected_target`` is a caller declaration. Keep separate pre-action
    evidence when prior intent matters. A selector-derived target is evaluated
    separately.
    Declare ``expected_button`` from the control profile or planned test before
    issuing the command. The verified admission says which control was pressed.
    """

    run: str | int
    round: str | int
    slot: int
    receipt_port: int
    pre_flip: int
    through_flip: int
    receipt_log_offset: int
    ack_log_offset: int
    command: str
    expected_button: str
    expected_target: PilotSeat | None = None
    hold_until_flip: int | None = None

    def __post_init__(self):
        if not _uint(self.slot, 1) or not _uint(self.receipt_port, 3):
            raise ValueError("expected a zero-based local slot and PadReceipt port")
        if (not _uint(self.pre_flip) or self.pre_flip == 0 or not _uint(self.through_flip)
                or not 2 <= self.through_flip - self.pre_flip <= MAX_ATTEMPT_FLIPS):
            raise ValueError("expected a bounded observer interval with pre- and post-action samples")
        if not (_uint(self.receipt_log_offset) and _uint(self.ack_log_offset)
                and self.receipt_log_offset <= self.ack_log_offset):
            raise ValueError("invalid native pad receipt offsets")
        command = PadCommand.from_line(self.command)
        if (self.expected_button not in BOARDING_BUTTONS or command.buttons != (self.expected_button,)
                or command.sticks not in (None, NEUTRAL)):
            raise ValueError("expected only the independently declared SQUARE or CIRCLE command")
        if self.expected_target is not None and not isinstance(self.expected_target, PilotSeat):
            raise ValueError("expected_target must be a PilotSeat")
        if self.hold_until_flip is not None and (not _uint(self.hold_until_flip, self.through_flip)
                                                or self.hold_until_flip <= self.pre_flip):
            raise ValueError("requested pilot hold must end within the post-action observer window")


@dataclass(frozen=True)
class BoardingResult:
    """`boarded` matches the caller-declared seat; `native_boarded` matches native selection.

    `occupied` means a known pilot remained in the seat throughout the window.
    `stayed_on_foot` means the admitted action was followed by an unmounted
    actor throughout the complete evidence interval.
    """

    outcome: str
    reason: str
    target: PilotSeat | None = None
    admission_after_flip: int | None = None
    confirmed_flip: int | None = None
    entered_flip: int | None = None
    confirmed_until: int | None = None
    requested_hold_met: bool | None = None
    admitted_button: str | None = None


def _pilot_seat(value):
    if not isinstance(value, dict) or not _same(value.get("role"), 0):
        return None
    try:
        return PilotSeat(*(value.get(key) for key in ("vehicle_id", "entity_id", "seat_id", "model_id")))
    except ValueError:
        return None


def _vacant_target(player, flip):
    target = player.get("boarding_target")
    if (player.get("boarding_target_valid") is True and isinstance(target, dict)
            and _same(target.get("selection_flip"), flip) and _same(target.get("occupant_id"), 0)):
        return _pilot_seat(target)
    return None


def _life(player):
    hp = player.get("health")
    if (player.get("state") == "present" and player.get("alive") is True
            and type(hp) in (int, float) and 0 < hp <= 1e6 and isfinite(hp)
            and _address(player.get("pawn_id")) and _uint(player.get("network_slot"), 31)
            and _uint(player.get("pad_port"), 3) and _uint(player.get("deaths"))
            and _uint(player.get("life_epoch")) and player["life_epoch"] > 0):
        return (player["pawn_id"], player["network_slot"], player["pad_port"],
                player["deaths"], player["life_epoch"])
    return None


def _roster(frame):
    players = frame.get("players")
    if not isinstance(players, list) or any(not isinstance(p, dict) or not _uint(p.get("slot"), 3) for p in players):
        return {}
    roster = {p["slot"]: p for p in players}
    pawns = [p["pawn_id"] for p in players if _address(p.get("pawn_id"))]
    networks = [p["network_slot"] for p in players if _uint(p.get("network_slot"), 31)]
    pads = [p["pad_port"] for p in players if _uint(p.get("pad_port"), 3)]
    if (len(players) != 2 or set(roster) != {0, 1}
            or any(len(values) != len(set(values)) for values in (pawns, networks, pads))):
        return {}
    return roster


def _frames(records, attempt):
    first = attempt.pre_flip - 1
    frames = []
    previous_flip = previous_seq = -1
    game_ms = first_game_ms = mode = clock = None
    for row in records:
        if not isinstance(row, dict) or not _same(row.get("schema"), 1):
            raise ValueError("invalid native observer schema")
        flip, seq = row.get("flip"), row.get("seq")
        if not _uint(flip) or not _uint(seq) or flip < previous_flip or seq <= previous_seq:
            raise ValueError("native observer records must be in flip and sequence order")
        if "run" in row and not _same(row["run"], attempt.run):
            raise ValueError("native observer belongs to another run")
        if flip > attempt.through_flip:
            break
        had_gap = previous_flip >= first and seq != previous_seq + 1
        previous_flip, previous_seq = flip, seq
        if flip < first:
            continue
        if ("round" in row and not _same(row["round"], attempt.round)) or had_gap:
            return []
        if row.get("kind") != "sample":
            continue
        time = row.get("game_ms")
        current_clock = row.get("monotonic_us")
        current_mode = row.get("match_mode")
        if (flip != first + len(frames) or row.get("round_live") is not True
                or not _same(row.get("round_phase"), 11)
                or not _uint(time) or (game_ms is not None and time < game_ms)
                or not _uint(current_clock) or (clock is not None and current_clock <= clock)
                or not _uint(current_mode) or (mode is not None and mode != current_mode)):
            return []
        if first_game_ms is None:
            first_game_ms = time
        game_ms, mode, clock = time, current_mode, current_clock
        frames.append((_roster(row), clock))
    if len(frames) != attempt.through_flip - first + 1 or game_ms <= first_game_ms:
        return []
    return frames


def _admission_after_flip(log, attempt, clocks):
    """Require the exact byte-offset native ACK between adjacent guest flips.

    Return the append anchor and the earliest competing command on the same port.
    """
    command = PadCommand.from_line(attempt.command)
    port = attempt.receipt_port
    log.seek(0)
    previous = previous_clock = after = competing = published = None
    have_next = False
    markers = 0
    while (line := log.readline()):
        offset = log.tell() - len(line)
        if not line.endswith(b"\n"):
            break
        if offset <= attempt.receipt_log_offset < log.tell():
            published = previous
            if (published is None or not attempt.pre_flip - 1 <= published
                    <= attempt.pre_flip + MAX_PRE_ADMISSION_FLIPS):
                return None
        content = line.strip()
        if match := BOARDING_FLIP.fullmatch(content):
            flip, clock = int(match[1]), int(match[2])
            if previous is not None and (flip <= previous or clock <= previous_clock):
                return None
            if flip in clocks:
                if clock != clocks[flip]:
                    return None
                markers += 1
            if after is not None and not have_next:
                if flip != after + 1:
                    return None
                have_next = True
            if flip > attempt.through_flip:
                break
            previous, previous_clock = flip, clock
        if offset == attempt.ack_log_offset:
            match = PRESS.fullmatch(content)
            if (not match or (int(match[1], 16), int(match[2]), int(match[3]))
                    != (command.mask, port, command.reports) or published is None or previous is None
                    or not attempt.pre_flip <= previous < attempt.through_flip
                    or previous - attempt.pre_flip > MAX_PRE_ADMISSION_FLIPS):
                return None
            after = previous
        elif previous is not None and (previous >= attempt.pre_flip or log.tell() > attempt.receipt_log_offset):
            press, invalid = PRESS.fullmatch(content), INVALID.fullmatch(content)
            if ((press and int(press[2]) == port) or (invalid and int(invalid[1]) == port)):
                if after is None:
                    return None
                if competing is None:
                    competing = previous
    return (after, competing) if have_next and markers == len(clocks) else None


def _on_foot(player):
    return player.get("mounted") is False and "vehicle" in player and player["vehicle"] is None


def _seat_holders(roster, target, attempting_slot):
    return [(slot, player) for slot, player in roster.items() if slot != attempting_slot
            and isinstance(player.get("vehicle"), dict)
            and _same(player["vehicle"].get("seat_id"), target.seat_id)]


def _occupant(roster, target, attempting_slot):
    holders = _seat_holders(roster, target, attempting_slot)
    if len(holders) == 1:
        slot, player = holders[0]
        life = _life(player)
        if life is not None and player.get("mounted") is True and _pilot_seat(player["vehicle"]) == target:
            return slot, life
    return None


def verify_boarding(records, pad_log, attempt, bounds):
    """Evaluate saved schema-1 JSONL records and the original binary native log.

    Pre- and post-action observations are reconstructed from raw samples. The
    return value covers the supplied finite interval. A pad ACK alone cannot
    establish boarding or successful consumption of all requested reports.
    """
    if (not _same(attempt.run, bounds.run) or not _same(attempt.round, bounds.round_id)
            or attempt.pre_flip - 1 < bounds.start_flip
            or (bounds.end_flip is not None and attempt.through_flip >= bounds.end_flip)):
        return BoardingResult("unknown", "attempt is outside the verified round")
    samples = _frames(records, attempt)
    if not samples:
        return BoardingResult("unknown", "observer gap or round change")
    first = attempt.pre_flip - 1
    frames, clocks = zip(*samples)
    actors = [roster.get(attempt.slot, {}) for roster in frames]
    life = _life(actors[0])
    if life is None or any(_life(actor) != life for actor in actors[1:]):
        return BoardingResult("unknown", "local actor identity or life changed")
    if life[2] != attempt.receipt_port:
        return BoardingResult("unknown", "native actor pad port differs from receipt")
    admission = _admission_after_flip(pad_log, attempt, dict(enumerate(clocks, first)))
    if admission is None:
        return BoardingResult("unknown", "native acknowledgement of the declared button is missing or ambiguous")
    after, competing = admission
    button = attempt.expected_button
    through = attempt.through_flip if competing is None else min(attempt.through_flip, competing)

    pre_count = after - first + 1
    before = actors[:pre_count]
    if not all(_on_foot(actor) for actor in before):
        return BoardingResult("unknown", "pre-action actor is not verified on foot", admission_after_flip=after,
                              admitted_button=button)
    planned = attempt.expected_target
    target = _vacant_target(before[0], first)
    if (target is not None and (planned is None or planned == target)
            and all(_vacant_target(actor, flip) == target for flip, actor in enumerate(before, first))
            and not any(_seat_holders(roster, target, attempt.slot) for roster in frames[:pre_count])):
        entered = confirmed_until = None
        for flip, actor in enumerate(actors[pre_count:], after + 1):
            if actor.get("mounted") is True and _pilot_seat(actor.get("vehicle")) == target:
                if (_seat_holders(frames[flip - first], target, attempt.slot)
                        or flip > through and (entered is None or entered == confirmed_until)):
                    break
                if entered is None:
                    entered = flip
                confirmed_until = flip
            elif entered is not None or not _on_foot(actor):
                break
        if entered is not None and confirmed_until > entered:
            outcome = "native_boarded" if planned is None else "boarded"
            source = "native-selected" if planned is None else "caller-declared"
            hold = None if attempt.hold_until_flip is None else entered <= attempt.hold_until_flip <= confirmed_until
            return BoardingResult(outcome, f"the actor entered the {source} vacant pilot seat", target, after,
                                  entered + 1, entered, confirmed_until, hold, button)
        if through == attempt.through_flip and through >= after + 2 and all(_on_foot(actor) for actor in actors):
            return BoardingResult("stayed_on_foot", "the actor stayed on foot throughout the observed interval",
                                  target, after, through, confirmed_until=through, admitted_button=button,
                                  requested_hold_met=None if attempt.hold_until_flip is None else False)
        return BoardingResult("unknown", "no continuous exact pilot-seat transition", target, after,
                              admitted_button=button)

    if planned is not None and through == attempt.through_flip and all(_on_foot(actor) for actor in actors):
        occupant = _occupant(frames[0], planned, attempt.slot)
        if (occupant is not None and not any(_vacant_target(actor, flip) == planned
                                            for flip, actor in enumerate(actors, first))
                and all(_occupant(frame, planned, attempt.slot) == occupant for frame in frames[1:])):
            return BoardingResult("occupied", "the same pilot kept the intended seat while the actor stayed on foot",
                                  planned, after, attempt.through_flip, confirmed_until=attempt.through_flip,
                                  requested_hold_met=None if attempt.hold_until_flip is None else False,
                                  admitted_button=button)
    return BoardingResult("unknown", "pre-action vacant pilot seat is unproved", planned, after,
                          admitted_button=button)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("observer", type=Path, help="schema-1 native observer JSONL")
    parser.add_argument("native_log", type=Path, help="original byte-addressed game log")
    parser.add_argument("receipt", type=Path, help="JSON object matching BoardingAttempt")
    parser.add_argument("--round-start-flip", type=int, required=True)
    parser.add_argument("--round-end-flip", type=int)
    parser.add_argument("--expected-button", choices=BOARDING_BUTTONS,
                        help="independently declared action button for an archived receipt")
    args = parser.parse_args(argv)
    try:
        receipt = json.loads(args.receipt.read_text(encoding="utf-8"))
        if args.expected_button is not None and receipt.setdefault("expected_button", args.expected_button) != args.expected_button:
            raise ValueError("expected button disagrees with the receipt")
        if receipt.get("expected_target") is not None:
            receipt["expected_target"] = PilotSeat(**receipt["expected_target"])
        attempt = BoardingAttempt(**receipt)
        bounds = RoundBounds(attempt.run, attempt.round, args.round_start_flip, args.round_end_flip)
        with args.observer.open(encoding="utf-8") as observer, args.native_log.open("rb") as log:
            result = verify_boarding(native_records(observer), log, attempt, bounds)
    except (AttributeError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(asdict(result), sort_keys=True))
    return 2 if result.outcome in ("unknown", "stayed_on_foot") or result.requested_hold_met is False else 0


if __name__ == "__main__":
    raise SystemExit(main())
