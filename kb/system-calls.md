# The system calls the game makes directly, and how the toolkit answers them

**Answer:** besides its 282 imported firmware functions, the 01.50 program makes 541 direct system calls using 69 different call numbers (threads, locks, event queues, timers, memory mapping, files, the graphics context). The toolkit has real handlers for most. Six numbers have no handler and are answered with a silent success that writes nothing. The audit found no system call that explains a fault by itself, but ranks ten differences to check, the first being the graphics memory remap that happens at level load.

Done 2026-11-22 by lane `work\wave4\lv2-coverage\` (Codex; static reading plus the emulator's logs; no runs). **Read by the lead, not verified.** Tables: `syscalls.tsv` (every number with its call sites, where the real game uses it, the toolkit's handler and a verdict), `level-first-seen.tsv` (the ordered calls of a level load), `stages.tsv`.

## Where the gaps are

- Toolkit status over the 127 inventory rows (some rows are firmware-internal calls seen only in the emulator's log): implemented 47, implemented with a noted difference 37, missing a direct handler 26 (most of those are made only inside firmware modules that the native build replaces, not by the game), equivalent handled at the firmware-function level 9, stand-ins 7.
- **Six numbers the game itself can call have no handler:** the lifted dispatcher returns success without writing any output. The one on a level-load path is the file-control call the game's own wrapper makes (number 817, wrapper at `0x4B9F20`); whether the native load reaches it is not known yet.

## The ten differences ranked for a level load (all inferred)

1. **Graphics memory remap and unmap.** At level load the game remaps graphics memory. In the toolkit the direct unmap clears a lookup table but leaves an active record, while the firmware-function route keeps its own records. Possible symptom: white or wrong geometry under a live interface. (This is a candidate for the white scene seen on the first native load; unproven.)
2. Event delivery when queue or port numbers are reused.
3. SPU job completion signalling without a new thread group.
4. The file-control wrapper with no handler (above).
5. Fixed memory mapping: backing zeroed on map, no unmap or free bookkeeping (a problem for a second level load).
6. File reads from the packed archives: sequences and host errors.
7. Short receive timeouts and forced queue destruction.
8. Address reservation and search-and-map arguments.
9. Thread create, exit and join ordering.
10. Short sleeps scheduled by Windows.

## Facts worth having

- The emulator's count of 272 file-control calls during a match load is really 136 calls plus a diagnostic line each.
- On the first native Training load both audio worker threads started and the graphics remap happened before the spawn map appeared.
- Quiet calls in the emulator log have counts but no arguments or results; three call names are inferred.
