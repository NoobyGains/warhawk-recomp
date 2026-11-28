# The live progress bar in the Claude Code CLI

**Answer:** a small Claude Code mod named `project-bar` draws one row above the prompt: the project's milestones as a bar, one coloured dot per worker lane, and a Details button that opens a pane with the full list. It reads one JSON file every five seconds. The lead edits that file when something has been checked; lanes that have written their report turn blue by themselves.

Built and tested 2026-11-22 (`claude plugin validate` passed; `claude plugin test` 2 of 2 passed).

## Where things are

- Mod source: `C:\Users\David\.claude-b\dev-mods\<session id>\project-bar\` (`hooks\register.tsx`, `types\index.d.ts`, `hooks\register.test.tsx`).
- The file it reads for this project: `G:\Projects\warhawk-recomp\work\team\progress.json`.

## Using it

| Command | Effect |
|---|---|
| `/project-bar` | open the details pane |
| `/project-bar hide` / `/project-bar show` | hide or show the row |
| `/project-bar <path to another progress.json>` | follow a different project (remembered across sessions) |

## The file

```json
{
  "title": "Warhawk",
  "headline": "one line of plain status",
  "updated": "22 Nov 14:25",
  "milestones": [ { "name": "Boots to title screen", "state": "done | doing | todo" } ],
  "lanes": [ { "name": "first-lift", "worker": "Claude Opus", "state": "queued | running | reported | reviewed | failed", "doneFile": "path to the lane's report" } ]
}
```

- Bar segments: green is done, amber is in progress, grey is to do.
- Lane dots: amber running, blue reported and waiting for the lead's check, green checked, red failed, grey queued.
- A lane left as `running` shows as `reported` as soon as its `doneFile` exists. Only the lead sets `reviewed`, after checking the report, and only the lead moves a milestone to `done`.

## Traps

- A milestone turns green only on checked evidence. The bar is worthless the day it shows something that was not verified.
- The mod lives in a per-session mods folder. To keep it for every session, share or install it as a plugin (ask the lead).
- If the row says "no readable progress file", the path is wrong or the JSON is malformed; fix the file and it recovers within five seconds.
