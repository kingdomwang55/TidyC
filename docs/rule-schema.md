# Rule schema

Rules are YAML files under `rules/`. Built-in files are loaded by the app; `rules/contrib/`
is reserved for community examples and future opt-in rule packs.

Validate rules before sending a PR:

```bash
tidyc validate-rules
```

## Common fields

| Field | Required | Description |
|---|---:|---|
| `id` | yes | Stable unique identifier, snake_case recommended |
| `name` | yes | User-facing display name |
| `risk` | yes | `safe`, `low`, `medium`, or `high` |
| `action` | yes | `delete_dir`, `delete_contents`, `shell_cmd`, `migrate`, or `skip` |
| `suggestion` | recommended | Short explanation shown to the user |
| `confirm_required` | optional | Hint that the item should be manually confirmed |

Risk guidance:

- `safe`: controlled cleanup commands that use the owning tool's purge command
  and should not delete user-authored data. Do not use `safe` for raw directory
  deletion.
- `low`: generated data that is usually recoverable or rebuildable, such as
  caches, temp files, logs, and update installers.
- `medium`: user-adjacent data, backups, extensions, chat data, Docker/WSL data.
- `high`: system or identity/security-sensitive data. High-risk actions are skipped.

## `safe_cleanup.yaml` and `app_signatures.yaml`

Top-level shape:

```yaml
rules:
  - id: npm_cache
    name: "npm cache"
    detector: path_exists
    path: "${LOCALAPPDATA}/npm-cache"
    action: shell_cmd
    cmd: "npm cache clean --force"
    risk: safe
    suggestion: "Package download cache; rebuilt automatically."
```

Supported detectors:

- `path_exists`: expands environment variables and optional glob wildcards.
- `min_age_days` accepts a positive integer for `delete_contents` path rules. The user Temp rule defaults to one day. Only regular files from the preview are eligible. The cleaner rechecks file identity, size and timestamps and skips links, changed files and unreadable entries. Plans include file paths.
- `jetbrains_old_versions`: scans `scan_path`, groups JetBrains product versions,
  keeps `keep_latest`, and treats lower-version directories modified within
  `active_grace_days` as `medium`/`skip` instead of delete candidates.
- `browser_caches`: scans known Chrome/Edge/Brave/Firefox profile cache directories.

Available variables:

- `${LOCALAPPDATA}`
- `${APPDATA}`
- `${USERPROFILE}`
- `${WINDIR}`
- `${TEMP}`
- `${TARGET_DRIVE}`

Use `delete_contents` for cache directories that should remain present. Use `delete_dir`
only for generated directories that the app can recreate.

JetBrains detector fields:

- `scan_path`: JetBrains data directory to scan.
- `keep_latest`: number of highest versions to keep per product.
- `active_grace_days`: if an older version directory or any child was modified
  within this many days, the detector reports it as a manual-review `skip`
  action because it may still be the active IDE version.

## `heuristic_patterns.yaml`

Top-level shape:

```yaml
patterns:
  - id: app_cache
    name: "Application cache"
    name_regex: "^.*(cache|gpucache).*$"
    risk: low
    action: delete_contents
    suggestion: "Likely application cache; review before deleting."
```

`name_regex` is compiled with `re.IGNORECASE`, so do not use inline `(?i)` flags.
Patterns are matched against child and grandchild directory names of scanned AppData
directories.

## `migration_candidates.yaml`

Top-level shape:

```yaml
candidates:
  - id: wsl_data
    name: "WSL distro data"
    source: "${LOCALAPPDATA}/Packages/*Linux*/LocalState"
    target_pattern: "${TARGET_DRIVE}/Migrated/WSL"
    risk: medium
    suggestion: "Large distro data; stop WSL before migrating."
```

Migration candidates are suggestions, not cleanup rules. They should be conservative:
prefer `medium` risk unless the data is plainly generated and easy to rebuild.

## Contribution checklist

- Prefer generic heuristic patterns over app-specific paths when broadly applicable.
- Do not add rules that delete user documents, chat history, projects, or backups as `safe`/`low`.
- Do not mark `delete_dir` or `delete_contents` rules as `safe`; use `low` or higher.
- Use `medium` for anything a user might intentionally keep.
- Include a short `suggestion` explaining the tradeoff.
- Run `tidyc validate-rules`.
- Add or update tests when adding detector behavior.
