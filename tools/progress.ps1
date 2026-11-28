#Requires -Version 5.1
<#
.SYNOPSIS
Shows the milestones and lanes recorded in work/team/progress.json.
.EXAMPLE
./tools/progress.ps1
#>
[CmdletBinding()]
param()

$progressPath = Join-Path (Split-Path -Parent $PSScriptRoot) 'work/team/progress.json'
try {
    $progress = Get-Content -LiteralPath $progressPath -Raw -Encoding UTF8 -ErrorAction Stop |
        ConvertFrom-Json -ErrorAction Stop
} catch {
    throw "Could not load team progress from '$progressPath'. $($_.Exception.Message)"
}

$progress.title
$progress.headline
'Updated {0}' -f $progress.updated

''
'Milestones'
foreach ($milestone in $progress.milestones) {
    '  [{0}] {1}' -f $milestone.state, $milestone.name
}

''
'Lanes'
foreach ($lane in $progress.lanes) {
    '  [{0}] {1} ({2})' -f $lane.state, $lane.name, $lane.worker
}
