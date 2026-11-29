"""Prove gameplay outcomes from observed events for one run and round.

Events are dictionaries with ``kind``, ``run``, ``round``, a nonnegative
integer ``flip``, and a ``payload`` dictionary. ``actor`` and ``target`` are
optional stable player identifiers (nonempty strings or nonnegative integers).
Runs and rounds use the same identifier types. Adapters supply verified game
observations. Input dispatch, inferred player names, and unknown guest fields
do not qualify as observations.

Accepted kinds and payload fields:

* ``round_start``: a round ID belongs to one start flip. ``ordinal`` is 1 for
  an observed first round so a partial recording cannot call a later round
  the first. The next round's start closes the preceding observation window.
* ``round_end``: ``reason`` is ``time``, ``score``, or ``aborted``.
* ``health``: ``actor`` is the sampled player. Payload has a per-spawn identity
  ``life`` and a finite nonnegative ``value`` in consistent health units.
* ``damage``: ``actor`` is the player whose health was measured. An atomic
  game callback guarantees one ``life`` for ``health_before`` and
  ``health_after``. Both are finite, nonnegative values on the same flip.
* ``kill``: ``actor`` is the credited killer and ``target`` the distinct victim.
  Payload ``credited`` must be true. Emit this only for game-confirmed player
  attribution. A death, kill total, or input alone cannot supply attribution.
* ``motion``: ``actor`` is the sampled player. Payload has ``life``, ``entity``
  (a stable world object identity), ``role``, ``airborne`` (boolean), and a
  finite world ``position`` as [x, y, z], with z up. Roles are ``on_foot``,
  ``ground_driver``, ``ground_passenger``, ``aircraft_pilot``, and
  ``aircraft_passenger``. Adapters verify vehicle role and ground contact.
* ``spawn``, ``respawn``, ``despawn``, ``disconnect``: ``actor`` changes or
  loses its current life. These interrupt a state comparison.
* ``coverage``: optional authoritative evidence that all observations for
  ``outcome`` and the exact actor/target scope were captured. Payload has
  ``complete: true`` and ``from_flip`` (inclusive). Event ``flip`` is the last
  covered flip. Emit this only when the source guarantees complete coverage.

``prove`` returns True for a verified outcome, False for conclusive negative
evidence, and None when the evidence is incomplete. For sample-based outcomes,
False also requires a usable same-identity sample pair and no unreadable
or conflicting batches for that actor. A covered interval
must use explicit bounds. The one exception is an observed round abort, which
can directly falsify completion. No I/O or game interaction is performed.
"""

from collections.abc import Mapping
from itertools import groupby
import math


OUTCOMES = ('health_loss', 'kill', 'round_complete', 'drive', 'flight')
ROLES = ('on_foot', 'ground_driver', 'ground_passenger', 'aircraft_pilot', 'aircraft_passenger')
LIFE_TRANSITIONS = ('spawn', 'respawn', 'despawn', 'disconnect')


def _flip(value):
    return type(value) is int and value >= 0


def _identifier(value):
    return _flip(value) or isinstance(value, str) and bool(value.strip())


def _same(left, right):
    return type(left) is type(right) and left == right


def _finite(value):
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _run_events(events, run):
    return sorted((event for event in events if isinstance(event, Mapping)
                   and _same(event.get('run'), run) and _identifier(event.get('round'))
                   and _flip(event.get('flip')) and isinstance(event.get('kind'), str)
                   and (isinstance(event.get('payload'), Mapping) or event['kind'] in ('health', 'motion'))),
                  key=lambda event: event['flip'])


def _first_start(events):
    starts = [event for event in events if event['kind'] == 'round_start']
    first = [event for event in starts if _same(event['payload'].get('ordinal'), 1)]
    if not first:
        return None
    start = first[0]
    round_id = start['round']
    if any(event['flip'] <= start['flip'] and not _same(event['round'], round_id) for event in starts):
        return None
    if any(not _same(event['round'], round_id) for event in first):
        return None
    if any(event['flip'] == start['flip'] and _same(event['round'], round_id)
           and event['payload'].get('ordinal') is not None
           and not _same(event['payload']['ordinal'], 1) for event in starts):
        return None
    return start


def _health(payload):
    life, value = payload.get('life'), payload.get('value')
    if _identifier(life) and _finite(value) and value >= 0:
        return (life,), value
    return None


def _measured_damage(payload):
    before, after = payload.get('health_before'), payload.get('health_after')
    return _identifier(payload.get('life')) and _finite(before) and _finite(after) and 0 <= after < before


def _motion(payload):
    life, entity = payload.get('life'), payload.get('entity')
    role, airborne = payload.get('role'), payload.get('airborne')
    position = payload.get('position')
    if (_identifier(life) and _identifier(entity) and role in ROLES and type(airborne) is bool
            and isinstance(position, (list, tuple)) and len(position) == 3 and all(map(_finite, position))):
        return (life, entity, role, airborne), tuple(position)
    return None


def _pairs(events, kind, actor, parse, *, include_segment_start=False):
    """Yield comparable samples, or None for an unreadable sample batch."""
    observations = (event for event in events if _same(event.get('actor'), actor)
                    and (event['kind'] == kind or event['kind'] in LIFE_TRANSITIONS))
    previous = segment_start = None
    for _, same_flip in groupby(observations, key=lambda event: event['flip']):
        batch = list(same_flip)
        if any(event['kind'] in LIFE_TRANSITIONS for event in batch):
            previous = segment_start = None
            continue
        samples = [parse(event['payload']) if isinstance(event.get('payload'), Mapping) else None
                   for event in batch if event['kind'] == kind]
        if not samples:
            continue
        current = samples[0]
        if current is None or any(sample != current for sample in samples):
            previous = segment_start = None
            yield None
            continue
        if previous is not None and previous[0] == current[0]:
            yield current[0], previous[1], current[1]
            if include_segment_start and segment_start is not previous:
                yield current[0], segment_start[1], current[1]
        else:
            segment_start = current
        previous = current


def _covers(events, outcome, actor, target, after, through):
    if after is None or through is None:
        return False
    for event in events:
        if (event['kind'] == 'coverage' and event['flip'] == through
                and _same(event.get('actor'), actor) and _same(event.get('target'), target)):
            payload = event['payload']
            first = payload.get('from_flip')
            if (payload.get('outcome') == outcome and payload.get('complete') is True
                    and _flip(first) and first <= after + 1):
                return True
    return False


def _within(flip, after, through):
    return (after is None or flip > after) and (through is None or flip <= through)


def _observed(outcome, identity, before, after):
    if outcome == 'health_loss':
        return after < before
    _, _, role, airborne = identity
    if outcome == 'drive':
        distance = math.dist(before[:2], after[:2])
        return role == 'ground_driver' and not airborne and _finite(distance) and distance >= 1.0
    altitude = abs(before[2] - after[2])
    return role == 'aircraft_pilot' and airborne and _finite(altitude) and altitude >= 1.0


def prove(events, outcome, *, run, round=None, actor=None, target=None,
          after_flip=None, through_flip=None):
    """Assert an outcome within the optional (after_flip, through_flip] window.

    With no round ID, use the explicitly observed first round. Completion
    always requires that round's start and its own time/score end. Other
    outcomes may use explicitly labelled observations from a named round
    in a partial recording. A known overlapping round remains ambiguous.
    Both state samples must lie within the requested bounds. Driving needs
    at least one horizontal unit of displacement as grounded driver. Flight
    needs at least one vertical unit as airborne pilot. Motion compares
    successive poses and also the start pose of the uninterrupted segment.
    A life, entity, role, contact, or ambiguous sample boundary resets it.
    Health loss describes a measured drop on the queried actor's life, with
    no killer attribution. For kills, supply both credited actor and victim.
    """
    if outcome not in OUTCOMES:
        raise ValueError(f'unknown gameplay outcome: {outcome!r}')
    if not _identifier(run) or round is not None and not _identifier(round):
        raise ValueError('run and optional round must be valid identifiers')
    if any(value is not None and not _flip(value) for value in (after_flip, through_flip)):
        raise ValueError('flip bounds must be nonnegative integers')
    if after_flip is not None and through_flip is not None and after_flip >= through_flip:
        raise ValueError('through_flip must follow after_flip')
    if outcome != 'round_complete' and not _identifier(actor):
        return None
    if outcome == 'kill' and (not _identifier(target) or _same(actor, target)):
        return None

    timeline = _run_events(events, run)
    if round is None or outcome == 'round_complete':
        first = _first_start(timeline)
        if first is None or round is not None and not _same(round, first['round']):
            return None
        round = first['round']

    starts = [event for event in timeline if event['kind'] == 'round_start']
    starts_this_round = {event['flip'] for event in starts if _same(event['round'], round)}
    if len(starts_this_round) > 1:
        return None
    start = next(iter(starts_this_round), None)
    other_starts = [event['flip'] for event in starts if not _same(event['round'], round)]
    if start in other_starts:
        return None
    round_events = [event for event in timeline if _same(event['round'], round)]
    anchor = start
    if start is None:
        # A partial recording can omit the named round's start. Earlier
        # start records alone cannot disqualify correctly labelled evidence.
        anchor = next((event['flip'] for event in round_events if event['kind'] != 'coverage'), None)
        if anchor is not None:
            previous = next((event for event in reversed(starts) if event['flip'] < anchor), None)
            if previous is not None:
                prior_end = next((event['flip'] for event in timeline if event['kind'] == 'round_end'
                                  and _same(event['round'], previous['round'])
                                  and event['flip'] > previous['flip']), None)
                if prior_end is not None and prior_end >= anchor:
                    return None
    next_start = next((flip for flip in other_starts if anchor is None or flip >= anchor), None)
    timeline = [event for event in round_events if next_start is None or event['flip'] < next_start]
    end = next((event['flip'] for event in timeline if event['kind'] == 'round_end'
                and (start is None or event['flip'] > start)), None)
    if outcome == 'round_complete':
        if end is None or not _within(end, after_flip, through_flip):
            return None
        reasons = [event['payload'].get('reason') for event in timeline
                   if event['kind'] == 'round_end' and event['flip'] == end]
        if any(reason != reasons[0] for reason in reasons):
            return None
        if reasons[0] in ('time', 'score'):
            return True
        return False if reasons[0] == 'aborted' else None

    selected = [event for event in timeline if (start is None or event['flip'] >= start)
                and (end is None or event['flip'] <= end) and _within(event['flip'], after_flip, through_flip)]
    if outcome == 'kill':
        if any(event['kind'] == 'kill' and _same(event.get('actor'), actor)
               and _same(event.get('target'), target) and event['payload'].get('credited') is True for event in selected):
            return True
    else:
        if outcome == 'health_loss' and any(event['kind'] == 'damage' and _same(event.get('actor'), actor)
                                            and _measured_damage(event['payload']) for event in selected):
            return True
        kind, parse = ('health', _health) if outcome == 'health_loss' else ('motion', _motion)
        checked, readable = False, True
        for pair in _pairs(selected, kind, actor, parse, include_segment_start=kind == 'motion'):
            if pair is None:
                readable = False
                continue
            checked = True
            identity, before, after = pair
            if _observed(outcome, identity, before, after):
                return True
        if not checked or not readable:
            return None
    if start is None and any(_within(flip, after_flip, through_flip) for flip in other_starts):
        return None
    return False if _covers(selected, outcome, actor, target, after_flip, through_flip) else None
