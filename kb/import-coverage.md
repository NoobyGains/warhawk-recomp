# Measuring True HLE Import Coverage on a `ps3recomp` Port

## What the job is
Determine, for every firmware import of a PS3 ELF, whether `ps3recomp` actually implements it with real behaviour, answers it with a stand-in (or broken ABI), or leaves it unregistered—then name unnamed NIDs and rank gaps in execution order.

## Exact steps that worked
1. **Collect every registration source, not just `ppu_hle_nids.cpp`.** Read `templates/project/main.cpp` to see all init calls, then parse every `ps3_hle_register`, `ps3_hle_register_ctx`, and static export table across:
   - generated `ppu_hle_nids.cpp` (`g_hle_nids`, integer-only adapter `hle_generic`);
   - `runtime/ppu/ppu_sysprx.cpp` (`g_ctx`: overrides `g_hle_nids`, first match wins) plus its sub-registrars (`np_score_register_ctx`, `cellSaveData_register_ctx_handlers`, `avconf_register_ctx`, and env-gated `ps3_net_host_register` in `libs/network/sysNet.c`);
   - `runtime/ppu/ppu_fs.cpp` (`g_ctx`, overrides `libs/filesystem/cellFs.c`);
   - `runtime/syscalls/lv2_register.c` (`g_ctx`).
2. **Resolve unnamed NIDs by hashing public symbol lists, not hex web search.** RPCS3 registers exports via `REG_FUNC(mod, name)` without hex literals, so searching `0xDEADBEEF` online usually misses. Fetch public RPCS3 `rpcs3/Emu/Cell/Modules/*.cpp` (for names/behaviour only; GPL, copy nothing) and hash every identifier with `SHA1(name + 6759659904250490566427499489741A)[:4]` little-endian (`tools/nid_database.py`). An exact SHA-1 match proves the name.
3. **Audit every registered handler body.** Map each registered C symbol to its definition in `libs/` or `runtime/ppu/` and read its body to separate real behaviour from stubs, hardcoded answers, env-gated mocks, and ABI bugs.
4. **Sort by trace + SDK phase, then check sibling ports.** Cross-reference emulator/native traces (`boot-trace.tsv`, first-lift unresolved log) to separate boot/menu/local-play blockers from online/store/trophy extras, and diff against reference ports (e.g. `rfom`).

## Traps to watch for
- **Generated table undercounts `ctx` and POSIX exports.** `tools/gen_hle_nids.py` only scans `libs/**` for functions starting with `cell|sys|sce|_sys`, so `sysPrxForUser` CRT hooks, `ppu_fs.cpp`, `_cellGcmInitBody`, and BSD-named `sys_net` exports (`socket`, `bind`, `recvfrom`, `inet_ntoa`) never appear in `coverage.md`.
- **Env-gated registrations look missing or implemented depending on mode.** `libs/network/sysNet.c` registers 26 real host-socket handlers only when `PS3_NET_ONLINE` is set; offline defaults leave 9+ `sys_net` imports unregistered (including pure string helpers `inet_ntoa`/`inet_aton`) and mask 13 others with offline mocks.
- **`hle_generic` silently breaks floating-point and >8-arg imports.** `ppu_hle.cpp` invokes generated-table handlers with `gpr[3..10]` only, never loading `fpr[1..]`. Any table-registered function taking `float`/`double` (e.g. `cellFontSetScalePixel`, `cellFontRenderCharGlyphImage`, `cellAudioSetPortLevel`) reads garbage `XMM` registers and misaligns trailing pointer args unless registered via `ps3_hle_register_ctx`.
- **Silent stub bugs worse than missing NIDs.** Watch for: `vm_write32` into `u16*` out-params (`cellOskDialogGetSize`), extra-arg writes corrupting guest registers (`cellMicRead` writing `r6`), invented init flags games never call (`s_osk_initialized`), split VFS paths (`cellFsRename` on `cellFs.c` ignoring `PS3_HDD0_ROOT`), and unresolved `CELL_OK` defaults inverting "not present" checks (`cellGameGetHomeLaunchOptionPath` needing `CELL_GAME_ERROR_NOAPP`).
- **Invented export names in `libs/`.** Check exact PS3 names (`cellKbRead` vs `cellKbGetData`, `cellFontInitLibraryFreeTypeWithRevision` vs `cellFontFTInit`, `sceNpCommerce*` v1 vs `sceNpCommerce2*`).

## How to tell a good result from a bad one
- **Good:** every import has an exact `file:line` for registration and implementation, `implemented + stand-in + not_registered == total`, every newly named NID passes SHA-1 verification, conditional registrations are explicitly separated from truly missing ones, and registered stubs are audited for ABI/endianness defects.
- **Bad:** trusting `coverage.md` counts as ground truth, leaving `0x...` NIDs unnamed after a failed hex search, or marking a registered function "implemented" without reading its body and checking its PPC64 float/pointer ABI.

## Checked by the lead (2026-11-22)

Source lane: `work/wave2/imports-0150/` (Antigravity, Gemini 4 Neon). A firmware function's identifier (NID) is the first four bytes of the SHA-1 of its name plus a fixed suffix, so a claimed name can be proven: I recomputed eight of the lane's names (including the previously unnamed ones) and all eight give the claimed identifier. Two cited source locations were opened and match. Full table: `work/wave2/imports-0150/imports-0150.tsv`; report: `REPORT.md` in that folder.

Check a name yourself:

```python
import hashlib, struct
SUFFIX = bytes.fromhex("6759659904250490566427499489741A")
nid = lambda name: struct.unpack("<I", hashlib.sha1(name.encode() + SUFFIX).digest()[:4])[0]
hex(nid("sys_initialize_tls"))   # 0x744680a2
```

## Warhawk 01.50 result

| | Count |
|---|---|
| Firmware functions imported | 282 |
| Implemented with real behaviour | 153 |
| Registered, but only a stand-in answer | 70 |
| Not registered by default | 59 (9 of them are network calls that are registered only in the real-socket mode) |

So true coverage is 223 of 282 registered (79%), not the 69.9% the generated table alone shows, and about half the imports have real behaviour. All 39 identifiers the toolkit's database could not name are now named: 19 are store (commerce) functions, 9 are web-browser functions, 3 microphone, 3 socket helpers, and the rest individual ones.

The first ten to implement or fix, in the order the game meets them: the game-data check (already patched), `cellGameGetHomeLaunchOptionPath` (new in 01.50; must answer "no application", not success), two font start-up functions and three font drawing functions (and three registered font functions that take floating-point arguments through an integer-only handler), `cellOskDialogAddSupportLanguage`, `cellAudioSetPortLevel`, `cellKbRead`, the on-screen keyboard load and unload pair, and the network state and information pair for a loopback mode.

Rule the lane's result supports: do not implement these speculatively. Use the table to explain a symptom, then fix that one function as a numbered patch with a check.

## After the first toolkit patch round (2026-11-22, lane `work\wave4\imports-fix\`, Claude Sonnet)

Checked by the lead: re-ran `test_netctl_offline_state` (343 checks), `test_game_home_launch` and `test_lwmutex_fifo` (33 checks) in `D:\tmp\warhawk-imports-fix-build\`, all pass; the integration lane applied 0008 to 0012 one at a time and its runs 24, 26 and 28 to 30 reach the Main Menu with text and sound and **no unresolved import left at boot**.

| Patch | What it fixes |
|---|---|
| 0008 | `cellGameGetHomeLaunchOptionPath` answers "no application" (`0x8002CB08`) instead of a fake success. Not yet called by any native run |
| 0009 | `sceNpDrmProcessExitSpawn` fails and logs instead of a fake success. The error code is the worker's choice, not checked against firmware. Not yet reached |
| 0010 | `cellFont`: six missing functions (including the FreeType start-up and font-set open that every boot called), three functions that take float arguments now read them, renderer create/bind/destroy match the SDK's argument shape |
| 0011 | `cellKbRead` registered (the game read an unwritten key buffer every frame); on-screen keyboard start-up and language calls |
| 0012 | Upstream pull request 822 restored (lwmutex unlock hands over to the oldest waiter), with the test it lacked. Issue 843's other two losses are not used by 01.50 (it imports neither function) |
| 0013 | **The first boot difference** (`kb\boot-reference-0150.md`): after `cellNetCtlInit`, an offline `cellNetCtlGetState` answers success with state "disconnected". `PS3_NETCTL_STATE_FAIL=1` restores the old failing answer, kept because the worker could not prove the other game it was written for is safe without it |

Counts over the 282 imports, with the integration series' network patches counted (they apply in loopback mode): before 153 implemented, 70 stand-in, 59 unregistered; after 205, 39 and 38. Table: `work\wave4\imports-fix\imports-status-after.tsv`.

Two hypotheses that were tested and were wrong, so nobody repeats them: the fake success of `cellKbRead` is **not** why the intro movies and title were skipped (making all unresolved calls fail changed nothing: run 27), and pressing Back does **not** leave the ticket retry loop in loopback mode (run 31).

Still open from this lane's notes: `cellAudioSetPortLevel` (float argument) unregistered, volume stays at 1.0; the microphone calls claim a microphone exists; this PC has no system font, so `cellFont` text comes out empty unless the game opens its own font file (the menu text is fine, so the menu does not depend on it).

**Later the same day:** 0014 (review fixes at the network boundary), 0015 (review fixes in file handling and game-data creation) and 0016 (loopback mode is "link up, signed out" by default, `cellNetCtlGetInfo` answers matched to the emulator, the Local Games call sequence replayed in a test; the local sign-in of 0007 now needs `PS3_NP_LOCAL_SIGNIN=1`). Each fix in 0014 and 0015 had a test that failed first, except two timing races. Numbering rule from here on: `work\team\TEAM-RULES.md`, last section.


**Evening round (2026-11-22, 18:10 to 18:46), patches 0026 to 0030**, each proven on a fresh clone by the toolkit lane; list and one-line summaries in `work\wave4\imports-fix\ready.txt`:

- **0026** `PS3_NET_LOOPBACK_IP=127.a.b.c`: the loopback address an instance binds and reports, so two native instances and the emulator can each have their own (emulator 127.0.0.1, integration 127.0.0.2, harness 127.0.0.3, play build 127.0.0.4).
- **0027** a zero-size SPU transfer is a valid no-op and no longer logs "REJECTED" (it had been using up the 8-line log budget).
- **0029** (replaces 0028) the transfer-size channel keeps its low 16 bits by default; `SPU_MFC_SIZE_NOMASK=1` goes back. **Confirmed in the game** by integration runs 61 and 62: without it the collision job's result is dropped and the soldier dies on spawn; with it he lives ([path-to-level.md](path-to-level.md)). Basis: the Cell SDK channel table and the Linux `spu.h` describe the channel as 16 bits; what hardware does with higher bits is not sourced.
- **0030** SPURS scheduling, both halves, on by default, `SPURS_SCHED=0` goes back. (1) The policy module's poll is answered with the workload the SPU should serve: the module's own id (keep running) unless a better-ranked asking workload has no idle SPU, then one SPU yields once. (2) A free SPU goes to the best asking workload (readiness, priority, urgency, balance, then rotation), not the next in rotation. Rule taken from Sony's published description of the kernel (US 2007/0198628 A1), not from any emulator or from the other port's code. `SPURS_SCHED_LOG=1` prints dispatches, yields and polls per workload every 5 s. **Checked by the lead:** `run_spu_tests.ps1` on the lane's fresh clone, all five tests pass (18:45), and the changed poll line read in the patch. **Not yet shown:** that the sound workload (10) is served in the game; that needs a run.

- **0031** exit save: after a quit request the host quit thread keeps the graphics command queue serviced (labels, flips, reference written; nothing drawn or presented) once nobody else has walked it for 100 ms, until the guest exits or the grace time ends. The default `PS3_QUIT_GRACE_MS` goes from 3000 to 10000 (the emulator needed 2.4 to 4.6 s after the request). New `[quit]` log lines show the request delivered, the take-over and the queue position every 500 ms. **Checked by the lead (18:50):** `tools\test_gcm_quit_service.py` on the fresh clone passes. **Not yet shown:** that the real game's shutdown was stuck on the graphics side; a graceful run decides.

- **0032** background-music status: constants and layout corrected, so the game no longer believes the player's own music is playing ([silent-music.md](silent-music.md)). Test run by the lead (18:54), passes. Not yet heard in the game.

- **0033** rejected SPU transfers are logged per image and code address (first 3 of each pair) with a running and an at-exit summary line, so a silently dropped transfer can no longer hide behind another's log budget. Logging only. Test run by the lead (18:58), passes.

- **0034** the SPU interpreter and its single-step path now execute the ordering fence for `sync`, `dsync` and `syncc` (they did nothing; the translated code already did). **0035** seven SPU helper routines rewritten in unsigned arithmetic to remove signed-overflow undefined behaviour (the old header stops under the undefined-behaviour sanitiser, the new one runs clean). Both are correctness only, no visible change expected. All ten lane tests run by the lead (19:02), pass.

- **0036** renderer: fragment programs are compiled in the form that reads their constants from a per-draw buffer, filled from the program's own bytes when the draw is recorded, so constants the game patches every frame take effect (they were frozen at first compile: [white-scene.md](white-scene.md)). The cache key stays code-only. Programs with more than 64 constants fall back to fixed numbers keyed on their bytes; `FP_CONSTBUF=0` keeps the old all-fixed behaviour as a reference. A second fault found and fixed on the way: two of the routines that walk a program's constants disagreed with the translator on programs with branches, so constants could land in the wrong slots. Test `tools\test_fp_const_buffer.py` (27 checks, no graphics card needed) run by the lead (19:11), passes. **Not run:** any test on a real graphics device, and the game.

Two more renderer gaps the lane found while there (not yet fixed): the default renderer **never applies the alpha test** to the game's fragment programs (cut-out sprites and foliage would be drawn solid), and its cube-map handling is dead code while 3D textures are declared as 2D.

- **0037** renderer: the alpha test is applied to the game's fragment programs. A fragment whose alpha fails the compare is discarded before blending and depth writes. The compare function is part of the pipeline key; the reference value is read per draw. `NO_ALPHATEST=1` turns it off for comparison. Test `tools/test_fp_alpha_test.py` (1752 checks over the eight functions, edge values and all output shapes) run by the lead (19:15), passes. **Not run:** on a graphics device or in the game.

- **0038** renderer: cube and volume textures. Units are declared and uploaded as cube or 3D textures (every slice of a volume decoded; swizzled, linear and block-compressed layouts), the views match what the shader declares, and the face stride of DXT3/5 cubes is corrected. `RSX_VOLUME_TEX=0` and `RSX_CUBE_TEX=0` turn the halves off. Only the top mip of a volume is uploaded. Test (57 CPU-side checks) run by the lead (19:25), passes.
- **0039** renderer diagnostics repaired: `FP_IDCOLOR=1` (a flat colour per fragment program, by code hash), `FP_IDCOLOR_ONLY=<list>`, `FP_SKIP=<list>` (listed programs draw nothing), `FP_TEX=<unit>`. They had been searching for text the current translator never emits. Test (179 checks, and 70 shader variants compiled by the real HLSL compiler, the first real compile check of the 0036 to 0038 forms) run by the lead (19:29), passes. Still dead and left alone: `FP_ONE`, `FP_SHOW`, `FP_KILL`, `FP_FORCE`.
- None of 0036 to 0039 has been run on a graphics device or in the game yet.

- **0040** `PS3_NICKNAME=<name>`: the name the game shows for the player (up to 127 UTF-8 bytes, read correctly from the Windows environment, control characters dropped). Test run by the lead (19:35), passes.

**Confirmed in the game by the integration lane's rebuild on 0001 to 0037 (runs 74 to 78, checked by the lead):** 0029 (default size mask: soldier alive, zero rejected transfers), 0030 (the sound workload gets an SPU: 4,832 dispatches in a five-second window), 0031 (exit and save: [exit-save.md](exit-save.md)), 0032 (music on the title and in the level), 0036 (the minimap flag icon is right; it was a large black-outlined flag). 0037 (alpha test) changes nothing visible in the Training level. Neither 0036 nor 0037 removes the white 3D view. 0038 to 0040 are not yet in a build.

- **0041** frame capture per draw: `RSX_CAP_OPS`, `RSX_CAP_FULL`, `RSX_CAP_AT` ([white-scene.md](white-scene.md)). Print and dump only. Test (53 checks, built against the real backend source) run by the lead through the lane's compiler wrapper (19:49), passes; the per-draw readback itself has only been compiled. Three findings came with it: the backend **ignores the guest scissor**, it **never sets a blend factor** (constant-factor blends see white), and a disabled vertex attribute is fed from the constant register (reset value 0,0,0,1), not from an opaque-white default.

- **0042** capture additions (print only): each draw line carries its depth-surface offset, and one line per frame reports when the reduced-viewport substitution replaces a sampler. Capture test run by the lead (19:52), 54 of 54 pass.

- **0043** renderer: the guest scissor is honoured per draw and for ordered clears (it was ignored: the backend scissored to the viewport). An empty or off-target scissor draws nothing. `RSX_SCISSOR=0` restores the old behaviour. Test (26 checks, and 3 with the switch off) run by the lead (19:58), passes. Not yet run in the game: the integration lane is building it in now.

- **0044** renderer: the blend colour is stored and applied (`OMSetBlendFactor`) for draws that blend with a constant factor; `RSX_BLEND_COLOR=0` turns it off. **0045** the console's power-on graphics defaults at state initialisation (depth-clear value far, blend equation and factors, front face, viewport scale and offset, sampler defaults; table in the patch header); `RSX_POWERON_DEFAULTS=0` restores the old start state. **0046** a flip requested directly applies the same state reset an in-queue flip does (replaces the integration stop-gap 9004). **0047** `RSX_FLIP_RESET_FULL=1` (off by default) re-applies the whole power-on image at every flip, as the emulator does. Tests for all four run by the lead, pass.
- **First device run of 0038 to 0044 (lead's build, 20:20):** all ran without errors; 0043 removed the dashed curve; 0041 found the white-painting draw on its first use; 0039's `FP_SKIP` gives the visible level. 0045 to 0047 are not yet in a build.

- **0048** user clip planes in the default renderer (the game sets none for the draws that were white; kept as a correct feature). **0049** capture: a draw's vertex program (length, hash, outputs, skipped or special instructions), the constants it reads with their values as issued, the raw position range. **0050** capture: the guest viewport scale and offset against what the renderer maps. **0051** depth clipping honours the game's near/far clip control ([white-scene.md](white-scene.md)). Tests for all run by the lane; 0048 to 0051 run on the device by the lead (run L17) without an error line; 0051 is the fix for the white level view.
- **State at 20:59:** toolkit patches 0008 to 0051 on the integration tree, with no private change, give a level that looks like the real game apart from the sky and the brightness. The lead's build of that set: `D:/tmp/lead-build/rel/WarhawkRecomp.exe`.

Queued for the lane: the sky (horizontal streaks in the main scene, although the 512x512 pre-pass shows a proper sky) and the brightness (mean 57 against 78), from captures; then DPI awareness for the window (fix-list item 19). The other SPU semantics rows wait for reference vectors.
