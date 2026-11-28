#Requires -Version 5.1
<#
.SYNOPSIS
Checks a local Warhawk 01.50 Windows package before build or launch.
.DESCRIPTION
Read-only. Relative input paths are resolved against PackageRoot, never the
caller's working directory. Exit 0 means every requested check passed; exit 2
means a prerequisite is missing or invalid. The script never starts the game.
.EXAMPLE
pwsh -File tools/preflight.ps1 -PackageRoot work/play -ExePath bin/WarhawkRecomp.exe -ElfPath ../team/target-0150/EBOOT-0150.elf -VfsRoot vfs -DiscRoot ../port-0150/vfs/bdvd -Json
#>
[CmdletBinding()]
param(
    [string]$PackageRoot = (Split-Path -Parent $PSScriptRoot),
    [string]$ExePath = 'bin/WarhawkRecomp.exe',
    [string]$ElfPath = 'inputs/EBOOT-0150.elf',
    [string]$VfsRoot = 'vfs',
    [string]$DiscRoot = '',
    [switch]$CheckBuildTools,
    [switch]$Json
)

$ErrorActionPreference = 'Stop'
$expectedElfHash = 'F8DA164D6A2B5BAF9B71F5B8CAD3F8D1CEC01EC6BE182F093CF59BABE5D520AB'
$expectedElfSize = 8640304
$checks = New-Object 'System.Collections.Generic.List[object]'

function Add-Check([string]$name, [bool]$ok, [string]$detail, [string]$path = '') {
    $checks.Add([pscustomobject]@{ name = $name; ok = $ok; detail = $detail; path = $path })
}

function Resolve-Input([string]$value, [string]$base) {
    if ([string]::IsNullOrWhiteSpace($value)) { throw 'An input path is empty.' }
    if ($value -match '^[A-Za-z]:[^\\/]') { throw "Drive-relative path is ambiguous: $value" }
    $candidate = if ([System.IO.Path]::IsPathRooted($value)) { $value } else { Join-Path $base $value }
    return [System.IO.Path]::GetFullPath($candidate)
}

function Test-SizedFile([string]$name, [string]$path, [long]$minimum) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        Add-Check $name $false 'missing file' $path
        return
    }
    try {
        $size = (Get-Item -LiteralPath $path -ErrorAction Stop).Length
        Add-Check $name ($size -ge $minimum) "size $size bytes; minimum $minimum" $path
    } catch {
        Add-Check $name $false $_.Exception.Message $path
    }
}

function Test-PeX64([string]$name, [string]$path) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        Add-Check $name $false 'missing PE file' $path
        return
    }
    $stream = $null
    $reader = $null
    try {
        $stream = [System.IO.File]::Open($path, [System.IO.FileMode]::Open,
            [System.IO.FileAccess]::Read, [System.IO.FileShare]::ReadWrite)
        $reader = New-Object System.IO.BinaryReader($stream)
        if ($stream.Length -lt 64 -or $reader.ReadUInt16() -ne 0x5A4D) {
            Add-Check $name $false 'not a PE file' $path
            return
        }
        $stream.Position = 0x3C
        $peOffset = $reader.ReadInt32()
        if ($peOffset -lt 64 -or [long]$peOffset + 26 -gt $stream.Length) {
            Add-Check $name $false 'invalid PE header offset' $path
            return
        }
        $stream.Position = $peOffset
        $signature = $reader.ReadUInt32()
        $machine = $reader.ReadUInt16()
        $stream.Position = $peOffset + 24
        $optionalMagic = $reader.ReadUInt16()
        $peX64 = $signature -eq 0x4550 -and $machine -eq 0x8664 -and
            $optionalMagic -eq 0x20B
        Add-Check $name $peX64 ('PE machine 0x{0:X4}; optional header 0x{1:X3}' -f $machine, $optionalMagic) $path
    } catch {
        Add-Check $name $false $_.Exception.Message $path
    } finally {
        if ($reader) { $reader.Dispose() }
        elseif ($stream) { $stream.Dispose() }
    }
}

function Test-Psar([string]$name, [string]$path, [long]$minimum) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        Add-Check $name $false 'missing archive' $path
        return
    }
    $stream = $null
    try {
        $stream = [System.IO.File]::Open($path, [System.IO.FileMode]::Open,
            [System.IO.FileAccess]::Read, [System.IO.FileShare]::ReadWrite)
        $bytes = New-Object byte[] 4
        $read = $stream.Read($bytes, 0, 4)
        $magic = if ($read -eq 4) { [Text.Encoding]::ASCII.GetString($bytes) } else { '<short>' }
        $valid = $stream.Length -ge $minimum -and $magic -ceq 'PSAR'
        Add-Check $name $valid "size $($stream.Length) bytes; minimum $minimum; magic $magic" $path
    } catch {
        Add-Check $name $false $_.Exception.Message $path
    } finally {
        if ($stream) { $stream.Dispose() }
    }
}

function Test-Sfo([string]$name, [string]$path, [string]$expectedCategory,
    [string]$expectedVersion = '') {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        Add-Check $name $false 'missing PARAM.SFO' $path
        return
    }
    try {
        $file = Get-Item -LiteralPath $path
        if ($file.Length -lt 20 -or $file.Length -gt 1048576) { throw 'SFO length outside 20 bytes to 1 MiB' }
        $bytes = [System.IO.File]::ReadAllBytes($path)
        if ($bytes[0] -ne 0 -or [Text.Encoding]::ASCII.GetString($bytes, 1, 3) -cne 'PSF') {
            throw 'invalid SFO magic'
        }
        $keys = [BitConverter]::ToUInt32($bytes, 8)
        $values = [BitConverter]::ToUInt32($bytes, 12)
        $count = [BitConverter]::ToUInt32($bytes, 16)
        if ($count -gt 256 -or (20 + [long]$count * 16) -gt $keys -or
            $keys -gt $values -or $values -gt $bytes.Length) { throw 'invalid SFO index' }
        $fields = @{}
        for ($i = 0; $i -lt $count; $i++) {
            $offset = 20 + $i * 16
            $keyStart = [long]$keys + [BitConverter]::ToUInt16($bytes, $offset)
            $format = [BitConverter]::ToUInt16($bytes, $offset + 2)
            $length = [BitConverter]::ToUInt32($bytes, $offset + 4)
            $capacity = [BitConverter]::ToUInt32($bytes, $offset + 8)
            $valueStart = [long]$values + [BitConverter]::ToUInt32($bytes, $offset + 12)
            if ($keyStart -ge $values -or $length -gt $capacity -or
                $valueStart + $capacity -gt $bytes.Length) { throw "invalid SFO entry $i" }
            $keyEnd = [Array]::IndexOf($bytes, [byte]0, [int]$keyStart,
                [int]($values - $keyStart))
            if ($keyEnd -le $keyStart) { throw "invalid SFO key $i" }
            if ($format -eq 0x0204) {
                $key = [Text.Encoding]::ASCII.GetString($bytes, [int]$keyStart, [int]($keyEnd - $keyStart))
                $value = [Text.Encoding]::UTF8.GetString($bytes, [int]$valueStart, [int]$length).TrimEnd([char]0)
                $fields[$key] = $value
            }
        }
        $valid = $fields['TITLE_ID'] -ceq 'BCES00008' -and
            $fields['CATEGORY'] -ceq $expectedCategory -and
            (-not $expectedVersion -or $fields['APP_VER'] -ceq $expectedVersion)
        Add-Check $name $valid "TITLE_ID=$($fields['TITLE_ID']); CATEGORY=$($fields['CATEGORY']); APP_VER=$($fields['APP_VER']); expected BCES00008/$expectedCategory/$expectedVersion" $path
    } catch {
        Add-Check $name $false $_.Exception.Message $path
    }
}

function Test-BuildTool([string]$name, [int]$minMajor = 0, [int]$minMinor = 0) {
    $tool = Get-Command -Name $name -CommandType Application -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if (-not $tool) {
        Add-Check "build-$name" $false 'missing from PATH' ''
        return
    }
    try {
        $versionLines = @(& $tool.Source --version 2>&1)
        $versionText = if ($versionLines.Count) { [string]$versionLines[0] } else { '' }
        $commandOk = $LASTEXITCODE -eq 0
        $versionOk = $versionText -match '(\d+)\.(\d+)'
        if ($versionOk -and ($minMajor -gt 0)) {
            $major = [int]$Matches[1]
            $minor = [int]$Matches[2]
            $versionOk = $major -gt $minMajor -or ($major -eq $minMajor -and $minor -ge $minMinor)
        }
        Add-Check "build-$name" ($commandOk -and $versionOk) "version probe: $versionText" $tool.Source
    } catch {
        Add-Check "build-$name" $false $_.Exception.Message $tool.Source
    }
}

try {
    $package = Resolve-Input $PackageRoot (Get-Location).ProviderPath
    if (-not (Test-Path -LiteralPath $package -PathType Container)) {
        Add-Check 'package-root' $false 'missing directory' $package
    } else {
        Add-Check 'package-root' $true 'directory found' $package
    }
    $exe = Resolve-Input $ExePath $package
    $elf = Resolve-Input $ElfPath $package
    $vfs = Resolve-Input $VfsRoot $package
    $disc = if ($DiscRoot) { Resolve-Input $DiscRoot $package } else { Join-Path $vfs 'bdvd' }
} catch {
    Add-Check 'paths' $false $_.Exception.Message
    $exe = ''; $elf = ''; $vfs = ''; $disc = ''; $package = ''
}

$windows = [Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT
$osVersion = [Environment]::OSVersion.Version
$windowsOk = $windows -and [Environment]::Is64BitOperatingSystem -and
    [Environment]::Is64BitProcess -and $osVersion.Major -ge 10
$windowsDetail = "OS $osVersion; 64-bit OS=$([Environment]::Is64BitOperatingSystem); 64-bit process=$([Environment]::Is64BitProcess)"
Add-Check 'windows-x64' $windowsOk $windowsDetail

if ($exe) {
    Test-PeX64 'exe-x64' $exe
    $exeDir = Split-Path -Parent $exe
    foreach ($dll in @('avcodec-63.dll', 'avutil-61.dll', 'swresample-7.dll')) {
        $dllPath = Join-Path $exeDir $dll
        Test-SizedFile "ffmpeg-$dll" $dllPath 1024
        Test-PeX64 "ffmpeg-x64-$dll" $dllPath
    }
    $system = [Environment]::SystemDirectory
    foreach ($dll in @('d3d12.dll', 'dxgi.dll', 'D3DCOMPILER_47.dll',
            'MSVCP140.dll', 'VCRUNTIME140.dll', 'VCRUNTIME140_1.dll')) {
        $local = Join-Path $exeDir $dll
        $systemFile = Join-Path $system $dll
        $resolved = if (Test-Path -LiteralPath $local -PathType Leaf) { $local }
            elseif (Test-Path -LiteralPath $systemFile -PathType Leaf) { $systemFile }
            else { $local }
        $found = Test-Path -LiteralPath $resolved -PathType Leaf
        Add-Check "runtime-$dll" $found $(if ($found) { 'runtime DLL found' } else { 'missing runtime DLL' }) $resolved
        if ($found) { Test-PeX64 "runtime-x64-$dll" $resolved }
    }
}

if ($elf) {
    if (Test-Path -LiteralPath $elf -PathType Leaf) {
        $size = (Get-Item -LiteralPath $elf).Length
        Add-Check 'elf-size' ($size -eq $expectedElfSize) "size $size bytes; expected exactly $expectedElfSize" $elf
    } else {
        Add-Check 'elf-size' $false 'missing target ELF' $elf
    }
    if (Test-Path -LiteralPath $elf -PathType Leaf) {
        try {
            $actual = (Get-FileHash -LiteralPath $elf -Algorithm SHA256 -ErrorAction Stop).Hash.ToUpperInvariant()
            Add-Check 'elf-sha256' ($actual -eq $expectedElfHash) "SHA-256 $actual; expected $expectedElfHash" $elf
        } catch {
            Add-Check 'elf-sha256' $false $_.Exception.Message $elf
        }
    } else {
        Add-Check 'elf-sha256' $false 'missing target ELF' $elf
    }
}

if ($vfs) {
    foreach ($folder in @('cwd', 'dev_hdd0', 'dev_hdd1', 'dev_flash')) {
        $path = Join-Path $vfs $folder
        Add-Check "vfs-$folder" (Test-Path -LiteralPath $path -PathType Container) 'required VFS directory' $path
    }
    $update = Join-Path $vfs 'dev_hdd0/game/BCES00008'
    Test-Sfo 'update-param' (Join-Path $update 'PARAM.SFO') 'GD' '01.50'
    $updateData = Join-Path $update 'USRDIR'
    Test-SizedFile 'update-eboot' (Join-Path $updateData 'EBOOT.BIN') 1000000
    Test-Psar 'hdd-base-data' (Join-Path $updateData 'data00.psarc') 100000000
    Test-Psar 'update-data' (Join-Path $updateData 'data00p.psarc') 1000000
    Test-Psar 'update-booster01' (Join-Path $updateData 'booster01p.psarc') 1024
    Test-Psar 'update-booster02' (Join-Path $updateData 'booster02p.psarc') 1024
    foreach ($font in @('SCE-PS3-RD-R-LATIN.TTF', 'SCE-PS3-MT-R-LATIN.TTF')) {
        Test-SizedFile "font-$font" (Join-Path $vfs "dev_flash/data/font/$font") 10000
    }
}

if ($disc) {
    Test-SizedFile 'disc-sfb' (Join-Path $disc 'PS3_DISC.SFB') 128
    $game = Join-Path $disc 'PS3_GAME'
    Test-Sfo 'disc-param' (Join-Path $game 'PARAM.SFO') 'DG'
    Test-Psar 'disc-data' (Join-Path $game 'USRDIR/data00.psarc') 100000000
}

if ($CheckBuildTools) {
    Test-BuildTool 'cmake' 3 20
    Test-BuildTool 'ninja'
    Test-BuildTool 'clang-cl'
    Test-BuildTool 'python' 3 10
    $vc = $env:VCToolsInstallDir
    $vcHeader = if ($vc) { Join-Path $vc 'include/vcruntime.h' } else { '' }
    $vcReady = [bool]($vcHeader -and (Test-Path -LiteralPath $vcHeader -PathType Leaf))
    Add-Check 'build-msvc' $vcReady 'x64 MSVC developer environment (VCToolsInstallDir)' $vcHeader
    $sdk = $env:WindowsSdkDir
    $sdkVersion = if ($env:WindowsSDKVersion) { $env:WindowsSDKVersion.TrimEnd('\', '/') } else { '' }
    $sdkHeader = if ($sdk -and $sdkVersion) { Join-Path $sdk "Include/$sdkVersion/um/d3d12.h" } else { '' }
    $sdkReady = [bool]($sdkHeader -and (Test-Path -LiteralPath $sdkHeader -PathType Leaf))
    Add-Check 'build-windows-sdk' $sdkReady 'Windows SDK developer environment (WindowsSdkDir and WindowsSDKVersion)' $sdkHeader
}

$ok = @($checks | Where-Object { -not $_.ok }).Count -eq 0
$result = [pscustomobject]@{
    schema_version = 1
    ok = $ok
    package_root = $package
    exe = $exe
    elf = $elf
    vfs_root = $vfs
    disc_root = $disc
    checks = $checks.ToArray()
}
if ($Json) {
    $result | ConvertTo-Json -Depth 5 -Compress
} else {
    foreach ($check in $checks) {
        '{0} {1}: {2}{3}' -f $(if ($check.ok) { 'PASS' } else { 'FAIL' }),
            $check.name, $check.detail, $(if ($check.path) { " [$($check.path)]" } else { '' })
    }
    if ($ok) { 'Preflight passed.' } else { 'Preflight failed.' }
}
if ($ok) { exit 0 } else { exit 2 }
