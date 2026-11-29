"""Feedback-driven Warhawk flight task. Each decision requests at most one ordinary pad input.

Sequence commands through the run driver. A mailbox acknowledgement alone only proves admission.
Call step on a fresh observation after the previous input has had time to act. All lengths are
feet in the game's z-up world. Heading is degrees counterclockwise from world +x.
"""
from dataclasses import dataclass
from math import atan2, cos, degrees, dist, hypot, isclose, isfinite, radians, sin

from .boarding import PilotSeat, _life, _pilot_seat, _vacant_target
from .pad import PadCommand


# Native wheel-contact queries consider contact timestamps recent for 100 game ms.
WHEEL_CONTACT_WINDOW_S = 0.1


def _number(value):
    return type(value) in (int, float) and isfinite(value)


def _vec(value):
    if isinstance(value, (list, tuple)) and len(value) == 3 and all(_number(x) for x in value):
        return tuple(value)
    return None


def _angle_delta(end, start):
    return (end - start + 180) % 360 - 180


def select_aircraft(position, candidates, world):
    """Choose the shortest walk to a known free Warhawk/Nemesis pilot entrance.

    Each candidate supplies its live vehicle_id, model_id, pilot_free and an approach
    point in world feet. The navigation driver follows the returned route and checks
    the actual mount prompt before supplying mount_target to from_snapshot.
    """
    if _vec(position) is None:
        return None
    best = None
    for craft in candidates:
        dest = _vec(craft.get("approach"))
        vehicle = craft.get("vehicle_id")
        if not dest or vehicle is None or craft.get("model_id") not in (64, 65) or craft.get("pilot_free") is not True:
            continue
        route = world.route(position, dest)
        if route is None or not route.waypoints:
            continue
        points = (position, *route.waypoints, dest)
        length = sum(dist(a, b) for a, b in zip(points, points[1:]))
        if best is None or length < best[0]:
            best = length, vehicle, route
    return best[1:] if best else None


@dataclass(frozen=True)
class FlightObservation:
    run: object
    round: object
    flip: int | None
    game_s: float | None
    slot: int
    life: object
    role: str | None
    vehicle: object = None
    chassis: tuple | None = None
    heading_deg: float | None = None
    mode: int | None = None
    clearance_ft: float | None = None
    ground_source: str | None = None
    # Selected aircraft within interaction reach of this player (including prompt/placement identity).
    mount_target: object = None
    # Static map/pilot sensors for the intended direction. Unknown yields no movement input.
    ascent_clear: bool | None = None
    ahead_clear: bool | None = None
    turn_clear: bool | None = None
    landing_site: bool | None = None
    ground_contact: bool | None = None
    wheel_counts: tuple[int, int] | None = None
    hull_health: tuple[float, float] | None = None
    native: "NativeFlightBinding | None" = None

    @property
    def agl(self):
        return self.clearance_ft if self.ground_source and _number(self.clearance_ft) and self.clearance_ft >= 0 else None

    def motion(self):
        """Payload for the public motion event. Unknown clearance stays unknown."""
        if self.role != "aircraft_pilot" or self.vehicle is None or _vec(self.chassis) is None:
            return None
        airborne = None
        if self.agl is not None and self.mode in (1, 3, 4, 7):
            # Forward mode and static clearance can qualify the maneuver without proving wheel state.
            flight_clearance = self.mode in (3, 4) and self.agl >= 15
            hover_clearance = self.mode == 1 and self.agl >= 30
            if self.ground_contact is False and (flight_clearance or hover_clearance):
                airborne = True
            elif self.ground_contact is True and self.agl <= 20:
                airborne = False
        return {"life": self.life, "entity": self.vehicle, "role": self.role,
                "position": self.chassis, "airborne": airborne}


@dataclass(frozen=True)
class NativeFlightBinding:
    life: tuple[int, int, int, int, int] | None
    epoch_available: bool
    vacant_seat: PilotSeat | None
    occupied_seat: PilotSeat | None
    seat_conflict: bool


def _clear(world, segments):
    """Sample five static rays along the path; dynamic objects and full hull collision are unobserved."""
    known = True
    for start, end in segments:
        hit_free = world.line_of_sight(start, end)
        if hit_free is False:
            return False
        known = known and hit_free is True
    return True if known else None


def _corridors(world, position, heading_deg, right):
    x, y, z = position
    bearing = radians(heading_deg)
    f, s = (cos(bearing), sin(bearing)), (-sin(bearing), cos(bearing))
    starts = [(x+s[0]*wing, y+s[1]*wing, z+height)
              for wing, height in ((0, 0), (-12, 0), (12, 0), (0, -3), (0, 3))]
    overhead = _clear(world, [(p, (p[0], p[1], p[2]+40)) for p in starts])
    ahead = _clear(world, [(p, (p[0]+100*f[0], p[1]+100*f[1], p[2])) for p in starts])
    offset = -30 if right else 30
    turn_path = []
    for p in starts:
        mid = (p[0]+45*f[0], p[1]+45*f[1], p[2])
        end = (p[0]+100*f[0]+offset*s[0], p[1]+100*f[1]+offset*s[1], p[2])
        turn_path.extend(((p, mid), (mid, end)))
    return overhead, ahead, _clear(world, turn_path)


def from_snapshot(frame, slot, *, run, round_id, world=None, mount_target=None,
                  landing_site=None, turn_right=True, life_id=None):
    """Adapt schema-1 native data, plus optional map facts; identity fields come from the run driver.

    mount_target identifies a reachable aircraft selected by the caller. A native boarding
    selection must independently agree. landing_site is the caller's approval of the footprint
    under the aircraft, including dynamic hazards. life_id remains the public motion-event ID.
    """
    if frame.get("schema") != 1:
        raise ValueError("expected observer schema 1")
    if ((frame.get("run") is not None and frame["run"] != run)
            or (frame.get("round") is not None and frame["round"] != round_id)):
        raise ValueError("flight snapshot belongs to a different run or round")
    if world is not None and frame.get("map_id") is not None and frame["map_id"] != world.map_id:
        raise ValueError("flight terrain and snapshot map differ")
    players = frame.get("players", ())
    rows = [r for r in players if r.get("slot") == slot]
    if len(rows) > 1:
        raise ValueError("duplicate local player slot")
    p = rows[0] if rows else {}
    v = p.get("vehicle") or {}
    raw_role = v.get("role")
    role = None
    if p.get("pawn_id") is not None and p.get("mounted") is True and v.get("seat_id") and v.get("vehicle_id"):
        role = {0: "aircraft_pilot", 1: "ground_driver", 2: "gunner"}.get(raw_role) if type(raw_role) is int else None
    if role == "aircraft_pilot" and v.get("model_id") not in (64, 65):
        role = None if v.get("model_id") is None else "other_vehicle"
    if p.get("mounted") is False and not v and p.get("pawn_id") is not None:
        role = "on_foot"
    if p.get("alive") is False:
        role = "dead"
    pos, forward = _vec(v.get("position")), _vec(v.get("forward"))
    heading = degrees(atan2(forward[1], forward[0])) if forward and hypot(*forward[:2]) > 1e-4 else None
    clearance = None
    overhead = ahead = turn = None
    if pos and world is not None:
        clearance = world.altitude_agl(pos)
        if heading is not None:
            overhead, ahead, turn = _corridors(world, pos, heading, turn_right)
    game_ms = frame.get("game_ms")
    wheel_contact = v.get("recent_wheel_contact")
    wheel = v.get("wheel_contact")
    wheel_counts = None
    if isinstance(wheel, dict):
        fresh, total = wheel.get("fresh"), wheel.get("total")
        if type(fresh) is int and type(total) is int and 0 <= fresh <= total <= 4 and total > 0:
            if type(wheel_contact) is bool and wheel_contact == (fresh > 0):
                wheel_counts = (fresh, total)
    hp, max_hp = v.get("hull_health"), v.get("hull_max_health")
    hull_health = (hp, max_hp) if _number(hp) and _number(max_hp) and 0 <= hp <= max_hp and max_hp > 0 else None
    native_life = _life(p)
    if native_life and any(sum(r.get(field) == p[field] for r in players) != 1
                           for field in ("pawn_id", "network_slot", "pad_port")):
        native_life = None
    vacant = _vacant_target(p, frame.get("flip")) if role == "on_foot" else None
    occupied = _pilot_seat(v) if role == "aircraft_pilot" else None
    claimed = vacant or occupied
    conflict = claimed is not None and any(
        r is not p and isinstance(r.get("vehicle"), dict)
        and type(r["vehicle"].get("seat_id")) is int and r["vehicle"]["seat_id"] == claimed.seat_id
        for r in players
    )
    native = NativeFlightBinding(native_life, "life_epoch" in p, vacant, occupied, conflict)
    return FlightObservation(
        run, round_id, frame.get("flip"), game_ms / 1000 if _number(game_ms) else None, slot,
        life_id if life_id is not None else p.get("pawn_id"), role, v.get("vehicle_id"),
        pos, heading, v.get("ship_state_id"), clearance,
        "decoded_static_collision" if clearance is not None else None, mount_target,
        overhead, ahead, turn, landing_site, wheel_contact if type(wheel_contact) is bool else None,
        wheel_counts, hull_health, native,
    )


@dataclass(frozen=True)
class FlightDecision:
    phase: str
    reason: str
    command: PadCommand | None = None
    horizontal_ft_s: float | None = None
    climb_ft_s: float | None = None


class FlightPolicy:
    """Complete hover, forward flight and a turn; optionally descend to a verified landing site.

    The caller owns spawn selection and on-foot navigation. While on foot this policy
    requests a mount only when the selected aircraft is within interaction reach.
    """
    def __init__(self, slot=0, *, land=False, turn_right=True):
        self.slot = slot
        self.land = land
        self.turn_right = turn_right
        self.phase = "select"
        self.identity = None
        self.target = None
        self.native_life = None
        self.expected_seat = None
        self.vehicle = None
        self.last = None
        self.phase_start = None
        self.toggle_at = None
        self.anchor = None
        self.good = 0
        self.horizontal = self.vertical = None
        self.proof = {}
        self.stop_reason = ""
        self.steering_reversed = False
        self.parked_agl = None
        self.ground_anchor = None
        self.settled = None

    def _reply(self, reason, buttons=(), reports=0, sticks=(128, 128, 128, 128)):
        pad = PadCommand(buttons=buttons, reports=reports, sticks=sticks) if reports else None
        return FlightDecision(self.phase, reason, pad, self.horizontal, self.vertical)

    def _stop(self, reason):
        self.phase = "stopped"
        self.stop_reason = reason
        return self._reply(reason)

    def _phase(self, phase, obs):
        self.phase, self.phase_start = phase, obs.game_s
        self.anchor, self.good, self.toggle_at = obs, 0, None

    def step(self, obs: FlightObservation) -> FlightDecision:
        if self.phase in ("complete", "stopped"):
            return self._reply(self.stop_reason or "flight task complete")
        if obs.slot != self.slot:
            return self._reply("waiting for this local player and a known round/life")
        if any(x is None for x in (obs.run, obs.round, obs.life)):
            self.ground_anchor = self.settled = None
            return self._reply("waiting for this local player and a known round/life")
        if type(obs.flip) is not int or obs.flip < 0 or not _number(obs.game_s):
            self.ground_anchor = self.settled = None
            return self._reply("waiting for a game timestamp and flip")
        key = (obs.run, obs.round, obs.life)
        if self.identity is None:
            self.identity, self.phase_start = key, obs.game_s
        if self.identity != key:
            return self._stop("round or player life changed")
        previous = self.last
        if previous and (obs.flip <= previous.flip or obs.game_s <= previous.game_s):
            return self._reply("waiting for a fresh simulation sample")
        native = obs.native
        life = native.life if native else None
        if self.native_life is not None and life != self.native_life:
            return self._stop("native pawn, life epoch or pad binding changed or disappeared")
        if native and native.epoch_available and life is None:
            return self._reply("waiting for a complete native life and pad binding")
        if native and native.seat_conflict:
            return self._stop("another local player reports the same native pilot seat")
        self.native_life = life
        self.last = obs
        self.horizontal = self.vertical = None
        elapsed = None
        if (previous and previous.vehicle == obs.vehicle and obs.vehicle is not None
                and _vec(previous.chassis) and _vec(obs.chassis)):
            elapsed = obs.game_s - previous.game_s
            if elapsed <= 2:
                self.horizontal = dist(previous.chassis[:2], obs.chassis[:2]) / elapsed
                self.vertical = (obs.chassis[2] - previous.chassis[2]) / elapsed
                if hypot(self.horizontal, self.vertical) > 1500:
                    return self._stop("chassis discontinuity exceeded the test's 1500 ft/s observation bound")
            elif self.phase in ("forward", "turn", "landing"):
                # A time gap cannot establish sustained controlled motion or touchdown.
                self.anchor, self.good = obs, 0
        if self.phase != "select" and obs.game_s - self.phase_start > 30:
            return self._stop(f"no confirmed {self.phase} outcome in 30 game seconds")
        if obs.role == "on_foot" and self.vehicle is None:
            if self.phase == "mount":
                return self._reply("waiting for the pilot seat after SQUARE")
            if obs.mount_target is None:
                return self._reply("select a reachable aircraft and approach its pilot seat")
            if native:
                seat = native.vacant_seat
                if life is None or seat is None or type(obs.mount_target) is not int or seat.vehicle_id != obs.mount_target:
                    return self._reply("waiting for the exact vacant native pilot seat and pawn binding")
                self.expected_seat = seat
            self.target = obs.mount_target
            self._phase("mount", obs)
            return self._reply("mount selected aircraft", ("SQUARE",), 60)
        if obs.role is None:
            return self._stop("lost pilot seat observation") if self.vehicle is not None else self._reply("seat unknown")
        if obs.role != "aircraft_pilot" or obs.vehicle is None:
            return self._stop("local player does not occupy the pilot seat")
        if self.target is not None and self.target != obs.vehicle:
            return self._stop("mounted a different vehicle")
        if self.expected_seat is not None and (native is None or native.occupied_seat != self.expected_seat):
            return self._stop("mounted pilot seat differs from the selected native identity")
        if self.vehicle is not None and self.vehicle != obs.vehicle:
            return self._stop("aircraft changed")
        self.vehicle = obs.vehicle
        if _vec(obs.chassis) is None or obs.agl is None or not _number(obs.heading_deg):
            if self.phase not in ("select", "mount"):
                return self._stop("lost chassis position, heading or ground clearance")
            return self._reply("waiting for chassis position, heading and measured ground clearance")
        if obs.mode not in (1, 3, 4, 7):
            self.ground_anchor = self.settled = None
            return self._reply("waiting for a recognized occupied hover or flight state")
        return self._occupied(obs, elapsed)

    def _occupied(self, obs, elapsed):
        if self.phase in ("select", "mount"):
            self._phase("lift", obs)
        if self.phase == "lift":
            if elapsed is None or elapsed > 2 or obs.mode != 1 or obs.ground_contact is not False:
                self.ground_anchor = None
            if obs.mode == 1 and obs.ground_contact is True and obs.agl <= 20:
                self.parked_agl = obs.agl
                self.ground_anchor = obs
            if obs.agl < 30:
                if obs.mode != 1 or obs.ascent_clear is not True:
                    return self._reply("waiting for hover and clear overhead space")
                return self._reply("gain hover clearance", ("R2",), 8)
            ground = self.ground_anchor
            if ground is not None and obs.agl - ground.agl >= 10 and obs.chassis[2] - ground.chassis[2] >= 10:
                self.proof["takeoff"] = (ground.flip, obs.flip)
            self._phase("forward", obs)
        if self.phase == "forward":
            if obs.agl < 15 or obs.ground_contact is True:
                return self._stop("lost airborne clearance during forward flight")
            if obs.ahead_clear is not True:
                return self._reply("waiting for a clear forward corridor")
            if obs.mode == 1:
                if self.toggle_at is not None:
                    return self._reply("waiting for the game's flight-mode change")
                self.toggle_at = obs.flip
                return self._reply("switch from hover to flight", ("TRIANGLE",), 4)
            if obs.mode == 7:
                return self._reply("waiting for alternate transition to settle")
            if self.anchor.mode not in (3, 4):
                self.anchor, self.good = obs, 0
            x, y = (obs.chassis[i] - self.anchor.chassis[i] for i in (0, 1))
            heading = radians(self.anchor.heading_deg)
            progress = x * cos(heading) + y * sin(heading)
            self.good = self.good + 1 if self.horizontal is not None and self.horizontal >= 5 else 0
            if self.good < 2 or progress < 25 or obs.game_s - self.anchor.game_s < 1:
                return self._reply("fly forward on throttle", ("R2",), 8)
            self.proof["forward"] = (self.anchor.flip, obs.flip)
            self._phase("turn", obs)
        if self.phase == "turn":
            if obs.mode not in (3, 4) or obs.agl < 15 or obs.ground_contact is True:
                return self._stop("lost forward flight during turn")
            if obs.turn_clear is not True:
                return self._reply("waiting for clearance in the turn corridor")
            delta = _angle_delta(obs.heading_deg, self.anchor.heading_deg)
            turn_angle = -delta if self.turn_right else delta
            if turn_angle <= -10:
                if self.steering_reversed:
                    return self._stop("steering moved opposite the requested turn twice")
                self.steering_reversed = True
                self.anchor, self.good = obs, 0
                turn_angle = 0
            self.good = self.good + 1 if self.horizontal is not None and self.horizontal >= 5 and turn_angle >= 15 else 0
            if self.good < 2 or dist(self.anchor.chassis[:2], obs.chassis[:2]) < 10:
                stick = 192 if self.turn_right != self.steering_reversed else 64
                return self._reply("turn with the flight stick", (), 6, (stick, 128, 128, 128))
            self.proof["turn"] = (self.anchor.flip, obs.flip)
            if not self.land:
                self._phase("complete", obs)
                return self._reply("aircraft advanced and turned with pilot and clearance verified")
            self._phase("landing", obs)
        # The chassis origin sits above the tires. Use the observed parked clearance when available.
        settled_height = self.parked_agl + 3 if self.parked_agl is not None else 20
        stable_contact = (obs.landing_site is True and obs.mode == 1 and obs.ground_contact is True
                          and obs.agl <= settled_height and self.horizontal is not None and self.horizontal <= 2
                          and self.vertical is not None and abs(self.vertical) <= 1)
        settled = self._observe_settled(obs, elapsed, stable_contact)
        if obs.landing_site is not True:
            return self._reply("waiting for a suitable landing area beneath this aircraft")
        if obs.mode != 1:
            if self.toggle_at is not None or obs.mode == 7:
                return self._reply("waiting for hover before descent")
            self.toggle_at = obs.flip
            return self._reply("switch to hover for landing", ("TRIANGLE",), 4)
        if self.horizontal is None or self.horizontal > 5:
            return self._reply("waiting for hover to arrest horizontal motion")
        if stable_contact:
            if settled:
                self.proof["landing"] = (self.settled.flip, obs.flip)
                self._phase("complete", obs)
            return self._reply("verify sustained ground contact")
        if obs.ground_contact is True or obs.agl < 1:
            return self._reply("waiting for settled chassis and confirmed ground contact")
        return self._reply("descend in hover", ("L2",), 3 if obs.agl < 10 else 6)

    def _observe_settled(self, obs, elapsed, valid):
        if not valid:
            self.settled = None
            return False
        gap = elapsed is None or (elapsed > WHEEL_CONTACT_WINDOW_S
                                  and not isclose(elapsed, WHEEL_CONTACT_WINDOW_S, abs_tol=1e-9))
        if self.settled is None or gap:
            self.settled = obs
        duration = obs.game_s - self.settled.game_s
        return duration >= 1 or isclose(duration, 1, abs_tol=1e-9)


class HoverCyclePolicy(FlightPolicy):
    """Lift above an approved pad, return to all-wheel contact, then take off again."""

    def __init__(self, slot=1):
        super().__init__(slot=slot)
        self.parked = None

    def inspect_contact(self, obs):
        """Check readback even when the live driver's pad dwell suppresses a policy step."""
        counts = obs.wheel_counts
        hp = obs.hull_health
        healthy_hover = obs.mode == 1 and counts is not None and hp is not None and hp[0] == hp[1]
        if not healthy_hover or counts[0] != counts[1]:
            self.settled = None
        if self.parked is not None and not healthy_hover:
            return "lost healthy hover or complete native wheel readback between commands"
        return None

    def _occupied(self, obs, elapsed):
        full_hull = obs.hull_health is not None and obs.hull_health[0] == obs.hull_health[1]
        valid = obs.mode == 1 and obs.landing_site is True and obs.wheel_counts is not None and full_hull
        if not valid:
            self.settled = None
            if self.parked is not None:
                return self._stop("lost approved hover column, wheel telemetry or full aircraft health")
            return self._reply("waiting for full hull health and native wheels on the approved hover pad")
        fresh, total = obs.wheel_counts
        still = (self.horizontal is not None and self.horizontal <= 2
                 and self.vertical is not None and abs(self.vertical) <= 1)
        if self.phase == "select":
            settled = self._observe_settled(obs, elapsed, fresh == total and still and 8 <= obs.agl <= 20)
            if not settled or obs.ascent_clear is not True:
                return self._reply("verify a stationary all-wheel baseline with clearance above the craft")
            self.parked = obs
            self._phase("initial_climb", obs)
            return self._reply("lift vertically from the pad", ("R2",), 6)

        if (elapsed is None or elapsed > 2 or obs.game_s - self.parked.game_s > 30
                or self.horizontal is None or self.horizontal > 8
                or obs.agl > self.parked.agl + 40 or obs.agl < self.parked.agl - 3):
            return self._stop("hover cycle exceeded its time, motion or height bounds")
        if self.phase in ("initial_climb", "takeoff"):
            climbed = (fresh == 0 and obs.agl - self.anchor.agl >= 15
                       and obs.chassis[2] - self.anchor.chassis[2] >= 15)
            if not climbed:
                if obs.ascent_clear is not True:
                    return self._stop("lost clearance above the approved hover column")
                return self._reply("lift vertically from the pad", ("R2",), 6)
            if self.phase == "takeoff":
                self.proof["takeoff"] = (self.anchor.flip, obs.flip)
                self._phase("complete", obs)
                return self._reply("wheel contact cleared with measured climb from the settled pad")
            self.proof["initial_climb"] = (self.anchor.flip, obs.flip)
            self.settled = None
            self._phase("descent", obs)
        if fresh:
            settled = self._observe_settled(obs, elapsed, fresh == total and still and obs.agl <= self.parked.agl + 3)
            if settled:
                self.proof["landing"] = (self.settled.flip, obs.flip)
                self._phase("takeoff", obs)
            return self._reply("verify settled all-wheel contact before takeoff")
        self.settled = None
        remain = obs.agl - self.parked.agl
        return self._reply("descend vertically toward the approved pad", ("L2",), 3 if remain < 8 else 6)


def plan_frames(frames, *, slot, run, round_id, from_flip, through_flip, world=None, turn_right=True):
    """Iterate (observation, decision) pairs over a known single-round input interval, without I/O."""
    if type(from_flip) is not int or type(through_flip) is not int or from_flip < 0 or through_flip < from_flip:
        raise ValueError("flight plan needs an ordered nonnegative flip interval")
    policy = FlightPolicy(slot=slot, turn_right=turn_right)
    saw_live = False
    for frame in frames:
        if "players" not in frame:
            continue
        if type(frame.get("flip")) is not int:
            raise ValueError("flight frame lacks a valid flip")
        if from_flip <= frame["flip"] <= through_flip:
            if "round_live" in frame:
                if frame["round_live"] is not True or frame.get("round_phase") != 0x0B:
                    if saw_live:
                        break
                    continue
                saw_live = True
            obs = from_snapshot(frame, slot, run=run, round_id=round_id, world=world, turn_right=turn_right)
            yield obs, policy.step(obs)
