# How the agent team is organised

**Answer:** one lead (the Claude main session) writes a brief file per lane, starts one worker per lane, and checks every report against its evidence before anything is believed or added to the knowledge base. Builds stay in one lane; analysis lanes run in parallel beside it.

## Lanes started 2026-11-22

| Lane | Worker | Folder | Job |
|---|---|---|---|
| first-lift | Claude Opus (high effort) | `work\first-lift\` | Lift, build and start the real game program; report how far it boots. The only lane allowed to compile |
| target-0150 | Claude Sonnet | `work\team\target-0150\` | Obtain and measure the 01.50 program; private emulator copy |
| boot-oracle | Codex (Sol, medium) | `work\team\boot-oracle\` | Reference boot timeline from the emulator logs already on disk |
| spu-inventory | Codex (Sol, medium) | `work\team\spu-inventory\` | Where the SPU code lives and what the toolkit needs for it |
| borrow-map | Codex (Sol, medium) | `work\team\borrow-map\` | What to take from the Resistance PC port |

| game-data | Antigravity, Gemini 4 Neon high (first account) | `work\team\game-data\` | What is inside the game's data archives and what the game needs from the file system |
| function-names | Antigravity, Claude Sonnet 5.5 high (second account) | `work\team\function-names\` | Names for the game's functions, with evidence, so crashes are readable |
| online-research | Antigravity, Gemini 4 Argon high (second account) | `work\team\online-research\` | What LAN play and fan-server play would take |

Shared rules for every worker: `work\team\TEAM-RULES.md`. Each lane has its own `BRIEF.md` and hands back `REPORT.md` plus `KB-ENTRY.md`.

## Why this split

- The path to a booting game is one chain (lift, build, run, fix the first blocker, repeat). More agents do not shorten a chain. They shorten what comes after it, by having the reference timeline, the SPU map, the list of ready-made fixes and the real target build waiting when the first boot result arrives.
- Once the game reaches its first frame, the work does split: renderer, SPU jobs, audio, input, the PC shell. That is when the team widens.
- Memory decides the width: at most two lanes that compile at the same time on this PC, each at `-j 4`; any number of light analysis lanes.

## Starting a Codex worker (checked 2026-11-22, codex-cli 0.171.0)

```bash
cd "<lane folder>" && codex exec -C "<lane folder, Windows path>" -s workspace-write --skip-git-repo-check \
  -o "<lane folder>\LAST-MESSAGE.md" \
  "You are one worker on one lane of a team. Read your brief at <lane folder>\BRIEF.md and the team rules file it points to, then carry out the lane completely and write the deliverables it lists into your lane folder. Do not start sub-agents. Write only inside your lane folder." \
  > codex-run.log 2>&1
```

- Uses the normal user configuration (model `gpt-6.2-sol`, medium effort). Do not add `--ignore-user-config`: on Windows that combination rejected every command.
- `-s workspace-write` lets the worker write only in its own folder and read elsewhere. A ten-second smoke test (write a file, run Python, read a project file) passed before the lanes were started.
- **No network inside the sandbox.** Download anything a Codex lane needs before starting it (the Resistance source was cloned by the lead first).
- The smoke test alone cost about 35,000 tokens of fixed overhead, so do not use a Codex worker for a job smaller than that.
- Run each worker as its own background command so the lead is told when it exits; the final message lands in `LAST-MESSAGE.md`.
- Quota before launch: Codex weekly use 0%, five-hour window 45% (from the fleet quota tool).

## Starting an Antigravity worker (checked 2026-11-22)

```bash
cd "<lane folder>" && agy-delegate -m <exact model name> -d "<lane folder, Windows path>" --yolo --timeout 90m \
  "You are one worker on one lane of a team. Read your brief at <lane folder>\BRIEF.md and the team rules file it points to, then carry out the lane ... Write only inside your lane folder." \
  > agy-run.log 2>&1
```

- Run it as a background command (not `agy-job start`, which detaches and gives no completion notice).
- Exact model names come from `agy models`. On 2026-11-22 the list had Gemini 4 Neon, Argon, Hydrogen, 3.8 Flash, Claude Sonnet 5.5 and Opus 5.5; **Gemini 4 Carbon was no longer listed** and "Orchestrator (Neon)" had replaced "Orchestrator (Carbon)". Check the list before choosing; do not trust an older table.
- **Second account:** put a folder holding an `agy` launcher that adds `--app_data_dir=antigravity-cli-b` at the front of `PATH` for that one command: `PATH="/d/tmp/agy-b-shim:$PATH" agy-delegate ...`. The folder `D:\tmp\agy-b-shim\` holds `agy` (for Git Bash) and `agy.cmd` (its Windows twin). `--print-command` shows the resolved command without running it.
- Antigravity workers run without a sandbox and with network access, so the brief must state the folder rule and the no-upload rule, and the lead checks afterwards that nothing outside the lane folder changed:
  `find <project> -newermt "<start time>" -type f -not -path "*/work/team/*" -not -path "*/work/first-lift/*" -not -path "*/.git/*"`.
- **Claude models through Antigravity are a small, shared-feeling pool: check before relying on them.** On 2026-11-22 one Sonnet 5.5 job on the second account ran 11 minutes (391K tokens plus 6.6M cached reads) and stopped with "Individual quota reached", reset in about 90 hours. A restart on the first account stopped after 6 seconds with the same message and the same reset time, although the quota file had shown that pool as full. So treat the quota file's Claude figure as unreliable, test with a one-line prompt first (`agy-delegate -m claude-sonnet-5-5-high "reply OK"`), and plan analysis lanes on Gemini models. The stopped lane's files were intact; it was restarted on Gemini 4 Neon with a short continuation brief ("an earlier worker did X; do not redo it").
- At most two Claude Sonnet jobs per Antigravity account (that pool empties fast). Exit code 10 means the pool is empty: move the lane to another model or account, do not retry.

## Checking a lane's report (lead)

1. Open the evidence the report cites (file and line, or the saved command output) for its three most important claims. A claim with no evidence is not accepted.
2. Re-run one of its scripts on the real input.
3. Codex findings in particular are treated as unproven until checked: independent testers report that the current Codex models often miss blockers such as missing files, so look first for a step that silently did nothing.
4. Only then copy the lane's `KB-ENTRY.md`, corrected where needed, into `kb\`.
