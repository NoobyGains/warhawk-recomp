# Build Warhawk from your own copy on Windows

Run the commands below from the root of this repository. The builder replays the public candidate-4 patches, translates your own decrypted program, and builds a Windows executable. With the installed game inputs it can also assemble a private play folder.

## Prerequisites

| Input | Required layout |
|---|---|
| Decrypted 01.50 program | The European BCES00008 update ELF. Expected SHA-256 `f8da164d6a2b5baf9b71f5b8cad3f8d1cec01ec6be182f093cf59babe5d520ab`. |
| FFmpeg 9 shared development build | Supply its root containing `include/libavcodec/avcodec.h` and `bin/avcodec-63.dll`, `avutil-61.dll` and `swresample-7.dll`. |
| Disc, installed title and firmware (for `-StagePlay`) | The disc root contains `PS3_DISC.SFB` and `PS3_GAME`. The installed `dev_hdd0/game/BCES00008` must contain the base install and 01.50 update. The firmware `dev_flash` must contain `data/font`. Use local copies from your own installation. |

Use 64-bit Windows, PowerShell 7, Git, Python 3.11 or newer, CMake 3.20 or newer, Ninja and the Visual Studio C++ x64 build tools with a Windows SDK. Install LLVM with `clang-cl.exe`, `lld-link.exe` and `llvm-rc.exe` in the same directory. The reference compiler is clang-cl 23.1.6. Candidate-4 uses AVX2 at runtime. The build calls CMake in the x64 Visual Studio environment. It accepts `-VcVarsPath` for a nonstandard installation. [Microsoft CMake environment documentation](https://learn.microsoft.com/en-us/cpp/build/cmake-presets-vs?view=msvc-170)

Install the upstream Python dependencies for the interpreter you plan to use. For example, prepare a virtual environment outside the source tree. [Pinned toolkit requirements](https://github.com/sp00nznet/ps3recomp/blob/d81c393ee72db80ef89aa4464b23c466edda44b0/requirements.txt)

```powershell
python -m venv D:/build-tools/warhawk-venv
D:/build-tools/warhawk-venv/Scripts/python.exe -m pip install -r https://raw.githubusercontent.com/sp00nznet/ps3recomp/d81c393ee72db80ef89aa4464b23c466edda44b0/requirements.txt
```

## Build and stage

Replace the sample paths with your local inputs. Choose a **new** output directory outside the repository and outside your input folders. Its parent must already exist.

```powershell
pwsh -File tools/build_from_source.ps1 -OutputRoot D:/Warhawk/build-01 `
  -ElfPath D:/owned/EBOOT-0150.elf -FfmpegRoot D:/build-tools/ffmpeg `
  -PythonPath D:/build-tools/warhawk-venv/Scripts/python.exe `
  -ClangPath D:/build-tools/LLVM/bin/clang-cl.exe `
  -StagePlay -DiscRoot D:/owned/BCES00008 `
  -Hdd0Root D:/owned/dev_hdd0 -FlashRoot D:/owned/dev_flash
```

The default run clones the pinned upstream toolkit. To use an existing local Git clone, add `-BaseToolkitRoot D:/src/ps3recomp`. The builder checks the 15 toolkit patch hashes, final Git tree, host template hashes and project patch 0100. It records stage results in `source-build-manifest.json` and writes logs under `logs/`. The ordered patch manifest lives in this repository. [Candidate manifest](../tools/builder/manifest.json)

For a native build alone, omit `-StagePlay` and the three game-directory arguments. The executable and required FFmpeg DLLs are under `native/bin/`. To check the owner ELF, FFmpeg headers and DLLs, patch replay and host setup before a lift, use `-PrepareOnly` with its own new output directory. `-ConfigureOnly` also regenerates the PPU and SPU sources and configures CMake.

Staging copies the local disc tree, installed title and required firmware fonts into `play/` and runs the packaged launcher's preflight. To repeat that check or start the game, run the corresponding command from the play folder.

```powershell
pwsh -File launcher/play.ps1 -CheckOnly
pwsh -File launcher/play.ps1
```

Keep the build output and play folder private. Both contain files made from or copied from your game. Contributions can include the authored patches, scripts, tests and build receipts with machine-local paths removed.

## Test the public patch replay

These tests create a synthetic upstream Git repository in a temporary directory and check the ordinary public manifest against the published patch files.

```powershell
python -B -m unittest discover -s tools/builder -v
```
