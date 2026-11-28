# Build a PS3 boot oracle from saved RPCS3 logs

Use this when a port needs boot milestones and you already have emulator logs and screenshots.

1. Pick the richest run as the reference. Preserve its file order across threads and keep each run's elapsed clock independent.
2. Work from the lane directory. Set TEMP and TMP to a lane-local directory. Run Python with -B.
3. Run the extractor and compare tool.

```powershell
New-Item -ItemType Directory -Force .\tmp | Out-Null
$env:TEMP = Join-Path $PWD 'tmp'
$env:TMP = $env:TEMP
python -B .\parse_oracle.py
python -B .\compare_run.py --self-test
python -B .\compare_run.py .\boot-trace.tsv .\candidate.log --regex 'CALL\s+(?P<function>\w+)'
```

For another game, update INPUT, NAMES and the documentary phase boundaries in parse_oracle.py to match that game's artifacts. Adapt the comparator pattern to the candidate's actual entry records. The regex prefers the named function capture, then the first capture, then the entire match.

- Inventory channels and levels per run first. RPCS3 records can include T for trace and U for TODO. A verbose and a quiet run can show different apparent coverage of the same behavior.
- Stream by line number. Separate guest entries from symbol imports, exports, host events, paired diagnostics, named errors and untimed TTY. Keep exact source lines for every reported call or milestone.
- Use the final cumulative LV2 snapshot for syscall totals when available. Earlier snapshots show that a syscall had executed by then. They do not give the first-call order. Internal HLE calls can share the same function name with an LV2 entry and affect the raw entry count.
- Pair returned errors and creation metadata to the same thread and operation. Confirm successful open from its descriptor record. Preserve unknown results. An observed mount or matching relative path gives evidence of access or a possible retry, with disc inventory unverified.
- Use original screenshot-save paths to tie visual states to log clocks. File times can link copied captures. A capture shows a state by that time, while the exact transition time and first flip require direct evidence.
- A good extraction pairs every explicit create request and result in representative cases, retains both a positive open and an ENOENT case, reproduces recorded totals, and does not count module symbols as runtime calls.
- The first absent function is a coverage gap. Read it alongside the last function seen, the furthest oracle sequence reached and the covered prefix. Investigate log visibility and branch differences before treating it as a failure point.

## Checked by the lead (2026-11-22)

Source lane: `work/team/boot-oracle/` (Codex). Four of its cited log lines were opened and match; its self-test passes when re-run; the comparison tool was run on two real logs. Tables and scripts stay in the lane folder: `boot-trace.tsv`, `files.tsv`, `threads.tsv`, `modules.tsv`, `BOOT-ORACLE.md`, `parse_oracle.py`, `compare_run.py`.

Working comparison command for an RPCS3 log (the pattern that matches RPCS3's `channel: function(` lines):

```powershell
python -B .\compare_run.py .\boot-trace.tsv <some RPCS3.log> --regex ': (?P<function>\w+)\('
```

Limits found while checking:

- Run against the very log it was built from, the tool still reports one function as absent (`sys_mutex_unlock`). Some functions are known only from the emulator's cumulative counters, not from a log line, so "first absent function" can be a logging gap. Read the "furthest reached" line as well before calling anything a failure.
- The native port's log format is not known yet; the `--regex` has to be written once the first-lift lane shows what a port log line looks like.
- `verification.txt` in the lane is UTF-16 (written by a PowerShell redirect); read it with that encoding.

## What the timeline says about Warhawk (disc 01.01, RPCS3 0.0.43, from `disc-island-outpost-probe.log`)

| When | What | Log lines |
|---|---|---|
| 4.0 s | first game call; graphics set-up with two 1280x720 display buffers follows at 4.08 s | 12941, 16026 to 16054 |
| 4.3 s | game-data check; on a clean first boot the game copies files from disc to hard disk, listed in `install.txt` | 17163 to 17428 |
| 5.3 s | SPURS starts: one group of six SPU threads (`CellSpursKernelGroup`, priority 50) | 17431 to 17446 |
| 5.3 to 10 s | file-streaming workers, pad, save, network polling, audio | 17562 to 18362 |
| 10.2 s | opens `movies/clouds_avc_ac3.avi` and starts the video decoder (`cellVdec`): **a movie decoder is on the boot path** | 20189 to 20599 |
| 12.4 s | first logo visible | 22514 |
| about 35 s | main menu | 26148 |
| 53.7 s onward | local-game set-up uses the network layer even for a local match | 33339 onward |
| 2:08 | level load begins (`levels/multi/multi02.psarc` lookup) | 68111 |
| 2:09 | the six SPURS threads end (the known crash on these emulator settings) | 76205 to 83564 |

91 distinct firmware functions appear with a first-call order; 31 more are known only from counters.
