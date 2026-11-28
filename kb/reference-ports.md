# Existing ports to learn from

**Answer:** model the Windows side on the Resistance: Fall of Man PC port by `miroslavdanutalexandru-alt`. It is the most complete Windows port built on the same toolkit. Always check that the repository you are reading is the live one.

All read through `gh api` on 2026-11-22.

| Port | Repository | State on 2026-11-22 | Use it for |
|---|---|---|---|
| Resistance: Fall of Man (Windows) | `miroslavdanutalexandru-alt/Resistance-Fall-of-Man-Recomp`, branch `main`, v0.3.0-beta of 2026-11-20 | Installer that builds from the user's own disc copy, launcher, Direct3D 12, DLSS/FSR/XeSS, 60 fps and above, split-screen co-op. Beta; author tested to Cheddar Gorge; heavy areas limited by chained SPU jobs. Port code MIT, carries a modified toolkit copy | Windows build pipeline, PC shell, general runtime fixes. Local copy: `work\team\borrow-map\repos\rfom\` |
| Resistance 2, Resistance 3 (Windows) | `miroslavdanutalexandru-alt/Resistance2Port`, `Resistance3Port` | Same author, shared launcher and settings | Shows the same shell reused across three games |
| Resistance: Fall of Man (original Windows) | `Psyykosis/Resistance-Fall-of-Man-Recomp` | Not pushed since 2026-10-31. Superseded by the one above | History only |
| Resistance: Fall of Man (macOS) | `erikomis/resistance-recomp` | All 30 levels load to gameplay; detailed `docs/TECHNICAL.md` explaining each fix and its cause | Best written explanations of fixes (raw SPU restart, vertex offset wrap, setjmp/longjmp, split-screen clear) |
| Killzone 3, Killzone 2 | `undecuple/project-helghast`, `undecuple/project-pyrrhus` | Partly playable; hundreds of numbered runtime patches | Patch discipline, agent rules, SPURS job module work |
| Twisted Metal (2012) | `sp00nznet/twistedmetal` | Match runs and HUD draws, 3D world does not; idle since October | The closest studio relative of Warhawk and the cautionary case |
| Toolkit | `sp00nznet/ps3recomp`, v0.20.0 of 2026-11-21 | The only PS3 static recompilation toolkit found; releases almost weekly | Pinned at commit `d81c393` |

## Traps

- **Default branch is not always the newest code.** The Resistance port's default branch is `dlss-upscaling` at v0.2.0-beta; the released v0.3.0-beta is on `main`. Check `git ls-remote --heads --tags` and the releases list before cloning.
- **A link in a document is not the current source.** The plan under review linked the original Psyykosis repository, which had been overtaken three weeks earlier. Before quoting any port's status: read its last push date, and run one repository search sorted by recent activity for forks and successors (`gh api -X GET search/repositories -f q="<game> recomp" -f sort=updated`).
- **A port's README describes the author's own testing.** "Played to level N" means later levels are untested, not broken.
- **Toolkit copies inside ports are older than upstream in places.** Do not take a file from a port without checking whether upstream has moved past it (the borrow-map lane does this comparison).
