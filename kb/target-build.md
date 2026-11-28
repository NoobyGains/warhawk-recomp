# Getting and verifying the patched target build

**Answer:** the disc's program is usually the launch build; players and community patches use the final update. Install your own copy's final update in a private copy of RPCS3, which produces the decrypted program, prove it is the community's build by its program hash, then measure it. Expect it to be a different program, not a small patch.

Done for Warhawk BCES00008 → 01.50 on 2026-11-22. Lane: `work\team\target-0150\` (Claude Sonnet); the lead re-checked the file hash, the program hash, the install result and the comparison figures.

## Steps

1. **Use your own copy.** Install your copy's 01.50 update in a private copy of RPCS3 (not the one you play with) and let RPCS3 produce the decrypted program from it, as RPCS3's own documentation describes. This project does not describe decryption beyond that.
2. **Check the installed update** with `tools\disc_info.py` on the installed game folder: `APP_VER` should be the update version.
3. **Check the program file:** big-endian, machine 21 (PPC64), type 2, and for Warhawk 01.50 exactly 8,640,304 bytes with the SHA-256 in the table below.
4. **Prove it is the community build.** Set `PPU Decoder: Interpreter (static)` in the copy's `config\config.yml` (no long compile), start the disc folder with `rpcs3.exe --headless --stdout <disc folder>`, let it run 30 to 60 seconds, stop it by process id, and read `ppu_loader: PPU executable hash: PPU-<40 hex>` from the log. Compare with the value on the game's RPCS3 wiki page. The log should also say "Updates found at /dev_hdd0/game/<id>/".
5. **Measure** with the same toolkit commands as for the disc (`kb\phase0-static.md`). Trap: `ppu_loader.py` names its output files after the input file's name (`EBOOT-0150.functions.json`), so pass that name to `--seed-json` and to the coverage script; otherwise the seed is silently skipped and fewer functions are found. Script: `run_analysis.sh`.
6. **Compare the two builds:** program headers, entry and TOC, SDK version in the process parameters, descriptor and function counts, instruction counts, imports by library. Scripts: `compare_elf.py`, `procparam.py`.

**Good result:** APP_VER is right, the ELF header is right, the program hash equals the wiki value and differs from the disc's. **Bad result:** hash mismatch (wrong region or revision), or the disc's hash in the log (the update was not picked up).

## Warhawk result

| | Disc 01.01 | Update 01.50 (the target) |
|---|---|---|
| Program hash (RPCS3) | `PPU-13f72f2b43243b0fae3c78c90c952964caec744a` | `PPU-0eb6367a3c104c729305bec4d15ccb85147688bd` |
| ELF | 8,403,560 bytes, SHA-256 `b9cee63d...f9fe4e` | 8,640,304 bytes, SHA-256 `f8da164d6a2b5baf9b71f5b8cad3f8d1cec01ec6be182f093cf59babe5d520ab` |
| SDK version | 1.81 | 2.40 |
| Layout | four loaded segments, some at 0x10000000 | two loaded segments, all below 0x1000000 |
| Functions | 20,951 | 22,652 |
| Instructions | 1,644,262 | 1,967,826 |
| Imports / libraries | 246 / 18 | 282 / 20 (adds trophies, more PlayStation Network calls, background music) |
| Embedded SPU ELFs | none | none |

Target file: `work\team\target-0150\EBOOT-0150.elf`. Full comparison, the import lists and a proposed `builds.json` entry: `work\team\target-0150\REPORT.md`.

## Traps

- **An update can be a full relink.** Never reuse addresses, function lists or lifted code from the disc build for the update build.
- **Compare instruction counts, not segment sizes,** when the layout changed (a merged segment includes read-only data).
- **The real patch data files arrive with the update** (here `data00p.psarc`, `booster01p.psarc`, `booster02p.psarc`). On the unpatched disc version the game itself writes 11-byte files containing the word "placeholder" in those slots (`warhawkapp.self`, `data00p.psarc`) and then reports its own placeholder archive as invalid; that is normal, see the correction in `kb\rpcs3-reference.md`.
- A Claude sub-agent may be unable to write its own `REPORT.md` (its tooling returns reports as text). Ask it for the full text and save the file yourself after checking the evidence.
