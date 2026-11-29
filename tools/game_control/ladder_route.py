"""Observe and plan one upward traversal of a reviewed ladder volume.

The caller publishes ordinary pad input, waits for guest admission and supplies
fresh settled feedback. No command is published by this module.
"""

from dataclasses import dataclass
from math import atan2, degrees, dist, isfinite

from .boarding_route import WalkingActor, propose_walk
from .pad import PadCommand
from .world import XYZ


@dataclass(frozen=True)
class LadderSite:
    map_id: str
    grip: XYZ
    landing: XYZ

    def __post_init__(self):
        if (not all(map(isfinite, (*self.grip, *self.landing)))
                or not 2.5 <= dist(self.grip[:2], self.landing[:2]) <= 12
                or not 6 <= self.landing[2] - self.grip[2] <= 160):
            raise ValueError('expected a ladder axis and higher landing in world feet')

    @property
    def heading(self) -> float:
        return degrees(atan2(self.landing[1] - self.grip[1], self.landing[0] - self.grip[0]))


@dataclass(frozen=True)
class LadderDecision:
    action: str
    command: PadCommand | None = None
    evidence: str | None = None


class LadderClimb:
    """One Square attach edge, bounded axis-following climb, and landing check."""

    def __init__(self, site: LadderSite):
        self.site = site
        self.previous = None
        self.previous_ladder_active = None
        self.attached_at = None
        self.finished = None
        self.awaiting_ack = False
        self.probed = False
        self.rise_samples = 0
        self.stalls = 0

    def _pulse(self, action, command):
        self.awaiting_ack = True
        return LadderDecision(action, command)

    def _stop(self, reason):
        self.finished = LadderDecision('stopped', evidence=reason)
        return self.finished

    def step(self, world, actor: WalkingActor, *, admitted=False, ladder_active: bool | None = None,
             turn_rate: float | None = None) -> LadderDecision:
        """Propose one pulse using the current pawn and the previous pulse's receipt.

        `ladder_active` is an optional read of the exact pawn's locomotion state.
        Missing state permits one forward probe and subsequent observed axial
        progress. It can never yield semantic attach/detach evidence.
        """
        if self.finished is not None:
            return self.finished
        if actor.map_id != self.site.map_id or actor.map_id != world.map_id:
            return self._stop('map changed')
        previous = self.previous
        if previous is not None:
            if (actor.slot, actor.life) != (previous.slot, previous.life):
                return self._stop('pawn, life or pad changed')
            if actor.flip <= previous.flip or actor.game_ms <= previous.game_ms:
                return LadderDecision('wait_fresh')
        if self.awaiting_ack and admitted is not True:
            return LadderDecision('wait_admission')
        self.awaiting_ack = False
        was_active = self.previous_ladder_active
        self.previous = actor
        self.previous_ladder_active = ladder_active
        grip, landing = self.site.grip, self.site.landing
        x, y, z = actor.feet
        shaft = dist((x, y), grip[:2])
        if self.attached_at is None:
            if ladder_active is True:
                return self._stop('actor already attached before this trial')
            if shaft > 12 or abs(z - grip[2]) > 4:
                return LadderDecision('approach_required')
            approach = propose_walk(world, actor, grip, tolerance_ft=2, facing_deg=self.site.heading,
                                    right_deg_per_report=turn_rate)
            if approach.command is not None:
                return self._pulse(approach.action, approach.command)
            if approach.action != 'arrived' or abs(z - grip[2]) > 1.5:
                return LadderDecision('approach_blocked')
            self.attached_at = actor.game_ms
            return self._pulse('attach', PadCommand(('SQUARE',), 8, (128, 128, 128, 128)))

        elapsed = actor.game_ms - previous.game_ms
        if actor.game_ms - self.attached_at > 30_000 or elapsed > 1_500:
            return self._stop('climb time or feedback gap exceeded')
        rise = z - previous.feet[2]
        if abs(rise) > 1 + 0.025 * elapsed:
            return self._stop('discontinuous vertical movement')
        if not self.probed and actor.game_ms - self.attached_at < 750:
            return LadderDecision('wait_attach')
        midway = grip[2] + .40 * (landing[2] - grip[2])
        if self.probed and shaft <= 2.0 and z < landing[2] - 2 and rise >= .5:
            self.rise_samples += 1
        at_landing = (dist((x, y), landing[:2]) <= 1.5 and shaft >= 2.0 and abs(z - landing[2]) <= 1.5)
        if at_landing and ladder_active is not True:
            if self.rise_samples < 2 or previous.feet[2] < midway:
                return self._stop('landing lacked observed shaft progression')
            proof = 'native_ladder_exit' if was_active is True and ladder_active is False else 'axis_traversal'
            self.finished = LadderDecision('landed', evidence=proof)
            return self.finished
        if ladder_active is False:
            return self._stop('native ladder state absent before landing')
        if shaft > 2.0 and (z < landing[2] - 2 or dist((x, y), landing[:2]) > 2.5):
            return self._stop('left the ladder shaft outside the top exit')
        if self.probed and self.rise_samples == 0:
            return self._stop('bounded forward probe showed no axial rise')
        self.stalls = self.stalls + 1 if self.probed and rise < .25 else 0
        if self.stalls >= 3:
            return self._stop('ladder height stopped progressing')
        self.probed = True
        reports = 8 if z >= landing[2] - 4 else 16
        return self._pulse('climb', PadCommand(reports=reports, sticks=(128, 0, 128, 128)))
