"""分析模块：规则匹配 + 启发式模式匹配 + LLM 兜底，产出 CleanupAction 列表。

三层分析架构：
  1. 规则匹配：系统路径规则（safe_cleanup）+ 应用签名检测器（app_signatures）
  2. 启发式模式匹配（heuristic_patterns）：对扫描发现的大目录，按名称模式分类
      （cache/temp/log/upgrade 等），不依赖事先知道具体软件
  3. LLM 兜底：对仍未匹配的大目录调用 LLM 分析
"""
from __future__ import annotations

import glob
import os
import re
import time
from pathlib import Path
from typing import List, Optional, Set

import yaml

from .models import CleanupAction
from .paths import resource_path
from .safety import assess_risk
from .utils import dir_size_mb, children_of

_RULES_DIR = resource_path("rules")


def _expand(path: str, target_drive: str = "D:") -> str:
    path = path.replace("${TARGET_DRIVE}", target_drive)
    return os.path.expandvars(path)


def load_rules(filename: str) -> list:
    p = _RULES_DIR / filename
    if not p.exists():
        return []
    with open(p, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data.get("rules", data.get("candidates", []))


def load_heuristic_patterns() -> list:
    p = _RULES_DIR / "heuristic_patterns.yaml"
    if not p.exists():
        return []
    with open(p, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    return data.get("patterns", [])



class RuleAnalyzer:
    def __init__(self, llm_client=None, target_drive: str = "D:"):
        self.llm = llm_client
        self.target_drive = target_drive
        self._covered: Set[str] = set()

    # ================================================================
    # 主入口
    # ================================================================

    def analyze(self, scan_result) -> List[CleanupAction]:
        """全部分析流程。"""
        self._covered.clear()
        actions: List[CleanupAction] = []

        # 1. 系统路径规则（Windows Temp、Prefetch 等）
        for rule in load_rules("safe_cleanup.yaml"):
            for act in self._match_path_rule(rule):
                actions.append(act)
                self._covered.add(os.path.normpath(act.path).lower())

        # 2. 应用签名检测器（JetBrains、npm、pip、浏览器等）
        for rule in load_rules("app_signatures.yaml"):
            for act in self._match_app_rule(rule):
                actions.append(act)
                self._covered.add(os.path.normpath(act.path).lower())

        # 3. 启发式模式匹配（_match_heuristics 内部已去重，直接加入）
        for act in self._match_heuristics(scan_result):
            actions.append(act)

        # 4. LLM 兜底
        if self.llm:
            actions.extend(self._llm_fallback(scan_result, actions))

        actions.sort(key=lambda a: a.size_mb, reverse=True)
        return actions

    # ================================================================
    # 规则匹配
    # ================================================================

    def _match_path_rule(self, rule: dict) -> List[CleanupAction]:
        path = rule.get("path")
        if not path:
            return []
        expanded = _expand(path, self.target_drive)

        if "*" in expanded or "?" in expanded:
            matches = glob.glob(expanded)
        else:
            matches = [expanded] if os.path.exists(expanded) else []

        if not matches:
            return []

        actions = []
        for m in matches:
            size_mb = dir_size_mb(m)
            if size_mb < 1:
                continue
            actions.append(CleanupAction(
                name=rule.get("name", rule.get("id", "")),
                path=m,
                size_mb=size_mb,
                risk=assess_risk(m, rule.get("risk", "medium")),
                action=rule.get("action", "delete_dir"),
                source="rule",
                suggestion=rule.get("suggestion", ""),
                cmd=rule.get("cmd"),
                rule_id=rule.get("id"),
            ))
        return actions

    def _match_app_rule(self, rule: dict) -> List[CleanupAction]:
        detector = rule.get("detector", "path_exists")
        if detector == "jetbrains_old_versions":
            return self._detect_jetbrains_old(rule)
        if detector == "browser_caches":
            return self._detect_browser_caches(rule)
        return self._match_path_rule(rule)

    # ================================================================
    # 检测器
    # ================================================================

    def _detect_jetbrains_old(self, rule: dict) -> List[CleanupAction]:
        """JetBrains 旧版本候选：保留最高版本，最近活跃目录只提示不删除。"""
        base = _expand(rule.get("scan_path", ""), self.target_drive)
        if not os.path.isdir(base):
            return []

        keep = rule.get("keep_latest", 1)
        active_grace_days = int(rule.get("active_grace_days", 30))
        active_cutoff = time.time() - active_grace_days * 24 * 60 * 60
        groups: dict[str, list] = {}
        version_re = re.compile(r"^(\D+?)(\d{4}\.\d+)$")

        for name in os.listdir(base):
            full = os.path.join(base, name)
            if not os.path.isdir(full):
                continue
            m = version_re.match(name)
            if not m:
                continue
            groups.setdefault(m.group(1), []).append((m.group(2), name, full))

        actions = []
        for product, versions in groups.items():
            versions.sort(key=lambda x: x[0], reverse=True)
            for ver, name, full in versions[keep:]:
                size_mb = dir_size_mb(full)
                if size_mb < 1:
                    continue
                latest_mtime = self._latest_mtime(full)
                is_recently_active = latest_mtime >= active_cutoff
                if is_recently_active:
                    risk = "medium"
                    action = "skip"
                    suggestion = (
                        f"版本号低于同产品最高版本，但目录最近 {active_grace_days} 天内有写入，"
                        "可能仍在使用；请确认当前 IDE 版本后再手动处理"
                    )
                    label = "可能仍在使用"
                else:
                    risk = rule.get("risk", "low")
                    action = rule.get("action", "delete_dir")
                    suggestion = rule.get("suggestion", "长期未活跃的旧版本缓存")
                    label = "旧版本候选"
                actions.append(CleanupAction(
                    name=f"{product} {ver} ({label})",
                    path=full, size_mb=size_mb,
                    risk=assess_risk(full, risk),
                    action=action, source="rule",
                    suggestion=suggestion,
                    rule_id=rule.get("id"),
                ))
        return actions

    @staticmethod
    def _latest_mtime(path: str) -> float:
        """Return latest mtime under path; inaccessible children are ignored."""
        try:
            latest = os.path.getmtime(path)
        except OSError:
            return 0.0
        for root, dirs, files in os.walk(path):
            for name in dirs + files:
                child = os.path.join(root, name)
                try:
                    latest = max(latest, os.path.getmtime(child))
                except OSError:
                    continue
        return latest

    def _detect_browser_caches(self, rule: dict) -> List[CleanupAction]:
        """浏览器缓存：扫描已知浏览器 profile 目录，找到各 profile 的 Cache。"""
        # 已知浏览器 profile 基目录
        browser_bases = [
            (os.path.expandvars("%LOCALAPPDATA%/Google/Chrome/User Data"), "Chrome"),
            (os.path.expandvars("%LOCALAPPDATA%/Microsoft/Edge/User Data"), "Edge"),
            (os.path.expandvars("%LOCALAPPDATA%/BraveSoftware/Brave-Browser/User Data"), "Brave"),
            (os.path.expandvars("%APPDATA%/Mozilla/Firefox/Profiles"), "Firefox"),
        ]

        actions = []
        for base, browser_name in browser_bases:
            if not os.path.isdir(base):
                continue

            for profile_name in os.listdir(base):
                # Firefox profiles 有不同结构（*.default-release）
                if browser_name == "Firefox":
                    cache_dir = os.path.join(base, profile_name, "cache2")
                else:
                    cache_dir = os.path.join(base, profile_name, "Cache")

                if not os.path.isdir(cache_dir):
                    continue

                size_mb = dir_size_mb(cache_dir)
                if size_mb < 5:
                    continue

                actions.append(CleanupAction(
                    name=f"{browser_name} ({profile_name}) 缓存",
                    path=cache_dir, size_mb=size_mb,
                    risk=assess_risk(cache_dir, rule.get("risk", "safe")),
                    action="delete_contents", source="rule",
                    suggestion=rule.get("suggestion", "浏览器缓存"),
                    rule_id=rule.get("id"),
                ))
        return actions

    # ================================================================
    # 启发式模式匹配（核心通用层）
    # ================================================================

    def _match_heuristics(self, scan_result) -> List[CleanupAction]:
        """对扫描到的所有大目录的子目录进行名称模式匹配（下探两层）。

        不依赖事先知道具体软件——任何 app 下名为 cache/temp/log/upgrade 的
        子目录（包括二级子目录如 Tencent/WXWork/upgrade）都会被自动识别。
        """
        patterns = load_heuristic_patterns()
        if not patterns:
            return []

        # 编译正则
        compiled = []
        for p in patterns:
            try:
                compiled.append((re.compile(p["name_regex"], re.IGNORECASE), p))
            except re.error:
                continue

        actions = []

        # 遍历所有 AppData 大目录，下探两层
        all_dirs = list(scan_result.appdata_local) + list(scan_result.appdata_roaming)

        for level1 in all_dirs:
            if not os.path.isdir(level1.path):
                continue
            # 跳过已被规则覆盖的顶层目录，避免重复扫描
            if os.path.normpath(level1.path).lower() in self._covered:
                continue

            # 第一层子目录（如 Tencent/WXWork、Tencent/WeMail）
            for child1_name in children_of(level1.path):
                child1_path = os.path.join(level1.path, child1_name)
                # 直接匹配第一层
                self._try_match(child1_path, child1_name, f"{level1.name} → {child1_name}",
                                compiled, actions)

                if not os.path.isdir(child1_path):
                    continue
                # 第二层子目录（如 Tencent/WXWork/upgrade、Tencent/WeMail/cache）
                for child2_name in children_of(child1_path):
                    child2_path = os.path.join(child1_path, child2_name)
                    self._try_match(child2_path, child2_name,
                                    f"{level1.name}/{child1_name} → {child2_name}",
                                    compiled, actions)
        return actions

    def _try_match(self, path: str, name: str, display_name: str,
                   compiled: list, actions: list) -> None:
        """尝试匹配一个目录名，匹配则加入 actions。"""
        if os.path.normpath(path).lower() in self._covered:
            return
        for regex, pattern in compiled:
            if regex.match(name):
                size_mb = dir_size_mb(path)
                if size_mb < 1:
                    continue   # 跳过此模式，尝试下一个
                actions.append(CleanupAction(
                    name=display_name,
                    path=path, size_mb=size_mb,
                    risk=assess_risk(path, pattern.get("risk", "medium")),
                    action=pattern.get("action", "delete_contents"),
                    source="heuristic",
                    suggestion=pattern.get("suggestion", ""),
                    rule_id=pattern.get("id"),
                ))
                self._covered.add(os.path.normpath(path).lower())
                return  # 一个目录只匹配第一个模式

    # ================================================================
    # LLM 兜底
    # ================================================================

    def _llm_fallback(self, scan_result, existing_actions: List[CleanupAction]) -> List[CleanupAction]:
        covered = {os.path.normpath(a.path).lower() for a in existing_actions}

        candidates = []
        for e in (scan_result.appdata_local + scan_result.appdata_roaming):
            if e.size_mb < 200:
                continue
            if os.path.normpath(e.path).lower() in covered:
                continue
            candidates.append(e)

        if not candidates:
            return []

        actions = []
        for e in candidates:
            suggestion = self.llm.analyze_directory(e.path, e.size_mb, e.name)
            if not suggestion or suggestion.get("risk") == "skip":
                continue
            actions.append(CleanupAction(
                name=e.name, path=e.path, size_mb=e.size_mb,
                risk=assess_risk(e.path, suggestion.get("risk", "medium")),
                action=suggestion.get("action", "delete_dir"),
                source="llm",
                suggestion=suggestion.get("suggestion", ""),
                rule_id="llm_fallback",
            ))
        return actions
