"""Plan the first aircraft input at an owner-reviewed authored pad from local captures."""

import argparse
from dataclasses import dataclass, replace
import json
from math import dist, isfinite
from pathlib import Path
import sys

from .flight import HoverCyclePolicy, from_snapshot
from .pilot import FirstRound, FlightStopped, native_rows, sample_fact


MAX_DRIFT_FT = 0.9
MAX_RISE_FT = 40
INITIAL_Z_TOLERANCE_FT = 1
FIRST_DESCENT_LIMIT_FT = 3
FIRST_DESCENT_PULSES = 4


@dataclass(frozen=True)
class Site:
    source: str
    position: tuple[float, float, float]
    heading_deg: float
    ground_ft: float
    ceiling_ft: float


class PadAtlas:
    def __init__(self, sites, hull_radius):
        self.sites, self.hull_radius = sites, hull_radius
        self.bound = None

    def match(self, obs):
        """Check an unambiguous pad and keep its identity until this single trial ends."""
        if (obs.slot != 1 or obs.role != "aircraft_pilot" or obs.mode != 1
                or obs.heading_deg is None or obs.chassis is None or obs.agl is None
                or obs.ground_source != "decoded_static_collision"):
            return None
        candidates = (self.bound,) if self.bound else self.sites
        z = obs.chassis[2]
        matches = [site for site in candidates if self.native_inside(obs, site)
                   and abs(z - obs.agl - site.ground_ft) <= 1
                   and (self.bound is not None or abs(z - site.position[2]) <= INITIAL_Z_TOLERANCE_FT)]
        if len(matches) != 1:
            return None
        self.bound = matches[0]
        return self.bound

    def approved(self, obs):
        return self.match(obs) is not None

    def native_inside(self, obs, site=None):
        site = site or self.bound
        return (site is not None and obs.chassis is not None and obs.heading_deg is not None
                and dist(obs.chassis[:2], site.position[:2]) <= MAX_DRIFT_FT
                and abs((obs.heading_deg - site.heading_deg + 180) % 360 - 180) <= 5
                and obs.chassis[2] + self.hull_radius <= site.ceiling_ft)


class AtlasHoverCycle(HoverCyclePolicy):
    """Land first from a witnessed low hover, or run the parked cycle at an authored pad."""

    def __init__(self, atlas):
        super().__init__(slot=1)
        self.atlas = atlas
        self.initial_wheels = None
        self.initial_hover = None
        self.touch_observed = False
        self.descents = 0

    def inspect_contact(self, obs):
        counts, hp = obs.wheel_counts, obs.hull_health
        healthy = obs.mode == 1 and counts is not None and hp is not None and hp[0] == hp[1]
        if self.phase == "select":
            kind = counts if healthy else None
            if kind != self.initial_wheels:
                self.settled = None
            self.initial_wheels = kind
            return None
        if self.initial_hover is not None or self.parked is not None:
            initial = self.initial_hover or self.parked
            if not healthy or counts[1] != initial.wheel_counts[1] or not self.atlas.native_inside(obs):
                return "lost verified hull health, wheel readback or authored hover column"
        if self.phase == "first_descent":
            if obs.chassis[2] < self.initial_hover.chassis[2] - FIRST_DESCENT_LIMIT_FT:
                return "first descent exceeded its world height limit"
            self.touch_observed |= counts[0] > 0
            if counts[0] != counts[1]:
                self.settled = None
            return None
        return super().inspect_contact(obs)

    def _occupied(self, obs, elapsed):
        counts, hp = obs.wheel_counts, obs.hull_health
        healthy = obs.mode == 1 and counts is not None and hp is not None and hp[0] == hp[1]
        still = (self.horizontal is not None and self.horizontal <= 2
                 and self.vertical is not None and abs(self.vertical) <= 1)
        if self.phase == "select" and healthy and counts[0] == 0:
            # Hover physics bobs even at neutral. Require a bounded displacement window as well as speed.
            if self.settled is not None and abs(obs.chassis[2] - self.settled.chassis[2]) > .5:
                self.settled = None
            stable_hover = (obs.landing_site is True and obs.ascent_clear is True and 8 <= obs.agl <= 20
                            and self.horizontal is not None and self.horizontal <= 2
                            and self.vertical is not None and abs(self.vertical) <= 2)
            if not self._observe_settled(obs, elapsed, stable_hover):
                return self._reply("verify a stationary low hover and fresh absence of wheel contact")
            self.initial_hover = obs
            self.settled = None
            self._phase("first_descent", obs)
        if self.phase != "first_descent":
            return super()._occupied(obs, elapsed)
        if not healthy or obs.landing_site is not True or not self.atlas.native_inside(obs):
            return self._stop("lost authored pad, full hull health or native wheel observations")
        start = self.initial_hover
        if (elapsed is None or elapsed > 2 or obs.game_s - start.game_s > 10
                or self.horizontal is None or self.horizontal > 2 or self.vertical is None or abs(self.vertical) > 20
                or obs.agl < max(8, start.agl - FIRST_DESCENT_LIMIT_FT)
                or obs.chassis[2] < start.chassis[2] - FIRST_DESCENT_LIMIT_FT):
            return self._stop("first descent exceeded its time, motion or height bounds")
        fresh, total = counts
        self.touch_observed |= fresh > 0
        if self.touch_observed:
            if self._observe_settled(obs, elapsed, fresh == total and still and obs.agl <= start.agl + 1):
                self.proof["landing"] = (self.settled.flip, obs.flip)
                self.parked = obs
                self._phase("takeoff", obs)
            return self._reply("hold neutral and verify a full settled wheel interval")
        if self.vertical < -1:
            return self._reply("wait for vertical motion to settle before any additional descent")
        if self.descents >= FIRST_DESCENT_PULSES:
            return self._stop("no initial wheel contact within its bounded descent pulses")
        self.descents += 1
        return self._reply("descend one short pulse toward the authored pad", ("L2",), 3)


def number(value):
    try:
        return type(value) in (int, float) and isfinite(value)
    except OverflowError:
        return False


def point(value):
    return isinstance(value, list) and len(value) == 3 and all(number(x) for x in value)


def load_atlas(path):
    """Load a local normalized atlas whose sites the owner has certified as clear."""
    raw = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if (not isinstance(raw, dict) or type(raw.get("schema")) is not int or raw["schema"] != 1
            or raw.get("units") != "ft" or not isinstance(raw.get("map_id"), str) or not raw["map_id"]):
        raise ValueError("expected a schema-1 pad atlas in feet with a map ID")
    hull, radial = raw.get("hull_radius_ft"), raw.get("radial_clearance_ft")
    if not (number(hull) and hull > 0 and number(radial) and hull + MAX_DRIFT_FT <= radial):
        raise ValueError("the certified column must fit the hull and the 0.9 ft drift bound")
    entries = raw.get("sites")
    if not isinstance(entries, list) or not entries:
        raise ValueError("the atlas needs at least one reviewed pad")
    sites = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("pad records must be objects")
        label, center, yaw, ground, ceiling = (entry.get(name) for name in
            ("source", "position_ft", "native_heading_deg", "ground_ft", "ceiling_ft"))
        if (not isinstance(label, str) or not label or label in sites or not point(center)
                or not all(number(x) for x in (yaw, ground, ceiling)) or center[2] < ground):
            raise ValueError("each pad needs a unique label and finite authored pose, ground and ceiling")
        if ceiling - center[2] < MAX_RISE_FT + hull + INITIAL_Z_TOLERANCE_FT:
            raise ValueError(f"certified column cannot support the full hover envelope for {label}")
        sites[label] = Site(label, tuple(center), (yaw + 180) % 360 - 180, ground, ceiling)
    return raw["map_id"], PadAtlas(tuple(sites.values()), hull)


def read_terrain(stream, *, run, map_id):
    result = {}
    for line in stream:
        row = json.loads(line)
        if (not isinstance(row, dict) or type(row.get("schema")) is not int or row["schema"] != 1
                or row.get("run") != run or row.get("map_id") != map_id or type(row.get("round")) is not int
                or row["round"] != 1 or type(row.get("flip")) is not int or row["flip"] < 0
                or row["flip"] in result or type(row.get("slot")) is not int or row["slot"] != 1
                or any(type(row.get(key)) is not int or row[key] <= 0 for key in ("pawn_id", "vehicle_id"))
                or not point(row.get("position_ft")) or not number(row.get("ground_ft"))
                or type(row.get("ascent_clear")) is not bool):
            raise ValueError("expected unique schema-1 P2 terrain records for the same run, map and first round")
        result[row["flip"]] = row
    return result


def first_proposal(frames, terrain, *, atlas, map_id, run, from_flip=0, through_flip=None):
    """Evaluate only to the first proposed input. Archived samples cannot prove its outcome."""
    if from_flip < 0 or through_flip is not None and through_flip < from_flip:
        raise ValueError("expected an ordered nonnegative flip interval")
    gate, policy = FirstRound(), AtlasHoverCycle(atlas)
    binding = None
    for row in frames:
        try:
            live = gate.sample(row)
        except FlightStopped:
            if gate.ended:
                break
            raise
        if row.get("kind") != "sample":
            continue
        flip = row["flip"]
        if through_flip is not None and flip > through_flip:
            break
        if not live or flip < from_flip:
            continue
        if type(row.get("match_mode")) is not int or row["match_mode"] != 1:
            raise ValueError("expected first-round Team Death Match observations")
        if row.get("map_id", map_id) != map_id:
            raise ValueError("observer and reviewed terrain refer to different maps")
        obs = from_snapshot(row, 1, run=run, round_id=1)
        [pilot] = [p for p in row["players"] if p.get("slot") == 1]
        port, seat = pilot.get("pad_port"), (pilot.get("vehicle") or {}).get("seat_id")
        if (obs.role != "aircraft_pilot" or pilot.get("alive") is not True or pilot.get("state") != "present"
                or type(port) is not int or not 0 <= port <= 3
                or sum(p.get("pad_port") == port for p in row["players"]) != 1):
            if binding is not None:
                break
            continue
        key = (obs.life, obs.vehicle, seat, port)
        if binding is not None and key != binding:
            break
        binding = key
        ground = terrain.get(flip)
        if (ground is None or (ground["pawn_id"], ground["vehicle_id"]) != (obs.life, obs.vehicle)
                or tuple(ground["position_ft"]) != obs.chassis):
            policy.settled = None
            continue
        clearance = obs.chassis[2] - ground["ground_ft"]
        obs = replace(obs, clearance_ft=clearance, ground_source="decoded_static_collision",
                      ascent_clear=ground["ascent_clear"])
        if policy.inspect_contact(obs):
            break
        decision = policy.step(replace(obs, landing_site=atlas.approved(obs)))
        if decision.phase == "stopped":
            break
        if decision.command:
            return dict(**sample_fact(obs, decision), site=atlas.bound.source, pad_port=port,
                        planned_line=decision.command.line())
    return None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("observer", type=Path, help="local native JSONL, starting at boot")
    parser.add_argument("--atlas", required=True, type=Path, help="owner-reviewed schema-1 pad atlas JSON")
    parser.add_argument("--terrain", required=True, type=Path, help="same-capture P2 ground and overhead JSONL")
    parser.add_argument("--run", required=True, help="run identity used in the terrain file")
    parser.add_argument("--from-flip", type=int, default=0)
    parser.add_argument("--through-flip", type=int)
    args = parser.parse_args(argv)
    map_id, atlas = load_atlas(args.atlas)
    with args.terrain.open(encoding="utf-8-sig") as source:
        terrain = read_terrain(source, run=args.run, map_id=map_id)
    with args.observer.open("rb") as source:
        proposal = first_proposal(native_rows(source), terrain, atlas=atlas, map_id=map_id, run=args.run,
                                  from_flip=args.from_flip, through_flip=args.through_flip)
    print(json.dumps(dict(kind="atlas_plan", run=args.run, round=1, map_id=map_id, proposal=proposal), allow_nan=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as error:
        print(str(error), file=sys.stderr)
        sys.exit(2)
