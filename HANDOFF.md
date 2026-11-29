# Warhawk port handoff

## 29 November morning

**Priority:** continue whole-game Ghidra understanding. See the public [Ghidra guide](docs/GHIDRA.md). Local working evidence is under `work/team/resume-20261129/`; the annotated project is `work/re/ghidra-projects/20261129/warhawk0150.gpr`.

**Coverage:** runs 225–227 observed returned targets at **2,309 of 7,918** originally unresolved call sites; 5,609 still lack an observed return. Static SPU DMA mappings are complete for **25 of 28** jobs; 219, 226 and 227 remain partial. The final ledger hashes 564 inputs with zero missing.

**Recent runs:** run 229 stopped off-pad with 0/3 wheel contact and no trial commands. Its later atlas replay proposed a bounded descent at `tdm10@686`; it was not flown. Run 230 narrowed the player gap from about 527 ft to 184.793 ft, then reached the 270.024-second limit before entering the 150-ft shot band. It sent zero R1 and recorded no projectile, damage or credit events; queue enqueue is not instrumented. A sealed replay shows the approach was still progressing at cutoff. The separately tested opt-in budget extension was not used in run 230.

**Validation and next tests:** the final public suite passed 253 tests with no skips. Live opposing-player targeting, firing, damage and credit remain unverified. Atlas descent, touchdown and takeoff also need live evidence.

**Resume locally:** start with `work/team/resume-20261129/PASS2.md` and `GHIDRA-STATUS.md`; use `pass2-duel/REPORT.md` and `pass2-flight/ATLAS-TRIAL.md` for the open live-test paths. `SESSION.md` is earlier context. Check the current hold and run owner before any launch.

## Night of 28-29 November 2026, closed at about 00:50 (owner went to bed)

**State:** the hold file `work/team/NO-GAME-RUNS.hold` is SET: remove it to allow runs. The heartbeat cron is stopped, and every lane was told to write its STATE-FOR-RESUME.md and stop. **Resume from:** `work/team/lead-20261128/integration/LEAD-INBOX.md`. The entry "THE RUN QUEUE" is the single ordered queue; later entries add items 5b, 11-13 and candidate-10. Read `work/team/lead-20261128/LOG.md` (every step, clock-stamped), `COMMON.md` (rules: quiet windows, [TIMED]/[UNTIMED] run labels, one build-token line per holder) and each lane's STATE-FOR-RESUME.md.

**Owner launcher:** `work/play/bin` = **candidate-6 C0C1E24D**: the flash-frame fix 0132 plus the freeze fix 0120. It passed its self-test; the previous build is kept in `bin.bak-20261128-115CF8C9`.

**Builds (D:/tmp/integration-20261128/cand/):**
- rel7 236FB4B5: candidate-6 + 0133 (cloud target deswizzle) + 9230 (NAVPROBE). Passed run 209.
- rel8b BF5D1405: tree f175172d; the current base. It adds 0140/0141 (frame-rate option + clock fix), 0150/0151/0152 (keys, mouse look, FOV) and 9250 (two-pointer peek), all OFF by default. It passed run 212 (all-unset split, same as run 194) and run 214 (PS3_KBM=1 boot).
- rel9 0C83F746: tree bb25c96d = 8b + 0134 (depth live copy) + 9209 (RTINIT address log). In run 215 the sky slabs on the blue helipad were GONE (compare run-215-t290 with run-203-t290). Run 216 (0134 off) was closing at shutdown: read its result.
- **Next build, candidate-10** = candidate-9 + 0142 (the 28-hour job-wait sleep fix) + 0160 (the menu-path commerce import; needs the lifted ppu_hle_nids.cpp regenerated). Its first run is a normal split route. Pass lines are in LEAD-INBOX. Then it goes to the launcher.

**Proven tonight:**
- Flash frames fixed in both shader modes (runs 203/204/208). Issue #3 is closed. The fix costs no fps (210 vs 211: 36.03 vs 36.00).
- Decoded collision matches the game's own collision query: 907/912 (run 209).
- The 30 fps cap is the game's own limiter. Uncapped Training runs at about 36 fps and is CPU-bound (the main thread waits on SPU jobs).
- Data pass: about 81.5% of the game's 1.39 GB at 100% (61.5% strict + 20% standard media). The level files are at 99.85% (about 0.4 MB unknown).

**Next, in order (LEAD-INBOX):**
1. The LOS hunt on 8b (the harness posted LOS READY; v6 is live and v7 waits in harness/wip/v7). A kill ticks a rung-3 check.
2. The quiet window: the M1 speed pairs, perf's F runs, C0.
3. Candidate-10.
4. The tdm10 split flight run, tdm2, then Eucadia (rung-4 calibration first).

**3/4-player split-screen (rung 4, static read by decode-rtt):** the game is ready (2x2 grid for 3-4 players; P3/P4 join with START). Missing on our side: the harness driving pads 3/4, a four-view checker, and an emulator 3/4-player reference, which needs the screen (the owner's call). Details: decode-rtt STATE-FOR-RESUME.md and LOG.md.

**Corrections to lane state files (read before acting on them):**
- integration/STATE-FOR-RESUME.md says "LOS READY was never posted". It WAS posted at 00:21, at the top of integration/FROM-HARNESS.md (harness v6 live, suite clean; the lead checked that the gate is wired via action_route.py). The LOS hunt is the next run.
- Run 213 (V1 on M1c): the float check covered boot, menus and an unfinished level load, not gameplay. perf read the dump: the stall was the game's own job-wait fallback (sys_timer_sleep of 100,000 s), tripped by the slow check build; every job list had finished and nothing points at M1 itself. So M1 is not blamed, but not cleared for loading either: the first M1 pair must show a level load, run with hang-watch on. Fix 0142 removes that 28-hour sleep.
- Run 216 confirmed that 0133 alone fixes the blue-helipad slabs (clouds soft with 0134 off as well). The renderer will correct its 0133 note: the 0x00CA2E80 fill is video (local) memory, not main.

**Owner actions waiting:** the keyboard/mouse hand test (`work/team/lead-20261128/pc-shell/OWNER-TEST-KBM.md`, about 10 minutes, on candidate-8b with play-pc.cmd), the two-pad test, and the admin script from earlier.

**README:** live at https://github.com/NoobyGains/warhawk-recomp. It now has a "Side tracks" card next to the main bar (which stays at 49%, the road to a playable game). Never mention the Resistance port there (owner's request).

## Update 28 November 2026, 18:45 (session resumed after the restart)

The hold is lifted. The owner launcher is now **candidate-4 final 115CF8C9** (backup of candidate-2 in `work/play/bin.bak-20261128-82A6E00A`). Runs since the resume: 196 learning run (menus mapped), 197 solo locate run (player position words found; sky slabs and a flash captured), 198 control soak (running). Next: 199 = the Death Match kill hunt. Lanes: integration, harness, renderer. The repository is published on GitHub (NoobyGains/warhawk-recomp) without game material. Live log: `work/team/lead-20261128/LOG.md`.

## Session of 28 November 2026 (stopped ~17:10 for an owner restart of Claude)

**Resume here.** Read, in order: `work/team/lead-20261128/LOG.md` (every step and run of the day), `work/team/lead-20261128/integration/LEAD-INBOX.md` (the ordered queue the integration lane was working through), and each lane's `work/team/lead-20261128/<lane>/STATE-FOR-RESUME.md` (integration, renderer, harness, pc-shell). Lane briefs: `lead-20261128/<lane>/BRIEF.md`; shared rules `lead-20261128/COMMON.md`. Fix list: the Claude task list (rebuild it from the table below if it is gone). At stop the build token was free and **the launch hold `work/team/NO-GAME-RUNS.hold` was ON** (delete it to run games). **Run 194, the candidate-4 10-minute soak, finished clean (17:39):** check_rung3 YES on both views, HUD kept, players opposed, round end, results page (Player Scores at t778), 600 s, fps 31.07, no device removal, no fatal, vscr_nj, no_nan_velocity (`[DIAG9220] exit: 0 non-finite`), no_hang. NO only on vehicle/flight/kill (no actions in a soak). Looks odd: #9 washed sky and glowing tarmac in the right view; the checker's 'both players report the same team' from peeks contradicts the blue/red bars (peek team-word label to recheck). Run 195 (control) was refused by the hold file: nothing ran. Note: run 194 ran WITH the action driver (invoke-rung3 default), so the control soak must use the same mode (no -NoActions), or redo both with -NoActions. Exact command in `integration/STATE-FOR-RESUME.md`. **First job next session: the control soak (run 195) on `cand/rel4-ctl`** with the same settings, then compare DIAG9220 lines. Run 193 (P1-only) did not mount (P1 spawned at the other team's base) and showed the sky slabs on foot at t298-306; the agreed next capture is a separate P1-only self-trigger run (`RSX_CAP_WHEN=white>6`, per-op). The harness found that +0x89C is a heading vector, not a position.

**Builds (RTX 5090, scripted pads, pictures checked by the lead):**

| Build | What | State |
|---|---|---|
| Owner launcher `work/play/bin` | candidate-2 82A6E00A + shader cache `work/play/cache` (10.4 MB) + `VTX_WILD=0`, `D3D12_SHADER_CACHE` in play.cmd | Self-test passed; Training 31.5 fps; walking 340 s clean. Backups `bin.bak-20261128-6481ED69`, `bin.bak-20261128-47964C88` |
| candidate-4 final `D:/tmp/integration-20261128/cand/rel4` | 115CF8C9 = run131 replay + renderer series (0061-0068, 0069, 0070, 0072v2, 0071, 0074, 0076, 0073, 9200-9206) + 0090 + 9101 + re-lift + 0092 + **0120 (VSCR NJ default)** + 9220 (non-finite velocity detector) + 9301 (PORT_PEEKP) + project 0100 (SPU AVX2) | Training 32 fps, all checks clean (run 190); P1-only run 191; cold-cache split run 192 |
| control `cand/rel4-ctl` | 73E4494C = candidate-4 minus 0120 | built, not yet run |

**Fixed and proven in the game today:** frame-rate regression (0052/0053 diagnostic read the write-combined upload heap; 0063/0064/0061): Training 13.7 → 31 fps, split 5.7 → 28-31 fps. Lifter jump tables (9101) → no 233 s abort. Round end → first native results page, no device loss (5 and 10 min). HUD loss / black soldier → texture slots 256 → 1024 (0076). Failing shaders → 0 (0074). Async shader builds (0071; `D3D12_ASYNC_SHADERS=2 D3D12_ASYNC_SKIP=screen`) + disk cache (0065) + stable keys (0073: cold cache 5 % duplicates vs 35-49 %). SPU AVX2 (0100): SPU CPU per frame −20 %.

**Rung 3 status:** YES so far on both views, HUD kept, players opposed, round end, results page, 600 s, fps ≥ 25 (30.4 in run 170), no device removal, no fatal; vehicle mount (hold CIRCLE 2 s beside the Warhawk) and flight (R2 3 s) shown in P1-only run 182. **Missing: a kill** (harness plan: Death Match on Island Outpost 'Main Base', learning run `invoke-auto-gated.ps1 -Learn` first, then the hunt with PORT_PEEKP positions) and the three 10-minute gate runs. Scripted pads only: the owner's two-controller test (`kb/try-it-yourself.md`) is still required.

**Open, in priority order (details in LEAD-INBOX.md and the lane states):**
1. **NaN hang** (run 175, ~1 in 11 runs): root cause found statically (VSCR NJ never set; friction step in IeDualShapeCollider::FilterContactGroups), fix 0120 in candidate-4. Proof still needed: 10-minute soak on candidate-4 (`[DIAG9220] exit: 0 non-finite`, `[ppu] main context VSCR 0x00010000`, no_hang) and the control soak on rel4-ctl (expect DIAG9220 hits at lr 0x00479294).
2. **Flight sky drawn as flat slabs / #9 white blow-outs:** helipad capture (run 191): our renderer applies the game's DynamicGamma curve exactly, and 0054 hands the exposure job the right bytes (renderer static check, 16:59). The job's curve sits at its brightening floors (high 0.75, exponent 0.7) in almost every frame because our pre-gamma scene is dark, so the likely real fault is dim lit surfaces (old fix-list item 20), not 0054. Deciding test: RPCS3 with Write Color Buffers ON at the helipad and the split spot, read 0x00BBF5EC-F4 (low/high/exponent); floors there = the look is the game's own, higher values there = our scene is too dark. Cheap native check still queued: helipad with `RSX_MAIN_RT_WRITEBACK=0` and `PORT_PEEK=00BBF5E0:12,00BBF610:12` (PORT_PEEK caps each entry at 16 words). Flight capture run 193 was in progress at stop. Details: `integration/FROM-RENDERER.md`.
3. **Flash frames:** one bright batch right after each compile stall; hypothesis: the post-stall batch replays more than one game frame; the self-capture recipe is in LEAD-INBOX item 6.
4. **Performance steps:** 4b = + spu-perf 0104/0105 (SPU float under RZ; run with RZ_CHECK=ON first), 4c = + 0101/0102/0103 (SIMD VMX helpers, PPU FMA), 4d = + ppu-nan 0122 (upstream #844 port, re-lift). All bit-exact on the host, none run in the game.
5. #10 bottom band in P2's view (repro: P2 at the aircraft spot, route 124).

**Owner actions waiting:** run `D:/Tools/_admin-pending/install-admin-20261128.ps1` elevated (PIX, Nsight Graphics, Nsight Systems, WER dumps); restart Claude/Codex/agy windows (updated plugins, obscura 0.2.7, new `ghidra-headless` MCP on a project copy, agy 1.5.19); the two-pad test; optionally file `work/team/lead-20261128/ppu-nan/upstream-issue-draft.txt` upstream.

**Notes:** G: has ~25 GB free (captures go to D:). Messages to the integration agent stopped arriving at 16:05; the file channel (LEAD-INBOX.md, FROM-<lane>.md) worked. Tools installed today: `work/team/tooling-2026-11-28/REPORT.md`, `work/team/lead-20261128/debugtools/REPORT.md`. KB entries added: `kb/d3d12-regressions.md`, `kb/debug-toolset.md`, `kb/vertex-data-base.md`; docs updated: `docs/LOCAL-WINDOWS-BUILD.md`, `kb/try-it-yourself.md`, `kb/split-screen.md`.

## Earlier checkpoint (24 November 2026)

## Overnight checkpoint, 24 November 2026 at 00:43 London

David requested shutdown. The game closed normally, the build token is free and the overnight launch hold is active at `work/team/NO-GAME-RUNS.hold`. All 16 worker lanes are stopped or finished. Pending smoke tests and hardware runs require a new resume instruction. The existing playable launcher is still on patch 0060.

| Test | Last verified result |
|---|---|
| Run 132, WARP, five-minute Island Outpost Team Death Match | Setup showed five minutes. Both scripted soldiers and HUDs rendered through t496. The device was removed at frame 7838 during round expiry, followed by 629 failed Presents. The tie music opened, but scores were never visible. [End-of-round evidence](work/team/resume16/regression-route/RUN132-RESULTS.md) |
| Run 133, RTX 5090, short two-player test | Both players spawned. All 4,133 Presents succeeded. All 30,579 debug messages allowed after setup were drained, with zero severe messages. Reported FPS averaged 5.51 in 71 samples with a median of 6.31. Black and overbright scene frames remain. Two physical controllers and a completed hardware match are unverified. [Device report](work/team/resume16/device-timeline.md) · [Hardware split screen](work/port-0150/logs/run-133-t210.png) |
| Run 134, WARP, targeted spawn capture | Interrupted for bedtime at 74 seconds. Game exited with code 0 before any spawn-capture pulse or aircraft input. No capture verdict. Run 135 has not started. |

**Saved builds.** Two local executable folders with their FFmpeg DLLs are under `work/team/resume16/checkpoint-20261124/`. All eight files were copied and hash-verified. `hardware-tested` contains the run 133 binary. `instrumented-clean` contains a fresh normal CMake build from regenerated PPU and SPU sources. Its executable differs from the manually linked instrumentation build used in the interrupted run 134. [File hashes](work/team/resume16/checkpoint-20261124/checksums.json) · [Build provenance](work/team/resume16/build-bundle/RUN130-132-BUILDS.md)

**Resume first.** After David resumes, lift the overnight hold and use a new run number and fresh capture directory. Repeat the interrupted WARP spawn capture using the saved clean instrumented executable, record its hash in the run manifest, and align pass images to the first corrupt frame. The other immediate test is the five-minute results transition on the RTX candidate. The Windows play folder passed preflight. Its actual consumer launcher smoke, two-controller handling, vehicles, combat and the 25 FPS repeatability gate remain pending. [Capture setup](work/team/resume16/render-targets/invoke-run134.ps1) · [Coverage](docs/STATUS.md) · [Windows launcher](docs/LOCAL-WINDOWS-BUILD.md)

Work is saved locally. The release patch audit, end-of-round vertex probe, device-loss handling, extended input integration and source-build wrapper were in progress at shutdown. Check individual lane files before treating these as integrated. Private binaries and game data must stay out of version control.

## Prior checkpoints

**Later native tests, 23 November.** The owner resumed testing after this overnight checkpoint. Runs 117–119 reached Training and Island Outpost. Runs 120–124 investigated the renderer on Microsoft's WARP adapter. Run 124 reproduced a format mismatch and a resource deleted before command-list close, followed by device removal. The original overnight hold and run 117 instructions below describe the earlier session. See the [native test record](work/team/native-test-20261123.md) and [16-stream test results](work/team/resume16/RESULTS.md) for the latest verified run.

The owner asked to save the state and stop for the night. Nothing is running: no game, no emulator, no Ghidra, no Codex or Gemini job, no build. All worker lanes were told to write their state and stay idle.

**The launch hold is ON** (`work\team\NO-GAME-RUNS.hold`, created 00:09:57 after the last test run ended): every lane's launch script refuses to start the game or the emulator until that file is deleted. The owner's own launcher `play.cmd` is not affected. Delete the hold file before asking a lane for a test run.

## Resume checkpoint (2026-11-23)

- The local coverage tables confirm 22,217 decompiled functions and 21,935 descriptions. The other 282 entries are firmware import stubs. All 46 pending class cases are merged and the current inventory names all 591 virtual tables. The hierarchy check removed 22 circular base relationships and preserved the stronger links where the evidence distinguished them.
- A read-only replay of the current class vote calculation against seven saved function tables gave the same votes for `0x007A3F08` and `0x007AA100` with and without the 15 extra tables. Neither has a majority in those snapshots. The earlier naming decision still needs review against the actual class methods and constructors.
- Run 116 logged 171 long-frame timing rows with zero numbered phase markers. Its `swap+` field is the time from the last marker to swap-hook entry. With zero markers it covers the entire interval between two swap-hook entries. The log establishes when the hitches occurred. Their location within the frame remains open. Run 117 should show numbered markers in its hitch rows before those rows are used to attribute time to a phase.
- The saved RPCS3 reference reached split-screen on 01.50. The saved native Training comparison shows the terrain, sky and HUD. The renderer and reference status are reflected in [README.md](README.md) and [Phase 0](docs/PHASE0.md).
- The REA MCP server is pinned to GitHub's current release, 6.10.1. Its static readers confirmed the 01.50 executable is a big-endian PPC64 ELF. The Windows Ghidra provider rejected that target, and GitHub `main` has the same admission restriction. The refresh therefore used the existing direct Ghidra pipeline. It wrote 591 vtable labels, applied 21,935 function names, and kept the 282 firmware thunk names.
- The refresh produced 22,217 decompiler outputs with zero failures. Calls, data xrefs and string tables matched the pre-refresh snapshot apart from name columns. The 72 body diffs beyond identifiers all resolve to equivalent addresses for the 15 new vtable arrays. The rollback snapshot is `D:\tmp\wh-ghidra\before-resume-20261123`.
- The [native Windows roadmap](docs/NATIVE-PORT-ROADMAP.md) sets the next acceptance gates for the frame flashes, CPU fallback measurement, offline split-screen and a repeatable local builder.

## What you can do right now

- **Play the native build:** `G:\Projects\warhawk-recomp\work\play\play.cmd` (build 47964C88D3FD = integration tree + toolkit patches 0038 to 0060, no private changes; self-test passed 23:55: Main Menu correct, closes and exits by itself in 2.7 s).
- **What it shows since this session:** the Training level with its full interface, no stretched flag, correct sky and ground, working exposure, proper sunlight. Side-by-side pictures with the real game: `work\play\native-level-sunlight-vs-real.png`, `flag-stretched-before-after.png`, `native-level-stripfix-vs-real.png`.

## What was done on 22 November (evening)

1. **Reverse-engineering pass (the owner's top priority: "get this to 100% first").** Record: `kb\reverse-engineering-pass.md`; definition and counters: `work\re\full-pass\DEFINITION-OF-100.md`, `coverage.json`.
   - Decompiled by Ghidra 12.2 (driven directly; the REA tool refuses PowerPC): 22,217 of 22,217 functions.
   - Read and described: 22,217 of 22,217 (21,935 by readers, deep dives and arbiters; 282 firmware call stubs). Names by confidence: high 1,577, medium 15,855, low 4,503 (low = mechanical description, role not determined).
   - Independent sample check (a different model re-read ten rows per pack against the code): 135 of 135 packs pass; 1,340 rows: 919 right, 417 weak, 4 wrong (re-decided).
   - 430 disputed names arbitrated; 576 of 576 classes named; names written into the Ghidra project (run finished 00:01; project `D:\tmp\wh-ghidra\project\warhawk0150`; pseudo-C per function in `work\re\full-pass\decomp\c\`).
   - Structure: spine (frame order, threads, level load, shutdown) `work\re\full-pass\spine\`; render-frame map and three lane dives `work\re\full-pass\dives\`; 18 Codex deep dives `work\re\full-pass\dives\codex\` (each checked on five claims: 90 claims, none wrong); SPU programs `work\re\full-pass\spu\` (30 of 30 listed, record format decoded).
   - Master table: `work\re\full-pass\functions.tsv`; final name list `reading\merged-names.tsv`; classes `classes.tsv`, `class-slots.tsv`; data cross-reference `globals.tsv`.
2. **Game fixes that came out of it** (all confirmed in the game by the lead's runs, all in the launcher):
   - Flag flickering all over the screen and junk corners in ground meshes: the game's strip-cut marker (index 65535) was drawn as a vertex. Toolkit patch 0057. Fix-list items 24 and 20.
   - Dim sunlight: shadow maps are bound as depth-format textures and the renderer dropped such bindings. Toolkit patch 0060. Item 20.
   - Exposure job never saw the real picture: toolkit patches 0054 + 0058 (write the analysis picture back into game memory).
   - Also in: 0052/0053 (wild-vertex log), 0055 (DPI-aware window, switched off in the launcher with `PS3_WINDOW_DPI=0` until checked by eye), 0056 (self-triggering capture, not yet run on the device), 0059 (channel order on render-target samplers).
   - Settings save: loads on the next start and is rewritten on exit (integration lane runs 113 to 115; see its `status.txt` for the exact wording).

## First jobs when work resumes, in order

1. **Finish the SPU read/write audit:**
   - The class-namer cases `cls-012` through `cls-014` are merged. The 15 late tables are included in the 591-table inventory. The six payload-field decisions are recorded in `dives\net-payloads.tsv` and the two payload dives.
   - The second Ghidra refresh is recorded in `decomp\logs\codex-resume-refresh-20261123.log`. The class names include 131 high, 388 medium and 72 low-confidence labels. Subsystem placements include 20,074 high or medium and 2,143 low-confidence labels.
   - Trace the remaining jobs' region reads and writes from policy descriptors and their own MFC commands. Keep builder intent, instruction-level proof and runtime checks distinct in `spu\SPU.md`.
   - The [occluder, depthmerge and occludee audit](work/re/full-pass/spu/jobs/depth-occlusion-dma.md) verifies eight GET paths, three PUT paths and five policy preloads. The regenerated inventory now distinguishes both occlusion jobs' GET source at +0x44 from the PUT destination at +0x48.
2. **Picture faults still open (fix list in the Claude task list):**
   - Item 22: single frames where the 3D scene is black, white or noise while the interface is normal, one at level entry in every run. Measured by the integration lane's run 114: the game's own fade value stays 0, so it is NOT the fade; the bad frames fall in clusters of host hitches of 100 ms to 4 s. Find what the host spends that time on and why a long frame shows a wrong scene. Run 116 (00:06) adds: the exposure values move smoothly and stay sane through every hitch, so it is not exposure either; every flash picture falls inside a cluster of long frames (103.8 to 111.0 s, 127.0 to 131.9, 146.8 to 151.8, 156.4 to 169.6; frames of 100 ms to 3.8 s). Tools: `RSX_CAP_WHEN="white>40|black>40"` (patch 0056; first run with `RSX_CAP_WHEN_LOG=1`) and the integration lane's frame-phase marks: its run 117 is built and ready as one foreground run (it was refused by the overnight hold): delete the hold file and ask for it.
   - Item 21 is CLOSED as harmless: the not-a-number text quads are carriage returns in CR LF text, a character the font lacks; nothing visible is missing.
   - Item 18: save, load, save is byte-stable; still to do: change an option and see it kept after a restart.
   - Item 25: a black flag icon by the player marker on the minimap (may be timing).
   - Soldier reads slightly brighter than the real one; cast shadows not yet seen in a walk-around.
   - Items 8, 12, 13, 14, 19 (test windows taking focus, voice-chat check, long intro card, player name, window size on the 150% screen).
3. **Then the plan as before:** a second mission, a Local Games match, split-screen (join press detection is located by the Codex split-screen dive), more levels.

## How to resume the lanes

The agents keep their context; a message wakes them. Each wrote its state before stopping:
- `warhawk-port-0150` (integration, test runs): `work\port-0150\status.txt` (it has the commands for the remaining runs). Its tree is at toolkit 0059: one step takes it to 0060. Its runner now has a watchdog and `PS3_WINDOW_DPI=0` built in (run 112 was orphaned for 54 minutes by a runner bug, an empty pad-file path, and its log holds no data). Its exe carries diagnostic hooks that do nothing unless `PORT_DIAG_HOOKS=1`. Ready and never run: run 117, the frame-phase timing for item 22.
- `warhawk-net-loopback` (toolkit patches, SPU): `work\wave4\imports-fix\READY.md`, `ready.txt`; `work\re\full-pass\spu\SPU.md`.
- `warhawk-re-full` (inventory, merges, classes): `work\re\full-pass\status.txt`. ONLY this lane runs `reading\merge_reading.py`.
- `warhawk-re-decomp` (Ghidra): `work\re\full-pass\decomp\status.txt`. Decompiler set-up is frozen.
- The lead's own build: `D:\tmp\lead-build\` (`ps3recomp` = integration tree + toolkit 0038 to 0060 committed; build with `cmd //c "D:\\tmp\\lead-build\\lead-build.cmd ffmpeg spu incr"`), runner `work\play\leadrun\run.ps1` (runs L18 to L26 this session; use `PS3_WINDOW_DPI=0` for whole screenshots).

## Rules added this session (also in `work\team\TEAM-RULES.md`)

- `work\team\NO-GAME-RUNS.hold`: while this file exists every launch script refuses to start the game or emulator (create it when the owner needs the PC; remove it on his word).
- `work\team\build-token.txt`: one build at a time across lanes.
- Never start a run and end the turn; never patch scripts through shell heredocs that contain backslashes (write the file).

## Quotas at the time of saving

- Codex: 60% of the week used, resets Tuesday 24 November 00:12. The whole reading pass, checks, dives, arbiters and class namers cost about 8 points. Codex stopped answering twice late in the evening (two small jobs hung); the readers before that ran 16 at a time without trouble.
- Gemini (both accounts): main models' 5-hour allowance was emptied at 22:20 (back about 02:55); Argon's weekly allowance is exhausted on both accounts until about 29 November. Lesson saved in the agy memory note: about 12 large-file jobs per account per 5-hour window; never Argon for bulk.
- Claude: this session's account was at 32% of its week at 22:21; the other Claude account showed as exhausted.
