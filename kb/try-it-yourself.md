# Trying the native build by hand


**Answer:** double-click `work\play\play.cmd`. It runs a private copy of the newest build with its own hard-disk folder, so playing never disturbs the test lanes. (To build it yourself from your own game files, see `docs\LOCAL-WINDOWS-BUILD.md`.)

## Keys and pads

The game window must be in front for the keyboard to work.

| PS3 button | Keyboard | Xbox-type pad |
|---|---|---|
| D-pad | arrows | D-pad |
| Cross / Circle | Z / X | A / B |
| Square / Triangle | A / S | X / Y |
| L1 / R1 | Q / W | LB / RB |
| L2 / R2 | 1 / 2 | left / right trigger |
| START / SELECT | Enter / Tab | Start / Back |
| Sticks | (arrows act as the left stick) | left and right stick |

Player 2 on the keyboard is off by default (`PAD_KEYBOARD_P2=1` turns it on: P START, J cross, K circle, I L H O d-pad). With a real second pad you do not need it.

Menus: Enter at the title for the Main Menu; Training is Up then Z (the highlight starts on Online); Local Games is one Down then Z.

## Two controllers: a five-minute test (needs a build with patch 0090)

Pads must be Xbox-type (wired or wireless). PlayStation pads only work through Steam Input or DS4Windows.

1. **Before the game (1 min):** plug in both pads and run `pwsh -NoProfile -File work\team\lead-20261128\pc-shell\pads\check-pads.ps1 -Live 20`. It says which pad is player 1 and player 2; press buttons and it names them. Starts no game.
2. **Play (3 min):** `play.cmd`; START on pad 1; Local Games, Login, Create Game, Start Game (A to select, B to go back; watch the screen). Spawn with A, A. Then press **START on pad 2**: the picture splits in two; A on pad 2 spawns player 2. Check that only the left half answers pad 1 and only the right half pad 2.
3. **Unplug (1 min):** pull pad 2, see what the right half does; plug it in, press START then A, wait up to two seconds.
4. **Send the lead** the `[cellPad]` lines of `work\play\logs\play-last.log` (they say `XInput slot N is port P (player P+1)` and `unplugged`), and what you saw at each step.

Wrong order or a stray pad: a pad takes the lowest free player number when it appears (so a lone pad is player 1 whichever Windows slot it is on). To fix the order by hand put `PS3_PAD_XINPUT_SLOTS=1,0` (the slot numbers `check-pads.ps1` printed, player 1 first) in a `play.cfg` next to `play.cmd`.

## Where things are written

| What | Where |
|---|---|
| The game's log of the last start | `work\play\logs\play-last.log` |
| Screenshots of a self-test | `work\play\logs\<tag>-tNNN.png` (made by `selftest.ps1`) |
| Test-lane runs | `work\port-0150\logs\run-NN.log` and pictures `run-NN-tNNN.png` |
| Saves and settings | `work\play\vfs\cwd\gamedata\...\BCES00008-AUTO-` |
| Shader cache | `work\play\cache\shader-cache.bin` (safe to delete) |
| Old builds | `work\play\bin.bak-<date>-<id>` |

Pictures are taken of the game's own window (`PrintWindow`), so overlapping windows do not spoil them. They are now the window's true size (see below).

## Window and screens

- The window helper (`work\team\window-watcher.ps1`) moves every game window to the saved place (`window-pos.json`, now on DISPLAY2). Drag a window and leave it for a second and that becomes the new place. It starts with `play.cmd`; to stop it create `work\team\window-watcher.stop`.
- `PS3_WINDOW_DPI=0` keeps the old window size on a screen scaled to 150 percent; without it the window is the sharper DPI-aware one. With patch 0080 (ready, not yet in the build) the picture would be letterboxed (black bars, never stretched) when you resize or maximise the window.
- The old runner screenshots of the 150 percent screen looked as if the picture filled only the top-left two thirds. That was the screenshot tool (it measured the window in a different DPI mode than the game used), not the game; the fixed helper is in `work\port-0150\run.ps1`. Brightness and "share of black" numbers taken from the old PNGs include that black padding.
- Test windows have run on the 60 Hz screen (DISPLAY2) while your main screen is 240 Hz; frame-rate numbers depend on which screen the window is on.

## Traps

- Keep `play.cmd` in CRLF; a `.cmd` with Unix line endings can misbehave.
- The emulator's loading screen ("Precompiling shader interpreter variants", cover art with the logo at the lower right) is not the native build.
- Several lanes run the game at once: check `Get-NetUDPEndpoint -LocalPort 10029` before entering Local Games (two games cannot hold that port), and keep at least 15 GB free on G:.
- Do not edit files under `work\play\bin` while the game runs; use `refresh.ps1`, which refuses while it runs.
