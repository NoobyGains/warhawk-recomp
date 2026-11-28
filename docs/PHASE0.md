# Phase 0 baseline

**Status on 2026-11-23.** The 01.01 disc build and the 01.50 target both lift, build and boot to menus on Windows. The native 01.50 Main Menu shows its background video, and audio capture confirmed button sounds. The RPCS3 reference reached a two-player 01.50 split-screen match. [Disc native build](../kb/first-lift-build.md) · [01.50 native build](../kb/port-update-build.md) · [RPCS3 reference](../kb/rpcs3-reference.md)

The analyzed executable came from the supplied European disc image. Its `PARAM.SFO` identifies **BCES00008** with disc `VERSION` **01.01** and no `APP_VER` field. RPCS3 exported an 8,403,560-byte big-endian PPC64 ELF. The separate PSN package is **NPEA00017**, with `VERSION` 02.00 and `APP_VER` 01.50. The two DLC packages identify **BCES00008**. The disc executable fingerprint is recorded as a Phase 0 candidate. [Build fingerprints](../re/data/builds.json)

Static tools were run from ps3recomp **v0.20.0**, commit `d81c393ee72db80ef89aa4464b23c466edda44b0`. The local analysis contains the command results and generated reports. [ps3recomp release](https://github.com/sp00nznet/ps3recomp/releases/tag/v0.20.0) · [Static analysis report](../work/phase0-static/report.md)

| Gate | Result | Evidence |
|---|---|---|
| G1 | Amber | The loader accepted the ELF and found 20,233 function descriptors. The candidate is the unpatched disc and its SFO omits `APP_VER`. |
| G2 | 79% registered on 01.50, below the original 80% floor | Across all four registration sources, 223 of 282 imports are registered by default. Of these, 153 have real behavior and 70 return stand-in answers. The other 59 are unregistered by default. The morning 01.01 scan found 184 of 246 pairs (74.8%) in the generated table alone, including 12/24 `sysPrxForUser`, 22/24 `cellGcmSys`, and 13/13 `cellSpurs`. That scan measured one registration source and cannot establish total disc coverage. The generated table alone covers 69.9% on 01.50. [01.50 coverage audit](../kb/import-coverage.md) · [Morning per-library breakdown](../work/phase0-coverage.md) |
| G3 | Pending | The ELF imports `cellSpurs`, `cellAdec`, and video decoder functions under `libvdec`. A reference run is needed to tell which decoders core play uses. |
| G4 | Scan complete | The extractor found zero embedded SPU ELFs and returned its no-image result. The clean RPCS3 boot created a `CellSpursKernelGroup` with six SPU slots. Match workloads remain unmeasured. |
| G5 | Green on the 01.50 reference | With the static PPU interpreter, ASMJIT SPU and loopback networking, run S5 reached Island Outpost spawn selection. Run S9 shows two spawned players with separate HUDs at about 22 fps. The earlier 01.01 trials with the LLVM PPU decoder ended during loading. [RPCS3 reference and disc trials](../kb/rpcs3-reference.md) · [Split-screen run](../kb/split-screen.md) |
| G6 | Green | 20,951 functions estimated across a 6,577,048-byte executable segment. |
| G7 | Recorded | No `sceNpMatching2` import. The binary contains Medius strings. The printable-string scan found no `10029`. |
| G8 | Recorded | FIOS strings are present. The scan found no `JOBCRT` string and found one generic lowercase `edge` phrase. |

The game itself writes both 11-byte placeholder files on the unpatched disc build. The archive warning records the game finding its own empty patch slot. [Placeholder evidence](../kb/rpcs3-reference.md)

## 01.50 target measurements

| Check | Result | Evidence |
|---|---|---|
| Static program | 8,640,304-byte ELF, 22,652 functions estimated, 1,967,826 instructions, and 282 imports across 20 libraries. | [Target build comparison](../kb/target-build.md) |
| Native lift and build | Final lift took 20.7 seconds and emitted 22,857 functions. The Debug build completed 238 steps in 0.86 minutes. | [01.50 build notes](../kb/port-update-build.md) · [Lane measurements](../work/port-0150/REPORT.md#step-1-the-same-result-on-0150) |
| Native menu | The background video played without ghost copies. Audio capture showed bursts at button presses and silence between them. Menu music was absent. Local Games remained blocked at sign-in in the stage-one run. | [01.50 boot, video and sound](../kb/port-update-build.md) · [Lane report](../work/port-0150/REPORT.md) |
| Native Training | Later builds reached Local Games in loopback mode and spawned in Ground Combat training. The saved build through patch 0060 shows terrain, sky and HUD. Intermittent flashes remain open. | [Local Games and Training](../kb/path-to-level.md) · [Renderer fixes](../kb/picture-faults-2026-11-22.md) |
