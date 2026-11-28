# Recover a console game's pacing and simulation time

Pin the decrypted ELF and patch region first. ELF virtual addresses often differ from file offsets. A control value may be stored in two fields at initialization with different later meanings.

## Reproduce the evidence

From the lane folder in PowerShell, using the checked-in analysis dependencies and the two local ELFs:

```powershell
$env:TEMP = "$PWD\tmp"
$env:TMP = $env:TEMP
python -B verify_timing_sites.py
python -B inspect_wh.py dis 0x10740 0x10788
python -B inspect_wh.py dis 0x409140 0x40924c
python -B inspect_wh.py dis 0x228f0 0x22abc --max 125
python -B inspect_wh.py xrefs 0x85b324 --limit 120
python -B inspect_wh.py dis 0x3c25c8 0x3c25fc
python -B match_sites.py disc d2f04 --words 7 --relaxed
python -B inspect_wh.py -b disc lifted 0xd2dec --max 40
```

1. Decode the stock and replacement words. Follow every store of the changed value, then match object-field loads and actual call arguments.
2. Identify the thread creator, resolve the PowerPC function descriptor to code and TOC, and find thread handoff. Follow callback registration to its descriptor too. A named worker may run only during startup.
3. For each wait, read the condition and the producer that clears it. Distinguish the requested time deadline, vblank, flip submission, buffer ownership and job completion. Check the native host's actual tick progression as well.
4. Trace the timebase read, prior timestamp, frequency conversion and stores. Note each clock's units, clamps, overrides, pause conditions, scale and rounding.
5. Trace consumers to their math or scheduling branch. A nominal 60 multiplier can convert seconds to animation units. Separately look for per-call increments, frame-index deadlines and truncated milliseconds.
6. Use strings and direct import xrefs as entry points. Find networking cadence at the gate that decides whether to prepare or emit work, and check what dispatches that gate.
7. Cross-build masks are discovery tools. Validate every candidate by its dataflow and surrounding branch behavior. Register allocation, TOC sections, scheduling and basic block layout can change between builds.

Static proof names the ELF, code address, clock units, wait condition and consumer. Runtime proof samples real completed frames, engine time, simulation progression and send counts for equal wall-clock intervals. A menu flip, a patch label and an isolated float constant each leave the corresponding gameplay claim open.

## Checked by the lead (2026-11-22)

Source lane: `work/re/frame-timing/` (Codex, offline, with the lead's prior-art file). I read the 01.50 program directly: the word at address `0x10748` is `0x3BA00002`, a "load the value 2 into register 29" instruction, and the community's 60 frames per second patch (`0x3BA00001`) changes only that 2 to a 1; the constant the lane names at `0x7F5360` is 0.0166667 (one sixtieth of a second). The rest of the lane's 43 code sites (`timing-sites.tsv`) were not re-derived by me. Nothing was run, so real frame rates and gameplay at 60 are unmeasured.

## Result for Warhawk

| Question | Finding (from the code) |
|---|---|
| Where the 30 frames per second limit is | One value set at start-up: the number of sixtieths of a second per frame, 2 by default. The swap routine sleeps until that deadline |
| What the 60 patch does | Sets the value to 1, so the deadline becomes 16.67 ms. One instruction |
| Does the game speed up at 60 | The traced physics step and animation clock use the measured time between frames, so they should keep correct speed. Two things count updates instead of time: a callback scheduler and a network send gate. Those would run twice as often and need checking in play |
| 60 real frames per second | A one-instruction change plus testing, once the native renderer and job system can sustain it |
| An unlocked frame rate | A project. The game and the host each pace frames, the game still waits on the graphics queue and on job completion, and the update-counting parts cannot be fixed with one global time scale |
| Motion blur patch | Separate: it forces one render call's result to zero at `0x3C2268` |

Order for the port, when it reaches that stage: optimised build first (`kb/frame-rate.md`), then the one-value change as an option, then measure game speed, physics and network send rate against the 30 frames per second behaviour before offering it for online play.
