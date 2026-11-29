# Contributing to the Warhawk native port

Thanks for wanting to help. This is a fan project that turns Warhawk (PS3, 2007) into a native Windows x64 program by static recompilation with [ps3recomp](https://github.com/sp00nznet/ps3recomp). It moves forward one proven fix at a time, and every system of the PS3 is its own area where help is welcome: graphics, the SPU co-processors, audio, controllers, networking, performance and the PC launcher.

New here? Read the [README](README.md) for where things stand, then pick an issue labelled [`good first issue`](https://github.com/NoobyGains/warhawk-recomp/issues?q=is%3Aopen+label%3A%22good+first+issue%22) or ask in [Discussions](https://github.com/NoobyGains/warhawk-recomp/discussions).

## The rules that keep this project alive

These are not negotiable. One slip can take the whole repository down.

1. **No game material, ever.** Do not upload, attach, paste or link anything from the game or generated from it: game files, decrypted programs, lifted C++ code, decompiled code, extracted assets, shader dumps, save files, firmware, keys or decryption tools, and no links to downloads. Screenshots of your own test runs are fine as evidence.
2. **Bring your own game.** You build and test with your own legally owned copy (the EU disc BCES00008 with update 01.50).
3. **No copied GPL code.** RPCS3 (GPL-2.0) and the WaREhawkPS3 fan server (GPL-3.0) may be read to understand behaviour. Write your own code from that understanding and say so in your pull request.
4. **Evidence over claims.** A fix lands as a numbered patch with a test that fails without it, plus a run report (build hash, log lines, screenshots) or the honest label "not run".
5. **Credit your sources in the pull request,** including other ports, upstream pull requests and any AI tools you used.
6. **Use one author per commit.** Leave `Co-authored-by` trailers out of commit messages. Credit collaborators in the pull request description.

## Ways to help

| You have | You can help with |
|---|---|
| **No copy of the game** | Review patches, write host tests, improve the renderer or SPU code against the tests, documentation, tooling, the build scripts |
| **The game (EU disc + 01.50) and a Windows PC** | Build and run the port, file test reports for your GPU and CPU, try the pending patches, compare pictures with RPCS3 |
| **The game and two controllers** | The split-screen controller test that the project still needs (scripted pads only so far) |
| **An AMD or Intel GPU** | Every run so far was on one RTX 5090; reports from other GPUs are very valuable |

## Systems and where to start

Each system has an `area:` label. The knowledge base in [`kb/`](kb/README.md) holds what has been learned so far: read the linked notes before starting, because many dead ends are already recorded there.

| System | Label | Needed now | Start reading |
|---|---|---|---|
| Graphics (RSX → Direct3D 12) | `area: renderer` | Sky drawn as flat slabs, washed-out sky, flash frames after shader stalls, a smeared band in player 2's view | [picture faults](kb/picture-faults-2026-11-22.md), [D3D12 regressions](kb/d3d12-regressions.md), [renderer readiness](kb/renderer-readiness.md), [white scene](kb/white-scene.md) |
| SPU jobs and SPURS | `area: spu` | Faster SPU float code (pending patches 0104/0105), job coverage | [SPU inventory](kb/spu-inventory.md), [SPU job roles](kb/spu-job-roles.md), [SPU coverage](kb/spu-coverage.md) |
| PPU code and the lifter | `area: ppu` | Port of upstream float fixes (pending 0122), function coverage | [import coverage](kb/import-coverage.md), [function names](kb/function-names.md), [system calls](kb/system-calls.md) |
| Audio | `area: audio` | Checks on other audio devices | [silent music](kb/silent-music.md) |
| Controllers | `area: input` | Two real controllers in split-screen, stick dead zone (pending 0091) | [split-screen](kb/split-screen.md), [try it yourself](kb/try-it-yourself.md) |
| Networking | `area: network` | LAN play between two PCs (a stretch goal) | [LAN protocol](kb/lan-protocol.md), [network loopback](kb/network-loopback.md), [online play](kb/online-play.md) |
| Performance | `area: performance` | Pending speed patches 0101 to 0105 measured in game | [frame rate](kb/frame-rate.md), [frame pacing](kb/frame-pacing.md) |
| PC shell (builder, launcher, window) | `area: pc-shell` | Move the one-script builder into this repository, window letterbox (pending 0080) | [local Windows build](docs/LOCAL-WINDOWS-BUILD.md), [`launcher/`](launcher/) |
| Test harness | `area: harness` | Scripted match routes, pass/fail checks | [test harness](kb/test-harness.md) |
| Reverse-engineering notes | `area: re` | Function and class notes, in words and addresses only (no decompiled code) | [reverse-engineering pass](kb/reverse-engineering-pass.md), [function twins](kb/function-twins.md) |
| Documentation | `area: docs` | Clear build steps for newcomers | this file, [`docs/`](docs/) |

## Getting set up

You need Windows 10 or 11 (x64) with a CPU that has AVX2, a Direct3D 12 GPU, Visual Studio Build Tools with clang-cl, Python 3.11 or later, and PowerShell 7. With the game you also need your disc files, the 01.50 update and the decrypted 01.50 program, made with RPCS3 from your own copy ([target build](kb/target-build.md)).

1. **Toolkit with the port's patches:** follow [`patches/README.md`](patches/README.md). The result is checked by a tree hash, so you know you have exactly the toolkit the project tests.
2. **Toolchain:** [toolchain notes](kb/toolchain-windows.md).
3. **Lift, build and run:** [local Windows build](docs/LOCAL-WINDOWS-BUILD.md) and [`tools/`](tools/). A from-scratch build still needs some hand-holding while the one-script builder moves into this repository; ask in Discussions and we will get you through it.

## How a change gets in

1. **Find or open an issue** and comment that you are taking it, so two people do not do the same work.
2. **Claim a patch number** in the issue. Fixes use the next free number from 0130 upward, diagnostics from 9207 upward. Diagnostics must cost nothing when switched off.
3. **Write the patch against the pinned toolkit** (ps3recomp `d81c393` plus the series in `patches/ps3recomp/`) with `git format-patch`. Its message states the symptom, the cause, the fix and the check.
4. **Add a test that fails without the patch.** When a change alters an answer another game might rely on, put it behind an environment switch that restores the old answer.
5. **Open a pull request** using the template. Say what was run in the game and what was not.
6. **Review:** a maintainer reviews it, and a game run decides. A patch moves from `patches/pending/` into the tested series only after a run on real hardware shows it working.

Lessons that cost the project days, so you don't have to repeat them: never read a mapped Direct3D 12 upload heap on the CPU (it halved the frame rate); log what the renderer drops, not only what it records; capture draw by draw before theorising about a wrong picture; and compare against the real game in RPCS3 before designing a fix.

## Reporting a test run or a bug

Use the issue forms: **Bug report** for something wrong, **Test report** for "I ran build X on my hardware". Include the build hash (from `BUILD.txt` or the executable's SHA-256), your GPU, driver and CPU, what you did, what you saw, and the relevant log lines. Never attach game files.

## Talking

- Questions, ideas and results: [Discussions](https://github.com/NoobyGains/warhawk-recomp/discussions)
- Bugs and tasks: [Issues](https://github.com/NoobyGains/warhawk-recomp/issues)
- Security problems, accidentally published game material, or a code of conduct report: privately through [Report a vulnerability](https://github.com/NoobyGains/warhawk-recomp/security/advisories/new). Only maintainers can see these.

Everyone taking part follows the [Code of Conduct](CODE_OF_CONDUCT.md).

## Licence

The port's own code and documentation are MIT licensed. By contributing you agree that your contribution is released under the MIT licence and that you have the right to submit it.
