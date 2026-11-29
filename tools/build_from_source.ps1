#Requires -Version 7.0
<#
.SYNOPSIS
Regenerate and configure or build Warhawk from local, user-supplied inputs.
.DESCRIPTION
Creates a new output tree from the public candidate manifest by default.
Use -BaseToolkitRoot to clone an existing local copy of the upstream toolkit.
Existing patched toolkits and private replay bundles are also supported.
.EXAMPLE
pwsh -File tools/build_from_source.ps1 -ToolkitRoot D:/patched-ps3recomp `
  -SourceManifestPath D:/bundle/manifest.json -ElfPath D:/input/EBOOT-0150.elf `
  -FfmpegRoot D:/ffmpeg -ClangPath D:/llvm/bin/clang-cl.exe `
  -OutputRoot D:/warhawk-build-new -ConfigureOnly
#>
[CmdletBinding()]
param(
    [string]$ToolkitRoot,
    [string]$SourceManifestPath,
    [string]$PatchBundleRoot,
    [string]$BaseToolkitRoot,
    [Parameter(Mandatory)][string]$ElfPath,
    [Parameter(Mandatory)][string]$FfmpegRoot,
    [Parameter(Mandatory)][string]$OutputRoot,
    [string]$Candidate = 'run131',
    [string]$PythonPath,
    [string]$ClangPath,
    [string]$VcVarsPath,
    [string]$CMakePath,
    [string]$NinjaPath,
    [switch]$ConfigureOnly,
    [switch]$PrepareOnly,
    [switch]$StagePlay,
    [string]$DiscRoot,
    [string]$Hdd0Root,
    [string]$FlashRoot
)

$ErrorActionPreference = 'Stop'
$repo = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$python = $null
$pwsh = Join-Path $PSHOME 'pwsh.exe'

function FullPath([string]$path) {
    if ([string]::IsNullOrWhiteSpace($path)) { throw 'An input path is empty.' }
    if ($path -match '^[A-Za-z]:[^\\/]') { throw "Drive-relative path is ambiguous: $path" }
    return [IO.Path]::GetFullPath($path)
}

function Require-File([string]$path, [string]$name) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Missing $name`: $path" }
}

function Require-Directory([string]$path, [string]$name) {
    if (-not (Test-Path -LiteralPath $path -PathType Container)) { throw "Missing $name`: $path" }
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

function Hash([string]$path) {
    return (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Write-RunManifest {
    $text = $script:record | ConvertTo-Json -Depth 9
    [IO.File]::WriteAllText($script:runManifest, $text + [Environment]::NewLine,
        [Text.UTF8Encoding]::new($false))
}

function Run-Step([string]$name, [string]$command, [string[]]$arguments) {
    $log = Join-Path $script:logs "$name.log"
    $started = [DateTime]::UtcNow
    $script:record.current_stage = $name
    Write-RunManifest
    & $command @arguments 2>&1 | Tee-Object -FilePath $log
    $code = $LASTEXITCODE
    $script:record.stages += [ordered]@{
        name = $name
        exit_code = $code
        started_utc = $started.ToString('o')
        elapsed_seconds = [math]::Round(([DateTime]::UtcNow - $started).TotalSeconds, 1)
        log = $log
    }
    Write-RunManifest
    if ($code -ne 0) { throw "$name failed with exit code $code; see $log" }
}

if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT -or
    -not [Environment]::Is64BitProcess) { throw 'Use 64-bit PowerShell 7 on Windows.' }
$publicBuild = -not $ToolkitRoot -and -not $PatchBundleRoot
if ($ToolkitRoot -and $PatchBundleRoot) {
    throw 'Supply at most one of -ToolkitRoot and -PatchBundleRoot.'
}
if ($publicBuild) {
    if ($SourceManifestPath) { throw '-SourceManifestPath requires -ToolkitRoot.' }
    if (-not $PSBoundParameters.ContainsKey('Candidate')) { $Candidate = 'candidate4' }
}
if ($ToolkitRoot -and (-not $SourceManifestPath -or $BaseToolkitRoot)) {
    throw 'An existing toolkit requires -SourceManifestPath and no -BaseToolkitRoot.'
}
if ($PatchBundleRoot -and (-not $BaseToolkitRoot -or $SourceManifestPath)) {
    throw 'A patch bundle requires -BaseToolkitRoot; its own manifest is used.'
}
if ($StagePlay -and $ConfigureOnly) { throw '-StagePlay requires a full build.' }
if ($PrepareOnly -and ($StagePlay -or $ConfigureOnly)) { throw '-PrepareOnly must be used alone as the build mode.' }
if ($StagePlay -and (-not $DiscRoot -or -not $Hdd0Root -or -not $FlashRoot)) {
    throw '-StagePlay requires -DiscRoot, -Hdd0Root and -FlashRoot.'
}
if (-not $StagePlay -and ($DiscRoot -or $Hdd0Root -or $FlashRoot)) {
    throw 'Disc/HDD0/flash paths are used only with -StagePlay.'
}

$output = FullPath $OutputRoot
$elf = FullPath $ElfPath
$ffmpeg = FullPath $FfmpegRoot
Require-File $elf 'decrypted Warhawk 01.50 ELF'
Require-Directory $ffmpeg 'FFmpeg SDK'
Require-Directory (Split-Path -Parent $output) 'OutputRoot parent'
if (Test-Path -LiteralPath $output) { throw "OutputRoot already exists: $output" }
$repoPrefix = $repo.TrimEnd('\', '/') + [IO.Path]::DirectorySeparatorChar
if ($output -eq $repo -or $output.StartsWith($repoPrefix, [StringComparison]::OrdinalIgnoreCase)) {
    throw 'OutputRoot must be outside the source repository.'
}
if ($output -eq $elf -or $elf.StartsWith(($output.TrimEnd('\', '/') + [IO.Path]::DirectorySeparatorChar),
    [StringComparison]::OrdinalIgnoreCase)) { throw 'OutputRoot may not contain the ELF.' }

if ($publicBuild) {
    $publicBuilder = Join-Path $PSScriptRoot 'builder/build.py'
    $sourceManifest = Join-Path $PSScriptRoot 'builder/manifest.json'
    $toolkit = Join-Path $output 'toolkit'
    if ($BaseToolkitRoot) {
        $baseToolkit = FullPath $BaseToolkitRoot
        Require-Directory $baseToolkit 'local upstream toolkit checkout'
    }
} elseif ($ToolkitRoot) {
    $toolkit = FullPath $ToolkitRoot
    $sourceManifest = FullPath $SourceManifestPath
    Require-Directory $toolkit 'patched toolkit'
    Require-File $sourceManifest 'toolkit source manifest'
} else {
    $bundle = FullPath $PatchBundleRoot
    $baseToolkit = FullPath $BaseToolkitRoot
    Require-Directory $bundle 'local patch bundle'
    Require-Directory $baseToolkit 'pinned base toolkit checkout'
    Require-File (Join-Path $bundle 'replay.ps1') 'patch bundle replay script'
    $sourceManifest = Join-Path $bundle 'manifest.json'
    Require-File $sourceManifest 'patch bundle manifest'
    $toolkit = Join-Path $output 'toolkit'
}
Require-File (Join-Path $ffmpeg 'include/libavcodec/avcodec.h') 'FFmpeg header'
foreach ($dll in @('avcodec-63.dll', 'avutil-61.dll', 'swresample-7.dll')) {
    Require-File (Join-Path $ffmpeg "bin/$dll") 'FFmpeg runtime DLL'
}
if ($StagePlay) {
    $disc = FullPath $DiscRoot
    $hdd0 = FullPath $Hdd0Root
    $flash = FullPath $FlashRoot
    Require-Directory $disc 'disc root'
    Require-Directory $hdd0 'HDD0 root'
    Require-Directory $flash 'flash root'
}

$source = Get-Content -LiteralPath $sourceManifest -Raw | ConvertFrom-Json
$candidateRecord = $source.candidates.PSObject.Properties[$Candidate]
if (-not $candidateRecord -or -not $candidateRecord.Value.final_tree) {
    throw "Candidate $Candidate lacks a final source tree in $sourceManifest"
}
$spuManifest = Join-Path $repo 'tools/regenerate_spu_manifest.json'
$spuPin = Get-Content -LiteralPath $spuManifest -Raw | ConvertFrom-Json
$expectedElf = [string]$spuPin.elf_sha256
$elfHash = Hash $elf
if ($elfHash -ne $expectedElf) { throw "Wrong 01.50 ELF SHA-256: $elfHash" }

$python = Tool-Path $PythonPath 'python.exe'
$pythonVersion = & $python -c 'import sys; print("%d.%d" % sys.version_info[:2])'
if ($LASTEXITCODE -ne 0 -or [version]$pythonVersion -lt [version]'3.11') {
    throw 'Python 3.11 or newer is required.'
}
if ($ToolkitRoot) {
    Require-File (Join-Path $toolkit 'templates/project/CMakeLists.txt') 'toolkit host template'
    $renderer = Join-Path $toolkit 'libs/video/rsx_d3d12_backend.c'
    Require-File $renderer 'toolkit renderer'
    if ((Hash $renderer) -ne ([string]$candidateRecord.Value.backend_sha256).ToLowerInvariant()) {
        throw "Toolkit renderer does not match candidate $Candidate."
    }
}

New-Item -ItemType Directory -Path $output -ErrorAction Stop | Out-Null
$logs = Join-Path $output 'logs'
New-Item -ItemType Directory -Path $logs -ErrorAction Stop | Out-Null
$runManifest = Join-Path $output 'source-build-manifest.json'
$hostProject = Join-Path $output 'host'
$hostManifest = "$hostProject.manifest.json"
$ppuRoot = Join-Path $output 'ppu'
$ppu = Join-Path $ppuRoot 'lifted'
$spu = Join-Path $output 'spu'
$native = Join-Path $output 'native'
$record = [ordered]@{
    schema = 1
    status = 'started'
    candidate = $Candidate
    started_utc = [DateTime]::UtcNow.ToString('o')
    current_stage = $null
    inputs = [ordered]@{
        elf = $elf
        elf_sha256 = $elfHash
        ffmpeg = $ffmpeg
        toolkit = $toolkit
        source_manifest = $sourceManifest
        source_manifest_sha256 = Hash $sourceManifest
        patch_bundle = $(if ($PatchBundleRoot) { $bundle } else { $null })
    }
    outputs = [ordered]@{
        host = $hostProject
        host_manifest = $hostManifest
        ppu = $ppu
        spu = $spu
        native = $native
        play = $(if ($StagePlay) { Join-Path $output 'play' } else { $null })
    }
    stages = @()
    error = $null
}
Write-RunManifest

try {
    if ($publicBuild) {
        $replayArgs = @('-B', $publicBuilder, '--candidate', $Candidate, 'toolkit', '--destination', $toolkit)
        if ($BaseToolkitRoot) { $replayArgs += @('--source', $baseToolkit) }
        Run-Step '01-replay-toolkit' $python $replayArgs
    } elseif ($PatchBundleRoot) {
        Run-Step '01-replay-toolkit' $pwsh @('-NoProfile', '-File', (Join-Path $bundle 'replay.ps1'),
            '-Candidate', $Candidate, '-SourceRepo', $baseToolkit, '-Destination', $toolkit)
    }
    Run-Step '02-prepare-host' $python @('-B', (Join-Path $repo 'tools/prepare_host_project.py'),
        '--template', (Join-Path $toolkit 'templates/project'), '--output', $hostProject,
        '--manifest', $hostManifest)
    if ($publicBuild) {
        Run-Step '02-patch-host' $python @('-B', $publicBuilder, '--candidate', $Candidate,
            'project', '--host', $hostProject, '--host-manifest', $hostManifest)
    }
    if ($PrepareOnly) {
        $record.status = 'prepared'
        $record.current_stage = $null
        Write-RunManifest
        Write-Output "Source build prepared: $output"
        return
    }
    Run-Step '03-regenerate-ppu' $python @('-B', (Join-Path $repo 'tools/regenerate_ppu.py'),
        '--elf', $elf, '--toolkit', $toolkit, '--expected-toolkit-commit',
        ([string]$source.pinned_commit), '--output-root', $ppuRoot, '--jobs', '4', '--chunks', '64')
    Run-Step '04-regenerate-spu' $python @('-B', (Join-Path $repo 'tools/regenerate_spu.py'),
        '--elf', $elf, '--toolkit', $toolkit, '--out', $spu)

    $nativeArgs = @('-NoProfile', '-File', (Join-Path $repo 'tools/build_native.ps1'),
        '-ToolkitRoot', $toolkit, '-ProjectRoot', $hostProject, '-PpuRoot', $ppu,
        '-SpuRoot', $spu, '-FfmpegRoot', $ffmpeg, '-ManifestPath', $sourceManifest,
        '-Candidate', $Candidate, '-OutputRoot', $native)
    if ($ClangPath) { $nativeArgs += @('-ClangPath', (FullPath $ClangPath)) }
    if ($VcVarsPath) { $nativeArgs += @('-VcVarsPath', (FullPath $VcVarsPath)) }
    if ($CMakePath) { $nativeArgs += @('-CMakePath', (FullPath $CMakePath)) }
    if ($NinjaPath) { $nativeArgs += @('-NinjaPath', (FullPath $NinjaPath)) }
    if ($ConfigureOnly) { $nativeArgs += '-ConfigureOnly' }
    Run-Step '05-native-build' $pwsh $nativeArgs
    if ($StagePlay) {
        Run-Step '06-stage-play' $python @('-B', (Join-Path $repo 'tools/stage_local_build.py'),
            '--exe', (Join-Path $native 'bin/WarhawkRecomp.exe'), '--elf', $elf,
            '--disc', $disc, '--hdd0', $hdd0, '--flash', $flash,
            '--destination', (Join-Path $output 'play'))
    }
    $record.status = if ($ConfigureOnly) { 'configured' } elseif ($StagePlay) { 'staged' } else { 'built' }
    $record.current_stage = $null
    Write-RunManifest
    Write-Output "Source build $($record.status): $output"
} catch {
    $record.status = 'failed'
    $record.error = $_.Exception.Message
    Write-RunManifest
    throw
}
