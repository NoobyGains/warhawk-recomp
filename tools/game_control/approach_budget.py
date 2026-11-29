"""Read-only approach allowance for the ten-minute local Death Match diagnostic.

Feed the round clock complete schema-1 cadence-one observer records. Record
walks only after the caller verifies execution and obtains fresh before/after
DuelPair observations. This module does not read a game or emit pad commands.
"""
from collections import deque
from math import dist, isfinite


BASE_SECONDS = 270.0
ABSOLUTE_SECONDS = 420.0
ROUND_SECONDS = 600.0
ROUND_RESERVE_SECONDS = 15.0
PROGRESS_WINDOW_SECONDS = 35.0
MAX_PAIR_AGE_SECONDS = 4.0


def _uint(value):
    return type(value) is int and value >= 0


def _seconds(value):
    return type(value) in (int, float) and isfinite(value)


def _separation(pair):
    return dist(*(player.feet for player in pair.actors))


class FirstRoundClock:
    """Bind a cadence-one stream from its first row through its first live DM round."""
    def __init__(self):
        self.seq = self.flip = 0
        self.prior_nonlive = False
        self.closed = False
        self.start = self.latest = None

    def feed(self, row):
        if self.closed:
            return
        if (not isinstance(row, dict) or type(row.get('schema')) is not int or row['schema'] != 1 or not _uint(row.get('seq'))
                or row['seq'] != self.seq + 1 or not _uint(row.get('flip'))):
            self.closed = True
            return
        self.seq = row['seq']
        if row.get('kind') != 'sample':
            if row.get('kind') not in ('pistol_shot', 'damage', 'kill_credit') or row.get('flip') != self.flip:
                self.closed = True
            return
        if row.get('flip') != self.flip + 1:
            self.closed = True
            return
        self.flip = row['flip']
        if row.get('round_live') is not True:
            self.closed = self.start is not None or row.get('round_live') is not False
            self.prior_nonlive = not self.closed
            return
        now = row.get('game_ms'), row.get('monotonic_us')
        if (not self.prior_nonlive or type(row.get('match_mode')) is not int or row['match_mode'] != 0
                or row.get('round_phase') != 11
                or not all(_uint(t) for t in now)
                or (self.latest is not None and (now[0] < self.latest[0] or now[1] <= self.latest[1]))):
            self.closed = True
            return
        if self.start is None:
            self.start = now
        self.latest = now

    @property
    def remaining(self):
        if self.closed or self.latest is None:
            return None
        elapsed = max((self.latest[0] - self.start[0]) / 1000, (self.latest[1] - self.start[1]) / 1_000_000)
        return ROUND_SECONDS - elapsed


class ApproachBudget:
    """Permit continuation after the checkpoint only with recent net closure."""
    def __init__(self):
        self.walks = deque()

    def _expire(self, now):
        while self.walks and self.walks[0][0] < now - PROGRESS_WINDOW_SECONDS:
            self.walks.popleft()

    def verified_walk(self, now, before, after, port):
        """Record a verified exclusive input for one host-monotonic time and pad port."""
        if (type(port) is not int or port not in (1, 2) or before is None or after is None
                or not _seconds(now) or before.bindings != after.bindings
                or before.flip >= after.flip or before.seq >= after.seq or before.game_ms >= after.game_ms):
            return
        self._expire(now)
        if self.walks and (now <= self.walks[-1][0] or after.flip <= self.walks[-1][1]):
            return
        mover, other = port - 1, 2 - port
        moved = dist(before.actors[mover].feet[:2], after.actors[mover].feet[:2])
        if moved < 1.5 or dist(before.actors[other].feet, after.actors[other].feet) > 4:
            return
        self.walks.append((now, after.flip, after.bindings, _separation(before), _separation(after)))

    def stop_reason(self, *, now, elapsed, pair, observed_at, round_remaining):
        """Return a stop reason or None. ``observed_at`` uses the same clock as ``now``."""
        if not _seconds(now) or not _seconds(elapsed) or elapsed < 0:
            return 'opt-in duel has an invalid host clock'
        if elapsed >= ABSOLUTE_SECONDS:
            return 'absolute opt-in duel time limit reached'
        if elapsed < BASE_SECONDS:
            return None
        age = now - observed_at if _seconds(observed_at) else float('inf')
        if pair is None or not 0 <= age <= MAX_PAIR_AGE_SECONDS:
            return 'opt-in duel extension has no fresh native actor pair'
        if not _seconds(round_remaining) or round_remaining - age <= ROUND_RESERVE_SECONDS:
            return 'opt-in duel extension reached the first-round reserve or lost the clock'
        self._expire(now)
        records = [row for row in self.walks if row[0] <= now and row[1] <= pair.flip and row[2] == pair.bindings]
        if (sum(before - after >= 2 for _, _, _, before, after in records) < 2
                or records[0][3] - _separation(pair) < 12):
            return 'opt-in duel extension lacks recent verified approach progress'
        return None
