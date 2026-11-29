"""Command-line access to local gameplay observations, evidence and controller plans."""

import argparse
import dataclasses
import importlib
import json
import sys
from pathlib import Path

from .observe import native_records, snapshot


def _encode(value):
    if isinstance(value, Path):
        return str(value)
    if dataclasses.is_dataclass(value):
        return dataclasses.asdict(value)
    raise TypeError(f"unsupported output type {type(value).__name__}")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m tools.game_control")
    commands = parser.add_subparsers(dest="command", required=True)
    # Keep each subsystem's complete CLI available from the same entry point.
    modules = {
        "symbols": ("symbols", "resolve a guest PC or function name and inspect its caller graph"),
        "models": ("models", "search the locally decoded model inventory"),
        "audio-cues": ("audio_cues", "resolve exact global-bank cues and guest callers"),
        "map-view": ("map_view", "render a local map and a recorded player path"),
        "code-coverage": ("code_coverage", "audit PPU, SPU and dynamic evidence"),
        "ghidra-marks": ("ghidra_marks", "export reviewed behavior links for the Ghidra project"),
        "ghidra-coverage": ("ghidra_coverage", "measure analysis coverage for the locally available game"),
        "experiments": ("experiments", "rank probes that can distinguish candidate explanations"),
        "duel-trace": ("duel_trace", "find the first unverified step in a recorded two-player duel"),
        "knowledge": ("knowledge", "query the local evidence graph and trace a fact to its source"),
        "model-links": ("model_links", "resolve skinned draws and animation channels to local joints"),
        "build-map-index": ("build_map_index", "build navigation and collision data from a local map"),
        "render-pipeline": ("render_pipeline", "trace guest and host stages through a recorded frame"),
        "render-evidence": ("render_evidence", "inspect changed pixels, draws and renderer diagnostics"),
        "cloud-probe": ("cloud_probe", "compare the cloud shader's sampled surfaces across captures"),
        "graphics-settings": ("graphics_settings", "compare graphics setting readers and recorded overrides"),
        "pilot": ("pilot", "plan or execute a bounded flight using observed aircraft state"),
        "aircraft-routes": ("aircraft_routes", "rank reviewed walking approaches from a native spawn sample"),
    }
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments and arguments[0] in modules:
        module = importlib.import_module("." + modules[arguments[0]][0], __package__)
        try:
            return module.main(arguments[1:])
        except (OSError, ValueError, RuntimeError, TimeoutError, KeyError) as error:
            print(str(error), file=sys.stderr)
            return 2
    for name, (_, description) in modules.items():
        commands.add_parser(name, help=description)

    obs = commands.add_parser("observe", help="show a snapshot from a local run or native capture")
    location = obs.add_mutually_exclusive_group(required=True)
    location.add_argument("--native", type=Path, help="native JSONL observer file")
    location.add_argument("--legacy", type=Path, help="native PORT_PEEKP log")
    location.add_argument("--run", type=int, help="local numbered Warhawk test log (PORT_PEEKP)")
    obs.add_argument("--flip", type=int, help="last allowed guest flip")

    ev = commands.add_parser("events", help="read native gameplay events in a flip interval")
    ev.add_argument("--native", type=Path, required=True)
    ev.add_argument("--kind")
    ev.add_argument("--from-flip", type=int, default=0)
    ev.add_argument("--through-flip", type=int)

    proof = commands.add_parser("prove", help="evaluate a game outcome over a reviewed round interval")
    proof.add_argument("outcome", choices=("health_loss", "kill", "round_complete"))
    proof.add_argument("--native", type=Path, required=True)
    proof.add_argument("--run", type=int, required=True)
    proof.add_argument("--round", dest="round_id", required=True)
    proof.add_argument("--start-flip", type=int, required=True, help="reviewed first flip of round")
    proof.add_argument("--end-flip", type=int, help="reviewed closing flip of round")
    proof.add_argument("--end-reason", choices=("time", "score", "aborted"))
    proof.add_argument("--actor", choices=(0, 1), type=int, help="local roster slot")
    proof.add_argument("--target", choices=(0, 1), type=int, help="local victim roster slot for kill")

    cap = commands.add_parser("capabilities", help="show known game tasks and their evidence")
    pick = cap.add_mutually_exclusive_group()
    pick.add_argument("--id")
    pick.add_argument("--coverage", action="store_true")

    beh = commands.add_parser("behaviors", help="trace a task to mapped game functions and evidence")
    behavior_query = beh.add_mutually_exclusive_group()
    behavior_query.add_argument("--id")
    behavior_query.add_argument("--validate", action="store_true")

    maps = commands.add_parser("maps", help="query map assets, layout registrations and placed objects")
    map_query = maps.add_subparsers(dest="query", required=True)
    map_query.add_parser("list")
    map_query.add_parser("audit")
    for query in ("info", "layouts", "layout", "find", "near"):
        sub = map_query.add_parser(query)
        sub.add_argument("map")
        if query in ("layout", "find", "near"):
            sub.add_argument("layout")
        if query == "find":
            sub.add_argument("name")
        if query == "near":
            sub.add_argument("xyz", nargs=3, type=float)
            sub.add_argument("--limit", type=int, default=10)
            sub.add_argument("--radius-ft", type=float)
            sub.add_argument("--role")
            sub.add_argument("--kind")
            sub.add_argument("--team")

    pad = commands.add_parser("pad", help="plan or deliver a bounded command through a managed pad mailbox")
    pad.add_argument("--manifest", type=Path, required=True)
    pad.add_argument("--slot", type=int, required=True)
    pad.add_argument("--button", action="append", default=[])
    pad.add_argument("--reports", type=int, default=1)
    pad.add_argument("--sticks", type=int, nargs=4, metavar=("LX", "LY", "RX", "RY"))
    pad.add_argument("--send", action="store_true", help="publish and await native admission")

    geo = commands.add_parser("world", help="query a decoded map using game coordinates in feet (z up)")
    geo.add_argument("map")
    geo.add_argument("query", choices=("locate", "height", "agl", "route", "los"))
    geo.add_argument("xyz", type=float, nargs=3)
    geo.add_argument("--to", type=float, nargs=3, metavar=("X", "Y", "Z"))
    geo.add_argument("--data-dir", type=Path)
    args = parser.parse_args(arguments)
    try:
        if args.command == "observe":
            path = args.native or args.legacy
            if args.run is not None:
                if args.run < 1:
                    parser.error("run must be a positive integer")
                path = Path(__file__).resolve().parents[2] / "work" / "port-0150" / "logs" / f"run-{args.run}.log"
            result = snapshot(path, at_flip=args.flip, source="native" if args.native else "legacy")
            if result is None:
                print(json.dumps({"snapshot": None, "reason": "no sampled frame in this interval"}))
                return 1
        elif args.command == "events":
            if args.from_flip < 0 or (args.through_flip is not None and args.through_flip < args.from_flip):
                parser.error("provide an increasing, nonnegative guest flip interval")
            with args.native.open(encoding="utf-8") as stream:
                for row in native_records(stream):
                    if "players" in row:
                        continue
                    if args.kind and row.get("kind", row.get("event")) != args.kind:
                        continue
                    flip = row.get("flip")
                    if type(flip) is int and flip >= args.from_flip and (args.through_flip is None or flip <= args.through_flip):
                        print(json.dumps(row, allow_nan=False))
            return 0
        elif args.command == "prove":
            from .native_events import RoundBounds, normalize_events
            from .proof import prove
            if args.outcome != "round_complete" and args.actor is None:
                parser.error("--actor is required for player outcomes")
            if args.outcome == "kill" and (args.target is None or args.target == args.actor):
                parser.error("kill requires distinct --actor and --target slots")
            bounds = RoundBounds(args.run, args.round_id, args.start_flip, args.end_flip, args.end_reason)
            with args.native.open(encoding="utf-8") as stream:
                evidence = normalize_events(native_records(stream), run=args.run, bounds=bounds)
            verdict = prove(evidence, args.outcome, run=args.run, round=args.round_id,
                            actor=args.actor, target=args.target)
            result = {"outcome": args.outcome, "verified": verdict, "bounds": bounds,
                      "actor": args.actor, "target": args.target, "source": args.native}
        elif args.command == "behaviors":
            from .behaviors import behavior_catalog, behavior_detail, validate_behavior_catalog
            result = (validate_behavior_catalog() if args.validate else
                      behavior_detail(args.id) if args.id else behavior_catalog())
        elif args.command == "maps":
            from .maps import MapAtlas
            atlas = MapAtlas()
            if args.query == "list":
                result = atlas.maps()
            elif args.query == "audit":
                result = atlas.audit()
            elif args.query == "info":
                result = atlas.map_info(args.map)
            elif args.query == "layouts":
                result = atlas.layouts(args.map)
            elif args.query == "layout":
                result = atlas.layout(args.map, args.layout)
            elif args.query == "find":
                result = atlas.find(args.map, args.layout, args.name)
            else:
                result = atlas.near(args.map, args.layout, args.xyz, limit=args.limit, radius_ft=args.radius_ft,
                                    role=args.role, kind=args.kind, team=args.team)
        elif args.command == "pad":
            from .pad import PadCommand, PadError, PadTransport
            command = PadCommand(buttons=tuple(args.button), reports=args.reports,
                                 sticks=tuple(args.sticks) if args.sticks else None)
            try:
                transport = PadTransport.from_manifest(args.manifest)
                result = transport.send(args.slot, command) if args.send else transport.plan(args.slot, command)
            except PadError as error:
                raise ValueError(str(error)) from error
        elif args.command == "world":
            from .world import load_local_world
            world = load_local_world(args.map, data_dir=args.data_dir)
            xyz = tuple(args.xyz)
            if args.query in ("route", "los"):
                if args.to is None:
                    parser.error("--to is required for route and los")
                method = world.route if args.query == "route" else world.line_of_sight
                result = method(xyz, tuple(args.to))
            else:
                result = {"locate": world.locate, "height": world.ground_height,
                          "agl": world.altitude_agl}[args.query](xyz)
        else:
            from .capabilities import catalogue, coverage, get_capability
            result = coverage() if args.coverage else get_capability(args.id) if args.id else catalogue()
        print(json.dumps(result, default=_encode, allow_nan=False, indent=2))
        return 0
    except (OSError, ValueError, KeyError) as error:
        print(str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
