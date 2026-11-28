# Identify unnamed SPU jobs and their PPU callers

Start with a validated SPU image inventory, the PPU ELF from each build, and any existing emulator dump. The job is to align each image with its header, functional role, PPU registration and submission path, and any observable runtime fault.

## Procedure

1. Distinguish ELF file offsets, guest EAs and SPU local-store addresses. Resolve guest EAs through file-backed ELF segments. For a raw SPU region with a known base, convert a fault PC using `file_offset + LS_PC - LS_base`. Validate the mapping against a window of dump bytes.
2. Validate the job magic, initialized length, linked LS base and entry off the header. Keep policy and secondary raw modules outside the job count. Check the loaded base against the header rather than assuming a single base for all images.
3. Search aligned big-endian words in the PPU ELF for the image EA. Inspect neighboring words and follow probable pointers. This title commonly had initialized byte count at `+4`, a name pointer at `+8`, and a PPC64 function descriptor pointer at `+12`. Libraries can use end pointers or a different record layout.
4. Recover the local TOC base from `r2` and track the PPU loads through forward branch targets. First-use registration was often after the normal return in an out-of-line block. Match the image address argument at registration, then follow the state object back to the command-list builder and the actual submit call. Adjacent addresses, a shared state object, and a teardown thunk are useful leads.
5. Match regular jobs by the name, code shape and PPU owner together. For unnamed jobs, compare ordered mnemonic fragments and anchored source identifiers. Handle repeated names explicitly. Header IDs can change completely with a recompile.
6. For I/O, decode the command list and inline argument words, then follow the SPU argument wrapper through local-store loads, channel writes, and tag waits. Confirm source, destination, command, tag and byte count independently. Trace the size back through data written by the PPU and through any count accumulated by the SPU.
7. For a stall, distinguish module registration, command-list construction, job-list append, ready-count publication, dispatch, per-job DMA waits, and PPU result-marker polling. Preserve the distinction between observed runtime events and static phase estimates.

## Reproduce this lane from PowerShell

Run the existing scripts sequentially from the lane directory. The scripts name the local inventories and use the checkout's SPU decoder. They read the ELFs and write only in this lane.

```powershell
$env:TEMP = Join-Path (Get-Location) 'tmp'
$env:TMP = $env:TEMP
$env:PYTHONPATH = 'G:\Projects\warhawk-recomp\work\phase0-static\python-deps'
python -B .\s01_scan_jobs.py
python -B .\s02_find_callers.py
python -B .\s03_deep_job_details.py
python -B .\verify_jobs.py | Set-Content -Encoding utf8 .\tmp\verified-jobs.txt
python -B .\verify_collision.py | Set-Content -Encoding utf8 .\tmp\verified-collision.txt
python -B .\make_jobs.py
python -B .\inspect_ppu.py disc 3fbeb0:3fbec4
python -B .\inspect_spu.py v150 70e500 fa20:fa5c
```

## Checks that catch wrong answers

- Opcode histograms over a linear interval are approximate. Data can look like code and a channel-write count is static. A nearby immediate is insufficient evidence for a DMA command value. Check the actual register flow to the channel.
- Run the twin comparison in both directions and require one row per inventory item. Substantiate duplicate names using the PPU subsystem and the SPU behavior.
- Validate PPU image, length or end pointer, and name in the call arguments. A TOC-neighbor hit, a nearby source-file name, and a cleanup function can all look like a submitter.
- An emulator's displayed transfer size may be converted from a wider SPU register. Check the raw channel value and apply both truncation and saturation hypotheses to the observed arithmetic. Prove which behavior applies before assigning the fault.

## Checked by the lead (2026-11-22)

Source lane: `work/re/spu-job-roles/` (started by Gemini, finished by Codex offline). I confirmed the job names it reports are present as text in the 01.50 program (for example `dynLcpSolver`, `SpringCloth`, `fppermute`, `sasecodec`, `LibMP3`), and that its pairing of the two builds' jobs agrees with the job offsets found independently by the SPU inventory lanes. The roles are read from names, code and callers; none has been confirmed by watching the job run. Full table with evidence: `work/re/spu-job-roles/jobs.tsv`.

## Warhawk's 28 SPU jobs (01.50 file offsets)

| Offset | Name in the program | What it does | Confidence | When it runs |
|---|---|---|---|---|
| `0x704d00` | water | Water-wave simulation | high | scene update with water |
| `0x706c00` | sort | RenderMiser sort | high | render pass when requested |
| `0x70e500` | collision | Batched geometry collision queries | high | seen near disc level transition, also event-driven collision |
| `0x71bb80` | clouds | Cloud texture generation/update | high | scene update with clouds |
| `0x71cf00` | particool | Particle-program execution | high | effect init/prep/update |
| `0x738400` | occluder | Occluder geometry and depth preparation | high | visibility pass |
| `0x73a700` | depthmerge | Depth buffer merge | high | visibility pass |
| `0x73ac80` | occludee | Occludee visibility test | high | visibility pass |
| `0x73d180` | Volumizer | Volume/effect geometry processing | medium | scene effect when used |
| `0x73fc80` | subdivision | Mesh subdivision | high | rendering preparation when requested |
| `0x74b280` | vegetation | Vegetation rendering preparation | high | scene render with vegetation |
| `0x752200` | skinner | Mesh skinning | high | animated render prep |
| `0x755980` | DynamicGamma | Dynamic gamma processing | medium | graphics processing when enabled |
| `0x757480` | Decals | Decal geometry generation | high | decal event and render refresh |
| `0x758000` | [meshtrimmer](../work/re/full-pass/spu/jobs/217-meshtrimmer.md) | Mesh trimming; writes trimmed indices and reserved RSX command words | medium | render preparation when requested |
| `0x75a000` | SpringCloth | Spring-network cloth solver | high | cloth simulation update |
| `0x761400` | sasecodec | Voice encoder and decoder | high | voice packets/voice capture |
| `0x77b680` | voicemix | Voice-chat mixer | high | active voice chat |
| `0x77d400` | fppermute | Fragment-program constant permutation | high | render pass when shader constants change |
| `0x77db80` | ring | Primitive ring geometry | medium | on-demand render effect |
| `0x77e300` | Lightning | Lightning effect geometry | medium | effect active |
| `0x708400` | animation | Batched animation evaluation | high | animation update |
| `0x71a380` | dynLcpSolver | Dynamics linear complementarity solver | high | physics update when constraints exist |
| `0x71b700` | sort (DmaCopy) | Utility DMA copy job with reused sort label | high | on-demand utility, ScreenCap caller on disc |
| `0x7eb640` | Scream synth | Scream voice synthesis and effects | high | continuous audio when active, including menu candidate |
| `0x7fb740` | Scream bus effects | Scream output processing and effects | medium | continuous audio when active, including menu candidate |
| `0x80a680` | LibMP3 stereo job | Stereo MP3 decode | high | stream refill when stereo content is active |
| `0x824900` | LibMP3 surround job | Surround MP3 decode | high | stream refill when surround content is active |

## What this tells the port

- **Sound effects** come from the two "Scream" jobs (the only two at local-store base 0x7000). The integration lane's run shows exactly those two running lifted, and button sounds are audible.
- **Music** needs the MP3 decoder job ("LibMP3 stereo job"). The same run saw it fetched but has no proof it executed, and there is no menu music yet. That is the first place to look.
- **The emulator's level-load crash** was in the "collision" job, writing its result buffer back to main memory. The size of that transfer includes a mode bit the main program packs into a parameter; whether the fault was bad input or bad execution is not settled.
- **Every frame in a level** will need water, clouds, occlusion (three jobs), skinning, animation, particles, vegetation and physics. A level will not look or behave right until those run correctly, so bring them up in that order of visibility: animation and skinning, then occlusion, then effects.
- **Voice chat** has its own two jobs and can wait.
