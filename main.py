#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""TidyC: AI 驱动的 C 盘智能清理与迁移工具。

用法:
  tidyc                       # 启动 TUI（双击 exe 也是这个入口）
  tidyc doctor                # AI coding 工作站体检
  tidyc scan                  # 扫描并出报告
  tidyc analyze               # 扫描 + 分析，出清理建议（dry-run）
  tidyc clean                 # 交互式确认执行清理
  tidyc clean -y              # 跳过确认直接执行安全项
  tidyc migrate               # 列出迁移候选
  tidyc migrate --source PATH # 迁移指定目录到 D 盘
  tidyc run                   # 全流程：扫描→分析→确认→清理→对比
"""
from __future__ import annotations

import os
import sys
from datetime import datetime
from importlib import metadata
from pathlib import Path

import click
import yaml

# 确保能 import 本地包
sys.path.insert(0, str(Path(__file__).resolve().parent))

from core.scanner import scan_system
from core.analyzer import RuleAnalyzer
from core.cleaner import Cleaner
from core.migrator import Migrator
from core.reporter import (
    print_scan_report, print_actions_report, confirm_actions,
    print_before_after, get_c_drive_free_mb, print_doctor_report,
)
from core.safety import setup_logging
from core import safety
from core.plan import build_plan, plan_to_json, write_plan
from core.rule_validator import validate_rule_files
from core.audit import AuditLog
from core.artifacts import artifact_path, timestamp
from core.paths import app_path, output_root, resource_path
from core.policy import is_auto_safe_action
from core.doctor import analyze_doctor, report_to_json, scan_doctor_raw
from llm.client import LLMClient

PACKAGE_NAME = "tidyc"
APP_NAME = "tidyc"
FALLBACK_VERSION = "0.1.2"


def _configure_stdio() -> None:
    """Prefer UTF-8 console output on Windows runners and redirected logs."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


_configure_stdio()


def _package_version() -> str:
    pyproject = Path(__file__).resolve().parent / "pyproject.toml"
    if pyproject.exists():
        for line in pyproject.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("version"):
                return line.split("=", 1)[1].strip().strip('"')
    try:
        return metadata.version(PACKAGE_NAME)
    except metadata.PackageNotFoundError:
        return FALLBACK_VERSION


__version__ = _package_version()


def _load_config() -> dict:
    """加载配置，优先 config.yaml，否则用默认。"""
    candidates = [Path.cwd() / "config.yaml", app_path("config.yaml")]
    cfg_path = next((path for path in candidates if path.exists()), candidates[0])
    if cfg_path.exists():
        try:
            with open(cfg_path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f) or {}
        except yaml.YAMLError as e:
            click.secho(f"[!] 配置文件解析失败，使用默认配置: {e}", fg="yellow", err=True)
    return {}


def _should_pause_on_frozen_startup_failure(exit_code) -> bool:
    return (
        getattr(sys, "frozen", False)
        and len(sys.argv) == 1
        and exit_code not in (0, None)
        and os.environ.get("TIDYC_NO_ERROR_PAUSE") != "1"
    )


def _pause_on_frozen_startup_failure() -> None:
    try:
        input("\nTidyC failed to start. Press Enter to close this window...")
    except Exception:
        pass


def _make_analyzer(config: dict, quiet: bool = False) -> RuleAnalyzer:
    llm_cfg = (config.get("llm") or {}) if config else {}
    llm = LLMClient(llm_cfg) if llm_cfg else None
    if llm and not llm.enabled and not quiet:
        click.secho("[i] 未配置 LLM API key，使用纯规则模式", fg="yellow", err=True)
    target = ((config.get("migration") or {}).get("target_drive", "D:")) if config else "D:"
    return RuleAnalyzer(llm_client=llm, target_drive=target)


def _select_actions(actions, yes: bool):
    """选择要执行的 action；-y 只自动选择可执行的 safe 项。"""
    if yes:
        return [a for a in actions if is_auto_safe_action(a)]
    return confirm_actions(actions)


def _timestamp() -> str:
    return timestamp()


def _artifact_path(kind: str, name: str, suffix: str) -> str:
    return artifact_path(kind, name, suffix)


def _resolve_log_file(log_file: str) -> str:
    path = Path(log_file)
    if path.is_absolute():
        return str(path)
    return str(output_root() / path)


def _prepare_restore_point(enabled: bool, operation: str) -> None:
    if enabled:
        click.secho("正在尝试创建系统还原点...", fg="cyan")
        safety.create_restore_point(f"TidyC before {operation}")
    else:
        click.secho(
            "提示：本次是真正执行。可加 --restore-point 尝试先创建系统还原点。",
            fg="yellow",
            err=True,
        )


def _match_migration_candidate(source: str, target_drive: str) -> dict | None:
    from core.analyzer import load_rules, _expand
    import glob

    norm_source = os.path.normpath(source).lower()
    for rule in load_rules("migration_candidates.yaml"):
        pattern = _expand(rule.get("source", ""), target_drive)
        if "*" in pattern or "?" in pattern:
            matches = glob.glob(pattern)
        else:
            matches = [pattern]
        for match in matches:
            if os.path.normpath(match).lower() == norm_source:
                return {"rule": rule, "source": match}
    return None


def _launch_tui(config: dict, min_size: int = 50, restore_point: bool = False) -> None:
    try:
        from tui.app import run_tui
    except ImportError as e:
        if getattr(sys, "frozen", False):
            raise click.ClickException(
                f"TUI runtime module missing in packaged executable: {e}. "
                "Please download a newer release or rebuild the package."
            )
        raise click.ClickException(
            f"未安装 TUI 依赖: {e}. 请运行 pip install -r requirements.txt"
        )
    if os.environ.get("TIDYC_PROBE_TUI_LAUNCH") == "1":
        click.echo("default TUI launch probe passed")
        return
    run_tui(config=config, min_size=min_size, restore_point=restore_point)


@click.group(invoke_without_command=True)
@click.option("--verbose", is_flag=True, help="显示详细日志")
@click.version_option(__version__, "--version", "-V", prog_name=APP_NAME)
@click.pass_context
def cli(ctx, verbose):
    """TidyC: AI 驱动的 C 盘智能清理与迁移工具。"""
    config = _load_config()
    log_file = ((config.get("safety") or {}).get("log_file", "cleanup.log")) if config else "cleanup.log"
    setup_logging(_resolve_log_file(log_file))
    if ctx.invoked_subcommand is None:
        _launch_tui(config)


@cli.command()
@click.option("--min-size", default=50, help="AppData 目录最小显示阈值(MB)")
@click.option("--deep", is_flag=True, help="深扫 C:\\ 顶层目录(较慢)")
def scan(min_size, deep):
    """扫描系统并输出占用报告。"""
    click.secho("正在扫描系统...", fg="cyan")
    result = scan_system(min_size_mb=min_size, deep=deep)
    print_scan_report(result)


@cli.command()
@click.option("--json", "json_output", is_flag=True, help="只输出 JSON 体检报告")
@click.option("--with-llm", is_flag=True, help="如已配置 LLM，则生成综合建议")
@click.option("--report-file", type=click.Path(dir_okay=False), help="保存 JSON 体检报告")
def doctor(json_output, with_llm, report_file):
    """评估当前电脑是否适合高强度 AI coding。"""
    config = _load_config()
    if not json_output:
        click.secho("正在采集工作站硬件与性能信号...", fg="cyan")
    raw = scan_doctor_raw()
    if not raw:
        raise click.ClickException("工作站体检扫描失败")

    llm = None
    if with_llm:
        llm_cfg = config.get("llm") or {}
        llm = LLMClient(llm_cfg)
        if not llm.enabled and not json_output:
            click.secho("[i] 未配置 LLM API key，仅输出本地规则诊断", fg="yellow", err=True)

    report = analyze_doctor(raw, llm_client=llm)
    json_text = report_to_json(report)
    if report_file:
        Path(report_file).write_text(json_text, encoding="utf-8")
        if not json_output:
            click.secho(f"体检报告已保存: {report_file}", fg="green")

    if json_output:
        click.echo(json_text)
    else:
        print_doctor_report(report)


@cli.command()
@click.option("--min-size", default=50, help="AppData 目录最小显示阈值(MB)")
@click.option("--deep", is_flag=True, help="深扫 C:\\ 顶层目录(较慢)")
@click.option("--json", "json_output", is_flag=True, help="只输出 JSON 计划，便于重定向保存")
@click.option("--plan-file", type=click.Path(dir_okay=False), help="将分析计划保存为 JSON 文件")
def analyze(min_size, deep, json_output, plan_file):
    """扫描 + 分析，输出清理建议（不执行）。"""
    config = _load_config()
    if not json_output:
        click.secho("正在扫描系统...", fg="cyan")
    result = scan_system(min_size_mb=min_size, deep=deep)
    if not json_output:
        print_scan_report(result)

    if not json_output:
        click.secho("\n正在分析可清理项...", fg="cyan")
    analyzer = _make_analyzer(config, quiet=json_output)
    actions = analyzer.analyze(result)
    plan = build_plan(result, actions)

    if plan_file:
        write_plan(plan, plan_file)
        if not json_output:
            click.secho(f"\n已保存计划文件: {plan_file}", fg="green")

    if json_output:
        click.echo(plan_to_json(plan))
    else:
        print_actions_report(actions)


@cli.command()
@click.option("--min-size", default=50, help="AppData 目录最小显示阈值(MB)")
@click.option("-y", "--yes", is_flag=True, help="跳过确认直接执行(仅安全项)")
@click.option("--dry-run", is_flag=True, default=True, help="dry-run 模式(默认)")
@click.option("--execute", is_flag=True, help="真正执行删除(覆盖 dry-run)")
@click.option("--plan-file", type=click.Path(dir_okay=False), help="执行前保存选中项计划 JSON")
@click.option("--audit-file", type=click.Path(dir_okay=False), help="执行审计 JSONL 日志")
@click.option("--restore-point", is_flag=True, help="真正执行前尝试创建系统还原点")
def clean(min_size, yes, dry_run, execute, plan_file, audit_file, restore_point):
    """执行清理。默认 dry-run，加 --execute 才真正删除。"""
    config = _load_config()
    result = scan_system(min_size_mb=min_size)
    analyzer = _make_analyzer(config)
    actions = analyzer.analyze(result)

    if not actions:
        click.secho("未发现可清理项。", fg="green")
        return

    # 选择要执行的
    selected = _select_actions(actions, yes)

    if not selected:
        click.secho("未选择任何项，退出。", fg="yellow")
        return

    is_dry = dry_run and not execute
    if is_dry:
        click.secho("\n⚠ Dry-run 模式（不会真正删除）。加 --execute 真正执行。", fg="yellow")
    else:
        _prepare_restore_point(restore_point, "clean")

    selected_plan = build_plan(result, selected)
    plan_file = plan_file or _artifact_path("plans", "clean-plan", "json")
    write_plan(selected_plan, plan_file)
    click.secho(f"执行前计划已保存: {plan_file}", fg="green")

    before = get_c_drive_free_mb()
    audit_file = audit_file or _artifact_path("audits", "clean-audit", "jsonl")
    audit = AuditLog(audit_file, "clean")
    audit.event("plan_written", plan_file=plan_file, selected_count=len(selected), dry_run=is_dry)
    cleaner = Cleaner(dry_run=is_dry, audit=audit)
    stats = cleaner.execute(selected)
    audit.event("execution_summary", stats=stats, plan_file=plan_file)

    click.secho(f"\n成功 {stats['success']} / 失败 {stats['failed']} / "
                f"跳过 {stats['skipped']}", fg="cyan")
    click.secho(f"审计日志已保存: {audit_file}", fg="green")

    if not is_dry:
        after = get_c_drive_free_mb()
        print_before_after(before, after)


@cli.command()
@click.option("--source", help="指定要迁移的源目录路径")
@click.option("--target", help="迁移目标路径(默认按规则生成)")
@click.option("--target-drive", default="D:", help="迁移目标盘")
@click.option("--dry-run", is_flag=True, default=True, help="dry-run 模式(默认)")
@click.option("--execute", is_flag=True, help="真正执行迁移")
@click.option("--plan-file", type=click.Path(dir_okay=False), help="迁移前保存计划 JSON")
@click.option("--audit-file", type=click.Path(dir_okay=False), help="迁移审计 JSONL 日志")
@click.option("--restore-point", is_flag=True, help="真正执行前尝试创建系统还原点")
def migrate(source, target, target_drive, dry_run, execute, plan_file, audit_file, restore_point):
    """迁移大目录到其他盘并建符号链接。"""
    audit_file = audit_file or _artifact_path("audits", "migrate-audit", "jsonl")
    audit = AuditLog(audit_file, "migrate")
    migrator = Migrator(target_drive=target_drive,
                        dry_run=(dry_run and not execute),
                        audit=audit)

    if source:
        is_dry = dry_run and not execute
        if not is_dry:
            _prepare_restore_point(restore_point, "migrate")
        candidate = _match_migration_candidate(source, target_drive)
        processes = (candidate or {}).get("rule", {}).get("processes")
        plan = {
            "schema_version": 1,
            "generated_at": datetime.now().astimezone().isoformat(),
            "operation": "migrate",
            "dry_run": is_dry,
            "source": source,
            "target": target,
            "target_drive": target_drive,
            "matched_rule": (candidate or {}).get("rule"),
            "required_processes_closed": processes or [],
        }
        plan_file = plan_file or _artifact_path("plans", "migrate-plan", "json")
        write_plan(plan, plan_file)
        audit.event("plan_written", plan_file=plan_file, source=source, target=target, dry_run=is_dry)
        click.secho(f"迁移前计划已保存: {plan_file}", fg="green")
        ok = migrator.migrate(source, target, require_app_closed=processes)
        audit.event("execution_summary", success=ok, plan_file=plan_file)
        click.secho("迁移完成" if ok else "迁移失败",
                    fg="green" if ok else "red")
        click.secho(f"审计日志已保存: {audit_file}", fg="green")
        return

    # 列出所有候选
    click.secho("迁移候选目录：", fg="cyan")
    candidates = migrator.list_candidates()
    try:
        from rich.table import Table
        from rich.console import Console
        console = Console()
        t = Table(show_lines=True)
        t.add_column("#")
        t.add_column("名称")
        t.add_column("大小(MB)", justify="right")
        t.add_column("风险")
        t.add_column("源路径")
        avail = [(i, c) for i, c in enumerate(candidates) if c["exists"]]
        for i, c in avail:
            t.add_row(str(i), c["rule"].get("name", ""),
                      f"{c['size_mb']:.0f}",
                      c["rule"].get("risk", "medium"),
                      c["source"])
        console.print(t)
    except ImportError:
        avail = [(i, c) for i, c in enumerate(candidates) if c["exists"]]
        for i, c in avail:
            click.echo(f"  [{i}] {c['rule'].get('name', '')} ({c['size_mb']:.0f}MB) - {c['source']}")

    if not avail:
        click.secho("无可用迁移候选。", fg="yellow")
        return

    click.secho("\n使用: tidyc migrate --source <源路径> --execute", fg="cyan")


@cli.command("validate-rules")
def validate_rules():
    """校验 rules/ 下的规则文件 schema。"""
    rules_dir = resource_path("rules")
    errors = validate_rule_files(rules_dir)
    if errors:
        click.secho(f"规则校验失败：{len(errors)} 个问题", fg="red", err=True)
        for error in errors:
            click.echo(f"  - {error}", err=True)
        raise click.ClickException("rule validation failed")
    click.secho("规则校验通过", fg="green")


@cli.command("self-check")
def self_check():
    """检查打包运行时的关键资源和可选界面依赖。"""
    checks = [
        resource_path("rules", "safe_cleanup.yaml"),
        resource_path("rules", "app_signatures.yaml"),
        resource_path("scripts", "powershell", "scan_system.ps1"),
        resource_path("scripts", "powershell", "scan_doctor.ps1"),
    ]
    missing = [str(path) for path in checks if not path.exists()]
    if missing:
        for path in missing:
            click.echo(f"missing resource: {path}", err=True)
        raise click.ClickException("runtime resource check failed")

    try:
        from tui.app import run_tui as _run_tui
    except ImportError as e:
        raise click.ClickException(f"TUI runtime import failed: {e}")

    if not callable(_run_tui):
        raise click.ClickException("TUI runtime import failed: run_tui is not callable")
    click.secho("self-check passed", fg="green")


@cli.command()
@click.option("--min-size", default=50, help="AppData 目录最小显示阈值(MB)")
@click.option("--restore-point", is_flag=True, help="真正执行前尝试创建系统还原点")
def tui(min_size, restore_point):
    """启动 Textual TUI 安全驾驶舱。"""
    _launch_tui(config=_load_config(), min_size=min_size, restore_point=restore_point)


@cli.command()
@click.option("--min-size", default=50)
@click.option("-y", "--yes", is_flag=True)
@click.option("--execute", is_flag=True, help="真正执行(否则 dry-run)")
@click.option("--plan-file", type=click.Path(dir_okay=False), help="执行前保存选中项计划 JSON")
@click.option("--audit-file", type=click.Path(dir_okay=False), help="执行审计 JSONL 日志")
@click.option("--restore-point", is_flag=True, help="真正执行前尝试创建系统还原点")
def run(min_size, yes, execute, plan_file, audit_file, restore_point):
    """全流程：扫描 → 分析 → 确认 → 清理 → 对比。"""
    config = _load_config()
    result = scan_system(min_size_mb=min_size)
    print_scan_report(result)

    analyzer = _make_analyzer(config)
    actions = analyzer.analyze(result)
    print_actions_report(actions)

    if not actions:
        click.secho("未发现可清理项。", fg="green")
        return

    selected = _select_actions(actions, yes)
    if not selected:
        click.secho("未选择任何项，退出。", fg="yellow")
        return

    is_dry = not execute
    if is_dry:
        click.secho("\n⚠ Dry-run 模式。加 --execute 真正执行。", fg="yellow")
    else:
        _prepare_restore_point(restore_point, "run")

    selected_plan = build_plan(result, selected)
    plan_file = plan_file or _artifact_path("plans", "run-plan", "json")
    write_plan(selected_plan, plan_file)
    click.secho(f"执行前计划已保存: {plan_file}", fg="green")

    before = get_c_drive_free_mb()
    audit_file = audit_file or _artifact_path("audits", "run-audit", "jsonl")
    audit = AuditLog(audit_file, "run")
    audit.event("plan_written", plan_file=plan_file, selected_count=len(selected), dry_run=is_dry)
    stats = Cleaner(dry_run=is_dry, audit=audit).execute(selected)
    audit.event("execution_summary", stats=stats, plan_file=plan_file)
    click.secho(f"审计日志已保存: {audit_file}", fg="green")

    if not is_dry:
        print_before_after(before, get_c_drive_free_mb())


if __name__ == "__main__":
    try:
        cli()
    except SystemExit as e:
        if _should_pause_on_frozen_startup_failure(e.code):
            _pause_on_frozen_startup_failure()
        raise
    except Exception as e:
        if _should_pause_on_frozen_startup_failure(1):
            click.echo(f"Unexpected startup error: {e}", err=True)
            _pause_on_frozen_startup_failure()
        raise
