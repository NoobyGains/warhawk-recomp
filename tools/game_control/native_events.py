"""Convert schema-1 native observer records to :mod:`game_control.proof`.

The observer samples ``round_live`` but lacks an authoritative round ID and
completion reason. Supply RoundBounds from reviewed controller/results or an
authoritative round transition. Use actual guest flips recorded by that evidence.
Bind the input file to the explicit run ID before passing its records here.
Raw records with a conflicting run ID or a restarted clock fail closed.

Proof actors are zero-based local roster slots. Local slots, network slots,
and pawn/object IDs are distinct. Deaths or scores in snapshots carry no kill
attribution. Hooks must match the same-flip roster, so a sampling interval of
one flip gives the best hook coverage. The native writer emits the sample
before the hooks on each sampled flip. Preserve that order when reading a
trace. Missing or later roster snapshots emit no positive hook proof.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from math import isfinite


LOCAL_SLOTS = (0, 1)
KINDS = ('sample', 'damage', 'pistol_shot', 'kill_credit')


def _uint(value, limit=None):
    return type(value) is int and value >= 0 and (limit is None or value < limit)


def _id(value):
    return _uint(value) or isinstance(value, str) and bool(value.strip())


def _same(left, right):
    return type(left) is type(right) and left == right


def _number(value):
    if type(value) not in (int, float):
        return False
    try:
        return isfinite(value)
    except OverflowError:
        return False


def _position(value):
    if isinstance(value, (list, tuple)) and len(value) == 3 and all(map(_number, value)):
        return tuple(value)
    return None


def _object(value):
    return _uint(value, 1 << 32) and value not in (0, 0xBDBDBDBD, 0xCDCDCDCD, 0xDDDDDDDD, 0xFFFFFFFF)


@dataclass(frozen=True)
class RoundBounds:
    """Verified inclusive round interval. Only a known ending has a reason."""

    run: str | int
    round_id: str | int
    start_flip: int
    end_flip: int | None = None
    end_reason: str | None = None
    ordinal: int = 1

    def __post_init__(self):
        if not _id(self.run) or not _id(self.round_id):
            raise ValueError('round bounds require run and round identities')
        if not _uint(self.start_flip) or not _uint(self.ordinal) or self.ordinal == 0:
            raise ValueError('round bounds require a start flip and positive ordinal')
        if self.end_flip is not None and (not _uint(self.end_flip) or self.end_flip <= self.start_flip):
            raise ValueError('round end must follow round start')
        if self.end_reason is not None and (self.end_flip is None or self.end_reason not in ('time', 'score', 'aborted')):
            raise ValueError('an ending reason requires a known end flip and recognized reason')


def _kind(record):
    fields = [record[key] for key in ('kind', 'type', 'event') if key in record and record[key] != 'event']
    if fields and fields[0] in KINDS and all(value == fields[0] for value in fields):
        return fields[0]
    return None


def _record_stream(records, run):
    flip, sequence, microseconds = -1, None, None
    last_sample_flip = None
    for row in records:
        if not isinstance(row, Mapping) or not _same(row.get('schema'), 1):
            raise ValueError('expected schema-1 native observer record')
        if 'run' in row and not _same(row['run'], run):
            raise ValueError('observer record belongs to a different run')
        current = row.get('flip')
        if not _uint(current) or current < flip:
            raise ValueError('observer flips must be nondecreasing within one run')
        if 'seq' in row:
            value = row['seq']
            if not _uint(value) or sequence is not None and value <= sequence:
                raise ValueError('observer sequence must increase within one run')
            sequence = value
        if 'monotonic_us' in row:
            value = row['monotonic_us']
            if not _uint(value) or microseconds is not None and value < microseconds:
                raise ValueError('observer clock went backwards within one run')
            microseconds = value
        flip = current
        kind = _kind(row)
        if kind == 'sample':
            if flip == last_sample_flip:
                raise ValueError('expected one sample per observer flip')
            last_sample_flip = flip
        yield row, kind


def _event(bounds, kind, flip, *, actor=None, target=None, **payload):
    return {'kind': kind, 'run': bounds.run, 'round': bounds.round_id, 'flip': flip,
            'actor': actor, 'target': target, 'payload': payload}


def _roster(value):
    if not isinstance(value, list):
        return {}
    players = {}
    for player in value:
        if not isinstance(player, Mapping) or not _uint(player.get('slot'), len(LOCAL_SLOTS)):
            continue
        slot = player['slot']
        if slot in players:
            return {}
        players[slot] = player
    networks = [p['network_slot'] for p in players.values() if _uint(p.get('network_slot'), 32)]
    return players if len(networks) == len(set(networks)) else {}


def _pawn(player):
    if (player and player.get('state') == 'present' and _object(player.get('pawn_id'))
            and _uint(player.get('network_slot'), 32)):
        return player['network_slot'], player['pawn_id']
    return None


def _hp(player):
    value = player.get('health')
    alive = player.get('alive')
    if _number(value) and value >= 0 and (alive is None or _same(alive, value > 0)):
        return value
    return None


def _motion(sample, player, life, qualify_motion):
    # An invalid motion event interrupts proof's comparison across this flip.
    unknown = {'life': life}
    health = _hp(player)
    if health is None or health == 0:
        return unknown
    vehicle = player.get('vehicle')
    if player.get('mounted') is not True or not isinstance(vehicle, Mapping):
        return unknown
    entity = vehicle.get('vehicle_id')
    position = _position(vehicle.get('position'))
    if not _object(entity) or position is None:
        return unknown
    if _same(vehicle.get('role'), 1):
        role = 'ground_driver'
    elif _same(vehicle.get('role'), 0) and any(_same(vehicle.get('model_id'), model) for model in (64, 65)):
        role = 'aircraft_pilot'
    else:
        return unknown

    airborne = False if vehicle.get('recent_wheel_contact') is True else None
    if qualify_motion is not None:
        motion = qualify_motion(sample, player, life)
        if (isinstance(motion, Mapping) and _same(motion.get('life'), life)
                and _same(motion.get('entity'), entity) and motion.get('role') == role
                and _position(motion.get('position')) == position
                and type(motion.get('airborne')) is bool and not (airborne is False and motion['airborne'])):
            airborne = motion['airborne']
    if airborne is None:
        return unknown
    # The same guest address can be reused for a different chassis.
    generation = vehicle.get('entity_id')
    if _uint(generation, 1 << 16):
        entity = f'{entity}:{generation}'
    return {'life': life, 'entity': entity, 'role': role, 'position': list(position), 'airborne': airborne}


def _damage(row, bounds, roster, bindings, lives):
    victim = row.get('victim_slot')
    if not _uint(victim, len(LOCAL_SLOTS)):
        return None
    pawn = _pawn(roster.get(victim))
    before, after = row.get('health_before'), row.get('health_after')
    if (pawn is None or not _same(row.get('victim_pawn_id'), pawn[1]) or victim not in lives
            or bindings[victim][1] == 0
            or not _number(before) or not _number(after) or not 0 <= after < before):
        return None
    attacker = row.get('attacker_slot')
    attacker_net = row.get('attacker_network_slot')
    if (not _uint(attacker, len(LOCAL_SLOTS)) or not _uint(attacker_net, 32)
            or not _same(roster.get(attacker, {}).get('network_slot'), attacker_net)):
        attacker = None
    return _event(bounds, 'damage', row['flip'], actor=victim, life=lives[victim],
                  health_before=before, health_after=after, attacker=attacker)


def _kill(row, bounds, roster):
    killer, victim = row.get('killer_slot'), row.get('victim_slot')
    kills = row.get('kills')
    if not (_uint(killer, len(LOCAL_SLOTS)) and _uint(victim, len(LOCAL_SLOTS)) and killer != victim
            and _uint(kills, 1 << 31) and kills > 0 and killer in roster and victim in roster):
        return None
    killer_net, victim_net = row.get('killer_network_slot'), row.get('victim_network_slot')
    if (not _uint(killer_net, 32) or not _uint(victim_net, 32) or killer_net == victim_net
            or not _same(roster[killer].get('network_slot'), killer_net)
            or not _same(roster[victim].get('network_slot'), victim_net)):
        return None
    baseline = roster[killer].get('kills')
    if _uint(baseline, 1 << 31) and kills < baseline:
        return None
    return _event(bounds, 'kill', row['flip'], actor=killer, target=victim, credited=True, kills=kills)


def normalize_events(records, *, run, bounds=None, qualify_motion=None):
    """Return proof inputs from a single native observer stream.

    ``qualify_motion(sample, player, life)`` may supply a same-snapshot proof
    motion payload from an independent qualified source, such as the flight
    policy's verified altitude above terrain. Chassis identity, role, and
    coordinates must agree with the native snapshot. The raw observer's
    motion alone establishes no contact or airborne state.

    Without verified bounds the result is empty. A round end needs a live
    sample, a subsequent non-live sample, a trace extending through the
    verified end flip, and no later live segment inside the bounds. This
    adapter never emits complete negative coverage from sampled records.
    A validated lethal hook can end a cached life between snapshot flips.
    Damage and kill proof still require same-flip roster evidence.
    """
    if not _id(run):
        raise ValueError('an explicit run identity is required')
    if bounds is None:
        return []
    if not isinstance(bounds, RoundBounds) or not _same(bounds.run, run):
        raise ValueError('round bounds belong to a different run')

    events, bindings, generations, lives = [], {}, {}, {}
    pending_deaths = set()
    roster, roster_flip = {}, None
    saw_live, saw_stop, reopened = False, False, False
    latest = None
    for row, kind in _record_stream(records, run):
        flip = latest = row['flip']
        if flip < bounds.start_flip or bounds.end_flip is not None and flip > bounds.end_flip:
            continue
        if kind == 'sample':
            live = row.get('round_live')
            if live is True and 'round_phase' in row and not _same(row['round_phase'], 0x0B):
                live = None
            if live is False and saw_live:
                saw_stop = True
            if saw_stop and live is True:
                reopened = True
            if live is True and not saw_stop and not saw_live:
                events.append(_event(bounds, 'round_start', bounds.start_flip, ordinal=bounds.ordinal))
                saw_live = True
            roster = _roster(row.get('players')) if live is True and not saw_stop else {}
            roster_flip = flip

            for slot in LOCAL_SLOTS:
                player = roster.get(slot)
                pawn = _pawn(player)
                old = bindings.get(slot)
                value = _hp(player) if pawn is not None else None
                if pawn is None:
                    if old is not None:
                        events.append(_event(bounds, 'despawn', flip, actor=slot))
                    bindings.pop(slot, None)
                    lives.pop(slot, None)
                    pending_deaths.discard(slot)
                    continue
                new_binding = old is None or pawn != old[0]
                respawn = (value is not None and value > 0 and old is not None
                           and (old[1] == 0 or slot in pending_deaths))
                if new_binding or respawn:
                    generations[slot] = generations.get(slot, 0) + 1
                    lives[slot] = f'{slot}:{generations[slot]}'
                    if old is not None:
                        events.append(_event(bounds, 'respawn', flip, actor=slot))
                if new_binding or value is not None:
                    pending_deaths.discard(slot)
                bindings[slot] = (pawn, old[1] if value is None and old is not None and pawn == old[0] else value)
                life = lives[slot]
                events.append(_event(bounds, 'health', flip, actor=slot, life=life, value=value))
                events.append(_event(bounds, 'motion', flip, actor=slot, **_motion(row, player, life, qualify_motion)))
        elif not saw_stop:
            if kind == 'damage':
                observed = _damage(row, bounds, roster, bindings, lives)
                if observed is not None:
                    slot = observed['actor']
                    health_after = observed['payload']['health_after']
                    if health_after == 0:
                        pending_deaths.add(slot)
                    if flip == roster_flip:
                        events.append(observed)
                        bindings[slot] = (bindings[slot][0], health_after)
            elif kind == 'kill_credit':
                observed = _kill(row, bounds, roster)
                if observed is not None:
                    victim = observed['target']
                    if victim in bindings:
                        pending_deaths.add(victim)
                    if flip == roster_flip:
                        events.append(observed)

    if saw_stop and not reopened and bounds.end_reason is not None and latest >= bounds.end_flip:
        events.append(_event(bounds, 'round_end', bounds.end_flip, reason=bounds.end_reason))
    return events
