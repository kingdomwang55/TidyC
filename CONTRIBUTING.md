# Contributing

Thanks for considering a contribution. This project is a local Windows disk
cleanup advisor, so conservative defaults matter more than clever automation.

## Development setup

```bash
python -m pip install -e .
tidyc validate-rules
python tests/test_rules.py
```

The package exposes a console command after editable install:

```bash
tidyc --help
```

## Project principles

- Advisor-first: scan and explain before doing anything destructive.
- Default safe: dry-run by default; real execution requires `--execute`.
- Recoverable deletion: deleted files must go through the Windows Recycle Bin.
- No surprise network calls: LLM support must remain optional and off by default.
- Auditable execution: real execution should write a plan and audit log.

## Adding rules

Read [docs/rule-schema.md](docs/rule-schema.md) first.

Rule contribution workflow:

1. Prefer generic `heuristic_patterns.yaml` patterns when they are broadly applicable.
2. Use `app_signatures.yaml` for app-specific cache/update/package-manager rules.
3. Use `migration_candidates.yaml` for large user data that should be moved, not deleted.
4. Put experimental/community examples in `rules/contrib/`.
5. Run:
   ```bash
   tidyc validate-rules
   python tests/test_rules.py
   ```

Risk guidance:

- `safe`: controlled cleanup commands that use the owning tool's purge command.
- `low`: generated data that is usually recoverable or rebuildable, such as caches,
  temp files, logs, and old installers.
- `medium`: user-adjacent data, backups, extensions, chat data, Docker/WSL data.
- `high`: system/security-sensitive data; high-risk actions are skipped.

Do not mark backups, projects, chat history, documents, or extension directories as
`safe` or `low`.

Do not mark raw directory deletion (`delete_dir` or `delete_contents`) as `safe`.
Use `low` or higher so users must explicitly review it.

## Code contributions

Before opening a PR:

```bash
python -m compileall -q .
python tests/test_rules.py
tidyc validate-rules
```

When changing execution behavior, add or update tests for:

- dry-run behavior;
- real execution plan/audit output;
- recovery hints;
- migration rollback or validation;
- JSON output purity for machine-readable commands.

## Documentation

Update README or docs when changing user-visible commands, safety behavior, rule
schema, TUI shortcuts, or execution artifacts.
