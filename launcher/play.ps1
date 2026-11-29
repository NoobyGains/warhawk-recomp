#Requires -Version 7.0

<#
.SYNOPSIS
    Start the local Warhawk Windows build with its own save directory and loopback network.
.PARAMETER FieldOfView
    Horizontal field of view in degrees for the on-foot view at 16:9. Accepts
    60 through 129.2 on builds with patch 0152. Omit for the game's own view.
.PARAMETER FrameCap
    Original, refresh, uncapped, or a rate from 15 through 1000 on builds with
    patch 0140. Original is the default. Use 30 for exact 30 FPS. Rates above 60
    and uncapped mode are experimental.
.EXAMPLE
    ./launcher/play.ps1 -PackageRoot 'D:/Games/Warhawk' -ElfPath 'inputs/EBOOT-0150.elf'
.EXAMPLE
    ./launcher/play.ps1 -PackageRoot 'D:/Games/Warhawk' -FieldOfView 100 -FrameCap 60
#>
[CmdletBinding()]
param(
    [string]$PackageRoot = (Join-Path $PSScriptRoot '..'),
    [string]$ExePath = 'bin/WarhawkRecomp.exe',
    [string]$ElfPath = 'inputs/EBOOT-0150.elf',
    [string]$VfsRoot = 'vfs',
    [string]$DiscRoot,
    [string]$HoldFile = (Join-Path $PSScriptRoot '../work/team/NO-GAME-RUNS.hold'),
    [switch]$CheckOnly,
    [ValidateRange(60.0, 129.2)][double]$FieldOfView,
    [string]$FrameCap = 'original'
)

$ErrorActionPreference = 'Stop'

function Assert-OptionReaders([string]$Path, [string[]]$Names) {
    # Optional hooks identify their environment keys as null-terminated strings.
    $remaining = [Collections.Generic.List[string]]::new()
    foreach ($name in $Names) { $remaining.Add("`0$name`0") }
    $overlap = ($remaining | Measure-Object -Property Length -Maximum).Maximum - 1
    $buffer = [char[]]::new(65536)
    $tail = ''
    $reader = [IO.StreamReader]::new($Path, [Text.Encoding]::GetEncoding(28591), $false)
    try {
        while ($remaining.Count -and ($count = $reader.ReadBlock($buffer, 0, $buffer.Length)) -gt 0) {
            $chunk = $tail + [string]::new($buffer, 0, $count)
            for ($i = $remaining.Count - 1; $i -ge 0; $i--) {
                if ($chunk.Contains($remaining[$i], [StringComparison]::Ordinal)) {
                    $remaining.RemoveAt($i)
                }
            }
            $tail = $chunk.Substring([Math]::Max(0, $chunk.Length - $overlap))
        }
    } finally {
        $reader.Dispose()
    }
    if ($remaining.Count) {
        $missing = ($remaining | ForEach-Object { $_.Trim([char]0) }) -join ', '
        throw "The selected Warhawk build does not support the requested options ($missing)."
    }
}

$culture = [Globalization.CultureInfo]::InvariantCulture
$pcOptions = [ordered]@{}
if ($PSBoundParameters.ContainsKey('FieldOfView')) {
    $pcOptions.PORT_FOV = $FieldOfView.ToString('R', $culture)
}
$cap = $FrameCap.ToLowerInvariant()
if ($cap -in 'uncapped', 'refresh') {
    $pcOptions.PORT_FPS_LIMIT = $cap
} elseif ($cap -ne 'original') {
    $rate = 0.0
    if (-not [double]::TryParse($cap, [Globalization.NumberStyles]::Float, $culture, [ref]$rate) -or
        -not [double]::IsFinite($rate) -or $rate -lt 15 -or $rate -gt 1000) {
        throw 'FrameCap must be original, refresh, uncapped, or a rate from 15 through 1000.'
    }
    $pcOptions.PORT_FPS_LIMIT = if ($rate -eq 30) { 'true30' } else { $rate.ToString('R', $culture) }
}

$root = (Get-Item -LiteralPath $PackageRoot).FullName
$exe = [IO.Path]::GetFullPath($ExePath, $root)
$elf = [IO.Path]::GetFullPath($ElfPath, $root)
$vfs = [IO.Path]::GetFullPath($VfsRoot, $root)
$disc = if ($DiscRoot) { [IO.Path]::GetFullPath($DiscRoot, $root) } else { Join-Path $vfs 'bdvd' }
$cwd = Join-Path $vfs 'cwd'
$preflight = Join-Path $PSScriptRoot '../tools/preflight.ps1'
& (Join-Path $PSHOME 'pwsh.exe') -NoProfile -File $preflight -PackageRoot $root -ExePath $exe -ElfPath $elf -VfsRoot $vfs -DiscRoot $disc
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
if ($pcOptions.Count) { Assert-OptionReaders $exe @($pcOptions.Keys) }
if ($CheckOnly) { return }

if (Test-Path -LiteralPath $HoldFile) {
    throw 'The project has paused native game launches.'
}
[IO.Directory]::CreateDirectory($cwd) | Out-Null
[IO.Directory]::CreateDirectory((Join-Path $vfs 'dev_hdd1')) | Out-Null
$start = [Diagnostics.ProcessStartInfo]::new()
$start.FileName = $exe
$start.WorkingDirectory = $cwd
$start.UseShellExecute = $false
$start.ArgumentList.Add($elf)
$link = Join-Path $cwd ("netlink-" + [guid]::NewGuid().ToString('N') + ".up")
# Isolate interactive play from the build shell's automation, capture and network switches.
foreach ($key in @($start.Environment.Keys)) {
    if ($key -eq 'PS3RECOMP_GCM_FLIP_PACING' -or
        $key -match '^(PS3_|PAD_|RSX_|D3D12_|GCM_|SPU_|PORT_PEEK|PORT_POKE|PORT_FOV|PORT_FPS_)') {
        [void]$start.Environment.Remove($key)
    }
}
$settings = @{
    PS3_VFS_ROOT = $disc
    PS3_HDD0_ROOT = (Join-Path $vfs 'dev_hdd0')
    PS3_HDD1_ROOT = (Join-Path $vfs 'dev_hdd1')
    PS3_DEV_FLASH = (Join-Path $vfs 'dev_flash')
    PS3_BOOT_PATH = '/dev_hdd0/game/BCES00008/USRDIR/EBOOT.BIN'
    PS3_LANG = '1'
    PS3_TITLE = 'Warhawk'
    PS3_WINDOW_DPI = '0'
    PS3_NET_LOOPBACK = '1'
    PS3_NET_LOOPBACK_IP = '127.0.0.4'
    PS3_NET_LOOPBACK_LINK = $link
    SCREEN_AS_TEX = '0'
}
foreach ($key in $settings.Keys) { $start.Environment[$key] = $settings[$key] }
foreach ($key in $pcOptions.Keys) { $start.Environment[$key] = $pcOptions[$key] }
$lock = [IO.File]::Open((Join-Path $cwd 'warhawk-session.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
try {
    $game = [Diagnostics.Process]::Start($start)
    try {
        # The original game samples cable state at boot before entering Local Games.
        if (-not $game.WaitForExit(2000)) { [IO.File]::WriteAllText($link, 'up') }
        $game.WaitForExit()
        $exitCode = $game.ExitCode
    } finally { $game.Dispose() }
} finally {
    [IO.File]::Delete($link)
    $lock.Dispose()
}
exit $exitCode
