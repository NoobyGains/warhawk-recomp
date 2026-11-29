# Warhawk 01.50 indirect-call coverage

This opt-in Windows PC-recompile diagnostic records which guest indirect callsites execute and which targets the existing PPU dispatcher reaches. It passes the guest instruction address as a literal from the lifted caller. It preserves the guest LR update, branch condition, CTR and stock dispatch behavior. Each selected site is verified as a linked CTR branch against the executable guest ELF segment before instrumentation. The separate constructor descriptor control at `0x00012588` checks a callsite whose targets already appear in Ghidra.

## Reproduce the instrumented sources

Use Python 3.11 or later, Git, the privately prepared candidate-8b observer stage, the user-owned Warhawk 01.50 ELF, and the complete Ghidra `calls.tsv` from that ELF. The candidate-8b stage contains locally generated guest code, the pinned toolkit checkout, and the local port project. Follow [the observer preparation recipe](../native/README.md) to prepare that stage. The pass verifies the private inputs by SHA-256, including previously generated code, and writes a new staging directory. It leaves the inputs untouched.

```powershell
$overlay = 'D:/local/warhawk-indirect-coverage'
python -B tools/game_control/indirect/stage_coverage.py `
  --base D:/local/warhawk-observer `
  --elf D:/local/Warhawk/EBOOT-0150.elf `
  --calls D:/local/Warhawk/ghidra/calls.tsv `
  --output $overlay
python -B tools/game_control/indirect/stage_coverage.py --verify --output $overlay
```

Configure the candidate-8b port with that output's `project` as the CMake source directory, its `toolkit` for `PS3RECOMP_DIR`, and its `lifted` for `RECOMP_DIR`. Reuse the verified port build's compiler, CMake flags, and FFmpeg and SPU inputs. Add `/MAP` to the executable linker flags to verify the linked callsite operands. Keep generated source, the site manifest, and game files in private storage.

The pinned corpus has 7,918 targetless linked-CTR callsites. The pass emits `coverage-sites.tsv`, `coverage-missing.tsv`, and `coverage-inputs.json` with counts, source hashes, and placement provenance. The site map tracks both Ghidra caller and lifted fragment owner because a guest instruction may occur in more than one generated function.

## Collect and interpret one run

Set `PORT_ICALL_COVERAGE` to a new absolute local filename for an offline run. `PORT_ICALL_COVERAGE_CAP` optionally reduces the default limit of 131,072 unique rows. Stop through the game window to retain the summary written during normal process exit. Each unique row is flushed so a partial trace remains readable during boot or after an abnormal exit.

| Phase | Observed operation |
| --- | --- |
| `attempted` | The selected lifted branch entered normal indirect dispatch with `raw_target`. |
| `resolved` | Dispatch found a registered callable at `resolved_target`, including any stock target repair. |
| `invoked` | The recursion guard passed and dispatch reached the point immediately before calling the target. |
| `returned` | The selected host callable returned normally, before any queued trampoline links drained. |

Rows use schema `1` and kind `indirect_coverage`. Each retained row has `seq`, `attempt_id`, `thread_id`, `site`, `phase`, `raw_target`, and `resolved_target`. Addresses are integers. `resolved_target` is `null` for `attempted`. The process assigns `attempt_id` to every covered dispatch attempt. A row is retained once per `(site, raw_target, resolved_target, phase)`, so different retained phases for the same edge can have different attempt IDs. Use `returned` as direct invocation evidence and retain the observed stages for each edge. Pairs present only at `attempted` are candidates for investigation. The closing `indirect_coverage_summary` tracks `seen`, `written`, `duplicate`, `dropped_capacity`, and `dropped_sink` per phase. A missing footer leaves completeness unknown. A short run describes the exercised path only.

## Run the host fixtures

From an x64 developer PowerShell with `clang-cl` on `PATH`, set the source directory to this folder and run from a private scratch directory.

```powershell
$src = 'G:/Projects/warhawk-recomp/tools/game_control/indirect'
clang-cl /nologo /std:c++20 /EHsc /W4 /WX "$src/port_icall_coverage.cpp" "$src/test_coverage.cpp" /Fe:test-coverage.exe
python -B "$src/test_coverage.py" --binary (Join-Path $PWD test-coverage.exe)
```

The fixtures exercise linked and unlinked branch encodings, conditional placement, disabled and unresolved calls, accumulation of the four phases, duplicate and limit accounting, refusal to overwrite an existing trace, and the offline setting. The generation and dispatch ABI follow the [upstream PPU recompiler documentation](https://github.com/sp00nznet/ps3recomp/blob/master/docs/PPU_RECOMP.md).
