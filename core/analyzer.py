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
from .files import old_files
from .paths import resource_path
from .policy import is_executable_action, normalize_risk
from .safety import assess_risk
from .utils import dir_size_mb, dir_size_and_activity, children_of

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
        self._blocked_subtrees: Set[str] = set()

    # ================================================================
    # 主入口
    # ================================================================

    def analyze(self, scan_result) -> List[CleanupAction]:
        """全部分析流程。"""
        self._covered.clear()
        self._blocked_subtrees.clear()
        actions: List[CleanupAction] = []

        # 1. 系统路径规则（Windows Temp、Prefetch 等）
        for rule in load_rules("safe_cleanup.yaml"):
            for act in self._match_path_rule(rule):
                actions.append(act)
                self._mark_covered(act)

        # 2. 应用签名检测器（JetBrains、npm、pip、浏览器等）
        for rule in load_rules("app_signatures.yaml"):
            for act in self._match_app_rule(rule):
                actions.append(act)
                self._mark_covered(act)

        # 3. 启发式模式匹配（_match_heuristics 内部已去重，直接加入）
        for act in self._match_heuristics(scan_result):
            actions.append(act)

        # 4. LLM 兜底
        if self.llm and getattr(self.llm, "enabled", True):
            actions.extend(self._llm_fallback(scan_result, actions))

        actions = self._dedupe_nested(actions)
        actions.sort(key=lambda a: a.size_mb, reverse=True)
        return actions

    @staticmethod
    def _dedupe_nested(actions: List[CleanupAction]) -> List[CleanupAction]:
        """丢弃可执行动作已覆盖的子目录 action，避免重复计算与重复执行。"""
        kept: List[CleanupAction] = []
        # False keeps the first action for this path but permits its children.
        kept_paths: dict[str, bool] = {}
        for action in sorted(actions, key=lambda a: len(os.path.normpath(a.path))):
            norm = os.path.normcase(os.path.normpath(action.path))
            if norm in kept_paths:
                continue
            # Only prefixes ending at a separator can block this action.
            end = norm.rfind(os.sep)
            while end >= 0 and not kept_paths.get(norm[:end]):
                end = norm.rfind(os.sep, 0, end)
            if end < 0:
                kept.append(action)
                kept_paths[norm] = is_executable_action(action)
        return kept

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
            candidates = None
            suggestion = rule.get("suggestion", "")
            if "min_age_days" in rule or rule.get("id") == "user_temp":
                # Never let a generic rule reselect fresh files below this directory.
                self._blocked_subtrees.add(os.path.normpath(m).lower())
                self._covered.add(os.path.normpath(m).lower())
                days = rule.get("min_age_days", 1)
                if type(days) is not int or days < 1 or rule.get("action") != "delete_contents":
                    continue
                try:
                    candidates, coverage = old_files(m, days)
                except OSError as exc:
                    actions.append(CleanupAction("无法检查临时目录", m, 0, action="skip",
                                                 suggestion=str(exc), rule_id=rule.get("id")))
                    continue
                size_mb = sum(f.size for f in candidates) / 1024**2
                suggestion = f"至少 {days} 天 · {len(candidates)} 个文件。{suggestion}"
                if coverage.errors or coverage.denied:
                    suggestion += f" 无法读取 {coverage.errors + coverage.denied} 项。"
                if not candidates:
                    if coverage.errors or coverage.denied:
                        actions.append(CleanupAction(rule["name"], m, 0, action="skip",
                                                     suggestion=suggestion, rule_id=rule.get("id")))
                    continue
            else:
                size_mb = dir_size_mb(m)
            if candidates is None and size_mb < 1:
                continue
            action_type = rule.get("action", "delete_dir")
            actions.append(CleanupAction(
                name=rule.get("name", rule.get("id", "")),
                path=m,
                size_mb=size_mb,
                risk=normalize_risk(action_type, assess_risk(m, rule.get("risk", "medium"))),
                action=action_type,
                source="rule",
                suggestion=suggestion, candidates=candidates,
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
                size_mb, is_recently_active = dir_size_and_activity(full, active_cutoff)
                if size_mb < 1:
                    continue
                # A recent write is enough to protect the version. Before recommending
                # removal, recheck directories and writes that raced the size pass.
                if not is_recently_active:
                    is_recently_active = self._latest_mtime(full) >= active_cutoff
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
                    risk=normalize_risk(action, assess_risk(full, risk)),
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

                action_type = "delete_contents"
                actions.append(CleanupAction(
                    name=f"{browser_name} ({profile_name}) 缓存",
                    path=cache_dir, size_mb=size_mb,
                    risk=normalize_risk(
                        action_type,
                        assess_risk(cache_dir, rule.get("risk", "low")),
                    ),
                    action=action_type, source="rule",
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
            # 只有可执行动作覆盖的顶层目录才跳过整个子树；
            # skip/high 等不会实际删除的项仍允许扫描其子目录
            if self._is_covered_path(level1.path) and self._is_blocked_subtree(level1.path):
                continue

            # 第一层子目录（如 Tencent/WXWork、Tencent/WeMail）
            for child1_name in children_of(level1.path):
                child1_path = os.path.join(level1.path, child1_name)
                if self._is_blocked_subtree(child1_path):
                    continue
                if not self._is_covered_path(child1_path):
                    # 直接匹配第一层；命中后不再下探
                    if self._try_match(child1_path, child1_name, f"{level1.name} → {child1_name}",
                                       compiled, actions):
                        continue

                if not os.path.isdir(child1_path):
                    continue
                # 第二层子目录（如 Tencent/WXWork/upgrade、Tencent/WeMail/cache）
                for child2_name in children_of(child1_path):
                    child2_path = os.path.join(child1_path, child2_name)
                    if self._is_covered_path(child2_path):
                        continue
                    self._try_match(child2_path, child2_name,
                                    f"{level1.name}/{child1_name} → {child2_name}",
                                    compiled, actions)
        return actions

    def _mark_covered(self, action: CleanupAction) -> None:
        """记录已覆盖路径；可执行动作覆盖的子树不再做启发式下探。"""
        norm = os.path.normpath(action.path).lower()
        self._covered.add(norm)
        if is_executable_action(action):
            self._blocked_subtrees.add(norm)

    def _is_covered_path(self, path: str) -> bool:
        return os.path.normpath(path).lower() in self._covered

    def _is_blocked_subtree(self, path: str) -> bool:
        return os.path.normpath(path).lower() in self._blocked_subtrees

    def _try_match(self, path: str, name: str, display_name: str,
                   compiled: list, actions: list) -> bool:
        """尝试匹配一个目录名；匹配到则加入 actions 并返回 True。"""
        if self._is_covered_path(path):
            return False
        for regex, pattern in compiled:
            if regex.match(name):
                size_mb = dir_size_mb(path)
                if size_mb < 1:
                    return False  # All patterns use the same size threshold.
                action_type = pattern.get("action", "delete_contents")
                action = CleanupAction(
                    name=display_name,
                    path=path, size_mb=size_mb,
                    risk=normalize_risk(
                        action_type,
                        assess_risk(path, pattern.get("risk", "medium")),
                    ),
                    action=action_type,
                    source="heuristic",
                    suggestion=pattern.get("suggestion", ""),
                    rule_id=pattern.get("id"),
                )
                actions.append(action)
                self._mark_covered(action)
                return True  # 一个目录只匹配第一个模式
        return False

    # ================================================================
    # LLM 兜底
    # ================================================================

    @staticmethod
    def _paths_overlap(a: str, b: str) -> bool:
        """Return True when two paths are equal or one contains the other."""
        na = os.path.normcase(os.path.normpath(a))
        nb = os.path.normcase(os.path.normpath(b))
        return na == nb or na.startswith(nb + os.sep) or nb.startswith(na + os.sep)

    @staticmethod
    def _normalize_llm_suggestion(suggestion) -> dict | None:
        """Validate LLM output; raw deletion can never be marked safe."""
        if not isinstance(suggestion, dict):
            return None
        action = suggestion.get("action")
        risk = suggestion.get("risk")
        if not isinstance(action, str) or action not in {"delete_dir", "delete_contents"}:
            return None
        if not isinstance(risk, str) or risk not in {"safe", "low", "medium", "high"}:
            return None
        if risk == "safe":
            risk = "low"
        text = suggestion.get("suggestion", "")
        if not isinstance(text, str):
            text = str(text)
        return {"action": action, "risk": risk, "suggestion": text}

    def _llm_fallback(self, scan_result, existing_actions: List[CleanupAction]) -> List[CleanupAction]:
        covered = [a.path for a in existing_actions] + list(self._blocked_subtrees)

        candidates = []
        for e in (scan_result.appdata_local + scan_result.appdata_roaming):
            if e.size_mb < 200:
                continue
            # 父目录/子目录已有规则覆盖时，不再让 LLM 对整个目录下结论
            if any(self._paths_overlap(e.path, path) for path in covered):
                continue
            candidates.append(e)

        if not candidates:
            return []

        actions = []
        for e in candidates:
            children = ", ".join(children_of(e.path)[:20])
            raw = self.llm.analyze_directory(e.path, e.size_mb, e.name, children=children)
            suggestion = self._normalize_llm_suggestion(raw)
            if not suggestion:
                continue
            action_type = suggestion["action"]
            actions.append(CleanupAction(
                name=e.name, path=e.path, size_mb=e.size_mb,
                risk=normalize_risk(
                    action_type,
                    assess_risk(e.path, suggestion["risk"]),
                ),
                action=action_type,
                source="llm",
                suggestion=suggestion["suggestion"],
                rule_id="llm_fallback",
            ))
        return actions
