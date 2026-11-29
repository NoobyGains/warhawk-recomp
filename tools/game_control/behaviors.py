"""Read-only action-to-code crosswalk for the BCES00008 01.50 PPU ELF.

Records describe evidence for a behavior. They do not dispatch game calls or
report that the native port has demonstrated the behavior. The private index
confirms address ownership and supplies local RE labels when available.
"""

import csv
from dataclasses import asdict, dataclass
from pathlib import Path


SCHEMA_VERSION = 1
ELF_SHA256 = "f8da164d6a2b5baf9b71f5b8cad3f8d1cec01ec6be182f093cf59babe5d520ab"
RE = "work/re/full-pass/"
INDEX = RE + "functions.tsv"
DIVE = RE + "dives/codex/dive-"
LANE = "work/team/resume-20261129/"


@dataclass(frozen=True)
class Site:
    address: int
    role: str
    anchor: int | None = None


@dataclass(frozen=True)
class Behavior:
    ids: tuple[str, ...]
    sites: tuple[Site, ...]
    evidence: tuple[str, ...]
    limits: str = ""
    status: str = "mapped"


def _map(ids, evidence, *sites, limits="", status="mapped"):
    return Behavior(tuple(ids.split()), tuple(Site(*site) for site in sites), evidence, limits, status)


BEHAVIORS = (
    _map("boot.title", (DIVE + "ui-menus-hud.md", "kb/path-to-level.md"),
         (0x0014AB90, "Configure startup and queue preference loading."),
         (0x00372060, "Advance splash and title UI."),
         (0x00371798, "Handle title confirmation.")),
    _map("menu.local_setup menu.local_navigation_clean", (DIVE + "ui-menus-hud.md", LANE + "menu/REPORT.md"),
         (0x0036C360, "Dispatch Main Menu selection and select session mode."),
         (0x0025CBD0, "Update the sign-in screen and route session entry."),
         (0x0025A6E0, "Update the game session setup screen."),
         (0x00247AC8, "Update map option controls."),
         limits="Menu transitions are mapped. Commerce import dispatch and audible feedback require their own native checks."),
    _map("menu.host_match maps.offline_layout", (DIVE + "modes-rules.md", LANE + "placement/REPORT.md"),
         (0x00077AF0, "Apply mode, layout, asset stem and limits from the selected rotation entry."),
         (0x0024F7C0, "Build the selected level resource list."),
         (0x001B9DA0, "Load layout, globals and patch scripts."),
         (0x001C2190, "Gate level readiness and round start."),
         limits="A shared loading path cannot prove a specific map, layout or installed content was loaded."),
    _map("menu.pause_resume", (DIVE + "ui-menus-hud.md", "kb/try-it-yourself.md"),
         (0x001DBBE0, "Update the in-match menu."),
         (0x001D9B40, "Dispatch the selected in-match menu command."),
         (0x001D2AB0, "Return to the previous menu."),
         limits="Exact per-profile resume input and suspension behavior need a matched trace.", status="partial"),
    _map("menu.results", (DIVE + "modes-rules.md", LANE + "SESSION.md"),
         (0x001B8BB0, "Enter results phase and finalize the results flow."),
         (0x001E4440, "Open the round results UI."),
         (0x001D7C78, "Format player scores, kills and deaths from the result rows.")),
    _map("training.ground_combat.start", (DIVE + "ui-menus-hud.md", "kb/path-to-level.md"),
         (0x002763A8, "Populate the training mission list."),
         (0x00275998, "Accept a selection from the training mission list."),
         (0x001B9DA0, "Load the selected layout script alongside other mode scripts."),
         (0x001C2FC0, "Restore the on-foot spawn and call the optional script respawn entry.")),
    _map("training.ground_combat.complete training.vehicle_combat.complete training.warhawk_combat.complete "
         "training.flight_practice.complete", (RE + "dives/tvm3-scripts.tsv", DIVE + "modes-rules.md"),
         limits="Shared VM dispatch is identified. The per-lesson terminal objective or drone exercise success state is not mapped.",
         status="unmapped"),
    _map("local.spawn local.respawn", (DIVE + "modes-rules.md", LANE + "damage-re/REVIEW.md"),
         (0x00386B50, "Advance the dead-player menu and spawn selection flow."),
         (0x001C29E0, "Attach a spawned avatar to its player and apply the spawn transform."),
         (0x001C2FC0, "Restore health on the on-foot respawn path.", 0x001C3144),
         (0x001C37D0, "Select the vehicle or on-foot spawn branch."),
         limits="An avatar allocation may be reused. Confirm the same-round dead-to-live transition and backlink."),
    _map("local.split_two local.split_three local.split_four", (DIVE + "split-screen.md", LANE + "rungfour/REPORT.md"),
         (0x001C97E0, "Update local join slots."),
         (0x00077D60, "Bind a roster player to a local machine slot."),
         (0x00075B58, "Choose viewport layout from the assigned players."),
         (0x001B85E0, "Resolve the roster slot for a local viewport."),
         (0x001C8F58, "Render scoreboards for the occupied local viewports."),
         limits="Run 236 showed independent scripted camera response in three and four views. Physical pads and a full four-player round remain untested."),
    _map("local.round_time local.round_score local.sustained_match", (DIVE + "modes-rules.md", LANE + "SESSION.md"),
         (0x001BEB80, "Update round clock and evaluate host end condition."),
         (0x001BE888, "Find the leading score under the active mode's rules."),
         (0x001B90E0, "Latch the end reason and elapsed time."),
         (0x001B8BB0, "Finalize the round and transition to results."),
         limits="Duration, end condition, and per-run performance are separate observations."),
    _map("infantry.move_look", (DIVE + "camera.md", LANE + "grounddrive/REPORT.md"),
         (0x002F44D8, "Translate mapped stick input into infantry movement and look actions."),
         (0x002F6670, "Update the soldier's body motion."),
         (0x0015A9B8, "Resolve and update the player camera.")),
    _map("infantry.jump_crouch", (RE + "decomp/c/0x003CDAE0.c", RE + "decomp/c/0x003CD840.c"),
         limits="Named movement sound effects do not establish jump and crouch action transitions, their input profiles or state fields.",
         status="unmapped"),
    _map("infantry.pickup_switch", (DIVE + "weapons-damage.md", RE + "decomp/c/0x00300DA0.c"),
         (0x00375D10, "Check pickup eligibility."),
         (0x003767C0, "Grant the accepted pickup to the collector."),
         (0x00300DA0, "Read the selected weapon from inventory."),
         limits="Pickup and readback are mapped. The control-specific weapon selection transition is open.", status="partial"),
    _map("infantry.ladder", (DIVE + "physics-collision.md", RE + "decomp/c/0x003CDFE0.c"),
         limits="No exact ladder enter, climb or detach mapping has been established here. Ladder sound is an ancillary cue.",
         status="unmapped"),
    _map("infantry.aim_target", (LANE + "aim-re/REPORT.md", RE + "decomp/calls.tsv"),
         (0x00346120, "Score candidate aim actors and evaluate segment hit."),
         (0x003467E8, "Commit selected actor and allocation chunk to the local aim state."),
         (0x00346C68, "Choose local or replicated aim handling and check aim state."),
         limits="Selected aim actor does not establish HUD reticle color or subsequent damage."),
    _map("infantry.fire_ammo", (DIVE + "weapons-damage.md", LANE + "damage-re/REVIEW.md"),
         (0x00303488, "Emit a queued pistol shot and check projectile creation after the spawn call.", 0x00303920),
         (0x00302B50, "Emit the queued burst-rifle shot."),
         (0x002B6FC0, "Format selected-weapon ammo for the local HUD.")),
    _map("infantry.grenade infantry.special_weapons", (DIVE + "weapons-damage.md", "kb/path-to-level.md"),
         (0x00309488, "Advance the grenade firing and release cycle."),
         (0x00304800, "Fire a traced weapon shot."),
         (0x00309F88, "Emit a locked weapon shot."),
         (0x00308A88, "Update the deployable and grenade-like weapon cycle."),
         limits="Individual control profiles, projectile identities and lesson completion require separate confirmation.", status="partial"),
    _map("combat.health_loss", (DIVE + "weapons-damage.md", LANE + "damage-re/REVIEW.md"),
         (0x001457E8, "Apply eligible host avatar damage. Observe actual HP before and after subtraction.", 0x001459F4),
         (0x001A8590, "Filter and apply damage in the vehicle health pool."),
         (0x002B4390, "Draw current avatar HP divided by maximum HP.")),
    _map("combat.kill mode.deathmatch.score mode.team_deathmatch.score", (DIVE + "modes-rules.md", LANE + "damage-re/REVIEW.md"),
         (0x000EE760, "Decide kill/death accounting; observe the committed killer row increment.", 0x000EF0D4),
         (0x001D1CA8, "Format the real live kill and death rows."),
         (0x001C6EC8, "Draw the player or team totals for the active mode."),
         limits="A lethal branch may record a suicide or world death. Credit requires the actual increment and valid distinct actors."),
    _map("vehicle.mount_aircraft vehicle.mount_ground vehicle.seats_dismount", (DIVE + "ground-vehicles.md", LANE + "grounddrive/REPORT.md"),
         (0x002D74E0, "Process Hero seat interaction controls."),
         (0x00339C68, "Find an eligible vehicle seat."),
         (0x00145278, "Attach the avatar to the selected seat."),
         (0x00338A40, "Request a local seat switch."),
         (0x002DF0A0, "Leave the occupied seat."),
         limits="Observe actual seat ownership and role, and resolve the active control profile separately."),
    _map("vehicle.drive_jeep vehicle.drive_tank", (DIVE + "ground-vehicles.md", LANE + "grounddrive/REPORT.md"),
         (0x003A5F60, "Translate driver input into ground vehicle updates."),
         (0x00198110, "Apply drive and steering to ground dynamics."),
         (0x0019C338, "Prepare ground dynamics step and read vehicle transform."),
         limits="Code is shared. Qualify displacement against the actual jeep or tank identity."),
    _map("vehicle.turret_combat", (DIVE + "ground-vehicles.md", DIVE + "weapons-damage.md"),
         (0x0034E8D0, "Update gunner control, pose and weapon state."),
         (0x0019EF58, "Emit queued simple machine-gun shots."),
         (0x001A0AC8, "Update and fire the tank main gun."),
         (0x001A2620, "Update and fire the flak launcher."),
         limits="This mapping covers the listed weapon families. Fixed missile turret target and hit attribution remain open.", status="partial"),
    _map("flight.takeoff flight.controls", (DIVE + "aircraft-flight.md", LANE + "aircraft-re/REPORT.md"),
         (0x00168348, "Map pilot input and throttle to state-specific controls."),
         (0x00168BA8, "Switch active ship state."),
         (0x0017ABD0, "Integrate hover dynamics."),
         (0x00179C38, "Integrate flight dynamics."),
         (0x0017D1D0, "Update boost state."),
         (0x0017A408, "Check recent wheel contact."),
         limits="Aircraft pose and ground contact, rather than camera height alone, corroborate takeoff and landing."),
    _map("flight.air_weapons flight.missile_defense", (DIVE + "aircraft-flight.md", LANE + "aircraft-re/REPORT.md"),
         (0x00169388, "Update pilot primary and secondary weapon controls."),
         (0x0018D0C8, "Fire mounted aircraft weapon."),
         (0x0018BF48, "Update homing missile targeting and launch."),
         (0x001869B8, "Deploy Chaff through the aircraft weapon update."),
         limits="An emitted countermeasure is observable. Missile warning identity and broken-lock outcome are unresolved.", status="partial"),
    _map("flight.dogfight", (DIVE + "modes-rules.md", LANE + "aircraft-re/REPORT.md", LANE + "placement/REPORT.md"),
         (0x001C07D8, "Respawn the selected player into a vehicle."),
         (0x0016C868, "Update a pilot and dispatch the current ship state."),
         (0x001A8590, "Apply actual damage to a vehicle."),
         (0x000EE760, "Record player kill credit when eligible.", 0x000EF0D4),
         limits="These are shared primitives. Verify the specific Dogfight layout and tie each event to actual mounted aircraft."),
    _map("mode.capture_the_flag.score", (DIVE + "modes-rules.md", RE + "decomp/c/0x0010BB28.c"),
         (0x00109F40, "Check legal flag capture and award the configured team points."),
         (0x000EC160, "Record personal flag-capture statistics and bonus.")),
    _map("mode.zones.score", (DIVE + "modes-rules.md", RE + "decomp/c/0x000FD268.c"),
         (0x000FD268, "Update capture progress and ownership from team presence."),
         (0x000FE368, "Accumulate periodic Zone scores.")),
    _map("mode.hero.score", (DIVE + "modes-rules.md", "https://blog.playstation.com/?p=635"),
         (0x0011AF10, "Select an eligible replacement for the team's marked player."),
         (0x0011B4C8, "Update and replicate marked player state."),
         (0x000EE760, "Apply marked-player kill scoring rules.")),
    _map("mode.collection.score", (DIVE + "modes-rules.md", "https://blog.playstation.com/?p=635"),
         (0x0009BDE0, "Check the reactor deposit and credit the relevant team and players."),
         (0x000EBC38, "Record team Collection captures and personal bonus.")),
    _map("save.graceful_exit save.preferences_round_trip", (DIVE + "save-settings.md", "kb/exit-save.md"),
         (0x00149B50, "Queue eligible settings saves at graceful shutdown."),
         (0x00164100, "Encode and queue preferences for save."),
         (0x00164340, "Load preferences through the save buffer."),
         (0x00139160, "Run the guest save/load worker and callbacks.")),
    _map("save.map_rotation", (DIVE + "save-settings.md", "kb/exit-save.md"),
         (0x00080C08, "Request rotation storage synchronization."),
         (0x00080CA0, "Save or synchronize the selected rotation."),
         (0x00080F40, "Validate rotation storage and recover the playlist.")),
    _map("save.local_stats", (DIVE + "save-settings.md", DIVE + "modes-rules.md"),
         limits="Round tallies are mapped. Offline persistence and attribution to a local file remain unestablished.",
         status="unmapped"),
    _map("input.scripted_two_ports input.scripted_four_ports input.physical_pads input.keyboard_mouse",
         (DIVE + "split-screen.md", LANE + "pcproof/REPORT.md"),
         (0x00141FB0, "Poll PS3 pad state and maintain mapped device input."),
         (0x0013C680, "Update per-pad mappings."),
         (0x004A1E58, "Dispatch game UI controller actions."),
         limits="PAD_FILE, XInput, keyboard and mouse are host-side inputs. Guest pad symbols do not identify the active host adapter.",
         status="partial"),
    _map("audio.in_match", (DIVE + "sound-music.md", "kb/path-to-level.md"),
         (0x003D56C8, "Initialize audio output, Scream and game sound subsystems."),
         (0x003CB008, "Start an audible positioned sound-bank voice."),
         (0x003E1268, "Start in-game music."),
         (0x004EC980, "Fill the synth output ring."),
         limits="A guest audio submission does not establish the recorded host stream or audible cue."),
    _map("render.scene_parity", (DIVE + "render-materials.md", LANE + "visual/REPORT.md"),
         (0x003C1C90, "Execute application frame and submit presentation work."),
         (0x0014A120, "Collect and draw the world for each view."),
         (0x0041B5F8, "Draw collected scene items."),
         (0x00422188, "Bind material shader and texture inputs."),
         (0x00408DF0, "Wait for rendering progress and submit the guest flip."),
         limits="Validate actual pixels, paired reference frames and host presentation separately."),
    _map("runtime.execution_coverage", (RE + "spu/SPU.md", "kb/spu-coverage.md"),
         (0x004A1840, "Initialize SPURS job lists."),
         (0x004A12D0, "Wait on a stable job-list end marker."),
         (0x003C1C90, "Advance the frame and game execution."),
         limits="One PPU address cannot identify a generic SPU entry. SPU local-store PCs require image identity. Host interpreter counters determine fallback coverage."),
    _map("install.fresh_windows", ("docs/LOCAL-WINDOWS-BUILD.md", "kb/target-build.md"),
         limits="A Windows installation and launcher have no single guest PPU function.", status="unmapped"),
    _map("network.lan_native network.lan_interop", (DIVE + "lan-online-session.md", "kb/lan-protocol.md"),
         (0x0006DDF0, "Start LAN discovery request handling."),
         (0x0006DF68, "Update the discovery flow."),
         (0x0006B318, "Start the chosen host or client connection."),
         (0x000DEA18, "Handle a player join request."),
         limits="Discovery and connection functions do not prove multi-machine or cross-runtime interoperability."),
    _map("network.online_fan_server", (DIVE + "lan-online-session.md", "PLAN.md"),
         limits="Retail matchmaking call paths do not establish a third-party service contract.", status="unmapped"),
    _map("content.paid_boosters", ("kb/target-build.md", "kb/update-data.md"),
         limits="Expansion-specific behavior is outside the catalog's installed base scope.", status="unmapped"),
    _map("engine.spu_job_wait", (RE + "spine/SPINE.md", LANE + "clockfix/REVIEW.md"),
         (0x004A12D0, "Wait for a job-list marker and call the original timer fallback.", 0x004A1310),
         (0x004A1170, "Poll worker progress and recheck the end marker."),
         limits="The 0142 host fix and any observed recovery are separate from the guest symbol address."),
    _map("engine.spu_job_submit", (RE + "spu/SPU.md", RE + "spu/submit-calls.tsv", DIVE + "render-materials.md"),
         (0x00419558, "Build the scene sort job."),
         (0x00430188, "Submit the fragment-program permutation job."),
         (0x0043A970, "Submit viewport exposure analysis jobs."),
         (0x004EDDD8, "Build the audio synthesis block jobs."),
         limits="These are PPU submission sites. The worker PC requires the correct SPU image identity and image-specific table."),
    _map("engine.frame_clock", (DIVE + "frame-rate.md", LANE + "perf/REPORT.md"),
         (0x000228F0, "Advance the clock and update counters."),
         (0x003C1C90, "Run the main frame and call rendering, update and presentation."),
         (0x00408DF0, "Apply swap pacing and issue a guest flip."),
         limits="The console pacing request and actual host frame cadence are separate measurements."),
    _map("engine.post_process", (DIVE + "render-materials.md", LANE + "shaders/REPORT.md"),
         (0x00438108, "Resolve the scene and prepare dynamic gamma."),
         (0x00433B70, "Apply bloom and grading."),
         (0x0043B9D8, "Apply motion blur."),
         (0x00437578, "Run final display correction."),
         limits="Guest passes establish order and intent. They do not prove host shader or target correctness."),
    _map("engine.physics_collision", (DIVE + "physics-collision.md", LANE + "placement/REPORT.md"),
         (0x00013A50, "Step world rigid-body dynamics."),
         (0x00463610, "Submit the collision query batch."),
         (0x004659D0, "Run a single synchronous collision probe."),
         limits="A decoded static collision query does not establish current dynamic obstruction against players and vehicles."),
    _map("engine.voice", (DIVE + "sound-music.md", RE + "spu/SPU.md"),
         (0x00110A10, "Run the voice audio thread."),
         (0x0010EB70, "Submit mixer work."),
         limits="No microphone, device or peer playback verification is established by this mapping."),
    _map("engine.resource_loading", (DIVE + "file-formats.md", RE + "spine/SPINE.md"),
         (0x0015E8D8, "Load tile resources."),
         (0x00165050, "Start asynchronous world loading."),
         (0x00137790, "Look up a localized string in the active label set.")),
)


ENGINE_CONTRACTS = {
    "engine.spu_job_wait": (
        "Compare the job wait stack, the marker snapshot and subsequent flips.",
        ("runtime.ppu_wait", "runtime.spu_job_marker", "runtime.guest_flip"),
        "Identify the wait owner and determine whether it resumed after the marker completed.",
    ),
    "engine.spu_job_submit": (
        "Correlate a captured PPU submission with the selected SPU image and worker trace.",
        ("runtime.spu_submit", "runtime.spu_image", "runtime.spu_execution"),
        "Associate the submitted job with the actual image and recorded execution path.",
    ),
    "engine.frame_clock": (
        "Compare guest game time and flip timestamps with host elapsed time.",
        ("round.elapsed", "runtime.guest_flip", "runtime.elapsed", "performance.fps"),
        "Account for guest time and host cadence over the same advancing frame interval.",
    ),
    "engine.post_process": (
        "Compare output captures and the recorded display pass sequence.",
        ("render.pass", "render.render_target", "capture.scene_quality"),
        "Link the first visible defect to a pass and its input and output targets.",
    ),
    "engine.physics_collision": (
        "Compare engine cast result and offline decoded collision for the same ray.",
        ("world.ray", "world.collision_hit", "world.collision_distance"),
        "Establish hit and distance agreement for the selected query scope.",
    ),
    "engine.voice": (
        "Correlate captured audio callbacks with guest voice mixer work.",
        ("audio.voice", "runtime.spu_submit"),
        "Establish mixer submission and the expected audio stream delivery separately.",
    ),
    "engine.resource_loading": (
        "Correlate the observed resource request with the loaded world, tile or label.",
        ("runtime.resource_load", "round.map", "screen.state"),
        "Identify the selected resource and confirm the expected world or label is loaded.",
    ),
}


def _hex(address):
    return f"0x{address:08X}"


def _workspace(root):
    return Path(root) if root is not None else Path(__file__).resolve().parents[2]


def _index(root):
    rows = {}
    wanted = {site.address for behavior in BEHAVIORS for site in behavior.sites}
    try:
        with (_workspace(root) / INDEX).open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream, delimiter="\t")
            fields = {"address", "end", "row_kind", "name", "name_confidence"}
            if not fields.issubset(reader.fieldnames or ()):
                raise ValueError(f"Invalid columns in {INDEX}")
            for row in reader:
                address = int(row["address"], 16)
                if address in wanted:
                    if address in rows:
                        raise ValueError(f"Duplicate function index address {_hex(address)}")
                    rows[address] = row
    except FileNotFoundError:
        return None
    return rows


def _site(site, index):
    address = _hex(site.address)
    anchor = _hex(site.anchor) if site.anchor is not None else None
    result = {"address": address, "role": site.role, "anchor": anchor, "address_space": "guest_ppu"}
    if index is None:
        return dict(result, index_status="unavailable", name=None, name_confidence=None)
    row = index.get(site.address)
    if row is None:
        return dict(result, index_status="unmatched", name=None, name_confidence=None)
    invalid_anchor = site.anchor is not None and not site.address <= site.anchor < int(row["end"], 16)
    status = "invalid_anchor" if invalid_anchor else "function" if row["row_kind"] == "function" else "not_function"
    return dict(result, index_status=status, name=row["name"], name_confidence=row["name_confidence"],
                function_index=INDEX, decompile_path=RE + f"decomp/c/{address}.c")


def behaviors_for_symbol(address):
    """Return stable behavior IDs linked to an exact guest entry or anchor."""
    address = int(address, 16) if isinstance(address, str) else address
    if type(address) is not int or not 0 <= address <= 0xFFFFFFFF:
        raise ValueError("Expected a 32-bit guest PPU address")
    return tuple(id for row in BEHAVIORS for id in row.ids
                 if any(address == site.address or address == site.anchor for site in row.sites))


def behaviors_for_capability(id):
    """Return the linked behavior ID, even when the behavior is unmapped."""
    return (id,) if id not in ENGINE_CONTRACTS and any(id in row.ids for row in BEHAVIORS) else ()


def _record(row, id, index, capability):
    if capability:
        actions = [asdict(action) for action in capability.actions]
        observables = capability.required_observables
        postcondition = capability.postcondition
    elif id in ENGINE_CONTRACTS:
        action, observables, postcondition = ENGINE_CONTRACTS[id]
        actions = [{"kind": "observe", "control": action}]
    else:
        actions, observables, postcondition = [], (), None
    return {
        "id": id,
        "capability_id": capability.id if capability else None,
        "status": row.status,
        "confidence": "static" if row.sites else "unknown",
        "scope": capability.scope if capability else "engine" if id in ENGINE_CONTRACTS else "unknown",
        "symbols": [_site(site, index) for site in row.sites],
        "actions": actions,
        "observables": list(observables),
        "postcondition": postcondition,
        "evidence": list(row.evidence),
        "limits": row.limits,
    }


def behavior_catalog(root=None):
    """Describe mapped, partial and unmapped behaviors as standalone JSON data."""
    from .capabilities import CAPABILITIES

    capabilities = {capability.id: capability for capability in CAPABILITIES}
    index = _index(root)
    return {
        "schema_version": SCHEMA_VERSION,
        "target": {"title_id": "BCES00008", "update": "01.50", "elf_sha256": ELF_SHA256},
        "index": {"path": INDEX, "status": "missing" if index is None else "available"},
        "mapping_scope": "Read-only local evidence. A mapped function or index match does not verify live gameplay.",
        "behaviors": [_record(row, id, index, capabilities.get(id)) for row in BEHAVIORS for id in row.ids],
    }


def behavior_detail(id, root=None):
    """Return one behavior record, raising KeyError for an unknown ID."""
    for behavior in behavior_catalog(root)["behaviors"]:
        if behavior["id"] == id:
            return behavior
    raise KeyError(id)


def validate_behavior_catalog(root=None):
    """Check exact PPU entries and anchor ownership against the local index."""
    from .capabilities import CAPABILITIES

    catalog = behavior_catalog(root)
    ids = [row["id"] for row in catalog["behaviors"]]
    errors = []
    if len(set(ids)) != len(ids):
        errors.append("Duplicate behavior IDs")
    missing = sorted({capability.id for capability in CAPABILITIES} - set(ids))
    errors.extend(f"Missing capability link: {id}" for id in missing)
    index_available = catalog["index"]["status"] == "available"
    for row in catalog["behaviors"]:
        if row["scope"] == "unknown":
            errors.append(f"Unknown behavior scope: {row['id']}")
        if index_available:
            for site in row["symbols"]:
                if site["index_status"] != "function":
                    errors.append(f"{row['id']} {site['address']}: {site['index_status']}")
    return {"status": "invalid" if errors else "valid" if index_available else "unverified",
            "behaviors": len(ids), "errors": errors}
