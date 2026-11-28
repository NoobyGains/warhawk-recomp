#Requires -Version 7.0
<#
.SYNOPSIS
    Start the local Warhawk Windows build with its own save directory and loopback network.
.EXAMPLE
    ./launcher/play.ps1 -PackageRoot 'D:/Games/Warhawk' -ElfPath 'inputs/EBOOT-0150.elf'
#>
[CmdletBinding()]
param(
    [string]$PackageRoot = (Join-Path $PSScriptRoot '..'),
    [string]$ExePath = 'bin/WarhawkRecomp.exe',
    [string]$ElfPath = 'inputs/EBOOT-0150.elf',
    [string]$VfsRoot = 'vfs',
    [string]$DiscRoot,
    [string]$HoldFile = (Join-Path $PSScriptRoot '../work/team/NO-GAME-RUNS.hold'),
    [switch]$CheckOnly
)

$ErrorActionPreference = 'Stop'
$root = (Get-Item -LiteralPath $PackageRoot).FullName
$exe = [IO.Path]::GetFullPath($ExePath, $root)
$elf = [IO.Path]::GetFullPath($ElfPath, $root)
$vfs = [IO.Path]::GetFullPath($VfsRoot, $root)
$disc = if ($DiscRoot) { [IO.Path]::GetFullPath($DiscRoot, $root) } else { Join-Path $vfs 'bdvd' }
$cwd = Join-Path $vfs 'cwd'
$preflight = Join-Path $PSScriptRoot '../tools/preflight.ps1'
& (Join-Path $PSHOME 'pwsh.exe') -NoProfile -File $preflight -PackageRoot $root -ExePath $exe -ElfPath $elf -VfsRoot $vfs -DiscRoot $disc
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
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
    if ($key -match '^(PS3_|PAD_|RSX_|D3D12_|GCM_|SPU_|PORT_PEEK|PORT_POKE)') {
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
