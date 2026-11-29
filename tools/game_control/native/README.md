# Native local split observer

This Windows-only observer emits game-authored state for controlled Local Games tests. It is disabled by default and requires loopback mode. The source beside this document is the implementation used by the integration overlay. The host fixture uses synthetic memory and runs without game inputs.

## Local prerequisites

- Python 3.11 or newer, Git, the x64 Windows C++ build environment, Clang with `clang-cl`, `lld-link` and `llvm-rc`, CMake, and Ninja.
- A locally prepared candidate-8b toolkit checkout, host project, and Warhawk 01.50 PPU lift with the exact hashes in `anchors.json`. These generated prerequisites are private. A clean checkout alone cannot reproduce candidate-8b or its observer build.
- The accompanying lifted SPU images and runtime FFmpeg include and DLL directories from the same local build setup.

## Stage and build with owned inputs

From the project root in PowerShell with the x64 Native Tools environment loaded, replace the four paths with your local inputs and a new working directory.

```powershell
$overlay = 'D:/local/warhawk-observer'
python -B tools/game_control/native/stage_observer.py `
  --toolkit D:/local/candidate-8b/toolkit `
  --project D:/local/candidate-8b/project `
  --lifted D:/local/candidate-8b/lifted `
  --output $overlay
python -B tools/game_control/native/stage_observer.py --verify --output $overlay
```

The installer checks the toolkit commit and each affected file SHA-256 before writing. It copies the private inputs and inserts calls at generated function, return-PC, and block addresses from `anchors.json`. `observer-inputs.json` records the full project and PPU source set plus the modified toolkit file. Keep the overlay and its outputs outside version control. A tool or lift revision that changes the pins needs a separately verified anchor manifest.

Use the same compiler environment and settings as the candidate-8b control. The three FFmpeg DLLs named below go beside the new executable.

```powershell
$spu = 'D:/local/candidate-8b/spu'
$ffmpeg = 'D:/local/ffmpeg'
$build = "$overlay/rel"
cmake -S "$overlay/project" -B $build -G Ninja `
  -DCMAKE_C_COMPILER=clang-cl -DCMAKE_CXX_COMPILER=clang-cl `
  -DCMAKE_LINKER=lld-link -DCMAKE_RC_COMPILER=llvm-rc `
  -DCMAKE_BUILD_TYPE=RelWithDebInfo -DCMAKE_EXE_LINKER_FLAGS=/MAP `
  "-DPS3RECOMP_DIR=$overlay/toolkit" "-DRECOMP_DIR=$overlay/lifted" `
  -DPS3RECOMP_FFMPEG_RUNTIME=ON "-DPS3RECOMP_FFMPEG_INCLUDE_DIR=$ffmpeg/include" `
  -DPORT_ENABLE_SPU=ON -DPORT_SPU_INPUTS= "-DSPU_DIR=$spu"
cmake --build $build --parallel 4
Copy-Item -LiteralPath "$ffmpeg/bin/avcodec-63.dll", "$ffmpeg/bin/avutil-61.dll", "$ffmpeg/bin/swresample-7.dll" -Destination $build
Get-FileHash "$build/WarhawkRecomp.exe"
```

For a new capture, set the existing split runner's `PS3_NET_LOOPBACK=1`, leave `PS3_NET_ONLINE` unset, and supply `PORT_SPLIT_OBSERVER` with an absolute path to a fresh JSONL file in an existing local directory. `PORT_SPLIT_OBSERVER_EVERY` defaults to one sample per guest flip. An interval greater than one can omit the same-flip player snapshot required for combat proof. The observer permits readers while writing and flushes every record.

## Telemetry contract

Records use schema `1` and have `seq`, `flip`, `monotonic_us`, and `kind`. The guest flip counter matches `PORT_PEEKP`. Events use the latest preceding flip, while `seq` preserves emission order. The player's local-table `slot`, `network_slot`, `pad_port`, and `viewport` are distinct identifiers.

| Kind | Fields used as evidence |
|---|---|
| `sample` | `game_ms`, `round_phase`, `round_live`, `match_mode`, and the two local `players`. Each player has pawn identity and pose, camera eye and yaw, health and `alive`, target identity and aim vector, score rows, and mounted vehicle state when available. |
| `pistol_shot` | Shooter `slot` and `pawn_id`, game-selected `crosshair_target` just before submission, and nonzero authoritative `spawn_result`. |
| `damage` | `victim_slot`, `victim_pawn_id`, attacker slots when known, `damage_type`, scaled `amount`, `health_before`, and `health_after`. Actual HP loss is `health_before - health_after`. |
| `kill_credit` | Credited killer and victim local/roster slots and the new killer `kills` count from the scoreboard store. |

Player `pawn_id`, `crosshair_target`, and vehicle/seat IDs are opaque process-local values. Separate runs have separate identities. `aim_valid` true with null `crosshair_target` indicates a valid context without a target. A non-null target represents the aim-assist selection, and ammunition, hit results, and reticle color need their own evidence. `camera_forward` is reserved and null. The `aim_direction` and `camera_yaw_rad` fields have separate geometry and semantics.

The `vehicle` object provides `seat_id`, `vehicle_id`, numeric `role`, `ship_state_id`, model/entity IDs, `position`, `forward`, and `world_velocity`. The hero-to-seat binding is checked against the seat's occupant. Pilot-only readings require the pilot seat class and role. `mounted` is false for a proven empty link, true for a verified seat, and null for an unresolved chain. Flight height above terrain, wheel contact, landing and round completion require separate evidence. See `../native_events.py` for the combat proof adapter and its reviewed round bounds.

## Host verification

From this directory in PowerShell with the x64 Native Tools environment loaded and `clang-cl` and Python on `PATH`, choose a fresh output directory.

```powershell
.\test-observer.cmd D:/local/warhawk-observer-host-check
```

The test compiles both the production observer source and a synthetic in-process fixture with `/W4 /WX`. It checks opt-in, independent slot and viewport mapping, concurrent file reading, aim state, pilot state, damage, credited kills, and shutdown-stage filtering. It emits `synthetic.jsonl` in the chosen test directory for the independent Python parser. It writes no game data and launches no game.

## Optional three- and four-player observer

Starting with the verified split observer overlay above, prepare a separate opt-in observer for three or four local slots:

```powershell
$quad = 'D:/local/warhawk-four-observer'
python -B tools/game_control/native/stage_split_four.py --base $overlay --output $quad
python -B tools/game_control/native/stage_split_four.py --verify --output $quad
python -B -m unittest discover -s tools/game_control/native -p test_stage_split_four.py -v
```

Build using the earlier recipe with `$quad` in place of `$overlay`. Set `PORT_SPLIT_OBSERVER_PLAYERS=3` or `4` alongside the normal observer and loopback settings; absent this setting, the original two-row behavior is preserved. Missing actor slots remain unavailable and duplicate reverse identity matches are rejected. The stage records hashes and leaves the input tree untouched. This standalone variant is not combined with the boarding or wheel overlay. [Run 236](../../../docs/LOCAL-SPLIT-SCREEN.md) verified separate three- and four-player views and scripted camera input; physical controllers and a complete four-player round remain untested.

With MinGW g++ available, this compiles the staged observer into a synthetic-memory host test and runs it without the game:

```powershell
g++ -std=c++20 -Wall -Wextra -Werror -I "$quad/lifted" tools/game_control/native/test_four_observer.cpp -o "$quad/test-four.exe"
& "$quad/test-four.exe" "$quad/synthetic-four.jsonl"
```

The output path must be new. The test checks the default, explicit counts, invalid settings, duplicate identities, absent actors and a binding change during a sample. A successful host test does not prove that native joining, controls or visual composition work.

## Optional boarding observer

Starting with a freshly verified split observer overlay from the recipe above, prepare a separate boarding overlay:

```powershell
$boarding = 'D:/local/warhawk-boarding-observer'
python -B tools/game_control/native/stage_boarding.py --base $overlay --output $boarding
python -B tools/game_control/native/stage_boarding.py --verify --output $boarding
```

The preparer checks the base overlay and the exact generated source hashes, copies the inputs, inserts the boarding hooks, and records the resulting source hashes. It never changes the source overlay. Use the build recipe above with `$boarding` substituted for `$overlay`; a pre-existing executable does not acquire these hooks. Set `PORT_BOARDING_OBSERVER=1` alongside the normal loopback observer settings and `PORT_SPLIT_OBSERVER_EVERY=1` for dense boarding samples. This stage does not include the separate wheel-contact overlay. These hooks require the pinned 01.50 lift and do not establish boarding behavior until tested in a game.

The installer tests use synthetic generated text and do not launch the game:

```powershell
python -B -m unittest discover -s tools/game_control/native -p test_stage_boarding.py -v
```

From an x64 Native Tools prompt, the boarding observer itself can also be compiled and exercised against synthetic guest memory. Use a fresh output directory:

```powershell
tools/game_control/native/test-boarding-observer.cmd "$boarding/lifted" D:/local/warhawk-boarding-host-check
```

## Optional native aircraft wheel contact

Use `stage_wheel_contact.py` to add wheel telemetry to the exact-callsite coverage build. Its base is the hash-verified overlay produced by [the linked CTR coverage recipe](../indirect/README.md). The stages remain separate so prior executable and trace pins still work.

```powershell
$wheel = 'D:/local/warhawk-wheel-observer'
python -B tools/game_control/native/stage_wheel_contact.py `
  --base D:/local/warhawk-indirect-coverage --output $wheel
python -B tools/game_control/native/stage_wheel_contact.py --verify --output $wheel
```

Use `project`, `toolkit`, and `lifted` from the new stage with the build command above. A regression run that needs a continuous wheel-contact window uses `PORT_SPLIT_OBSERVER_EVERY=1` and the existing local loopback observer settings.

For live, healthy Warhawk or Nemesis pilots with a verified seat, the vehicle object adds `recent_wheel_contact` and `wheel_contact`. The boolean is true when any wheel has a recent game-authored contact stamp and false when a complete read finds zero recent stamps. `wheel_contact` gives `fresh` and `total`. Unavailable, ambiguous, and inconsistent readings are null. The game uses unsigned game time and a 100 ms freshness window. A wheel stamp alone gives no surface identity, and the flight policy combines it with chassis motion and terrain clearance to qualify a takeoff or landing.

For a trial requiring a known healthy aircraft, stage with `--with-hull-health`. This adds finite `hull_health` and `hull_max_health` from the game's Vehicle health pool in the same validated pilot sample.
