# First lift, build and boot of the real game program

**Answer:** on this PC the whole cycle is fast: lift in about 15 seconds, clean build in under a minute at four jobs, a 100-second scripted run with screenshots. Go straight at the real program; the first blocker here was a one-function fix. Three scripts reproduce everything.

Done 2026-11-22 on the Warhawk disc program (BCES00008, 01.01) with ps3recomp v0.20.0. Lane: `work\first-lift\` (Claude Opus). The lead checked the lift statistics, the exe, the patch, the installed data and the screenshots. Full report: `work\first-lift\REPORT.md`.

## The three scripts (in `work\first-lift\`)

| Script | What it does |
|---|---|
| `lift.ps1` | loader, function finder, lifter (`--functions`, `--hle-stubs`, `--jobs 4`, `--chunks 64`), handler table |
| `build.cmd` | clean configure and build with clang-cl and Ninja at `-j 4` (`build.cmd incr` keeps the build folder). Output: `D:\tmp\warhawk-first-lift-build\WarhawkRecomp.exe` |
| `run.ps1 -N <nn> -Seconds <s> -ShotEvery <s> -EnvSpec "<NAME=value;...>" -PadSchedule "<sec>:<mask> <reports>|..."` | one time-limited run: sets the file-system folders, starts the exe on the ELF, logs to `logs\run-NN.log`, takes window screenshots, presses pad buttons on a schedule, stops only its own process, and records memory and any change under `Game\` |

## What the exe needs at run time

| Variable | Purpose |
|---|---|
| `PS3_VFS_ROOT` | the disc: a **read-only copy** of `Game\BCES00008\PS3_GAME` (so the game cannot write into the original) |
| `PS3_HDD0_ROOT`, `PS3_HDD1_ROOT` | writable hard-disk and cache folders |
| `PS3_DEV_FLASH` | firmware folder (empty here; system fonts are missing as a result) |
| `PS3_LANG=1` | English (US). The host default, language 18, reads past the end of this 2007 game's message tables and gives blank dialogs |
| `PAD_FILE=<file>` | scripted pad input: write `<mask> <reports>` into the file and the exe presses that button mask for that many pad reads. START is `0x0008`, DOWN `0x0040`, CROSS `0x4000` |
| `PS3_TITLE` | window title |

Diagnostics used: `PS3_HLE_TRACE=<n>` (trace the first n firmware calls), `LV2_ERRDBG=1`, `PS3_STDIO_UNBUFFERED=1`, `SPU_DUMP_MISS=<dir>` (dump SPU images the runtime does not recognise), `SPU_INTERP_STATS=<n>`, `PS3_SAMPLE` (sampling profiler).

## Numbers (disc build)

21,125 functions emitted from 20,951 found; 108 MB of C in 64 chunks; lift 15.4 s; clean build 0.6 to 0.7 minutes; exe 99 MB; peak commit about 49 GB against a 46 GB baseline; largest single compiler process 0.2 GB; the running game uses under 1 GB. About 21 frames per second at the menus (not investigated).

## What happened, in order

1. **First run: black window.** The game was showing a fatal "installed game is corrupt" notice (blank, because of the language issue above) and waiting to be closed.
2. **Cause:** the toolkit's `cellGameDataCheckCreate2` always answered "data already exists", so the game skipped its own first-boot install and then could not find `install.txt`.
3. **Fix (patch 0001, `work\first-lift\patches\`):** answer "new data" when the host game-data folder does not exist, and create the folder when the game accepts. The game then runs its own installer (92 files, 788 MB) and asks for a restart.
4. **Second boot:** title screen, then the Main Menu and sub-menus with scripted input.

## Open faults after the first boot

| Fault | What is known |
|---|---|
| Local and online games stop at "Cannot establish a Network connection" | The runtime reports offline unless `PS3_NET_ONLINE` is set (real sockets, traffic leaves the PC). The game waits for "IP obtained"; answering "disconnected" does not help. A loopback-only mode is being written |
| Ghost copies of moving text ("like a mirror") | **Solved: run with `SCREEN_AS_TEX=0`.** The toolkit's Direct3D 12 backend, by default, copies the screen and substitutes that copy for any screen-sized texture the game samples (a reflection feature written for another game; `libs\video\rsx_d3d12_backend.c` near lines 4208 and 5001). Proven on the disc build: `work\first-lift\logs\run-11-t030.png` and `run-11-t050.png` are clean. The lead's first guess (no video, so nothing repaints the screen) was wrong; the web-research lane found the real cause |
| No background video | The build has `PS3RECOMP_FFMPEG_RUNTIME` OFF, so the video decoder gives no pictures. The emulator shows a clouds video behind every menu. Needs FFmpeg headers at build time and matching DLLs beside the exe: `kb\known-fixes.md` |
| No SPU jobs run | All 12 SPURS workloads share one policy module embedded raw in the program; the runtime logs it as not lifted. See `kb\spu-inventory.md` |
| Three unresolved imports reached | one unnamed `cellSysutil` function and two font functions; answered as success, no visible effect yet |

## Traps

- **A black screen is not a hang in the renderer.** Look for a dialog the game opened and a loop polling an exit flag; read the dialog's text from the game's own tables.
- **Language 18 (English UK) breaks old games' message tables.** Set `PS3_LANG=1` first.
- **`PAD_SCRIPT` holds a button for 40 pad reads,** long enough for menus to auto-repeat. Use `PAD_FILE` with short holds for single steps.
- **Trace limits hide things.** A 3-million-call trace was 99% one function (`sys_ppu_thread_get_id`) and covered only about 70 seconds.
- **The game writes small files of its own** on second boot (`warhawkapp.self` and `data00p.psarc`, 11 bytes each, containing the word "placeholder"; `manifest.cfg`). They are normal.
- **A Claude sub-agent may be unable to write its `REPORT.md`.** Ask for the full text and save it after checking.
- **Everything under a lane's `vfs\` is game data.** It never goes into git.
