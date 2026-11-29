# Patches

The port's changes to the [ps3recomp](https://github.com/sp00nznet/ps3recomp) toolkit (MIT) and to the generated host project. No game code is in here: these patches change the toolkit, and the toolkit translates your own copy of the game on your own PC.

| Folder | What it is | State |
|---|---|---|
| [`ps3recomp/`](ps3recomp/) | 15 patches in order on top of ps3recomp commit `d81c393` (v0.20.0 plus its release-build fix). Together they give the toolkit of the project's current test build, "candidate-4" | Run on real hardware: the 10-minute split-screen soak, run 194 |
| [`project/`](project/) | `0100`: SPU helpers compiled for AVX2, applied to the generated host project (`CMakeLists.txt`, `main.cpp`) | In candidate-4 |
| [`pending/`](pending/) | Finished patches with host tests that pass, but **never run in the game** | Good first tasks: build with one, play, report |

## Apply the series

Run this from the root of your Warhawk checkout. Use a fresh sibling toolkit directory. The source regenerator verifies the base commit, so stage the patches and check the resulting tree before building.

```powershell
$patchFiles = @(Get-ChildItem -LiteralPath 'patches/ps3recomp' -Filter '*.patch' -File | Sort-Object Name)
if ($patchFiles.Count -eq 0) { throw 'The public patch directory is empty.' }
git -c core.autocrlf=false clone https://github.com/sp00nznet/ps3recomp ../ps3recomp
if ($LASTEXITCODE -ne 0) { throw 'Toolkit clone failed.' }
git -C ../ps3recomp config core.autocrlf false
if ($LASTEXITCODE -ne 0) { throw 'Toolkit line-ending setup failed.' }
git -C ../ps3recomp checkout d81c393
if ($LASTEXITCODE -ne 0) { throw 'Pinned toolkit checkout failed.' }
foreach ($patch in $patchFiles) {
    git -C ../ps3recomp apply --index --whitespace=nowarn $patch.FullName
    if ($LASTEXITCODE -ne 0) { throw "Patch failed: $($patch.Name)" }
}
git -C ../ps3recomp write-tree
```

The last line must print `c654980b571be41aafabdc849e7ae4cd9e2ca80f`. That is the exact toolkit tree of candidate-4, checked on 28 Nov 2026 by applying these files to a fresh checkout. Any other value means a patch did not apply cleanly.

The first patch, `0001-run131-replay`, is one commit holding the project's first 67 fixes (firmware services, network loopback, renderer basics). The rest are one fix each.

## Numbering

- `00xx` and `01xx`: fixes, in the order they were made. New fixes take the next free number from **0130** upward; claim it in the issue you are working on.
- `9xxx`: diagnostics (captures, logs, peeks). They do nothing unless their environment variable is set, and they must cost nothing when off. New ones start at **9207**.
- Every patch message states the symptom, the cause, the fix and the check, and every patch comes with a test that fails without it.

## Pending patches

| Patch | What it does | Applies to |
|---|---|---|
| `0080-d3d12-window-letterbox` | Keeps the 16:9 picture letterboxed when the window has another shape; `PS3_WINDOW_LETTERBOX=0` turns it off | toolkit |
| `0091-pad-xinput-radial-deadzone` | Round dead zone for XInput sticks instead of a square one | toolkit, after the series |
| `0101-clang-cl-fp-contract-spelling` | Correct spelling of the floating-point contraction flag for clang-cl | toolkit |
| `0102-vmx-float-helpers-simd` | SIMD versions of the PPU vector float helpers, bit-exact with non-Java mode | toolkit (rebuilds all PPU code) |
| `0103-ppu-avx2-fma-optin` | `PORT_PPU_FMA=ON` builds PPU multiply-add with FMA | host project |
| `0104-spu-float-rz-x86` | SPU float code runs under round-toward-zero like the real SPU (port of upstream PR #632), with a checking mode | toolkit |
| `0105-spu-float-rz-option` | Build option for 0104 (`PORT_SPU_FLOAT_RZ`, `PORT_SPU_FLOAT_RZ_CHECK`) | host project |
| `0122-ppu-float-upstream-844` | Port of upstream PR #844 (PPU float corrections); needs a fresh lift | toolkit (lifter) |

Test order the project planned: 0104 + 0105 with the checking mode on first, then 0101 to 0103, then 0122.
