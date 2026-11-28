# What the other team's Warhawk port teaches (RetroRemakes port 1.2, US 1.50)

**Answer:** it does not fix our title problem, but its notes point at the likely cause of the silent music (the sound job starves for an SPU), answer the collision job's transfer-size question (keep the low 16 bits), and give the addresses of two game patches needed later for online play. Its renderer is the emulator's own, under the GPL, so there is nothing to take there.

Done 2026-11-22 by lane `work\wave4\rr-study\` (Claude Opus). The release zip was extracted as data and **nothing from it was run**. Checked by the lead: the repository and release facts (GitHub API), the documents inside the zip, and the emulator log line the study cites for the save-data cause (`run-B\RPCS3.log` line 21770: `cellSaveDataAutoLoad2` failed with `0x8002b401`). The full table with their file paths and line numbers: `work\wave4\rr-study\recommendations.tsv`. Everything below that is "theirs" is a claim read from their files, not something this project has reproduced.

## The findings that matter, in order

| # | Finding | Bears on | May we use it? |
|---|---|---|---|
| 0 | Our own toolkit bug, revealed by comparing: a missing KEY save was reported to the game as loaded, which sets the flag that starts the network flow by itself (`kb\boot-reference-0150.md`, toolkit patch 0019). Their code has the same rule; they never see it because they always start online and signed in | the title leaving by itself | our own fix |
| 1 | **The sound job starves.** The runtime answers the job manager's poll with "keep running" every time, so Warhawk's job-manager workloads hold every SPU and the sound synthesiser workload seldom runs: silence with short bursts. Their fix hands a busy SPU to a ready workload that has none. Our toolkit version has the same answer | silent menu music; sound in general | **idea only** (their file is GPL-marked); being written independently by the toolkit lane |
| 2 | **The collision job writes `0x80000010` as the size of a 16-byte transfer.** The stock runtime rejects it as a huge transfer and drops the job's result. Their fix keeps the low 16 bits of the size | the first level load | their file is MIT: idea and code reusable with credit; being done by the toolkit lane |
| 3 | Save-data callbacks: the console returns one "callback result" error (`0x8002B401`) for every error the game's callback gives | parity before the title | behaviour only; covered by patch 0019 |
| 4 | Their two game patches map to our EU program at **US address + 0x70** (three of three sites, unique matches): one skips the online usage-policy download and screen, one lets the web-login address be plain http | later, for online play | free: addresses are facts |
| 5 | The US and EU 1.50 programs are the same code shifted by `+0x70` in the regions tested; the job-manager module has the same run-time fingerprint in both | cross-referencing any US 1.50 address | free |
| 6 | Their audio output plays two blocks behind to hide late writes by the game's mixer | choppy sound, if it shows after #1 | MIT, reusable with credit |
| 7 | An early build of theirs stalled on a movie restarted without being ended; our toolkit version restarts unconditionally, so it does not apply | rules out one cause for the intro | nothing to take |
| 8 | "The RPCS3 engine" in their changelog is the emulator's own graphics code compiled into the port; their sky fix is one of its settings | where the game is fragile: sky and cloud surfaces, a graphics semaphore wait | **must not copy** (GPL-2.0) |
| 9 | They run the job-manager module through an interpreter; ours is translated and resolved | explains their poor sound | nothing to take |
| 10 | Their sign-in builds a ticket locally for their own bundled server | online with friends | idea only; a ticket made locally is the owner's decision |
| 11 | The game does its own name lookups by sending DNS queries to the address the system reports | confirms our loopback mode keeps them on the PC | MIT, for a later online mode |
| 12 | A "hosting freeze" they fixed, possibly tied to which address the game binds | hosting a Local Games match | cause unverified |
| 13 | Their bundled lobby server is third-party GPL-3.0 software with a small Warhawk change | online play later | run separately, never copied in |

## Method worth reusing

- Extract as data into an empty folder with a script that refuses absolute and `..` paths; never run their scripts.
- Make the licence map first (their notice plus in-file markers); read GPL-marked files for behaviour only.
- Diff their toolkit copy against upstream at their pin, **after normalising line endings** (without that, 600 identical files looked changed).
- Their per-game launch settings are the summary of every workaround; their date-stamped code tags name each symptom.
- Move patch addresses between regional builds by searching for the original instruction word near the address.
- **Their success can hide your bug:** compare the mode they run in (always online) with yours before comparing symptoms.


**Correction, 2026-11-22 18:46 (toolkit patch 0030):** row 1's wording "answers the poll with keep running every time" was not what our runtime did. It answered a fixed workload id 0. The job-manager module's own poll wrapper (LS `0x2BC8` calling `0x33D8`) compares the answer with its own workload id (LS `0x1DC`) and yields on any difference. So workload 0 never yielded, and every other workload, including the sound synthesiser (10), gave up its SPU at its first real poll. Read from the lifted module and shown by a test with manufactured modules (workload 1 yielded thousands of times in a short run with the old answer). Source: toolkit lane, patch 0030; the lead read the changed line and ran the tests.
