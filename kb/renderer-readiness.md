# Will the renderer cope with a loaded level? A static audit before the first native match

**Answer:** nothing was found that must stop the first frame, but several things could make it look wrong. The biggest risks are the game's anti-aliased render targets (the emulator logged over ten thousand warnings about one colour and depth surface sharing memory), 3D fog textures, buffer-copy commands that the present path may route wrongly, and blur shaders that differ only in built-in constants. None of this has been seen natively yet: the native build has not drawn a level.

Done 2026-11-22 by lane `work\wave4\rsx-readiness\` (Codex; static reading of the game, the toolkit's Direct3D 12 backend and existing logs; no runs). **Not checked by the lead beyond reading the report**; treat every item as a prediction until the first native level frame. Full report: `FINDINGS.md` there; per-method table: `methods.tsv` (375 graphics methods the game can emit, with backend status, file and line).

## What the game uses

- 720p output with two display buffers; scene rendered into 2560x1440 tiles (strong evidence of 2x2 anti-aliased storage), resolved afterwards.
- 581 texture files: mostly compressed (DXT1/3/5), some uncompressed, 22 volume (3D) textures including the 16x16x16 fog tables every level loads.
- 52 distinct vertex programs and 119 distinct fragment programs across the archives.
- Multiple render targets with per-target masks, separate back-face stencil state, point sprites, two-sided lighting, user clip planes, polygon offset, fog state, indexed and non-indexed triangles, strips, quads and lines.
- Buffer-copy commands (the NV0039 class) and scaled image blits.

## Could stop the first frame (inferred)

1. No final composite or no command progress: a missing buffer copy, a stale blit source, or a label the game waits on that never reaches its value. The screen would stay on "Loading", or show only the HUD.
2. A shader or pipeline that fails to compile, a GPU fence stall, or internal limits (2,048 draw records per frame, upload bounds) dropping the later resolve and HUD draws.

## Could draw a wrong frame (inferred, most likely first)

1. **Aliased colour and depth, and the anti-aliased resolve.** Black scene under the HUD, broken lighting, halos. The emulator's log of a real match has 10,128 warnings about exactly one such alias.
2. **Fog, sky and water inputs.** A 3D texture treated as 2D gives flat or wrong fog and a dark or flickering sky; reflections go wrong if a render target is sampled as a plain texture or clip planes are ignored.
3. **Shader cache and cut-outs.** The horizontal and vertical blur passes have identical instructions and different built-in constants; a cache keyed on instructions can reuse the wrong one. Missing alpha test can fill cut-out shapes solid. `FP_CONSTBUF=0` is a diagnostic for the first.
4. Shared masks and blend state across render targets.
5. Mesh and effects state: base index and primitive restart ignored, polygon offset, user clip, point sprites, two-sided lighting, missing mip levels.
6. **Split-screen:** a whole-target clear can wipe the other player's half; scissor follows the viewport. A separate test from the one-player frame.

## What to switch on for the first native level load

`SCREEN_AS_TEX=0` as always, plus `GCM_FLIPCOUNT=1 GCM_DRAINDBG=1 GCM_DRAINDBG_EVERY=60 D3D12_DROP_STATS_EVERY=1 PERF=1`: count flips and command-buffer progress, the cumulative rendered and dropped draw counts with their reasons, and any "STUCK" or device-removed line. The report's table lists the lines to count for each risk.

## Method worth reusing

The game writes graphics commands through inline SDK macros, so the command numbers are constants in the code: scan the lifted code for the header words and follow the command-buffer cursor to tell real packets from coincidences. For shaders, compare instruction-only hashes with full hashes: identical instructions with different built-in constants are a cache trap.
