# Testing Warhawk through game state

The PC test interface can read a split-screen match, look up the map and the game functions involved, and send ordinary controller input. Use it to answer specific questions. For example, did the pilot's aircraft gain height over the terrain? Did a pistol shot spawn, change the other player's health and earn score credit?

Run the commands below from the checkout root. The Python interface outputs JSON. A checkout supplies the query tools. Queries that need maps, models, decompilation or captures also require locally prepared data from an owned copy of Warhawk. Live tests require a locally built 01.50 observer executable, the local match runner and a fresh capture path. Use one Windows game instance in Local Games with loopback enabled. [Native build and capture prerequisites](../tools/game_control/native/README.md)

## Work from the map to the code

```powershell
python -B -m tools.game_control maps list
python -B -m tools.game_control maps near multi02 tdm1 -3168.4 -1318.1 140.7 --kind aircraft --limit 1
python -B -m tools.game_control world multi02 agl -3168.4 -1318.1 140.7
python -B -m tools.game_control models --id 64
python -B -m tools.game_control models --include-dlc --id 66
python -B -m tools.game_control behaviors --id flight.takeoff
python -B -m tools.game_control symbols 0x00168348 --calls --call-limit 3
python -B -m tools.game_control knowledge neighbors map:multi02 --limit 3
```

On Island Outpost's `tdm1` the nearest scripted aircraft to that point is a blue Warhawk at `(-3185.55, -1325.92, 179.52)`, 43.15 feet away. The atlas gives the exact script offset, team, class and paired vehicle. A match observation is needed to tell which vehicle spawned and who occupies it. Coordinates are in game-world feet with Z up. Height and line of sight use decoded static triangles. Walking routes depend on the spacing and coverage of the local navigation grid.

Use `maps info`, `maps layouts` and `maps find` for each world and layout. Use `world route` and `world los` with a start position and `--to X Y Z` for point-to-point checks. Local collision and navigation data cover five base maps plus Omega Factory and Vaporfield Glacier from recovered expansion archives. Tau Crater still lacks a local source. Use `knowledge why` on an ID from search results to trace its source. `model-links` accepts a locally extracted NGP member and reports skinned draws, used palette slots, joint writers and animation channels.

## Run and review a scenario

The managed runner owns the single game instance. Both participants in a duel share its split screen. The native observer emits a stream of game flips with player, camera and vehicle state. Pistol creation, committed damage and score credit have their own event records. One sample per flip gives the verifier a same-flip roster for matching events. The output path must be fresh for each run.

On the prepared development machine the following displays the duel launch plan. Set `$localRunner` to the path of the locally prepared `invoke-rung3.ps1`. Supply a new test number, the path of the locally built observer executable and a fresh output filename. To run it, the owner of the single test window invokes that same command without `-PlanOnly`.

```powershell
& $localRunner -Number $number -Executable $observerExe -Calib duel -DuelObserver $jsonl -PlanOnly
python -B -m tools.game_control observe --native $jsonl --flip 9000
python -B -m tools.game_control events --native $jsonl --kind damage --from-flip 9000
python -B -m tools.game_control prove kill --native $jsonl --run $number --round first --start-flip $first --end-flip $last --end-reason time --actor 0 --target 1
python -B -m tools.game_control capabilities --coverage
```

The duel controller checks both players, a navigable approach, clear static line of sight and two fresh observations of a target aligned with the reticle. Afterwards, inspect P2's health, source and destination identities, and the named first-round scores. A controller press establishes input admission. Each later step has its own evidence and can remain unknown.

Supply the reviewed start, end and reason from that round. A null proof verdict means the requested outcome lacks sufficient evidence. To rank follow-up tests against the measured inputs from run 220, run `python -B -m tools.game_control experiments docs/game-control/duel-probes.json`. The experiment file records which readings already exist and which results each explanation predicts.

Review one flip from a local duel capture with the public offline probe. The first command lists any missing exact ray checks. After evaluating those rays against local collision data, pass a JSONL file with `start`, `end` and Boolean `clear` in each row. A qualified result proposes one R1 report with neutral sticks. [Probe source](../tools/game_control/free_aim.py)

```powershell
python -B -m tools.game_control.free_aim $duelTrace --flip $flip --radius 0
python -B -m tools.game_control.free_aim $duelTrace --flip $flip --radius 0 --ray-results $localRayResults
```

Run 228 verified pad-driven movement and aiming. Run 230 reached its approach time limit before firing. For the next live test, the owner-built local runner must explicitly select the one-press duel experiment, capture every flip of the ten-minute Local Games Death Match and hold exclusive pad writer ownership. Match the acknowledged R1 input to a pistol shot, health loss on the intended player and, for a lethal hit, score credit in the same round.

The flight runner waits for the ordinary setup inputs to drain before handing a controller port to the pilot. It checks fresh aircraft state, the pilot seat and the active round before issuing inputs. To inspect its decisions offline, give it the observed flip interval from an aircraft test.

```powershell
python -B -m tools.game_control pilot plan $jsonl --run $number --round 1 --from-flip $first --through-flip $last --map multi02
```

The public pad-atlas planner reads a local flight trace from boot, an owner-reviewed schema-1 atlas and P2 terrain JSONL for the same run and capture. Set `$runId` to the identifier used in the terrain records. The planner matches terrain to the exact flip, aircraft and pose, then returns the first eligible input proposal or null. [Planner and input schema](../tools/game_control/flight_atlas.py)

```powershell
python -B -m tools.game_control.flight_atlas $flightTrace --atlas $localPadAtlas --terrain $localTerrain --run $runId
```

Five of 64 distinct Island Outpost Dogfight poses pass the static checks. Run 229 observed a healthy P2 hover at one of those sites with zero of three fresh wheel contacts. Its archived replay reaches an initial descent proposal. For the next live experiment, the owner-built local runner needs the wheel-and-hull observer, an explicit handoff of P2's pad port from the managed Dogfight setup and the reviewed atlas. Live proof requires ordinary descent input, a settled all-wheel contact interval, then a rise in world height and terrain clearance with contact released on the same aircraft.

For direct pad work, `pad --manifest <managed-run.json> --slot 0 --button R1 --reports 3` prints a bounded command. Adding `--send` requires the exclusive managed writer and waits for the native input acknowledgment. The duel and flight runners coordinate that ownership. [Pad transport](../tools/game_control/pad.py)

### Review an aircraft boarding attempt

To plan an approach for one local player, use `aircraft-routes` with a saved native observer capture, the exact active infantry flip and slot, and a locally reviewed staging manifest. The manifest uses schema 1 with `map_id`, `layout_id`, and an `approaches` array of `{ "source": "authored placement ID", "feet": [x, y, z] }` entries. Use standing points next to the aircraft in world feet. Confirm the map and layout from this capture's setup when the observer omits those labels. The command loads local navigation and collision sidecars. [Planner and manifest reader](../tools/game_control/aircraft_routes.py)

```powershell
python -B -m tools.game_control aircraft-routes $observerJsonl --flip $spawnFlip --slot $slot --approaches $reviewedApproaches
python -B -m tools.game_control aircraft-routes $observerJsonl --flip $spawnFlip --slot $slot --approaches $reviewedApproaches --allow-alternate 'data00:tdm1.tvm3@1960'
```

The default required aircraft is Island Battle `data00:tdm1.tvm3@2494`. In run 235 at flip 7716, slot 1 had `required.best` equal to null under the 320-ft walk limit. An explicitly reviewed `@1960` alternate appeared under `alternates.best` with `status` equal to `static_walk_ready` and `length_ft` about 91.27. The required outcome stayed null. Use `--required-source` for a separately reviewed trial with a different required placement. The output establishes a sampled static walking route to a staging point. The native vacant pilot seat, actual boarding, and any subsequent flight still need their own checks.

Use the offline verifier with the original native game log, a schema-1 observer capture sampled every flip, and the run owner's attempt receipt. The log's per-flip `[boarding-flip]` markers must match the observer's flip and `monotonic_us` timestamps throughout the attempt. Supply the independently reviewed active-round boundaries. The start is inclusive. If supplied, the end is exclusive. [Verifier and receipt types](../tools/game_control/boarding.py)

```powershell
python -B -m tools.game_control.boarding $observerJsonl $nativeLog $boardingReceipt --round-start-flip $roundStart --round-end-flip $roundEnd
```

| Receipt fields | Meaning |
| --- | --- |
| `run`, `round`, `slot`, `receipt_port` | Run and round identities, local player slot 0 or 1, and the actual native pad port from the receipt. |
| `pre_flip`, `through_flip` | First selected pre-action flip and last flip to review. Capture continuously from one flip before `pre_flip` through `through_flip`. |
| `receipt_log_offset`, `ack_log_offset`, `command` | Publish cursor and acknowledgment byte offsets from the pad writer, plus the exact ordinary one-button command with neutral sticks. The verifier checks the cursor near the chosen pre-action flip and the exact acknowledgment against the port, button and report count. |
| `expected_button` | Independently declared `SQUARE` or `CIRCLE` for this attempt. The log and command must match the declared button. |
| `expected_target` | Caller-declared pilot seat with integer `vehicle_id`, `entity_id`, `seat_id` and `model_id`. Supply it to verify `boarded` or `occupied`. |
| `hold_until_flip` | Optional flip within the captured interval through which the actor must stay in the intended pilot seat. |

The standard vehicle-mount button is Square. An older receipt without `expected_button` can supply its independently recorded button with `--expected-button SQUARE` or `--expected-button CIRCLE`. The flag cannot override a button declared in the receipt. [Original control description](https://blog.playstation.com/2008/08/25/warhawk-operation-fallen-star/)

Keep a separately timestamped precommit from the exclusive pad writer to establish that the target was selected before publication. The verifier compares the declared target IDs with the native seat observations.

The verifier checks continuous observations in the active round and the actor's `life_epoch`. `boarded` requires a fresh game-selected `boarding_target` matching the planned seat, vacancy before the acknowledged input, and two consecutive flips with the same actor mounted in that exact pilot seat. Without a planned seat, the same transition certifies `native_boarded` for the game-selected target. `occupied` records that the actor stayed on foot while another pilot continuously held the planned seat. `stayed_on_foot` records a continuous on-foot observation after an acknowledged input to a proven vacant seat. Approach distance and the reason the actor stayed on foot remain separate checks.

The JSON reports the `admitted_button`. For entry outcomes, it gives `entered_flip`, the second mounted flip as `confirmed_flip`, `confirmed_until` for the continuous seat observation, and `requested_hold_met` when a hold was requested. Exit 0 covers `boarded`, `native_boarded`, or `occupied` with any requested hold met. `stayed_on_foot`, `unknown`, and unmet holds yield exit 2. Unreadable or malformed inputs also exit 2 with a CLI error. A controller acknowledgment establishes input admission. Route traversal and later flight require separate evidence.

For the normal local Hero, the 01.50 static analysis resolves six indirect `AttachPilot` sites. Archived run 227 recorded returns at four. It also recorded three of four indirect returns inside `CanOccupyVehicleSlot`. The fourth follows a conditional model-team check. The archived path is shared with spawn-in-aircraft. An ordinary on-foot boarding proof still needs the same-life selection and seat evidence above. [Boarding acceptance](https://github.com/NoobyGains/warhawk-recomp/issues/21) · [Indirect call targets](https://github.com/NoobyGains/warhawk-recomp/issues/22)

In run 231, P2 walked 22.116 ft in one life to a planned Nemesis in Island Outpost Team Death Match, Island Battle. The aircraft was stationary at its pad before the attempts. The admitted Circle input left P2 on foot through flip 12,360. An acknowledged Square command led to entry in the same planned pilot seat at flip 16,387, confirmation at 16,388 and continuous occupancy through 16,389. All three wheel contacts were fresh on the two final mounted samples. The occupied-seat control remains open because the other local player was at the opposite base.

### Query indexed boarding evidence

The local knowledge index stores closed, replayed boarding attempts. Each result shows the admitted button, slot, pad port, life epoch, seat and bounded outcome. It links the original observer, native log, attempt receipt and archived target declaration by local path and SHA-256. The scene fields come from at least two distinct original Game Options screenshots. [Knowledge CLI](../tools/game_control/knowledge.py)

```powershell
python -B -m tools.game_control knowledge boarding 231
python -B -m tools.game_control knowledge boarding 233
python -B -m tools.game_control knowledge run 233
```

Run 231's two entries belong to P2 on port 1. Run 233 records P1 on port 0 entering the seat with Square at flip 8,090, with confirmation through 8,092. Both runs record life epoch 1 within their own run and slot. The index identifies the target intent as `caller_declared` and reports `timing_verified: false`. The archived target IDs match the native samples. The capture establishes the result of the admitted input, while the archived host timestamp lacks an authenticated link to publication.

To populate your own copy, use a run-specific build manifest matching the archived observer and executable. `$hashes` is the `sha256.txt` next to the closed `observer.jsonl`, `native.log`, `launch.json` and `normal-close.json`. `$setupGate` records the original Options screenshots, picture bounds and hashes. Supply the independently reviewed SHA-256 of that gate as `$setupGateSha256`. `$precommit` is the separate archived target declaration.

```powershell
python -B -m tools.game_control knowledge --run-db $localEvidenceDb ingest-run $number --observer $observerJsonl --build-manifest $buildManifest
python -B -m tools.game_control knowledge --run-db $localEvidenceDb ingest-boarding $number --receipt $boardingReceipt --hashes $hashes --setup-gate $setupGate --setup-gate-sha256 $setupGateSha256 --precommit $precommit --round-start-flip $roundStart
python -B -m tools.game_control knowledge --run-db $localEvidenceDb boarding $number
```

For an older receipt without the `expected_button` field, pass the independently recorded button with `--expected-button`.

## Trace a rendering problem

```powershell
python -B -m tools.game_control render-pipeline cloud --samples --sample-limit 1
python -B -m tools.game_control graphics-settings --catalog $localSettingsCatalog show 9 RSX_DEPTH_LIVE_COPY
python -B -m tools.game_control code-coverage --top 3
```

`render-evidence trace` identifies the captured checkpoints between which a pixel or region changed and lists possible draw calls. `render-evidence op` inspects a particular draw and its bindings. Set `$localSettingsCatalog` to your prepared settings and capture catalog. The settings scanner reports which pinned build reads a switch, how it parses the value and what overrides were recorded. To attribute a defect to a setting, compare the same scene and draw on runs with the selected variable changed.

## Read coverage

Layout registrations, decoded layouts, routable space, indexed functions and demonstrated game tasks each have a different denominator. Use `maps audit` for placement data, `behaviors --validate` to check behavior anchors and `capabilities --coverage` for the live acceptance criteria. Each query preserves the distinction between a fact found in the game files and an outcome observed in a match.

## Test the tools

Use Python 3.11 or newer. From a clean checkout, install NumPy and Pillow, then run the public suite from the repository root. Tests that require prepared local captures, indexes or native fixtures can report skips.

```powershell
python -m pip install numpy Pillow
python -B -m unittest discover -s tools
```
