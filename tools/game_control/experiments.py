"""Rank reproducible experiments by how many candidate explanations they separate.

Predictions are supplied by the investigator, independently for each hypothesis.
An omitted or null prediction never eliminates a hypothesis. Ranking uses the
worst outcome, without assuming probabilities or treating guesses as evidence.
The result describes comparisons under a single-cause model. Several faults
can coexist; an unexpected outcome is evidence to revise that model.
"""

import argparse
import json
from pathlib import Path


def compare(hypotheses, probes, *, observations=None, available=()):
    ids = list(hypotheses)
    if len(set(ids)) != len(ids) or any(not isinstance(h, str) or not h for h in ids):
        raise ValueError("hypothesis IDs must be unique nonempty strings")
    indexed = {}
    for probe in probes:
        name = probe["id"]
        if name in indexed:
            raise ValueError(f"duplicate probe: {name}")
        predictions = probe["predictions"]
        if set(predictions) - set(ids):
            raise ValueError(f"unknown hypothesis in {name}")
        if any(v is not None and not isinstance(v, str) for v in predictions.values()):
            raise ValueError("predicted outcomes must be labels or null")
        seconds = probe["game_seconds"]
        if type(seconds) is not int or seconds < 0:
            raise ValueError("game_seconds must be a nonnegative integer")
        indexed[name] = probe
    observed = observations or {}
    remaining = list(ids)
    for name, outcome in observed.items():
        predictions = indexed[name]["predictions"]
        if not isinstance(outcome, str) or not outcome:
            raise ValueError("observations must name measured outcomes")
        remaining = [h for h in remaining if predictions.get(h) in (None, outcome)]
    ranked = []
    for name, probe in indexed.items():
        if name in observed:
            continue
        preds = probe["predictions"]
        outcomes = sorted({preds[h] for h in remaining if preds.get(h) is not None})
        groups = {value: [h for h in remaining if preds.get(h) in (None, value)] for value in outcomes}
        eliminated = len(remaining) - max(map(len, groups.values()), default=len(remaining))
        missing = sorted(set(probe.get("requires", ())) - set(available))
        ranked.append(dict(id=name, game_seconds=probe["game_seconds"], requires_missing=missing,
                           outcomes=groups, worst_case_eliminated=eliminated,
                           discrimination_per_minute=60 * eliminated / max(1, probe["game_seconds"])))
    ranked.sort(key=lambda p: (bool(p["requires_missing"]), -p["discrimination_per_minute"],
                               p["game_seconds"], p["id"]))
    next_id = next((p["id"] for p in ranked if not p["requires_missing"] and p["worst_case_eliminated"]), None)
    return {"remaining": remaining, "next_probe": next_id, "probes": ranked}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("design", type=Path, help="JSON with hypotheses, probes, available and observations")
    args = parser.parse_args(argv)
    try:
        data = json.loads(args.design.read_text(encoding="utf-8"))
        print(json.dumps(compare(**data), indent=2))
    except (OSError, TypeError, ValueError, KeyError) as error:
        parser.exit(2, f"{error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
