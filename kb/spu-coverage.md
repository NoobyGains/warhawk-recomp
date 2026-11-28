# SPU job code: how much is translated, what still falls back, and the collision write-back

**Answer:** a second SPU package (`lifted-v2`) covers 748 more entry points across the job-manager module and the 28 job images, including the sound-synthesis callbacks that were running in the interpreter on the menu. It is checked statically only: it has not been compiled or run yet. The collision job's result write-back was already translated; whether its transfer size is accepted at run time is the open question for the first level load.

Done 2026-11-22 by lane `work\wave4\spu-coverage\` (Codex, lift scripts only, no compiler). Checked by the lead: ran the lane's `verify-v2.py` (all five checks pass: 30 source pairs, 28 registrations, the MP3 decoder and the secondary image byte-identical to the first package, +748 entries, no new unresolved stubs). Table: `coverage.tsv`. How to integrate and what to count: `READY.md` there.

## What was falling back on the menu, and why

- **`[spu-smc] ... not in the microstep set`**: the runtime's tiny live-memory stepper met an ordinary instruction outside its subset and handed over to the full interpreter. The result should be the same; the cost is speed. The hot ones (about 18,000, 9,000 and 8,500 calls in a 55-second run) were callbacks of the sound synthesiser, image 226, at local-store `0xF458`, `0xFF20`, `0x11B00`, `0x12B00`.
- **Cause in the lifter:** the game's SPU jobs are linked so that their function pointers are already final local-store addresses (the SDK start-up code computes a relocation delta, which is zero here). The lifter's scanner added the load base again when it recognised that pattern, and did not follow the start-up code's constructor tables. So code reachable only through constructors or callback tables was missed. Lifter fix: patch file `0020` in the lane (its Python regression test fails before and passes after).
- **Not the same thing:** `branched into unlifted LS` and `BRANCH-TO-0 unresolved` are the paths that can end a job, not just slow it. They did not appear in the menu runs. Watch for them at level load.
- Two addresses in the job-manager module that had been translated as code are data it modifies (`0x1340`, `0x14C0`); v2 removes them.

## The collision job (image 203, file offset `0x70E500`)

- Its result write-back is at local-store `0xFA58`; the length is computed at `0xFA4C` as `((arg8 + 16) & ~15) + 64 × result count`.
- In this morning's emulator capture the argument was `0x8000000F`, which makes the length `0x80000010 + 64n`: bit 31 set. The toolkit's runtime rejects any single transfer above 16 KB, so with that argument the result would be dropped natively too.
- **Unknown:** whether that argument is what the game really passes (the capture came from the emulator setting that is known to break this game), and what real hardware does with bit 31 in the size. Do not mask it on a guess. Diagnostic patch `0022` in the lane logs the raw size at that code address; patch `0021` logs each job image the first time its translated code is actually entered.

## To integrate (integration lane only; one change per run)

- Configure with `-DSPU_DIR=<lane>\lifted-v2` (same layout, same image ids 200 to 227, job-manager module still image 2).
- Menu check: button sounds still present; the three hot interpreter entries of image 226 gone from `SPU_INTERP_STATS`; no `REJECTED` line from `SPU_VERIFY_LOG` for any image that runs.
- Level-load check: image 203 verified and entered; the logged size of its write-back; any `[mfc] REJECTED` line.
- `summarize-spu-log.py <old log> <new log>` in the lane compares two runs.

## Limits

Patches `0021` and `0022` are uncompiled. No fallback is claimed gone until a game run shows it. Jobs that have not run yet (25 of 28) are covered on paper only.


## Does the translated SPU code compute what a real SPU computes? (static audit, 2026-11-22, lane `work\wave4\spu-semantics\`, Codex)

Read from code only; nothing was compiled or run, and the lead has read the result but verified none of it. Tables: `opcodes.tsv` (154 instruction mnemonics used across the job-manager module and the 28 jobs, with where the lifter and the interpreter implement each) and `differences.tsv` (55 test vectors).

- **Good news:** for the ordinary arithmetic, logic, shift, select, shuffle and floating-point instructions the lifter and the interpreter agree with each other on the cases examined. No mistranslated arithmetic instruction was found.
- **The collision job's size is by design.** The high bit in its transfer length is a mode flag that the PPU side packs into the job's argument on purpose (`0x8000000F` with zero results gives `0x80000010`). Both of the toolkit's execution paths carry it through unchanged. So the fix belongs in the size channel (keep the low 16 bits: toolkit patch 0029), not in the job.
- **Where the two execution paths differ from each other** (matters only when code falls back to the interpreter or the small live stepper): the lifter emits a memory fence for the three synchronise instructions and both fallback paths skip it; the small stepper writes a branch-and-link return address into all four lanes of the link register instead of one; an indirect branch target with low bits set is aligned by the fallback paths but reaches the lifted dispatcher unaligned; stop and halt record slightly different metadata.
- **Where both differ from the documented processor** (approximations in the transfer engine): sizes 3, 5, 6, 7 and 9 to 15 are accepted; alignment is only partly checked; a malformed command is reported as complete instead of raising an error; a list whose byte length is not a multiple of 8 is floored; a bad list element is skipped; two lists on the same tag share one stall slot; the tag-status channel can be read before its result exists and is not consumed by the read. The floating-point status register is not modelled (always reads zero) and the double-precision rounding mode is ignored.
- **What to do with it:** the test vectors go to the toolkit lane to be compiled into tests after the scheduling patch. The ones that could matter for Warhawk are those the job-manager module exercises: list transfers with stall-and-notify, and the tag-status reads. The rest are faults a correct game never triggers.
