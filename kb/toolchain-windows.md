# Compiling on this PC

**Answer:** lifted game code needs `clang-cl` (plain `cl` cannot build it). On this PC the Visual Studio tools and the compiler are both on D:, in places the toolkit's own helper does not look, so every build starts from a script that sets the environment itself.

Checked 2026-11-22: the script `work\native-toolchain-check\verify.cmd` configured, built and ran a C++ test program; its output is in `work\native-toolchain-check\build\`.

## The recipe

```bat
set "TMP=D:\tmp"
set "TEMP=D:\tmp"
call "D:\AItools\toolchains\VSBuildTools\VC\Auxiliary\Build\vcvars64.bat"
set "CLANGCL=D:\Tools\LLVM-23.1.6\clang+llvm-23.1.6-x86_64-pc-windows-msvc\bin\clang-cl.exe"
set "NINJA=C:\Users\David\AppData\Local\Microsoft\WinGet\Packages\Ninja-build.Ninja_Microsoft.Winget.Source_8wekyb3d8bbwe\ninja.exe"
cmake -S <source> -B <build dir on D:> -G Ninja "-DCMAKE_C_COMPILER=%CLANGCL%" "-DCMAKE_CXX_COMPILER=%CLANGCL%" "-DCMAKE_MAKE_PROGRAM=%NINJA%"
cmake --build <build dir on D:> -j 4
```

- Compiler: portable LLVM clang-cl 23.1.6 (no installer was run; it is an unpacked folder).
- Visual Studio 2022 Build Tools: `D:\AItools\toolchains\VSBuildTools`.
- Build trees go on D: (G: has about 60 GB free, C: is nearly full).

## Traps

- **The toolkit's `tools\msvc_env.py` only searches `Program Files`** for Visual Studio and LLVM. On this PC it finds neither. Call `vcvars64.bat` yourself, as above. (Read in the toolkit source 2026-11-22; recorded in `PLAN.md` section 10.)
- **Always `-j 4`, and `--jobs 4` for the lifter.** The lifter defaults to one worker per CPU thread (32 here). This PC's desktop has been taken down by memory exhaustion from parallel agent work before. Read the commit charge before a build and keep the total under about 120 GB:
  `Get-CimInstance Win32_OperatingSystem` (TotalVirtualMemorySize minus FreeVirtualMemory, in KB).
- **Keep translation units small** (`--chunks 64` on the lifter). The lifter's own help says a 240,000-line unit needs about 2 GB to compile at `-O1`.
- Paths with spaces break several build scripts in this ecosystem. Keep project and build paths free of spaces.

The first real lift and build of the game adds its own notes here when its report has been checked.
