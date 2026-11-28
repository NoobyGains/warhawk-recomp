# Measuring a game program before porting (Phase 0, static part)

**Answer:** five toolkit commands give the function list, the import list and the embedded SPU scan in minutes, with no compiler. They tell you the size of the job. They do not tell you whether the port will work; only a first lift, build and run does.

Run and checked 2026-11-22 on the Warhawk EU disc program (BCES00008, VERSION 01.01). Full write-up with raw outputs: `work\phase0-static\report.md`.

## Commands (from the toolkit checkout at v0.20.0, commit `d81c393`)

```powershell
$env:PYTHONPATH = '<folder with the toolkit requirements installed by pip --target>'
$env:PYTHONUTF8 = '1'
python -B ps3recomp/tools/ppu_loader.py <EBOOT.elf> -o analysis
python -B ps3recomp/tools/find_functions.py <EBOOT.elf> --seed-json analysis/EBOOT.functions.json --output analysis/functions_full.json
python -B ps3recomp/tools/gen_imports.py <EBOOT.elf> -o analysis/imports_named.json
python -B ps3recomp/tools/gen_hle_nids.py --all --out analysis/ppu_hle_nids.cpp
python -B ps3recomp/tools/extract_spu_images.py <EBOOT.elf> --output analysis/spu
python -B ps3recomp/tools/spu_ident.py <EBOOT.elf> --json
```

Coverage of imports by the toolkit's generated handler table: `python tools\phase0_coverage.py` (our own script; see its `--help`).

## Warhawk disc 01.01 results

| Measure | Value |
|---|---|
| Program size | 8,403,560 bytes, big-endian PPC64 `ET_EXEC`, four load segments |
| SHA-256 | `b9cee63dc2719439012520a9ae443208013f1634156c7d39e039a997d0f9fe4e` |
| Entry | descriptor `0x687750` → code `0x10230`, TOC `0x6b6f88` |
| Functions | 20,233 descriptors; 20,951 candidate functions in a 6,577,048-byte code segment |
| Imports | 246 library-and-NID pairs across 20 libraries |
| In the generated handler table | 184 of 246 (74.8%) |
| SPURS | 13 `cellSpurs` imports, all 13 in the table |
| Embedded SPU ELFs | none found |
| Network | no `sceNpMatching2`; 246 strings mention `medius` |

For scale: Resistance: Fall of Man is about 25,000 plus 19,000 functions in two programs; Killzone 3 about 59,000; Demon's Souls about 94,000.

## Traps

- **The 74.8% is an undercount, so do not read it as a failure.** The generated table is not the only place handlers are registered. The stock project start-up calls `ppu_sysprx_register()`, which registers basics such as `sys_initialize_tls` and several network handlers separately (`runtime/ppu/ppu_sysprx.cpp` in the toolkit; confirmed by code search on the upstream repository 2026-11-22). A true coverage figure has to count both sources, and even then a registered handler is not a working handler.
- **`gen_imports.py` prints a "named %"** figure. That is name resolution, not coverage.
- **`prx_analyzer.py --stubs` does not work on a main program** (no dynamic section). Use the loader and `gen_imports.py`.
- **"No embedded SPU ELF" does not mean "no SPU code".** SPURS job binaries and raw images are not ELF files. Warhawk starts a six-thread SPURS instance at boot. The SPU inventory lane answers where the code lives.
- **Measure the build you will actually port.** These numbers are for the unpatched disc. The project target is update 01.50; the same commands must be run on that program before any number here is used for planning.
