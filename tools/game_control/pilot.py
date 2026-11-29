"""Plan aircraft inputs from a replay, or pilot the first round of an explicitly transferred run."""
import argparse
from dataclasses import replace
import json
import math
import os
from pathlib import Path
import sys
import time

from .flight import FlightPolicy, HoverCyclePolicy, from_snapshot, plan_frames
from .pad import PadTransport
from .world import load_local_world


class FlightStopped(RuntimeError):
    pass


class FirstRound:
    """Read all samples, including skipped/buffered ones. A completed first round cannot reopen."""
    def __init__(self):
        self.flip = -1
        self.seen_live = False
        self.ended = False
        self.game_ms = None
        self.sequence = 0

    def sample(self, row):
        if not isinstance(row, dict) or row.get("schema") != 1:
            raise FlightStopped("invalid native observer record")
        seq = row.get("seq")
        if type(seq) is not int or seq != self.sequence + 1:
            raise FlightStopped("observer stream must start at boot and maintain consecutive sequence numbers")
        self.sequence = seq
        if row.get("kind") != "sample":
            return False
        flip = row.get("flip")
        if type(flip) is not int or flip <= self.flip:
            raise FlightStopped("sample flips repeated or regressed")
        self.flip = flip
        live = row.get("round_live")
        if type(live) is not bool or live and row.get("round_phase") != 0x0B:
            raise FlightStopped("unknown or inconsistent native round phase")
        self.ended |= not live and self.seen_live
        if self.ended:
            raise FlightStopped("first native round ended")
        self.seen_live |= live
        if live and type(row.get("game_ms")) is int:
            if self.game_ms is not None and row["game_ms"] < self.game_ms:
                raise FlightStopped("guest round clock regressed")
            self.game_ms = row["game_ms"]
        return live


def native_rows(stream):
    """Yield newly completed lines. Leave a partially appended line for the next read."""
    while True:
        offset = stream.tell()
        line = stream.readline(65537)
        if len(line) > 65536:
            raise FlightStopped("native observer row exceeds its maximum size")
        if not line.endswith(b"\n"):
            stream.seek(offset)
            return
        yield json.loads(line)


def sample_fact(obs, decision):
    return dict(flip=obs.flip, game_s=obs.game_s, local_slot=obs.slot, pawn=obs.life,
                vehicle=obs.vehicle, role=obs.role, mode=obs.mode, position_ft=obs.chassis,
                heading_deg=obs.heading_deg, clearance_ft=obs.agl, ground_source=obs.ground_source,
                recent_wheel_contact=obs.ground_contact,
                wheel_counts=obs.wheel_counts, hull_health=obs.hull_health,
                horizontal_ft_s=decision.horizontal_ft_s, climb_ft_s=decision.climb_ft_s,
                speed_source="chassis position delta / guest clock delta",
                phase=decision.phase, reason=decision.reason)


class LivePilot:
    """Advance a single local pilot. A PadAck establishes admission, never movement."""
    def __init__(self, transport, world, slot, log, *, hover_pad=None, hover_policy=None):
        self.transport, self.world, self.slot, self.log = transport, world, slot, log
        self.hover_pad = hover_pad
        if hover_policy is not None and (hover_pad is None or not isinstance(hover_policy, HoverCyclePolicy)
                                         or hover_policy.slot != slot):
            raise ValueError("a custom hover policy needs its approved pad gate and matching local slot")
        self.policy = hover_policy or (HoverCyclePolicy(slot) if hover_pad is not None else FlightPolicy(slot))
        self.round = FirstRound()
        self.binding = None
        self.pending_until = None
        self.missing = None

    def inspect(self, row):
        if not self.round.sample(row):
            return None
        rows = [p for p in row["players"] if p.get("slot") == self.slot]
        if len(rows) != 1:
            raise FlightStopped("missing or ambiguous local player")
        player = rows[0]
        obs = from_snapshot(row, self.slot, run=self.transport.run_id, round_id=1, world=None)
        port = player.get("pad_port")
        assigned = (type(port) is int and 0 <= port <= 3
                    and sum(p.get("pad_port") == port for p in row["players"]) == 1)
        valid = (assigned and obs.role == "aircraft_pilot" and obs.chassis is not None
                 and obs.heading_deg is not None and obs.game_s is not None
                 and player.get("alive") is True and player.get("state") == "present")
        key = (obs.life, obs.vehicle, (player.get("vehicle") or {}).get("seat_id"), port)
        if self.binding is not None and (not valid or self.binding != key):
            raise FlightStopped("pilot life, vehicle, seat or pad binding lost")
        if valid and self.hover_pad is not None:
            failure = self.policy.inspect_contact(obs)
            if failure:
                raise FlightStopped(failure)
        self.missing = None if valid else (obs.role, player.get("state"), player.get("alive"), port)
        return (row, key) if valid else None

    def act(self, item):
        if item is None:
            return False
        row, key = item
        obs = from_snapshot(row, self.slot, run=self.transport.run_id, round_id=1, world=self.world)
        if self.hover_pad is not None:
            obs = replace(obs, landing_site=self.hover_pad(obs))
        if self.pending_until and (obs.flip <= self.pending_until[0] or obs.game_s < self.pending_until[1]):
            return False
        self.binding = key
        decision = self.policy.step(obs)
        fact = sample_fact(obs, decision)
        self.log(dict(kind="observation", **fact))
        motion = obs.motion()
        if motion:
            self.log(dict(kind="motion", run=obs.run, round=obs.round, flip=obs.flip, actor=obs.slot, payload=motion))
        if decision.phase == "stopped":
            raise FlightStopped(decision.reason)
        if decision.command is None:
            return False
        port = key[-1]
        self.log(dict(kind="command", flip=obs.flip, pad_port=port, line=decision.command.line()))
        ack = self.transport.send(port, decision.command, timeout=3)
        self.log(dict(kind="admission", flip=obs.flip, pad_port=port, log_offset=ack.log_offset))
        # Hold length is counted by the guest's pad reads. This is a minimum dwell, not a completion ACK.
        self.pending_until = (obs.flip, obs.game_s + max(0.25, decision.command.reports / 20))
        return True


def _inspect_new(pilot, stream):
    latest = None
    for row in native_rows(stream):
        result = pilot.inspect(row)
        if row.get("kind") == "sample":
            latest = result
    return latest


def fly(manifest, *, slot=0, timeout=180, log=print, hover_pad=None, hover_policy=None):
    """Use one prepared manifest once. No old frame can dispatch, including frames buffered during ACK."""
    manifest = Path(manifest).resolve(strict=True)
    record = json.loads(manifest.read_text(encoding="utf-8-sig"))
    transport = PadTransport.from_manifest(manifest)
    handoff = record.get("flight_handoff", {})
    if (transport.pad_writer != "game-control" or handoff.get("round") != 1
            or handoff.get("layout") != "Dogfight" or handoff.get("map_id") != "multi02"
            or handoff.get("setup_admitted") is not True):
        raise FlightStopped("requires a transferred first-round Dogfight flight manifest")
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or not 0 < timeout <= 600:
        raise ValueError("timeout must be in (0, 600] seconds")
    world = load_local_world(handoff["map_id"], load_navigation=False)
    if not world.has_collision:
        raise FlightStopped("static aircraft terrain data unavailable")
    observer = Path(handoff["observer"]).resolve(strict=True)
    ended = Path(handoff["end_marker"])
    pilot = LivePilot(transport, world, slot, log, hover_pad=hover_pad, hover_policy=hover_policy)
    claim = manifest.with_suffix(manifest.suffix + ".claimed")
    if ended.exists():
        raise FlightStopped("run already ended")
    with observer.open("rb") as stream, claim.open("x", encoding="ascii") as owner:
        owner.write(str(os.getpid()))
        owner.flush()
        identity = os.fstat(stream.fileno())
        _inspect_new(pilot, stream)
        checked = time.monotonic()
        deadline = checked + timeout
        reported = None
        while time.monotonic() < deadline:
            st = observer.stat()
            if (not os.path.samestat(identity, st) or st.st_size < stream.tell() or ended.exists()):
                raise FlightStopped("run ended or observer replaced/truncated")
            item = _inspect_new(pilot, stream)
            # A writer can keep a Windows file open without advancing mtime.
            # Consume all previous bytes and accept arrivals only within a recent polling interval.
            now = time.monotonic()
            if pilot.missing and pilot.missing != reported:
                reported = pilot.missing
                log(dict(kind="waiting_for_pilot", flip=pilot.round.flip, role=reported[0],
                         state=reported[1], alive=reported[2], pad_port=reported[3]))
            if item and now - checked <= 2:
                dispatched = pilot.act(item)
                if pilot.policy.phase == "complete":
                    outcome = "landing_then_takeoff" if hover_pad is not None else "forward_and_turn"
                    result = dict(kind="measured", outcome=outcome, flips=pilot.policy.proof)
                    log(result)
                    return result
                if dispatched:
                    _inspect_new(pilot, stream)
            checked = now
            time.sleep(0.05)
    raise FlightStopped("no completed aircraft task within the observation window")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    plan = sub.add_parser("plan")
    plan.add_argument("observer", type=Path)
    plan.add_argument("--run", required=True)
    plan.add_argument("--round", required=True, dest="round_id")
    plan.add_argument("--from-flip", type=int, required=True)
    plan.add_argument("--through-flip", type=int, required=True)
    plan.add_argument("--map", required=True, dest="map_id")
    live = sub.add_parser("live")
    live.add_argument("manifest", type=Path)
    live.add_argument("--timeout", type=float, default=180)
    for p in (plan, live):
        p.add_argument("--slot", type=int, choices=(0, 1), default=0)
    args = parser.parse_args(argv)
    def emit(row):
        print(json.dumps(row, allow_nan=False), flush=True)
    if args.mode == "live":
        fly(args.manifest, slot=args.slot, timeout=args.timeout, log=emit)
        return 0
    world = load_local_world(args.map_id, load_navigation=False)
    with args.observer.open("rb") as stream:
        for obs, decision in plan_frames(native_rows(stream), slot=args.slot, run=args.run,
                                         round_id=args.round_id, from_flip=args.from_flip,
                                         through_flip=args.through_flip, world=world):
            emit(dict(kind="plan", **sample_fact(obs, decision),
                      planned_line=decision.command.line() if decision.command else None))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, RuntimeError, TimeoutError) as error:
        print(json.dumps(dict(kind="stopped", reason=str(error))), file=sys.stderr, flush=True)
        sys.exit(2)
