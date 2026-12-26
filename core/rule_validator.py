"""Rule schema validation."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable

import yaml

ACTION_TYPES = {"delete_dir", "delete_contents", "shell_cmd", "migrate", "skip"}
RISK_LEVELS = {"safe", "low", "medium", "high"}
DETECTORS = {"path_exists", "jetbrains_old_versions", "browser_caches"}


def validate_rule_files(rules_dir: Path) -> list[str]:
    """Validate built-in and contrib rule YAML files."""
    errors: list[str] = []
    required = {"safe_cleanup.yaml": "rules", "app_signatures.yaml": "rules",
                "migration_candidates.yaml": "candidates", "heuristic_patterns.yaml": "patterns"}
    for filename in required:
        if not (rules_dir / filename).is_file():
            errors.append(f"Missing required rules: {rules_dir / filename}")
    for path in _rule_files(rules_dir):
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except Exception as exc:
            errors.append(f"{path}: YAML parse failed: {exc}")
            continue

        if not isinstance(data, dict):
            errors.append(f"{path}: expected a mapping")
            continue
        if path.name in required and not data.get(required[path.name]):
            errors.append(f"{path}: empty or missing {required[path.name]}")
            continue
        if path.name == "heuristic_patterns.yaml":
            errors.extend(_validate_heuristic_file(path, data))
        elif path.name == "migration_candidates.yaml":
            errors.extend(_validate_migration_file(path, data))
        else:
            errors.extend(_validate_rules_file(path, data))
    return errors


def _rule_files(rules_dir: Path) -> Iterable[Path]:
    yield from sorted(rules_dir.glob("*.yaml"))
    contrib = rules_dir / "contrib"
    if contrib.exists():
        yield from sorted(contrib.glob("*.yaml"))


def _validate_rules_file(path: Path, data: dict) -> list[str]:
    errors: list[str] = []
    rules = data.get("rules")
    if not isinstance(rules, list):
        return [f"{path}: expected top-level 'rules' list"]
    seen = set()
    for idx, rule in enumerate(rules):
        prefix = f"{path}: rules[{idx}]"
        if not isinstance(rule, dict):
            errors.append(f"{prefix}: expected object")
            continue
        _require(rule, "id", prefix, errors)
        _require(rule, "name", prefix, errors)
        _validate_enum(rule, "action", ACTION_TYPES, prefix, errors)
        _validate_enum(rule, "risk", RISK_LEVELS, prefix, errors)
        _validate_safe_action(rule, prefix, errors)
        if "min_age_days" in rule:
            days = rule["min_age_days"]
            if type(days) is not int or days < 1 or rule.get("action") != "delete_contents":
                errors.append(f"{prefix}: min_age_days requires positive days and delete_contents")
        detector = rule.get("detector", "path_exists")
        if detector not in DETECTORS:
            errors.append(f"{prefix}: unknown detector '{detector}'")
        if detector == "path_exists":
            _require(rule, "path", prefix, errors)
        if detector == "jetbrains_old_versions":
            _require(rule, "scan_path", prefix, errors)
        if rule.get("action") == "shell_cmd":
            _require(rule, "cmd", prefix, errors)
        rid = rule.get("id")
        if rid in seen:
            errors.append(f"{prefix}: duplicate id '{rid}'")
        seen.add(rid)
    return errors


def _validate_heuristic_file(path: Path, data: dict) -> list[str]:
    errors: list[str] = []
    patterns = data.get("patterns")
    if not isinstance(patterns, list):
        return [f"{path}: expected top-level 'patterns' list"]
    seen = set()
    for idx, pattern in enumerate(patterns):
        prefix = f"{path}: patterns[{idx}]"
        if not isinstance(pattern, dict):
            errors.append(f"{prefix}: expected object")
            continue
        _require(pattern, "id", prefix, errors)
        _require(pattern, "name", prefix, errors)
        _validate_enum(pattern, "action", ACTION_TYPES, prefix, errors)
        _validate_enum(pattern, "risk", RISK_LEVELS, prefix, errors)
        _validate_safe_action(pattern, prefix, errors)
        regex = pattern.get("name_regex")
        if not regex:
            errors.append(f"{prefix}: missing 'name_regex'")
        else:
            try:
                re.compile(regex, re.IGNORECASE)
            except re.error as exc:
                errors.append(f"{prefix}: invalid name_regex: {exc}")
        pid = pattern.get("id")
        if pid in seen:
            errors.append(f"{prefix}: duplicate id '{pid}'")
        seen.add(pid)
    return errors


def _validate_migration_file(path: Path, data: dict) -> list[str]:
    errors: list[str] = []
    candidates = data.get("candidates")
    if not isinstance(candidates, list):
        return [f"{path}: expected top-level 'candidates' list"]
    seen = set()
    for idx, candidate in enumerate(candidates):
        prefix = f"{path}: candidates[{idx}]"
        if not isinstance(candidate, dict):
            errors.append(f"{prefix}: expected object")
            continue
        _require(candidate, "id", prefix, errors)
        _require(candidate, "name", prefix, errors)
        _require(candidate, "source", prefix, errors)
        _validate_enum(candidate, "risk", RISK_LEVELS, prefix, errors)
        cid = candidate.get("id")
        if cid in seen:
            errors.append(f"{prefix}: duplicate id '{cid}'")
        seen.add(cid)
    return errors


def _require(obj: dict, key: str, prefix: str, errors: list[str]) -> None:
    if key not in obj or obj[key] in ("", None):
        errors.append(f"{prefix}: missing '{key}'")


def _validate_enum(obj: dict, key: str, allowed: set[str], prefix: str, errors: list[str]) -> None:
    value = obj.get(key)
    if value not in allowed:
        errors.append(f"{prefix}: '{key}' must be one of {sorted(allowed)}, got {value!r}")


def _validate_safe_action(obj: dict, prefix: str, errors: list[str]) -> None:
    if obj.get("risk") == "safe" and obj.get("action") in {"delete_dir", "delete_contents"}:
        errors.append(
            f"{prefix}: risk 'safe' is reserved for controlled cleanup commands; "
            f"use 'low' or higher for {obj.get('action')!r}"
        )
