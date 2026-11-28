# Longshot native Windows technical plan

**Superseded on 2026-11-22.** This plan describes the earlier proof using small test programs. The project has since lifted and built both Warhawk programs and booted them to menus on Windows. See the [knowledge base](../kb/README.md), [01.01 disc lane report](../work/first-lift/REPORT.md), and [01.50 target lane report](../work/port-0150/REPORT.md) for the current evidence.

## 1. The result David wants

David wants the kind of result the Resistance: Fall of Man team shipped. Launch a Windows x64 executable, use native controls and graphics, and play the actual PS3 game on the PC. For Warhawk, the first meaningful demonstration would be a two-player local split-screen match with terrain, sky, vehicles, HUD, and sound. A complete offline release would cover the supported local maps and modes, save settings, and give the player a repeatable setup and launch experience. LAN and online compatibility are later milestones in the original project brief. [Warhawk milestone definitions](../PLAN.md#6-definition-of-playable)

`ps3recomp` translates instructions from the PS3's main PowerPC processor (PPU) and its SPU coprocessors into host-compilable code. `clang-cl` builds that code for Windows x64. The native program also needs a runtime that supplies PS3 services and translates commands for the PS3's RSX graphics processor. Resistance's Windows port uses Direct3D 12 and title-specific runtime changes. The developers built the menu and campaign executables separately and automated their build once those changes existed. [Resistance Windows project](https://github.com/Psyykosis/Resistance-Fall-of-Man-Recomp#how-it-works) · [Resistance technical notes](https://github.com/erikomis/resistance-recomp/blob/main/docs/TECHNICAL.md)

This document records that product goal and provides an execution plan for an **independent native Windows proof of concept built from original small programs**. The proof can establish the same architectural capabilities with controlled inputs. Delivery of a native build of the shipped Warhawk game is outside this execution plan.

## 2. Starting point on this PC

| Component | Evidence | What remains to establish |
|---|---|---|
| Windows x64 compiler | Portable LLVM `clang-cl` 23.1.6 compiled and linked a C++ test with Visual Studio 2022 Build Tools, CMake, and Ninja. The executable ran and its PE header reported AMD64. | Compile and run code emitted by the PS3 lifter through the same host environment. |
| Recompilation toolkit | The local ps3recomp checkout is `v0.20.0` at `d81c393ee72db80ef89aa4464b23c466edda44b0`. Its loader and static analysis tools ran locally. | Verify the Windows runtime build and Windows template with a small generated input. |
| Warhawk executable | The analyzed EU disc identifies as BCES00008, `VERSION` 01.01, and omits `APP_VER`. RPCS3 exported an 8,403,560-byte PPC64 ELF. Static analysis found 20,951 candidate functions and 246 imported library and NID pairs. | The reference result applies to this disc build. The separate PSN package is NPEA00017 with `VERSION` 02.00 and `APP_VER` 01.50. |
| Warhawk runtime coverage | The generated handler table contains registrations for 184 of 246 import pairs (74.8%). RPCS3 created a six-slot SPURS group at startup. The static scan found zero fully embedded SPU ELFs. | The generated-table metric measures registration coverage. The frequency and behavior of runtime-loaded SPU jobs and in-match decoder calls remain unknown. |
| Warhawk reference run | RPCS3 reached the title screen and local menus. Island Outpost failed to reach gameplay on both tested SPU backends. LLVM logged six fatal SPURS DMA operations. ASMJIT logged an RSX semaphore timeout. | The original split-screen gate is red on the tested setup. The failures leave the feasibility of a native build unresolved. |

[Compiler verification script](../work/native-toolchain-check/verify.cmd) · [Phase 0 evidence](PHASE0.md) · [Disc fingerprint](../re/data/builds.json) · [Pinned ps3recomp release](https://github.com/sp00nznet/ps3recomp/releases/tag/v0.20.0)

## 3. Architecture of the proof

1. **Guest fixture.** Build a small original PS3 program from source. Keep the source, compiler version, build flags, ELF hash, intended exit result, and any expected output in the same fixture manifest.
2. **Loader and lifter.** Inspect the ELF's architecture, entry point, load segments, function descriptors, and imports. Generate C and C++ with the pinned tools. Keep generated files in ignored build output and rebuild them from source when an input hash changes.
3. **Host compiler and runtime.** Use the Windows project template for the first link. It connects the generated functions, guest memory, HLE import dispatch, thread support, and graphics runtime through CMake targets. The host executable may still open the original fixture ELF for its mapped image. The translated PPU instructions execute as code compiled into the Windows binary.
4. **Subsystem checks.** Use a standalone SPU fixture to verify one observable job and one data transfer. Use a separate minimal RSX fixture to verify real D3D12 pixels, clear behavior, and synchronization before attempting a moving scene.
5. **Integrated demo.** A small original interactive scene combines those subsystems. Two local control inputs update independent views. A clean Windows workspace must be able to reproduce the result from the same inputs.

The portable compiler and VS environment are already available. The first proof should keep the toolkit at the measured pin. PS3DK can provide the guest compiler and a known-source hello-world example for comparison. PSL1GHT's graphics samples can help verify how a minimal guest submits and flips an RSX frame. Record the exact SDK release or commit before using it, since the current checkout pins only ps3recomp. [ps3recomp Windows template](https://github.com/sp00nznet/ps3recomp/tree/v0.20.0/templates/project) · [PS3DK samples](https://github.com/FirebirdTA01/PS3DK/tree/main/samples) · [PSL1GHT graphics samples](https://github.com/ps3dev/PSL1GHT/tree/master/samples/graphics)

## 4. Work packages and acceptance checks

The paths under `native-proof/` below are proposed deliverables. Generated ELFs, translated code, build trees, and private logs go under `work/native-proof/`. Keep the proof in a dedicated checkout or workspace if it is executed.

### S0. Make the host build reproducible

**Deliverables**  
`native-proof/scripts/build.ps1` and an ignored toolchain manifest.

- [ ] Open the existing x64 Visual Studio environment at `D:\AItools\toolchains\VSBuildTools\VC\Auxiliary\Build\vcvars64.bat`. Select the installed portable `clang-cl.exe` for C and C++ in CMake, and select Ninja explicitly. Put temporary and build files on G: or D:.
- [ ] Record the compiler target, Windows SDK version selected by the environment, Ninja and Python versions, and toolkit commit. Use the checked-in pin and a source checkout for the first runtime build so CMake owns the Windows link dependencies.
- [ ] Configure the runtime with `PS3RECOMP_BUILD_TESTS=ON` and build it at four jobs. Capture the actual build output, launcher return code, and peak system commit.

**Pass check**  
A fresh build directory produces a Windows AMD64 runtime build and the selected CTest programs. A missing compiler, SDK, or mismatched toolkit pin aborts before building. The compiler-only smoke already passed. This package establishes the runtime build as a distinct result. [Windows build flags and tests](https://github.com/sp00nznet/ps3recomp/blob/v0.20.0/docs/BUILDING.md)

### S1. Prove one original PPU program runs natively

**Deliverables**  
`native-proof/fixtures/ppu/guest.c`, `native-proof/fixtures/ppu/fixture.json`, and the initial native runner under `native-proof/host/`.

- [ ] Write a tiny guest program with a deterministic calculation and a result visible to the host. For example, sum the integers from 1 through 10 and expose the exact result `55`. A second fixture should exercise one supported output or exit operation so a print injected by the host cannot masquerade as guest execution.
- [ ] Build it as an ELF with the pinned guest SDK. Verify its architecture and compare its decoded entry and imports with the fixture manifest. Record which output or exit path the guest actually uses.
- [ ] Run the loader and lifter on that ELF. Pass the loader's function list to `ppu_lifter.py --functions` and supply the imports to the lifter's `--hle-stubs` input. Configure the Windows template with `PS3RECOMP_DIR` and `RECOMP_DIR`. Launch the resulting AMD64 executable with the fixture ELF as its argument. Set a fixture-only filesystem root so the sample cannot see any retail content in the workspace.
- [ ] Build a second input with the same structure and a changed operand. Verify the next compiled executable emits the new result. Supply a truncated or wrong-architecture fixture and verify the loader reports failure before launching.

The pinned template's expected executable name is `MyGameRecomp.exe`. Run the template with the native `clang-cl` selected for both C and C++. Its input directory contains the generated `ppu_recomp.h` and adjacent `.c` or `.cpp` files. Check the guest's result and exit marker explicitly. The template can return zero when the entry function returns without a guest exit. [Template configuration](https://github.com/sp00nznet/ps3recomp/blob/v0.20.0/templates/project/CMakeLists.txt#L24) · [Template entry point](https://github.com/sp00nznet/ps3recomp/blob/v0.20.0/templates/project/main.cpp#L429)

**Pass check**  
Both expected values come from translated guest instructions, and the host runner records a clean guest exit. The stock `ps3recomp_boot_smoke` target is gated to Unix in this pin and uses handwritten C with the lifter's interface. The Windows test validates a generated lift through the native template. [Pinned lifter](https://github.com/sp00nznet/ps3recomp/blob/v0.20.0/tools/ppu_lifter.py) · [Upstream boot smoke definition](https://github.com/sp00nznet/ps3recomp/blob/v0.20.0/CMakeLists.txt#L941)

### S2. Validate the runtime contract before application work

**Deliverables**  
`native-proof/tests/run-host-checks.ps1` and a checked list of runtime tests.

- [ ] Enumerate the build's CTest entries before selecting tests. The pinned source defines checks for VM behavior, HLE register and TOC handling, SPU instruction decoding, SPU DMA, and RSX waiting. Record the tests each Windows configuration actually exposes.
- [ ] Run the selected suite with `ctest --test-dir <build> --output-on-failure --no-tests=error`. Treat missing tests and skipped conditions as unverified. Preserve each failing output independently so a later workaround can be reproduced. Inspect the actual output of `spu_dma_repeat`. The pinned script exits successfully on Windows after printing a skip, so the S3 fixture supplies the DMA evidence.
- [ ] Add a fixture-level test that records import execution, such as a single file open against a known fixture path or one controlled thread event. Compare the observed guest return value and side effect.

**Pass check**  
The expected suite is present and passes. The import test shows the named operation actually ran and produced the expected result. A row in the generated HLE table is evidence of registration. This package tests behavior. [Pinned test definitions](https://github.com/sp00nznet/ps3recomp/blob/v0.20.0/CMakeLists.txt)

### S3. Run and measure one SPU job

**Deliverables**  
`native-proof/fixtures/spu/` and measurable SPU dispatch evidence.

- [ ] Write an original SPU fixture. The PPU sends a fixed byte array to the SPU. The SPU transforms it with a documented operation and returns the output. Compare every returned byte and verify the completion event arrives once within a fixed timeout.
- [ ] Exercise one valid aligned DMA transfer and a deterministic error case with an invalid range. Check expected data and error handling. Use the pinned SPU and DMA tests as independent controls where available.
- [ ] Register the lifted SPU program through the Windows template. The template exposes `PORT_SPU_INPUTS` for supplying SPU-bearing ELF inputs. Confirm the generated registration matches the fixture and record whether the lifted implementation ran, whether an interpreter fallback ran, or whether dispatch failed.
- [ ] Capture timing for repeated runs after one warm-up. Record the settings and backend for each measurement so a speed comparison cannot mix lifted and interpreted results.

**Pass check**  
Correct output bytes, one completion, no hangs, and observed execution of the expected lifted code on repeated native runs. Record any fallback as its own result. [SPU template integration](https://github.com/sp00nznet/ps3recomp/blob/v0.20.0/templates/project/CMakeLists.txt#L139)

### S4. Prove one RSX frame reaches D3D12

**Deliverables**  
`native-proof/fixtures/rsx/` and ignored reference image and capture artifacts.

- [ ] Use a simple original drawing fixture with an expected clear color and a few known sample pixels. Add one triangle, a depth test, and at least one clip boundary. Keep it small enough to diagnose a single command or state transition.
- [ ] Run through the Windows D3D12 backend. Capture the adapter, presentation mode, dimensions, and observed frame. Pair the image with explicit pixel or region assertions and a frame deadline. Use a small tolerance only where GPU or shader precision permits differences.
- [ ] Retain the `[rsx] D3D12 backend init OK -- window open` startup marker. The pinned `rsx_present_policy`, `rsx_gpu_wait`, and `rsx_fence_wait` programs exercise helper logic and complement the pixel check.
- [ ] Add a second frame that changes a color or transform. Verify it differs from the first at known pixels. Check that both frame submissions finish before the next frame uses their targets.

**Pass check**  
Native presentation on the D3D12 path, expected pixels on both frames, and no renderer timeout. Headless command validation and a runtime banner are useful intermediate evidence. The frame test establishes the visual result. [Windows D3D12 backend notes](https://github.com/sp00nznet/ps3recomp/blob/v0.20.0/docs/BUILDING.md#graphics-backends)

### S5. Integrate an original two-view demo

**Deliverables**  
`native-proof/demo/`, a local launch script, and a short validation report.

- [ ] Combine the verified CPU, SPU, and rendering paths in a tiny original scene. Give the two views distinct controls and a small on-screen state indicator so each input can be verified independently.
- [ ] Add basic audio and a settings round trip if those capabilities are included in the demo's goal. Use source-generated test audio and a fixture-specific settings directory.
- [ ] Run the packaged executable on Windows with RPCS3 closed. Verify a fresh launch, both inputs, both views, one repeated run, and normal exit. Capture session duration and any visible rendering faults. Use a fixed two-minute scripted run as the first stability check.
- [ ] Put the input hashes, exact verification commands, exit codes, runtime version, and known gaps in the final report. Recreate the demo from fresh paths before calling it complete.

**Pass check**  
A repeatable Windows x64 demo runs independently of the emulator and clears every fixture check. The result validates an architecture and toolchain. The Warhawk playability rungs retain their separate game-specific acceptance criteria.

## 5. How to handle failures

| Symptom | First evidence to collect | What counts as a fix |
|---|---|---|
| PE executable fails to link | First compiler or linker diagnostic, architecture, SDK path, and target dependencies | Fresh configure and link succeed, and the AMD64 binary runs. |
| Lifted PPU output is wrong | Fixture hash, input values, entry and TOC, first divergent instruction or import | The same small input produces the expected output on repeated runs. |
| SPU job hangs or transfers the wrong bytes | Program identity, dispatch mode, transfer size and alignment, completion state, and first divergent byte | The failing fixture reproduces the issue and passes after the smallest runtime correction. |
| Frame renders black or stalls | Backend, first bad submission, target dimensions, fence or semaphore state, and expected sample pixels | The pixels and frame deadline pass in the intended hardware backend. |
| Performance changes after a fix | Same inputs, backend, logging level, warm-up, duration, and host build | Repeatable timings at fixed settings with functional checks still passing. |

When a runtime change is needed, capture the failing synthetic case first. Tie each correction to one observed behavior and add a focused regression check. Keep all-channel tracing bounded. During the Warhawk investigation it produced a large startup log and materially reduced the displayed frame rate, so use targeted channels for timed tests.

## 6. Team and progress reporting

- **Lead.** Use the strongest available model for architecture, decisions, cross-cutting diagnosis, and final review. The lead owns scope and integrates the evidence.
- **Worker.** Use a lower-cost model for a bounded fixture, build task, or independent verification. Assign one owner per file or mutable subsystem and a concrete pass check before starting.
- **Verification.** Run the Windows end-to-end checks after integration. Record direct execution evidence, failed tests, and any skipped checks. Use the two active slots available in the current session for the lead and one specialist. Reuse the specialist slot for an independent review after implementation.
- **Machine.** Keep native build and lift parallelism at four jobs initially. Keep temporary files, artifacts, and dependencies on G: or D:. Check system commit before long runs and stay below the existing 120 GB project ceiling. [Project machine rules](../PLAN.md#10-machine-rules-every-brief-carries-these)

The progress bar should report verified outcomes. The existing `tools/progress.ps1` reports Warhawk's Phase 0 inputs and native playability milestones. For the independent proof, report the S0–S5 package results separately. Tool installation, a compiler smoke test, a translated program that runs, and an interactive demo are four different results. [Longshot progress command](../tools/progress.ps1)

## 7. Completion criteria

The proof is complete when a fresh Windows x64 build reproduces known PPU output, records one lifted SPU dispatch with correct results, presents verified D3D12 frames, and runs the two-view original demo for two minutes with both controls verified. The package must include its source inputs, reproducible build entry point, manifest, and verification report.

David's larger product goal is measured against Warhawk's offline playability rungs. The evidence at this writing is **2/3 reference inputs available and 0/4 native playability rungs verified**. The successful LLVM install closes the compiler gap. The tested Warhawk reference setup failed before gameplay. [Original playability gates](../PLAN.md#6-definition-of-playable) · [Phase 0 verdict](PHASE0.md)
