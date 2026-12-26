# Run the real scanner on a small fixture. No system folders or CIM are queried.
param([string]$Root)
$ErrorActionPreference = 'Stop'
$env:LOCALAPPDATA = Join-Path $Root Local
$env:APPDATA = Join-Path $Root Roaming
$scanner = Join-Path $PSScriptRoot '../scripts/powershell/scan_system.ps1'
$localTemp = Join-Path $env:LOCALAPPDATA Temp
$visits = [System.Collections.Generic.List[string]]::new()
function Get-CimInstance {}
function Get-Process {}
function Test-Path {
    param([string]$Path)
    return $Path.StartsWith($Root) -and [IO.Directory]::Exists($Path.Replace('\', [IO.Path]::DirectorySeparatorChar))
}
function Get-ChildItem {
    [CmdletBinding()]
    param([string]$Path, [switch]$Force, [switch]$Recurse)
    if (-not $Path.StartsWith($Root)) { throw 'Unexpected scan root' }
    $native = $Path.Replace('\', [IO.Path]::DirectorySeparatorChar)
    if ($Recurse -and $native -eq $localTemp) {
        $visits.Add($native)
        if ($partial -and $visits.Count -eq 1) {
            [pscustomobject]@{ Length = 123 }
            Write-Error 'A child could not be read' -ErrorAction SilentlyContinue
            return
        }
    }
    if ($hideLocal -and $native -eq $env:LOCALAPPDATA) { return }
    Microsoft.PowerShell.Management\Get-ChildItem -LiteralPath $native -Force:$Force -Recurse:$Recurse
}

foreach ($hideLocal in @($false, $true)) {
    foreach ($threshold in @(50, 0)) {
        $visits.Clear()
        $out = Join-Path $Root scan.json
        & $scanner -MinSizeMB $threshold -OutFile $out
        $scan = Get-Content -LiteralPath $out -Encoding UTF8 -Raw | ConvertFrom-Json
        $temp = $scan.windows_cache | Where-Object { $_.name -eq 'User Temp' }
        if ($temp.size_mb -ne 1) { throw 'Wrong User Temp measurement' }
        if ($threshold -eq 0 -and -not $hideLocal) {
            if ($scan.appdata_local.size_mb -ne 1 -or $scan.appdata_roaming.size_mb -ne 3) {
                throw 'Inconsistent AppData results'
            }
        } elseif ($scan.appdata_local) { throw 'Threshold or missing root ignored' }
        if ($visits.Count -ne 1) { throw "Local Temp traversals: $($visits.Count)" }
    }
}
# Do not reuse partial totals after an enumeration error.
$partial = $true
$hideLocal = $false
$visits.Clear()
& $scanner -MinSizeMB 0 -OutFile $out
$scan = Get-Content -LiteralPath $out -Encoding UTF8 -Raw | ConvertFrom-Json
$temp = $scan.windows_cache | Where-Object { $_.name -eq 'User Temp' }
if ($temp.size_mb -ne 1 -or $visits.Count -ne 2) { throw 'Partial Temp result reused' }
'ok'
