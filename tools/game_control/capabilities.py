"""Evidence and action requirements for the BCES00008 01.50 game-control API.

The catalogue is a versioned inventory. It is independent of any live game,
runner, optional decoder, and unpublished local capture directory.
"""

import argparse
from dataclasses import asdict, dataclass
import json


SCHEMA_VERSION = 1
TARGET = {
    "title_id": "BCES00008",
    "update": "01.50",
    "platform": "native Windows",
    "content": "base disc and installed update, no paid boosters",
    "evidence_snapshot": "2026-11-29",
}
EVENT_FIELDS = ("kind", "run", "round", "flip", "actor", "target", "payload")
EVIDENCE_LEVELS = {
    "verified": "A historical native run showed this row's postcondition.",
    "mapped": "The game path and verification condition are identified, with native result evidence still open.",
    "unknown": "A named surface has unresolved intended behavior or insufficient evidence for a concrete contract.",
}

PLAN = "PLAN.md#6-definition-of-playable"
STATUS = "docs/STATUS.md"
ROADMAP = "docs/NATIVE-PORT-ROADMAP.md"
LOCAL_ROUTE = "kb/path-to-level.md"
SPLIT = "kb/split-screen.md"
SAVE = "kb/exit-save.md"
PLAY = "kb/try-it-yourself.md"
ACTION_ROUTE = "work/team/lead-20261128/harness/RUNG3-ROUTE.md"
LANE = "work/team/resume-20261129/"
INTEGRATION = "work/team/lead-20261128/integration/status.txt"
TRAINING_SOURCE = "https://blog.playstation.com/?p=1120"
MODES_SOURCE = "https://blog.playstation.com/?p=635"


@dataclass(frozen=True)
class Action:
    kind: str
    control: str


@dataclass(frozen=True)
class Capability:
    id: str
    game_path: str
    required_observables: tuple[str, ...]
    actions: tuple[Action, ...]
    postcondition: str
    proof: str
    evidence: tuple[str, ...]
    gaps: str
    outcomes: tuple[str, ...] = ()
    scope: str = "baseline"
    api_observation_verified: bool = False
    api_action_verified: bool = False
    api_execution_verified: bool = False


def _task(id, path, observables, actions, postcondition, proof, evidence, gaps,
          *, outcomes=(), scope="baseline"):
    return Capability(id, path, tuple(observables.split()), tuple(Action(*action) for action in actions),
                      postcondition, proof, evidence, gaps, outcomes, scope)


CAPABILITIES = (
    _task("boot.title", "Cold native launch → title",
          "screen.state screen.distinct_colors runtime.elapsed",
          (("launch", "Start the native runner with the pinned guest program."),),
          "Each of five cold starts reaches the recognizable title within 120 seconds with at least 1,000 distinct colors.",
          "mapped", (PLAN, ROADMAP), "Title was seen. A qualifying cold frame and five-run series are open."),
    _task("menu.local_setup", "Title → Main Menu → Local Games → LAN Login → LAN Home → Create Game → Game Options",
          "screen.state menu.tab menu.selection",
          (("press", "P1 START at the title. Use the D-pad to select Local Games and CROSS to enter."),
           ("press", "CROSS on LAN Login. Select Create Game and move right to Game Options.")),
          "Game Options is identified by a current capture after LAN Home loaded.",
          "verified", (LOCAL_ROUTE, STATUS, INTEGRATION + "#L99"), "The public API has no qualifying run."),
    _task("menu.local_navigation_clean", "Title → Local Games → Create Game → Game Options → back",
          "screen.state menu.tab audio.music audio.effects runtime.unresolved_imports",
          (("navigate", "Run the Local Games setup path, change and restore a Game Options value, then CIRCLE back."),),
          "Five runs show the expected screens and intelligible navigation audio, with no unimplemented import on the path.",
          "mapped", (PLAN, LANE + "menu/REPORT.md"), "Candidate-10 commerce registration is staged; live dispatch and five-run gate remain open."),
    _task("menu.host_match", "Local Games → Create Game → Game Options → Start Game",
          "menu.map menu.mode menu.layout menu.time_limit screen.state",
          (("navigate", "Set map, mode, layout and timer using the Game Options rows and observed labels."),
           ("press", "CIRCLE to return to the tabs, select Start Game, then CROSS.")),
          "Configured map, mode, layout and timer are confirmed, and the matching initial spawn map loads.",
          "verified", (STATUS, LANE + "placement/REPORT.md"), "Coverage outside the calibrated Island Outpost paths is incomplete."),
    _task("menu.pause_resume", "Active local match → in-match menu → resume",
          "screen.state menu.selection players[].state",
          (("press", "Use the PC control profile's Esc pause input, then use the visible Resume or Back command."),),
          "The same round and player resume live input after the menu closes.",
          "mapped", (PLAY, "work/team/lead-20261128/pc-shell/OWNER-TEST-KBM.md"),
          "Pad/menu variants, scorecard behavior and native resume are uncalibrated."),
    _task("menu.results", "Game Over → Overview → Player Scores",
          "screen.state round.map round.mode round.layout round.elapsed round.results players[].slot",
          (("press", "Advance the Game Over tabs with P1 D-pad RIGHT until Player Scores is selected."),),
          "Overview identifies round and outcome, and Player Scores displays the expected participants.",
          "verified", (STATUS, LANE + "SESSION.md"), "Historical TDM and DM evidence. Other result layouts remain open.",
          outcomes=("round_complete",)),
    _task("training.ground_combat.start", "Training → Ground Combat → Eucadia",
          "screen.state training.mission training.objective players[].alive",
          (("press", "From Main Menu select Training, Ground Combat, then CROSS through the introduction and spawn selection."),),
          "Eucadia shows a live soldier with a HUD, the introduction dismissed and a waypoint/objective visible.",
          "verified", (LOCAL_ROUTE, LANE + "SESSION.md"), "The verified spawn leaves lesson completion open."),
    _task("training.ground_combat.complete", "Training → Eucadia → Ground Combat lessons",
          "training.mission training.objective training.complete players[].position players[].crosshair_target",
          (("play", "Follow the waypoint and weapon prompts. Use sticks for movement and aim, CROSS to jump, R1 to fire and L1 to throw a frag."),
           ("play", "Use the displayed weapon, ladder, scope, air-strike and mine controls for their objectives.")),
          "The briefing advances through the lesson objectives to the terminal completion state.",
          "mapped", (LOCAL_ROUTE, ACTION_ROUTE, TRAINING_SOURCE), "Native objective-by-objective progression and completion are unmeasured."),
    _task("training.vehicle_combat.complete", "Training → Vehicle Combat",
          "training.mission training.objective training.complete players[].position players[].vehicle players[].seat",
          (("navigate", "Select Vehicle Combat from the Training mission list."),
           ("play", "Mount a 4×4 and tank, follow waypoints, switch seats, and destroy the prompted targets with the mounted weapons.")),
          "Vehicle Combat completes after the required drive, seat and weapon objectives.",
          "mapped", (LOCAL_ROUTE, ACTION_ROUTE, TRAINING_SOURCE), "Native load, controls and completion need an observed run."),
    _task("training.warhawk_combat.complete", "Training → Warhawk Combat",
          "training.mission training.objective training.complete players[].vehicle players[].seat players[].crosshair_target",
          (("navigate", "Select Warhawk Combat in Training."),
           ("play", "Follow the hover, flight, afterburner, machine-gun, missile and defensive prompts as they appear.")),
          "Warhawk Combat completes after its required aircraft objectives.",
          "mapped", (LOCAL_ROUTE, ACTION_ROUTE, TRAINING_SOURCE), "Native lesson sequence and completion are unmeasured."),
    _task("training.flight_practice.complete", "Training → Flight Practice → three-minute attack drone exercise",
          "training.mission training.objective training.complete training.score round.elapsed players[].vehicle",
          (("navigate", "Select Flight Practice in Training."),
           ("play", "Fly the aircraft, attack a target with the selected aircraft weapon, and reach the three-minute end.")),
          "The exercise shows time elapsed and a positively scored target kill in its final result.",
          "mapped", (LOCAL_ROUTE, ACTION_ROUTE, TRAINING_SOURCE), "Native drone, scoring and result signals are uncalibrated."),
    _task("local.spawn", "Local Games → selected round → Spawn Select → active player",
          "screen.state players[].slot players[].state players[].pawn_id players[].alive",
          (("press", "Use CROSS on a selectable spawn point after confirming the player's Spawn Select screen."),),
          "The intended player's selected spawn changes to a live soldier in the same round.",
          "verified", (STATUS, LANE + "SESSION.md"), "Spawn selection and traversal remain open outside the known local routes."),
    _task("local.respawn", "Local match → death → Spawn Select → respawn",
          "players[].slot players[].state players[].pawn_id players[].alive round.id",
          (("press", "After the respawn choice becomes available, select a point and press CROSS on that player's pad."),),
          "The same player slot becomes alive with a fresh pawn in the ongoing round.",
          "mapped", (INTEGRATION, ACTION_ROUTE), "Run 220 reached a death and respawn map. Fresh pawn identity was not established."),
    _task("local.split_two", "Island Outpost → live P1 → P2 join → two active views",
          "players[].slot players[].state players[].pawn_id players[].alive capture.views",
          (("press", "Press START on pad 2 while P1 is live, then CROSS on P2's own spawn map."),),
          "Both live soldiers and their separate HUDs appear in the left and right panes.",
          "verified", (SPLIT, STATUS, LANE + "SESSION.md"), "The native result used scripted pads. Physical input and API confirmation are open."),
    _task("local.split_three", "Local match → active P1/P2 → P3 join → three active panes",
          "players[].slot players[].state players[].pawn_id players[].alive capture.views",
          (("press", "Press START on pad 3 while the first two players are active, then CROSS on P3's spawn map."),
           ("move_stick", "Turn each player's camera in a separate interval to identify the responding pane.")),
          "Three distinct live panes have the expected HUDs and numbered guests, and each scripted pad independently turns its assigned camera.",
          "verified", (SPLIT, "https://github.com/NoobyGains/warhawk-recomp/issues/13#issuecomment-7260378778"), "Run 236 tested scripted camera input. Physical controllers and a complete three-player round remain open."),
    _task("local.split_four", "Local match → three active players → P4 join → four active panes",
          "players[].slot players[].state players[].pawn_id players[].alive capture.views",
          (("press", "Press START on pad 4, then CROSS on P4's spawn map."),
           ("move_stick", "Turn each player's camera separately to bind their viewport to their pad.")),
          "Four distinct live views are present with the numbered guests, each camera responding independently to its own scripted pad.",
          "verified", (SPLIT, "https://github.com/NoobyGains/warhawk-recomp/issues/13#issuecomment-7260378778"), "Run 236 used scripted pads and ended before results; physical controllers and a complete four-player round remain open."),
    _task("local.round_time", "Local match → Time Expired → Game Over",
          "round.id round.time_limit round.elapsed round.results runtime.fatal runtime.device_removed",
          (("wait", "Let the configured local round finish on its own timer."),),
          "Results show the selected map/mode/layout and elapsed limit under a Time Expired outcome.",
          "verified", (STATUS, LANE + "SESSION.md"), "Historical five-minute TDM and ten-minute DM evidence. Cross-mode checks remain open.",
          outcomes=("round_complete",)),
    _task("local.round_score", "Local match → configured Score Limit → Game Over",
          "round.score_limit round.results events[]",
          (("navigate", "Select a finite score limit for a valid local mode."),
           ("play", "Score legitimate in-mode events until the configured score threshold is reached.")),
          "Verified credited events reach the threshold and the results attribute round end to score.",
          "mapped", (PLAN, STATUS), "A score-limit round closure with causal event evidence is still open.", outcomes=("round_complete",)),
    _task("local.sustained_match", "Island Outpost → ten-minute two-player Death Match",
          "round.elapsed round.results capture.views performance.fps runtime.fatal runtime.device_removed",
          (("play", "Run the required local split match three times on the pinned candidate."),),
          "Three runs preserve both clean views, finish a full ten-minute round, average at least 25 FPS and exit without a fatal error.",
          "mapped", (PLAN, LANE + "SESSION.md", INTEGRATION), "Individual timed results exist. The three qualifying runs are open."),
    _task("infantry.move_look", "Island Outpost / Death Match / Main Base → live soldier",
          "players[].slot players[].state players[].position players[].camera_eye players[].camera_forward capture.views",
          (("move_stick", "Use the left stick for displacement and right stick for the view, sending separate measured pulses."),),
          "Matched views and camera samples show the selected soldier moving and turning after the corresponding inputs.",
          "verified", (ACTION_ROUTE, INTEGRATION, LANE + "grounddrive/steering/REPORT.md"),
          "Run 220 showed movement and heading changes. The legacy avatar position candidate can freeze while the camera moves."),
    _task("infantry.jump_crouch", "Training → Ground Combat character movement",
          "players[].state players[].position players[].alive",
          (("press", "Press CROSS to jump."), ("hold", "Hold CIRCLE to crouch under the documented stock profile.")),
          "A jump produces takeoff and landing, and crouch produces the requested stance change.",
          "mapped", (ACTION_ROUTE,), "Crouch, jump and per-profile controls need matched native evidence."),
    _task("infantry.pickup_switch", "Training → Ground Combat rifle pickup or Local Games → on-foot pickup",
          "players[].position players[].state players[].weapon players[].ammo",
          (("move_stick", "Walk through the desired weapon pickup."),
           ("press", "Select the weapon on the displayed D-pad weapon cross.")),
          "The selected weapon and ammo change for the intended player after crossing the pickup.",
          "mapped", (ACTION_ROUTE, LANE + "combined/REPORT.md"), "Current evidence does not bind pickup identity and the weapon change."),
    _task("infantry.ladder", "Training → Ground Combat ladder objective",
          "players[].state players[].position",
          (("press", "Use the displayed mount input beside the ladder."),
           ("move_stick", "Climb with left stick forward. CROSS detaches per the stock tutorial.")),
          "The player enters the ladder state, ascends and arrives at the traversal endpoint.",
          "mapped", (ACTION_ROUTE,), "Native ladder state and profile-resolved mount input are unmeasured."),
    _task("infantry.aim_target", "Local Death Match → P1 facing an opposing live P2",
          "players[].slot players[].alive players[].camera_eye players[].camera_forward players[].crosshair_target",
          (("move_stick", "Use short right-stick yaw and pitch commands with fresh aim feedback."),),
          "The reticle or trusted game state identifies the intended live opponent at that flip.",
          "mapped", (ACTION_ROUTE, INTEGRATION), "Run 220 showed a red reticle, but target identity and freshness need evidence."),
    _task("infantry.fire_ammo", "Ground Combat or Local Death Match → infantry pistol/rifle",
          "players[].state players[].weapon players[].ammo events[]",
          (("press", "Tap R1 with a pistol equipped."), ("hold", "Hold R1 with a rifle equipped.")),
          "A game-side shot observation and same-player ammo decrease follow the accepted input.",
          "mapped", (ACTION_ROUTE, INTEGRATION), "R1 bursts were accepted in run 220; same-shot ammo and weapon identity evidence is open."),
    _task("infantry.grenade", "Training → Ground Combat frag objective",
          "players[].crosshair_target players[].ammo events[]",
          (("press", "Aim and press L1 with a frag grenade available."),),
          "A grenade is released by the intended soldier and their grenade count falls.",
          "mapped", (ACTION_ROUTE,), "Native grenade release/impact and inventory binding are open."),
    _task("infantry.special_weapons", "Training → Ground Combat special-weapon objectives",
          "training.objective players[].weapon players[].crosshair_target events[]",
          (("play", "Follow the tutorial weapon cross to equip the rocket launcher, flamethrower, sniper rifle, binoculars and mines."),
           ("play", "Use the shown R1 hold/release or tap and zoom controls for each exercise.")),
          "The selected weapons visibly produce their own effects and the corresponding drone or placement objective advances.",
          "mapped", (ACTION_ROUTE,), "Exact native zoom, slot decoding and per-weapon postconditions need replay evidence."),
    _task("combat.health_loss", "Island Outpost / Death Match / Main Base → controlled infantry or vehicle encounter",
          "players[].slot players[].pawn_id players[].alive players[].health players[].crosshair_target events[]",
          (("hold", "Aim at a chosen target and send bounded R1 fire while other sources of damage stay controlled."),),
          "Same-round before/after samples show the identified target's health loss, linked to the firing actor and target.",
          "mapped", (INTEGRATION, LANE + "killcheck/REPORT.md"), "Run 220 showed reduced P2 HUD health without decisive shot attribution.",
          outcomes=("health_loss",)),
    _task("combat.kill", "Island Outpost / Death Match / Main Base → two live opposing soldiers",
          "players[].slot players[].pawn_id players[].alive players[].health events[] round.results",
          (("hold", "Fire aimed R1 bursts at the identified opponent, then inspect the end-of-round Player Scores."),),
          "Within the same round, the game credits the killer's kills and the intended victim's death. A suicide does not satisfy this condition.",
          "mapped", (LANE + "killcheck/REPORT.md", INTEGRATION), "Run 220 ended with zero kills and a negative point. A positive credited kill is open.",
          outcomes=("kill",)),
    _task("vehicle.mount_aircraft", "Island Outpost / Team Death Match / Island Battle → helipad aircraft",
          "players[].state players[].position players[].vehicle players[].seat",
          (("move_stick", "Approach the parked aircraft at the usable mount side."),
           ("hold", "Use the observed CIRCLE mount input on the run-182 profile. Resolve the active profile when it differs.")),
          "The player visibly enters the aircraft and switches to the aircraft HUD.",
          "verified", (INTEGRATION + "#L99", ACTION_ROUTE),
          "Run 182 mounted via CIRCLE. Stock tutorial names SQUARE. Direct seat and profile evidence remains open."),
    _task("vehicle.mount_ground", "Vehicle Combat or Island Outpost / Death Match / Main Base → 4×4 or tank",
          "players[].state players[].position players[].vehicle players[].seat",
          (("move_stick", "Approach the vehicle from outside its hull."), ("press", "Use the active profile's mount control.")),
          "The intended player occupies the driver seat of the selected 4×4 or tank.",
          "mapped", (ACTION_ROUTE, LANE + "grounddrive/REPORT.md"), "The approaches and seat layout were read offline. Native ground mount is open."),
    _task("vehicle.drive_jeep", "Vehicle Combat or Island Outpost / Death Match / Main Base → 4×4 driver",
          "players[].position players[].vehicle players[].seat events[]",
          (("hold", "With driver seat confirmed, hold R2 and steer; test L2 brake/reverse separately."),),
          "The same chassis travels at least 15 feet under throttle, changes heading under steering and slows under braking.",
          "mapped", (ACTION_ROUTE, LANE + "grounddrive/REPORT.md"), "Native seat and chassis movement are unmeasured.", outcomes=("drive",)),
    _task("vehicle.drive_tank", "Vehicle Combat or Island Outpost / Death Match / Main Base → tank driver",
          "players[].position players[].vehicle players[].seat events[]",
          (("hold", "With driver seat confirmed, apply R2 throttle, left-stick steering and an independent L2 brake/reverse command."),),
          "The same tank travels at least 15 feet and changes direction in response to input while the player retains the driver seat.",
          "mapped", (ACTION_ROUTE, LANE + "grounddrive/REPORT.md"), "The tank corridor is statically mapped. Chassis motion remains open.", outcomes=("drive",)),
    _task("vehicle.seats_dismount", "Vehicle Combat → occupied 4×4, tank or aircraft",
          "players[].state players[].vehicle players[].seat",
          (("hold", "Hold the profile's seat-menu control, choose a free seat with D-pad, then release."),
           ("press", "Use the short dismount control from a safe stationary vehicle.")),
          "Player identity is stable through the seat transition, then returns to a live on-foot state after dismount.",
          "mapped", (ACTION_ROUTE, LANE + "grounddrive/REPORT.md"), "Seat transitions and the active profile mapping need native proof."),
    _task("vehicle.turret_combat", "Vehicle Combat → 4×4 gunner, tank cannon or fixed machine-gun/flak/missile turret",
          "players[].vehicle players[].seat players[].crosshair_target training.objective events[]",
          (("move_stick", "Aim from the confirmed gunner seat or mounted turret."),
           ("hold", "Use R1 to fire or to acquire then release a missile lock according to the displayed lesson.")),
          "The selected weapon launches from the occupied position and the named target takes damage.",
          "mapped", (ACTION_ROUTE,), "Each turret kind and attack attribution need native verification.", outcomes=("health_loss",)),
    _task("flight.takeoff", "Island Outpost / Team Death Match / Island Battle → pilot seated on the helipad",
          "players[].vehicle players[].seat players[].position players[].camera_eye capture.views",
          (("hold", "Hold R2 in the seated aircraft after a stable on-pad observation."),),
          "Matching images show the mounted aircraft leaving the helipad and remaining airborne.",
          "verified", (INTEGRATION + "#L99", ACTION_ROUTE, INTEGRATION), "Run 182 proved solo visual takeoff. Run 221 showed two airborne pilots with camera displacement in Dogfight; split takeoff from the Island Battle helipad remains open.",
          outcomes=("flight",)),
    _task("flight.controls", "Warhawk Combat or a local aircraft spawn → hover, flight, boost and landing",
          "players[].vehicle players[].seat players[].position players[].camera_forward events[]",
          (("press", "Press TRIANGLE to toggle hover and flight."),
           ("move_stick", "Steer with the active flight profile."),
           ("hold", "Use R2/L2 for climb/descent or speed, double-tap R2 in flight for boost, then descend in hover to land.")),
          "Matched vehicle and camera samples confirm mode changes, steering, acceleration and a stable landing.",
          "mapped", (ACTION_ROUTE, INTEGRATION + "#L99"), "Solo airborne travel was visible; controlled mode, boost and landing proof is open.",
          outcomes=("flight",)),
    _task("flight.air_weapons", "Warhawk Combat or Dogfight → airborne pilot targeting an eligible aircraft",
          "players[].vehicle players[].seat players[].crosshair_target players[].ammo events[]",
          (("hold", "Hold R1 for machine-gun fire. Equip the selected air weapon and hold L1 on an eligible target until lock."),
           ("release", "Release L1 to launch the selected locked missile.")),
          "Aircraft shots and locked launches are attributable to the active pilot and intended target.",
          "mapped", (ACTION_ROUTE, TRAINING_SOURCE), "Native lock, ammunition, projectiles and hit attribution remain open."),
    _task("flight.missile_defense", "Warhawk Combat or Flight Practice → incoming missile exercise",
          "players[].vehicle players[].seat players[].health flight.missile_warning events[]",
          (("press", "Equip Chaff and use L1 on an active warning."),
           ("move_stick", "Use the displayed break-lock maneuver in a separate trial.")),
          "An identified incoming lock breaks after the defensive input without a hit from that missile.",
          "mapped", (ACTION_ROUTE, TRAINING_SOURCE), "Warning, lock identity and countermeasure result are uncalibrated."),
    _task("flight.dogfight", "Island Outpost / Team Death Match / Dogfight (tdm10) or Death Match / Dogfight (dm10)",
          "round.map round.mode round.layout players[].slot players[].vehicle players[].seat players[].health capture.views events[]",
          (("navigate", "Select Dogfight, then spawn both local players into aircraft."),
           ("play", "Confirm both pilots airborne. Steer, lock or aim at the identified opponent, then fire.")),
          "Both aircraft independently fly in the same round, then a linked air-to-air hit and credited kill prove the engagement.",
          "mapped", (LANE + "placement/REPORT.md", LANE + "combined/REVIEWED-V7.md", INTEGRATION),
          "Run 221 showed both pilots airborne and completed a five-minute round. Air-to-air target identity, damage and credited kill remain open.",
          outcomes=("flight", "health_loss", "kill")),
    _task("mode.deathmatch.score", "Island Outpost / Death Match / Main Base (dm4)",
          "round.mode players[].slot players[].state round.results events[]",
          (("play", "Defeat the identified opponent as a live soldier or in a vehicle."),),
          "Death Match increments the responsible player's kills and score, with the opponent's corresponding death.",
          "mapped", (STATUS, INTEGRATION, LANE + "killcheck/REPORT.md"),
          "Native Death Match completes, but the recorded runs ended with zero credited kills.", outcomes=("kill",)),
    _task("mode.team_deathmatch.score", "Island Outpost / Team Death Match / Island Battle (tdm1)",
          "round.mode round.team_scores players[].slot players[].team events[]",
          (("play", "Leave Split Same Team clear and defeat a positively identified opposing player."),),
          "The killer, victim and scoring team all receive the expected change for the same event.",
          "mapped", (STATUS, ACTION_ROUTE), "The round route is verified. Opposing-team kill credit is open.", outcomes=("kill",)),
    _task("mode.capture_the_flag.score", "Island Outpost / Capture the Flag → enemy flag → home scoring position",
          "round.mode round.team_scores objectives.flag players[].team players[].position events[]",
          (("play", "Pick up the enemy flag and carry it to the highlighted home scoring position."),),
          "Observed flag ownership changes and the intended team gains a capture.",
          "mapped", (STATUS, MODES_SOURCE), "Native flag possession and capture evidence is open."),
    _task("mode.zones.score", "Island Outpost / Zones → contestable control point",
          "round.mode round.team_scores objectives.zones players[].team players[].position events[]",
          (("play", "Move a player to a contestable zone and remain while progress completes."),),
          "Zone ownership changes to the player's team and the team earns zone score.",
          "mapped", (STATUS, "work/re/full-pass/dives/codex/dive-modes-rules.md"),
          "Native ownership and score observations are uncalibrated."),
    _task("mode.hero.score", "Island Outpost / Hero → designated Hero in each team",
          "round.mode round.team_scores objectives.hero players[].team events[]",
          (("play", "Identify a Hero and defeat that Hero using an opposing team member."),),
          "The qualifying kill changes team scoring and the game visibly updates the Hero designation according to its rules.",
          "mapped", (STATUS, MODES_SOURCE), "Native role assignment, scoring and reassignment remain open.", outcomes=("kill",)),
    _task("mode.collection.score", "Island Outpost / Collection → Energy Core → friendly reactor",
          "round.mode round.team_scores objectives.cores players[].team players[].position events[]",
          (("play", "Collect an Energy Core and carry it to the friendly reactor."),),
          "The held core count falls at the reactor and the correct team gains the corresponding score.",
          "mapped", (STATUS, MODES_SOURCE), "Native core collection, transfer and progressive scoring remain open."),
    _task("maps.offline_layout", "Create Game → one installed map / mode / layout → five-minute two-player round",
          "menu.map menu.mode menu.layout round.time_limit round.elapsed round.results capture.views",
          (("navigate", "Resolve the requested layout from its displayed menu label and confirm a five-minute time limit."),
           ("play", "Spawn two players, maintain both views and let the selected round reach results.")),
          "Results independently match the chosen triple, two players, five-minute setting and completed round.",
          "mapped", (STATUS, LANE + "placement/REPORT.md"),
          "The separate layout inventory counts exact cases. One of 147 has recorded qualifying evidence.",
          outcomes=("round_complete",)),
    _task("save.graceful_exit", "Main Menu or Game Over → close native game",
          "runtime.exit_code runtime.elapsed save.writes",
          (("close", "Close the game window and wait for the guest's orderly shutdown."),),
          "A new valid local profile is written under the working directory before the game exits normally.",
          "verified", (SAVE, LANE + "SESSION.md"), "Historical orderly exit and profile save are verified; changed-value reload is a separate case."),
    _task("save.preferences_round_trip", "Options → changed setting → graceful quit → Options after relaunch",
          "menu.selection save.writes save.preferences runtime.exit_code",
          (("navigate", "Read a setting, change it in Options and confirm its new value."),
           ("close", "Quit normally, relaunch with the same profile and revisit the setting.")),
          "The selected value survives restart and is read back in Options from the same save.",
          "mapped", (SAVE, ROADMAP, PLAN), "A byte-stable round trip is documented. Persistence of a deliberately changed setting is open."),
    _task("save.map_rotation", "Create Game → Game Options → Save Rotation List → Load Rotation List",
          "menu.selection menu.map menu.mode menu.layout save.rotation",
          (("navigate", "Save a non-default rotation, alter the current rotation, then load the saved list."),),
          "The exact stored rotation order and values return from the save.",
          "mapped", (SAVE, "work/team/lead-20261128/harness/RUNG4-RUNNER.md"),
          "The menu rows and ROT-LST file are identified. Changed rotation readback is open."),
    _task("save.local_stats", "Completed offline round → graceful quit → restart using the same profile",
          "round.results save.local_stats",
          (), "Establish which offline statistics the original 01.50 preserves, then show the intended counter persisting in the native build.",
          "unknown", (PLAN, SAVE, TRAINING_SOURCE), "The relationship between offline results and persisted or server-side statistics is unresolved."),
    _task("input.scripted_two_ports", "Native local match → indexed pad files → P2 join and spawn",
          "input.accepted players[].slot players[].state capture.views",
          (("press", "Send P2 START and CROSS from PAD_FILE_2 at its observed join and spawn gates."),),
          "Guest port 1 consumes START and CROSS in order, and P2 joins and spawns in the right pane.",
          "verified", (SPLIT, LANE + "SESSION.md", LANE + "placement/inputcheck/REPORT.md"),
          "Run 217 evidence predates the public action API."),
    _task("input.scripted_four_ports", "Native local match → PAD_FILE_3 and PAD_FILE_4",
          "input.accepted players[].slot players[].state capture.views",
          (("press", "Send START and CROSS independently through PAD_FILE_3 and PAD_FILE_4 only when their game states allow it."),),
          "Guest ports 2 and 3 each consume their own event sequence and both mapped players respond independently.",
          "verified", (SPLIT, "https://github.com/NoobyGains/warhawk-recomp/issues/13#issuecomment-7260378778"),
          "Run 236 verified P3/P4 join, spawn and independent scripted camera response. Physical controllers remain untested."),
    _task("input.physical_pads", "Local match → two XInput controllers → independent play and reconnect",
          "input.devices input.accepted players[].slot players[].position capture.views",
          (("device", "Connect two controllers, join P2, move each independently, then disconnect and reconnect P2."),),
          "Each controller affects only its assigned player, and the expected assignment and interaction survive reconnect.",
          "mapped", (PLAY, SPLIT, LANE + "pcproof/REPORT.md"), "Physical outcomes need a hands-on test."),
    _task("input.keyboard_mouse", "Native opt-in PC controls → live P1 → focused gameplay and pause",
          "input.capture input.accepted players[].position players[].camera_forward menu.selection",
          (("device", "Enable the PC controls profile, focus and capture the mouse, move and look, then release and recapture."),
           ("device", "Test focus loss and the displayed sensitivity and field-of-view values.")),
          "Only P1 follows the configured input and the requested capture, pause and sensitivity behavior is observed.",
          "mapped", (PLAY, LANE + "pcproof/REPORT.md"), "Run 214 initialized the bindings. Focused physical control behavior remains open."),
    _task("audio.in_match", "Ground Combat and local match → music, movement, vehicle and combat sounds",
          "audio.music audio.effects runtime.unresolved_imports",
          (("play", "Capture synchronized audio when entering the level, moving, mounting and firing."),),
          "Distinct expected cues are audible at the matching game events without sustained corruption or missing music.",
          "mapped", (LOCAL_ROUTE, ROADMAP), "Saved Training sound exists. Representative in-match and cross-mode sound checks are open."),
    _task("render.scene_parity", "Native local match and matched RPCS3 reference → ground, water, sky, vehicles and HUD",
          "capture.views capture.scene_quality performance.fps runtime.device_removed",
          (("play", "Capture matched camera scenes through on-foot, vehicle, flight and split-view transitions."),),
          "Each occupied pane renders the matched scene and HUD through the measured transitions without repeatable visual corruption.",
          "mapped", (ROADMAP, LANE + "rungfour/REPORT.md", INTEGRATION),
          "Individual renderer fixes are measured. Full split/flight and map-wide visual parity are open."),
    _task("runtime.execution_coverage", "Offline release route → cold title, menus, Training and full local round",
          "runtime.dispatch_misses runtime.ppu_interpreter runtime.spu_interpreter performance.fps",
          (("launch", "Run the normal qualifying route with the supported execution counters enabled."),),
          "Record all unresolved dispatches and interpreter execution for the complete route. Any full-AOT claim requires zero game-code fallback.",
          "mapped", (ROADMAP, "kb/spu-coverage.md"), "The complete pinned qualifying run's execution counters are open."),
    _task("install.fresh_windows", "Validated 01.50 inputs → local builder → fresh Windows launch",
          "runtime.build_id runtime.exit_code screen.state save.preferences",
          (("launch", "Use the local builder and launcher on a separate Windows setup with the owner's validated inputs."),),
          "Native launcher starts the correct build, reaches the local match, and exits cleanly with a scoped save.",
          "mapped", (ROADMAP, "docs/LOCAL-WINDOWS-BUILD.md"), "Fresh Windows validation remains open."),
    _task("network.lan_native", "Local Games → Create Game on one local machine → LAN browser and Join on another",
          "network.discovered_hosts network.session players[].position players[].health round.elapsed events[]",
          (("navigate", "On authorized local machines, start a native host and select it in the guest's LAN browser."),),
          "Guest joins the intended host and both peers observe ten minutes of synchronized movement and damage.",
          "mapped", (PLAN, "kb/lan-protocol.md"), "Native loopback hosting exists. Multi-machine discovery and gameplay proof is open.",
          outcomes=("health_loss",), scope="stretch"),
    _task("network.lan_interop", "Authorized local network → native client and RPCS3 or PS3 host",
          "network.discovered_hosts network.session players[].position players[].health round.elapsed events[]",
          (("navigate", "Discover and join a reference host through Local Games using the pinned title version."),),
          "The native and reference peers agree on the same match, movement and damage over the ten-minute gate.",
          "mapped", (PLAN, "kb/lan-protocol.md"), "Cross-runtime replication is unmeasured.", scope="stretch"),
    _task("network.online_fan_server", "Online → third-party Warhawk service",
          "network.session network.game_list round.elapsed",
          (), "After the LAN milestone and operator agreement, establish the permitted sign-in and join contract.",
          "unknown", (PLAN,), "External protocol, service authorization and native compatibility are unresolved.", scope="research"),
    _task("content.paid_boosters", "Optional expansion installation → booster maps and items",
          "content.installed_packs menu.map players[].vehicle",
          (), "Inventory the user's installed and entitled expansion content before adding cases.",
          "unknown", (STATUS, "kb/update-data.md"),
          "Expansion-specific actions and objectives are outside this installation's mounted base content.", scope="out_of_scope"),
)


# Same numbered shell inventory as docs/STATUS.md. Menu order and wording are
# separate observations and cannot be inferred from the layout numbers.
MODES = (
    ("deathmatch", "Death Match"),
    ("team_deathmatch", "Team Death Match"),
    ("capture_the_flag", "Capture The Flag"),
    ("zones", "Zones"),
    ("hero", "Hero"),
    ("collection", "Collection"),
)
MAP_LAYOUTS = (
    ("eucadia", "Eucadia", ((4, 5, 10), (1, 2, 5, 6, 9, 10, 12), (1, 2, 5, 6, 9, 12),
                           (1, 2, 9, 12), (1, 2, 5, 6, 9, 10, 12), (1, 2, 5, 6, 9, 12))),
    ("island_outpost", "Island Outpost", ((3, 4, 10), (1, 2, 3, 5, 6, 10), (1, 2, 3, 5, 6),
                                         (1, 2, 3, 5), (1, 2, 3, 5, 6, 10), (1, 2, 3, 5, 6))),
    ("the_badlands", "The Badlands", ((4, 5, 7, 8), (1, 2, 4, 5, 6, 7), (1, 2, 4, 6, 7),
                                     (1, 2, 6, 7), (1, 2, 4, 5, 6, 7), (1, 2, 4, 6, 7))),
    ("destroyed_capitol", "Destroyed Capitol", ((4, 5, 7, 8), (1, 2, 3, 4, 5, 7, 8), (2, 4, 7),
                                               (1, 2, 3, 7, 8), (1, 2, 3, 4, 5, 7, 8), (2, 4, 7))),
    ("archipelago", "Archipelago", ((5, 6, 7), (1, 2, 3, 4, 5, 6, 7), (2, 7),
                                   (1, 2, 3, 4, 6), (1, 2, 3, 4, 5, 6, 7), (2, 7))),
)
LAYOUT_EVIDENCE = {
    ("island_outpost", "team_deathmatch", 1): {
        "name": "Island Battle",
        "qualifying_run": 168,
        "evidence": (STATUS, LANE + "placement/REPORT.md"),
    },
    ("island_outpost", "team_deathmatch", 2): {"name": "Installation"},
    ("island_outpost", "team_deathmatch", 10): {
        "name": "Dogfight",
        "qualifying_run": 221,
        "evidence": (INTEGRATION, LANE + "flight-acceptance/REPORT.md"),
    },
    ("island_outpost", "deathmatch", 3): {"name": "Bridge Out"},
    ("island_outpost", "deathmatch", 4): {"name": "Main Base", "other_observed_runs": (199, 205, 217, 220)},
    ("island_outpost", "deathmatch", 10): {"name": "Dogfight"},
    ("eucadia", "team_deathmatch", 1): {"reference_name": "Battle for Eucadia"},
}


def layout_cases():
    cases = []
    for map_id, map_name, layouts in MAP_LAYOUTS:
        for (mode_id, mode_name), numbers in zip(MODES, layouts, strict=True):
            for number in numbers:
                key = (map_id, mode_id, number)
                evidence = LAYOUT_EVIDENCE.get(key, {})
                cases.append({
                    "id": f"{map_id}.{mode_id}.{number}",
                    "map": map_name,
                    "mode": mode_name,
                    "layout_number": number,
                    "proof": "verified" if "qualifying_run" in evidence else "mapped",
                    **evidence,
                })
    return cases


def get_capability(id: str) -> Capability:
    """Find the immutable capability record or raise KeyError."""
    for task in CAPABILITIES:
        if task.id == id:
            return task
    raise KeyError(id)


def coverage():
    groups = {}
    for scope in ("baseline", "stretch", "research", "out_of_scope"):
        tasks = [row for row in CAPABILITIES if row.scope == scope]
        unknown = [row.id for row in tasks if row.proof == "unknown"]
        groups[scope] = {
            "declared_tasks": len(tasks),
            "known_tasks": len(tasks) - len(unknown),
            "native_verified": sum(row.proof == "verified" for row in tasks),
            "mapped_pending": sum(row.proof == "mapped" for row in tasks),
            "api_observation_verified": sum(row.api_observation_verified for row in tasks),
            "api_action_verified": sum(row.api_action_verified for row in tasks),
            "api_execution_verified": sum(row.api_execution_verified for row in tasks),
            "unknown_surfaces": unknown,
        }
    layouts = layout_cases()
    return {
        "tasks": groups,
        "offline_layouts": {
            "installed_cases": len(layouts),
            "qualifying_native_results": sum(row["proof"] == "verified" for row in layouts),
            "criterion": "Exact map/mode/layout, two active players, five-minute setting and completed results.",
        },
        "denominator": "Known tasks are declared scenario contracts with a concrete game action and decisive postcondition. "
                       "Named unknowns are counted separately. Undiscovered behavior has no denominator. "
                       "The offline layout inventory is a separate set of instances of one scenario.",
    }


def catalogue():
    """Return a standalone, JSON-serializable catalogue snapshot."""
    return {
        "schema_version": SCHEMA_VERSION,
        "target": dict(TARGET),
        "evidence_levels": dict(EVIDENCE_LEVELS),
        "event_fields": EVENT_FIELDS,
        "api_contract": {
            "required_observables": "Data the driver needs to read or independently establish.",
            "actions": "Game-side controls or operations needed by the scenario.",
            "api_observation_verified": "Live game data was observed through the public API for this contract.",
            "api_action_verified": "The live game accepted the intended input or operation issued through the public API.",
            "api_execution_verified": "The intended input and decisive game result were both proven through the public API.",
        },
        "coverage": coverage(),
        "capabilities": [asdict(row) for row in CAPABILITIES],
        "offline_layouts": layout_cases(),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    detail = parser.add_mutually_exclusive_group()
    detail.add_argument("--id", help="show one capability by stable ID")
    detail.add_argument("--coverage", action="store_true", help="show only the coverage summary")
    args = parser.parse_args(argv)
    if args.id is not None:
        try:
            result = asdict(get_capability(args.id))
        except KeyError:
            parser.error(f"unknown capability ID: {args.id}")
    elif args.coverage:
        result = coverage()
    else:
        result = catalogue()
    print(json.dumps(result, indent=2, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
