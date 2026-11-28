# D3D12 backend regressions on a PS3 recomp: how the 2026-11-28 frame-rate drop was found

Checked by the lead against runs 150-158 (`work\port-0150\logs`) and the integration/renderer lane reports (`work\team\lead-20261128\`).

- **Symptom:** Training fell from 29.9 fps (22 Nov, toolkit ≤0051) to 13.7 fps (launcher 47964C88, toolkit ≤0060); split-screen 5.7 fps; WARP almost as fast as the RTX (not GPU-bound).
- **Bisect with switches first:** each toolkit patch has an env switch; one switch per run on a fixed route, then all at once (run 153: 30.9 fps), then singles again. Judge by ms per frame (`PERF=1`, `D3D12_VSYNC=0`), not fps: vsync quantises 30 → 15, so a single fix can save 10 ms and show almost no fps change (run 154).
- **Cause (proven):** toolkit 0052/0053's diagnostic `vtx_wild_check` read each converted vertex's position back from `vp_vb_mapped`, a persistently mapped `D3D12_HEAP_TYPE_UPLOAD` buffer. Upload heaps are write-combined: CPU reads are uncached and drain the WC buffers. About 390 ns per vertex (game) / 2487 vs 33 ns (renderer's host bench at /O2) = 47 ms per frame at 120k vertices. Runs 157/158: indexed upload 52.6 → 6.0 ms per frame. Fix 0063: check a local copy, then store.
- **Rule:** never read from a mapped UPLOAD heap on the CPU. A diagnostic that "only reads" what it just wrote can cost 75x. Benchmark new per-vertex/per-draw hooks with the real heap type on the real adapter; a malloc buffer hides it. Sources: NVIDIA "Optimizing DX12 resource uploads to the GPU using CPU-visible VRAM"; GPUOpen "Effective use of D3D12_HEAP_TYPE_GPU_UPLOAD".
- **Every diagnostic must cost nothing when off, and be measured when on.**
- **Render-target caches:** key on everything that makes a resource different (offset AND view/format kind). An offset-only key made the 0060 shadow-map colour target and its float depth copy rebuild each other twice per batch (about 10 ms per frame; fix 0061).
- **Never Release a D3D12 object the open command list references.** `wait_for_gpu` covers only submitted work; defer the release to after the list's fence (D3D12 debug ID 921).
- **Count creations and drops in the log** (`[OFFRT] recreate`, `[DSDROP]`, `[RTDROP]`). A silent `-1` fallback looks like a rendering bug.
- **Device loss without DRED** (WARP gave none): write `WriteBufferImmediate` MARKER_IN/OUT into a persistently mapped READBACK buffer around each draw; it can still be read after removal (patch 9201, verified with `ID3D12Device5::RemoveDevice` on WARP).
- **Host tests:** include the backend .c, stub the guest calls, drive the device-free decision functions; for timing tests use the hardware adapter and a ratio threshold.

## Addendum from the integration lane (same night)
- Old logs with `GCM_FLIPCOUNT=1` give flips per second per 10 s for free: menus pinned at 30 while the level drops points at per-draw or per-vertex CPU cost, not pacing.
- `VTX_STATS=1` gives conversions per second and indexed-upload ms per second: divide for ns per vertex; anything over about 50 ns is suspicious.
- A faster build reaches code a slow one never did: after the fix, split-screen hit `[ppu] FATAL: stuck calling 0x00340B4C` (an unrecovered jump table, which also leaks 0x90 of stack per call). Grep the lifted C++ for a bare `ps3_indirect_call(ctx); return;` after an indexed load, and check sp at the abort.
- Shell trap: sed and heredocs mangle Windows backslash paths in .cmd files; write them with a file tool.
