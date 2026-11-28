# Finding a main-thread hotspot in a lifted PS3 executable

Start from one well-defined game phase and record the executable, platform, build mode and trace flags for each run. Separate guest frame submissions from host presents. Their rates can diverge.

1. Check upstream, sibling ports and RPCS3 before assigning a cause. Keep results for the exact build and title separate.
2. Open the reported `func_<guest VA>` in the lifted chunks. Search for direct calls, then follow trampoline continuations and, where applicable, OPDs/vtables. Use recovered names as annotations and verify the body and call arguments. Check for back edges, syscall numbers, timer reads and the writer of any polled word.
3. Check the sampler's implementation. A nearest-preceding lifted-entry bucket can include outlined helpers, and a stack fallback can credit stale guest return addresses. Compare the symbol table with the actual host extent using PE unwind records or matching debug symbols. A successful unwind startup probe does not prove the sampler uses those records.
4. Count complete trace records by NID and LR line by line. An LR in a lifted direct call is the return address after the branch. Find the caller, then follow its import stub to the handler. Inspect whether the call is before a lock, inside a retry or after successful acquisition. The argument may be a guest output address instead of a thread identity. A trace-wide call count is neither a per-thread rate nor a measure of blocked time.
5. Trace a guest flip back to the submitting thread and forward through FIFO progress, completion/callback delivery and host present. Identify what releases every wait. For RPCS3, check the log channels and distinguish loader import/export lines from runtime entries before comparing rates.

## Reproduce the evidence

From this lane in PowerShell, using existing Python and the local artifacts:

```powershell
$env:TEMP = (Resolve-Path .\tmp).Path
$env:TMP = $env:TEMP
$env:PYTHONIOENCODING = 'utf-8'
$work = 'G:\Projects\warhawk-recomp\work'
$lift = Join-Path $work 'first-lift'
$build = 'D:\tmp\warhawk-first-lift-build'
python -B .\analyze_run10.py --log "$lift\logs\run-10.log" |
  Set-Content -Encoding utf8 .\tmp\run10-rechecked.txt
python -B .\verify_hotspot_evidence.py --exe "$build\WarhawkRecomp.exe" `
  --map "$build\WarhawkRecomp.map" --native "$lift\logs\run-10.log" `
  --oracle "$work\rpcs3-input-check\disc-island-outpost-probe.log" |
  Set-Content -Encoding utf8 .\tmp\verified-evidence.txt
```

The second script expects the retained first-lift layout. For a different binary, update the target interval from its own function table and map. Derive TOC constants by translating guest VAs through the ELF's file-backed `PT_LOAD` segments and decoding big-endian words. The inherited `verify_all_mechanisms.py` is an example for this disc.

## What counts as confirmation

- Save raw RVAs for the phase under test and map them to the same binary's real ranges. For ps3recomp, `PS3_SAMPLE_RVAS` captures them independently of the printed guest bucket. Preserve the build mode and exact symbols.
- Capture flip requests, wait sites and FIFO timing in a settled menu window. Compare a single pacing change and correlate request and present intervals. Check which trace hooks the selected backend actually emits.
- For an emulator comparison, match the game phase and visible events. Call rates require equivalent instrumentation and an elapsed window. For lock diagnosis capture thread, site, object, acquisition outcome and blocked time.
- Corroborate a proposed fix by showing it shortens the identified wait or busy span and improves frame intervals in the same scene. Avoid comparing a bulk HLE trace run with an untraced run.

## Checked by the lead (2026-11-22)

Source lane: `work/wave2/perf-hotspot/` (started by Gemini, stopped by its usage limit, finished by Codex with the lead's prior-art file). Nothing was built or run in the lane. I checked its strongest lead myself: both game build folders are configured `CMAKE_BUILD_TYPE=Debug` with `/Zi /Ob0 /Od /RTC1` (`D:\tmp\warhawk-first-lift-build\CMakeCache.txt` and `D:\tmp\warhawk-port-0150-build\CMakeCache.txt`).

## Result for Warhawk

- **Every frame rate seen so far (21 on the disc build, 32 on 01.50) is a debug-build number.** No optimisation and run-time checks on; the toolkit template itself warns that this makes every inline helper of the lifted code a real call. First fix: configure `-DCMAKE_BUILD_TYPE=RelWithDebInfo`, as the Resistance PC port does, and measure the same menu before and after. Not yet measured.
- **The profiler's "60% in one game function" cannot be trusted.** That function is one-off render-texture set-up; the sampler credits a whole address bucket to it, and the bucket also holds twenty host helper routines. Capture raw sample addresses (`PS3_SAMPLE_RVAS`) and resolve them against the exe's map before believing a hot spot.
- **The 2.98 million calls to `sys_ppu_thread_get_id` come from the movie player:** one call after each successful lock in its mutex wrapper, about 43,000 a second. That build had video decoding off, so the movie threads may simply be looping with nothing to show; re-measure with decoding on.
- **What the frame waits on:** graphics labels, timers and flip completion, not SPU job results. The missing SPU jobs are a separate fault and not the cause of the menu frame rate.
- **How to separate the game's own pacing from the host's presentation:** run the same menu with and without `D3D12_VSYNC=0`, with frame tracing (`PS3_FTRACE`) and `PERF=1`, and compare the game's flip requests with the host's presents. `PS3RECOMP_GCM_FLIP_PACING=adaptive` is a second arm.
- Prior art used: upstream issue 337 (port authors on where time goes in a SPURS-heavy game): measure PPU busy time, SPU waits and RSX waits separately before changing anything.

## Measured (2026-11-22, integration lane, 01.50 build)

The optimised build did **not** change the menu frame rate: 32.09 frames per second in Debug against 32.20 in RelWithDebInfo (`/O2 /Ob1`), same Main Menu screen, 30 seconds each, read from the window title; picture and sound identical; nothing broke only in the optimised build. So the 01.50 menu is held at about 32 by the game's own pacing (its start-up value of two sixtieths of a second per frame: `kb/frame-pacing.md`), not by processor speed. The lead's expectation that optimisation would raise the menu figure was wrong for this screen.

- The optimised build took 5.45 minutes at `-j 4` (Debug: about 1.5), peak commit 57.6 GB, largest compiler process 0.78 GB. It is now the default (`build.cmd`; `build.cmd debug` for Debug).
- Optimisation should still matter in heavy scenes once a level loads; that is unmeasured.
- The disc build's 21 frames per second at its menus remains unexplained and is not being pursued (the disc build is not the target).
- Going above about 30 needs the one-value pacing change, not more compiler optimisation.
