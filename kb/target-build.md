# Getting and verifying the patched target build

**Answer:** the disc's program is usually the launch build; players and community patches use the final update. Take the update straight from Sony's server, install and decrypt it in a private copy of the emulator, prove it is the community's build by its program hash, then measure it. Expect it to be a different program, not a small patch.

Done for Warhawk BCES00008 → 01.50 on 2026-11-22. Lane: `work\team\target-0150\` (Claude Sonnet); the lead re-checked the file hash, the program hash, the install result and the comparison figures.

## Steps

1. **Find the update.** Sony's listing (its host uses Sony's own certificate authority, so `curl` needs `-k`):
   `curl -k -o ver.xml https://a0.ww.np.dl.playstation.net/tpl/np/<TITLEID>/<TITLEID>-ver.xml`
   It gives the package version, size, `sha1sum` and a plain-http `url`. Download that.
2. **Check size, then SHA-1.** Trap: the listed SHA-1 is of the file **without its last 32 bytes** (the package trailer holds that SHA-1 plus padding). The whole-file SHA-1 will not match. Script: `check_sha1.py`.
3. **Private emulator copy**, never the shared one:
   `robocopy <rpcs3> <copy> /E /XD cache log /XF *.7z` and keep `dev_flash`. Then create `<copy>\log`; without it the emulator prints "Log file open failed".
4. **Install, headless.** Read `rpcs3.exe --help` first, then
   `rpcs3.exe --headless --stdout --installpkg <pkg>`
   Success line in `<copy>\log\RPCS3.log`: `Successfully installed ... version=NN.NN`. A crash at shutdown after that line (exit 0xC0000409) and a "Missing N bytes" warning both appeared here and did no harm. The log is locked while the process runs; read it after exit. Confirm with `tools\disc_info.py` on `<copy>\dev_hdd0\game\<TITLEID>` (APP_VER should be the update version).
5. **Decrypt.** `rpcs3.exe --headless --stdout --decrypt <copy>\dev_hdd0\game\<TITLEID>\USRDIR\EBOOT.BIN` writes `EBOOT.elf` beside it. Check: big-endian, machine 21 (PPC64), type 2.
6. **Prove it is the community build.** Set `PPU Decoder: Interpreter (static)` in the copy's `config\config.yml` (no long compile), start the disc folder with `rpcs3.exe --headless --stdout <disc folder>`, let it run 30 to 60 seconds, stop it by process id, and read `ppu_loader: PPU executable hash: PPU-<40 hex>` from the log. Compare with the value on the game's RPCS3 wiki page. The log should also say "Updates found at /dev_hdd0/game/<id>/".
7. **Measure** with the same toolkit commands as for the disc (`kb\phase0-static.md`). Trap: `ppu_loader.py` names its output files after the input file's name (`EBOOT-0150.functions.json`), so pass that name to `--seed-json` and to the coverage script; otherwise the seed is silently skipped and fewer functions are found. Script: `run_analysis.sh`.
8. **Compare the two builds:** program headers, entry and TOC, SDK version in the process parameters, descriptor and function counts, instruction counts, imports by library. Scripts: `compare_elf.py`, `procparam.py`.

**Good result:** SHA-1 matches without the trailer, APP_VER is right, the ELF header is right, the program hash equals the wiki value and differs from the disc's. **Bad result:** hash mismatch (wrong region or revision), or the disc's hash in the log (the update was not picked up).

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
