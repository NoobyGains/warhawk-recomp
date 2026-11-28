# KB: Recovering Function Names on a Symbol-Less PS3 PPU ELF

## Goal
Build a lifter-ready `names.json` (`{"0xADDR": {"label", "cident", "src", ...}}`), audit `names.tsv`, vtable `classes.tsv`, and `subsystems.tsv` from a stripped big-endian PPC64 PS3 ELF plus Phase 0 analysis JSONs (`functions_full.json`, `*.functions.json`, `imports_named.json`, `*.loader.json`, `*.image.json`).

## Pipeline & Exact Commands
All scripts live in the lane folder and read `WH_ELF`, `WH_AN`, `WH_OUT` (defaulting to disc paths if unset). Run serially, one process at a time, with `-B` and local `TEMP`/`TMP`:
```powershell
$env:TEMP="$lane\tmp"; $env:TMP="$lane\tmp"
$env:WH_ELF="...\EBOOT-0150.elf"; $env:WH_AN="...\analysis"; $env:WH_OUT="$lane\v0150"
python -B s03_strings.py    # NUL-bounded ASCII strings across PT_LOAD -> tmp/strings.tsv
python -B s05_refs.py       # PPC TOC (r2) + lis/addi + 2nd-level ptr scan -> tmp/refs.json
python -B s06_strrefs.py    # join strings with code refs -> tmp/strrefs.tsv
python -B s07_vtables.py    # raw .opd runs >= 3 + Itanium RTTI probe -> tmp/vtables.json
python -B s10_names.py      # merge sources 1-5 -> names.json, names.tsv, classes.tsv, subsystems.tsv, stats.json
```
Sources in priority order: (1) firmware import stubs + <=14-insn sole-call wrappers, (5) CRT start-up (`_start` -> `crt_start` -> `main` via `extsw r3,rS; bl`, `.init`/`.fini` runners) & `sys_ppu_thread_create`/`exit` pairs, (3) `Class::method` / `func()` / `.cpp` path strings, (2) vtables & ctor/dtor table-address stores, (4) library version/copyright strings for `subsystems.tsv` ranges.

## Traps Hit Across Two Relinked Builds
1. **Hardcoded layout & TOC break on relinks/patches.** Never hardcode `r2`, `.rodata`, `.data`, or CRT addresses. Derive `module_toc`, `opd_base`/`opd_size`, `entry_code`, and executable bounds (`SHF_EXECINSTR` sections) from `*.loader.json` and ELF headers.
2. **Merged code+rodata `PT_LOAD[0]` creates fake functions.** Patch builds often pack `.text`, `.rodata`, and SPU blobs into one `PF_X` segment. `find_functions` then emits bogus functions past `.text` (108 ranges here). Clamp instruction decoding and `fgroup.py` to `SHF_EXECINSTR` section bounds so `.rodata`/SPU bytes never get decoded or merged into the last real function.
3. **Import stubs must not be merged as fragments.** Import stubs are in `functions_full.json` but not in `.opd`; naive "attach non-OPD starts to previous OPD" folds all stubs into the last function before stubs. Give `IMPORTS` `PARENT[a] = a`.
4. **ICF duplicate `.opd` descriptors shatter vtables.** Newer PS3 linkers fold identical tiny stubs (`blr`, `li r3,0; blr`) to one code address while keeping distinct `.opd` descriptors (24,799 raw vs 21,911 in `*.functions.json`). Scanning vtables with deduplicated `*.functions.json` broke 107 tables; read the raw `.opd` section directly (`toc == module_toc`).
5. **Do not discard `pre[1] != 0` vtables.** Even when game code uses `-fno-rtti` (`header 0,0`), statically linked middleware (FIOS, MoviePlayer, LibMP3) often keeps real Itanium RTTI (`pre = [0, typeinfo*]`, `*(typeinfo+4)` -> mangled name). Probing `pre[1]` recovered 38 exact `high`-confidence classes.
6. **Build-tree prefixes & stripped logs change across patches.** Source roots shifted (`c:/dev/PS3Dev/` -> `c:/p4dev/.../RT/`), and retail patches strip most `Class::method` logs (541 -> 65). Always inspect `strings.tsv` path prefixes and log counts before trusting a zero drop.
7. **False-positive class votes & pure-virtual stubs.** Caller logs like `'Foo::Bar returned %d'` misname the caller and its vtable; inherited base methods clash across derived tables; `__cxa_pure_virtual` appears in 200+ tables (skip RTTI subsystem propagation for targets in >=20 tables).
8. **Zeroed `shstrtab` is normal on stripped PS3 ELFs.** Classify sections by `sh_flags`/`sh_type`, `loader.json` ranges, and content (string/vtable/SPU-tag counts), not section names.

## How to Tell a Good Result from a Bad One
- **Zero** duplicate addresses, duplicate `cident`s, or invalid C identifiers in `names.json`/`names.tsv`.
- Every named address is in `functions_full.json` except at most a handful of uncalled `imports_named.json` stubs (4-7 here); **zero** named addresses past `code_hi`.
- String-reference hit rate ~65-80% of `.cpp` and `Class::method` strings (a sharp drop means TOC or addressing decoding broke).
- Vtable count ~500+ with plausible slot histograms; `main`, `_start`, and named thread entries spot-checked against disassembly (`extsw r3,rS; bl main`, thread entry calling `sys_ppu_thread_exit`).
- Report honest semantic counts separately from structural `vtbl_ADDR::vfunc_N` labels.

## Checked by the lead (2026-11-22)

Source lane: `work/team/function-names/` (started by Claude Sonnet through Antigravity, stopped by a usage limit after the disc pass; finished and redone for 01.50 by Gemini 4 Neon). Checked against the programs' own instructions: on the disc build a wrapper named for one firmware call contains exactly one call, to that call's stub; on 01.50 the entry code at `0x10230` calls `0x10360`, which the map names `crt_start`, and `main` at `0x115F0` is a function start; the thread-name text "hddGame thread" exists in 01.50 and not in the disc build, as the report says. The 01.50 map has 6,327 entries, all unique, 6,320 of them on known function starts (the other 7 are firmware call stubs the function finder does not list). Nothing was written outside the lane folder.

## Warhawk result

Use `work/team/function-names/v0150/names.json` with the lifter's `--names` option when lifting the 01.50 program. Report: `work/team/function-names/NAMES.md`.

| | Disc 01.01 | Update 01.50 |
|---|---|---|
| Entries in the map | 6,204 | 6,327 |
| Real names (firmware calls and their wrappers, names taken from text in the program, start-up chain and named threads) | 564 | 361 |
| Source-file tags | 420 | 253 |
| Structural labels (which class table and slot) | about 5,200 | about 5,650 |
| Functions with no label at all | about 14,400 | about 15,900 |

What the map is good for: a crash or stall address now usually resolves to at least a class table and slot, often to a source file, and the start-up chain (`_start`, `crt_start`, `main`, the static constructor runner) and the named thread entry points are identified. What it is not: a symbol table. Game code was built without C++ type information, and 01.50 had most of its log text removed (541 `Class::method` strings in the disc build, 65 in 01.50).

Worth knowing for debugging 01.50 with disc-build knowledge: the disc build still carries far more text, so a function found by behaviour in 01.50 can sometimes be named by finding its twin in the disc build.
