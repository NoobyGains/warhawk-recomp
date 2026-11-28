# Scripted pass/fail boot checks for a ps3recomp port

**Job:** replace manual screenshot inspection with a data-driven harness (`check.ps1 -Exe <exe> -Elf <elf> -Vfs <dir> [-Scenario <name>] [-Baseline]`) that runs a time-limited boot, drives menus via `PAD_FILE`, checks process/log/frame/image health, emits one JSON object on stdout, and exits `0`/`1`.

## Method that worked

1. **Data-only scenarios (`scenarios/<name>.json`):** keep duration, env vars, `PAD_FILE` schedule (`{at_seconds, mask, reports}`), ordered milestone regexes, forbidden error regexes, frame thresholds, and screenshot schedules/thresholds in JSON so new screens need no code.
2. **Isolate VFS and child process:** point writable devices (`PS3_HDD0_ROOT`, `PS3_HDD1_ROOT`, `PS3_DEV_FLASH`, working dir) at a private copy; share read-only `bdvd`; never set `PS3_NET_ONLINE`; check commit charge (`<= 120 GB` start, `<= 140 GB` abort); stop only the child PID you started.
3. **Locate the render window by PID with `EnumWindows`:** never rely on `Process.MainWindowHandle`. Filter top-level windows by `GetWindowThreadProcessId == exePid`, non-trivial size (`>= 64x64`), visibility, and `PS3_TITLE` prefix. Capture via `PrintWindow(hwnd, dc, PW_RENDERFULLCONTENT)` and crop to the Win32 client rect (`GetClientRect` + `ClientToScreen`); always `DeleteObject` the `HBITMAP`. Never call `SetForegroundWindow` or send desktop input.
4. **Six independent checks (reported separately in JSON):**
   - *Process lifecycle:* started and still alive right before the time-limit stop.
   - *Log errors:* zero matches for `[CRASH]`, `[FATAL]`, `EXCEPTION_ACCESS_VIOLATION`, `out of memory`, `std::bad_alloc`, `paged heap`.
   - *Ordered milestones:* address-free runtime/FS log regexes matched sequentially (cursor advances past each hit so repeated pad presses require distinct occurrences). Require `PS3_STDIO_UNBUFFERED=1` so stdout/stderr stay ordered.
   - *Frames presented:* poll `GetWindowTextW` every second for `FPS: <f> | draws: <n> | <W>x<H>` (plus max `[D3D12] draw_arrays #<N>` in the log). Require both `mean_fps >= 1.0` and `max_draws >= 1`.
   - *Not blank:* count exact 24-bit RGB and 5-bit/channel quantized (`q5`) unique colors on the client area (`>= 64` exact, `>= 32` q5).
   - *Screen match:* `32x18` BOX-resampled normalized grayscale grid vs `-Baseline` PNG using both `grid_mad <= 0.030` and Pearson `grid_corr >= 0.94` (optional normalized `roi` per scenario).
5. **Prove discrimination offline:** run a self-test matrix over known screenshots (each screen passes only its own scenario; a black-window capture fails all) and synthetic crash/OOM/out-of-order/`draws==0` cases.

## Traps hit

- **`Process.MainWindowHandle` picked a hidden 0x0 window** on a console-subsystem exe launched under hidden `cmd.exe`, giving empty titles and `PrintWindow` failures. Fix: `EnumWindows` filtered by child PID + visible size + title prefix.
- **Full-window captures include Windows chrome (1296x759 for 720p).** A completely black game frame (`run-01.png`) has hundreds of colors in its white titlebar if not client-cropped. Always crop to client area (and auto-crop legacy `1296x759` PNGs in the evaluator).
- **Black-screen hangs still report high FPS.** `run-01.png` showed `FPS: 40.35 | draws: 0` while stuck on an empty dialog. Always gate frame presentation on `draws >= 1`, not FPS alone.
- **`PAD_SCRIPT` auto-repeats; `PAD_FILE` does not** (and skips the `[cellPad] GetData polling begins` log line). Use `[cellPad] Init(` for boot milestones and `[cellPad] PAD_FILE press 0x...` for input milestones.
- **Global rendering changes invalidate full-frame baselines.** Turning on background video (e.g., FFmpeg clouds replacing black) moves `MAD` from `~0.001` to `~0.21`. Re-record with `-Baseline` after visual confirmation, or set an `roi` around static UI.
- **Keep stdout pure JSON.** Send all progress/diagnostics to files so callers can parse stdout directly.

## Good vs bad result

- **Good:** exit `0`, all 6 checks `true`, same-screen `MAD < 0.01` and `r > 0.99`, cross-screen `r < 0.90` (fails cleanly), blank frame `distinct_colors == 1` and `r == 0.0`, zero lingering child processes.
- **Bad:** `draws == 0` despite positive FPS, milestones missing or out of order, non-zero error matches, or a wrong screen passing another scenario's threshold.

## Checked by the lead (2026-11-22)

Source lane: `work/wave2/test-harness/` (Antigravity, Gemini 4 Neon; it finished its deliverables just before its usage allowance ran out). I re-ran its offline self-test (`pwsh -NoProfile -File self_test.ps1`): exit 0, every assertion true, including "a black window with frames counted but nothing drawn is rejected". Its four real runs on the disc build (title, Main Menu, Options, Local Games) are saved as JSON in `results\`, all passing.

## Using it on this project

```powershell
pwsh -NoProfile -File G:\Projects\warhawk-recomp\work\wave2\test-harness\check.ps1 -Exe <exe> -Elf <elf> -Vfs <folder with dev_hdd0, dev_hdd1, dev_flash, cwd> -Scenario title
```

It prints one JSON object and exits 0 for pass, 1 for fail. Scenarios are data files in `scenarios\` (duration, environment, pad presses, expected log lines in order, forbidden log text, frame thresholds, screenshot times and thresholds). `-Baseline` records reference images from a known-good run.

**To do before relying on it for the 01.50 build:**

1. Add `SCREEN_AS_TEX=0` and `PS3_NET_LOOPBACK=1` to each scenario's environment. The current reference images were recorded with the ghost-copy fault present.
2. Record new baselines on the 01.50 exe once its boot is stable. Note that 01.50's menu has a fourth entry (Training) and may show the network screen before the title, so the pad schedules need adjusting.
3. Add scenarios as the port advances: Local Games lobby, level load, first frame of a match.

What it cannot tell: whether a screen is correct in detail. Its picture check is a coarse brightness grid against a reference, so it separates "title screen" from "menu" from "black", not "right colours" from "slightly wrong colours". Compare against the emulator's screenshots by eye for that.


## The 01.50 check (2026-11-22, lane `work\wave4\harness-0150\`, Claude Sonnet)

Checked by the lead: ran `check.ps1 -Scenario menu-default` myself at 17:35 and every row passed (three named screens reached at 6.9 s, 26.1 s and 31.8 s; static-pixel mismatch at most 0.4 percent against a 2 percent limit; silent before the press, button sound 0.05 s after it; no destination outside 127.x). An earlier version failed on my first run because it counted a game stopped 10 ms after the time limit as a failure; that is fixed and the check was re-proved while other lanes were running. The lane showed three clean runs, two deliberately broken runs failing for the right reason, and a 14-case tampering self-test.

Use: `pwsh -NoProfile -File work\wave4\harness-0150\check.ps1 [-Exe <path>] -Scenario <name>`; `-Rebaseline` records new baselines in one command and stores the SHA-256 of the exe with them; a different exe is refused unless `-AllowOtherExe` is given; `refresh.ps1` copies the newest build from the integration lane. Exit codes: 0 pass, 1 fail, 2 set-up problem, 3 no agreed baseline.

Limits: only boot and Main Menu so far; the title scenarios are written but have no baseline because no build stays on the title yet; nobody has listened to the audio; one recording run lost sight of the game window for unknown reasons and passed on retry.

The lane's own entry follows.

# Automatic pass/fail check for a native PS3 recomp build (boot to a menu)

**Job:** one command that boots the port with scripted pad input, takes pictures, captures the audio mix, and says PASS or FAIL (exit code) against baselines, so every patch can be checked in about a minute. Done for Warhawk 01.50 in `work\wave4\harness-0150\` (`check.ps1`, `lib\evaluate.py`, `scenarios\*.json`, README.md there). Earlier disc-build version: `kb\test-harness.md`.

## Method that worked

1. **Own copy of everything:** exe, DLLs, ELF and the whole `dev_hdd0` and disc folder inside the lane; own window title (`PS3_TITLE`), own pad file (`PAD_FILE`), `SCREEN_AS_TEX=0`, never `PS3_NET_ONLINE`. Refuse to start when the same exe path already runs; stop only your own pid.
2. **Input only through the pad file** (`"0x2000 8"` = CIRCLE, 8 reports). Pictures with `PrintWindow(hwnd, dc, 2)` on the window found by `EnumWindows` + process id, cropped to the client rectangle. No keys, mouse or focus.
3. **Sound:** `PS3_MUTE=1 AUDIO_WAV=<file>` (raw float32 stereo 48 kHz). The mixer runs in real time, so align by the END: capture start = (kill time) - (capture length) (here 5.0 s after launch, stable to 0.1 s). Rules: peak below 0.001 until just before the first press, peak at least 0.02 in the 2 s after it. Clean: 0.1945.
4. **Picture with a moving video background:** a *screen baseline* per named screen: 3 runs of many pictures at different seconds; static mask = pixels with std under 6 levels over all pictures, eroded 1 px; mean image of those. A picture shows the screen when under 2 % of the static pixels are off by more than 40 levels. Background (outside the mask) must be bright, detailed and must move between pictures. Thresholds are fractions of the baseline's own minima. Numpy + Pillow only.
4b. **Wait for screens, not seconds:** the scenario is a list of steps; "wait until the window shows screen X (probe every 1.5 s, time limit), then hold and take N pictures; then press a button". The boot timing then may change freely; a timeout names the screen and says whether the video was drawn. Baseline runs use fixed seconds (nothing to match yet). Each baseline stores the exe SHA-256; checking another exe is refused unless told; one command `-Rebaseline` wipes, records 3 runs, then verifies.
5. **Log rules:** forbid the known-fault lines, any IPv4 literal outside 127.x, name lookups and URLs; require the "FFmpeg loaded" and "pad initialised" lines. Run with `PS3_NET_TRACE=1` so network use is logged.
6. **Prove both ways:** three clean passes; run without the FFmpeg DLLs and with `SCREEN_AS_TEX=1` (both fail: the first screen is never reached, background brightness 12 against 94); an offline self-test that tampers with a finished run (14 cases).

## Traps hit

- The cloud video starts at a fixed point of the boot: the same second looks identical in every run, so a mask built from pictures at ONE second per run wrongly treats the background as static. Take 4 to 8 different seconds per set.
- A new exe changes the picture slightly even when nothing is wrong: never silently reuse another exe's baseline (hence the SHA rule); compare with `-AllowOtherExe` when you mean it.
- Boot screens change over time ("Initialising Network..." until about 20 s, error dialog from about 24 s): one picture set per stable screen, not one "dialog" set across the change.
- Another process moves game windows between screens (different DPI): never assert on window position; find the window by pid, and once a recording run found no window at all (dump kept in `run_meta.json`).
- Something resized the game window once (client 1280x649): the picture was stretched and a baseline run was spoiled. Put the client area back with `SetWindowPos` (own window) before each picture and fail on a wrong size.
- `Process.MainWindowHandle` and `python3` from PowerShell can both be wrong (hidden window; Store stub); find the window by pid, give Python a full path.
- Windows PowerShell JSON: regex backslashes in scenario files must be doubled; `ConvertFrom-Json` reports "Bad JSON escape".
- A baseline from a failing or `-ExtraEnv` run would poison the mask: the recorder refuses.

## Good vs bad result

- Good: exit 0, every row PASS, picture mismatch 0.000 %, FPS 32 on the menu, audio onset 0 to 0.15 s after the press, about 65 s per run.
- Bad: `video:*` / `motion:*` fail with `picture:menu` passing = the text is right but the clouds are not drawn (DLLs, decoder, ghost copies). `picture:*` over 10 % = layout or text changed. `audio_sound_after_press` = pad press not seen or mix silent. `log_network` = stop and report.
- Exit 3 = scenario has no agreed baseline (only safety checks applied); never treat it as a pass.


## Driving the game by screen, and a safety-only check (2026-11-22, evening)

Reported by the harness lane; **not yet run by the lead** (the lead ran `check.ps1 -Scenario menu-default`, above).

- `check.ps1 -SafetyOnly -Exe <any exe> [-Vfs <folder>] [-OutDir <dir>]`: a 45-second boot with no input. Passes when the process lives, the log has no fault lines, the video decoder loaded, the pad initialised, and no destination outside 127.x was addressed. For use after every patch.
- `drive.ps1 -Exe <path> -Script <file> [-EnvSpec "A=b;C=d"] [-OutDir <dir>] [-Vfs <folder>] [-Elf <path>] [-Refs <folder>] [-Record <name>]`: a script of steps: `wait-screen <name> <timeout>`, `press <BUTTON or 0xMASK> [reports]` (waits for the game's own "PAD_FILE press" log line), `shot`, `wait`, `wait-log <text>`, `assert-screen`. A failed wait saves the last picture and says which known screens it resembles.
- **Two facts worth knowing for any scripted input on this game:** the menus drop input while they animate (pause about 0.5 s after a screen appears and 0.7 s after a press; without that, two DOWN presses moved the cursor once); and a reference picture recorded from 6 pictures 2 s apart was unreliable on the rotating Main Menu art, while 12 pictures 3 s apart matched exactly.
- UDP port 10029 on 127.0.0.1 is shared by every process that enters the Local Games lobby (`work\team\TEAM-RULES.md`): one lobby run at a time on this PC.


## Look at every run (the owner's rule, 2026-11-22)

A clean log is not evidence that the screen is right. The first native level load had no error line, no rejected code and no unimplemented graphics, and a pure white rectangle where the 3D scene should be; the worker's report did not mention it.

- After every run, open a picture of each new screen and the last picture, and compare with the real game's picture of the same screen (`work\rpcs3-reference-0150\`).
- `python3 -I -B work\team\compare-shots.py <native.png> <reference picture> <out.png> [label]` (lead-written, Pillow only) puts the two side by side and prints the share of pure white and pure black and the mean brightness of each. On the white-scene run it printed 79.4% white against 0.6%.
- The harness tools do it too since 18:31: a contact sheet and side-by-sides after every `check.ps1` or `drive.ps1` run, a table from screen names to reference pictures (`screen-map.json`), and a "LOOK AT THIS" flag when the white or black share differs from the reference's by more than 20 points. Reported by the harness lane; not yet run by the lead.
- What looks odd goes on the fix list, which is kept as the Claude Code task list so the owner sees it above the prompt.
