# Match PS3 PPU functions across builds

Compare logical code entries across two big-endian PS3 ELFs. Produce scored address pairs, retain provenance for transferred names, and account for unmatched entries on each side.

## Reproduce

From the lane folder with Python 3 on Windows, use the existing ELFs, phase-0 function lists and imports, and both builds’ naming outputs. The latter should include `names.json`, `names.tsv`, `tmp/refs.json`, `tmp/strings.tsv` and `tmp/strrefs.tsv`. Set the input layout in `run_twins.py` when adapting to another project.

```powershell
$env:TEMP = Join-Path $PWD 'tmp'
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Force -Path $env:TEMP | Out-Null
$env:PYTHONHASHSEED = '0'
python -B -u run_twins.py *> tmp/run.log
python -B publish_twins.py
python -B verify_twins.py
```

Run each step only after the preceding one succeeds. The verifier contains CRT expectations for the inputs used here. Replace them with independently checked entry addresses when adapting the lane.

## Method and traps

1. Reuse the function-discovery list, raw OPD descriptors, TOC cross-references and import lists. Correlate stubs by unique `(library, NID)`. Group continuation ranges before computing fingerprints and reject non-executable ranges. A merged load segment can contain code, read-only data and SPU images.
2. Recover startup from the ELF entry descriptor and verified `.init` and `.fini` calls. Section names may be unavailable. Check section bounds and disassemble the actual call targets. Either small section can have more than one call.
3. Seed with unique cross-build string references, import wrappers and startup. Use RTTI, vtable shape and aligned slots for more seeds. Check that each shared string has a unique logical referrer on each side.
4. Compare opcode and bigram counts, non-address constants, control-flow shape and size. Align direct call sequences through confirmed neighbors and use reverse edges and reciprocal best candidates. Keep score, pass and evidence per row. Relative order helps within a bounded anchored window.
5. Inspect multiple OPDs pointing at one body. A masked digest can collapse short unrelated functions, and duplicate descriptors alone establish aliases within one build. Require call or vtable context before suggesting a cross-build folded donor.
6. Use import table set differences for definite added or removed stubs. Keep other unmatched entries unresolved unless there is direct evidence of a build-specific body. Build-only strings, sparse local anchors and caller size changes can guide a closer inspection.
7. Transfer eligible labels only after checking the pair across both runs. Keep the native target record at occupied addresses. Preserve the source address and score, and regenerate any address suffix in a source-file tag.

## Checks

- Hold out the naming evidence before scoring accuracy. Mask all strings matching the test tokens and disable direct wrapper and thread seeds. For wrapper evaluation, document that firmware anchors and import edges remain available.
- Report agreement against all unambiguous references and against assigned references. Show misses and conflicts separately, and keep ambiguous references out of the denominator.
- Verify that destination addresses are unique among primary pairs, all source and target logical entries are accounted for, and every carried record joins to a high-confidence pair. Compare both native maps entry by entry and check identifiers and lifter-compatible labels.
- Confidence tiers are heuristic. Report their evidence and the sample size alongside the measured agreement.

## Checked by the lead (2026-11-22)

Source lane: `work/re/twin-names/` (started by Gemini, finished by Codex offline). Its own accuracy figure: with the reference names withheld, the matcher recovered 45 of 48 known pairs (93.75%), no conflicting assignments.

My independent test, on 300 random matched pairs at each confidence level against the same pairs shuffled: the mix of instructions in a function and its claimed twin is almost identical (median similarity 0.987 for high, 0.979 for medium, 0.959 for low confidence) while shuffled pairs score about 0.67, and 275 of 300 high-confidence pairs score above 0.95 against 0 of 300 shuffled. Function sizes differ by a median of 4 to 11 percent. A trap worth recording: my first test compared the two functions instruction by instruction and "failed" 36 of 40 pairs, because a newer compiler reorders and reselects instructions; identical code is the wrong test for twins across two compilers.

## Result for Warhawk

| | Count |
|---|---|
| Functions matched one-to-one between the disc build and 01.50 | 14,195 (64% of the 01.50 program): 2,948 high, 7,401 medium, 3,846 low confidence |
| Names carried into the lifter's name map (high confidence only) | 8 function names and 16 source-file tags: `work/re/twin-names/names-0150-merged.json` |
| Further tentative names, carried by the lead from medium-confidence twins | in `work/re/names-0150-tentative.tsv` (for people and agents reading a crash, not fed to the lifter) |
| Not matched | about 8,000 01.50 functions; 39 are new firmware-call stubs, the rest undecided |

The main value is the pair table itself (`twins.tsv`): anything learned about a function in the disc build, where there is more text and a first lifted build to read, can be looked up in 01.50, and the reverse.
