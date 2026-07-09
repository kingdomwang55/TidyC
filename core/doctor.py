"""Workstation doctor: assess a Windows PC for intensive AI coding."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, asdict, field
from typing import Any

from .paths import resource_path


_SCRIPTS_DIR = resource_path("scripts", "powershell")


@dataclass
class DoctorFinding:
    severity: str
    title: str
    evidence: str
    recommendation: str
    category: str = "general"

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class DoctorReport:
    score: int
    verdict: str
    generated_at: str
    facts: dict[str, Any]
    findings: list[DoctorFinding] = field(default_factory=list)
    priority_plan: list[str] = field(default_factory=list)
    verification_needed: list[str] = field(default_factory=list)
    not_recommended: list[str] = field(default_factory=list)
    budget_plan: list[str] = field(default_factory=list)
    upgrade_plan: list[str] = field(default_factory=list)
    software_plan: list[str] = field(default_factory=list)
    llm_summary: str = ""

    def to_dict(self) -> dict:
        data = asdict(self)
        data["findings"] = [finding.to_dict() for finding in self.findings]
        return data


def scan_doctor_raw(cancel_event=None) -> dict:
    """Collect raw workstation signals with PowerShell."""
    fd, tmp_path = tempfile.mkstemp(suffix=".json", prefix="tidyc_doctor_")
    os.close(fd)
    try:
        script = _SCRIPTS_DIR / "scan_doctor.ps1"
        cmd = [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy", "Bypass",
            "-File", str(script),
            "-OutFile", tmp_path,
        ]
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
            start = time.monotonic()
            while proc.poll() is None:
                if cancel_event is not None and cancel_event.is_set():
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=3)
                    return {}
                if time.monotonic() - start > 180:
                    proc.kill()
                    proc.wait(timeout=3)
                    print("[!] 工作站体检扫描超时", file=sys.stderr)
                    return {}
                time.sleep(0.1)
            stderr = proc.stderr.read() if proc.stderr else b""
        except FileNotFoundError:
            print("[!] 未找到 powershell，仅支持 Windows", file=sys.stderr)
            return {}

        if os.path.exists(tmp_path) and os.path.getsize(tmp_path) > 0:
            with open(tmp_path, "r", encoding="utf-8") as f:
                return json.load(f)
        if proc.returncode != 0:
            err = stderr.decode("utf-8", errors="replace") if stderr else ""
            print(f"[!] 工作站体检脚本失败: {err[:500]}", file=sys.stderr)
        return {}
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


def analyze_doctor(raw: dict, llm_client=None) -> DoctorReport:
    """Build a deterministic local assessment, optionally enriched by an LLM."""
    findings: list[DoctorFinding] = []
    facts = _extract_facts(raw)

    _assess_memory(facts, findings)
    _assess_disk(facts, findings)
    _assess_cpu_gpu(facts, findings)
    _assess_windows_settings(facts, findings)
    _assess_dev_load(facts, findings)

    score = _score(findings)
    verdict = _verdict(score)
    report = DoctorReport(
        score=score,
        verdict=verdict,
        generated_at=raw.get("generated_at", ""),
        facts=facts,
        findings=findings,
        priority_plan=_priority_plan(facts, findings),
        verification_needed=_verification_needed(facts),
        not_recommended=_not_recommended(facts),
        budget_plan=_budget_plan(facts, findings),
        upgrade_plan=_upgrade_plan(facts, findings),
        software_plan=_software_plan(findings),
    )

    if llm_client and getattr(llm_client, "enabled", False):
        prompt = _llm_prompt(report)
        report.llm_summary = llm_client.summarize(prompt) or ""
    return report


def report_to_json(report: DoctorReport) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2)


def _extract_facts(raw: dict) -> dict[str, Any]:
    machine = raw.get("machine") or {}
    memory = raw.get("memory") or {}
    logical_disks = raw.get("logical_disks") or []
    disks = raw.get("disks") or []
    c_drive = next((d for d in logical_disks if str(d.get("drive", "")).upper().startswith("C")), {})
    page_files = raw.get("page_files") or []
    page_peak = max((int(p.get("peak_usage_mb") or 0) for p in page_files), default=0)
    top_processes = raw.get("top_processes") or []
    dev_signals = raw.get("dev_signals") or []
    existing_dev = [d for d in dev_signals if d.get("exists")]
    nvme_disks = [d for d in disks if d.get("is_nvme")]
    ssd_disks = [d for d in disks if d.get("is_ssd")]

    return {
        "machine": machine,
        "os": raw.get("os") or {},
        "cpu": raw.get("cpu") or {},
        "memory": memory,
        "memory_slots_total": int(memory.get("slots_total") or 0),
        "memory_slots_used": int(memory.get("slots_used") or 0),
        "memory_max_gb": float(memory.get("max_gb") or 0),
        "memory_total_gb": float(memory.get("total_gb") or 0),
        "memory_free_gb": float(memory.get("free_gb") or 0),
        "logical_disks": logical_disks,
        "physical_disks": disks,
        "c_drive": c_drive,
        "has_nvme": bool(nvme_disks),
        "has_ssd": bool(ssd_disks),
        "nvme_disks": nvme_disks,
        "gpus": raw.get("gpus") or [],
        "page_files": page_files,
        "pagefile_peak_mb": page_peak,
        "power": raw.get("power") or {},
        "top_processes": top_processes,
        "dev_signals": existing_dev,
    }


def _assess_memory(facts: dict, findings: list[DoctorFinding]) -> None:
    total = facts["memory_total_gb"]
    free = facts["memory_free_gb"]
    slots_total = facts["memory_slots_total"]
    slots_used = facts["memory_slots_used"]
    max_gb = facts["memory_max_gb"]

    if total and total < 15:
        findings.append(DoctorFinding(
            "critical", "内存明显不足",
            f"当前内存 {total:.1f} GB，低于高强度 AI coding 的最低舒适线。",
            "优先升级到 32 GB；如果要同时跑 Docker/WSL/多个 IDE，建议 64 GB。",
            "hardware",
        ))
    elif total and total < 32:
        findings.append(DoctorFinding(
            "high", "内存可能是主要瓶颈",
            f"当前内存 {total:.1f} GB。Cursor/浏览器/IDE/Docker/WSL 并行时容易触发换页。",
            "优先评估升级到 32 GB；重度容器和本地模型用户可考虑 64 GB。",
            "hardware",
        ))
    elif total >= 32:
        findings.append(DoctorFinding(
            "info", "内存容量基本够用",
            f"当前内存 {total:.1f} GB。",
            "除非经常运行本地模型或多套容器，内存不是第一升级优先级。",
            "hardware",
        ))

    if free and free < 4:
        findings.append(DoctorFinding(
            "medium", "当前可用内存偏低",
            f"扫描时可用内存约 {free:.1f} GB。",
            "排查常驻进程、浏览器标签和 Docker/WSL；必要时重启后复测。",
            "performance",
        ))

    if slots_total and slots_used:
        if slots_used < slots_total:
            findings.append(DoctorFinding(
                "info", "内存仍有空插槽",
                f"检测到内存插槽 {slots_used}/{slots_total} 已使用。",
                "升级内存可行性较高；购买前确认 DDR 代际、频率、单条容量和兼容列表。",
                "upgrade",
            ))
        elif max_gb and max_gb > total:
            findings.append(DoctorFinding(
                "medium", "内存插槽已满但可能可替换升级",
                f"插槽 {slots_used}/{slots_total} 已使用，系统报告最大支持约 {max_gb:.0f} GB。",
                "需要替换现有内存条；确认设备是否板载内存和最大单条容量。",
                "upgrade",
            ))


def _assess_disk(facts: dict, findings: list[DoctorFinding]) -> None:
    c_drive = facts["c_drive"]
    free = float(c_drive.get("free_gb") or 0)
    total = float(c_drive.get("total_gb") or 0)
    used_pct = float(c_drive.get("used_pct") or 0)

    if total and (free < 30 or used_pct >= 90):
        findings.append(DoctorFinding(
            "high", "系统盘空间已经影响开发体验",
            f"C 盘剩余 {free:.1f} GB，使用率 {used_pct:.1f}%。",
            "优先清理/迁移开发缓存、Docker/WSL 数据和 IDE 缓存；保持至少 50-100 GB 余量。",
            "storage",
        ))
    elif total and (free < 80 or used_pct >= 80):
        findings.append(DoctorFinding(
            "medium", "系统盘余量偏紧",
            f"C 盘剩余 {free:.1f} GB，使用率 {used_pct:.1f}%。",
            "建议保持 15%-20% 空闲空间，避免索引、构建缓存和页面文件受影响。",
            "storage",
        ))

    if not facts["has_nvme"]:
        severity = "medium" if facts["has_ssd"] else "high"
        evidence = "未检测到 NVMe 磁盘。" if facts["physical_disks"] else "未能识别物理磁盘类型。"
        findings.append(DoctorFinding(
            severity, "未确认使用 NVMe SSD",
            evidence,
            "如果主板/笔记本支持 M.2 PCIe NVMe，把系统盘和开发工作区迁到 NVMe 会明显改善索引、依赖安装和构建体验。",
            "upgrade",
        ))
    else:
        names = ", ".join(d.get("model", "") for d in facts["nvme_disks"] if d.get("model"))
        findings.append(DoctorFinding(
            "info", "已检测到 NVMe SSD",
            names or "系统中存在 NVMe 磁盘。",
            "优先确认系统盘、项目目录、Docker/WSL 数据是否放在 NVMe 上。",
            "storage",
        ))

    if facts["pagefile_peak_mb"] >= 4096:
        findings.append(DoctorFinding(
            "high", "页面文件峰值偏高",
            f"页面文件峰值约 {facts['pagefile_peak_mb']} MB。",
            "这通常意味着内存压力真实存在；优先加内存，并把页面文件放在 SSD/NVMe。",
            "performance",
        ))


def _assess_cpu_gpu(facts: dict, findings: list[DoctorFinding]) -> None:
    cpu = facts["cpu"]
    cores = int(cpu.get("cores") or 0)
    logical = int(cpu.get("logical_processors") or 0)
    if cores and cores < 6:
        findings.append(DoctorFinding(
            "medium", "CPU 并发能力偏弱",
            f"CPU 为 {cpu.get('name', '')}，{cores} 核 / {logical} 线程。",
            "多 IDE、构建、Docker 和浏览器并行时会吃紧；优先优化后台进程，硬件升级需结合整机平台。",
            "hardware",
        ))

    gpus = facts["gpus"]
    if not gpus:
        findings.append(DoctorFinding(
            "info", "未识别到可用 GPU",
            "未检测到显卡信息。",
            "云端 AI coding 通常不需要独显；只有本地跑大模型/图形任务时再评估 GPU、电源和机箱空间。",
            "hardware",
        ))
    else:
        names = ", ".join(g.get("name", "") for g in gpus if g.get("name"))
        findings.append(DoctorFinding(
            "info", "GPU 不是默认优先升级项",
            names or "检测到显卡。",
            "如果主要使用云端模型，优先升级内存和 NVMe；本地模型再评估显存、电源功率和 PCIe 空间。",
            "hardware",
        ))


def _assess_windows_settings(facts: dict, findings: list[DoctorFinding]) -> None:
    power = facts["power"]
    active_plan = power.get("active_plan", "")
    if active_plan and not any(word in active_plan.lower() for word in ("high", "ultimate", "卓越", "高性能")):
        findings.append(DoctorFinding(
            "low", "电源计划可能偏保守",
            active_plan,
            "台式机或插电使用时可考虑高性能/卓越性能；笔记本需权衡温度和续航。",
            "software",
        ))

    visual = power.get("visual_effects", "")
    if visual == "best_performance":
        findings.append(DoctorFinding(
            "info", "视觉效果已偏性能优先",
            "Windows 视觉效果设置为最佳性能。",
            "这类优化对卡顿有帮助，但不能替代内存和磁盘瓶颈治理。",
            "software",
        ))


def _assess_dev_load(facts: dict, findings: list[DoctorFinding]) -> None:
    dev_names = [d.get("name", "") for d in facts["dev_signals"]]
    heavy = [name for name in dev_names if name in {"Docker Desktop data", "WSL packages", "JetBrains local data"}]
    if heavy:
        findings.append(DoctorFinding(
            "medium", "检测到重型开发负载痕迹",
            "、".join(heavy),
            "这些数据会放大内存、磁盘 IO 和 C 盘空间压力；建议结合 clean/migrate 管理缓存和大目录。",
            "developer_load",
        ))

    top = facts["top_processes"][:5]
    if top:
        evidence = ", ".join(f"{p.get('name')} {p.get('mem_mb')}MB" for p in top)
        findings.append(DoctorFinding(
            "info", "当前内存占用 Top 进程",
            evidence,
            "如果卡顿复现时这些进程持续占用靠前，优先定位浏览器、IDE、Docker/WSL 和杀毒扫描。",
            "performance",
        ))


def _score(findings: list[DoctorFinding]) -> int:
    score = 100
    penalties = {"critical": 35, "high": 22, "medium": 12, "low": 6, "info": 0}
    for finding in findings:
        score -= penalties.get(finding.severity, 0)
    return max(0, min(100, score))


def _verdict(score: int) -> str:
    if score >= 85:
        return "适合高强度 AI coding，主要做日常维护即可"
    if score >= 65:
        return "基本可用，但存在一两个明显瓶颈"
    if score >= 40:
        return "能用但会频繁卡顿，建议按优先级升级/优化"
    return "不适合高强度 AI coding，优先处理硬件瓶颈"


def _upgrade_plan(facts: dict, findings: list[DoctorFinding]) -> list[str]:
    plan: list[str] = []
    total = facts["memory_total_gb"]
    if total and total < 32:
        if facts["memory_slots_total"] and facts["memory_slots_used"] < facts["memory_slots_total"]:
            plan.append("优先加内存到 32 GB：检测到空闲内存插槽，升级成本通常较低。")
        else:
            plan.append("优先评估内存升级到 32 GB：可能需要替换现有内存或确认是否板载。")
    if not facts["has_nvme"]:
        plan.append("确认主板/整机是否支持 M.2 PCIe NVMe；若支持，优先把系统盘/项目目录迁到 NVMe SSD。")
    c_drive = facts["c_drive"]
    if float(c_drive.get("free_gb") or 0) < 80:
        plan.append("扩容或迁移系统盘数据：为 C 盘保留至少 50-100 GB 可用空间。")
    plan.append("显卡不是默认优先项：只有本地跑大模型/图形任务时，再评估显存、电源功率、机箱空间和 PCIe 插槽。")
    return plan


def _priority_plan(facts: dict, findings: list[DoctorFinding]) -> list[str]:
    """Reader-facing next actions, ordered by practical impact."""
    plan: list[str] = []
    finding_titles = {finding.title for finding in findings}
    c_drive = facts["c_drive"]

    if "系统盘空间已经影响开发体验" in finding_titles or "系统盘余量偏紧" in finding_titles:
        plan.append("先释放 C 盘空间：用 tidyc tui/analyze 逐项审核，优先处理缓存、升级包、Docker/WSL/IDE 数据。")
    if facts["memory_total_gb"] and facts["memory_total_gb"] < 32:
        plan.append("再确认内存升级：目标至少 32 GB；如果常开 Docker/WSL、多 IDE 或本地模型，按 64 GB 评估。")
    if not facts["has_nvme"]:
        plan.append("确认是否能上 NVMe：不要只凭扫描结论购买硬盘，先查整机/主板规格和现有硬盘占位。")
    if any(f.category == "performance" for f in findings):
        plan.append("复测卡顿现场：打开任务管理器观察内存、磁盘活动时间和 Top 进程，确认瓶颈是否稳定复现。")
    if float(c_drive.get("free_gb") or 0) >= 80 and facts["memory_total_gb"] >= 32:
        plan.append("当前硬件不急着升级：先治理启动项、后台进程、开发缓存和电源/视觉效果设置。")
    if not plan:
        plan.append("先保存本次 doctor JSON，等卡顿复现时再次运行，对比内存、磁盘和进程变化。")
    return plan


def _verification_needed(facts: dict) -> list[str]:
    checks: list[str] = []
    machine = facts.get("machine") or {}
    model = " ".join(
        part for part in (
            machine.get("manufacturer", ""),
            machine.get("model", ""),
            machine.get("baseboard", ""),
        ) if part
    ).strip()
    model_hint = f"（当前识别：{model}）" if model else ""

    if facts["memory_total_gb"] and facts["memory_total_gb"] < 32:
        checks.append(
            f"查厂商规格确认内存代际、最大容量、是否板载、空槽数量和推荐组合{model_hint}。"
        )
    elif facts["memory_slots_total"] == 0:
        checks.append("扫描未拿到可靠内存插槽信息；升级前需要用厂商规格页或 CPU-Z/HWiNFO 复核。")

    if not facts["has_nvme"]:
        checks.append(
            f"查厂商/主板规格确认是否有 M.2 插槽、是否支持 PCIe NVMe、长度规格和是否已被占用{model_hint}。"
        )

    if facts.get("gpus"):
        checks.append("如果考虑独显，先确认机箱空间、PCIe 插槽、电源额定功率和供电接口；云端 AI coding 通常不用优先加显卡。")
    else:
        checks.append("扫描未识别 GPU；只有本地跑大模型或图形任务时，才需要继续核对独显升级条件。")
    return checks


def _not_recommended(facts: dict) -> list[str]:
    items = [
        "不建议一键删除所有 safe 项；safe 代表风险较低，仍应看路径、软件和用途后再执行。",
        "不建议在未确认厂商规格前购买内存、NVMe 或显卡；扫描结果只能提示方向，不能替代兼容性确认。",
    ]
    if facts["memory_total_gb"] and facts["memory_total_gb"] < 32:
        items.append("不建议先升级显卡来解决云端 AI coding 卡顿；内存和系统盘 IO 通常更关键。")
    if not facts["has_nvme"]:
        items.append("不建议把项目、Docker/WSL 数据长期放在慢速或空间紧张的系统盘上。")
    return items


def _budget_plan(facts: dict, findings: list[DoctorFinding]) -> list[str]:
    plan = [
        "0 成本：清理/迁移缓存，减少启动项，关闭不必要常驻软件，保留高性能电源和最佳性能视觉效果。",
    ]
    if facts["memory_total_gb"] and facts["memory_total_gb"] < 32:
        plan.append("低到中成本：优先把内存补到 32 GB；重度 Docker/WSL/本地模型再考虑 64 GB。")
    if not facts["has_nvme"] or float(facts["c_drive"].get("free_gb") or 0) < 80:
        plan.append("中成本：确认支持后加装/更换 NVMe SSD，把系统、项目、包缓存、Docker/WSL 数据放到高速盘。")
    if any(f.category == "hardware" for f in findings):
        plan.append("高成本：只有确认 CPU 平台过旧或需要本地模型/图形计算时，再评估整机、显卡和电源升级。")
    return plan


def _software_plan(findings: list[DoctorFinding]) -> list[str]:
    plan = [
        "先运行 tidyc analyze/tui 审核 C 盘缓存、升级包和开发工具残留。",
        "关闭不必要启动项和常驻进程，复测卡顿时的 Top 进程。",
        "保持 Windows 视觉效果偏性能优先；插电使用时考虑高性能电源计划。",
    ]
    if any(f.category == "developer_load" for f in findings):
        plan.append("重点治理 Docker/WSL/JetBrains/Cursor/VS Code 的缓存和数据目录，必要时迁移到非系统盘或 NVMe。")
    return plan


def _llm_prompt(report: DoctorReport) -> str:
    compact = report.to_dict()
    return (
        "你是 Windows AI coding 工作站优化顾问。请基于以下本地扫描证据，"
        "用中文给出简洁的一揽子优化建议，必须区分已确认事实和需要查厂商规格确认的事项。"
        "不要编造主板插槽、电源功率或 M.2 支持情况。\n\n"
        + json.dumps(compact, ensure_ascii=False)
    )
