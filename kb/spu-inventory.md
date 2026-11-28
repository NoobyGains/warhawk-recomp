# Inventory raw SPU programs in a PS3 title

Use the decrypted PPU executable, named import stubs, existing emulator logs and
per-title SPU block cache. Keep extraction, generated code and temp files local.

1. Set `TEMP` and `TMP` to a lane-local directory. Run Python `-B`, set
   `PYTHONDONTWRITEBYTECODE=1` for child lifters, and use the pinned Python deps.
2. Run `python -B tools/extract_spu_images.py EBOOT.elf -o spu` and
   `python -B tools/spu_ident.py EBOOT.elf --json`. The first scans validated
   EM_SPU ELFs. The second expects embedded ELF symbols. An empty count leaves
   raw policy modules and DMA-loaded jobs open.
3. Scan EBOOT PT_LOAD segments for aligned job headers. The tested shape has
   magic `C0DEC0DE` at +0x20, entry offset at +0x10, image size at +0x14 and LS
   base at +0x28. Validate alignment, LS bounds, source extent and entry.
   The toolkit's initialized span for this format is `imageSize - 0x20`.
4. Decode PPU direct branches to SPURS import stubs. For AddWorkload, trace
   the image EA and size in r5/r6 across helper calls and confirm the TOC from
   a PPU function descriptor. Translate EA via PT_LOAD and keep any transfer
   rounding in the hashed span. Complement this with loose-file scanning and
   archive TOC names and sizes.
5. Match an emulator SPU dump as a contiguous instruction-byte window and
   cross-check file-to-LS mapping against the header. The tested RPCS3 cache
   framed blocks as 8-byte headers plus BE instructions, with a low-halfword
   count and second-word LS address. Require full-file parsing and several
   distinctive, LS-aligned exact matches. A persisted cache can span runs.
6. Run `python -B tools/spu_disasm.py JOB.bin --base 0x4000` using the job's
   recorded LS base. Run `python -B tools/lift_jobmods.py --engine-elf EBOOT.elf
   --out jobs`. Check the manifest count and unsupported diagnostics.
   This scanner accepts base 0x4000 only. `--jobmods DIR --out OUT` also
   lifts jobs with alternate header bases. Its broad seeds can lift data.
7. For missed jobs, wrap the raw span in a synthetic SPU ELF with its real
   load base and entry, then use `spu_lifter.py --auto-functions WRAP.elf
   --code-end END -o OUT` with evidence-based boundaries. Confirm additional
   indirect targets. A nonempty C output proves emission. Runtime parity
   also requires correct dispatch, DMA rebinding and function coverage.
8. A raw AddWorkload policy needs its exact runtime byte fingerprint,
   generated entry and image ID registered. `SPU_DUMP_MISS` can capture a
   policy the HLE scheduler skips. Job registration can use a first-16-byte
   signature or a verified code span tied to source EA.
9. Keep firmware PRX image discovery apart from confirmed thread loads.
   Use decrypted PRXs with the ELF extractor. The debug `unfself.py`
   cannot unwrap retail firmware carriers. Record hashes and exact tool
   exits, and preserve the distinction between a cache hash and SHA-256.

`run-lane.ps1` has the exact worked commands. `toolkit_check.py` records each
invocation and exit. `summarize.py` verifies hashes, extents, C outputs and the
fatal window. The most useful crash evidence is the DMA command write, its
independent size-channel write, and the data flow into that size.

## Checked by the lead (2026-11-22)

Source lane: `work/team/spu-inventory/` (Codex). Checked directly against the game program's bytes:

- The 4-byte job marker `C0 DE C0 DE` occurs exactly 28 times in the disc program, first header at file offset `0x705a80`, last at `0x7de080`; header fields read as the entry says (entry at +0x10, size at +0x14, local-store base at +0x28).
- The crash site matches: file offsets `0x716694` and `0x716698` hold `40 80 10 03` and `21 a0 0a 83`, the two instructions the emulator printed at local-store `0x11814` and `0x11818`. File `0x716698` is job `0x708e80` plus `0xd818`, and base `0x4000` plus `0xd818` is `0x11818`.
- 65 lifted C files exist in the lane's `toolkit/` folder. Nothing was written outside the lane folder.

Full table, hashes and commands: `work/team/spu-inventory/SPU-INVENTORY.md`, `run-lane.ps1`.

## Warhawk result (disc 01.01)

| What | Finding |
|---|---|
| Where the SPU code lives | Inside the main program as raw images, not ELF files: 28 job images plus a SPURS policy module (file `0x781b00`, `0x2b80` bytes, loaded at local-store `0xa00`) and one small secondary image. About 860 KB in total |
| Why the first scan saw nothing | `extract_spu_images.py` and `spu_ident.py` only look for complete SPU ELF files |
| Toolkit v0.20.0 | Emits C for all 30 images. `lift_jobmods.py --engine-elf` finds 26 of the 28 jobs by itself; the two linked at base `0x7000` need a wrapped lift; two jobs (`0x7c2c80`, `0x7de080`) still contain instruction words the lifter does not support (372 and 184 sites) |
| The emulator crash | In job `0x708e80`: it issues a memory transfer back to main memory whose size came out as `0xffff`. Where that size value comes from is not resolved |
| Firmware SPU code | The SPURS kernel and the movie and audio decoders' SPU programs come from console firmware modules, not from the game. The toolkit cannot unwrap retail firmware; ports replace these with their own implementations |
| SPURS functions used | All 13 imported functions have call sites; the game adds its own workload (the policy module) rather than using ready-made task sets |

**Same shape as Resistance (lead's reading, not yet proven by a run):** a game-supplied job-manager policy module loaded at local-store `0xa00` plus a set of job images is what the Resistance macOS port describes lifting ("the title's SPURS job-manager policy module ... lifted at local-store base 0xA00", "15 job modules lifted"). The toolkit path for this already exists.

**The 01.50 program has to be done again.** It also has 28 job headers with the same two bases, but none of the 28 job bodies is byte-identical to the disc's (788,288 bytes in total against 848,864). The method carries over; the offsets, hashes and lifted code do not.
