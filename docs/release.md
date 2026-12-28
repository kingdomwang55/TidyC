# Release packaging

TidyC can be shipped as a Windows executable so users do not need to install
Python or project dependencies first.

## Release shape

The release includes two independent Windows x64 ZIP files. The main archive contains the application.

```text
tidyc-0.4.3-windows-x64.zip
├── tidyc.exe
├── QUICKSTART.txt
├── README.md
├── LICENSE
├── SECURITY.md
├── docs/
│   ├── recovery.md
│   └── tui-user-guide.md
└── config.example.yaml
```

`tidyc.exe` is a console application. Double-clicking it opens the TUI, which is
the recommended entry point for ordinary users. It also supports the same
commands as the Python entry point:

```powershell
.\tidyc.exe
.\tidyc.exe --version
.\tidyc.exe doctor
.\tidyc.exe scan
.\tidyc.exe analyze
.\tidyc.exe tui
```

Rules, PowerShell scanner scripts, and docs are bundled into the executable.
Plans and audit logs are written to the current working directory. The
`release` extra pins Textual 8.2.8 and Rich 15.0.0 so the packaged terminal
runtime matches the Windows-verified version; normal source dependencies keep
their broader compatibility ranges.

The second archive, `TidyC-Scan-Compare-Windows-x64.zip`, contains the offline scanner comparison. Extract it fully and run `Start.cmd`. It compares the pinned v0.2.1 scanner against the release scanner with the same rules and Python runtime. It writes reports under `Results` without executing cleanup.

## Build on Windows

From the repository root:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\release\build-windows.ps1
```

The script runs tests, installs release dependencies, builds with PyInstaller,
smoke-tests the packaged executable, including the no-argument TUI entry probe,
and writes:

```text
dist\tidyc-<version>-windows-x64.zip
```

To skip tests during local iteration:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\release\build-windows.ps1 -SkipTests
```

Build the comparison after the application because the application build clears `dist`. Use a checkout containing the v0.2.1 commit. The builder verifies pinned SHA-256 digests for the embedded Python and PyYAML downloads.

```powershell
python tests/test_scan_compare.py
python scripts/scan_compare/build_bundle.py
python tests/smoke_scan_bundle.py
```

## Build in GitHub Actions

The repository includes `.github/workflows/release.yml`.

It runs on:

- manual `workflow_dispatch`
- tag pushes matching `v*`

The workflow:

1. installs Python 3.11 and the project in editable mode;
2. compiles the source, runs the rule, terminal and comparison tests, and validates rules
3. runs `scripts\release\build-windows.ps1 -SkipTests` using PowerShell 7 to preserve UTF-8 instructions
4. tests, builds and smoke-tests the portable comparison using both scanners
5. uploads both ZIPs to the `tidyc-windows-x64` workflow artifact and attaches both to GitHub Releases on version tag pushes.

Publishing checklist:

1. Update `CHANGELOG.md`.
2. Update `pyproject.toml` version.
3. Run `python tests/test_rules.py`, `python tests/test_tui.py` and `python tests/test_scan_compare.py`.
4. Run `tidyc validate-rules`.
5. Create and push a tag, for example `v0.4.3`.
6. Download the workflow artifact and smoke-test it on a Windows machine.
7. Open the packaged TUI in a real console. Capture both the loading and result
   views, switch languages and pages, select an item, open Preview and the
   review sheet, and resize to 80×24. Do not treat HeadlessDriver images or the
   launch probe as visual acceptance. See `windows-ui-acceptance-2026-12-28.md`.

## Smoke test a built exe

```powershell
.\dist\tidyc-0.4.3-windows-x64\tidyc.exe --version
.\dist\tidyc-0.4.3-windows-x64\tidyc.exe validate-rules
.\dist\tidyc-0.4.3-windows-x64\tidyc.exe self-check
$env:TIDYC_PROBE_TUI_LAUNCH = "1"
.\dist\tidyc-0.4.3-windows-x64\tidyc.exe
Remove-Item Env:\TIDYC_PROBE_TUI_LAUNCH
.\dist\tidyc-0.4.3-windows-x64\tidyc.exe doctor --json > doctor-report.json
.\dist\tidyc-0.4.3-windows-x64\tidyc.exe analyze --json > plan.json
```

Do not run the no-argument command in unattended CI because it intentionally
opens the interactive TUI unless `TIDYC_PROBE_TUI_LAUNCH=1` is set. That probe
returns before mounting the interface; it verifies the entry point and imports,
not fonts, colors, input, layout or terminal repainting.

## Optional LLM config

The executable runs locally by default. To enable LLM support, copy:

```text
config.example.yaml
```

to:

```text
config.yaml
```

next to `tidyc.exe` or in the current working directory, then fill in the model
provider settings.

## Notes and limitations

- Windows Defender or SmartScreen may warn on unsigned executables. Code signing
  is a future release-hardening step.
- The package is intentionally console-based. A GUI installer can come later.
- Build the Windows package on Windows so PowerShell scanner behavior can be
  smoke-tested before publishing.
