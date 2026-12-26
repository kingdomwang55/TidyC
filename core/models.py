"""核心数据模型定义。"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Optional

from .files import Candidate


@dataclass
class SystemInfo:
    os: str = ""
    cpu: str = ""
    cores: int = 0
    ram_total_gb: float = 0.0
    ram_free_gb: float = 0.0
    gpu: str = ""


@dataclass
class DiskInfo:
    drive: str = ""
    total_gb: float = 0.0
    free_gb: float = 0.0
    used_pct: float = 0.0


@dataclass
class DirEntry:
    name: str = ""
    path: str = ""
    size_mb: float = 0.0
    is_dir: bool = True
    children: list = field(default_factory=list)


@dataclass
class ProcessInfo:
    name: str = ""
    pid: int = 0
    mem_mb: float = 0.0
    cpu_time: float = 0.0


@dataclass
class ScanResult:
    system: SystemInfo = field(default_factory=SystemInfo)
    disks: list = field(default_factory=list)
    c_top_dirs: list = field(default_factory=list)
    appdata_local: list = field(default_factory=list)
    appdata_roaming: list = field(default_factory=list)
    windows_cache: list = field(default_factory=list)
    top_processes: list = field(default_factory=list)
    generated_at: str = ""
    scan_error: str = ""


# 风险等级：safe < low < medium < high
RISK_LEVELS = ("safe", "low", "medium", "high")
# 执行动作类型
ACTION_TYPES = ("delete_dir", "delete_contents", "shell_cmd", "migrate", "skip")


@dataclass
class CleanupAction:
    """一条清理/迁移建议。"""
    name: str
    path: str
    size_mb: float
    risk: str = "medium"           # safe/low/medium/high
    action: str = "delete_dir"     # delete_dir/delete_contents/shell_cmd/migrate/skip
    source: str = "rule"           # rule/llm
    suggestion: str = ""           # 给用户的说明
    cmd: Optional[str] = None      # shell_cmd 时的命令
    target_path: Optional[str] = None  # migrate 时的目标路径
    rule_id: Optional[str] = None  # 来源规则 id
    candidates: list[Candidate] | None = None

    def to_dict(self) -> dict:
        return asdict(self)
