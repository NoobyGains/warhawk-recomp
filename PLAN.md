# Warhawk recomp: project plan

The [native Windows roadmap](docs/NATIVE-PORT-ROADMAP.md) records the current build evidence and release gates after the 23 November review. Use it for the order of work. This document retains the original milestones and research.

Written 2026-11-22. Target: Warhawk (PS3, 2007) as a native Windows x64 program by static recompilation on ps3recomp, built from David's own EU disc **BCES00008**.

Every external fact has a source URL. Anything not confirmed is marked **UNVERIFIED**. Inferences are labelled as inferences.

---

## 1. Decision summary

| Question | Answer |
|---|---|
| Go or no-go? | **Go for Phase 0 only.** The project go/no-go is decided at the Phase 0 gate (section 5) from numbers measured on David's own ELF. Nothing found so far kills the project, and nothing proves it is feasible. |
| Target build | **BCES00008 plus update 01.50**, which Sony's own update listing shows as the latest patch for that disc. Pinned by SHA-256 of the decrypted ELF. Fall back to the disc's 1.00 executable only if David has no update. |
| What "playable" means | Six rungs (section 6). The first real goal is rung 3: a 2-player offline split-screen match on one map. |
| Network | Warhawk's LAN mode is its **own UDP protocol on port 10029** with broadcast discovery. The game hosts matches itself, so LAN play probably needs no server (inference). ps3recomp's psnr server covers sceNpMatching2 rooms and is probably irrelevant. Internet play through a fan server is the last rung and may never be reached. |
| Biggest risks | (1) No good reference: RPCS3 is only "Ingame". (2) Unknown SPU and SPURS load. (3) Renderer gaps for sky, clouds and water. |
| Honest estimate | Phase 0: 1 to 2 days once the files exist. Rung 3: about 2 to 4 months of daily agent work, with wide error bars (section 12). |
| Does a Warhawk recomp already exist? | None found on GitHub (searched 2026-11-22: `warhawk`, `warhawk recomp`, and the 60 newest `ps3recomp` repos). Two web searches found none. Reddit itself could not be searched (the search tool refuses reddit.com), so that part stays **UNVERIFIED**. |

## 2. What David must do himself

Agents cannot do these. Everything else in this plan is agent work.

1. **Confirm the copy.** Find the Warhawk EU disc, **BCES00008**. Note whether update 01.50 and any expansion are installed on your PS3 or in an RPCS3 install.
2. **Install RPCS3** on G: or D: (not C:). Its own quickstart covers setup: https://rpcs3.net/quickstart
3. **Make your own dump** of the BCES00008 disc as a folder that contains `PS3_GAME`. Put it at `G:\Projects\warhawk-recomp\Game\BCES00008\`. If you have the update installed, put that folder (the one holding its own `PARAM.SFO` and `USRDIR`) at `G:\Projects\warhawk-recomp\Game\update\`.
4. **Get the decrypted ELF from RPCS3, from your own copy.** ps3recomp describes the route as: "Dump it with RPCS3 (it writes the decrypted ELF to its cache when it loads a game)" (https://github.com/sp00nznet/ps3recomp/blob/master/docs/GETTING_STARTED.md). Copy the result to `G:\Projects\warhawk-recomp\work\bin\EBOOT.elf`. It must come from the executable that actually boots (the update's, if an update is installed).
5. **Do one logged reference run in RPCS3.** Set the log level to All, boot, go through the menus, start a 2-player split-screen match on one map, play two minutes, quit. Keep `RPCS3.log`. This is the pre-analysis the porting guide asks for (https://github.com/sp00nznet/ps3recomp/blob/master/docs/GAME_PORTING_GUIDE.md, "Pre-Analysis with RPCS3").
6. **Write down what RPCS3 gets wrong** in that run (missing sky, broken water, crashes, frame rate). Two or three screenshots are enough.
7. **Approve one install:** the Visual Studio "C++ Clang tools for Windows" component into the existing Build Tools on D: (section 10).
8. **Decide repo visibility** (private until rung 3 was the recommendation, see the legal risk). Decided 28 Nov 2026: the owner published the repository on GitHub, without game material.

## 3. Evidence base

Read on 2026-11-22 through `gh api` unless stated.

| Fact | Source |
|---|---|
| ps3recomp is MIT, 729 stars, v0.20.0 released 2026-11-21 (WP-B pins the submodule by that tag and records the commit it resolves to) | https://github.com/sp00nznet/ps3recomp |
| Pipeline: `ppu_loader.py` → `ppu_lifter.py --functions --hle-stubs` → `gen_hle_nids.py --all` → CMake/Ninja with clang-cl and `/bigobj` | https://github.com/sp00nznet/ps3recomp/blob/master/docs/GETTING_STARTED.md |
| 91 modules Complete, 6 Partial (cellVdec, cellAdec, cellDmux, cellAtrac, cellAdecAtrac3p, cellSpurs). The D3D12 backend "renders real titles" | https://github.com/sp00nznet/ps3recomp/blob/master/docs/MODULE_STATUS.md |
| The porting guide's Phase 9 still says the D3D12 backend is not done. That section is stale; MODULE_STATUS and the live ports contradict it | same guide, Phase 9 |
| Project Helghast (Killzone 3): about 59,000 PPU functions, 22 SPU programs, 75 SPURS job modules, **359 numbered runtime patches** in `port/patches/` | https://github.com/undecuple/project-helghast/blob/main/docs/HOW-IT-WORKS.md |
| Project Pyrrhus (Killzone 2): 297 patches, 23 to 33 fps in level one, "about 18 minutes to build with four jobs" | https://github.com/undecuple/project-pyrrhus |
| Demon's Souls port: whole game playable; about 94,000 PPU functions and 12 SPU programs; compile step 10 to 30 minutes on a 16-core PC | https://github.com/timboat/demons-souls-recomp |
| Twisted Metal (2012, Eat Sleep Play): 439 imports, 11 SPU ELFs, 15 job binaries. After about five weeks (repo created 2026-08-28, last push 2026-10-03) the match runs and the HUD draws but **the 3D world does not** | https://github.com/sp00nznet/twistedmetal |
| Resistance: Fall of Man (2006, Sony first party, same SDK era as Warhawk) is playable on ps3recomp on macOS | https://github.com/erikomis/resistance-recomp |
| RPCS3 lists all four Warhawk retail IDs as "Ingame" (BCES00008 last updated 2018-04-22, NPUA80077 2021-06-15), the demo NPUA70023 as "Ingame" (2022-12-04) and the public beta NPUA80093 as "Intro" | https://rpcs3.net/compatibility?api=v1&g=warhawk |
| Warhawk: 1 to 4 players offline split-screen, no bots; five launch maps, eight with expansions; modes Deathmatch, Team Deathmatch, Zones, CTF, plus Hero and Collection from 1.4; patches 1.1 to 1.5 (1.5 on 27 Aug 2008); demo released 9 Oct 2008; servers shut 31 Jan 2019; engine had procedural water and volumetric clouds | https://en.wikipedia.org/wiki/Warhawk_(2007_video_game) |
| Warhawk game data sits in a `.psarc` archive (textures `.rtt`, models `.ngp`, compiled shaders `.fbin`/`.vbin`, tweak files `.twk`) | https://github.com/JMcKiern/warhawk-reversing |

## 4. Which build to target

**Primary target: BCES00008, David's own EU disc.**

Decision rule, to be checked in Phase 0:

1. Read `PARAM.SFO` of the disc and of the installed update. The target is **`APP_VER` 01.50**, the final update (see below). If David's install shows a lower version, that is not the target; if he has no update at all, the target is the disc's 1.00 until he has one.
2. The ELF must be the decrypted form of the executable that boots at that version. Helghast refuses the disc's 1.00 EBOOT when an update is the target (https://github.com/undecuple/project-helghast/blob/main/docs/GETTING-FILES.md); we copy that check.
3. Record the ELF's size and SHA-256 in `re/data/builds.json`. All later work is pinned to that hash, because lifted SPU images are registered by a fingerprint of their bytes and "a table generated from a different release of the game never matches" (porting guide, Phase 11).
4. Other regions (BCUS98117, BCAS20015) and the PSN releases (NPUA80077 in the US, NPEA00017 in Europe) are accepted later as "untested" only if their ELF hash matches or an owner reports results. They are not a goal.

EU-specific facts found:

- **The final update is 01.50, confirmed from Sony's public update listing** (read 2026-11-22), which lists one package, version 01.50, 68,781,760 bytes, minimum system software 2.40. The listings for BCUS98117 and BCAS20015 show the same version and the same size (different hashes), so the three disc regions were patched in step. The brief's "final patch 1.5" is therefore right for the disc.
- **The EU PSN release is NPEA00017.** Sony's listing for that id (`.../tpl/np/NPEA00017/NPEA00017-ver.xml`) names the title "Warhawk" and also stops at 01.50 (68,782,384 bytes, the same size as the US PSN release NPUA80077). NPEA00017 is not in RPCS3's compatibility list. A "2.00" version for the PSN release was suggested to us; the update listing does not show one. That claim is **UNVERIFIED** and does not affect the disc target.
- 1.5 (called 1.50) went live in Europe on 27 Aug 2008 with trophies and custom music; Engadget reported a 66 MB download, which matches the listing (https://www.engadget.com/2008-08-27-warhawk-1-50-patch-out-now-in-europe.html).
- The EU disc was bundled with a Jabra BT135 headset (Wikipedia, above). A search summary of Sony's 2007 Warhawk FAQ (https://blog.playstation.com/2007/08/14/warhawk-faq/) says disc and download are identical in gameplay; the page itself was not read, so treat that as **UNVERIFIED**.
- **UNVERIFIED:** the EU disc's language list. A store listing for the 2011 "Warhawk Complete" re-release shows twelve text languages, but that is a different release. The `.loc` files in his dump settle it.
- **UNVERIFIED:** whether the three expansions are on the disc, in the update, or only in PSN purchases tied to an account. "All maps" in rung 4 means the maps David's copy contains.

**Beta, demo and PSN builds: analysis only, and only if David already owns them.** ps3recomp's PROTO_BUILDS.md shows why a debug fSELF with symbols is valuable, but also reports that the retail demos it sampled (FIFA, Killzone 2, GT5, Demon's Souls) "are genuinely encrypted" (https://github.com/sp00nznet/ps3recomp/blob/master/docs/PROTO_BUILDS.md). The Warhawk beta and demo were PSN packages, so they are most likely retail-signed too (inference). The check is one command on his own file: `python tools\unfself.py EBOOT.BIN --info`. If it reports key revision 0x8000, that build becomes the ground truth for function boundaries, NID names and SPU image names, and its fingerprints are carried to the retail ELF with `spu_ident.py --update-db` / `--db`. If it does not, drop the idea. Nothing from such a build ever ships.

## 5. Phase 0: the go/no-go gate

Phase 0 is pure analysis in Python. It needs no compiler, so it runs in parallel with the clang-cl install. All commands were checked against the tool sources' `argparse` definitions on 2026-11-22.

Setup (once): `git submodule add https://github.com/sp00nznet/ps3recomp third_party/ps3recomp`, pinned to tag v0.20.0, then a Python venv with `pip install -r third_party\ps3recomp\requirements.txt`.

```powershell
$P = "G:\Projects\warhawk-recomp"
$T = "$P\third_party\ps3recomp\tools"
$E = "$P\work\bin\EBOOT.elf"                      # David's decrypted BCES00008 ELF
$A = "$P\work\analysis"; New-Item -ItemType Directory -Force $A | Out-Null

# 0. Identify the build (our own script: no ps3recomp tool reads PARAM.SFO)
python $P\tools\disc_info.py "$P\Game\BCES00008" "$P\Game\update"    # TITLE_ID, APP_VER, VERSION, sizes, SHA-256

# 1. Is the disc executable a debug fSELF? (expected: no, retail)
python $T\unfself.py "$P\Game\BCES00008\PS3_GAME\USRDIR\EBOOT.BIN" --info

# 2. Quick tractability read: exec size, SPU and online markers
python $T\triage_elf.py $E

# 3. Functions, imports, segments, entry and TOC (writes EBOOT.functions.json, .imports.json, .image.json, .loader.json)
python $T\ppu_loader.py $E -o $A
python $T\find_functions.py $E --seed-json $A\EBOOT.functions.json --output $A\functions_full.json

# 4. Imports with names
python $T\gen_imports.py $E -o $A\imports_named.json

# 5. The handler table this ps3recomp pin provides
python $T\gen_hle_nids.py --all --out $A\ppu_hle_nids.cpp

# 6. Coverage: imported NIDs that have a registered handler (our own script)
python $P\tools\phase0_coverage.py $A\EBOOT.imports.json $A\ppu_hle_nids.cpp `
    --module-status $P\third_party\ps3recomp\docs\MODULE_STATUS.md --out $A\coverage.md

# 7. Embedded SPU programs
python $T\extract_spu_images.py $E --output $P\work\spu\images
python $T\spu_ident.py $E --json | Out-File -Encoding utf8 $A\spu_ident.json

# 8. Game-side modules
Get-ChildItem "$P\Game" -Recurse -Include *.sprx,*.prx,*.self | Select-Object FullName, Length
```

Notes on the traps:

- The porting guide's `prx_analyzer.py game/EBOOT.ELF --stubs` does not work on a main executable: "An ET_EXEC EBOOT has no dynamic section, so prx_analyzer finds nothing" (docstring of `tools/gen_imports.py`). Use steps 3 and 4. `prx_analyzer.py <files> --stubs` is for decrypted `.sprx` modules only.
- `gen_imports.py` prints a "named %" figure. That is NID-to-name resolution, not HLE coverage. The 95% bar is measured by step 6: imported NIDs present in a `ps3_hle_register(...)` line of the generated table.
- SPURS job modules are not separate ELFs, so step 7 does not count them. Phase 0 reports the embedded SPU ELF count plus what `RPCS3.log` shows (SPU thread groups, SPURS use). The real job-module count comes later from `SPU_DUMP_MISS` on a running build.
- Whether RPCS3 also yields decrypted `.sprx` files is **UNVERIFIED**. If the game has game-side modules and no decrypted copy is available from David's own install, that becomes an open item, not a blocker for the gate.

**Gate table.** Results go into `docs/PHASE0.md` with the commands' raw output.

| # | Measure | Green | Amber | Red |
|---|---|---|---|---|
| G1 | ELF loads; OPD found; build identified as BCES00008 with a known `APP_VER` | yes | wrong version, redo dump | not a PPC64 ELF |
| G2 | HLE handler coverage of imported NIDs (step 6) | 95% or more | 80 to 95%, gaps mostly in online libraries | under 80%, or large gaps in sysPrxForUser, cellGcmSys or cellSpurs |
| G3 | Imports from the six Partial modules | none, or cellSpurs only | cellSpurs plus one decoder | movies or audio depend on cellAdec/cellDmux/cellAtrac for core play |
| G4 | Embedded SPU ELFs | 25 or fewer, all extract cleanly | more than 25 | images fail validation |
| G5 | RPCS3 reference run on David's PC | reaches a split-screen match | match starts with heavy defects | cannot reach a match |
| G6 | Function count and exec size | under 100,000 functions | 100,000 to 150,000 | more (build time and memory only) |
| G7 | Network shape: does it import sceNpMatching2? `medius` or `10029` in strings? | recorded | n/a | n/a (information for section 7) |
| G8 | Engine kinship: strings shared with Twisted Metal's notes (FIOS, "JOBCRT", Edge) | recorded | n/a | n/a (information) |

**Rule:** go if G1 and G5 are not red and at most one of G2, G3, G4 is red. Two reds, or a red G5, means stop and write up the findings. For scale: Twisted Metal measured 53% handler coverage at its start and still reached a running match (https://github.com/sp00nznet/twistedmetal/blob/main/docs/analysis.md), so an amber G2 is survivable.

## 6. Definition of "playable"

Warhawk has no campaign and no bots, so the ladder is built around split-screen. Every check is run on the pinned build with a scripted pad where possible.

| Rung | Name | Pass check |
|---|---|---|
| 1 | Boots to title | From a cold start the title screen is on screen within 120 s, with at least 1,000 distinct colours in the frame (the regression gate judges frames by colour count, not brightness: https://github.com/sp00nznet/ps3recomp/blob/master/docs/REGRESSION_GATE.md). 5 of 5 runs. |
| 2 | Menus with sound | A scripted pad walks title → main menu → local game setup → options and back. Menu music and UI sounds are audible in a WAV capture (non-silent, no constant crackle). No `UNIMPLEMENTED` import on that path. 5 of 5 runs. |
| 3 | One split-screen match | Two controllers, one launch map, Deathmatch. Both views draw terrain, sky, vehicles and HUD. One player can spawn, drive a vehicle, fly a Warhawk, kill the other, and the match ends on score or time with the results screen. 10 minutes without a crash, 3 of 3 runs, 25 fps or more average. |
| 4 | All maps and modes | Every map and layout in David's copy loads into a match, in each mode the game offers offline. 3 and 4 player split-screen work. Settings and stats save and reload. Each combination runs 5 minutes from a script; a table of results is kept in `docs/STATUS.md`. |
| 5 | LAN match | Two machines on one network. One hosts a local game, the other finds it in the game's own LAN browser and joins. Ten minutes, both players see each other move and take damage. The same check against RPCS3 or a real PS3 as host is the interoperability test. Each machine uses its owner's own copy. |
| 6 | Online via a fan server | The recompiled client signs in to a fan-run server with that server operators' agreement, lists games, joins one, and plays ten minutes. Only attempted after rung 5. |

Rungs 1 to 4 are the project. Rung 5 is a stretch goal with a clear plan. Rung 6 is research.

## 7. Network

**What Warhawk speaks (from source, read for behaviour only).** `MajorTomSec/WaREhawkPS3` is a GPL-3 Python experiment from March 2019 with an empty README (https://github.com/MajorTomSec/WaREhawkPS3). Its `auto_server2.py`, `client.py` and the captured packets in `exchange/` show:

- Plain **UDP on port 10029**, with LAN discovery sent to the broadcast address.
- Framing: a two-byte preamble `C3 81` or `C4 81`, then a little-endian length. Under `C3 81`, a type byte: `0x19` is "discover", `0x1A` is "game info".
- The game-info reply carries the server IP, port, a server id, server name, map id (`multi02`), mode (`tdm1`; 0 DM, 1 TDM, 2 CTF, 3 Zones), player limits, score and time limits.
- A `C4 81` exchange between machine ids that the author calls auth confirm, and short packets that are answered but not understood.

It implements discovery and the first handshake only. It is three days of work and never hosted a playable match. Because it is GPL-3, agents may read it to understand behaviour and must not copy or translate its code into our MIT repo.

**What follows for the port.**

- The protocol is the game's own, so the recompiled game code already contains both ends of it. Sony ran PS3 consoles as dedicated servers (Wikipedia, above), and the fan connector's README describes the PS3's "local games mode" and "hosting local servers" (https://github.com/warhawkreborn/connector_cli). So **LAN play should need no external server**: one instance hosts, the other finds it. This is an inference until tested.
- The port's job for rung 5 is sockets, not protocol: `sys_net` must pass real UDP, broadcast included. ps3recomp maps `SO_BROADCAST` to the host socket (`libs/network/sysNet.c`) and only opens real sockets when `PS3_NET_ONLINE=1` is set; `PS3_NET_TRACE=1` logs every packet (https://github.com/sp00nznet/ps3recomp/blob/master/docs/ONLINE.md).
- **ps3recomp's "Network: Complete" row does not cover this.** Its verified online case is Simpsons Arcade matchmaking through sceNpMatching2 rooms on a psnr server (ONLINE.md). psnr "hands out rooms and each peer's address" (https://github.com/sp00nznet/psnr). Warhawk's LAN path does not use rooms. If Phase 0 shows no sceNpMatching2 import, psnr is irrelevant to this game. Helghast, the most advanced port, reports that its game client "signs in to a local test server and reaches the MULTIPLAYER menu; joining a game is not built" (https://github.com/undecuple/project-helghast/blob/main/docs/STATUS.md). Treat multiplayer as unproven for any large title.
- Known obstacle: the port is fixed at 10029, so two instances on one PC collide. `PS3_NET_P2P_PORT` only moves P2P sockets. Testing needs two machines, or one instance against RPCS3, or a small port-remap patch for test use.

**Internet play.** Fans first tunnelled LAN discovery over the internet ("Warhawk Reborn", connectors at https://github.com/warhawkreborn). That project states it "has been superseded by PlayStation Network Online Emulated", which "brings back the original online mode with ranks, medals, password protected rooms and clans" and needs no app (https://github.com/warhawkreborn/connector_cli). PSONE's Warhawk page says "Warhawk up and available for everyone to join" (https://www.psone.online/game/warhawk). A community sheet says access is by setting a DNS server (https://docs.google.com/spreadsheets/d/1Xp-662d12W13CZSzSiaBfB4BHwU2PyOFMdp_W4sA5Bo).

- **UNVERIFIED:** PSONE's Warhawk activity in 2025 to 2026 (its page is undated and shows no player counts), whether it accepts RPCS3 clients, and the game version it requires.
- **UNVERIFIED:** the wire protocol of Warhawk's internet mode. Sony's SCE-RT "Medius" stack is "used in many PlayStation 2 and PlayStation 3 multiplayer titles" (https://github.com/hashsploit/clank), so Medius is a reasonable guess, not a finding. Phase 0 strings and imports (G7) are the first check; a packet trace from the logged RPCS3 run is the second.
- Plan for rung 6: because access is by DNS, the port needs a host-name override table in its own code (opt-in, off by default), a look at what the game does with NP tickets (psnr issues none, per ONLINE.md), and **contact with the server operators before any non-console client connects**. A self-hosted server built from a Medius emulator is the fallback and is a separate project.

## 8. Named risks

| Risk | How it is measured | What would kill or shrink the project |
|---|---|---|
| **R1. No good reference.** RPCS3 status is "Ingame", and the guide's first selection rule is "Works well in RPCS3". Agents debug by comparing against RPCS3 logs and frames. | Gate G5 and David's defect list. Later: compare RSX frame captures per scene. | RPCS3 cannot reach a match on David's PC. Then there is no oracle for rung 3 and the project becomes research. A real PS3 as reference would be the only substitute. |
| **R2. Unknown SPU load.** Clouds, water, physics or audio may run on SPUs. No technical talk was found (one web search; **UNVERIFIED**). | G4 count; `spu_ident.py` names; `RPCS3.log` SPU thread groups; on a running build `SPU_DUMP_MISS` and `SPU_INTERP_STATS`. | Core gameplay depends on SPU code that neither lifts nor interprets correctly after two focused weeks. Helghast needed dozens of SPU and SPURS patches (its 1xxx series), so expect real work here even in the good case. |
| **R3. cellSpurs is Partial.** A 2007 title uses an early SDK's SPURS, or raw SPU threads. | G3; unresolved cellSpurs NIDs; `[HOTREAD] spinning` reports at run time. | Twisted Metal stalled on exactly this class of problem (an unregistered cellSpurs import blocking post-FX). A stall of more than three weeks on one SPURS behaviour triggers a stop-and-review. |
| **R4. Media decoders are Partial.** Intro movies, music or voice may need cellVdec, cellAdec, cellDmux or cellAtrac. | G3; which files the game opens in the RPCS3 log. | Not fatal: movies can be skipped. Fatal only if in-match audio depends on an undecodable format, which fails rung 2. |
| **R5. Renderer gaps.** Big outdoor scenes, sky, volumetric clouds, procedural water, split-screen viewports, post-processing read-backs. | Per-scene screenshots against RPCS3; the count of unhandled RSX methods in the log. | The world does not draw after the HUD does (Twisted Metal's state). Rung 3 requires terrain and sky, so this is the most likely place to lose months. |
| **R6. Legal.** Sony first-party IP; David is in the UK. | Not measurable by us. Position for the UK is **UNVERIFIED** and this is not legal advice. | A takedown notice ends public distribution. Mitigation: no game material, keys, firmware or decryption instructions in the repo; MIT code only. (The plan recommended keeping the repo private until rung 3; the owner chose to publish on 28 Nov 2026.) Public ps3recomp ports of Sony titles exist (Killzone 2 and 3, GT5); a November 2026 report covers recomp repos of other publishers vanishing (https://cdromance.com/news/power-moon-recomp-and-other-fan-pc-ports-vanish-from-gitlab-and-github-cause-unknown). |
| **R7. Licence contamination.** RPCS3 is GPL-2, WaREhawkPS3 is GPL-3. | Review of every patch header. | Copied GPL code in an MIT repo. Rule: read for behaviour, write from own understanding, say so in the change (Helghast's rule). |
| **R8. Toolkit churn.** ps3recomp releases almost daily. | Patches failing to apply after a pin move. | None, if the pin only moves deliberately, one work package at a time. |
| **R9. This PC.** Past agent sessions exhausted the commit limit and crashed the desktop. | Commit charge before and during builds. | See machine rules, section 10. |

## 9. Repository layout and rules

Modelled on Helghast and Pyrrhus (https://github.com/undecuple/project-helghast/blob/main/AGENTS.md).

```
G:\Projects\warhawk-recomp\
  BRIEF.md  PLAN.md  README.md  LICENSE (MIT)  NOTICE.md  AGENTS.md  .gitignore  .gitmodules
  third_party\ps3recomp\     pinned submodule, never edited in place
  port\warhawk\              main.cpp, CMakeLists.txt, HLE overrides, VFS, logging, config reader
  port\spu\                  SPU scheduling glue, ppu_overrides.txt
  port\net\                  opt-in network code (host override table, traces)
  port\patches\              numbered patches to ps3recomp: 0xxx general and lifter, 1xxx SPU and SPURS,
                             2xxx graphics, 3xxx system libraries, 4xxx network, 5xxx data and updates
  tools\                     disc_info.py, phase0_coverage.py, lift.ps1, build.ps1, run.ps1,
                             ps3recomp-patched.ps1 (applies patches to a fresh copy, fails if one does not apply),
                             host-tests.txt and the tests it lists
  launcher\                  first-run check and build from the user's own files
  re\data\                   numbers and names only: builds.json (hashes), SPU maps, overrides
  docs\                      PHASE0.md, STATUS.md, HOW-IT-WORKS.md, GETTING-FILES.md, AI.md, KNOWN_ISSUES.md
  Game\                      IGNORED: David's dump and update
  work\                      IGNORED: decrypted ELF, analysis, lifted PPU and SPU code, patched toolkit copy
  build\                     IGNORED
```

`.gitignore`: the file already in the folder covers game files, archives, generated output and build trees. WP-B adds `/Game/`, `/work/`, `PARAM.SFO`, `*.PUP`, `*.gpr` and `*.rep/` (Ghidra projects hold the decrypted binary), and fixes one trap: its unanchored `spu/` and `analysis/` patterns would also ignore our own `port/spu/` source folder. Generated output lives only under `/work/`, so those patterns are replaced by `/work/`.

Rules (go into `AGENTS.md`):

1. **No game material in git, ever:** no disc or update files, decrypted binaries, SPU images, lifted or decompiled code, extracted assets, saves, keys or firmware. Numbers, names, layouts and formulas recovered from the game are fine.
2. **No circumvention content:** no keys, no decryption tools, no instructions for decrypting. `docs/GETTING-FILES.md` says what each input must look like and points to RPCS3's own documentation, as Helghast's does.
3. **ps3recomp stays pristine.** Every change is a numbered patch with a header that states the bug, the fix and its test. General fixes are offered upstream.
4. **No GPL code.** Credit anything absorbed from upstream in the patch header and `NOTICE.md`.
5. **Claims are dated and say how they were checked.** Guesses are marked `ASSUMPTION:` until confirmed in the binary. Original addresses stay in comments (`// @0x00123abc`).
6. **Online is opt-in.** Nothing contacts the network unless the player chose it.
7. Our code, tools and docs are MIT.

The launcher is the last deliverable, not the first: it checks the user's dump (title id, `APP_VER`, ELF hash), then runs lift and build on their PC, as the Helghast and Demon's Souls setups do.

## 10. Machine rules (every brief carries these)

- Windows 11, 16 cores, 96 GB RAM, commit limit about 170 GB. **Keep total commit under about 120 GB.** Read it before heavy work: `Get-CimInstance Win32_OperatingSystem`, `TotalVirtualMemorySize − FreeVirtualMemory`.
- **Everything on G: or D:.** C: is nearly full. No installs, caches or build trees on C:.
- **At most two heavy lanes at once** (a lift or a compile is heavy). Any number of read-only lanes. One build per lane, nothing left running in the background.
- **Cap parallelism and measure first.** `ppu_lifter.py --jobs` defaults to the CPU count, so always pass `--jobs 4`. Build with `cmake --build build -j 4`. The first full build records peak memory per compile job; only then raise `-j`, keeping (jobs × peak) under 40 GB per lane. Pyrrhus reports about 18 minutes at four jobs.
- **Keep translation units small.** Use `--chunks 64` (Helghast cuts its lift into 64 files by address, so one changed function recompiles one file). The lifter's own help warns that a 240,000-line unit needs about 2 GB at `-O1`.
- **Stop on** out-of-memory, "paged heap" or "low on virtual memory" messages, and report. Do not retry.
- **Toolchain:** CMake, Ninja, Python 3.13, VS 2022 Build Tools at `D:\AItools\toolchains\VSBuildTools`. Lifted code needs **clang-cl**; plain `cl` cannot build it (GETTING_STARTED.md, step 6).
- **clang-cl install (WP-A):** add the "C++ Clang tools for Windows" component to the existing Build Tools with the Visual Studio Installer, so it lands under the D: install. Fallback: a portable LLVM unpacked on D:. Then verify `clang-cl --version` from a shell where `D:\AItools\toolchains\VSBuildTools\VC\Auxiliary\Build\vcvars64.bat` has been called.
- **Known trap:** ps3recomp's `tools/msvc_env.py` only looks for Visual Studio under `Program Files` and for LLVM under `Program Files\LLVM`. On this PC it finds neither. Every build and every ps3recomp compile test must be started from `tools\build.ps1`, which calls the D: `vcvars64.bat` first and passes `-DCMAKE_C_COMPILER=clang-cl -DCMAKE_CXX_COMPILER=clang-cl`.

## 11. Work packages for agents

Sizes: S is under a day, M is 1 to 3 days, L is 1 to 2 weeks, XL is open-ended and reviewed weekly. One agent per package. Sonnet-class for S and M, Opus-class for L and XL.

| WP | Goal | Inputs | Outputs | Pass check | Size | Parallel with |
|---|---|---|---|---|---|---|
| A | Toolchain | Build Tools on D: | `tools\build.ps1`, clang-cl working | `clang-cl --version` prints; ps3recomp runtime library builds at `-j 4` | S | B, C |
| B | Repo skeleton | this plan | layout of section 9, submodule pinned to v0.20.0, `.gitignore` fixes, `AGENTS.md`, licence | `git status` clean with a dummy `Game\x.elf` present; `git check-ignore` matches every game pattern and does **not** match `port/spu/x.c` | S | A, C |
| C | Phase 0 tools | ps3recomp tools | `tools\disc_info.py`, `tools\phase0_coverage.py` with unit tests on synthetic inputs | tests pass without any game file | S | A, B |
| D | Phase 0 run | David's ELF, dump, `RPCS3.log` | `docs\PHASE0.md`, `re\data\builds.json` | every gate row filled with raw output; verdict stated | S | after C; with A |
| E | First lift and link | pinned ELF | `tools\lift.ps1`, lifted tree in `work\`, `warhawk.exe` | links at `-j 4`; peak memory and time recorded; exe starts and prints the runtime banner | M | after A, D |
| F | SPU inventory and lift | SPU images | lifted SPU tree, `re\spu\map.json` naming each image | `build_spu_workloads.py` finishes without `--allow-partial`; dispatch hits logged | M | with E |
| G | Boot to title (rung 1) | E, F, RPCS3 log | patches, stubs, psarc VFS if needed | rung 1 check | L to XL | with H |
| H | Test harness | E | scripted pad, screenshot and WAV capture, colour-count check, `tools\run.ps1` | one command runs the rung 1 check and returns pass or fail | M | with G |
| I | Menus and audio (rung 2) | G, H | patches | rung 2 check | L | with J |
| J | In-match rendering | G | 2xxx patches, per-scene comparison sheets | terrain, sky and vehicles draw in a match | XL | with I, K |
| K | SPURS and job modules | running build | `SPU_DUMP_MISS` dumps lifted, 1xxx patches | no interpreted SPU code on the frame path per `SPU_INTERP_STATS` | XL | with J |
| L | First match (rung 3) | I, J, K | fixes, `docs\STATUS.md` | rung 3 check | L | none |
| M | Maps, modes, saves (rung 4) | L | result table | rung 4 check | L | with N |
| N | LAN (rung 5) | L | 4xxx patches, packet traces, protocol notes in `docs\` | rung 5 check; interop with RPCS3 host | L | with M |
| O | Launcher | L | first-run check and build | fresh folder plus David's files gives a working exe with no manual step | M | with M |
| P | Online research (rung 6) | N | written findings; operator contact made by David | findings reviewed; go or stop decided | XL | none |
| Q | Independent review | each rung | one Codex review pass per rung | every finding confirmed by a failing test before it is acted on | S each | after each rung |

Standing rules for all packages: every runtime fix ships with a host test that fails on the unpatched code; a regression run (title, menu, match scripts) passes before a patch merges; the ps3recomp pin moves only as its own package.

## 12. Effort and timeline

These are inferences from other projects, not promises.

| Stage | Estimate | Evidence it rests on |
|---|---|---|
| Phase 0 | 1 to 2 days after David's files exist | Pure Python analysis; all commands exist |
| First link | 2 to 5 days | Demon's Souls lifts about 94,000 functions in minutes and compiles in 10 to 30 minutes on 16 cores; our `-j 4` cap makes builds slower |
| Rung 1, title | 1 to 3 weeks | Twisted Metal reached its front end within its five weeks; flOw's case study shows early-init crashes are normal |
| Rung 2, menus with sound | plus 1 to 2 weeks | Depends on media modules (R4) |
| Rung 3, first match | **2 to 4 months from the start** | Twisted Metal: five weeks to a running match with no 3D world, then idle. Helghast: partly playable, carrying 359 runtime patches. Guide: "Full retail title: Months" |
| Rung 4 | plus 1 to 2 months | Helghast needed scripted runs per chapter to find per-level faults |
| Rung 5, LAN | plus 2 to 6 weeks | Simpsons Arcade is the only verified online title in ps3recomp, and it uses a different mechanism |
| Rung 6, online | not estimated | Helghast's online stops at the multiplayer menu; protocol unknown |

Why the brief's "1 to 3 weeks to partly playable" is too optimistic: repo creation dates understate project age. Helghast's repo was created on 2026-10-28, but its STATUS cites Windows test runs on 2026-10-21 and its changelog starts on 2026-10-27. Later ports also reuse Helghast's patches. Warhawk has no sibling port to borrow from, and its reference emulator is weaker than Killzone's.

Review points: a stop-and-review if rung 1 is not reached six weeks after the first link, or if any single blocker lasts three weeks.

## 13. Unverified list

| Item | Route tried | How it gets settled |
|---|---|---|
| A "2.00" version of the EU PSN release NPEA00017 | Sony's update listing shows 01.50 as the latest patch; RPCS3 does not list the id | not needed for the disc target |
| EU disc languages; where the expansions live | one web search | `.loc` files and folder contents in his dump |
| PSONE's Warhawk status in 2025 to 2026; RPCS3 client support; required version | psone.online page (undated), one web search | ask the operators |
| RPCN support for Warhawk | not found. RPCS3's API returns `network: 1` for every Warhawk id; the meaning of that field was not looked up | G7 and the RPCS3 log |
| Internet-mode protocol (Medius or other) | web search only | G7 strings, packet trace |
| SPU load; whether clouds and water run on SPUs | one web search, no talk found | G4, `spu_ident.py`, RPCS3 log |
| RPCS3 wiki and forum notes for Warhawk | both returned HTTP 403; not retried | David's reference run replaces them |
| Engine kinship with Twisted Metal (Eat Sleep Play) | none; a guess from studio history | G8 strings |
| Whether RPCS3 yields decrypted `.sprx` game modules; the exact RPCS3 menu name for the ELF dump | ps3recomp docs only | RPCS3's own documentation, David's install |
| Whether the beta or demo is a debug fSELF | PROTO_BUILDS.md (other demos were encrypted) | `unfself.py --info` on David's own file, if he has one |
| A Warhawk recomp discussed on Reddit | GitHub and two web searches found none; reddit.com is blocked for the search tool | a manual look by David |
| UK legal position | none | not legal advice; David's call |
