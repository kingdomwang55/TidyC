# scan_app.ps1
# App directory deep scanner - recurses a base path, outputs JSON.
# Usage: powershell -ExecutionPolicy Bypass -File scan_app.ps1 -BasePath "C:\...\JetBrains" [-MinSizeMB 10] [-Depth 2] [-OutFile path.json]

param(
    [Parameter(Mandatory = $true)][string]$BasePath,
    [int]$MinSizeMB = 10,
    [int]$Depth = 2,
    [string]$OutFile = ""
)

$ErrorActionPreference = 'SilentlyContinue'
$ProgressPreference = 'SilentlyContinue'

function Get-DirSize {
    param([string]$Path)
    if (-not (Test-Path $Path)) { return 0 }
    $sum = (Get-ChildItem $Path -Recurse -Force -ErrorAction SilentlyContinue |
            Measure-Object Length -Sum -ErrorAction SilentlyContinue).Sum
    if ($null -eq $sum) { return 0 }
    return [double]$sum
}

function Scan-Recursive {
    param([string]$Path, [int]$CurrentDepth, [int]$MaxDepth, [int]$MinMB)
    $entries = @()
    if (-not (Test-Path $Path)) { return $entries }

    Get-ChildItem $Path -Force -ErrorAction SilentlyContinue | ForEach-Object {
        $isDir = $_.PSIsContainer
        $size = if ($isDir) { Get-DirSize $_.FullName } else { [double]$_.Length }
        if ($size / 1MB -ge $MinMB) {
            $entry = [PSCustomObject]@{
                name     = $_.Name
                path     = $_.FullName
                size_mb  = [math]::Round($size / 1MB, 1)
                is_dir   = $isDir
                children = @()
            }
            if ($isDir -and $CurrentDepth -lt $MaxDepth) {
                $entry.children = Scan-Recursive $_.FullName ($CurrentDepth + 1) $MaxDepth $MinMB
            }
            $entries += $entry
        }
    }
    return $entries
}

$result = [ordered]@{
    base_path = $BasePath
    exists    = (Test-Path $BasePath)
    total_mb  = [math]::Round((Get-DirSize $BasePath) / 1MB, 1)
    entries   = Scan-Recursive $BasePath 0 $Depth $MinSizeMB
}

$json = $result | ConvertTo-Json -Depth 8 -Compress
if ($OutFile -ne "") {
    $utf8NoBom = New-Object System.Text.UTF8Encoding $false
    [System.IO.File]::WriteAllText($OutFile, $json, $utf8NoBom)
} else {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    [Console]::WriteLine($json)
}
