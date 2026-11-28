# Find a PS3 game's data-driven settings and their readers

Work from the actual target disc and update. A matching extension tells you where to
look. The text schema, load path and runtime storage need their own evidence.

1. Match archive TOCs by exact virtual path. Read candidate entries into memory.
   Keep archive, entry number, byte offset, decoded size and SHA-256. Match
   update and DLC paths independently. Record same-basename files as separate paths.
2. Check termination, encoding, line endings and the meaning of comment markers.
   Keep the raw hash as well as a normalized comparison. CRLF and LF copies can
   have identical settings. Save the field catalogue and metadata only.
3. Preserve numeric section ID, repeated heading occurrence, field order and
   source line. Look for an explicit record index in the payload. Use that index
   when matching records if an update reorders them. Distinguish numeric spelling
   from ABI storage type. Fields that look like keys may be comments.
4. Start from path, basename, extension or diagnostics in the ELF. Resolve PPU
   TOC indirection, then follow function descriptors in vtables to actual entry
   addresses. A path in a string/data table does not identify a caller by itself.
5. Find the loader's virtual opener, format test, parser dispatch, section
   scanner, typed readers and cursor advance. Trace a known field from its
   section case and ordinal through the typed helper to its destination.
6. Repeat against the update ELF. Check real branch targets, record stride,
   loop bounds and field offsets. A source path or a similar vtable shape alone
   is insufficient to reuse addresses or a structure layout between builds.
7. Test load/override priority and field behaviour in the running target when
   permitted. For display-only candidates verify the image and the associated
   gameplay state. Keep structural selectors and match tuning at stock defaults
   until the loading, gameplay and online behavior is understood.

## Reproduce the static checks from this lane

Use PowerShell with the lane as the working directory and an existing Python.
The scripts use the project's existing PSARC and PPC ELF helpers.

~~~powershell
$env:TEMP = (Resolve-Path .\tmp).Path
$env:TMP = $env:TEMP
python -B .\catalogue_tweaks.py
python -B .\map_readers.py
python -B .\reader_window.py 0150 0x37a4d8 0x37a618
~~~

Success means every path and entry index matches the independent TOC, each
nonblank text line is accounted for, and every traced slot has an address,
a correctly decoded typed call and a destination in both builds. A missing
direct string reference, unmatched address, absent label or matching basename
does not establish runtime selection or field semantics.

## Checked by the lead (2026-11-22)

Source lane: `work/re/tweak-files/` (started by Gemini, finished by Codex offline with the lead's prior-art file). With my own small archive reader I confirmed the archive lists 66 tweak files and that the first parameter the catalogue reports (`hero.twk`, Hero Health, 150) is the first value in that file. The reader addresses in `readers.tsv` were not re-derived by me. Nothing was built or run, so the effect of changing any value is unproven.

**The catalogue (`tweaks.tsv`, 11,250 rows of parameter names and values) is game data in table form. It stays under `work\`, which git ignores, and is never copied into `kb\` or the repository.**

## Result for Warhawk

| Question | Finding |
|---|---|
| How much is data-driven | 66 text files, 11 different layouts, 11,250 parameter entries. Each level carries its own weapons file of about 1,290 values. The 01.50 update replaces six global files, changes 37 values and adds 55 fields |
| What the files cover | Vehicle and flight handling, weapons and damage, infantry camera response and aiming, reticle sizes, projectile effects, pickups and respawn timing, music fades |
| What they do **not** cover | Frame rate, motion blur, clouds, field of view, camera distance, draw distance, level of detail, player counts, scoring. Those need code patches (the community's emulator patches show where three of them are) |
| First options to expose | Camera dead zone, input curve, look speed and acceleration; reticle size; a camera-shake setting; music fade times. These change feel, not balance |
| What counts as gameplay balance | Health, armour, ammunition, reload and respawn times, aim assist, lock range, projectile speed and damage. Changing these alters matches, so they are for offline play or agreed shared settings only |
| Readers | Both builds use the same positional reader; 52 field instances are traced to where the values are stored. The pickup and projectile layouts differ between the disc build and 01.50 |
| Still unknown | Which copy the running game uses when a level has its own file, whether the port can load an edited loose file in place of the archived one, and whether values can be reloaded without a restart. These need a running build |
