# Build and run Warhawk from your own copy (Windows)

> **For contributors:** the one-script builder named below still lives in the maintainer's working folder; moving it into this repository is an open task (label `area: pc-shell`). Until then, build the toolkit with [`patches/README.md`](../patches/README.md) and ask in [Discussions](https://github.com/NoobyGains/warhawk-recomp/discussions) for the remaining steps.


The project does not contain the game. You supply your own Warhawk disc files and the 01.50 update; one script checks them, builds the native game from them on your PC, and makes a play folder. Nothing from your game leaves your PC or goes into git.

## What you need

| You provide | Notes |
|---|---|
| Your Warhawk disc files | The folder holding `PS3_DISC.SFB` and `PS3_GAME` (the EU disc, BCES00008). Checked by size and SHA-256. |
| The decrypted 01.50 program, `EBOOT-0150.elf` | 8,640,304 bytes. Made from your update with RPCS3: install the 01.50 package (`rpcs3 --headless --installpkg`), then `rpcs3 --headless --decrypt <dev_hdd0>\game\BCES00008\USRDIR\EBOOT.BIN`. Steps and traps: `kb\target-build.md`. |
| The 01.50 update | the package file (`-UpdatePkg`), or it unpacked (`-UpdateRoot`), or a `dev_hdd0` where it is already installed (`-Hdd0Root`). |
| `dev_flash` from your PS3 firmware | `-FlashRoot`: the folder with `data\font`. |
| FFmpeg 9.0 (LGPL, shared build) | `-FfmpegRoot`: `include\` and `bin\` with `avcodec-63.dll`, `avutil-61.dll`, `swresample-7.dll`. |

Tools (the script lists exactly what is missing and where to get it, and never installs anything): clang-cl 23.1.6 with lld-link and llvm-rc, CMake 3.20+, Ninja, Python 3.11+ (with pycryptodome, capstone, construct, tabulate), git, Visual Studio 2022 Build Tools (x64 C++ and a Windows SDK). About 6 GB of free disk space (3.2 GB through the build and package; about 1.7 GB more when the script has to run the game's first-boot install).

## Build

```powershell
pwsh -File work\team\lead-20261128\pc-shell\builder\build-warhawk.ps1 -WorkRoot D:\warhawk-build `
  -DiscRoot <disc folder> -ElfPath <EBOOT-0150.elf> -UpdatePkg <update.pkg> `
  -FlashRoot <dev_flash> -FfmpegRoot <ffmpeg folder> -PythonDeps <folder> -PlanOnly
```

`-PlanOnly` prints every step and starts nothing. Run the same command without it to build. It stops at the first problem and says what to fix; run it again and finished steps are skipped (`-Force` redoes a step). Use `-Hdd0Root` instead of `-UpdatePkg` if you already have an installed `dev_hdd0`. The play folder ends up in `<WorkRoot>\package`: double-click `play.cmd`.

Steps and measured times on this PC (RTX 5090 desktop): check inputs 7 s, replay the patches 7 s, lift the game code 48 s, build 5 min, package 4 s. The tool and input checks refuse a wrong file with a plain message (for example "this file is still encrypted" or "this is the disc's 01.01 program").

### Patches: `manifest.json` and `manifest.extra.json`

`builder\manifest.json` pins the toolkit version and the first 67 patches (the run131 series), each with its SHA-256, and the expected result after them. `builder\manifest.extra.json` adds more patches after those, in order; today it holds the candidate-2 set (the renderer patches, 0090 pads, the 9101 lifter fix, 0092 pad commands: 18 patches). To add a patch, append its path and SHA-256 there; the first run prints the new final tree to pin. Delete the file to build the plain 67-patch series. Proof that it works: on 28 Nov the script rebuilt candidate-2 and got exactly the same source tree, the same lifted code (apart from name comments) and a package that passes the preflight check (`bw2`).

### AVX2 (coming)

The speed work "0100" (not in the build yet, not run in the game) compiles the SPU code for AVX2. The build then needs no extra step, but the game will show a message and quit on a CPU older than Intel Haswell or AMD Zen. To build for an older CPU, pass `-NoAvx2` to the builder (it sets `-DPORT_SPU_AVX2=OFF` and keeps FMA off); the builder's prerequisite check prints whether this CPU has AVX2 and FMA. This PC (Ryzen 9 9950X3D) is fine.

## The launcher (`play.cmd`)

- Double-click `play.cmd`. It starts the game in its own window, with sound, and the window helper moves it to the screen you chose (drag it once and it remembers).
- Closing the window quits: the game saves its settings and exits in a few seconds.
- Network is loopback only: the game thinks a cable is plugged in, every address is on this PC, nothing leaves it, it is never signed in to PSN.
- **Package version** (what the builder makes): everything is found from the folder `play.cmd` is in, so the folder can be copied anywhere. `play.cmd /check` checks the folder and prints what it found without starting anything. An optional `play.cfg` next to it can override paths and settings. Saves are in `vfs\cwd\gamedata`, the log in `logs\play-last.log`.
- **Shader cache:** the game's compiled graphics programs are kept in `cache\shader-cache.bin` (`work\play\cache` in the project's own play folder), so the next start does not stall on them. The first start after a new build is slower. The file is safe to delete; it is made again.
- **`VTX_WILD=0`:** a logging-only diagnostic that halved the frame rate in the level (13.7 to 30.4 fps on 28 Nov) is switched off in `play.cmd`. Leave it at 0 unless you are debugging.
- **`PS3_WINDOW_DPI=0`:** keeps the old window size on a screen scaled to 150 percent. Remove the line to try the sharper, DPI-aware window.
- **Backups:** when a new build is put into `work\play\bin`, the old one is kept beside it as `bin.bak-<date>-<build id>` (and `play.cmd.bak-...` for launcher changes). To go back, close the game and copy the files of the backup folder over `bin`.
- **Two controllers:** see `kb\try-it-yourself.md`. Which pad is player 1 and 2 can be fixed with `PS3_PAD_XINPUT_SLOTS=1,0` in `play.cfg` (build with patch 0090).
