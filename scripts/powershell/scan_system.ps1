# scan_system.ps1
# Windows system scanner - outputs JSON for Python to parse.
# Usage: powershell -ExecutionPolicy Bypass -File scan_system.ps1 -MinSizeMB 50 [-Deep] [-OutFile path.json]
#   -MinSizeMB  minimum dir size threshold (MB), default 50
#   -Deep       deep scan (recurse C:\ top-level, slower)
#   -OutFile    write JSON to file (UTF-8) instead of stdout (recommended)

param(
    [int]$MinSizeMB = 50,
    [switch]$Deep,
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

function New-Entry {
    param([string]$Name, [string]$Path, [double]$SizeBytes)
    return [PSCustomObject]@{
        name    = $Name
        path    = $Path
        size_mb = [math]::Round($SizeBytes / 1MB, 1)
    }
}

$result = [ordered]@{}

# --- 1. System info ---
$os = Get-CimInstance Win32_OperatingSystem
$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
$gpu = Get-CimInstance Win32_VideoController | Where-Object { $_.Name -notmatch 'Remote' } | Select-Object -First 1
$result.system = [PSCustomObject]@{
    os            = $os.Caption + ' ' + $os.Version
    cpu           = $cpu.Name
    cores         = [int]$cpu.NumberOfCores
    ram_total_gb  = [math]::Round($os.TotalVisibleMemorySize / 1MB, 1)
    ram_free_gb   = [math]::Round($os.FreePhysicalMemory / 1MB, 1)
    gpu           = $gpu.Name
}

# --- 2. Disk usage ---
$disks = @(Get-CimInstance Win32_LogicalDisk -Filter "DriveType=3" | ForEach-Object {
    if ($null -eq $_.Size -or $null -eq $_.FreeSpace) { return }
    $total = [double]$_.Size
    $free = [double]$_.FreeSpace
    [PSCustomObject]@{
        drive    = $_.DeviceID
        total_gb = [math]::Round($total / 1GB, 4)
        free_gb  = [math]::Round($free / 1GB, 4)
        used_pct = if ($total -gt 0) { [math]::Round(($total - $free) / $total * 100, 1) } else { 0 }
    }
})
$result.disks = $disks

# --- 3. C:\ top-level dirs ---
$cTop = @()
if ($Deep) {
    Get-ChildItem 'C:\' -Force -ErrorAction SilentlyContinue | Where-Object PSIsContainer | ForEach-Object {
        $cTop += (New-Entry $_.Name $_.FullName (Get-DirSize $_.FullName))
    }
}
$result.c_top_dirs = $cTop

# --- 4. AppData large dirs ---
$localAppData = $env:LOCALAPPDATA
$roamingAppData = $env:APPDATA

$userTempPath = Join-Path $localAppData 'Temp'
$userTempBytes = $null

function Scan-Children {
    param([string]$Base, [int]$MinMB, [ref]$TempBytes)
    $out = @()
    Get-ChildItem $Base -Force -ErrorAction SilentlyContinue | Where-Object PSIsContainer | ForEach-Object {
        # SilentlyContinue still records failures. Keep the original retry for partial reads.
        $lastError = $Error[0]
        $size = Get-DirSize $_.FullName
        if ($null -ne $TempBytes -and $_.FullName -ceq $userTempPath -and
            -not ($_.Attributes -band [IO.FileAttributes]::ReparsePoint) -and
            [object]::ReferenceEquals($lastError, $Error[0])) {
            $TempBytes.Value = $size
        }
        if ($size / 1MB -ge $MinMB) {
            $out += (New-Entry $_.Name $_.FullName $size)
        }
    }
    return $out
}

$result.appdata_local = Scan-Children $localAppData $MinSizeMB ([ref]$userTempBytes)
$result.appdata_roaming = Scan-Children $roamingAppData $MinSizeMB

# --- 5. Windows cache dirs ---
$cacheDirs = @(
    @{ name = 'Windows Temp';          path = 'C:\Windows\Temp' },
    @{ name = 'Prefetch';              path = 'C:\Windows\Prefetch' },
    @{ name = 'Windows Update Cache';  path = 'C:\Windows\SoftwareDistribution\Download' },
    @{ name = 'Delivery Optimization'; path = 'C:\Windows\SoftwareDistribution\DeliveryOptimization' },
    @{ name = 'User Temp';             path = "$localAppData\Temp" },
    @{ name = 'Recycle Bin';           path = 'C:\$Recycle.Bin' }
)
$cache = @()
foreach ($d in $cacheDirs) {
    $bytes = if ($d.name -eq 'User Temp' -and $null -ne $userTempBytes) {
        $userTempBytes
    } else {
        Get-DirSize $d.path
    }
    $cache += [PSCustomObject]@{
        name    = $d.name
        path    = $d.path
        size_mb = [math]::Round($bytes / 1MB, 1)
    }
}
$result.windows_cache = $cache

# --- 6. Top processes by memory ---
$procs = @(Get-Process -ErrorAction SilentlyContinue |
    Sort-Object WorkingSet64 -Descending |
    Select-Object -First 15 |
    ForEach-Object {
        [PSCustomObject]@{
            name     = $_.Name
            pid      = $_.Id
            mem_mb   = [math]::Round($_.WorkingSet64 / 1MB, 1)
            cpu_time = if ($_.CPU) { [math]::Round($_.CPU, 1) } else { 0 }
        }
    })
$result.top_processes = $procs

$result.generated_at = (Get-Date).ToString('o')

# --- Output JSON (UTF-8, no BOM) ---
try {
    $json = $result | ConvertTo-Json -Depth 6 -Compress
} catch {
    [Console]::Error.WriteLine("CONVERT_ERROR: " + $_.Exception.Message)
    exit 1
}
if (-not $json) {
    [Console]::Error.WriteLine("EMPTY_JSON keys=(" + ($result.Keys -join ',') + ")")
    exit 1
}

if ($OutFile -ne "") {
    # Write to file: explicit UTF-8 no BOM, avoids console encoding issues
    $utf8NoBom = New-Object System.Text.UTF8Encoding $false
    [System.IO.File]::WriteAllText($OutFile, $json, $utf8NoBom)
} else {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    [Console]::WriteLine($json)
}
