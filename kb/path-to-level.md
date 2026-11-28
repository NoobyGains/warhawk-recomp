# From Local Games to a loaded level: what the game needs, in order

**Answer:** the road is mapped but not yet driven. The earlier emulator runs of the disc build show every stage from the Main Menu to "Loading" on Island Outpost, and both of them die during the load, before any playable frame. The native 01.50 program contains the same path. The first things in the way are two boot-time network answers (one being fixed, one open), then the LAN socket calls, then the level load's SPU jobs, with the collision job the most likely to fail.

Done 2026-11-22 by lane `work\wave4\path-ahead\` (Codex, static analysis plus existing logs; no runs). Checked by the lead: three of the log lines it relies on (below). Ledger: `work\wave4\path-ahead\next-blockers.tsv` (162 rows in the order reached); narrative and code addresses: `FINDINGS.md` there.

## The stages (disc build on the emulator, this morning's two captures)

| Stage | What happens | Evidence |
|---|---|---|
| Local Games entry | a UDP socket, bound to port 10029, broadcast enabled, address queries, then repeated receive polls on the main thread | probe log lines 33339 to 33360 (lead checked 33349 to 33350: bind to 127.0.0.1:10029) |
| Discovery | a 188-byte datagram sent to 255.255.255.255:10029 | second capture, lines 32074 to 32075 (lead checked) |
| LAN lobby, Create Game | LAN Home, server options, Island Outpost / Team Death Match, "Creating Game" | pictures indexed in the lane |
| Load | the front end shuts its video decoder down, unloads modules, remaps graphics memory; looks for a loose `levels/multi/multi02.psarc` (not found, expected: the level is inside the two archives); opens the level's sound bank and `flight_01.mp3` | probe lines 67263 to 74050 |
| In level | **never reached.** One capture dies with all six SPU workers faulting in the collision job's result write-back (`size=0xffff`; lead checked line 76205). The other times out on a graphics semaphore, cause unknown | probe line 76205; second capture line 58201 |

Both captures used the emulator's LLVM PPU decoder, which its own tracker reports as crashing this game on load. A fair run to a playable frame (static interpreter, 01.50) still does not exist; it needs keys sent to the emulator.

## The same path in the native 01.50 program

- Network thread: entry `0x4A0210`; init at `0x4A0298`, state query at `0x4A02FC`.
- Sign-in machine: update function `0x25CBD0`; state 2 polls the status; state 8 reads the ids; state 15 reads age, content rating and chat flags; the ticket request is at `0x25D998`, reached by the boot itself.
- LAN set-up candidate: `0x1F5E50` and `0x1F6B70` call `0x6DDF0`, which sets port `0x272D` (10029). Send and receive wrappers are at `0x67B36C` / `0x67B438` and `0x67AFA8` / `0x67B0C8`.
- Level load: collision job registered at `0x463C9C`, submitted through `0x463C20`, readiness published at `0x682CC4`; the job image is at file offset `0x70E500`, local-store entry `0xFB50`, with its result write-back at local-store `0xFA58`. It is lifted (image 203).
- Not resolved: the exact route from pressing the Local Games button to the socket calls (it goes through indirect calls).

## The ten most likely stops, in the order they will be met

1. `cellNetCtlGetState` answering with an error when offline (fix in progress: `kb\boot-reference-0150.md`).
2. The boot-time ticket request in loopback mode.
3. The network-start dialog's result having to agree with the sign-in state.
4. `bind` on port 10029 (a second bind, or the wrong address).
5. The content-rating flag getter (a negative answer fails the sign-in step).
6. `recvfrom` on the main thread (must not block; must deliver the game's own broadcast in loopback mode).
7. `sendto` the broadcast address (rewritten to loopback by patch 0003; whether the game then hears itself is untested).
8. Graphics memory remapping during the load.
9. Publishing readiness to the SPU job workload (a missed wake leaves the submitter waiting forever).
10. The collision job's result write-back.

Ledger totals: 67 firmware functions on the path (49 implemented, 14 stand-ins, 4 unregistered), 29 SPU images (all lifted), 66 files (41 present, 25 "missing" that are mostly expected loose-file probes).

## Method worth reusing

- Start from saved captures and their exact settings; end at the first failure and record the last confirmed screen.
- Parse call entries, errors, file opens and counters separately; a counter delta only locates activity to an interval.
- Join imports by library and NID; keep raw system calls visible even without an import match.
- Track each SPU job by submit site, file offset, guest address, local-store entry, image id, registration and observed binding. Registered is not the same as ran.
- One missing loose file can be an expected override probe: check the archives before calling it a fault.

## Update 17:10: the real 01.50 on the emulator, driven to the load (lane `work\wave4\rpcs3-match-0150\`)

- **Local Games on the real 01.50 needs no PSN sign-in.** With a loopback link and PSN disconnected: Main Menu, Local Games, LAN Login, LAN Home Page, Create Game, Start Game, "Connected!", then the loading screen for Island Outpost, all reached with keys posted to the emulator window (no real key presses). The exact firmware calls for each step are in `work\rpcs3-reference-0150\match\run-S2\` and summarised in `kb\network-loopback.md`.
- **Key route that works** (posted to the game window): Return at the title; Down, X (Local Games); X (Login); Right, X (Create Game); X, C, Right, Right, X (Game Options; the default is already Island Outpost, Team Death Match); C, Right, X (Start Game).
- **The load still dies on the emulator with the PPU static interpreter** when the SPU decoder is LLVM: four SPU threads end at local-store `0xFA58` with a transfer of `size=0xffff` (`match\run-S4\RPCS3.log` at 2:21.9). That is the collision job's result write-back, the same address found in the native program. So it is not caused by the PPU decoder. **Answered at 17:15: with the SPU decoder changed to ASMJIT (the single change), the real 01.50 loads the match and shows a live frame** (`match\run-S5\t0331.jpg`, 31.67 frames per second). So the bad transfer size is an artefact of the emulator's SPU LLVM decoder; the job itself is correct game behaviour.
- A cold-cache attempt did not die but stalled on a graphics semaphore, the same one as in this morning's second capture.
- `sceNpManagerGetChatRestrictionFlag` fails with "not initialised" just before the load on the real game, and the game carries on.


## The shortest road to a level: Training with a link (emulator reference, 2026-11-22, 17:45)

On the real 01.50 with the loopback link up and PSN disconnected, **Training loads a level in about 34 seconds and needs no lobby**: Return at the title; Up (the Main Menu cursor starts on Online; Up moves it to Training); X; X to enter the mission list (Ground Combat is first; the others are Vehicle Combat, Warhawk Combat, Flight Practice); X to start. Loading screen "Eucadia: Ground Combat / Training", then the spawn map with a tutorial box; X closes the box, X spawns a soldier with a waypoint beam and tutorial text, at 30 frames per second. Run `work\rpcs3-reference-0150\match\run-S10-training-link\`, first-seen table `match\S10-first-seen.tsv`. An Island Outpost match takes about 170 seconds to the same point.

- Firmware calls first seen on this path: on choosing Training, `sceNpBasicRegisterHandler`, `cellNetCtlNetStartDialogLoadAsync`, and half a second later the unload and `cellSysutilUnregisterCallback`; the game then goes on with no sign-in error. At the level start, the same three as a match load (`cellMicSetNotifyEventQueue`, `cellAudioSetPortLevel`, `sceNpManagerGetChatRestrictionFlag` failing every frame).
- With the network disconnected the same choice gives "Network Initialisation" for about 17 seconds and then "Cannot establish a Network connection": Training needs a link, like every other mode.
- **So the first native level to aim for is Training, Ground Combat, in loopback mode.**


## First native level load (2026-11-22, 18:15, integration lane run 60)

**The native 01.50 build loads Training, Ground Combat and reaches the spawn map.** Checked by the lead: `work\port-0150\logs\run-60-t354.png` shows the top bar, the Eucadia spawn map with its compass and spawn marker, the "Training: Introduction" box and "Select", at 28 frames per second with 490 draws per frame.

- **How:** loopback mode with the link up from process start (no sign-in), START at the title, UP to Training, CROSS, then CROSS twice through the mission list. Build: toolkit v0.20.0 plus patches 0001 to 0025, the second SPU package. About 15 s from the last press to the spawn map (the emulator takes about 34).
- **What ran:** translated code for job images 200, 202, 206 to 212, 214, 215, 217 to 222, 224, 226 and 227 was entered; no rejected SPU code, no branch into untranslated code, no unresolved call, no "unimplemented" graphics line. The collision job (203) does not run until someone spawns.
- **What is wrong:** the 3D scene behind the panels is white. On the real game the same screen shows the live base behind half-transparent panels (`work\rpcs3-reference-0150\match\run-S10-training-link\t0176.jpg`). Being diagnosed (`work\wave4\white-scene\`).
- **Not yet done at that point:** spawning, the collision job with the size fix, the three level-start firmware calls, sound in the level.

What it took to get here in one afternoon, in order: the network-state answer (0013), the loopback answers matched to the real game (0016, 0017), the save-data answer that had been sending the game online by itself (0019), and the second SPU package. Each was found by comparing with the emulator reference, not by reading the native build's symptoms.


## First native spawn (2026-11-22, 18:31 and 18:36, integration lane runs 61 and 62)

**The soldier spawns in the native build and, with the collision size fix, stays alive.** Checked by the lead from the pictures and the logs, side by side with the real game (`work\team\compare-shots.py`).

- **Route:** run 60's route, then CROSS to close the Introduction box and CROSS again to spawn. A press sent while the screen is still changing is dropped; wait for the screen to settle (the driver's `wait-screen`).
- **Run 61 (no size fix):** respawn countdown, then the level, then "Warhawk suicide" about six seconds later and back to the spawn map. Every write-back of the collision job (image 203) carried a size with bit 31 set and was dropped. Nothing in the log said so: the "REJECTED" line is capped at 8 per process and the menu music and five load-time zero-size transfers had used the cap. (Patch 0027 removes that noise.)
- **Run 62 (one change: keep the low 16 bits of the size):** 80 write-backs logged with sizes `0x50` and `0x20`, no suicide, the soldier in the level from 112 s to the end at 240 s, about 29 frames per second, 848 draws per frame. This is what toolkit patch 0029 does by default.
- **Honest limit on the size fix:** it is confirmed to work in the game, and the Cell SDK's channel table describes that channel as 16 bits wide. It is not proven to be what the hardware does: the emulator clamps the value to `0xFFFF` instead of masking, and the soldier lives there too, so the emulator delivers the result some other way or sees a different value. The observed sizes (`0x20`, `0x60`) also do not all fit the formula from the static analysis.
- **What looks odd in the level** (run 62 at 194 s against `work\rpcs3-reference-0150\match\run-S10-training-link\t0219k.png`): 79% of the picture is pure white (the real game: 0.6%); no ground, buildings, soldier or waypoint beam; a long yellow dashed curve, the map boundary, crosses the view; the bottom interface is missing (weapon icon, grenade count, health bar); a black flag icon on the minimap; the top bar is a solid strip. See [white-scene.md](white-scene.md).
- **Not happening natively:** the level-start sound calls the real game makes (second audio port level, microphone queue, the per-frame chat flag) never appear in the native log, even after two minutes in the level.


## The level is visible (2026-11-22, 20:52)

With the depth-clear default corrected and depth clipping on, the native 01.50 build shows Training, Ground Combat as the real game does: spawn map over the live base, then the soldier in the level with the full interface, about 28 frames per second, music and sound. See [white-scene.md](white-scene.md) for the two causes. Not yet tested: moving the soldier, the other missions, a Local Games match, split-screen.
