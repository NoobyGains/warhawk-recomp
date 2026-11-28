# Vertex data base offset and index (NV4097 0x1738 / 0x173C)

From the renderer lane, 2026-11-28 (patch 0068). Static; the fix is not yet confirmed in a game run. A `[VTXBASE]` line in a run proves Warhawk uses a base.

## What the methods do
- `NV4097_SET_VERTEX_DATA_BASE_OFFSET` (0x1738): one word added to every vertex array offset before the fetch.
- `NV4097_SET_VERTEX_DATA_BASE_INDEX` (0x173C): one word added to every index of an indexed draw.
- libgcm's `cellGcmSetVertexDataBase(baseOffset, baseIndex)` emits header 0x00081738 + two words; 0x00041738 + one word sets the offset alone. No public Sony document; semantics from open implementations.

## Address rules (as RPCS3 and the toolkit model the console)
- Element address = location translation of `((base_offset + array_offset) mod 2^28)` + index × stride. Location = bit 31 of the array OFFSET register. The 28-bit wrap matters (Resistance stores base + offset = 0x1Fxxxxxx and reads local 0x0Fxxxxxx).
- Indexed draw vertex = `(raw index + base_index) & 0xFFFFF`. The primitive-restart compare uses the raw index. Array draws ignore the base index.

## Sources (read for behaviour; RPCS3 is GPL, nothing copied)
- RPCS3 `rpcs3/Emu/RSX/gcm_enums.h` (method numbers), `rpcs3/Emu/RSX/Utils/rsx_utils.h` (`get_vertex_offset_from_base` = `(base + offset) & 0x0FFFFFFF`; `get_index_from_base` = `(index + base) & 0x000FFFFF`; last commit 90b0fbbf42, 2026-10-29), `Core/RSXDrawCommands.cpp`, `VK/VKVertexBuffers.cpp` (only indexed draws rebase).
- ps3recomp #504 "rsx: vertex array addresses wrap at 28 bits" (closed 2026-10-22): `rsx_dsp_resolve_vertex_offset()` / `rsx_dsp_resolve_vertex_index()` in `libs/video/rsx_dispatch.h`, used by the draw-engine, live-draw and vertex-compact paths.

## The trap
- The toolkit has two vertex paths. The draw-engine path applied both bases; the default D3D12 path did not (`rsx_commands.c` had no case for 0x1738/0x173C, `rsx_fetch_attrib` read arrays at their bare offset, the index readers ignored the base index).
- Warhawk emits both: func_004D10D0 writes 0x00041738 (the RE pass's name "SetVertexAttribInputMask" is wrong; the input mask is 0x1FF0); func_006A4158 and func_006AB9F0 write 0x00081738 with two words.
- Symptom of a dropped base: plausible but wrong geometry, or `[VTXWILD] huge finite` positions whose bytes belong to another buffer (run 132 at round end: a float3 stride-16 array over a grid of 16-bit pairs). The round-end link is unproven (run 132 logged no base registers).

## Checking another title quickly
- Grep the lifted C++ for `| 0x1738` next to `<< 16` (the header is built with lis/ori, never one 0x81738 literal).
- One run with the `[VTXBASE]` log: no lines = the title never sets a base and the fix is a no-op.
- Host test with `rsx_process_method` + `rsx_fetch_attrib` only: base 0x100 moves the fetch by 0x100; 0x10000000 wraps to the plain offset; base index 5 turns index 2 into vertex 7 (`tests/test_vertex_data_base.c`; builds and fails on a tree without the fix).
