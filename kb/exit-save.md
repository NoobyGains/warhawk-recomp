# Exit and save: the first native save

**Answer (2026-11-22, 19:36): works.** Closing the game window at the Main Menu now lets the game shut down properly and write its save, with toolkit patch 0031. Before it, no native save had ever been written.

## What happens (integration run 78, read by the lead from the log and the files)

1. The window closes; the exit request goes to the game's system callback, which returns within 15 ms.
2. Nobody walks the graphics command queue for 100 ms (the window is gone), so the quit service takes over: the graphics backend is detached, nothing is drawn or presented, and the queue keeps being drained so the labels and flips the game waits for still complete.
3. The game stops its sound system ("SCREAM: Sound system stopped"), then calls `cellSaveDataAutoSave2('BCES00008-AUTO-')` as a new save, and exits by itself 2.3 s after the window closed. (The emulator took 2.4 to 4.6 s.)
4. On disk, under the working folder: `gamedata\dev_hdd0\home\00000001\savedata\BCES00008-AUTO-\` with `WHPREF` (65,536 bytes, the settings), `FAV-SERV` (684), `ROT-LST` (1,684), `PARAM.SFO`, `PARAM.PFD`, `ICON0.PNG`, `PIC1.PNG`.

## Things to know

- **Saves live under the game's working folder**, in `gamedata\dev_hdd0\...`, not under the folder given as the hard disk (`PS3_HDD0_ROOT`). A save placed in the hard-disk folder is not found.
- The cause had been read from code only (the game's main thread waiting on graphics after the window was gone); the run confirms it.
- `PS3_QUIT_GRACE_MS` now defaults to 10 s; a game that never exits keeps its process that long after the window closes.
- The integration lane keeps its runs as first boots: the save from run 78 is kept at `work\port-0150\tmp\saves-aside\native-run78`.

## Not yet checked

That the game loads this save on the next start and keeps a changed setting (the round trip), and that the file set matches the emulator's save.
