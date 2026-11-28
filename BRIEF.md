# Warhawk recomp: planning brief

Written 2026-11-22 by the main Claude session for the planning agent. Facts below come from the sources listed; anything marked UNVERIFIED must be checked before the plan relies on it.

## Goal

Start a fan project that turns **Warhawk (PS3, 2007, Incognito Entertainment / Sony)** into a native Windows x64 program by **static recompilation**, built on the open-source **ps3recomp** toolkit, in the same style as the existing ps3recomp ports ("bring your own game": the repo ships no game code, assets, keys or firmware).

The owner (David) is an agentic engineer: the work will be done mostly by AI coding agents that he directs, the way Project Helghast / Project Pyrrhus (Killzone 3 / Killzone 2) were made by one person with AI agents.

## What we know about the toolkit (read 2026-11-22)

- ps3recomp: https://github.com/sp00nznet/ps3recomp (MIT, ~729 stars, created 2026-03-11, active daily). README: PPU + SPU lifters, HLE system libraries (most modules complete; still Partial: cellVdec, cellAdec, cellDmux, cellAtrac, cellAdecAtrac3p, cellSpurs), D3D12 renderer on Windows, Metal on macOS, Vulkan opt-in on Linux. Its platform table says "runs a recompiled game, in this tree: Windows yes".
- Pipeline (docs/GETTING_STARTED.md): decrypted ELF -> `tools/ppu_loader.py` -> `tools/ppu_lifter.py --functions ... --hle-stubs ...` -> `tools/gen_hle_nids.py --all` -> CMake/Ninja build with **clang-cl** on Windows (`cl` cannot build lifted output) and `/bigobj`. SPU: `tools/extract_spu_images.py`, `tools/build_spu_workloads.py`, `tools/lift_jobmods.py`; unlifted SPU code falls back to an SPU interpreter. Starter template: `templates/project/`.
- **Conflict to resolve in favour of the README and the live ports:** docs/GAME_PORTING_GUIDE.md Phase 9 still says "D3D12/Vulkan backend not done yet", but the README and the ports (Killzone 2/3, GT5, Demon's Souls) run on D3D12. Treat that guide section as stale.
- Docs the plan should read (via `gh api repos/sp00nznet/ps3recomp/contents/<path> -H "Accept: application/vnd.github.raw"`): `docs/GAME_PORTING_GUIDE.md` (whole file; only the first ~16 KB was read so far), `docs/PROTO_BUILDS.md`, `docs/ONLINE.md`, `docs/SPU_FALLBACK.md`, `docs/MODULE_STATUS.md`, `docs/RSX_GRAPHICS.md`, `docs/REGRESSION_GATE.md`, `templates/project/CMakeLists.txt`.
- Online support: README lists sys_net, sceNp*, sceNpMatching2 + Score "over psnr" (https://github.com/sp00nznet/psnr, docs/ONLINE.md). **No port seen so far shows working multiplayer**; do not assume "Network: Complete" covers Warhawk's own protocol.

## Ports to learn from (gh search 2026-11-22)

| Port | Game | State (from README) |
|---|---|---|
| undecuple/project-pyrrhus | Killzone 2 | v0.1.13 pre-release, partly playable, first level, 23-33 fps, D3D12; "developed by one person with AI coding agents" (docs/AI.md); reuses Helghast's patches in `port/patches/` |
| undecuple/project-helghast | Killzone 3 | created 2026-10-28, partly playable, all nine chapters load; docs/AI.md describes the AI-agent workflow |
| timboat/demons-souls-recomp | Demon's Souls | created 2026-10-31, README says the whole game is playable, several contributors |
| MormonFTP-hub/gt5-recomp | Gran Turismo 5 | created 2026-11-09, "Playable" 45-58 fps |
| bhuiyah/infamous2-recomp | inFamous 2 | native Windows port with launcher (the researcher missed this repo; gh found it) |
| others | God of War Ascension (several), Drakengard 3, Haze, Twisted Metal, flOw, DBZ Budokai HD, PS All-Stars, Simpsons Arcade | various WIP |

"1-3 weeks to partly playable" is only an **inference from repo creation dates**, and those later ports reuse Helghast's runtime patches. It is not a stated timeline. The porting guide's own estimate for a full retail title is "months".

## What we know about Warhawk (researcher, 2026-11-22)

- Modes: **1-4 player offline split-screen; no bots; no single-player campaign** (cancelled). Online matches up to 32 players. https://en.wikipedia.org/wiki/Warhawk_(2007_video_game)
- Sony shut the official servers on 31 Jan 2019. Fans revived online via PSONE (closed beta reported by Kotaku, 1 Oct 2020: https://kotaku.com/fans-get-warhawks-multiplayer-back-online-1845247610) and XLink Kai. 2025-26 activity of PSONE / RPCN for Warhawk: UNVERIFIED. A community RPCS3 sheet says online works with DNS 185.194.142.4 (undated).
- Title IDs (RPCS3 compatibility list, https://rpcs3.net/compatibility?api=v1&g=warhawk): **BCUS98117** (US disc), **BCES00008** (EU disc), **BCAS20015** (Asia disc), **NPUA80077** (PSN), demo NPUA70023, public beta NPUA80093.
- Patches 1.1 to 1.5; 1.5 (27 Aug 2008) added trophies; later patch numbers UNVERIFIED. Expansions: Operation: Omega Dawn (Dec 2007), Broken Mirror (Apr 2008), Fallen Star (Aug 2008).
- RPCS3 status: only **"Ingame"** for all regions (entries last updated 2018-2022). The porting guide's first selection rule is "works well in RPCS3", so this is a named risk.
- Developers cited procedural water and volumetric clouds; **how much runs on SPUs is UNVERIFIED** (no GDC talk found).
- Existing Warhawk reverse-engineering (data, not code): https://github.com/JMcKiern/warhawk-reversing (file formats), https://github.com/dylan-buck/warhawk-toolkit, https://github.com/dylan-buck/warhawk-map-layouts, https://github.com/warhawkreborn/rtt_tool (textures). **Fan dedicated LAN server: https://github.com/MajorTomSec/WaREhawkPS3** (GPL-3, empty README: read its source to learn the protocol it implements).
- No Warhawk recomp or decompilation found on GitHub (searched "warhawk", "warhawk recomp", "warhawk ps3"). Reddit and recomp news sites not yet checked.

## Legal posture (researcher)

- Ports follow "bring your own game": MIT code, no keys, firmware, assets or game-derived output in the repo; the user's own dump is processed on their PC.
- No Sony takedown of a ps3recomp port found. In Nov 2026 several Nintendo-related recomp repos vanished from GitHub/GitLab (cause unknown), and SNK reportedly sent a DMCA notice against a Metal Slug recomp: https://cdromance.com/news/power-moon-recomp-and-other-fan-pc-ports-vanish-from-gitlab-and-github-cause-unknown
- David is in the UK; UK-specific position UNVERIFIED (not legal advice).
- **Decryption:** the only route the plan may describe is "RPCS3's decrypted ELF made from David's own copy" (RPCS3 writes it when it loads the game). Nothing about sourcing keys or downloading game files.

## David's machine (checked 2026-11-22)

- Windows 11 Pro, Ryzen 9 9950X3D (16 cores), 96 GB RAM, RTX 5090. Commit limit ~170 GB; keep builds under ~120 GB total commit (see memory rule: cap parallel compile jobs).
- Installed: CMake (C:\Program Files\CMake), Ninja (winget), Git, Python 3.13, VS 2022 Build Tools at `D:\AItools\toolchains\VSBuildTools` (MSVC + bundled CMake/Ninja). **clang-cl: missing (checked 2026-11-22).** `VSBuildTools\VC\Tools\Llvm` holds only clang-format and clang-tidy, there is no `C:\Program Files\LLVM`, and nothing is on PATH. The plan must include installing the VS "C++ Clang Compiler for Windows" component (or LLVM) as step one of the toolchain work.
- **David owns the EU disc, BCES00008** (told us 2026-11-22). That is the primary target build. Whether RPCS3 is installed and whether the disc is dumped yet is unknown: a quick folder search found nothing at shallow depth, which is not conclusive.
- Project folder: `G:\Projects\warhawk-recomp` (this folder). Game files and every generated/lifted file must stay out of git.
