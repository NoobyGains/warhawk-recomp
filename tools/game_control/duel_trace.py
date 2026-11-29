"""Diagnose a saved two-player duel trace without inferring missing gameplay events."""

import argparse
from bisect import bisect_right
from collections import Counter
import json
from pathlib import Path
import re
import sys

from .observe import native_records
from .proof import prove


FLIP = re.compile(r"^\[flip\] (\d+) at \d+ ms")
PAD = re.compile(r"^\[cellPad\] PAD_FILE press (0x[\da-f]+) port (\d+) reports (\d+)\b", re.I)
EVENTS = {"pistol_shot", "damage", "kill_credit"}


def _uint(value):
    return type(value) is int and value >= 0


def action_records(stream):
    """Read controller DUEL records, allowing one incomplete trailing write."""
    for number, line in enumerate(stream, 1):
        if " DUEL " not in line:
            continue
        try:
            row = json.loads(line.split(" DUEL ", 1)[1])
        except ValueError:
            if not line.endswith("\n"):
                return
            raise ValueError(f"invalid DUEL record at line {number}") from None
        if not isinstance(row, dict):
            raise ValueError(f"DUEL record at line {number} must be an object")
        yield row


def pad_admissions(stream):
    """Collect native pad admission signatures bracketed by the preceding guest flip."""
    flip = None
    for line in stream:
        if match := FLIP.match(line):
            flip = int(match[1])
        elif match := PAD.match(line):
            yield {"flip": flip, "port": int(match[2]), "mask": int(match[1], 16), "reports": int(match[3])}


def _slots(frame):
    players = frame.get("players")
    if not isinstance(players, list) or len(players) != 2 or any(not isinstance(player, dict) for player in players):
        return None
    if {p.get("slot") for p in players if _uint(p.get("slot"))} != {0, 1}:
        return None
    return tuple(sorted(players, key=lambda player: player["slot"]))


def _alive_pair(frame):
    pair = _slots(frame)
    if pair and all(p.get("alive") is True and _uint(p.get("pawn_id")) and p["pawn_id"] != 0 for p in pair):
        if pair[0]["pawn_id"] != pair[1]["pawn_id"]:
            return pair
    return None


def _score_sample(frame):
    pair = _slots(frame)
    if pair is None:
        return None
    return {"flip": frame["flip"], "players": [
        {"slot": p["slot"], **{key: p[key] if _uint(p.get(key)) else None for key in ("kills", "deaths")}}
        for p in pair]}


def _read_native(rows):
    flips, samples, events = [], [], {}
    all_events = Counter()
    total_samples = 0
    first_live_end = None
    last_flip = last_seq = -1
    for row in rows:
        flip, seq = row.get("flip"), row.get("seq")
        if not _uint(flip) or not _uint(seq) or flip < last_flip or seq <= last_seq:
            raise ValueError("native stream must contain increasing seq and nondecreasing guest flips")
        last_flip, last_seq = flip, seq
        kind = row.get("kind")
        if not isinstance(kind, str):
            raise ValueError("native record kind must be a string")
        if kind == "sample":
            total_samples += 1
            if first_live_end is not None:
                continue
            if row.get("round_live") is True and type(row.get("match_mode")) is int and row["match_mode"] == 0:
                flips.append(flip)
                samples.append(row)
            elif samples:
                first_live_end = flip
        elif kind in EVENTS:
            all_events[kind] += 1
            if samples and first_live_end is None:
                events[seq] = row
    return flips, samples, events, all_events, total_samples, first_live_end


def _matches_pad(action, through, admissions):
    hint = action.get("pad")
    if not isinstance(hint, str) or through is None:
        return None
    words = hint.split()
    try:
        mask, reports = int(words[0], 16), int(words[1])
    except (ValueError, IndexError):
        return None
    start = action["observation"]["flip"]
    matches = [event for event in admissions if event["port"] == 0 and event["mask"] == mask
               and event["reports"] == reports and _uint(event["flip"]) and start <= event["flip"] <= through]
    return matches[0] if len(matches) == 1 else None


def _native_ref(verify, field, kind, events, first, through):
    ref = verify.get(field)
    event = events.get(ref["seq"]) if isinstance(ref, dict) and _uint(ref.get("seq")) else None
    if event and ref == event and event["kind"] == kind and first <= event["flip"] <= through:
        return event
    return None


def _trace_attempt(run, action, verify, samples, index, events, admissions):
    first = action["observation"].get("flip")
    post = (verify or {}).get("observation")
    through = post.get("flip") if isinstance(post, dict) else None
    through = through if _uint(through) and first < through <= samples[-1]["flip"] else None
    pre = samples[index] if first - samples[index]["flip"] <= 90 else {}
    pair = _alive_pair(pre)
    pawns = action["observation"].get("native_pawns")
    if pair and (not isinstance(pawns, (tuple, list)) or list(pawns) != [p["pawn_id"] for p in pair]):
        pair = None
    selected = None
    if pair and pair[0].get("aim_valid") is True and pair[0].get("crosshair_target") == pair[1]["pawn_id"]:
        selected = {"source": "pre_fire_native_sample", "flip": pre["flip"], "target_pawn": pair[1]["pawn_id"]}
    result = {"action_id": action["action_id"], "from_flip": first, "through_flip": through,
              "pad_signature_match": _matches_pad(action, through, admissions), "target_selection": selected,
              "pistol_spawn": None, "attributed_health_loss": None, "native_credit": None}
    los = action.get("los")
    if not pair or through is None or not isinstance(los, dict) or los.get("clear") is not True:
        return result

    shooter, victim = pair
    shot = _native_ref(verify, "native_shot", "pistol_shot", events, first, through + 45)
    if not (shot and shot["seq"] > pre["seq"] and shot.get("slot") == 0 and shot.get("pawn_id") == shooter["pawn_id"]
            and shot.get("crosshair_target") == victim["pawn_id"] and _uint(shot.get("spawn_result")) and shot["spawn_result"] > 0):
        return result
    result["pistol_spawn"] = {"seq": shot["seq"], "flip": shot["flip"]}
    if selected is None:
        result["target_selection"] = {"source": "committed_pistol_spawn", "flip": shot["flip"], "target_pawn": victim["pawn_id"]}
    damage = _native_ref(verify, "native_damage", "damage", events, first, through + 45)
    if not (verify.get("p2_health_loss") is True and damage and damage["seq"] > shot["seq"] and damage.get("attacker_slot") == 0
            and _uint(shooter.get("network_slot")) and damage.get("attacker_network_slot") == shooter["network_slot"]
            and damage.get("victim_slot") == 1 and damage.get("victim_pawn_id") == victim["pawn_id"]):
        return result
    expected = [(p["pawn_id"], p.get("network_slot")) for p in pair]
    for sample in samples[index:]:
        if sample["seq"] > damage["seq"]:
            break
        bound = _slots(sample)
        if not bound or [(p.get("pawn_id"), p.get("network_slot")) for p in bound] != expected:
            return result

    scope = {"run": run, "round": "first_observed_live_dm_segment"}
    damage_event = dict(scope, kind="damage", actor=1, flip=damage["flip"],
                        payload={"life": victim["pawn_id"], "health_before": damage.get("health_before"),
                                 "health_after": damage.get("health_after")})
    if prove([damage_event], "health_loss", **scope, actor=1) is not True:
        return result
    result["attributed_health_loss"] = {"seq": damage["seq"], "flip": damage["flip"],
                                         "before": damage["health_before"], "after": damage["health_after"]}
    credit = _native_ref(verify, "native_credit", "kill_credit", events, first, through + 45)
    baseline = shooter.get("kills")
    if (damage["health_after"] == 0 and credit and credit["seq"] > damage["seq"]
            and (credit.get("killer_slot"), credit.get("victim_slot")) == (0, 1)
            and _uint(victim.get("network_slot")) and shooter["network_slot"] != victim["network_slot"]
            and (credit.get("killer_network_slot"), credit.get("victim_network_slot")) == (shooter["network_slot"], victim["network_slot"])
            and _uint(baseline) and _uint(credit.get("kills")) and credit["kills"] == baseline + 1):
        event = dict(scope, kind="kill", actor=0, target=1, flip=credit["flip"], payload={"credited": True})
        if prove([event], "kill", **scope, actor=0, target=1) is True:
            result["native_credit"] = {"seq": credit["seq"], "flip": credit["flip"], "kills": credit["kills"]}
    return result


def _next_probe(samples, attempts, recorded_fire, finish, score_review):
    if not samples:
        return "capture-live-duel-samples"
    if not attempts:
        if recorded_fire:
            return "capture-in-scope-fire-evidence"
        return "establish-controlled-shot-window" if finish else "wait-for-controlled-shot-window"
    if finish is None and attempts[-1]["through_flip"] is None:
        return "await-existing-fire-verification"
    if any(attempt["native_credit"] is not None for attempt in attempts):
        return "review-first-round-score" if not score_review else None
    if any(attempt["pistol_spawn"] is not None for attempt in attempts):
        return "trace-bounded-pistol-chain"
    if any(attempt["target_selection"] is not None for attempt in attempts):
        return "check-native-target-and-pistol-spawn"
    return "check-visual-versus-native-target"


def _by_action_id(rows, kind):
    indexed = {}
    for row in rows:
        number = row.get("action_id")
        if not _uint(number):
            continue
        if number in indexed:
            raise ValueError(f"duplicate duel {kind} action_id {number}")
        indexed[number] = row
    return indexed


def diagnose(native, actions, *, run, admissions=None, score_proof=None):
    """Describe observed first-live-segment evidence and choose an offline probe ID."""
    run = str(run)
    flips, samples, events, all_events, count, end = _read_native(native)
    admissions = list(admissions) if admissions is not None else None
    records = [row for row in actions if str(row.get("run")) == run]
    action_rows = [row for row in records if row.get("kind") == "action" and isinstance(row.get("action"), str)]
    indexed_actions = _by_action_id(action_rows, "action")
    port_probe_actions = {number: row.get("port") for number, row in indexed_actions.items() if row["action"] == "port_probe"}
    verified_ports = {port_probe_actions[row["action_id"]] for row in records if row.get("kind") == "verify"
                      and row.get("action") == "port_probe" and row.get("port_verified") is True
                      and _uint(row.get("action_id")) and port_probe_actions.get(row["action_id"]) in (1, 2)}
    verifies = _by_action_id((row for row in records if row.get("kind") == "verify" and row.get("action") == "fire"), "verify")
    finish = next((row for row in reversed(records) if row.get("kind") == "finish"), {})
    reason = finish.get("reason")
    bursts = finish.get("bursts") if _uint(finish.get("bursts")) else None
    fire_rows = [row for row in records if row.get("kind") == "action" and row.get("action") == "fire"]
    attempts = []
    for action in fire_rows:
        observation = action.get("observation")
        flip = observation.get("flip") if isinstance(observation, dict) else None
        if not _uint(flip) or not flips or not flips[0] <= flip <= flips[-1] or (end is not None and flip >= end):
            continue
        if action.get("port") != 1 or not _uint(action.get("action_id")):
            continue
        index = bisect_right(flips, flip) - 1
        attempts.append(_trace_attempt(run, action, verifies.get(action["action_id"]), samples, index, events, admissions or ()))
    paired = [pair for sample in samples if (pair := _alive_pair(sample))]
    selected = sum(p1.get("aim_valid") is True and p1.get("crosshair_target") == p2["pawn_id"] for p1, p2 in paired)
    scoped_events = Counter(event["kind"] for event in events.values())
    # An existing duel_evidence report may include an independent, reviewed score.
    frames = score_proof.get("p1_credit_frames") if score_proof else None
    reviewed = bool(score_proof and str(score_proof.get("run")) == run and score_proof.get("passed") is True
                    and score_proof.get("p1_credit_confirmed") is True and isinstance(frames, list) and frames
                    and all(isinstance(frame, str) and re.fullmatch(rf"run-{re.escape(run)}-t\d+\.png", frame) for frame in frames))
    recorded_fire = bool(fire_rows) or (bursts is not None and bursts > 0)
    return {"schema": 1, "run": run, "scope": "first_observed_live_dm_segment", "native_sample_records": count,
            "live_sample_records": len(samples), "live_window": {"first_flip": flips[0], "last_flip": flips[-1],
            "next_nonlive_sample_flip": end} if flips else None,
            "both_alive_pair_sample_records": len(paired), "p2_selected_sample_records": selected,
            "native_events_in_scope": dict(scoped_events), "native_events_out_of_scope": dict(all_events - scoped_events),
            "action_records_by_name": dict(Counter(row["action"] for row in action_rows)),
            "controller_verified_camera_ports": sorted(verified_ports),
            "action_records_with_blocked_los": sum(isinstance(row.get("los"), dict) and row["los"].get("clear") is False
                                                   for row in action_rows),
            "native_pad_admissions_by_port": dict(Counter(str(event["port"]) for event in admissions)) if admissions is not None else None,
            "native_r1_admissions_by_port": dict(Counter(str(event["port"]) for event in admissions if event["mask"] & 0x0800))
            if admissions is not None else None,
            "first_live_score_sample": _score_sample(samples[0]) if samples else None,
            "last_live_score_sample": _score_sample(samples[-1]) if samples else None,
            "fire_actions_out_of_scope": len(fire_rows) - len(attempts), "attempts": attempts,
            "finish_reason": reason, "controller_reported_fire_actions": bursts,
            "independent_score_review": True if reviewed else None,
            "next_probe": _next_probe(samples, attempts, recorded_fire, reason, reviewed), "absence_means_unknown": True}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=int, required=True)
    parser.add_argument("--native", type=Path, required=True, help="saved observer JSONL")
    parser.add_argument("--actions", type=Path, required=True, help="saved harness action log")
    parser.add_argument("--game-log", type=Path, help="native log with PAD_FILE admission markers")
    parser.add_argument("--duel-proof", type=Path, help="existing duel_evidence report JSON")
    args = parser.parse_args(argv)
    try:
        proof = json.loads(args.duel_proof.read_text(encoding="utf-8-sig")) if args.duel_proof else None
        if proof is not None and not isinstance(proof, dict):
            raise ValueError("duel proof must be an object")
        admissions = None
        if args.game_log:
            with args.game_log.open(encoding="utf-8-sig", errors="replace") as stream:
                admissions = list(pad_admissions(stream))
        with args.native.open(encoding="utf-8-sig") as native, args.actions.open(encoding="utf-8-sig") as actions:
            result = diagnose(native_records(native), action_records(actions), run=args.run, admissions=admissions, score_proof=proof)
        print(json.dumps(result, allow_nan=False, indent=2))
        return 0
    except (OSError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
