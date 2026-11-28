# Knowledge base: Warhawk recomp

What we have learned doing this port, written so the next agent or person does not pay for it twice. The reusable method for any PS3 game lives in the `ps3-recomp-port` skill (`~/.claude/skills/ps3-recomp-port/`); this folder holds the facts, recipes and traps for this project and this PC.

## Index

| Entry | What it answers | Status |
|---|---|---|
| [toolchain-windows.md](toolchain-windows.md) | How to compile on this PC (clang-cl, Visual Studio tools on D:, Ninja) | verified 2026-11-22 |
| [phase0-static.md](phase0-static.md) | How to measure a game program before porting, and what the numbers mean | verified 2026-11-22 |
| [rpcs3-reference.md](rpcs3-reference.md) | How to use the RPCS3 emulator as the reference, which settings and game version, known Warhawk issues | partly verified 2026-11-22 |
| [reference-ports.md](reference-ports.md) | Which existing ports to learn from and how to check they are current | verified 2026-11-22 |
| [team-lanes.md](team-lanes.md) | How the multi-agent team is organised and how Codex and Antigravity workers are started | verified 2026-11-22 |
| [boot-oracle.md](boot-oracle.md) | How to turn saved emulator logs into a boot reference, and Warhawk's boot timeline | lane checked 2026-11-22 |
| [target-build.md](target-build.md) | How to obtain and verify the patched build a port should target; Warhawk 01.50 against the disc | lane checked 2026-11-22 |
| [spu-inventory.md](spu-inventory.md) | How to find SPU code that is not in ELF files; Warhawk's 28 job programs and the emulator crash site | lane checked 2026-11-22 |
| [borrow-map.md](borrow-map.md) | How to compare a port against the toolkit, and what Warhawk should take from the Resistance PC port | lane checked 2026-11-22 |
| [game-data.md](game-data.md) | How to inventory a game's data files for a port; what is in Warhawk's archive, movie, sound and shaders | lane checked 2026-11-22 |
| [online-play.md](online-play.md) | How to research online-play needs for a port; Warhawk LAN and fan-server findings | lane checked 2026-11-22 |
| [function-names.md](function-names.md) | How to recover function names for a program without symbols; the Warhawk name maps for both builds | lane checked 2026-11-22 |
| [first-lift-build.md](first-lift-build.md) | The lift, build and run recipe that boots the real game to its menus, with the first blocker and its fix | lane checked 2026-11-22 |
| [known-fixes.md](known-fixes.md) | Where fixes for porting faults are found, and the known fixes and leads for Warhawk's open faults | top finding proven 2026-11-22 |
| [update-data.md](update-data.md) | How to inventory an update and add-on packs; what Warhawk 01.50 installs and what the add-on maps need | lane checked 2026-11-22 |
| [import-coverage.md](import-coverage.md) | How to measure true firmware-function coverage and prove a function name; the ranked list for Warhawk 01.50 | lane checked 2026-11-22 |
| [network-loopback.md](network-loopback.md) | How to give an online-first game a network that stays on the PC; the patch, its tests and the switch | patch checked 2026-11-22, not yet run with the game |
| [test-harness.md](test-harness.md) | Scripted pass/fail checks for a boot run, and what to change before using them on 01.50 | lane checked 2026-11-22 |
| [frame-rate.md](frame-rate.md) | How to find what limits frame rate in lifted code; why the first builds ran at 21 to 32 fps | lane checked 2026-11-22, fix not yet measured |
| [tweak-files.md](tweak-files.md) | How to find a game's data-driven settings and their readers; what Warhawk's tweak files do and do not control | lane checked 2026-11-22 |
| [function-twins.md](function-twins.md) | How to match functions between two builds of a game and test the matching; the Warhawk disc to 01.50 pair table | lane checked 2026-11-22 |
| [frame-pacing.md](frame-pacing.md) | How to work out a game's frame pacing from its code; where Warhawk's 30 fps limit is and what 60 would take | lane checked 2026-11-22 |
| [spu-job-roles.md](spu-job-roles.md) | How to work out what unnamed SPU jobs do; the names and roles of Warhawk's 28 jobs | lane checked 2026-11-22 |
| [port-update-build.md](port-update-build.md) | How the 01.50 program was brought to its Main Menu with video and sound: the lift fixes, the patches, FFmpeg, the SPU package, the network-at-boot trap | lane checked 2026-11-22 |
| [try-it-yourself.md](try-it-yourself.md) | The play launcher, the keys, and the helper that keeps game windows on the chosen screen | lead, checked 2026-11-22 |
| [boot-reference-0150.md](boot-reference-0150.md) | What the real 01.50 shows at boot (movies, title) and the first call where the native build differed | lane checked 2026-11-22 |
| [path-to-level.md](path-to-level.md) | The stages from Local Games to a loaded level, the LAN socket calls, and the ten most likely stops in order | lane checked 2026-11-22 |
| [spu-coverage.md](spu-coverage.md) | Second SPU package (+748 entry points), why code was missed, what still falls back, the collision write-back size question | lane checked statically 2026-11-22 |
| [lan-protocol.md](lan-protocol.md) | The Local Games discovery exchange on UDP 10029 (188-byte search, 372-byte reply) and what it means for loopback and two-PC play | lane checked 2026-11-22 |
| [split-screen.md](split-screen.md) | How a second player joins on 01.50 (START on pad 2 in a match), what the firmware is asked, what the native build needs | reference checked 2026-11-22 |
| [renderer-readiness.md](renderer-readiness.md) | Static audit of what a loaded level asks of the renderer, the ranked risks, and what to log at the first native level load | lane read, not verified 2026-11-22 |
| [public-port-study.md](public-port-study.md) | What the other team's Warhawk port (US 1.50) teaches: the sound job starving, the collision transfer size, patch addresses at +0x70, what may be reused | lane read 2026-11-22 |
| [system-calls.md](system-calls.md) | The 69 system-call numbers the game makes directly, the toolkit's answer for each, and ten differences ranked for a level load | lane read, not verified 2026-11-22 |
| [exit-save.md](exit-save.md) | Closing the window now lets the game shut down and write its save (patch 0031); where saves live | verified in the game 2026-11-22; round trip not yet checked |
| [silent-music.md](silent-music.md) | Why the music was silent: the toolkit told the game the player's own music was playing (reversed constants); fixed, and how the capture was matched to the game's own track | verified in the game 2026-11-22 |
| [reverse-engineering-pass.md](reverse-engineering-pass.md) | The whole-program pass: every function decompiled, read, described and sample-checked; how Ghidra was driven directly, the readers, checkers, arbiters and class namers; what remains | function pass complete 2026-11-23; closing jobs listed |
| [picture-faults-2026-11-22.md](picture-faults-2026-11-22.md) | Flag stretched across the screen and junk ground meshes (strip-cut marker drawn as a vertex), dim sunlight (depth-format shadow-map bindings dropped): causes, fixes, checks | fixed and seen in the game 2026-11-22 |
| [white-scene.md](white-scene.md) | The level's 3D view was white: depth-clear default and depth clipping off; how the draw-by-draw capture found it | fixed and seen in the game 2026-11-22 |
| [progress-bar.md](progress-bar.md) | The live progress bar in the Claude Code CLI and the file that drives it | verified 2026-11-22 |

Wave 2 lanes (started 2026-11-22 14:35) will add: the 01.50 port and video fix, the SPU package, the loopback network mode, and web research on the open faults.

## Rules for entries

1. One topic per file. Start with the answer, then the steps, then the traps.
2. Every fact says how it was checked and on what date. Unchecked statements are marked `UNVERIFIED`. Reported-by-others statements name the source.
3. Exact commands and paths, not descriptions of commands.
4. No game material: no game code, lifted code, assets or text from the game. Numbers, names, offsets and hashes are fine.
5. Only the lead adds or changes entries here. Workers write `KB-ENTRY.md` in their own lane folder.
6. When an entry turns out wrong, fix it and note the correction with a date; do not leave both versions.
- [debug-toolset.md](debug-toolset.md): debugging tools installed without admin, crash dumps, symbols, diagnostics profiles and switch traps (2026-11-28).
- [d3d12-regressions.md](d3d12-regressions.md): the 28 Nov frame-rate drop (wild-vertex check reading back from the write-combined upload heap), switch bisect method, render-target cache keys, release-after-fence, GPU breadcrumbs without DRED.
- [vertex-data-base.md](vertex-data-base.md): NV4097 0x1738/0x173C vertex data base offset/index; the default D3D12 path ignored them (patch 0068); quick check for other titles.
