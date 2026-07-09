# scan_doctor.ps1
# Collect workstation hardware/performance signals for AI coding diagnostics.

param(
    [string]$OutFile = ""
)

$ErrorActionPreference = 'SilentlyContinue'
$ProgressPreference = 'SilentlyContinue'

function Convert-BytesToGB {
    param([double]$Bytes)
    if ($Bytes -le 0) { return 0 }
    return [math]::Round($Bytes / 1GB, 1)
}

function Get-ActivePowerPlan {
    $line = powercfg /GETACTIVESCHEME 2>$null
    if (-not $line) { return "" }
    return ($line -join " ").Trim()
}

function Get-VisualEffectsMode {
    $path = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Explorer\VisualEffects"
    $value = (Get-ItemProperty -Path $path -Name VisualFXSetting -ErrorAction SilentlyContinue).VisualFXSetting
    switch ($value) {
        1 { return "best_appearance" }
        2 { return "best_performance" }
        3 { return "custom" }
        default { return "windows_default_or_unknown" }
    }
}

$os = Get-CimInstance Win32_OperatingSystem
$computer = Get-CimInstance Win32_ComputerSystem
$cpu = Get-CimInstance Win32_Processor | Select-Object -First 1
$baseboard = Get-CimInstance Win32_BaseBoard | Select-Object -First 1
$bios = Get-CimInstance Win32_BIOS | Select-Object -First 1
$memArray = Get-CimInstance Win32_PhysicalMemoryArray | Select-Object -First 1
$memModules = @(Get-CimInstance Win32_PhysicalMemory | ForEach-Object {
    [PSCustomObject]@{
        bank        = $_.BankLabel
        slot        = $_.DeviceLocator
        capacity_gb = Convert-BytesToGB $_.Capacity
        speed_mhz   = [int]$_.Speed
        type        = [int]$_.SMBIOSMemoryType
        form_factor = [int]$_.FormFactor
        manufacturer = $_.Manufacturer
        part_number = ($_.PartNumber -as [string]).Trim()
    }
})

$totalSlots = if ($memArray.MemoryDevices) { [int]$memArray.MemoryDevices } else { 0 }
$maxMemoryKb = if ($memArray.MaxCapacityEx -and $memArray.MaxCapacityEx -gt 0) {
    [double]$memArray.MaxCapacityEx
} else {
    [double]$memArray.MaxCapacity
}
$maxMemoryGb = if ($maxMemoryKb -gt 0) { [math]::Round($maxMemoryKb / 1MB, 1) } else { 0 }

$diskDrives = @(Get-CimInstance Win32_DiskDrive | ForEach-Object {
    $bus = if ($_.BusType) { "$($_.BusType)" } else { "" }
    $pnp = "$($_.PNPDeviceID)"
    $model = "$($_.Model)"
    $isNvme = ($pnp -match "NVME") -or ($model -match "NVMe|PCIe")
    $isSsd = ($_.MediaType -match "SSD|Solid") -or $isNvme
    [PSCustomObject]@{
        index       = [int]$_.Index
        model       = $model
        interface   = "$($_.InterfaceType)"
        media_type  = "$($_.MediaType)"
        bus_type    = $bus
        size_gb     = Convert-BytesToGB $_.Size
        is_ssd      = [bool]$isSsd
        is_nvme     = [bool]$isNvme
    }
})

$logicalDisks = @(Get-CimInstance Win32_LogicalDisk -Filter "DriveType=3" | ForEach-Object {
    $total = [double]$_.Size
    $free = [double]$_.FreeSpace
    [PSCustomObject]@{
        drive    = $_.DeviceID
        total_gb = Convert-BytesToGB $total
        free_gb  = Convert-BytesToGB $free
        used_pct = if ($total -gt 0) { [math]::Round(($total - $free) / $total * 100, 1) } else { 0 }
    }
})

$gpus = @(Get-CimInstance Win32_VideoController | Where-Object { $_.Name -notmatch 'Remote' } | ForEach-Object {
    [PSCustomObject]@{
        name      = $_.Name
        vram_gb   = Convert-BytesToGB $_.AdapterRAM
        driver    = $_.DriverVersion
        processor = $_.VideoProcessor
    }
})

$pageFiles = @(Get-CimInstance Win32_PageFileUsage | ForEach-Object {
    [PSCustomObject]@{
        name             = $_.Name
        allocated_mb     = [int]$_.AllocatedBaseSize
        current_usage_mb = [int]$_.CurrentUsage
        peak_usage_mb    = [int]$_.PeakUsage
    }
})

$topProcesses = @(Get-Process -ErrorAction SilentlyContinue |
    Sort-Object WorkingSet64 -Descending |
    Select-Object -First 20 |
    ForEach-Object {
        [PSCustomObject]@{
            name   = $_.Name
            pid    = $_.Id
            mem_mb = [math]::Round($_.WorkingSet64 / 1MB, 1)
            cpu    = if ($_.CPU) { [math]::Round($_.CPU, 1) } else { 0 }
        }
    })

$devPaths = @(
    @{ name = "Docker Desktop data"; path = "$env:LOCALAPPDATA\Docker" },
    @{ name = "WSL packages"; path = "$env:LOCALAPPDATA\Packages" },
    @{ name = "JetBrains local data"; path = "$env:LOCALAPPDATA\JetBrains" },
    @{ name = "VS Code extensions"; path = "$env:USERPROFILE\.vscode\extensions" },
    @{ name = "Cursor extensions"; path = "$env:USERPROFILE\.cursor\extensions" },
    @{ name = "npm cache"; path = "$env:LOCALAPPDATA\npm-cache" },
    @{ name = "pnpm store"; path = "$env:LOCALAPPDATA\pnpm\store" },
    @{ name = "pip cache"; path = "$env:LOCALAPPDATA\pip\Cache" },
    @{ name = "uv cache"; path = "$env:LOCALAPPDATA\uv\cache" },
    @{ name = "Go build cache"; path = "$env:LOCALAPPDATA\go-build" }
)
$devSignals = @()
foreach ($item in $devPaths) {
    $exists = Test-Path $item.path
    $devSignals += [PSCustomObject]@{
        name   = $item.name
        path   = $item.path
        exists = [bool]$exists
    }
}

$result = [ordered]@{
    generated_at = (Get-Date).ToString('o')
    machine = [PSCustomObject]@{
        manufacturer = $computer.Manufacturer
        model        = $computer.Model
        system_type  = $computer.SystemType
        chassis      = $computer.PCSystemType
        baseboard    = if ($baseboard) { "$($baseboard.Manufacturer) $($baseboard.Product)" } else { "" }
        bios         = if ($bios) { "$($bios.Manufacturer) $($bios.SMBIOSBIOSVersion)" } else { "" }
    }
    os = [PSCustomObject]@{
        caption      = $os.Caption
        version      = $os.Version
        install_date = $os.InstallDate
        last_boot    = $os.LastBootUpTime
    }
    cpu = [PSCustomObject]@{
        name               = $cpu.Name
        cores              = [int]$cpu.NumberOfCores
        logical_processors = [int]$cpu.NumberOfLogicalProcessors
        max_clock_mhz      = [int]$cpu.MaxClockSpeed
    }
    memory = [PSCustomObject]@{
        total_gb       = [math]::Round($os.TotalVisibleMemorySize / 1MB, 1)
        free_gb        = [math]::Round($os.FreePhysicalMemory / 1MB, 1)
        slots_total    = $totalSlots
        slots_used     = $memModules.Count
        max_gb         = $maxMemoryGb
        modules        = $memModules
    }
    disks = $diskDrives
    logical_disks = $logicalDisks
    gpus = $gpus
    page_files = $pageFiles
    power = [PSCustomObject]@{
        active_plan    = Get-ActivePowerPlan
        visual_effects = Get-VisualEffectsMode
    }
    top_processes = $topProcesses
    dev_signals = $devSignals
}

try {
    $json = $result | ConvertTo-Json -Depth 8 -Compress
} catch {
    [Console]::Error.WriteLine("CONVERT_ERROR: " + $_.Exception.Message)
    exit 1
}

if ($OutFile -ne "") {
    $utf8NoBom = New-Object System.Text.UTF8Encoding $false
    [System.IO.File]::WriteAllText($OutFile, $json, $utf8NoBom)
} else {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    [Console]::WriteLine($json)
}
