# Flag stretched across the screen, junk ground meshes and dim sunlight: two renderer faults (fixed 2026-11-22)

**Status: both fixed by toolkit patches, confirmed in the game by the lead's runs L20 to L26, installed in the owner's launcher (build 47964C88D3FD, toolkit 0038 to 0060).** Pictures: `work/play/flag-stretched-before-after.png`, `native-level-stripfix-vs-real.png`, `native-level-sunlight-vs-real.png`.

## 1. The strip-cut marker was drawn as a vertex (patch 0057)

- **Seen:** the owner reported "the flag is glitching when loading in to the game, flickering all over the screen"; pictures showed a striped band stretched across the spawn map, different every frame, and olive and purple streaks where the level's sky should be.
- **Cause:** the game draws many things (the flag's cloth, ground meshes, some interface pieces) as indexed triangle strips and uses index 65535 as a cut marker, switching the feature on and off around those draws (`NV4097_SET_RESTART_INDEX_ENABLE` 0x1DAC, `NV4097_SET_RESTART_INDEX` 0x1DB0). The default D3D12 renderer had no handling for it: it fetched "vertex 65535" from memory far beyond the vertex buffer and drew triangles to it. For static level meshes that memory is always the same (fixed streaks); for the flag's per-frame buffer it changes every frame.
- **How it was found:** a log of vertex positions that are not finite or absurdly large (patches 0052, 0053), with the text program filtered out, showed that EVERY such vertex in a run was index 65535 (run L20: 41 lines, the cap). The reverse-engineering pass had already told us the ground meshes are indexed strips "with primitive restart" and the cloth is drawn the same way.
- **Fix:** 0057 tracks the two registers and honours them in every strip, fan, quad-strip and list path; a strip sent in several batches inside one begin/end is now one continuous strip (the two triangles at each batch seam used to be lost). `RSX_RESTART=0` restores the old behaviour; `RSX_RESTART=2` forces the cut.
- **Check:** wild-vertex lines 41 before, 0 after; no stretched band in any spawn-map picture; sky and ground right (runs L21 with the lead's 25-line experiment, L23 with the patch alone on default switches; the log shows the game enabling the feature with marker 0xFFFF).
- **Ideas ruled out on the way, each by evidence:** the cloth job finishing after its draw (the game releases its draw commands only after waiting for the job lists, and the toolkit never reads past that point); a wrong clock feeding the cloth step (the toolkit returns the console's time-base); an SPU instruction modelled inexactly in the cloth or subdivision job (the 32-byte-vertex meshes are static level data that no job writes).

## 2. Depth-format texture bindings were dropped, so every sun-lit surface was in shadow (patch 0060)

- **Seen:** the level picture was darker than the real game (whole-picture mean 60 against 78). Measured region by region: sky and hills equal; sun-lit ground and the soldier at 0.6 to 0.7 of the real brightness.
- **Cause:** the game renders shadow maps every frame and binds them as depth-format textures (DEPTH24_D8, DEPTH16). The one function that records a texture binding (`d3d12_bind_texture`) accepted a fixed list of colour formats and silently dropped the rest; the unit stayed empty and the shader read 0 from it: the sun term was multiplied by "fully shadowed". Every scene draw in a capture showed "texture units set: 14 of 16".
- **Fix:** 0060 records and binds depth-format textures (a float copy of the depth surface), passes the shadow comparison to the shader translator for those units (the helpers existed and were used only by the other draw engine), and prints a `[TEXDROP]` line for any binding still dropped. `RSX_DEPTH_TEX=0` restores the old behaviour.
- **Check (run L26 against L25, whole-window pictures, same moment):** sky 120/78/55 unchanged; ground 77/45/29 to 123/70/42 (real about 116/71/43); soldier 85/57/40 to 152/102/66 (real about 140); mean 60 to 74 against 78 (the real picture has a white tutorial box open). No `[TEXDROP]` line.
- **Ruled out on the way, each by measurement:** the exposure curve (the brightness job's record did not move: fixed separately by 0054 + 0058, which write the 128x128 analysis picture back into game memory, after which its values move and are sane); bloom (black because nothing was bright); texture and output gamma flags (never used in the frame); lighting constants (sane); the channel order on samplers bound to render targets (0059: a real defect, no visible effect here); a wrong shadow comparison mode (the lead's first idea: the bindings were not wrong, they were missing).
- **Not yet checked:** shadows cast by objects while moving; other levels; why the soldier reads slightly brighter than the real one.

## Lessons (also in the skill)

- A count taken from what a renderer RECORDS says nothing about what it DROPS: log the drops.
- When a lit scene is dim and unlit parts match, look for a missing shadow or light input before touching tone mapping.
- A screenshot helper that is not DPI-aware crops a DPI-aware window: a brightness comparison made from a cropped picture (76 against 78) was wrong and was withdrawn after a whole-window re-run.
- Five theories were written down and tested for the flag; the one-line log (which vertex index is wild) ended it in one run.
