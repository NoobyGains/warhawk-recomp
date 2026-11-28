#Requires -Version 7.0
<#
.SYNOPSIS
Configure and optionally build Warhawk from supplied, prepared source trees.
.DESCRIPTION
All source trees are read-only inputs. OutputRoot must not exist. A configure-only
run creates the CMake cache and diagnostic manifest but never builds the game.
.EXAMPLE
pwsh -File tools/build_native.ps1 -ToolkitRoot D:/toolkit -ProjectRoot D:/host `
  -PpuRoot D:/ppu -SpuRoot D:/spu -FfmpegRoot D:/ffmpeg `
  -ManifestPath D:/bundle/manifest.json -Candidate run131 `
  -ClangPath D:/llvm/bin/clang-cl.exe -OutputRoot D:/warhawk-build-001
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$ToolkitRoot,
    [Parameter(Mandatory)][string]$ProjectRoot,
    [Parameter(Mandatory)][string]$PpuRoot,
    [Parameter(Mandatory)][string]$SpuRoot,
    [Parameter(Mandatory)][string]$FfmpegRoot,
    [Parameter(Mandatory)][string]$ManifestPath,
    [Parameter(Mandatory)][string]$OutputRoot,
    [string]$ProjectManifestPath,
    [string]$Candidate = 'run131',
    [string]$VcVarsPath,
    [string]$ClangPath,
    [string]$CMakePath,
    [string]$NinjaPath,
    [switch]$ConfigureOnly
)

$ErrorActionPreference = 'Stop'

function FullPath([string]$path) {
    if ([string]::IsNullOrWhiteSpace($path)) { throw 'An input path is empty.' }
    if ($path -match '^[A-Za-z]:[^\\/]') { throw "Drive-relative path is ambiguous: $path" }
    return [IO.Path]::GetFullPath($path)
}

function CMakePath([string]$path) {
    return $path.Replace('\', '/')
}

function Require-File([string]$path, [string]$description) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        throw "Missing $description`: $path"
    }
}

function Require-Directory([string]$path, [string]$description) {
    if (-not (Test-Path -LiteralPath $path -PathType Container)) {
        throw "Missing $description`: $path"
    }
}

function Tool-Path([string]$explicit, [string]$name) {
    if ($explicit) {
        $path = FullPath $explicit
        Require-File $path $name
        return $path
    }
    $command = Get-Command $name -CommandType Application -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if (-not $command) { throw "$name is missing from PATH; supply its path explicitly." }
    return $command.Source
}

function Find-VcVars64([string]$explicit) {
    if ($explicit) {
        $path = FullPath $explicit
        Require-File $path 'vcvars64.bat'
        return $path
    }
    $candidates = @()
    $vswhere = Get-Command vswhere.exe -CommandType Application -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if ($vswhere) { $candidates += $vswhere.Source }
    if (${env:ProgramFiles(x86)}) {
        $candidates += Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio/Installer/vswhere.exe'
    }
    foreach ($finder in ($candidates | Select-Object -Unique)) {
        if (-not (Test-Path -LiteralPath $finder -PathType Leaf)) { continue }
        $install = @(& $finder -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath)
        if ($LASTEXITCODE -eq 0 -and $install) {
            $path = Join-Path ([string]$install[0]) 'VC/Auxiliary/Build/vcvars64.bat'
            if (Test-Path -LiteralPath $path -PathType Leaf) { return $path }
        }
    }
    if ($env:VSINSTALLDIR) {
        $path = Join-Path $env:VSINSTALLDIR 'VC/Auxiliary/Build/vcvars64.bat'
        if (Test-Path -LiteralPath $path -PathType Leaf) { return $path }
    }
    throw 'x64 MSVC tools were not found. Supply -VcVarsPath or install VS 2022 C++ Build Tools.'
}

function Import-VcVars64([string]$path) {
    $lines = @(& $env:ComSpec /d /s /c "call `"$path`" >nul && set")
    if ($LASTEXITCODE -ne 0) { throw "vcvars64.bat failed: $path" }
    foreach ($line in $lines) {
        $separator = $line.IndexOf('=')
        if ($separator -le 0) { continue }
        $name = $line.Substring(0, $separator)
        $value = $line.Substring($separator + 1)
        [Environment]::SetEnvironmentVariable($name, $value, 'Process')
    }
}

function Verify-VcEnvironment {
    if ($env:VSCMD_ARG_TGT_ARCH -ne 'x64' -or $env:VSCMD_ARG_HOST_ARCH -ne 'x64') {
        throw 'The active Visual Studio environment is not x64 host to x64 target.'
    }
    $vcHeader = Join-Path $env:VCToolsInstallDir 'include/vcruntime.h'
    $vcLibrary = Join-Path $env:VCToolsInstallDir 'lib/x64/vcruntime.lib'
    $sdkVersion = $env:WindowsSDKVersion.TrimEnd('\', '/')
    $sdkHeader = Join-Path $env:WindowsSdkDir "Include/$sdkVersion/um/d3d12.h"
    $sdkLibrary = Join-Path $env:WindowsSdkDir "Lib/$sdkVersion/um/x64/d3d12.lib"
    Require-File $vcHeader 'MSVC x64 header'
    Require-File $vcLibrary 'MSVC x64 library'
    Require-File $sdkHeader 'Windows SDK D3D12 header'
    Require-File $sdkLibrary 'Windows SDK D3D12 x64 library'
    $version = [version]$sdkVersion
    if ($version -lt [version]'10.0.19041.0') {
        throw "Windows SDK $version is older than 10.0.19041.0."
    }
    return [pscustomobject]@{
        vc_tools = $env:VCToolsInstallDir
        windows_sdk = $env:WindowsSdkDir
        windows_sdk_version = $sdkVersion
    }
}

function Hash([string]$path) {
    return (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Verify-ProjectManifest([string]$root, [string]$path) {
    Require-File $path 'prepared host manifest'
    $record = Get-Content -LiteralPath $path -Raw | ConvertFrom-Json
    if ($record.schema_version -ne 1 -or $record.verified_pinned_sha256 -ne $true -or
        -not $record.files) { throw "Invalid prepared host manifest: $path" }
    $expected = @($record.files.PSObject.Properties.Name | Sort-Object)
    $actual = @(Get-ChildItem -LiteralPath $root -Recurse -File | ForEach-Object {
        [IO.Path]::GetRelativePath($root, $_.FullName).Replace('\', '/')
    } | Sort-Object)
    $difference = @(Compare-Object -ReferenceObject $expected -DifferenceObject $actual -CaseSensitive)
    if ($difference.Count -ne 0) { throw 'Prepared host file set differs from its manifest.' }
    foreach ($relative in $expected) {
        $file = [IO.Path]::GetFullPath((Join-Path $root $relative))
        $prefix = $root.TrimEnd('\', '/') + [IO.Path]::DirectorySeparatorChar
        if (-not $file.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) {
            throw "Prepared host manifest path leaves the project: $relative"
        }
        if ((Hash $file) -ne ([string]$record.files.$relative).ToLowerInvariant()) {
            throw "Prepared host source hash differs: $relative"
        }
    }
    return Hash $path
}

function Verify-ToolkitTree([string]$root, [string]$expectedTree) {
    if ($expectedTree -notmatch '^[0-9a-fA-F]{40}$') {
        throw 'Source manifest lacks a valid final toolkit tree hash.'
    }
    $git = Tool-Path '' 'git.exe'
    $originalObjects = (& $git -C $root rev-parse --path-format=absolute --git-path objects).Trim()
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $originalObjects -PathType Container)) {
        throw 'The supplied toolkit has no readable Git object store.'
    }
    $temporary = Join-Path ([IO.Path]::GetTempPath()) ('warhawk-tree-' + [guid]::NewGuid().ToString('N'))
    $index = Join-Path $temporary 'index'
    $objects = Join-Path $temporary 'objects'
    [void][IO.Directory]::CreateDirectory($objects)
    $previousIndex = $env:GIT_INDEX_FILE
    $previousObjects = $env:GIT_OBJECT_DIRECTORY
    $previousAlternates = $env:GIT_ALTERNATE_OBJECT_DIRECTORIES
    try {
        $env:GIT_INDEX_FILE = $index
        $env:GIT_OBJECT_DIRECTORY = $objects
        $env:GIT_ALTERNATE_OBJECT_DIRECTORIES = $originalObjects
        $null = & $git -C $root read-tree HEAD
        if ($LASTEXITCODE -ne 0) { throw 'Could not read toolkit Git tree.' }
        $null = & $git -C $root add -A
        if ($LASTEXITCODE -ne 0) { throw 'Could not hash toolkit working files.' }
        $tree = (& $git -C $root write-tree).Trim()
        if ($LASTEXITCODE -ne 0) { throw 'Could not compute toolkit Git tree.' }
        if ($tree -ne $expectedTree) { throw "Toolkit tree differs: $tree, expected $expectedTree" }
        return $tree
    } finally {
        [Environment]::SetEnvironmentVariable('GIT_INDEX_FILE', $previousIndex, 'Process')
        [Environment]::SetEnvironmentVariable('GIT_OBJECT_DIRECTORY', $previousObjects, 'Process')
        [Environment]::SetEnvironmentVariable('GIT_ALTERNATE_OBJECT_DIRECTORIES', $previousAlternates, 'Process')
        $temporaryPath = [IO.Path]::GetFullPath($temporary)
        $tempPrefix = [IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd('\', '/') +
            [IO.Path]::DirectorySeparatorChar
        if ($temporaryPath.StartsWith($tempPrefix, [StringComparison]::OrdinalIgnoreCase) -and
            (Test-Path -LiteralPath $temporaryPath -PathType Container)) {
            Remove-Item -LiteralPath $temporaryPath -Recurse -Force
        }
    }
}

function Write-Manifest($record, [string]$path) {
    $json = $record | ConvertTo-Json -Depth 8
    [IO.File]::WriteAllText($path, $json + [Environment]::NewLine,
        [Text.UTF8Encoding]::new($false))
}

if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT -or
    -not [Environment]::Is64BitOperatingSystem -or -not [Environment]::Is64BitProcess) {
    throw 'This build requires 64-bit PowerShell on 64-bit Windows.'
}

$toolkit = FullPath $ToolkitRoot
$project = FullPath $ProjectRoot
$ppu = FullPath $PpuRoot
$spu = FullPath $SpuRoot
$ffmpeg = FullPath $FfmpegRoot
$sourceManifest = FullPath $ManifestPath
$output = FullPath $OutputRoot
$projectManifest = if ($ProjectManifestPath) { FullPath $ProjectManifestPath } else { "$project.manifest.json" }
foreach ($source in @($toolkit, $project, $ppu, $spu, $ffmpeg)) {
    Require-Directory $source 'input directory'
    $prefix = $source.TrimEnd('\', '/') + [IO.Path]::DirectorySeparatorChar
    if ($output.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) {
        throw "OutputRoot must not be inside an input tree: $source"
    }
}
Require-File $sourceManifest 'source manifest'
if (Test-Path -LiteralPath $output) { throw "OutputRoot already exists: $output" }
Require-Directory (Split-Path -Parent $output) 'OutputRoot parent'

Require-File (Join-Path $toolkit 'CMakeLists.txt') 'toolkit CMakeLists.txt'
Require-File (Join-Path $toolkit 'libs/video/rsx_d3d12_backend.c') 'D3D12 renderer'
Require-File (Join-Path $toolkit 'libs/input/cellPad.c') 'input implementation'
Require-File (Join-Path $project 'CMakeLists.txt') 'host CMakeLists.txt'
Require-File (Join-Path $project 'main.cpp') 'host main.cpp'
$projectManifestHash = Verify-ProjectManifest $project $projectManifest
Require-File (Join-Path $ppu 'ppu_recomp.h') 'generated PPU header'
$ppuCount = @(Get-ChildItem -LiteralPath $ppu -File -Filter 'ppu_recomp_*.cpp').Count
if ($ppuCount -lt 1) { throw "No generated PPU translation units in $ppu" }
Require-File (Join-Path $spu 'spu_workloads.c') 'SPU workload registry'
Require-File (Join-Path $spu 'jobmods_register.c') 'SPU job module registry'
$spuCount = @(Get-ChildItem -LiteralPath $spu -Recurse -File -Filter 'spu_recomp.c').Count
if ($spuCount -lt 1) { throw "No generated SPU translation units in $spu" }
$ffmpegInclude = Join-Path $ffmpeg 'include'
Require-File (Join-Path $ffmpegInclude 'libavcodec/avcodec.h') 'FFmpeg header'
$ffmpegDlls = @('avcodec-63.dll', 'avutil-61.dll', 'swresample-7.dll')
foreach ($dll in $ffmpegDlls) { Require-File (Join-Path $ffmpeg "bin/$dll") 'FFmpeg runtime DLL' }

$bundle = Get-Content -LiteralPath $sourceManifest -Raw | ConvertFrom-Json
$candidateProperty = $bundle.candidates.PSObject.Properties[$Candidate]
if (-not $candidateProperty -or -not $candidateProperty.Value.backend_sha256) {
    throw "Candidate $Candidate is missing from the source manifest."
}
$candidateRecord = $candidateProperty.Value
$renderer = Join-Path $toolkit 'libs/video/rsx_d3d12_backend.c'
$rendererHash = Hash $renderer
if ($rendererHash -ne ([string]$candidateRecord.backend_sha256).ToLowerInvariant()) {
    throw "Toolkit renderer hash does not match candidate $Candidate."
}
$cellPad = Join-Path $toolkit 'libs/input/cellPad.c'
$cellPadHash = Hash $cellPad
if ($candidateRecord.cellpad_sha256 -and
    $cellPadHash -ne ([string]$candidateRecord.cellpad_sha256).ToLowerInvariant()) {
    throw "Toolkit input hash does not match candidate $Candidate."
}
$toolkitTree = Verify-ToolkitTree $toolkit ([string]$candidateRecord.final_tree)

$cmake = Tool-Path $CMakePath 'cmake.exe'
$ninja = Tool-Path $NinjaPath 'ninja.exe'
$clang = Tool-Path $ClangPath 'clang-cl.exe'
$llvmBin = Split-Path -Parent $clang
$linker = Join-Path $llvmBin 'lld-link.exe'
$resourceCompiler = Join-Path $llvmBin 'llvm-rc.exe'
Require-File $linker 'LLVM linker'
Require-File $resourceCompiler 'LLVM resource compiler'
if (-not ($env:VSCMD_ARG_TGT_ARCH -eq 'x64' -and $env:VSCMD_ARG_HOST_ARCH -eq 'x64' -and
    $env:VCToolsInstallDir -and $env:WindowsSdkDir -and $env:WindowsSDKVersion)) {
    $vcvars = Find-VcVars64 $VcVarsPath
    Import-VcVars64 $vcvars
} else {
    $vcvars = 'active x64 Visual Studio environment'
}
$vcInfo = Verify-VcEnvironment

New-Item -ItemType Directory -Path $output -ErrorAction Stop | Out-Null
$build = Join-Path $output 'build'
$logs = Join-Path $output 'logs'
New-Item -ItemType Directory -Path $logs -ErrorAction Stop | Out-Null
$configureLog = Join-Path $logs 'configure.log'
$buildLog = Join-Path $logs 'build.log'
$manifestOut = Join-Path $output 'build-manifest.json'
$record = [ordered]@{
    schema = 1
    status = 'started'
    candidate = $Candidate
    started_utc = [DateTime]::UtcNow.ToString('o')
    inputs = [ordered]@{
        toolkit = $toolkit
        project = $project
        ppu = $ppu
        spu = $spu
        ffmpeg = $ffmpeg
        source_manifest = $sourceManifest
        source_manifest_sha256 = Hash $sourceManifest
        toolkit_final_tree = $toolkitTree
        renderer_sha256 = $rendererHash
        cellpad_sha256 = $cellPadHash
        project_manifest = $projectManifest
        project_manifest_sha256 = $projectManifestHash
        project_cmake_sha256 = Hash (Join-Path $project 'CMakeLists.txt')
        ppu_header_sha256 = Hash (Join-Path $ppu 'ppu_recomp.h')
        ppu_translation_units = $ppuCount
        spu_translation_units = $spuCount
    }
    tools = [ordered]@{ cmake = $cmake; ninja = $ninja; clang_cl = $clang;
        lld_link = $linker; llvm_rc = $resourceCompiler; vcvars = $vcvars;
        vc_tools = $vcInfo.vc_tools; windows_sdk = $vcInfo.windows_sdk;
        windows_sdk_version = $vcInfo.windows_sdk_version }
    output_root = $output
    configure_log = $configureLog
    build_log = $(if ($ConfigureOnly) { $null } else { $buildLog })
    jobs = 4
    artifacts = @()
    error = $null
}
Write-Manifest $record $manifestOut

try {
    $configureArgs = @('-S', (CMakePath $project), '-B', (CMakePath $build), '-G', 'Ninja',
        '-DCMAKE_BUILD_TYPE=RelWithDebInfo',
        "-DCMAKE_MAKE_PROGRAM=$(CMakePath $ninja)",
        "-DCMAKE_C_COMPILER=$(CMakePath $clang)",
        "-DCMAKE_CXX_COMPILER=$(CMakePath $clang)",
        "-DCMAKE_LINKER=$(CMakePath $linker)",
        "-DCMAKE_RC_COMPILER=$(CMakePath $resourceCompiler)",
        "-DPS3RECOMP_DIR=$(CMakePath $toolkit)",
        "-DRECOMP_DIR=$(CMakePath $ppu)",
        "-DSPU_DIR=$(CMakePath $spu)",
        '-DPORT_ENABLE_SPU=ON',
        '-DPORT_SPU_INPUTS=',
        '-DPS3RECOMP_FFMPEG_RUNTIME=ON',
        "-DPS3RECOMP_FFMPEG_INCLUDE_DIR=$(CMakePath $ffmpegInclude)")
    & $cmake @configureArgs 2>&1 | Tee-Object -FilePath $configureLog
    if ($LASTEXITCODE -ne 0) { throw "CMake configure failed with exit code $LASTEXITCODE; see $configureLog" }
    $record.status = 'configured'
    Write-Manifest $record $manifestOut
    if ($ConfigureOnly) {
        Write-Output "Configured without building: $build"
        return
    }

    $os = Get-CimInstance Win32_OperatingSystem
    $commitGiB = ($os.TotalVirtualMemorySize - $os.FreeVirtualMemory) / 1MB
    if ($commitGiB -ge 120) {
        throw ('Memory commit is {0:N1} GiB; refusing to start a four-job build at 120 GiB or higher.' -f $commitGiB)
    }
    & $cmake --build $build --parallel 4 2>&1 | Tee-Object -FilePath $buildLog
    if ($LASTEXITCODE -ne 0) { throw "CMake build failed with exit code $LASTEXITCODE; see $buildLog" }
    $builtExe = Join-Path $build 'WarhawkRecomp.exe'
    Require-File $builtExe 'built WarhawkRecomp.exe'
    $bin = Join-Path $output 'bin'
    New-Item -ItemType Directory -Path $bin -ErrorAction Stop | Out-Null
    $artifacts = @($builtExe) + @($ffmpegDlls | ForEach-Object { Join-Path $ffmpeg "bin/$_" })
    foreach ($artifact in $artifacts) {
        $destination = Join-Path $bin (Split-Path -Leaf $artifact)
        if (Test-Path -LiteralPath $destination) { throw "Refusing to overwrite $destination" }
        Copy-Item -LiteralPath $artifact -Destination $destination -ErrorAction Stop
        $record.artifacts += [ordered]@{
            path = $destination
            bytes = (Get-Item -LiteralPath $destination).Length
            sha256 = Hash $destination
        }
    }
    $record.status = 'built'
    Write-Manifest $record $manifestOut
    Write-Output "Built package binaries: $bin"
} catch {
    $record.status = 'failed'
    $record.error = $_.Exception.Message
    Write-Manifest $record $manifestOut
    throw
}
