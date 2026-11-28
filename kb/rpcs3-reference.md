# Using the RPCS3 emulator as the reference

**Answer:** the emulator is the port's measuring stick: its logs and frames show what the game does on a correct system. A reference run only counts when it uses the build the port targets and settings that are known to load the game. A failed run on other settings is "unmeasured", not "the game does not work".

## What is on this PC

- Emulator: `D:\Tools\RPCS3-3bfac607\` (v0.0.43-20644-3bfac607, firmware 4.93 installed). This copy belongs to the Codex window's work; do not change it. A private copy for the 01.50 lane is at `D:\Tools\RPCS3-claude-0150\`.
- Start a game with a fixed settings file and no launcher window:
  `rpcs3.exe --no-gui --config <settings.yml> <game folder>` (seen in the log headers under `work\rpcs3-input-check\`, 2026-11-22).
- Logs and settings from the first reference attempts: `work\rpcs3-input-check\`.

## Warhawk facts (each with source and date read)

| Fact | Source |
|---|---|
| RPCS3 lists every Warhawk release as "Ingame", last tested 2018 to 2022 | `https://rpcs3.net/compatibility?api=v1&g=Warhawk`, 2026-11-22 |
| The wiki recommends no settings other than defaults, lists online play as working on game version **1.50**, and every community patch (60 fps, motion blur off, clouds off, skip intro) targets **01.50** for every region | RPCS3 wiki "Warhawk", archive copy of 2026-02-17 |
| The program hash for BCES00008 01.50 is `PPU-0eb6367a3c104c729305bec4d15ccb85147688bd` | same wiki page |
| With PPU decoder LLVM there are no in-game sound effects; PPU LLVM plus SPU LLVM crashes while loading; SPU ASMJIT loads without sound effects; **PPU "Interpreter (static)" works with full sound and no crash**, at a reported 10 to 20 fps | RPCS3 issue #12786, comment of 2025-12-03 (US disc BCUS98117, training load) |
| Sony's update server still lists update 01.50 for BCES00008 (68,781,760 bytes) | `https://a0.ww.np.dl.playstation.net/tpl/np/BCES00008/BCES00008-ver.xml`, 2026-11-22 |
| Fan servers: Warhawk Revived (DNS 198.100.158.95, no whitelist), PSONE (DNS 185.194.142.4, whitelist) | same wiki page |

## What was actually tested here on 2026-11-22

All runs used the unpatched disc (VERSION 01.01) and PPU decoder LLVM.

| Settings | Result | Evidence |
|---|---|---|
| PPU LLVM + SPU LLVM | Title and menus fine. Loading the Island Outpost map: six SPURS threads end at 0:02:09 with `Unknown command (cmd=PUT, ... size=0xffff)` | `disc-island-outpost-probe.log` lines 76205 to 83564 |
| PPU LLVM + SPU ASMJIT | `nv406e::semaphore_acquire has timed out` at 0:01:41; the run was stopped at 0:02:13 | `disc-island-outpost-asmjit.log` lines 58201, 58322 |
| PPU Interpreter (static) | **never tried** | every `.yml` and log header in that folder says PPU LLVM |
| Update 01.50 | **never tried** | log line 97: `APP_VER=Unknown VERSION=01.01` |

**Correction (2026-11-22, same day): the "placeholder" files are the game's own, not a fault in those runs.** The game-data folder holds two 11-byte files whose content is the word "placeholder": `warhawkapp.self` and `USRDIR\data00p.psarc`. The lead first read these as hand-made stand-ins and wrote that the runs were made on a doctored folder. That was wrong. The game writes both files itself on its second boot: the native build's own game-data folder has the same two files (`work\first-lift\vfs\dev_hdd0\game\BCES00008\`, written at 14:07 by the game), the word "placeholder" is in the game program next to those two file names (`EBOOT.elf` offset `0x6ca198`), and the clean-boot emulator log shows the game opening `data00p.psarc` with create flags. The line `Archive '/data00p.psarc' is invalid.` is the unpatched game finding its own empty patch slot, and is normal on the disc version. Lesson: before blaming a file on a person or a tool, check whether the program under test creates it.

So the reference for a match is **unmeasured**. The title screen and menus are a usable reference today.

## The fair test (not yet run; it needs the screen)

1. Use the private copy `D:\Tools\RPCS3-claude-0150\`, which has the game's own first-boot install plus the real 01.50 update (`kb\target-build.md`). Its 11-byte `warhawkapp.self` is the game's own placeholder and is fine.
2. Use the settings of `work\rpcs3-input-check\reference-match.yml` with only `PPU Decoder` changed to the static interpreter, repeat the same map load, and wait several minutes before judging a stall.
3. Change one thing per run and keep each log.
4. **Never create stand-in files to get past a check.** If the game or emulator refuses something, record the refusal and find the cause; a faked input turns every later result into noise.

The menus are driven by pressing keys in the emulator window (`work\rpcs3-input-check\window-probe.ps1` sends one key and takes one screenshot), so the window has to be in front. Ask David before taking over the screen.

## Traps

- **`wiki.rpcs3.net` and `forums.rpcs3.net` return 403** to automated readers. Use the Wayback Machine: `curl -s "https://archive.org/wayback/available?url=wiki.rpcs3.net/index.php?title=<Game>"`, then fetch the snapshot with `curl -sL --compressed` and `id_` after the timestamp in the URL for the raw page.
- **Sony's update host uses Sony's own certificate authority.** `curl` needs `-k`; a browser-style fetch reports a certificate error.
- **Search the emulator's issue tracker for the game before believing a crash.** `gh api repos/RPCS3/rpcs3/issues/<n>` and its `/comments` are readable without a browser. The crash above was already described there.
- **Logging every channel slows the game and makes huge logs.** Use it for start-up traces, not for timing.

## The fair reference now exists (2026-11-22, 17:15): a match loads on the real 01.50

Lane `work\wave4\rpcs3-match-0150\` (Claude Sonnet), emulator copy `D:\Tools\RPCS3-claude-0150\`, results in `work\rpcs3-reference-0150\match\`. Checked by the lead: the picture `match\run-S5\t0331.jpg` shows the live Island Outpost map with the spawn-select overlay, the match clock and score bar, at 31.67 frames per second in the title bar.

- **Settings that load a match:** PPU decoder "Interpreter (static)" and SPU decoder "Recompiler (ASMJIT)". Network: the loopback configuration (connected, all addresses 127.0.0.1, UPnP off), PSN disconnected. Everything else default.
- **Settings that do not:** the same with the SPU decoder LLVM dies during the load at the collision job's result write-back (`size=0xffff` at local-store `0xFA58`); a cold-cache attempt stalled on a graphics semaphore. So that fault belongs to the emulator's SPU LLVM decoder, not to the game or its data. It is still the place to watch first in the native build, because it shows that job is sensitive to how its arithmetic is translated.
- **The earlier gate result (G5 in the old plan) is therefore answered:** the real game is a usable reference on 01.50, from boot to a loaded match, at about 30 frames per second on this PC.
- **Driving it without the keyboard:** key messages posted to the emulator's game window work (no focus change, no real key presses). The route from the title to a loaded Team Death Match on Island Outpost, with the seconds used in run S5: Return 58, Down 64, X 68, X 76, Right 84, X 88, X 96, C 102, Right 106, Right 110, X 114, C 120, Right 124, X 128. Script: `match\run-match.ps1`.
- **Local Games needs no PSN sign-in** on the real game (`kb\network-loopback.md`).

**Playable match confirmed (17:25).** In the same run the match clock counts down in real time and, after one more X, the player stands as a soldier beside a Warhawk with the weapon and ammunition display, minimap and score bar, at 30 frames per second (`match\run-S5\t0494k.png`, checked by the lead). No crash in 510 s.

**What the level load asks of the firmware:** from Start Game through the load and a minute of play, only three functions the game had not called before: `cellMicSetNotifyEventQueue`, `cellAudioSetPortLevel` (port 1 set to 4.0) and `sceNpManagerGetChatRestrictionFlag` (called every frame, failing with "not initialised" every time, ignored by the game). No new network call: the Local Games socket simply stays open. The SPU side: six SPURS kernel threads, all busy while the level loads.
