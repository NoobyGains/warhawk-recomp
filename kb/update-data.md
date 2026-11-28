# KB: Inventorying a PS3 Patch & Add-On Packs on Top of a Disc Inventory

## Goal
Measure exactly what a PS3 title update (`update.pkg`) and DLC packs add or override over a baseline disc inventory, establish the real VFS layering order, and flag any new formats or DRM gates without extracting archives or decrypting unapproved packages.

## Method & Steps That Worked (Windows PowerShell, Python `-B`)
1. **Diff installed update files against disc + install log (`inspect_update_files.py`):**
   - Parse the emulator's package-install log (`PKG: Entry: type=..., name=...` and `Created`/`Overwritten`/`Didn't overwrite`) so you separate update files from pre-existing disc installs, game-generated files, and worker artifacts.
   - Classify every file by **magic bytes** (add `0xDCA24D00` for `TROPHY.TRP`, `ID3` for tagged MP3s, `NPD\0` for EDATs) and SHA-256 against the disc.
   - Parse `PARAM.SFO` (`ATTRIBUTE` bitfield, `APP_VER`, `PS3_SYSTEM_VER`), `TROPHY.TRP` TOC (`TROPCONF.SFM` counts/grades), and SELF control info (`type=3` NPDRM `app_type` & `content_id`).
2. **Diff patch PSARCs against base disc PSARC in memory (`inspect_0150_psarcs.py`):**
   - Reuse the in-memory `PsarcReader` (`toc_length + sum(comp_size) == file_size`, nested `PSAR` check).
   - Hash every overlapping path against the base PSARC to separate **modified overrides** from **byte-identical** copies.
   - Cross-check overlaps **between** patch/booster PSARCs too: any file that differs between two patch archives proves their relative override precedence.
   - Validate all new/modified `.vbin`/`.fbin`, `.rtt`, `.ngp`/`.ptr`/`.vram`, `.loc`, and `.bnk` headers for new codecs or format revisions, and flag every **new file extension**.
3. **Inspect DLC `.pkg` headers only (stop at encryption) (`inspect_dlc_and_bootlog.py`):**
   - Read only the plaintext header (`0x00..data_offset`) to record `pkg_rev` (`0x8000` = retail encrypted), `DRM Type`, `Content ID`, `file_count`, and `.rap` presence. Do not decrypt; pull entry listings from existing install logs and note `type=0x80000002` (`NPDRM EDAT`).
4. **Trace real patched load order & cross-archive dependencies (`verify_details_0150.py`, `verify_bnk_and_order.py`):**
   - Parse a patched boot log (`sys_fs`, `sys_tty`, `sceNp*`, `sceNpTrophy*`) alongside string/pointer tables in the decrypted target ELF to confirm exact archive slots, mount order (`fd` order), DRM gates (`*.edat`), and runtime `sys_fs_unlink` deletions.
   - Cross-check any directory manifest files (`.lst` / `contents.dat`) in the patch archive against all available PSARCs to prove which referenced files depend on uninstalled DLCs.

## Traps Hit & How to Avoid Them
- **Subtle format quirks in "same-extension" patch files:** A patch `.mp3` can carry an ID3v2 header even when 100% of disc `.mp3`s are headerless raw MPEG frames—always check magic bytes of new files.
- **Unmounted booster patches & runtime unlinks:** A patch PKG can install `boosterNNp.psarc` files that the game never opens unless the base `boosterNN.psarc` + `.edat` pass DRM, and a patched executable may `unlink` legacy disc install files (`PIC0.PNG`, placeholder `.self`) on first boot.
- **PKG size mismatch warnings on no-overwrite entries:** `type=0x00000003` entries (`ICON0.PNG`, `PARAM.SFO`) skipped via `Didn't overwrite` trigger RPCS3's `"Missing N bytes from PKG total files size"` warning—this is normal, not corruption.
- **Worker artifacts in shared emulator folders:** Exclude decrypted `EBOOT.elf` and game-written config files when reporting the required HDD0 file set.
- **SCREAM v3 `.bnk` grain offsets:** In `klBS` v3, `0x0100` grain subinfo offsets into `table3` (`+0x34`) live in the low 24 bits of word 0 (`gw0 & 0x00FFFFFF`), not word 1.

## Good Result vs. Bad Result
- **Good:** Exact accounting of every PKG entry (dirs, written, skipped), byte-exact PSARC TOC sums, SHA-256 override vs. identical splits, proven VFS mount precedence backed by boot-log lines + ELF table + differing manifest, clear stop-line on encrypted DLC payloads, and an explicit list of new port work (DRM, trophies, ID3, new extensions).
- **Bad:** Assuming patch archives contain full DLC maps, ignoring skipped PKG entries or worker artifacts in HDD0 counts, trusting disc-version boot logs for patched probe order, or decrypting DLCs when told to stop at headers.

## Checked by the lead (2026-11-22)

Source lane: `work/wave2/data-0150/` (Antigravity, Gemini 4 Neon). Checked: the install log has 19 file-write lines; the three update archives have the sizes reported (22,793,370, 69,939 and 147,736 bytes); the trophy file is present; nothing was written outside the lane folder, and the game folder and both emulator folders are untouched. Full report and listings: `work/wave2/data-0150/REPORT.md`; the complete file list for a 01.50 install is `hdd0-0150-complete.tsv` in that folder.

## Warhawk result

| Question | Finding |
|---|---|
| What the update installs | 19 files over the disc game's own install: the 01.50 program, a new `PARAM.SFO`, the patch archive `data00p.psarc` (replacing the game's own 11-byte placeholder), two small add-on patch archives, five replaced sound banks, two new music tracks, a trophy file, and settings files |
| What it adds to the game | Trophies (57), Hero and Collection modes, four training missions on the launch maps, two snow shaders, localisation updates |
| New formats | None for movies, textures, models or sound banks. One new music file starts with an ID3 tag, which a decoder must skip |
| Add-on maps | The three add-on maps (Omega Factory, Vaporfield Glacier, Tau Crater) are **not** in the update. The update only carries their minimaps and menu art. The maps come with the add-on packs, which are licence-protected; two packs are on disk as downloaded archives, the third is not here |
| How the game layers data | An ordered stack of up to eight archives, newest first, with each add-on pair gated on a licence check. On an install without add-ons the game makes several hundred normal "not found" lookups at boot |
| New work for the port | Answer the trophy functions at boot; skip ID3 tags; keep the archive order; treat the add-on licence check as out of scope until the base game plays |
| A lead for the renderer | Two files named `shaderpatch_1_0` and `shaderpatch_1_1` suggest vehicle and world shaders live inside the model databases, which would answer the open question from `kb/game-data.md` |

"All maps and modes" for the base game therefore means the five launch maps plus the 01.50 modes. The add-on maps are a separate, later item.
