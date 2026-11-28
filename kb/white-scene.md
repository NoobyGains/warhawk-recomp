# The level's 3D view was white: two causes, both fixed

**Answer (2026-11-22, 20:52): fixed.** On default settings, with nothing skipped, the native build shows the Training level with its full interface, matching the real game (`work/play/native-level-fixed-vs-real.png`, `native-spawnmap-fixed-vs-real.png`; lead's run L16). Two causes: (1) the depth-clear value started at nearest where the console starts it at far; (2) depth clipping was switched off for all of the game's own draws. The rest of this entry is the record of how they were found, including nine ideas that were tested and ruled out.

Pictures: native `work\port-0150\logs\run-62-t194.png`, the real game at the same moment `work\rpcs3-reference-0150\match\run-S10-training-link\t0219k.png`. Side by side: `python3 -I -B work\team\compare-shots.py <native> <reference> <out.png>` (79% pure white against 0.6%).

## Facts (each says how it was checked)

- **The white is exactly 255,255,255** over the whole 3D view, on the spawn map (44% of the picture) and in the level (79%). Measured by the lead from the pictures.
- **Nothing is dropped and no fallback is used.** Level-time counters in run 62's log, read by the integration lane: 6.6 million draw calls, `not_ready=0`, `bad_count=0`, `no_vp_resources=0`, `prim_unwired=0`, 2.8 million draws through the game's own fragment programs, `vp_fallback_ps=0`. Re-read by the lead from the last counter line of the log (18:43). The two totals are not comparable: `draw_calls` counts every 256-index batch before merging, `vp_guest_fp` counts merged records actually issued.
- **The per-frame vertex buffer does not run out.** `upload_empty` stays at 369 from the start of the level to the end, so no draw is cut to nothing. A partial cut is not counted by that line (only `FRAME_BUDGET=1` shows it): not yet measured. Read by the lead from the log and `rsx_d3d12_backend.c` (lines 7088 to 7100, 7705).
- **Both clears in the run are black**, so draws write the white. Read from the log by the integration lane.
- **Two new render-to-texture targets appear at level start**: 128x128 at offset `0x2A44080` and 640x360 at `0x918080`. The menus never use them. Read from the log by the integration lane.
- **Some 3D-space geometry does reach the screen:** the yellow dashed map-boundary line, which the real game's terrain normally hides. Seen by the lead in the pictures.
- **The 2D interface is partly wrong too:** the bottom row (weapon, grenades, health) is missing and a flag icon is black. Seen by the lead. Whether this shares the cause is not known.
- **The menus sample the same 2560x1440 anti-aliased scene texture and draw correctly**, so the size mismatch of that target alone does not explain it (Codex lane `work\wave4\white-scene\`, read from logs).

## Cause 2 and its fix: depth clipping was off (lead's runs L15 and L16)

- **The capture that showed it (toolkit 0049, run L15, `work/play/leadrun/cap-L15/frame_00/manifest.txt`, the first 432-vertex draw of the interface phase):** raw position range x and z from -32535 to -32489, y exactly -32768; `vp_c[467] = (254, 256, 254, 1/128)`; matrix rows `vp_c[256] = (0.974, 0, 0, 0)`, `vp_c[257] = (0, 0, 1.00027, 1)`, `vp_c[258] = (0, 1.732, 0, 0)`, `vp_c[259] = (0, 0, -4.00053, 0)`; colour factors all 1. The vertex program (13 instructions, no conditions, no flow) computes position = raw x scale + offset = a small ring within 0.18 units of the origin in the plane y = 0, then clip = (0.974 x, 1.732 z, 1.00027 y - 4.0, y). **Every vertex has clip w = 0 and z = -4.**
- **On the console** that primitive lies behind the near plane and is clipped away: nothing is drawn. The game uses this to park an inactive marker.
- **In the toolkit's default renderer** the pipeline description for the game's own programs is zero-filled and never sets `DepthClipEnable` (`rsx_d3d12_backend.c` about line 3590; only another pipeline sets it). With depth clipping off the ring is not clipped; w = 0 projects its vertices to infinity in every direction, so it covers the whole viewport with its solid white 8x8 texture at vertex alpha 0.75, several layers deep.
- **Fix tested by the lead (run L16):** `DepthClipEnable = TRUE` for that pipeline (one line in the lead's private tree, switch `RSX_DEPTH_CLIP=0`). Result on default settings with no skip: 0% white, the level with the full interface as on the real game, scene geometry intact, menus unchanged (launcher self-test).
- **Proper patch: toolkit 0051, confirmed in the game (lead's run L17, 20:59):** `NV4097_SET_ZMIN_MAX_CONTROL` is tracked (power-on value 1: clip at near and far, no clamp); a draw is clipped unless the title asks for clamping or turns clipping off; covers the guest-program pipelines, the depth-only passes and the fallback pipelines; `RSX_DEPTH_CLIP=0` restores the old behaviour. With it, and no private change, the picture is identical to the one-line experiment. A full-state capture of a level frame shows all 661 draws with the control word 1, so this game never asks for clamping there.
- **Why the other 46 draws mattered:** they are the vector interface (reticle, weapon icon, health bar, markers) drawn with the same programs; they were white on white, and then hidden by the temporary skip.
- **Web search (2026-11-22):** no report of this fault for the game in the emulator's tracker or forums, nor in the toolkit's issues; the search confirmed the integer position type is not normalised.
- **Ruled out on the way, besides the earlier list:** user clip planes (implemented as toolkit 0048; the game sets none for these draws), the vertex program's translation, the integer position reader.

## Fault 2 located to one draw (lead's runs L08 to L10 on the lead's build: integration tree + toolkit 0038 to 0044, `D:/tmp/lead-build`)

- **Run L08, default switches:** the scissor patch (0043) works: the dashed boundary curve is gone and the minimap stays in its box. The view is still 80% white, so the lead's "minimap quad without scissor" reading of the white was wrong; only the dashed line came from the scissor.
- **Run L09, draw-by-draw capture (0041: `RSX_CAP=3900:1:1 RSX_CAP_OPS=758-846 RSX_CAP_FULL=1`; 86 pictures written on the tool's first device run; `work/play/leadrun/cap-L09/frame_00`):** the buffer `0x0B300000` is the correct level picture after the composite (op768 in this build's numbering), after the depth pass (op769) and after the copy (op771: 0% white), and **88% pure white after op772**. Before and after: `D:/tmp/op772.png`. The integration lane had reached the same boundary with `DRAW_LIMIT=769` (buffer correct right after the composite).
- **op772 as the manifest prints it:** triangles, 432 vertices, vertex program 4, fragment program `0x07B6C101` (code hash `0xDFD82FC4`, 48 bytes, no constants: texture 0 times texcoord 1), blending source-alpha / one-minus-source-alpha, alpha test off, depth test and write off, stencil off, scissor and viewport 32,18 1216x684, depth surface offset equal to the colour target's, texture 0 an 8x8 DXT1 guest texture; position attribute three raw 16-bit integers (type S32K, stride 6), colour four bytes, texcoord two half floats.
- **It is the first of 47 draws (ops 772 to 818)** with the same vertex program and fragment code: 432, 530 and 608-vertex meshes, then smaller ones of 12 to 234 vertices. The small ones include the aiming reticle, the weapon icon and the health bar.
- **Run L10, `FP_SKIP=0xDFD82FC4` (0039) as the only change:** 0% white; the game window shows the level behind the interface: soldier, base, waypoint beam, spawn pad, top bar as a thin outline, minimap see-through in its box, as on the real game (`work/play/native-level-with-hud-vs-real.png`). Missing with the skip: reticle, weapon icon, health bar, the tutorial box.
- **Looks odd in that picture besides the missing items:** the sky is olive and purple streaks (still, with the cube and 3D texture patch in); the picture is darker than the real game's (mean 55 against 78).
- **Open:** why op772 and its group cover the view. Candidates with the toolkit lane: user clip planes (the game emits `NV4097_SET_USER_CLIP_PLANE_CONTROL`; `rsx_vp_apply_user_clip` exists but the default D3D12 backend never calls it), the translation of vertex program 4 (the translator counts and drops skipped conditional and flow-control instructions), the integer position path, and how the viewport scale and offset are applied for these draws.

## Fault 1 solved: the depth-clear value (integration runs 82 and 83; lead's run L07)

- **Cause, read from a trace by the integration lane:** every depth clear in the game used the raw value `0x00000000`, depth 0.0, with the depth function "less or equal", so nothing could pass. The game never writes the depth-clear register: it relies on the console's power-on value. The toolkit starts the register at 0 and only sets it to far at an in-queue flip reset, which this game never issues (it flips directly).
- **Checked against the emulator (behaviour only):** its graphics state starts with the depth-clear value `0xffffff00` (far) at power-on and at reset (`rpcs3/Emu/RSX/rsx_methods.cpp`, `rsx_state::init` and `rsx_state::reset`, read 2026-11-22).
- **Stop-gap in the integration tree:** patch 9004 (a direct flip marks the reset). **Proper fix assigned to the toolkit lane:** power-on defaults at state initialisation, with an audit of the other initial values.
- **Seen on screen (lead, run L07, 19:59):** the integration build of 19:53 with `RTT_VIEWRT=0x0E010000` (a debug switch that makes the final blit show the finished scene surface, so the white buffer is bypassed and there is no interface): the game window shows the Training level, soldier in front, base buildings, water tower, containers, the waypoint beam and the spawn pad, as in the real game's picture. Side by side: `work/play/native-level-vs-real.png`.
- **Looks odd in that picture:** the sky is olive and purple horizontal streaks, not a cloudy sky (that build lacks patch 0038 for cube and 3D textures); a pole at the right edge is purple-tinted; one picture during the spawn shows the terrain missing on black with a green shape; the scene is darker than the real game's (the debug view skips the final brightness pass).

## Fault 2, most likely: the minimap drawn without its scissor (lead, 19:52; from the draw list of a depth-off capture, not yet tested)

- In the interface phase, after ribbons and markers, **op818** is a 6-vertex quad with a 3D-style vertex program (vs 17), alpha blending and a **2048x2048 DXT3 texture: the level's map picture**. On the console this quad is far larger than the minimap box and is cut to the box by the scissor.
- **op819**, right after, is a 432-vertex mesh with the same texture still bound: the minimap's dashed boundary line.
- The renderer ignores the game's scissor and scissors to the viewport (toolkit lane, read from code). So the map quad covers the whole interface viewport (32,18 1216x684) with the map's white surround, and the boundary line runs across the screen through the minimap box. On the spawn-map screen, with its large map panel, the spill covers the left of the screen.
- This explains: white only inside that viewport; the dashed curve; interface panels on top; white unchanged by depth off; and why the scene, composite and copy all hold a proper picture.
- **Test:** one run with `DEPTH_OFF=1` and `FP_SKIP=<op818's fragment program>` (patch 0039): the level should be visible in the window, without a minimap. **Fix:** toolkit patch 0043, honour the guest scissor per draw.
- First native picture of the scene beside the real game: `work\play\first-native-scene-vs-real.png` (same camera: waypoint beam centre, spawn pad right; drawn without depth, so later layers cover the buildings and the soldier).

## The split into two faults (integration lane runs 80 and 81, build with patches up to 0037; sheets checked by the lead)

- **Run 80, default:** the scene target `0x0C210000` is pure black after 447 draws, and so is everything derived from it. The white exists only in `0x0B300000`.
- **Run 81, `DEPTH_OFF=1` as the only change:** the scene target and its resolved copy show the Training level: cloudy sky, ground, the waypoint beam, the spawn pad (`work\port-0150\logs\rsxcap-81-f00-sheet.png`). **This is the first native picture of the 3D world.** The 512x512 target shows sky and a reflection, the two 128x128 targets small copies of the scene. So the geometry, vertex and fragment programs and textures are sound, and **fault 1 is the depth test** (how the depth surface is created, cleared or compared).
- **Fault 2 remains in the same run:** `0x0B300000` is still white with the interface on top, although its inputs now hold a picture. The bloom targets stay black, which is expected: the bright pass keeps only luminance above 0.85 and the scene is dark.
- (The lead's earlier capture on the older build showed brown diagonal shapes in the scene target: that was what survived the failing depth test, not the scene.)

**Suspects for fault 2, none tested yet:**

1. **The guest scissor is ignored** (found by the toolkit lane, read from code: the backend scissors to the viewport rectangle). A panel background drawn as a large quad and cut down by the scissor would fill the whole interface viewport, which is exactly the white area (32,18 1216x684). Fix assigned: patch 0043.
2. **Constant-factor blending:** the toolkit never stored the blend colour and the backend never sets a blend factor, so such draws blend with white. Not seen among the interface draws of the captured frame, but the scene pass has not been checked. Fix assigned: patch 0044.
3. **The large blended overlay meshes drawn right after the composite** (ops 787 to 802, 608 vertices each, level-data programs): possibly the wall around the play area, whose alpha should be near zero.

**Ruled out since the last table:** the alpha test (run 75, `NO_ALPHATEST=1`: same picture) and the reduced-viewport substitution in the texture binding (off by default, `SUBVP_RTT`).

**Tool for the next run (patch 0041):** `RSX_CAP=<frame>` or `RSX_CAP_AT=<file>` with `RSX_CAP_OPS=<first>-<last>` writes each op's colour target right after it ran (`frame_NN\opNNN_rt_XXXXXXXX.bmp`); `RSX_CAP_FULL=1` prints for every op the program hash and constants as issued, decoded blend state with a flag for constant factors, alpha test, masks, depth, stencil, the guest scissor against the viewport, all 16 texture units with what was bound, and the vertex attributes (array or constant register) with the vertices of small draws.

## What one captured level frame shows (lead's run L03, `work\play\leadrun\cap-L03\frame_02`, built-in capture `RSX_CAP=3200:4:300`)

847 draws. Order, read from the capture's draw list (`manifest.txt`); pictures of every target at END of frame are beside it (contact sheet: `python3 -I D:\tmp\cap_sheet.py <frame folder> <out.png>`):

| Ops | Target | What |
|---|---|---|
| 001-131 | `0x0E3D0000` 512x512, `0x0E5D0000` and `0x0E9D0000` 1024x1024 | a 512x512 pre-pass and two shadow maps |
| 132-758 | `0x0C210000` (scene, 2560x1440 in guest memory, 1280x720 on the host) | the scene, with three groups of draws to no colour target in between |
| 496, 759 | `0x02A2B400`, `0x02A44080` (128x128) | two small analysis draws that read the scene |
| 760-761 | `0x0E010000` | resolve of the scene (program `0x00A4FB01`), then four border quads |
| 762-766 | `0x00918080` 640x360, `0x009F9080` 320x180, `0x00A31480` and `0x00A3F580` 160x90 | the bloom chain |
| 767 | **`0x0B300000`** (the display buffer) | the composite: program `0x00A4E901`, reads the resolved scene and the 160x90 bloom result |
| 768-769 | `0x0E010000` | a depth-based pass: program `0x00A4F681`, reads the anti-aliased depth surface `0x0D110000` as colour (remap `0xAA93`) and the display buffer |
| 770 | `0x0B300000` | copy back: program `0x00A4D681`, reads `0x0E010000` |
| 771-845 | `0x0B300000` | 73 interface draws in the viewport 32,18 1216x684 (the map-boundary line first), four border quads |
| 846 | the screen | final blit: program `0x00A4F301`, reads `0x0B300000` |

At end of frame: the scene target holds a rendered picture (not white, not empty); `0x0E010000` holds a darker copy of it; **`0x0B300000` is white with the interface on top**; the four bloom targets, the depth-as-colour copy `0x0D110000`, the 512x512 target and the two shadow-map copies are black; one 128x128 target holds a small copy of the scene.

So the white is written into the display buffer by op767 or op770 (the interface is drawn over it; the final blit shows it). The capture cannot say which, because it only saves targets at end of frame. Toolkit patch 0041 (per-draw snapshots, all texture units, constants, blend and alpha state, vertex colours) is being written for exactly this.

**Two more things that look wrong in the capture.** The scene target shows the same picture, large brown diagonal shapes with no ground or sky, in the spawn-map frame and in the in-level frame, although the two cameras differ: either a full-screen layer covers the real scene or the scene's camera is not applied. And the bloom targets and the depth-as-colour copy are entirely black.

**More ruled out by the lead's runs:**

| Run | One change | Result |
|---|---|---|
| L03 | `TEX_BINDDBG=400` (print-only) | No line at all: no texture unit is left unbound. The "unsupported texture format" idea is ruled out. `TEXFMT_ALL=1` lists the level's textures: DXT1/3/5, 19 of 16x16 ARGB (the fog and colour tables, which are 16x16x16 volumes read as flat before patch 0038), 1024x1024 depth textures (the shadow maps), and the render targets above. |
| L04 | `SCREEN_AS_TEX=1` (display-sized textures replaced by the previous frame) | The level is entirely black, interface included; menus show the known ghost copies. It confirms that the final picture is whatever ops 767, 770 and 846 read, and is not a fix. |

## What the composite programs compute (lead's run L05, `FP_DUMP=400`: the generated shader text of 191 programs in `work\play\leadrun\cwd\fp_dump.hlsl`)

Read from the generated shader text, constants as they were at first compile:

| Program | Used at | What it computes |
|---|---|---|
| `0x00A4FB01` | op760, scene -> `0x0E010000` | **The Dynamic Gamma curve:** colour x pow(saturate((luminance - low) x scale), exponent) / luminance. Three constants patched per frame (first seen as low 0, scale 1, exponent 1, which is "no change"). A bad scale (the game computes 1/(high - low) without a guard) would blow the picture out. |
| `0x00A4E501` | op763, bright pass | luminance threshold 0.85 with a soft knee |
| `0x00A4E481` | op764 | plain copy (downsample) |
| `0x00A4E901` | **op767, composite into the display buffer** | colour (slightly desaturated, contrast 1) + 1.5 x bloom x (1 - colour). **With a bright bloom input it outputs pure white for any scene; with a black bloom input it outputs the scene.** |
| `0x00A4F681` | op768 | a depth-based effect: decodes depth from the colour-read depth surface (x255, weights 1/256, 1/65536) and re-projects |
| `0x00A4D681` | op770, and interface quads | texture x vertex colour |
| `0x00014002` | eight interface quads, border quads | the vertex colour alone |

All interface blend states in the captured frame decode to ordinary alpha blending (key `0x126298B`) or additive (`0x122288B`); no constant-factor blend is used there.

**What this leaves:** the display buffer can only be white if (a) the composite's bloom input reads bright although the bloom targets look black at end of frame, (b) the Dynamic Gamma constants are bad on the frames that matter, or (c) a full-viewport flat quad with an opaque white vertex colour is drawn in the interface phase (the white area is exactly the interface viewport, 32,18 1216x684, but the border quads would produce the same edge). One run with the repaired `FP_IDCOLOR=1` (patch 0039) tells which program paints the area.

## Tested and ruled out (lead's own runs, `work\play\leadrun\`, the 19:01 build, same level route)

| Run | One change | Result |
|---|---|---|
| L01 (19:17) | `FP_CONSTBUF=0` (fragment-program constants correct, by recompiling) | Still white: 39% of the picture on the spawn map, 76% in the level. The switch was active (two programs logged 200 and 400 recompiles). **So the frozen constants are a real fault but not the cause of the white view.** |
| L02 (19:21) | `GCM_SUBCH1_2D=1` (graphics sub-channel 1 not treated as 3D state) | Still white: 79.4%, identical to before. No method on sub-channel 1 was reported at all. **The lead's idea that the game's memory-copy command on that channel was scrambling blend state is not supported.** |

Both ideas came from reading code, looked convincing, and were wrong about the white view. What was learned on the way and stays true: the default route treats sub-channel 1 as 3D because two other games use it so (`cellGcmSys.c` about line 3038), while the console's library puts the memory-copy class there (same file, line 1203); and the renderer's switches that rewrite shader text (`FP_IDCOLOR`, `FP_KILL`, `FP_SHOW`, `FP_TEX`) are dead, because they search for text the current translator no longer emits. A lead-owned copy of the integration runner (`work\play\leadrun\run.ps1`: own logs, working folder, pad and link files; the play folder's copy of the exe) lets the lead test one switch in about two and a half minutes without touching a lane.

## Candidates, none proven

0. **A texture unit with nothing bound.** The renderer's texture binding (`rsx_d3d12_backend.c` lines 5065 to 5172) binds a host render target when the offset matches one, else uploads the guest texture only for formats `0x81, 0x85, 0x86-0x88, 0x8B, 0x94, 0x95, 0x9A, 0x9C, 0x9F`, else binds nothing, and a unit with nothing bound samples zero. Not uploaded: `0x9E`, `0x84`, `0x82`, `0x83`, `0x9B`, depth formats with no matching depth surface. A level pass that divides by or blends with a sampled zero goes white; the menus use none of these. Read from code by the lead; the switch `TEX_BINDDBG=<N>` lists every such unit, so one run answers it.
1. **A full-screen pass turns everything white** because one of its inputs is wrong: an exposure or tone-mapping pass fed zeros (a 128x128 target is the usual size of an average-brightness buffer), or a fog pass reading the level's 16x16x16 fog tables wrongly. Lead's reading of the facts above; untested.
2. **The backend picks graphics memory by raw offset alone.** A colour texture and a depth surface can share an offset (the emulator logs that alias about ten thousand times in a match), so a colour read can be handed a depth conversion, or a pass can draw into a replacement resource (`rsx_d3d12_backend.c`, the offscreen target lookup and the depth prepass). Codex lane `white-scene`, read from code; its leading suspect.
3. **The graphics memory remap at level load** leaves a stale record ([system-calls.md](system-calls.md), first ranked difference). Inferred from code.
4. **Transfers between surfaces on sub-channel 1** are routed as 3D methods and can overwrite blend and mask state (Codex lane `white-scene`, read from code).

## A real renderer fault found while looking (18:58): fragment-program constants are frozen

**Read from code by the lead, and flagged independently by the Codex lane `work\wave4\post-chain\`. Whether it is THE cause of the white view is being tested (one level run with `FP_CONSTBUF=0`).**

- The default D3D12 backend caches compiled fragment programs by a hash of their **instructions only** (`rsx_d3d12_backend.c` line 2453, `rsx_fp_code_hash`), on the stated assumption that the shader reads its constants from a per-draw buffer (`fp_k[]`, which the backend does fill every draw, lines 3623 to 3634).
- But the shader translator it calls (`rsx_fp_decompile`, plain mode; `rsx_fp_decompiler.c` lines 409 to 416 and 1394 to 1404) writes each constant into the shader text as a fixed number and declares no constant buffer. Only its "buffered" mode reads constants at draw time, and the backend does not use that mode.
- Result: a program keeps the constants it had the first time it was compiled, and two programs with the same instructions and different constants share one shader. The game's blur X and blur Y programs are such a pair; its Dynamic Gamma, bloom and colour-grade programs get new constants every frame. Menus barely use constants, which fits "menus fine, level wrong". It may also explain the solid panels, the black flag icon and the missing bottom interface.
- How it happened: upstream pull request 392 (merged 2026-10-21) made the cache key code-only when the old translator emitted `fp_k[i]`; the newer translator adopted later does not. No upstream issue or later commit found (searched by the lead, 2026-11-22).
- Today's only correct setting: `FP_CONSTBUF=0` (the hash then includes the constant bytes, so a program recompiles whenever its constants change; slow but right).
- Proper fix: toolkit patch 0036, ready 19:11 (test run by the lead, passes; not yet run in the game).
- **Two more gaps in the same renderer, found by the toolkit lane:** it never applies the **alpha test** to the game's fragment programs (a full-screen layer the console would discard is drawn solid: another candidate for the white view, and for the black flag icon), and 3D textures (the fog tables) are declared 2D while the cube-map handling is dead code. Patches 0037 and 0038 are assigned.

## The game's frame, from the Codex lane (`work\wave4\post-chain\FINDINGS.md`, `passes.tsv`; static reading, not run)

- Order after the scene: Dynamic Gamma preparation (`0x00438108`), then `0x00451498`, `0x00453110`, `0x00450720`, god rays (`0x00451998` calling `0x0044FBB0`), `0x00454330`; then optional passes behind four predicates at `0x003C222C`, `0x003C2240` (bloom and colour grade, `0x00433B70`), `0x003C2254`, `0x003C2268` (motion blur, `0x0043B9D8`); then the interface.
- The 128x128 target is most likely the Dynamic Gamma analysis image, which SPU job 215 reads to compute a response curve; the 640x360 target is most likely the half-size bloom and colour-grade target. Both assignments are inferred from sizes and need the capture to confirm.
- Switches inside the game to turn one pass off (for isolating a fault): Dynamic Gamma enable byte `0x00BBF5A8`; bloom amount float `0x00BBF240`; god rays float `0x00BBDA70`; motion blur call at `0x003C2268` and the bloom and grade predicate call at `0x003C2240` (replace with `li r3,0`); water enable byte `0x00BC7D48`; indoor shadow enable byte `0x00BBE9BA`.

## Switches the renderer already has (read from code, none needs a new patch)

- `TEX_BINDDBG=<N>`: each texture unit left with nothing bound (offset, size, format).
- `TEXFMT_ALL=1`: every distinct texture a draw binds, whatever its format.
- `FRAME_BUDGET=1`, `VBFULL=1`: vertices and draws a frame asked for against what the buffers hold; cut draws.
- `DRAWARGS=<N>`, `VP_SUBMIT=<N>`: per draw, the target, viewport, first texture and pipeline. Capped from process start, so they are used up in the menus unless gated.
- `RT_CLEARDBG=2` (changes the picture): clears each offscreen target to magenta when draws bind it; what is not magenta afterwards was rasterised.
- `RSX_CAP=<frame>:1:1` with `RSX_CAP_DIR`: ordered list of a frame's draws and clears with colour dumps.

## The run that decides

The backend has its own frame capture: `RSX_CAP=<host frame>:1:1` with `RSX_CAP_DIR=<folder>` writes an ordered list of the frame's draws and clears and colour dumps. With `RT_OFFDBG=1` and per-draw lines for the render target, fragment program, blend state and each sampled texture (and what the backend bound for it), look at the dumps in order and find the first pass whose output is white although its inputs are not. Owner: integration lane. In parallel a Codex lane (`work\wave4\post-chain\`) is mapping the game's frame pass by pass, the two small targets, and the in-game switches that turn single passes off.
