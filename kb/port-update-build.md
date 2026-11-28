# Bringing the patched (update) program to the point the disc build reached

**Answer:** the update's program is a different link from the disc build, and it needs changes in the lift as well as at run time. On Warhawk 01.50 it took two fixes to the lift input, one file-system patch, FFmpeg for video, one renderer switch, and the SPU package for sound. Each is below with how to recognise it.

Done 2026-11-22. Lane `work\port-0150\` (Claude Opus); written by the worker, checked by the lead (screenshot, audio capture, patch headers, build settings). Full report: `work\port-0150\REPORT.md`; timeline: `status.txt` there.

## Steps that worked (ps3recomp v0.20.0, clang-cl, Ninja, `-j 4`)

1. **Read the ELF section headers first.** If data sits inside the code segment (here, the newer SDK's layout), pass the lifter `--code-end <end of the last executable section, the import stubs>`. Bad sign: lifted output many times the disc build's size with thousands of "tail-entry wrappers". Good sign: wrapper count close to the disc build's.
2. **After the function finder, look for function starts that sit right after a `bctr`** and whose first word is a small, aligned, signed number. That is an inline switch table, not a function: merge it into the previous function (`work\port-0150\tools\jt_splits.py`). Symptom if missed: a crash at run time after `unresolved indirect call -> <address>`; the lifter's `JT_DEBUG=<bctr address>` prints `bases=[]` for an affected switch.
3. **First boot on an empty hard-disk folder.** A newer installer may write `<file>.tmp` and rename it while it is still open. On Windows that needs files opened so that an open file can be renamed, and a rename that uses the same path translation as open (patch 0002). Bad sign: `.tmp` files left behind and "Rename ... failed".
4. **Lay the update on top from the package itself** (`tools\pkg_extract.py update.pkg outdir`), not from an emulator's folder: the emulator rewrites `PARAM.SFO`. Follow the overwrite flag recorded in the install log; "do not overwrite" files are kept.
5. **Boot with scripted pad input and 2-second screenshots.** An update can add boot steps: 01.50 runs its network and PlayStation Network checks at boot, before any menu, and a CIRCLE press is needed to dismiss the error and reach the Main Menu.

## Video and ghost copies (Direct3D 12)

- Build with `-DPS3RECOMP_FFMPEG_RUNTIME=ON -DPS3RECOMP_FFMPEG_INCLUDE_DIR=<include>`.
- Beside the exe go the DLLs of the major version the toolkit's headers and `docs\BUILDING.md` name. For v0.20.0 that is FFmpeg 9.0: `avcodec-63.dll`, `avutil-61.dll`, and `swresample-7.dll`, which `avcodec` imports. Use the LGPL shared build linked from ffmpeg.org (BtbN). Check the log for `[ffmpeg] libavcodec 63.x loaded`. (The web-research lane had suggested 7.1 from another port; the toolkit's own docs decide.)
- Always set `SCREEN_AS_TEX=0`. With the default, decoding works and the picture still shows black with ghost copies.
- Prove which change did what with a control run: `PS3RECOMP_FFMPEG=0` with `SCREEN_AS_TEX=0`.

## Sound without a listener

Run with `PS3_MUTE=1 AUDIO_RATE=1 AUDIO_WAV=<file>` (the file is raw 32-bit float, stereo, 48 kHz), then `tools\pcm_stats.py` for per-second peak and RMS. All zeros means silent. Bursts at the pad-press times mean interface sounds. A game whose sound runs on SPU jobs stays silent until the job-manager module is lifted and registered.

## SPU jobs

- Interpreter statistics count only interpreted steps; they cannot show that lifted code ran.
- `SPU_VERIFY_LOG=1` (patch 0004, a diagnostic) prints each lifted job region as VERIFIED or REJECTED.
- `SPU_DUMP_OVL=<dir>,<base>` dumps a job as it is streamed in, for a byte comparison against the program.

## Network at boot

- With the loopback link up from process start and PlayStation Network offline, 01.50 loops forever on its sign-in check and never reaches the menu.
- `PS3_NET_LOOPBACK=1` with `PS3_NET_LOOPBACK_LINK=<file>` (patch 0005) boots as offline while keeping sockets and web requests confined, and brings the link up when the file appears.
- 01.50 reads its network state only at boot, so a link that appears later is not noticed by Local Games. The way through is a local sign-in (`work\wave3\np-loopback\`).
- Sign-in status values, from the toolkit's `libs\network\sceNp.h`: offline -1, getting ticket 0, getting profile 1, logging in 2, online 3.

## Traps

- **The project template builds Debug (no optimisation) unless `CMAKE_BUILD_TYPE` is passed.** Frame rates from such a build are not representative (`kb\frame-rate.md`).
- PowerShell variable names are case-insensitive (`$F` is `$f`).
- The placeholder files the disc-only install writes are not written once the update is present.
- A Claude sub-agent's tooling refuses files named like reports; it returns the text and the lead saves it.
- Two lanes numbering patches independently will collide. Give one lane ownership of the series.

## Stage two additions (2026-11-22; full report `work\port-0150\REPORT-2.md`)

- **One series across lanes.** Before adding another lane's patch, apply it on a fresh pristine clone on top of the series. If it conflicts with one of your own, rebase yours, not theirs. Re-prove the whole series on a fresh clone (the diff must equal the build tree) and tell the other lanes the new numbers. After any patch that adds a firmware function, re-run `gen_hle_nids` and rebuild; the handler count goes up by one.
- **Is an SPU job running lifted, and how often?** `SPU_VERIFY_LOG=N` logs the first N verified-region checks per image; each line is one load of the job. A count per 5-second window gives a rate; a rate equal to the media frame rate (38.3 a second for 44.1 kHz MP3) means the decoder keeps up. Interpreter statistics are labelled with the workload's image; only the "entries" list credits the job itself.
- **A local sign-in is not the end of the network path.** After status "online" a game's boot can still ask for a ticket and loop on its failure. Trace the return addresses of the ticket and callback calls (`PS3_HLE_TRACE`) to see which branch of the login code runs.
- **Compare boot screens with the emulator at the same network settings before reading the game's code.** Here the comparison found the cause in one step (`kb\boot-reference-0150.md`), while leads inside the game's intro code did not.
- The series stood at 0001 to 0009 at the end of stage two; patches from 0008 come from the toolkit lane `work\wave4\imports-fix\`.
