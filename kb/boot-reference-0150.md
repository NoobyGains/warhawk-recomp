# What the real 01.50 shows at boot, and where the native build first differs

**Answer:** with the network and PSN both disconnected, the real game plays four intro movies and reaches a "Press START button" title screen, with no network screen at all. The native build skipped all of that and showed a network error, because the toolkit answered one network-status call with an error. Everything before that call is identical in both.

Done 2026-11-22 by lane `work\wave4\rpcs3-boot-0150\` (Claude Sonnet), emulator copy `D:\Tools\RPCS3-claude-0150\`, PPU static interpreter, no keys sent. Checked by the lead: the contact sheet (`sheet-runB-0-45s.png`), the first-difference table, and the toolkit code that makes the wrong answer. Results: `work\rpcs3-reference-0150\boot-only\`.

## The real boot (run B, seconds after launch; run A agrees within 2 s)

| Time | Screen |
|---|---|
| 2 to 7 s | the emulator's own loading screens (shader precompile, "Analyzing PPU Executable", "Building SPU Cache") over the game's cover art |
| 7.6 to 15.4 s | black |
| 15.4 to 19 s | THX logo |
| 20 to 25 s | "Sony Computer Entertainment presents" |
| 26 to 30 s | "A Santa Monica Studio Production" |
| 31.6 to 36 s | Incognito logo |
| 37.5 s on | Warhawk title, "Press START button", "[1.50]", with the autosave notice for the first seconds |

## First differences (full table with both log lines: `first-differences.tsv`)

0. Identical up to the game's network thread: the same 13 firmware calls in the same order (sceNp init, status, term; pad; keyboard; background-music enable; trophies; save-data load; network control; audio; save-data load; microphone; video decoder), and the same thread creation order.
1. **First difference: `cellNetCtlGetState` right after `cellNetCtlInit`.** Real game: no error; the thread keeps calling it every 0.5 s for the whole run (160 calls). Native build, default mode: `GetState() -> error NOT_INITIALIZED (offline mode)`.
2. Native then calls init again, term, and unloads the three network modules within a millisecond; the thread ends. The real game does none of that.
3. On screen: native shows "Network Initialisation", then "Cannot establish a Network connection", no movies, no title. Real: movies, then the title.
4. Not a difference: both open `music/shell/maintitle2.mp3` at the same point.
5. The native build answers four firmware calls it does not have with a fake success (`cellKbRead`, `cellOskDialogAddSupportLanguage`, `cellFontInitLibraryFreeTypeWithRevision`, `cellFontOpenFontsetOnMemory`); the real game uses them.

**Cause in the toolkit** (`libs\network\cellNetCtl.c`, `cellNetCtlGetState`): when offline it deliberately fails the query "rather than report state=Disconnected", a choice made for another game's connect loop. Fix assigned to the toolkit lane: after a successful init, an offline query returns success with state "disconnected". The emulator log records calls, not return values, so the state value is inferred from the missing error line and the game's behaviour.

## Method worth reusing

- Boot both, list the firmware calls in order from each log, and walk down until the first line that differs. That one line explained every boot symptom at once. A lane had spent time on leads inside the game's intro code that this made unnecessary.
- Check the emulator's `config.yml` for the network and PSN settings before every run, and refuse to start otherwise.
- Take pictures per process with `PrintWindow`; make the script DPI-aware first (`SetProcessDPIAware`) or the pictures are cropped.
- Do not confuse the emulator's loading screen with the game: it draws the game's cover art (logo at the lower right) behind its progress bar.

## Limits

- Three runs; two were ended by a person closing the window (the owner was moving windows at the time), after the title had already been on screen for over 40 s. In run A a START press reached the emulator from outside the lane, which showed the Main Menu with "Online" highlighted.
- Nothing past the title screen was observed on purpose: this lane sends no keys.
- Network connected, or PSN "simulated", was not tried: that could send packets off this PC and is the owner's decision.


## The second cause, and the fix (2026-11-22, 18:10): a missing save reported as loaded

After the network-state fix the title screen appeared but the native build still skipped the four intro cards and left the title by itself after a second, starting the game's network flow with nothing pressed. Cause, found three ways independently (the toolkit lane's save-data work, a Codex code-reading lane, and the study of another team's port) and confirmed on both sides:

- At boot the game loads a save called `BCES00008-KEY-` through `cellSaveDataAutoLoad2`. The save does not exist; the game's own callback answers "no data" (-4).
- **Real console (emulator log `run-B\RPCS3.log` line 21770):** the call fails with `CELL_SAVEDATA_ERROR_CBRESULT` (`0x8002B401`).
- **Toolkit v0.20.0:** turned that into `CELL_OK`, a compatibility rule written for another game. The game reads the stored result at `0x14B024`; zero means "a stored key exists", so it sets the flag at `0xB0EC04`, and its per-frame code then posts the network screen whenever the title or Main Menu is on top. The same flag makes the front end skip the intro cards.
- **Fix:** toolkit patch 0019 returns `0x8002B401` (the old answer is kept behind `PS3_SAVEDATA_NODATA_OK=1`).

**Checked by the lead on the integration lane's run 56** (default mode, nothing pressed, pictures `work\port-0150\logs\run-56-t009.png` to `t091.png`): THX logo, "Sony Computer Entertainment presents", "A Santa Monica Studio Production", the Incognito logo, then the title with "Press START button" and "[1.50]", still there at 91 s. The lane's probe read `0x8002B401` at `0x14B028` (it was 0 before) and saw no automatic network start.

Ruled out on the way, each by a run, so nobody repeats them: controller and keyboard input, a scripted press, unregistered firmware calls, movie files (the cards are drawn by the game, not video), the boot path in `argv[0]`, the install marker and its 88 per-file checks, the settings save itself, and system fonts.

**Why this was hard:** the wrong answer was a success. Nothing failed, nothing was logged as an error, and the other team's port has the same rule without ever seeing its effect because it always starts online. See "Wrong answers that look like success" in the port skill.
