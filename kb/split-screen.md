# Split-screen on 01.50: how it starts and what it needs

**Answer:** during a match, a second controller presses START and the screen splits vertically within a second; player 2 then picks a spawn point like player 1. It is entirely game logic: the game reads both pad ports from boot, and no new firmware call appears when player 2 joins. For the native build, the firmware side of split-screen is a second pad port that reports "connected" with real data.

Reference made 2026-11-22 by lane `work\wave4\rpcs3-match-0150\` (Claude Sonnet) on the real 01.50 in the emulator (PPU static interpreter, SPU ASMJIT, loopback link, PSN disconnected), run `work\rpcs3-reference-0150\match\run-S9-split\`. Checked by the lead: the picture `t0268k.png` shows two soldiers in a left and right half, each with its own score bar, minimap, weapon display and health bar, at about 22 frames per second.

## What happened, in order

1. The normal route to a match through Local Games (`kb\rpcs3-reference.md` has the key route), player 1 spawns.
2. Player 2 presses START: the view splits into two halves. The right half shows player 2's HUD (marked with a circled 2) and the full-map spawn screen with "Select".
3. Player 2 presses cross: spawns as a soldier on the other team; the d-pad moves him.
4. Frame rate on the emulator drops from about 30 to about 22 in the split view.

## What the game asks of the firmware

- From 10.8 s after start, every frame: `cellPadGetInfo`, `cellPadGetData` for port 0 and for port 1, `cellPadSetActDirect` for ports 0 and 1; once each for both ports: `cellPadClearBuf`, `cellPadSetPressMode`, `cellPadSetSensorMode`. `cellPadInit` asks for up to 7 pads.
- When player 2 joins: **nothing new**. The first-seen list from that moment on is empty.

## Native Windows test results, 24 November 2026

The native build accepts scripted input on separate pad ports. Run 132 reached two spawned soldiers on Island Outpost, with separate cameras, weapons, minimaps and HUDs. Windows reported zero connected XInput slots during a separate device check. Physical-controller input remains open. [Pad and spawn evidence](../work/team/resume16/split-input/run132-evidence.md) · [Controller check](../work/team/resume16/xinput-hardware.md)

The round setup and summary both showed five minutes. At 496 seconds both views were still rendered. At 498 seconds the image was black. Direct3D reported device removal on Microsoft's WARP adapter. The first failed Present was at backend frame 7838. The scoreboard remains open for verification on the native port. [Round-end review](../work/team/resume16/regression-route/RUN132-RESULTS.md)

## Firmware requirements identified from the reference

- The pad library reports each participating port as connected and delivers its own data. The Windows backend supports separate test files for ports 0–3. A real XInput pad takes the lowest free guest port when it appears and keeps it until it is unplugged (patch 0090; see the update at the end). [Four-port fixture](../work/team/resume16/four-player-pad-harness.md)
- Twice the rendering work: two views per frame. The emulator's drop from 30 to 22 is a hint of the cost.
- How three and four players are laid out, and whether a second player can join from the lobby rather than in the match, are not yet observed. A static lane (`work\wave4\splitscreen-static\`) is reading the code for that.

## Emulator key sets used (keyboard handler, both players, posted to the game window)

Player 1: Return = START, Space = SELECT, X = cross, C = circle, Z = square, V = triangle, arrows = d-pad, W A S D = left stick. Player 2: P = START, U = SELECT, J = cross, K = circle, N = square, M = triangle, I / L / H / O = d-pad up / down / left / right. The profile is `config\input_configs\BCES00008\Default.yml` in the emulator copy (a copy is saved in the run folder).


## What the code says (static reading, lane `work\wave4\splitscreen-static\`, Codex, 2026-11-22)

Read from the 01.50 program and its text; not run. Checked by the lead only against the emulator picture (the two-player side-by-side layout matches). Addresses and details: `FINDINGS.md` in the lane.

- **Who may join.** The server settings have an "allow split screen" switch (read by the settings parser at `0x9E9C8`, stored as bit 25 of the settings word; the next bit is "split-screen players on the same team"). The game text includes "Split Screen Not Enabled" and "Team Switch Not Enabled For Split Screen". Ranked settings turn split-screen off, and dedicated-server descriptions exclude local players on the hosting console.
- **How the join is read.** Seen on the emulator: START on pad 2 during a match joins a second player. Where the code detects that press is NOT established. (Correction 2026-11-22 22:39, from the decompiled code: the function at `0x266B8` polls every pad port 0 to 6, raw state then processed state, and contains no button test, so the earlier claim that it samples START with mask 8 on the other ports is withdrawn.) A free viewport 0 to 3 is assigned at `0x73C70`.
- **Layouts.** The viewport function (`0x75B58`) counts assigned viewports and picks rectangles from a table: two players side by side (a second mode stacks them; no menu option for it was found); three or four players use a 2 by 2 grid, top-left, top-right, bottom-left, bottom-right. With three players one quarter is unassigned; how it is drawn is not known.
- **Per player:** own camera, own HUD rectangle; the preferences save has an indexed controller record and screen margins.
- **Not verified:** START at the first spawn map or in the lobby, three and four players, and everything about the native build's split view.

## Native status (2026-11-22, evening)

Toolkit patch 0020 adds what the firmware side needs: `PAD_FILE_2`, `PAD_FILE_3`, `PAD_FILE_4` script ports 1 to 3 (a port with such a file reports connected), a second XInput controller becomes port 1 (corrected 28 Nov: the first pad that appears is port 0, the next free one port 1, whatever Windows slot each is on), and `PAD_KEYBOARD_P2=1` gives player 2 a keyboard key set. Not yet tried in the game: the native build has not loaded a level yet.

**Test recipe once a native match is running:** player 1 spawns; write `0x0008 8` to the port-1 pad file (START for eight reports); expect the view to split within a second with a spawn map on the right; write `0x4000 8` (cross) to spawn player 2; the log should show a `PAD_FILE press ... port 1` line for each.

## Native test on 23 November

Run 118 loaded Island Outpost, accepted player one's spawn, then accepted START and CROSS on port 1. A circled 2, second scoreboard and Select prompt appeared on the right. The right-hand world stayed black and the NVIDIA-backed Direct3D device reported removal. Two soldiers, independent movement and match results remain unverified. [Run evidence](../work/team/native-test-20261123.md) · [Two-player screenshot](../work/port-0150/logs/run-118-t138.png)

## Update 28 Nov 2026: which pad is which player (pc-shell lane, patch 0090; not yet confirmed with real pads)

- **Before 0090** an XInput pad on Windows slot n was always guest port n. Windows hands out slots in the order pads are switched on, so a lone pad on slot 1 or 2 was player 2 or 3 and player 1 was left on the keyboard.
- **With 0090** a pad takes the **lowest free guest port** when it appears and keeps it until it is unplugged. With the usual slots 0 and 1 nothing changes. Unplugging player 1 in a match does not move player 2; the pad that comes back takes the lowest free port. The log says so: `[cellPad] XInput slot 1 is port 0 (player 1)` and `... unplugged: port 0 is free`.
- **`PS3_PAD_XINPUT_SLOTS=a,b,c,d`** (1 to 4 different slot numbers 0 to 3) pins the order instead: the pad on slot a is port 0, slot b port 1, and so on; slots not listed are never read (a virtual pad that a tool keeps on slot 0, say). A bad value is ignored and logged. Rumble goes to the slot of the pad behind the port.
- **Hot-plug:** an empty slot is looked at once a second, so a pad is seen within about 1.25 s; the port reports "assignment changed" once through cellPadGetInfo/GetInfo2. How the game reacts to a pad vanishing in a match is not known yet.
- **Scripted input:** `PAD_FILE`, `PAD_FILE_2..4` can also carry sticks (patch 0092): `mask count lx ly rx ry`, stick centre 128.
- **Tested** with faked controllers (clang-cl host tests, 261 checks for 0090); **not tested** with a real pad or in the game. The five-minute test for David is in `kb\try-it-yourself.md`.
