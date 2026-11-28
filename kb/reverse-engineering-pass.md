# Whole-program reverse-engineering pass (01.50)

**Status (2026-11-23).** The decompiler covers all 22,217 functions, including 282 firmware import stubs. The reading pass describes the other 21,935 functions, and all 135 reading packs passed their sample checks. The merged inventory names all 591 virtual tables. See the [handoff](../HANDOFF.md) and the local `work/re/full-pass/coverage.json` for the current counters.

## Why it exists

Until 22 November only targeted reverse-engineering had been done: the parts that broke were read closely. The owner asked twice whether the game had been reverse-engineered in full; it had not, and the REA tool had never been run over it. The pass paid for itself the same evening: two picture faults that had resisted five theories were found from it (see [picture-faults-2026-11-22.md](picture-faults-2026-11-22.md)).

## The counters and how each was checked

| Counter | State | How the lead checked it |
|---|---|---|
| A. decompiled by a real decompiler | 22,217 of 22,217 | counted the files; empty failure list; pack headers add up with no address twice; pseudo-C read for samples |
| B. inventoried | 22,659 rows | row kinds counted: 21,911 functions, 358 continuation ranges (24 called directly and decompiled on their own), 282 firmware stubs, 108 data |
| C. placed in a subsystem with high or medium confidence | 20,074 of 22,217 | read from the coverage file after the class closeout |
| D. read and described | 21,935 descriptive rows and 282 named firmware import stubs | counted `functions.tsv` and `merged-names.tsv` (one row per decompiled function) |
| E. sample-checked by a different model | 135 of 135 packs (124 + 11 errata), all pass | check log read; one "wrong" verdict audited against the code (the checker was right) |
| F. SPU programs | 30 embedded images inventoried, plus five firmware modules. DynamicGamma, the cloth data path and three occlusion jobs have instruction-level input and output evidence. | Image hashes checked against the executable. The [depth and occlusion DMA audit](../work/re/full-pass/spu/jobs/depth-occlusion-dma.md) traces each source and destination to its transfer. |
| G. structure | spine v2 (175 rows), render-frame map, 3 lane dives, 18 Codex deep dives | evidence columns counted; claims re-read in the pseudo-C; each Codex dive checked on five claims (90 claims: 82 right, 5 partly, 3 unconfirmed, 0 wrong; corrections written into the dives) |
| H. classes and data | 591 of 591 virtual tables named, including the 15 late discoveries. The data inventory has 69,142 cross-referenced addresses. | 131 high, 388 medium and 72 low-confidence class labels in `classes.tsv`; the hierarchy check preserves constructor-backed relationships and rejects circular base inferences |

Names by effective confidence: **high 1,577, medium 15,855, low 4,503**. "Low" means a mechanical description whose role is not determined. A name counts as high only when its evidence quotes a string, names a firmware import or a known library routine, or shows the destructor shape; 1,965 reader "high" ratings were counted as medium under that rule. Sample check totals: 1,340 rows judged, 919 right, 417 weak, 4 wrong (re-decided).

## How it was done (reusable; scripts are in `work/re/full-pass/`)

1. **Decompile everything** (`decomp/`, scripts in `decomp/scripts/`). The REA tool on this PC refuses PowerPC ("Windows Ghidra P0 accepts native PE, DOS MZ, and explicitly selected raw 6502 targets only"), so Ghidra 12.2 was driven directly, headless, with Java 25, language `PowerPC:BE:64:A2ALT-32addr` and the stock ELF loader (it reads the PS3's 8-byte function descriptors). A seed script supplies what Ghidra cannot know: function bodies and names from the recompiler's table, the 282 import stubs as thunks, the table-of-contents register fixed over all code and kept across calls (a calling convention stored in the project, the shared install untouched), four data sections marked read-only so loads fold to strings and functions. Quality rounds: 54 switch tables recovered, 204 firmware prototypes, vector returns, and parameter lists for 1,111 callees after a fault was found that had deleted real code as "unreachable" (a stack address passed to a callee with unknown parameters). 22,217 of 22,217 with 0 failures; a full run takes about 4 minutes.
2. **Cut into packs** of about 160 neighbouring functions (124 packs) with what is known in front of each function. The lead keeps a frozen copy (`reading/packs-frozen/`); functions whose text changed materially afterwards were re-read as errata packs (201 to 205, 211 to 216: 1,289 functions).
3. **Readers** fill one row per function from one brief (`reading/BRIEF.md`): name, kind (real or mechanical), purpose, confidence, evidence, subsystem, notes. A pilot compared three readers on one pack. A mechanical checker (`validate_pack.py`) rejects incomplete or malformed output; a rejected pack is retried once with the reasons.
4. **Independent check** (`check_packs.py`, `CHECK-BRIEF.md`): a different model judges ten sampled rows per pack against the code, half from the rows marked high; wrong rows are not merged; more than one wrong in ten sends the pack back.
5. **Merge** (`merge_reading.py`, only the inventory lane runs it): never overwrites a name of higher confidence; the evidence rule for "high"; errata replace earlier readings; aliases kept; disagreements listed.
6. **Deep dives** by topic as parallel streams (`dives/codex/DIVE-BRIEF.md`, `topics.tsv`), each claim marked code, data or inferred, each dive checked on five claims.
7. **Arbiters** (`ARBITER-BRIEF.md`) read the code and decide where a pack reader and a dive analyst named a function differently (430 cases: neither side was systematically right: 246 to 175, 9 new names).
8. **Class namers** (`CLASSNAMER-BRIEF.md`) name each virtual table from its methods' purposes, base and constructors; methods are then renamed from `vtbl_X::Method` to `Class::Method` where the class is medium or better (3,285 renames).
9. **Names back into Ghidra** (`run_all.ps1 -RefreshTable`) so every function shows the real names of what it calls.

Engines and cost: Gemini readers for the first 16 packs (their 5-hour allowance on both accounts was emptied in 15 minutes by ten parallel jobs; Argon's weekly allowance by about eight), then Codex for everything else: 16 readers at once, about 2 to 5 minutes and 50 to 165 thousand tokens a pack; the whole pass with checks, dives, arbiters and namers took Codex's weekly figure from 52% to 60%.

## Facts about the game established on the way (each read from code; see the dives)

- Frame order (`spine/`): RTApp::frame at 0x003C1C90; the game waits for the SPU job lists at the end of the frame and only then releases its draw commands (one put store, in the buffer swap).
- A built-in option `/lockupdate` gives a fixed 1/60 step; most gameplay is time-based; the frame-counted exceptions are listed (`dives/codex/dive-frame-rate.md`, 539 classified sites).
- The only pad reader is 0x00141FB0, with a built-in input recording layer; look input at 0x002F44D8 (dead zone on pitch, power curve on both axes).
- Mode scripts (`.tvm3`, all 488 decode exactly) describe the level layout; the rules are native code; 399 script natives are bound by number.
- Network: 104 message codes mapped to handlers, fixed-size messages, payload layouts for the main ones; one receive handler indexes the player array without a bound (guard before accepting outside traffic).
- SPU jobs write draw commands into holes reserved in the game's command buffer (skinner, mesh trimmer); the brightness job's inputs, outputs and limits are proven.
- Each source file has its own data pool reached through the table of contents; 166 original file paths survive there.

## A caveat found in use

The decompiler's parameter lists are its own inference. When a run-time hook was written from the pseudo-C of two functions, the argument registers it implied were wrong (the text routine reads its string from r5, not r7; the subdivision routine its record from r6, not r3) and a whole logging run was invalid (integration run 113; corrected in run 114). Before hooking a function or reading its arguments at run time, take the register roles from the recompiler's lifted C for that address (`work/port-0150/lifted/`), not from the pseudo-C's parameter order.

## What remains

- The read/write split per region for the SPU jobs not yet proven.
- 2,143 functions still have low-confidence subsystem placements.

## Rules that apply

Decompiled code is game code: it stays in `work/re/full-pass/decomp/` and the reader folders on this PC and never enters git or this knowledge base. Static analysis only for this pass.
