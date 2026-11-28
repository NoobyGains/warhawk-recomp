# KB: Inventorying a PS3 Game's Data & Filesystem for a Static Recomp Port

## Goal
Map every disc/HDD0 file by magic bytes, list archive TOCs without bulk-extracting, identify codecs/shaders/fonts/configs, and trace real runtime filesystem & savedata behavior from emulator logs.

## Steps & Commands That Worked (Windows PowerShell, Python 3.13, `-B`)
1. **Magic-byte file census** (never trust extensions — `PS3LOGO.DAT` is PNG, `.avi` may be silent H.264, `.mp3` may lack ID3 tags):
   ```powershell
   python -B census.py <PS3_GAME_dir> disc-files.tsv
   python -B census.py <dev_hdd0\game\TITLEID> hdd0-files.tsv
   python -B census.py <dev_hdd0\home\00000001\savedata\SLOT> savedata-files.tsv
   ```
2. **PSARC TOC + in-memory header probe** (`psarc_inspect.py` reads the 32-byte big-endian `PSAR` header, 30-byte TOC entries with 40-bit sizes/offsets, `zlengths` width from `block_size`, entry-0 manifest, and first 16 bytes of each member in memory — zero extraction to disk):
   ```powershell
   python -B psarc_inspect.py --probe-headers <path\to\archive.psarc> toc.tsv
   ```
   Verify `toc_length + sum(comp_size) == file_size` and check for nested `PSAR` headers.
3. **Header-only media & metadata inspection** (`inspect_disc_formats.py`, `analyze_psarc_formats.py`):
   - `PARAM.SFO` (`\0PSF`, little-endian): compare disc (`DG`), HDD0 (`GD`), and save (`SD`).
   - Movies: check both `PAMF` and `RIFF/AVI` (`avih`, `strh`, `strf`); confirm actual stream count & codecs.
   - Audio: inspect `RIFF/WAVE` (`fmt ` + `0xFFFE` subformat GUID), raw MPEG sync bytes (`0xFF 0xFB`), Sony `XVAG` (`fmat` codec ID: `0x06`=PS-ADPCM, `0x08`=MPEG, `0x09`=ATRAC9), and Sony SCREAM `.bnk` (`v=3`, `klBS @ 0x20`, `table2` `0x0100` grain subinfo -> `table3` `+0x0e` flags: `0x80`=PCM16BE else PS-ADPCM).
   - Shaders: test standard `CgBinaryProgram` (`0x00001b5c`/`0x00001b5d`) first; if absent, inspect compact RSX microcode headers (`ucode_off + ucode_size == filesize` and RSX VP/FP end-bit).
4. **Runtime FS & savedata trace from RPCS3 logs** (`analyze_logs.py`):
   Compare a **clean-HDD0 first-boot log** against an **installed boot + level-load log**. Parse `sys_fs`, `cellGame`, `cellSaveData`, `cellSysmodule`, `sys_tty`, `cellVdec`, `cellAudio`, and `RSX: Add program`.

## Traps Hit & How to Avoid Them
- **Misleading extensions & filenames:** `PS3LOGO.DAT` is PNG; `clouds_avc_ac3.avi` has no AC-3 audio stream; `.twk` text files end with a single `0x00` NUL byte (breaks naive pure-ASCII checks).
- **Stripped shaders & missing scene shaders:** Archive shaders may be a custom RSX wrapper rather than `CgBinaryProgram` and cover only post-FX/UI while world shaders live inside encrypted `EBOOT.BIN`.
- **Hidden system font dependency:** Even games with custom bitmap font atlases can still load `libfontFT.sprx` and `/dev_flash/data/font/*.TTF` at boot.
- **RSX FP end-bit + inline constants:** In NV47 FP ucode, `end_bit` (`byte[1] & 1`) sits on the *second-to-last* 16-byte slot whenever the final instruction uses an inline 128-bit float constant.
- **RPCS3 log channel names:** Game stdout appears under `sys_tty:` (not `TTY:`) and exposes exact middleware versions (FIOS, SCREAM, NextSynth) and rejected placeholder archives.
- **PSARC stored blocks:** When `zlength == 0` (for 64 KB blocks) or `zlength == expected_block_len`, the block is uncompressed raw data, not zlib.
- **AGPL/GPL reference repos:** Check repo licences via `gh api` before reading; use GPL/AGPL tools for format knowledge only, never copy code.

## Good Result vs. Bad Result
- **Good:** Zero `Binary-Unknown` files in `PS3_GAME`; exact byte-for-byte PSARC size accounting (`TOC + payload == file_size`); every shader/audio/movie codec verified from header fields; clean-install vs. installed VFS lookup order and expected `CELL_ENOENT` list backed by log line numbers; zero bulk extraction.
- **Bad:** Trusting filename extensions, guessing map names or codecs without header/log evidence, missing `/dev_flash` font or `SECUREFILE` save requirements, or silently skipping encrypted `EBOOT.BIN` gaps instead of marking them `UNVERIFIED`.

## Checked by the lead (2026-11-22)

Source lane: `work/team/game-data/` (Antigravity, Gemini 4 Neon). Checked directly against the files: the archive header (PSAR 1.2, zlib, 855 entries, 526,674,892 bytes), the movie's header (one video stream, H.264, 1280x720, no audio stream), `install.txt` (88 lines), the shader and model counts in the archive listing (20 vertex, 41 fragment, 22 model databases, 444 textures), and that the installed-boot log has no file-system calls on the disc path. Nothing was written outside the lane folder, and the game folder and the other window's emulator are untouched. Full report and listings: `work/team/game-data/GAME-DATA.md`.

## Warhawk result (disc 01.01)

| Area | Finding | What it means for the port |
|---|---|---|
| Layout | One archive, `data00.psarc` (527 MB, 1.01 GB unpacked, 854 files), plus 90 loose sound, movie and image files. On first boot the game copies the 88 files named in `install.txt` to the hard disk and afterwards reads only from there | The port's file layer needs a writable hard-disk folder and must either run the game's own install or pre-place those 88 files |
| Maps | Five launch maps inside the archive: `multi01` Eucadia, `multi02` Island Outpost, `multi03` The Badlands, `multi05` Destroyed Capitol, `multi07` Archipelago, plus the front end | The level being loaded when the emulator crashed, `multi02`, is Island Outpost (log line 68111) |
| Normal "not found" lookups | More than 140 at boot and level load: patch and add-on archive slots, per-level archives, empty map slots | These are expected. Do not create files to satisfy them |
| Movie | One file, a silent 37-second H.264 loop in an AVI container, used behind the front end | Only H.264 video decoding is needed on the boot path; no audio track, no PlayStation movie container |
| Sound | Sony's SCREAM sound system with MP3 music (28 files), ADPCM ambience (15 files) and 17 effect banks | Decoding and mixing are done by the game's own code and SPU jobs, so sound depends on the SPU job work |
| Shaders | 61 small shader binaries in the archive in a compact custom wrapper around standard RSX microcode; they cover post-processing, interface, fonts, lens flare and water | The wrapper does not matter to the port, which translates the microcode the game hands to the graphics chip. Where the world and character shaders are stored is **not established** (the lane did not look inside the decrypted program or the level databases) |
| Fonts | The game uses its own bitmap fonts and also loads two system fonts from console firmware | The port must supply substitutes for those system font files |
| Saves | Three small settings files written through the console's save-data service | The save-data service has to work for settings to persist |
