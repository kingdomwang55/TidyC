param(
    [string]$Version = "",
    [switch]$SkipTests
)

$ErrorActionPreference = "Stop"

function Invoke-Native {
    param(
        [Parameter(Mandatory = $true)]
        [string]$FilePath,

        [Parameter(ValueFromRemainingArguments = $true)]
        [string[]]$Arguments
    )

    & $FilePath @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Command failed with exit code ${LASTEXITCODE}: $FilePath $($Arguments -join ' ')"
    }
}

$Root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Set-Location $Root
$VenvDir = Join-Path $Root ".release-venv"
$Python = Join-Path $VenvDir "Scripts\python.exe"
$TidyC = Join-Path $VenvDir "Scripts\tidyc.exe"

if (-not $Version) {
    $PyProject = Get-Content "pyproject.toml" -Raw
    if ($PyProject -notmatch '(?m)^version\s*=\s*"([^"]+)"') {
        throw "Unable to read project version from pyproject.toml"
    }
    $Version = $Matches[1]
}

if (-not (Test-Path $Python)) {
    Invoke-Native python -m venv $VenvDir
}

Invoke-Native $Python -m pip install --upgrade pip
Invoke-Native -FilePath $Python -Arguments @("-m", "pip", "install", "-e", ".[release]")

if (-not $SkipTests) {
    Invoke-Native $Python -m compileall -q .
    Invoke-Native $Python tests/test_rules.py
    Invoke-Native $Python tests/test_tui.py
    Invoke-Native $TidyC validate-rules
}

Remove-Item -Recurse -Force build, dist -ErrorAction SilentlyContinue
Invoke-Native $Python -m PyInstaller --clean --noconfirm packaging/tidyc.spec

$PackageName = "tidyc-$Version-windows-x64"
$PackageDir = Join-Path "dist" $PackageName
New-Item -ItemType Directory -Force $PackageDir | Out-Null

Copy-Item "dist\tidyc.exe" (Join-Path $PackageDir "tidyc.exe") -Force
Copy-Item "README.md" $PackageDir -Force
New-Item -ItemType Directory -Force (Join-Path $PackageDir "assets\branding") | Out-Null
Copy-Item "assets\branding\tidyc-deluxe.png" (Join-Path $PackageDir "assets\branding") -Force
Copy-Item "LICENSE" $PackageDir -Force
Copy-Item "SECURITY.md" $PackageDir -Force
Copy-Item "config.example.yaml" $PackageDir -Force
New-Item -ItemType Directory -Force (Join-Path $PackageDir "docs") | Out-Null
Copy-Item "docs\recovery.md", "docs\tui-user-guide.md" -Destination (Join-Path $PackageDir "docs") -Force

@"
TidyC $Version

Quick start:
  Double-click tidyc.exe to open the TUI.
  双击 tidyc.exe 直接打开 TUI。
  Click a name for details. Check a box and press X to preview without deleting files.
  点名称看详情，勾选后按 X 预演，不会删除文件。按 F2 查看结果。
  Guide / 使用指南  docs\tui-user-guide.md

Terminal:
  .\tidyc.exe
  .\tidyc.exe --version
  .\tidyc.exe doctor
  .\tidyc.exe scan
  .\tidyc.exe analyze
  .\tidyc.exe tui

In the TUI, Ctrl+X opens a review. Esc cancels. Tool commands may be irreversible.
按 Ctrl+X 核对清单，按 Esc 取消。工具命令可能无法撤销。

Recovery / 恢复:
  See docs\recovery.md. / 查看 docs\recovery.md。
  Cleanup deletion goes to Windows Recycle Bin. / 清理删除项会进入 Windows 回收站。
  --restore-point uses Windows System Restore / VSS. / --restore-point 使用 Windows 系统还原 / VSS。

Optional:
  Copy config.example.yaml to config.yaml next to tidyc.exe to enable LLM settings.
"@ | Set-Content -Encoding UTF8 (Join-Path $PackageDir "QUICKSTART.txt")

$ZipPath = Join-Path "dist" "$PackageName.zip"
Remove-Item $ZipPath -Force -ErrorAction SilentlyContinue
Compress-Archive -Path (Join-Path $PackageDir "*") -DestinationPath $ZipPath

$ExePath = Join-Path $PackageDir "tidyc.exe"
Invoke-Native -FilePath $ExePath -Arguments @("--version")
Invoke-Native -FilePath $ExePath -Arguments @("validate-rules")
Invoke-Native -FilePath $ExePath -Arguments @("self-check")
$env:TIDYC_PROBE_TUI_LAUNCH = "1"
try {
    Invoke-Native -FilePath $ExePath -Arguments @()
}
finally {
    Remove-Item Env:\TIDYC_PROBE_TUI_LAUNCH -ErrorAction SilentlyContinue
}

Write-Host "Built release package:"
Write-Host "  $ZipPath"
Write-Host ""
Write-Host "Smoke tests passed:"
Write-Host "  .\$PackageDir\tidyc.exe --version"
Write-Host "  .\$PackageDir\tidyc.exe validate-rules"
Write-Host "  .\$PackageDir\tidyc.exe self-check"
Write-Host "  TIDYC_PROBE_TUI_LAUNCH=1 .\$PackageDir\tidyc.exe"
