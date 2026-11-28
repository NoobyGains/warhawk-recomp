# Compare a PS3 recompilation port with upstream

Goal: find small port improvements worth adopting while preserving newer upstream functionality.

1. Pin both checkouts. Use local tracked source and avoid unpacking or duplicating either tree.
2. Check whether the port’s toolkit is a subdirectory, submodule or independent repository. Confirm the roots, commits, tags, history depth, and worktree changes.
3. Compare the port’s toolkit directory against upstream at the chosen target revision. Keep port-specific code and vendor notices available for a second pass.

Commands used in PowerShell, from the analysis lane:

```powershell
$env:TEMP = "$PWD\tmp"
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Force -Path $env:TEMP | Out-Null
$p = 'repos/rfom'
$u = '../../phase0-static/ps3recomp'
foreach ($r in @($p, $u)) {
    git -C $r rev-parse --show-toplevel HEAD
    git -C $r describe --tags --always
    git -C $r rev-parse --is-shallow-repository
    git -C $r diff --stat HEAD
}
rg -n '^### v|VERSION' "$p/ps3recomp/CHANGELOG.md" "$p/ps3recomp/CMakeLists.txt" "$u/CHANGELOG.md" "$u/CMakeLists.txt"
python -B compare_toolkit.py $p $u .
python -B index_switches.py $p $u documented-switches.tsv
python -B classify_toolkit.py
python -B compare_toolkit.py $p $u tmp
python -B index_switches.py $p $u tmp/documented-switches.tsv
python -B verify_evidence.py --rerun tmp
Import-Csv toolkit-files.tsv -Delimiter "`t" |
    Where-Object { $_.path -match '^(libs|runtime)/' -and $_.status -ne 'identical' -and $_.status -ne 'mode_or_eol' }
rg -n 'PS3_THREAD_SLOT_FIX|sys_ppu_thread_join|ppu_host_thread_proc' "$p/ps3recomp/runtime" "$u/runtime"
rg -n 'GCM_GET_AT_LABEL|gcm_get_for_label|0x1D70u|0x1D74u' "$p/ps3recomp/libs/video/cellGcmSys.c" "$u/libs/video/cellGcmSys.c"
git -C $p diff --no-index --ignore-cr-at-eol -- (Resolve-Path "$u/runtime/syscalls/sys_ppu_thread.c").Path (Resolve-Path "$p/ps3recomp/runtime/syscalls/sys_ppu_thread.c").Path
```

Adapt the port prefix and docs list in the analysis scripts for a differently arranged port. Replace `classify_toolkit.py`'s curated rules with evidence from the new pair. `git diff --no-index` exits 1 for differences. Pass explicit paths in PowerShell. Bash brace expansion will not work. `git ls-tree HEAD -- .` enumerates all tracked files. An empty pathspec is rejected.

4. Triangulate origin from changelog, build version, contributor notes, release features present in code and file-set deltas. A shallow tag checkout can establish chronology of content and version skew, but cannot prove the initial fork commit.
5. Review actual entry points and call sites. Start with release-note fixes. Compare by behavior, even when a port switch has zero upstream hits. Check alternative upstream mechanisms and tests.
6. Classify reusable changes, title-bound hooks and areas where upstream is ahead. Split mixed files by behavior and annotate uncertainty rather than resolving direction from line counts. Count line churn with CRLF ignored, binary changes separately, and one-sided files by path.
7. Follow installer → binary validation → generation → hooks → CMake/Ninja → launch. Record exact flags, job pool inputs, cache invalidation and fallback policies. Keep documented timing separate from a benchmark.
8. Inspect both licence files and notices. Keep optional SDKs and separate GPL tools distinct from MIT integration, and do not copy game-derived content.
9. Verify each adopted candidate at the normal entry point with a targeted test. For concurrency compare lifetime, publication and wake ordering. For SPU workloads measure the actual dependency chain before changing worker count.

A good result cites code locations on both sides, distinguishes alternate implementations from absent ones, and ranks actionable changes by when the target needs them. Missing history or absent runtime measurements must remain explicit.

## Checked by the lead (2026-11-22)

Source lane: `work/team/borrow-map/` (Codex, offline). Five cited facts were opened in the two source trees and match: the head-last SPU transfer helper exists only in the port (`ps3recomp/runtime/spu/spu_put_order.h` lines 67 and 97); upstream's thread-join wait is at `runtime/syscalls/sys_ppu_thread.c` near line 718; the port's regeneration script calls the lifter with `--functions`, `--hle-stubs`, `--chunks` and then two post-passes (`tools/rfom_regen.py` lines 25 to 39); the SPU compile flags are at `project/CMakeLists.txt` line 284; the two toolkit version labels read 0.11.0 and 0.20.0. Nothing was built or run, so every "fix" below is a candidate until a Warhawk test shows the problem it solves.

## Result for Warhawk

**Keep upstream ps3recomp v0.20.0 as the base and borrow piece by piece.** The Resistance port's toolkit copy is a v0.17-era snapshot with a lot of local work: 216 files exist only in the port, 337 only upstream, 268 shared files differ. Upstream is ahead in many places, so swapping in the port's copy would lose fixes.

Full report with file and line for every item: `work/team/borrow-map/BORROW-MAP.md`. Its three ranked lists, in short:

| When | Take (all MIT unless noted) |
|---|---|
| First boot | The regeneration and rebuild-only-what-changed scripts (`tools/rfom_regen.py`, `tools/build_doctor.ps1`); the hook tools that re-apply edits to generated code and fail loudly when an anchor moves (`tools/rfom_hooks.py`, `tools/rfom_spu_hooks.py`); the memory-aware job-count logic (`setup.ps1`); crash dumps and watchdog (`project/port_crash.h`). Two runtime candidates only if a test shows the need: file-descriptor lifetime protection, and head-last publication of SPU writes into the GPU command buffer |
| Rendering and gameplay | SDL3 controller stack (`libs/input/pad_sdl3.c`); frame-time and hitch attribution (`project/port_frametime.h`); SPURS wake and scheduling changes, tested one at a time; audio buffering and stretch (SoundTouch is LGPL-2.1); individual Direct3D 12 fixes rebased onto upstream's renderer |
| PC release | Installer and updater with rollback (`tools/installer/`, `tools/update.ps1`); launcher and settings migration (`project/launcher.cpp`); crash report packaging; save backups; DLSS, FSR and XeSS bridges (vendor SDK terms apply) |

Useful build facts from the port: lifted PPU code is compiled with `/clang:-O2 /clang:-march=x86-64-v3 /clang:-ffp-contract=off`, lifted SPU code with `-O2 /arch:AVX2 /GS-`; it budgets about 4 GB of memory per large PPU translation unit when choosing the number of parallel jobs; its documentation quotes a first build of 20 to 60 minutes.

Not reusable: Resistance's job-scheduler policy tuning, its game hooks, scene and HUD classifiers, menus and artwork.
