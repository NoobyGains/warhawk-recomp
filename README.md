<p align="center">
  <img src="docs/readme/hero.webp" width="100%" alt="Does Warhawk run natively on PC yet? Getting there.">
</p>

<p align="center">
  <b>Warhawk (PS3, 2007) as a native Windows x64 program</b>, built by static recompilation with
  <a href="https://github.com/sp00nznet/ps3recomp">ps3recomp</a>.<br>
  Fan-made · no emulator at play time · bring your own game
</p>

<p align="center">
  <a href="CONTRIBUTING.md"><b>Help build it</b></a> ·
  <a href="https://github.com/NoobyGains/warhawk-recomp/issues?q=is%3Aopen+label%3A%22good+first+issue%22">Good first issues</a> ·
  <a href="https://github.com/NoobyGains/warhawk-recomp/issues?q=is%3Aopen+label%3A%22help+wanted%22">Help wanted</a> ·
  <a href="https://github.com/NoobyGains/warhawk-recomp/discussions">Discussions</a>
</p>

## Status

The 01.50 Ghidra export contains 22,217 catalogued PowerPC entries with nonempty C output. Three native test runs observed an implementation return at 2,309 of 7,918 indirect call sites whose targets were unresolved in the static index. The local map atlas has collision and navigation data for seven of eight shipped maps. The next split-screen tests use ordinary controller input to check a pistol shot through score credit and a low hover through touchdown and takeoff. Prior runs verified walking and aiming inputs and live aircraft wheel counts. The duel and flight outcomes are still open. [Ghidra guide](docs/GHIDRA.md) · [Game-control guide and local prerequisites](docs/GAME-CONTROL.md)

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/progress-dark.svg">
  <img src="docs/readme/progress-light.svg" width="100%" alt="Overall progress: 49%">
</picture>

### Side tracks

Work the main bar does not score: it measures only the road to a playable game. Each track has its own goal and checklist. A dashed segment is a step that is built and tested on the PC but not yet run in the game; it scores nothing until a run proves it.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/tracks-dark.svg">
  <img src="docs/readme/tracks-light.svg" width="100%" alt="Side tracks: game data decoded, collision and navigation, frame rate above 30, PC features.">
</picture>

<details>
<summary>Side-track checklists</summary>

<!-- TRACKS:START -->
#### Game data decoded — 62%

_Goal: every byte of every game file decoded and rebuilt byte for byte_

- Share of the game's 1.39 GB (unique content). Solid fill: formats that pass the strict test (every byte in a named field, each file rebuilt byte for byte from the decoded values). Lighter segment: standard audio, video and images, whose containers rebuild exactly and whose streams decode without errors; they are never merged into the strict figure. The level files are about 97% decoded but count only when they reach 100%.

#### Collision and navigation — 60%

_Goal: the scripted player finds its way around every map, up ladders and to the aircraft_

| | Step | Evidence |
|:-:|---|---|
| ✅ | Level collision decoded from the game files | all five multiplayer maps; triangles, bounds and the grid self-check clean |
| ✅ | Checked against the game's own collision query | run 209: 907 of 912 free distances within half a unit |
| ✅ | Ladders and drops in the walkable grid | ladders read from the game's ladder volumes (40 of 40 on Island Outpost); fall limits from the landing code |
| ⬜ | The scripted player routes around walls in a run | next hunt, with a line-of-sight check |
| ⬜ | The scripted player walks to an aircraft and boards it | route planned for every aircraft pad; not run yet |

#### Frame rate above 30 — 33%

_Goal: 60 fps in the Training level and in split-screen_

| | Step | Evidence |
|:-:|---|---|
| ✅ | The 30 fps limit located | the game's own frame limiter; lifting it worked in runs 206 and 207 |
| ✅ | The cost of an uncapped frame measured | runs 210 and 211: Training about 36 fps, split by thread |
| 🔧 | A frame-rate limit option | in test build 8b, switched off; not run with it on yet |
| 🔧 | Speed patches for SPU and PPU float code | measurement build ready; correctness run in progress |
| ⬜ | 60 fps in the Training level | 36 fps today |
| ⬜ | 60 fps in split-screen | about 30 fps today |

#### PC features — 0%

_Goal: mouse look, key bindings, field of view, ultrawide and upscaling working in the game_

| | Step | Evidence |
|:-:|---|---|
| 🔧 | Raw mouse look and key bindings | in test build 8b, switched off; a hand test at the keyboard is next |
| 🔧 | Field-of-view setting | in test build 8b, switched off; an on/off test run is queued |
| ⬜ | Ultrawide (Hor+) | plan written; the game-side half is prepared |
| ⬜ | Upscaling | plan written |
| ⬜ | Settings in the launcher | opt-in start file prepared |

✅ proven · ◐ half · 🔧 built and tested on the PC, not yet run in the game (scores 0) · ⬜ not yet
<!-- TRACKS:END -->

</details>

### What changed

<!-- CHANGES:START -->
_Last updated 29 Nov 2026._

- **29 Nov 2026** · Sky slabs fixed at the spot where they showed: on the blue base's helipad the flat and then blocky cloud slabs are gone, with soft clouds in their place, in two test runs. The cloud picture is stored tiled and was copied row by row; the fix fills it the way the game lays it out. The washed-out sky tint and the bright white ground markings are still open.
- **28 Nov 2026** · Game data decoding: about 82% of the game's data by size is decoded and checked. About 62% passes the strict test (every byte belongs to a named field, and each file rebuilds byte for byte from the decoded values): textures, level graphics, shaders, sound banks, map scripts, language tables and the small data formats. Another 20% is standard audio, video and images, whose containers rebuild exactly and whose streams decode without errors. The level files are 99.9% decoded and already rebuild byte for byte; about 0.25 MB is still being worked out. Only the decoders and format notes stay in the project; no game data is published.
- **28 Nov 2026** · Level collision decoded from the game files and checked against the game itself: in a test run the port asked the game's own collision code how far each way was clear, and 907 of 912 answers match the decoded collision to within half a unit. Ladders are decoded too, so the scripted player can plan routes up to every aircraft pad instead of walking into walls.
- **28 Nov 2026** · PC features built into a test build, switched off by default: raw mouse look on foot, key bindings, a field-of-view setting and a frame-rate limit option. First runs and a hand test at the keyboard are next.
- **28 Nov 2026** · Flash frames fixed and proven in both shader modes. The game rewrites some shader programs after the port has recorded a draw, so the replay used the new program with the old draw's settings. The port now compiles each draw from a copy taken when the draw is recorded. In an on/off pair of runs the fix showed no odd frames during play and the build without it showed 67, and a third run with the asynchronous shader setting the launcher uses showed none either. The launcher build now has the fix.
- **28 Nov 2026** · Frame rate measured with the game's 30 fps limit switched off: menus run at over 500 fps, the Training level at about 36. The limit is not what holds play back: each frame's processor work is, mostly waiting for SPU jobs. A frame-rate option and the first speed patches are being tested next. PC features in progress: raw mouse look, key bindings and a field-of-view setting.
- **28 Nov 2026** · First full native Death Match round: Island Outpost, Main Base, ten minutes to the results page.
- **28 Nov 2026** · Rare freeze fixed and proven: a PS3 vector-unit mode the port never switched on. A control run without the fix hit the fault at the predicted spot; the test build never did.
- **28 Nov 2026** · A player position that works in every game mode: the camera's eye position, checked against the known position while walking. The scripted kill hunt now steers by it.
<!-- CHANGES:END -->

## The road

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/milestones-dark.svg">
  <img src="docs/readme/milestones-light.svg" width="100%" alt="Milestones: game measured and translated, whole program decompiled, boots to title, menus with sound and Training level done; split-screen match in progress; all maps and modes to do; LAN and online are stretch goals.">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/stages-dark.svg">
  <img src="docs/readme/stages-light.svg" width="100%" alt="Progress by stage, with the weight of each stage.">
</picture>

### Checklists

<!-- CHECKLISTS:START -->
#### Rung 2 · Menus with sound — 63%

| | Check | Evidence |
|:-:|---|---|
| ✅ | Menus walked by a scripted pad | title, main menu, Local Games and game setup in every match run; run 196 cycled every mode and layout |
| ✅ | Menu music and button sounds captured | runs 69 and 70: captured music matches the game's own tracks |
| ⬜ | No unresolved firmware call on the menu path | one unregistered import is still answered with a fake OK (runs 194, 196) |
| ◐ | Five clean runs in a row with a sound check | menus clean in every run since 190; sound captured in two runs |

#### Rung 3 · One split-screen match — 60%

| | Check | Evidence |
|:-:|---|---|
| ✅ | Two players spawn | every split-screen run since run 168 |
| ✅ | Both views draw terrain, sky and HUD | run 194; the sky still washes out in some views |
| ◐ | Drive a vehicle | shown solo (run 182), not yet in a split match |
| ◐ | Fly a Warhawk | shown solo (run 182), not yet in a split match |
| ⬜ | Kill the other player | aiming and firing work: in run 205 the scripted player turned to player 2 within 5 degrees and fired 42 bursts, but into a wall between them; a line-of-sight check from the decoded collision is being added |
| ✅ | Match ends on the results screen | runs 168 and 194 |
| ✅ | 10 minutes without a crash | run 194 |
| ✅ | 25 fps or more on average | 31 fps in run 194 |
| ⬜ | Three gate runs out of three | waiting for the full route, kill included |
| ⬜ | Two real controllers | scripted pads so far |

#### Rung 4 · All maps and modes — 6%

| | Check | Evidence |
|:-:|---|---|
| 2/147 | Map, mode and layout combinations playing through round end | Island Outpost: Team Death Match (Island Battle) and Death Match (Main Base) |
| ⬜ | Three and four player split-screen | not tried |
| ◐ | Settings and stats save and reload | settings save and reload; stats not checked |

✅ proven · ◐ half (seen, but not yet in the full setting) · ⬜ not yet
<!-- CHECKLISTS:END -->

## Help wanted

Every PS3 system is its own area, and each one needs hands. You can help without owning the game: reviewing patches, writing tests, improving the renderer or documentation. With the game, your test runs on hardware the project has never seen are gold: every run so far was on one RTX 5090.

| System | What it needs now | Issues |
|---|---|---|
| Graphics (RSX → Direct3D 12) | Sky drawn as flat slabs, washed-out sky, a smeared band in player 2's view | [`area: renderer`](https://github.com/NoobyGains/warhawk-recomp/issues?q=is%3Aopen+label%3A%22area%3A+renderer%22) |
| Controllers | Two real controllers in split-screen; round stick dead zone | [`area: input`](https://github.com/NoobyGains/warhawk-recomp/issues?q=is%3Aopen+label%3A%22area%3A+input%22) |
| Performance | Speed patches for SPU and PPU float code, measured in game | [`area: performance`](https://github.com/NoobyGains/warhawk-recomp/issues?q=is%3Aopen+label%3A%22area%3A+performance%22) |
| PC shell | The one-script builder in this repository; window letterbox | [`area: pc-shell`](https://github.com/NoobyGains/warhawk-recomp/issues?q=is%3Aopen+label%3A%22area%3A+pc-shell%22) |
| Test harness | Scripted match routes with pass/fail checks | [`area: harness`](https://github.com/NoobyGains/warhawk-recomp/issues?q=is%3Aopen+label%3A%22area%3A+harness%22) |
| More maps and players | The other four maps, three- and four-player split-screen | [`rung 4`](https://github.com/NoobyGains/warhawk-recomp/issues?q=is%3Aopen+label%3A%22rung+4%22) |
| Networking | LAN play between two PCs (stretch goal) | [`area: network`](https://github.com/NoobyGains/warhawk-recomp/issues?q=is%3Aopen+label%3A%22area%3A+network%22) |
| SPU jobs, PPU code, audio, notes | See the full list of systems | [CONTRIBUTING.md](CONTRIBUTING.md#systems-and-where-to-start) |

Start with [CONTRIBUTING.md](CONTRIBUTING.md): the rules that keep the project alive, how to set up, and how a change gets in.

## How the bar is scored

One scale, fixed before the numbers, so it cannot drift to flatter the project.

- **The finish line is rung 4:** every map, mode and layout the game offers offline, 3 and 4 player split-screen, and saves. That is the project's own definition of done. LAN and online play are stretch goals and sit outside the 100%.
- **Stages are weighted by the work they take:** groundwork 10%, boots to title 10%, menus with sound 10%, one split-screen match 35%, all maps and modes 35%.
- **Inside a stage, only proven checks count.** A check is proven when a test run on the RTX 5090 test PC shows it and the evidence (log lines and screenshots) has been checked by someone other than the agent that ran it. Something seen only outside the full setting, such as flying a Warhawk in a solo test rather than in a split-screen match, counts half.
- **Every number on this page comes from one file,** [`tools/readme/status.json`](tools/readme/status.json). [`make_readme_art.py`](tools/readme/make_readme_art.py) draws the graphics and fills the checklists from it.

- **Side tracks sit outside the main bar.** Game data, collision and navigation, frame rate and PC features each have a stated goal and their own checklist, scored the same way. A step that is built and tested on the PC but has never run in the game is shown as dashed and scores 0. The data track counts the strict share only; standard audio, video and images are shown as a lighter segment beside it and never merged in.

## How it works

The PS3 runs Warhawk's main code on a PowerPC core, its heavy jobs on SPU co-processors, and its graphics on the RSX chip. An emulator translates all of that while you play. Static recompilation does the translation once, ahead of time:

1. **Measure.** The target is the EU disc (BCES00008) with update 01.50, the version the community's servers and patches use. Your decrypted game program is pinned by size and SHA-256.
2. **Lift.** ps3recomp finds about 22,600 functions in the game program and writes each one out as C++. The SPU job programs are lifted as well.
3. **Build.** clang-cl compiles everything into one Windows executable, together with numbered patches to the toolkit for firmware services, the Direct3D 12 renderer and controllers.
4. **Play.** The executable runs the game's own logic natively. System calls go to native Windows code, and RSX graphics commands are translated to Direct3D 12.

The whole game program has also been decompiled with Ghidra and read: 22,217 functions described and 591 virtual tables named. Most faults are found by reading what the game expects, then comparing with the real game running in RPCS3.

## Bring your own game

This repository will never contain game code, assets, keys, firmware, decrypted programs or anything generated from them, and `.gitignore` blocks them all. The port is built on your own PC from a dump of your own copy.

## What's in this repository

| Folder | Contents |
|---|---|
| [`patches/`](patches/README.md) | The port's numbered changes to ps3recomp: the tested series that builds the current test build, plus finished patches waiting for a game run |
| [`kb/`](kb/README.md) | The knowledge base: what each fix taught, the dead ends, and how the game works inside |
| [`docs/`](docs/) | Build guide, status, roadmap and plans |
| [`tools/`](tools/) | Build, lift, staging and analysis scripts, with their tests |
| [`launcher/`](launcher/) | The play launcher |
| [`re/data/`](re/data/) | Numbers only: build hashes and measurements |
| [`PLAN.md`](PLAN.md), [`HANDOFF.md`](HANDOFF.md) | The project plan and the latest working notes |

To build it yourself, start with [`patches/README.md`](patches/README.md) and the [local Windows build guide](docs/LOCAL-WINDOWS-BUILD.md).

## Built on

- [ps3recomp](https://github.com/sp00nznet/ps3recomp), the PS3 static recompilation toolkit (pinned at v0.20.0)
- [Ghidra](https://github.com/NationalSecurityAgency/ghidra), for decompiling the whole program
- [RPCS3](https://github.com/RPCS3/rpcs3), the reference for how the real game behaves (read for behaviour only; no code copied)

## Credits

The aircraft in the header is rendered from ["Chernovan Nemesis"](https://sketchfab.com/3d-models/chernovan-nemesis-c6c91c73e93444f4b72d6c24db778e73) by [Swiss_Fox](https://sketchfab.com/Swiss_Fox), licensed [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/). Changes: re-lit, recoloured and cropped (render script in [`tools/readme/assets`](tools/readme/assets)). Because of that licence, the header image may not be used commercially.

## Not affiliated

Fan project. Not affiliated with or endorsed by Sony Interactive Entertainment. Warhawk and PlayStation are trademarks of their owners. No game files, keys or executables are hosted or linked here.

## License

The port's own code and documentation are MIT licensed: see [LICENSE](LICENSE).
