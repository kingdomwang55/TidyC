"""报告模块：扫描报告、清理建议、清理前后对比。"""
from __future__ import annotations

from typing import List

from .models import ScanResult, CleanupAction
from .policy import (
    effective_risk,
    is_auto_safe_action,
    is_executable_action,
    reclaimable_size_mb,
)
from .doctor import DoctorReport

try:
    from rich.console import Console
    from rich.table import Table
    from rich.panel import Panel
    from rich.prompt import Confirm
    _HAS_RICH = True
except ImportError:
    _HAS_RICH = False

console = Console() if _HAS_RICH else None

# 风险等级颜色
RISK_STYLES = {
    "safe": "green",
    "low": "cyan",
    "medium": "yellow",
    "high": "red",
}


def _print(text: str = "", style: str = "") -> None:
    if _HAS_RICH:
        console.print(text, style=style)
    else:
        print(text)


def print_scan_report(result: ScanResult) -> None:
    """打印扫描报告。"""
    if _HAS_RICH:
        console.rule("[bold blue]系统扫描报告")

    # 系统信息
    sys = result.system
    sys_lines = [
        f"操作系统  : {sys.os}",
        f"CPU       : {sys.cpu} ({sys.cores} 核)",
        f"内存      : {sys.ram_total_gb} GB 总量 / {sys.ram_free_gb} GB 可用",
        f"显卡      : {sys.gpu}",
    ]
    if _HAS_RICH:
        console.print(Panel("\n".join(sys_lines), title="系统配置", border_style="blue"))
    else:
        print("=== 系统配置 ===")
        print("\n".join(sys_lines))

    # 磁盘
    if result.disks:
        t = Table(title="磁盘占用", show_lines=False) if _HAS_RICH else None
        if _HAS_RICH:
            for col in ("盘符", "总量(GB)", "剩余(GB)", "使用率"):
                t.add_column(col, justify="right")
            for d in result.disks:
                style = "red" if d.used_pct > 85 else ("yellow" if d.used_pct > 70 else "green")
                t.add_row(d.drive, f"{d.total_gb}", f"{d.free_gb}",
                          f"[{style}]{d.used_pct}%[/{style}]")
            console.print(t)
        else:
            print("\n=== 磁盘占用 ===")
            for d in result.disks:
                print(f"  {d.drive} {d.total_gb}GB / 剩余 {d.free_gb}GB / {d.used_pct}%")

    # Windows 缓存
    _print_dir_table("Windows 缓存目录", result.windows_cache)

    # AppData Local
    _print_dir_table("AppData\\Local 大目录 (>阈值)", result.appdata_local)

    # AppData Roaming
    _print_dir_table("AppData\\Roaming 大目录 (>阈值)", result.appdata_roaming)

    # Top 进程
    if result.top_processes:
        t = Table(title="内存占用 Top 进程") if _HAS_RICH else None
        if _HAS_RICH:
            for col in ("进程", "PID", "内存(MB)", "CPU时间(s)"):
                t.add_column(col, justify="right")
            for p in result.top_processes:
                t.add_row(p.name, str(p.pid), f"{p.mem_mb}", f"{p.cpu_time}")
            console.print(t)
        else:
            print("\n=== 内存占用 Top 进程 ===")
            for p in result.top_processes:
                print(f"  {p.name:<25} PID={p.pid:<8} {p.mem_mb}MB")


def _print_dir_table(title: str, entries: list) -> None:
    if not entries:
        return
    if _HAS_RICH:
        t = Table(title=title)
        t.add_column("名称", overflow="fold")
        t.add_column("大小(MB)", justify="right")
        t.add_column("路径", overflow="fold")
        for e in sorted(entries, key=lambda x: x.size_mb, reverse=True):
            t.add_row(e.name, f"{e.size_mb:.0f}", e.path)
        console.print(t)
    else:
        print(f"\n=== {title} ===")
        for e in sorted(entries, key=lambda x: x.size_mb, reverse=True):
            print(f"  {e.size_mb:>10.1f} MB  {e.name}  ({e.path})")


def print_actions_report(actions: List[CleanupAction]) -> None:
    """打印清理建议报告。"""
    if not actions:
        _print("[green]未发现可清理项。[/green]" if _HAS_RICH else "未发现可清理项。")
        return

    total_mb = reclaimable_size_mb(actions)
    if _HAS_RICH:
        console.rule(f"[bold yellow]清理建议 (共 {len(actions)} 项，预计释放 {total_mb:.0f} MB)")
        t = Table(show_lines=True)
        t.add_column("#", justify="right", style="dim")
        t.add_column("名称", overflow="fold")
        t.add_column("大小(MB)", justify="right")
        t.add_column("风险")
        t.add_column("来源")
        t.add_column("动作")
        t.add_column("说明", overflow="fold")
        for i, a in enumerate(actions, 1):
            t.add_row(
                str(i), a.name, f"{a.size_mb:.0f}",
                f"[{RISK_STYLES.get(a.risk, 'white')}]{a.risk}[/]",
                a.source, a.action, a.suggestion,
            )
        console.print(t)
    else:
        print(f"\n=== 清理建议 (共 {len(actions)} 项，预计释放 {total_mb:.0f} MB) ===")
        for i, a in enumerate(actions, 1):
            print(f"  {i}. [{a.risk}] {a.name} ({a.size_mb:.0f}MB) - {a.suggestion}")

    # 风险分布
    risk_counts = {r: 0 for r in RISK_STYLES}
    for a in actions:
        risk_counts[a.risk] = risk_counts.get(a.risk, 0) + 1
    dist = "  ".join(f"{r}:{n}" for r, n in risk_counts.items() if n)
    _print(f"\n风险分布: {dist}", style="dim")


def print_doctor_report(report: DoctorReport) -> None:
    """Print AI workstation doctor report."""
    if _HAS_RICH:
        console.rule("[bold magenta]AI Coding 工作站体检")
        console.print(Panel(
            f"[bold]评分[/]: {report.score}/100\n[bold]结论[/]: {report.verdict}",
            title="总体判断",
            border_style="magenta",
        ))
    else:
        print("\n=== AI Coding 工作站体检 ===")
        print(f"评分: {report.score}/100")
        print(f"结论: {report.verdict}")

    facts = report.facts
    machine = facts.get("machine", {})
    cpu = facts.get("cpu", {})
    memory = facts.get("memory", {})
    c_drive = facts.get("c_drive", {})
    summary_rows = [
        ("整机", f"{machine.get('manufacturer', '')} {machine.get('model', '')}".strip() or "-"),
        ("主板", machine.get("baseboard", "") or "-"),
        ("CPU", f"{cpu.get('name', '')} ({cpu.get('cores', 0)}C/{cpu.get('logical_processors', 0)}T)"),
        ("内存", f"{memory.get('total_gb', 0)} GB / 空闲 {memory.get('free_gb', 0)} GB / 插槽 {memory.get('slots_used', 0)}/{memory.get('slots_total', 0)}"),
        ("C盘", f"{c_drive.get('free_gb', 0)} GB free / used {c_drive.get('used_pct', 0)}%"),
        ("NVMe", "yes" if facts.get("has_nvme") else "not detected"),
    ]
    if _HAS_RICH:
        table = Table(title="关键证据", show_lines=False)
        table.add_column("项目", style="cyan")
        table.add_column("值", overflow="fold")
        for key, value in summary_rows:
            table.add_row(key, str(value))
        console.print(table)
    else:
        print("\n=== 关键证据 ===")
        for key, value in summary_rows:
            print(f"{key}: {value}")

    severity_style = {
        "critical": "bold red",
        "high": "red",
        "medium": "yellow",
        "low": "cyan",
        "info": "green",
    }
    if report.findings:
        if _HAS_RICH:
            table = Table(title="瓶颈与证据", show_lines=True)
            table.add_column("级别")
            table.add_column("问题", overflow="fold")
            table.add_column("证据", overflow="fold")
            table.add_column("建议", overflow="fold")
            for finding in report.findings:
                style = severity_style.get(finding.severity, "white")
                table.add_row(
                    f"[{style}]{finding.severity}[/]",
                    finding.title,
                    finding.evidence,
                    finding.recommendation,
                )
            console.print(table)
        else:
            print("\n=== 瓶颈与证据 ===")
            for finding in report.findings:
                print(f"[{finding.severity}] {finding.title}: {finding.evidence} -> {finding.recommendation}")

    _print_plan("建议先做", report.priority_plan)
    _print_plan("0 成本到升级预算", report.budget_plan)
    _print_plan("需要人工确认", report.verification_needed)
    _print_plan("暂不建议", report.not_recommended)
    _print_plan("软件优化优先级", report.software_plan)
    _print_plan("硬件升级优先级", report.upgrade_plan)

    if report.llm_summary:
        if _HAS_RICH:
            console.print(Panel(report.llm_summary, title="LLM 综合建议", border_style="blue"))
        else:
            print("\n=== LLM 综合建议 ===")
            print(report.llm_summary)


def _print_plan(title: str, items: list[str]) -> None:
    if not items:
        return
    if _HAS_RICH:
        table = Table(title=title)
        table.add_column("#", justify="right")
        table.add_column("建议", overflow="fold")
        for index, item in enumerate(items, 1):
            table.add_row(str(index), item)
        console.print(table)
    else:
        print(f"\n=== {title} ===")
        for index, item in enumerate(items, 1):
            print(f"{index}. {item}")


def print_before_after(before_mb: float | None, after_mb: float | None) -> None:
    """打印清理前后对比。"""
    if before_mb is None or after_mb is None:
        _print("无法读取 C 盘可用空间，净变化未知。")
        return
    freed = after_mb - before_mb
    if _HAS_RICH:
        console.rule("[bold green]清理结果")
        t = Table(show_header=False)
        t.add_column(justify="right", style="cyan")
        t.add_column()
        t.add_row("清理前剩余", f"{before_mb:.0f} MiB")
        t.add_row("清理后剩余", f"{after_mb:.0f} MiB")
        t.add_row("可用空间净变化", f"{freed:+.0f} MiB")
        console.print(t)
    else:
        print(f"\n=== 清理结果 ===")
        print(f"  清理前剩余: {before_mb:.0f} MiB")
        print(f"  清理后剩余: {after_mb:.0f} MiB")
        print(f"  可用空间净变化: {freed:+.0f} MiB")


def confirm_actions(actions: List[CleanupAction], auto_yes: bool = False) -> List[CleanupAction]:
    """交互式确认要执行的 actions，返回用户选中的。"""
    executable_actions = [a for a in actions if is_executable_action(a)]
    if auto_yes or not executable_actions:
        return executable_actions

    actions = executable_actions
    total_mb = reclaimable_size_mb(actions)
    risk_counts = {}
    for a in actions:
        risk = effective_risk(a)
        risk_counts[risk] = risk_counts.get(risk, 0) + 1

    print()
    _print(f"共 {len(actions)} 项，预计释放 {total_mb:.0f} MB", style="bold")
    _print(f"风险分布: {'  '.join(f'{r}:{n}' for r, n in sorted(risk_counts.items()))}", style="dim")
    print()

    selected = []
    for i, a in enumerate(actions, 1):
        risk = effective_risk(a)
        prompt = f"[{i}/{len(actions)}] {a.name} ({risk} | {a.size_mb:.0f}MB) - {a.suggestion[:40]}"
        default_yes = is_auto_safe_action(a)
        if _HAS_RICH:
            ok = Confirm.ask(prompt, default=default_yes)
        else:
            hint = "[Y/n/q]" if default_yes else "[y/N/q]"
            ans = input(f"{prompt} {hint} ").strip().lower()
            if ans == "q":
                _print(f"跳过剩余 {len(actions) - i} 项", style="dim")
                break
            ok = default_yes if ans == "" else ans in ("y", "yes")
        if ok:
            selected.append(a)
    return selected


def get_c_drive_free_mb() -> float | None:
    """获取 C 盘当前剩余空间(MB)。"""
    try:
        import shutil
        return shutil.disk_usage("C:\\").free / (1024 * 1024)
    except OSError:
        return None
