"""规则匹配单元测试。"""
import io
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.analyzer import (
    load_rules, load_heuristic_patterns, _expand,
    RuleAnalyzer,
)
from core.utils import dir_size_mb, children_of
from core.safety import is_whitelisted, assess_risk
from core.models import RISK_LEVELS, ACTION_TYPES, CleanupAction


def test_rules_load():
    """规则文件能正确加载。"""
    safe = load_rules("safe_cleanup.yaml")
    sigs = load_rules("app_signatures.yaml")
    migrations = load_rules("migration_candidates.yaml")
    heur = load_heuristic_patterns()
    assert len(safe) > 0, "safe_cleanup 规则为空"
    assert len(sigs) > 0, "app_signatures 规则为空"
    assert len(migrations) > 0, "migration_candidates 为空"
    assert len(heur) > 0, "heuristic_patterns 为空"

    for ruleset in (safe, sigs):
        for r in ruleset:
            assert "id" in r, f"规则缺 id: {r}"
            assert "action" in r, f"规则缺 action: {r.get('id')}"
            assert r["action"] in ACTION_TYPES, f"未知 action: {r['action']}"

    for p in heur:
        assert "name_regex" in p, f"启发式规则缺 name_regex: {p.get('id')}"
        assert "risk" in p, f"启发式规则缺 risk: {p.get('id')}"


def test_validate_rule_files():
    """内置规则和 contrib 规则应通过 schema 校验。"""
    from core.rule_validator import validate_rule_files

    rules_dir = Path(__file__).resolve().parent.parent / "rules"
    errors = validate_rule_files(rules_dir)
    assert errors == [], "\n".join(errors)


def test_path_expand():
    from unittest.mock import patch
    with patch.dict(os.environ, LOCALAPPDATA=r"C:\Users\Test\Local"):
        expanded = _expand("${LOCALAPPDATA}/Temp", "D:")
    assert "%" not in expanded
    assert "$" not in expanded
    expanded2 = _expand("${TARGET_DRIVE}/Data", "E:")
    assert expanded2.startswith("E:")


def test_whitelist():
    assert is_whitelisted("C:\\Windows\\System32")
    assert is_whitelisted("C:\\Program Files\\App")
    assert is_whitelisted("C:\\ProgramData\\App")
    assert not is_whitelisted("C:\\Users\\xxx\\AppData")
    assert not is_whitelisted("D:\\Data")


def test_whitelist_batch_keeps_boundaries_and_rechecks_each_path():
    import ntpath
    from unittest.mock import patch
    from core import safety

    for root in safety.WHITELIST_PREFIXES:
        assert is_whitelisted(root.swapcase().replace("\\", "/"))
        assert is_whitelisted(root + r"\Cache\..\缓存")
        assert not is_whitelisted(root + r".old\Cache")
        assert not is_whitelisted(root + r"\..\Other")

    paths = [f"D:/Test/{n}/Cache" for n in range(25)]
    with patch.object(safety, "WHITELIST_PREFIXES", ("D:/Test/1", "D:/Test/2")), \
            patch.object(ntpath, "normpath", wraps=ntpath.normpath) as normalize:
        assert [p for p in paths if is_whitelisted(p)] == paths[1:3]
        assert normalize.call_count <= len(paths) + 2
    assert not is_whitelisted(paths[1])
    assert is_whitelisted(r"C:\Windows\System32")


def test_risk_assessment():
    assert assess_risk("C:\\Users\\xxx\\AppData\\Local\\Temp", "safe") == "safe"
    assert assess_risk("C:\\Windows\\System32\\config", "safe") == "high"


def test_children_of():
    """children_of 列出直接子目录。"""
    with tempfile.TemporaryDirectory() as tmp:
        os.makedirs(os.path.join(tmp, "cache"))
        os.makedirs(os.path.join(tmp, "logs"))
        open(os.path.join(tmp, "file.txt"), "w").close()
        children = children_of(tmp)
        assert "cache" in children
        assert "logs" in children
        assert "file.txt" not in children  # 文件不算


def test_heuristic_pattern_matching():
    """启发式模式能识别通用 cache/temp/upgrade 子目录（不区分大小写）。"""
    import shutil as sh

    tmp = tempfile.mkdtemp()
    try:
        # 模拟任意 app 的数据目录结构，测试多种命名变体
        app_dir = os.path.join(tmp, "SomeApp")
        os.makedirs(os.path.join(app_dir, "Cache"))
        os.makedirs(os.path.join(app_dir, "logs"))
        os.makedirs(os.path.join(app_dir, "Update"))       # 大写
        os.makedirs(os.path.join(app_dir, "cefCache"))     # 复合词
        os.makedirs(os.path.join(app_dir, "data"))         # 不应匹配
        os.makedirs(os.path.join(app_dir, "backup"))
        os.makedirs(os.path.join(app_dir, "CoreLogs"))     # 复合词
        os.makedirs(os.path.join(app_dir, "GPUCache"))     # 复合词
        os.makedirs(os.path.join(app_dir, "STemp"))         # 临时文件
        os.makedirs(os.path.join(app_dir, "crash_dumps"))   # 崩溃

        for sub in os.listdir(app_dir):
            with open(os.path.join(app_dir, sub, "dummy.bin"), "wb") as f:
                f.write(b"x" * 1024 * 1024)

        analyzer = RuleAnalyzer(llm_client=None)
        from core.models import DirEntry, ScanResult
        entry = DirEntry(name="SomeApp", path=app_dir, size_mb=10.0, is_dir=True)
        scan = ScanResult()
        scan.appdata_local = [entry]

        actions = analyzer._match_heuristics(scan)

        paths = {os.path.basename(a.path) for a in actions}
        # 应该匹配的
        for expected in ("Cache", "logs", "Update", "cefCache",
                         "backup", "CoreLogs", "GPUCache", "STemp", "crash_dumps"):
            assert expected in paths, f"未识别 {expected}: {paths}"
        # 不应匹配的
        assert "data" not in paths, f"错误识别了 data: {paths}"

        for a in actions:
            assert a.source == "heuristic", f"source 应为 heuristic: {a.source}"
        backup_actions = [a for a in actions if a.rule_id == "backup_dir"]
        assert backup_actions, "应识别 backup_dir"
        assert all(a.risk == "medium" for a in backup_actions), "备份目录必须逐项确认"
    finally:
        sh.rmtree(tmp, ignore_errors=True)


def test_heuristic_does_not_nest_actions_inside_matched_parent():
    """父目录命中启发式后，不再为其子目录生成嵌套 action。"""
    import shutil as sh

    tmp = tempfile.mkdtemp()
    try:
        app_dir = os.path.join(tmp, "SomeApp")
        nested = os.path.join(app_dir, "cache", "logs")
        os.makedirs(nested)
        for path in (os.path.join(app_dir, "cache"), nested):
            with open(os.path.join(path, "dummy.bin"), "wb") as f:
                f.write(b"x" * (1024 * 1024))

        analyzer = RuleAnalyzer(llm_client=None)
        from core.models import DirEntry, ScanResult
        scan = ScanResult()
        scan.appdata_local = [DirEntry(name="SomeApp", path=app_dir, size_mb=2.0, is_dir=True)]

        actions = analyzer._match_heuristics(scan)

        assert [os.path.relpath(a.path, app_dir) for a in actions] == ["cache"]
    finally:
        sh.rmtree(tmp, ignore_errors=True)


def test_dedupe_nested_actions_keeps_ancestor():
    """嵌套 action 去重时保留父目录项，丢弃其子目录项。"""
    parent = "C:/Users/x/AppData/Local/SomeApp"
    child = os.path.join(parent, "cache")
    sibling = "C:/Users/x/AppData/Local/OtherApp/cache"
    actions = [
        CleanupAction("parent", parent, 20, risk="low", action="delete_contents"),
        CleanupAction("child", child, 10, risk="low", action="delete_contents"),
        CleanupAction("sibling", sibling, 5, risk="low", action="delete_contents"),
    ]

    deduped = RuleAnalyzer._dedupe_nested(actions)

    assert [a.name for a in deduped] == ["parent", "sibling"]


def test_migrator_verify_detects_size_mismatch():
    """迁移校验必须发现同路径文件大小不一致。"""
    from core.migrator import Migrator
    from core.safety import logger

    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "src")
        dst = os.path.join(tmp, "dst")
        os.makedirs(src)
        os.makedirs(dst)
        with open(os.path.join(src, "a.txt"), "wb") as f:
            f.write(b"abc")
        with open(os.path.join(dst, "a.txt"), "wb") as f:
            f.write(b"abc")

        migrator = Migrator()
        assert migrator._verify(src, dst)

        with open(os.path.join(dst, "a.txt"), "wb") as f:
            f.write(b"abcd")
        old_disabled = logger.disabled
        logger.disabled = True
        try:
            assert not migrator._verify(src, dst)
        finally:
            logger.disabled = old_disabled


def test_migrator_candidates_expand_globs():
    """迁移候选 source 支持 glob，WSL 这类规则才能被列出。"""
    import core.migrator as migrator_module
    from core.migrator import Migrator

    with tempfile.TemporaryDirectory() as tmp:
        one = os.path.join(tmp, "UbuntuLinux", "LocalState")
        two = os.path.join(tmp, "DebianLinux", "LocalState")
        os.makedirs(one)
        os.makedirs(two)
        for path in (one, two):
            with open(os.path.join(path, "disk.vhdx"), "wb") as f:
                f.write(b"x" * 1024 * 1024)

        old_load_rules = migrator_module.load_rules
        try:
            migrator_module.load_rules = lambda _filename: [{
                "id": "wsl_test",
                "name": "WSL test",
                "source": os.path.join(tmp, "*Linux", "LocalState"),
                "risk": "medium",
            }]
            candidates = Migrator().list_candidates()
        finally:
            migrator_module.load_rules = old_load_rules

        existing = [c for c in candidates if c["exists"]]
        assert len(existing) == 2
        assert {os.path.basename(os.path.dirname(c["source"])) for c in existing} == {
            "UbuntuLinux", "DebianLinux",
        }


def test_send_to_trash_refuses_without_dependency():
    """缺少 send2trash 时必须拒绝删除，不能永久删除。"""
    import builtins
    from core.safety import send_to_trash, logger

    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "keep.txt")
        with open(path, "w", encoding="utf-8") as f:
            f.write("do not delete")

        real_import = builtins.__import__

        def fake_import(name, *args, **kwargs):
            if name == "send2trash":
                raise ImportError("simulated missing dependency")
            return real_import(name, *args, **kwargs)

        old_disabled = logger.disabled
        logger.disabled = True
        builtins.__import__ = fake_import
        try:
            assert not send_to_trash(path)
            assert os.path.exists(path)
        finally:
            builtins.__import__ = real_import
            logger.disabled = old_disabled


def test_plan_serialization():
    """分析计划可序列化为稳定 JSON。"""
    from core.models import ScanResult
    from core.plan import build_plan, plan_to_json

    action = CleanupAction(
        name="cache",
        path="C:\\Users\\x\\AppData\\Local\\Foo\\cache",
        size_mb=12.3,
        risk="safe",
        action="delete_contents",
        source="heuristic",
    )
    plan = build_plan(ScanResult(), [action])
    text = plan_to_json(plan)
    assert '"schema_version": 1' in text
    assert plan["summary"]["action_count"] == 1
    assert plan["summary"]["risk_counts"]["safe"] == 1
    assert plan["actions"][0]["path"].endswith("cache")


def test_doctor_flags_memory_and_nvme_bottlenecks():
    """工作站体检应识别 AI coding 常见瓶颈并给出升级优先级。"""
    from core.doctor import analyze_doctor, report_to_json

    raw = {
        "generated_at": "2026-07-08T00:00:00+08:00",
        "machine": {"manufacturer": "Test", "model": "Box", "baseboard": "Test Board"},
        "cpu": {"name": "Test CPU", "cores": 4, "logical_processors": 8},
        "memory": {
            "total_gb": 16,
            "free_gb": 2,
            "slots_total": 2,
            "slots_used": 1,
            "max_gb": 64,
            "modules": [],
        },
        "logical_disks": [{"drive": "C:", "total_gb": 256, "free_gb": 20, "used_pct": 92}],
        "disks": [{"model": "SATA SSD", "is_ssd": True, "is_nvme": False}],
        "gpus": [{"name": "Integrated GPU"}],
        "page_files": [{"peak_usage_mb": 5000}],
        "power": {"active_plan": "Balanced", "visual_effects": "best_performance"},
        "top_processes": [{"name": "Code", "mem_mb": 1500}],
        "dev_signals": [{"name": "Docker Desktop data", "exists": True}],
    }

    report = analyze_doctor(raw)
    titles = {finding.title for finding in report.findings}
    assert "内存可能是主要瓶颈" in titles
    assert "系统盘空间已经影响开发体验" in titles
    assert "未确认使用 NVMe SSD" in titles
    assert any("32 GB" in item for item in report.upgrade_plan)
    assert any("M.2 PCIe NVMe" in item for item in report.upgrade_plan)
    assert any("C 盘空间" in item for item in report.priority_plan)
    assert any("32 GB" in item for item in report.budget_plan)
    assert any("厂商" in item and "M.2" in item for item in report.verification_needed)
    assert any("显卡" in item for item in report.not_recommended)
    parsed = json.loads(report_to_json(report))
    assert parsed["score"] < 65
    assert "priority_plan" in parsed
    assert "verification_needed" in parsed


def test_tui_state_selection_rules():
    """TUI 状态层只能选择可执行项；safe 也必须由用户显式选择。"""
    from tui.state import TuiState

    actions = [
        CleanupAction("safe command", "C:\\a", 10, risk="safe", action="shell_cmd", cmd="echo ok"),
        CleanupAction("medium data", "C:\\b", 20, risk="medium", action="delete_dir"),
        CleanupAction("high system", "C:\\c", 30, risk="high", action="delete_dir"),
        CleanupAction("skip extensions", "C:\\d", 40, risk="medium", action="skip"),
        CleanupAction("migrate data", "C:\\e", 50, risk="low", action="migrate"),
        CleanupAction("cmdless shell", "C:\\f", 60, risk="low", action="shell_cmd"),
    ]
    state = TuiState(actions=actions)
    assert state.selected == set()
    state.auto_select_safe()
    assert state.selected == {0}
    assert state.select(1)
    assert not state.select(1)
    assert not state.select(2)
    assert not state.select(4)
    assert not state.select(5)
    assert state.selected == {0, 1}
    assert state.deselect(1)
    assert state.toggle(1)
    assert not state.toggle(2)
    assert not state.toggle(3)
    assert state.selected == {0, 1}
    selected = state.selected_actions()
    assert [a.name for a in selected] == ["safe command", "medium data"]
    assert state.summary()["selected_mb"] == 30
    assert state.deselect(1)
    assert state.selected == {0}
    assert not state.deselect(1)
    assert state.summary()["selected_mb"] == 10
    assert state.clear_selection()
    assert state.selected == set()
    assert state.summary()["selected_mb"] == 0
    assert not state.clear_selection()

    state = TuiState(actions=actions)
    assert state.select(0)
    assert state.select(1)
    removed = state.remove_indices({0})
    assert removed == 1
    assert [a.name for a in state.actions] == [
        "medium data", "high system", "skip extensions", "migrate data", "cmdless shell",
    ]
    assert state.selected == {0}
    assert state.summary()["selected_mb"] == 20

    assert state.remove_indices({99}) == 0


def test_audit_log_writes_jsonl():
    """执行审计日志应写入 JSONL，方便后续恢复/排查。"""
    from core.audit import AuditLog, read_latest_event

    with tempfile.TemporaryDirectory() as tmp:
        audit_path = os.path.join(tmp, "audit.jsonl")
        audit = AuditLog(audit_path, "clean")
        audit.event("action_success", path="C:\\tmp\\cache")

        latest = read_latest_event(audit_path, "action_success")
        assert latest is not None
        assert latest["operation"] == "clean"
        assert latest["event"] == "action_success"
        assert latest["path"].endswith("cache")


def test_clean_command_writes_plan_and_audit():
    """clean 即使 dry-run，也要在执行前写计划、执行后写审计。"""
    from click.testing import CliRunner
    import main

    class FakeAnalyzer:
        def analyze(self, _result):
            return [
                CleanupAction(
                    name="safe command",
                    path="C:\\Users\\x\\cache",
                    size_mb=1,
                    risk="safe",
                    action="shell_cmd",
                    source="rule",
                    cmd="echo clean",
                ),
                CleanupAction(
                    name="low cache",
                    path="C:\\Users\\x\\low-cache",
                    size_mb=2,
                    risk="low",
                    action="delete_contents",
                    source="rule",
                ),
            ]

    runner = CliRunner()
    with runner.isolated_filesystem():
        old_scan_system = main.scan_system
        old_make_analyzer = main._make_analyzer
        old_get_c_drive_free_mb = main.get_c_drive_free_mb
        try:
            from core.models import ScanResult
            main.scan_system = lambda min_size_mb=50: ScanResult()
            main._make_analyzer = lambda config, quiet=False: FakeAnalyzer()
            main.get_c_drive_free_mb = lambda: 100.0

            result = runner.invoke(main.cli, [
                "clean", "-y",
                "--plan-file", "plan.json",
                "--audit-file", "audit.jsonl",
            ])
            assert result.exit_code == 0, result.output
            assert os.path.exists("plan.json")
            assert os.path.exists("audit.jsonl")
            plan = json.load(open("plan.json", encoding="utf-8"))
            assert plan["summary"]["action_count"] == 1
            audit_text = open("audit.jsonl", encoding="utf-8").read()
            assert "plan_written" in audit_text
            assert "execution_summary" in audit_text

            result = runner.invoke(main.cli, [
                "clean", "-y",
                "--plan-file", "plan-auto.json",
                "--audit-file", "audit-auto.jsonl",
            ])
            assert result.exit_code == 0, result.output
            auto_plan = json.load(open("plan-auto.json", encoding="utf-8"))
            assert auto_plan["summary"]["action_count"] == 1
            assert auto_plan["actions"][0]["risk"] == "safe"
        finally:
            main.scan_system = old_scan_system
            main._make_analyzer = old_make_analyzer
            main.get_c_drive_free_mb = old_get_c_drive_free_mb


def test_run_yes_only_executes_safe_actions():
    """run -y 应和 clean -y 一样只选择 safe 且非 skip 的项。"""
    from click.testing import CliRunner
    import main
    from core.models import ScanResult

    actions = [
        CleanupAction("safe command", r"C:\Users\x\a", 1, risk="safe",
                      action="shell_cmd", cmd="echo clean"),
        CleanupAction("safe skip", r"C:\Users\x\b", 2, risk="safe", action="skip"),
        CleanupAction("safe migrate", r"C:\Users\x\f", 6, risk="safe", action="migrate"),
        CleanupAction("safe cmdless", r"C:\Users\x\g", 7, risk="safe", action="shell_cmd"),
        CleanupAction("safe raw delete", r"C:\Users\x\h", 8, risk="safe", action="delete_dir"),
        CleanupAction("low cache", r"C:\Users\x\c", 3, risk="low", action="delete_contents"),
        CleanupAction("medium backup", r"C:\Users\x\d", 4, risk="medium", action="delete_dir"),
        CleanupAction("high system", r"C:\Users\x\e", 5, risk="high", action="delete_dir"),
    ]

    class FakeAnalyzer:
        def analyze(self, _result):
            return actions

    executed = []

    class FakeCleaner:
        def __init__(self, dry_run=False, audit=None):
            pass

        def execute(self, selected):
            executed.extend(a.name for a in selected)
            return {
                "success": len(selected), "failed": 0, "skipped": 0,
                "freed_mb": 0.0, "completed_paths": [],
            }

    runner = CliRunner()
    old_scan_system = main.scan_system
    old_make_analyzer = main._make_analyzer
    old_cleaner = main.Cleaner
    old_get_c_drive_free_mb = main.get_c_drive_free_mb
    old_print_scan_report = main.print_scan_report
    old_print_actions_report = main.print_actions_report
    try:
        with runner.isolated_filesystem():
            main.scan_system = lambda **kwargs: ScanResult()
            main._make_analyzer = lambda config, quiet=False: FakeAnalyzer()
            main.Cleaner = FakeCleaner
            main.get_c_drive_free_mb = lambda: 100.0
            main.print_scan_report = lambda *args, **kwargs: None
            main.print_actions_report = lambda *args, **kwargs: None

            result = runner.invoke(main.cli, [
                "run", "-y", "--execute",
                "--plan-file", "plan.json",
                "--audit-file", "audit.jsonl",
            ])

            assert result.exit_code == 0, result.output
            assert executed == ["safe command"], f"run -y selected: {executed}"
    finally:
        main.scan_system = old_scan_system
        main._make_analyzer = old_make_analyzer
        main.Cleaner = old_cleaner
        main.get_c_drive_free_mb = old_get_c_drive_free_mb
        main.print_scan_report = old_print_scan_report
        main.print_actions_report = old_print_actions_report


def test_llm_fallback_skips_ancestor_of_covered_action():
    """已有子目录 action 时，不能把其父目录再交给 LLM 兜底。"""
    import shutil as sh
    from core.models import DirEntry, ScanResult

    tmp = tempfile.mkdtemp()
    try:
        tencent = os.path.join(tmp, "Tencent")
        update = os.path.join(tencent, "xwechat", "update")
        os.makedirs(update)

        class FakeLLM:
            enabled = True

            def __init__(self):
                self.asked = []

            def analyze_directory(self, path, size_mb, name, children=""):
                self.asked.append(path)
                return {"risk": "low", "action": "delete_dir", "suggestion": "cache"}

        llm = FakeLLM()
        scan = ScanResult()
        scan.appdata_roaming = [
            DirEntry(name="Tencent", path=tencent, size_mb=500.0, is_dir=True),
        ]
        existing = [
            CleanupAction("wechat update", update, 10, risk="low", action="delete_dir"),
        ]

        actions = RuleAnalyzer(llm_client=llm)._llm_fallback(scan, existing)

        assert llm.asked == []
        assert actions == []
    finally:
        sh.rmtree(tmp, ignore_errors=True)


def test_llm_fallback_clamps_safe_delete_to_low():
    """LLM 返回 safe + delete_dir 时必须降级，避免交互确认默认 Yes。"""
    import shutil as sh
    from core.models import DirEntry, ScanResult

    tmp = tempfile.mkdtemp()
    try:
        app = os.path.join(tmp, "SomeApp")
        os.makedirs(app)

        class FakeLLM:
            enabled = True

            def analyze_directory(self, path, size_mb, name, children=""):
                return {"risk": "safe", "action": "delete_dir", "suggestion": "缓存目录"}

        scan = ScanResult()
        scan.appdata_local = [
            DirEntry(name="SomeApp", path=app, size_mb=500.0, is_dir=True),
        ]

        actions = RuleAnalyzer(llm_client=FakeLLM())._llm_fallback(scan, [])

        assert len(actions) == 1
        assert actions[0].action == "delete_dir"
        assert actions[0].risk == "low"
    finally:
        sh.rmtree(tmp, ignore_errors=True)


def test_llm_fallback_rejects_invalid_suggestions():
    """LLM 返回非法 risk/action 或非 dict 时不能生成清理建议。"""
    import shutil as sh
    from core.models import DirEntry, ScanResult

    tmp = tempfile.mkdtemp()
    try:
        app = os.path.join(tmp, "SomeApp")
        os.makedirs(app)
        bad_suggestions = [
            {"risk": "low", "action": "shell_cmd", "suggestion": "bad action"},
            {"risk": "bogus", "action": "delete_dir", "suggestion": "bad risk"},
            {"risk": "low", "suggestion": "missing action"},
            {"risk": "skip", "action": "skip", "suggestion": "skip"},
            {"risk": "low", "action": ["delete_dir"], "suggestion": "unhashable action"},
            {"risk": {"level": "low"}, "action": "delete_dir", "suggestion": "unhashable risk"},
            "not a dict",
        ]

        for suggestion in bad_suggestions:
            class FakeLLM:
                enabled = True

                def analyze_directory(self, path, size_mb, name, children="", _s=suggestion):
                    return _s

            scan = ScanResult()
            scan.appdata_local = [
                DirEntry(name="SomeApp", path=app, size_mb=500.0, is_dir=True),
            ]

            actions = RuleAnalyzer(llm_client=FakeLLM())._llm_fallback(scan, [])
            assert actions == [], f"invalid suggestion accepted: {suggestion!r}"
    finally:
        sh.rmtree(tmp, ignore_errors=True)


def test_llm_fallback_passes_children_summary():
    """LLM 兜底应传入子目录摘要，而不是只给名称和大小。"""
    import shutil as sh
    from core.models import DirEntry, ScanResult

    tmp = tempfile.mkdtemp()
    try:
        app = os.path.join(tmp, "SomeApp")
        os.makedirs(os.path.join(app, "cache"))
        os.makedirs(os.path.join(app, "logs"))
        os.makedirs(os.path.join(app, "data"))

        class FakeLLM:
            enabled = True

            def __init__(self):
                self.children = ""

            def analyze_directory(self, path, size_mb, name, children=""):
                self.children = children
                return {"risk": "low", "action": "delete_contents", "suggestion": "缓存"}

        llm = FakeLLM()
        scan = ScanResult()
        scan.appdata_local = [
            DirEntry(name="SomeApp", path=app, size_mb=500.0, is_dir=True),
        ]

        actions = RuleAnalyzer(llm_client=llm)._llm_fallback(scan, [])

        assert len(actions) == 1
        for child in ("cache", "logs", "data"):
            assert child in llm.children
    finally:
        sh.rmtree(tmp, ignore_errors=True)


def test_cleaner_reports_completed_paths_for_tui_refresh():
    """路径已不存在时记为 skipped，但仍在 completed_paths 中供 TUI 刷新列表。"""
    from core.cleaner import Cleaner

    with tempfile.TemporaryDirectory() as tmp:
        action = CleanupAction(
            name="missing cache",
            path=os.path.join(tmp, "missing-cache"),
            size_mb=1,
            risk="safe",
            action="delete_dir",
            source="rule",
        )

        stats = Cleaner(dry_run=False).execute([action])
        assert stats["success"] == 0
        assert stats["skipped"] == 1
        assert stats["failed"] == 0
        assert stats["freed_mb"] == 0.0
        assert stats["completed_paths"] == [action.path]


def test_cleaner_counts_skip_as_skipped_without_freed_space():
    """skip 动作不能计入成功数，也不能虚报释放空间。"""
    from core.cleaner import Cleaner

    action = CleanupAction(
        name="skip extensions",
        path=r"C:\fake\extensions",
        size_mb=40,
        risk="medium",
        action="skip",
        source="rule",
    )

    stats = Cleaner(dry_run=False).execute([action])
    assert stats["success"] == 0
    assert stats["skipped"] == 1
    assert stats["failed"] == 0
    assert stats["freed_mb"] == 0.0
    assert stats["completed_paths"] == []


def test_cleaner_marks_delete_contents_failed_when_trash_fails():
    """delete_contents 内部删除失败时，不能记为成功或虚报释放空间。"""
    from core.cleaner import Cleaner
    from core import safety
    from core.safety import logger

    with tempfile.TemporaryDirectory() as tmp:
        cache = os.path.join(tmp, "cache")
        os.makedirs(cache)
        for name in ("a.bin", "b.bin"):
            with open(os.path.join(cache, name), "wb") as f:
                f.write(b"x" * 1024)

        action = CleanupAction(
            name="cache",
            path=cache,
            size_mb=10,
            risk="low",
            action="delete_contents",
            source="rule",
        )
        old_send = safety.send_to_trash
        old_disabled = logger.disabled
        try:
            safety.send_to_trash = lambda _path: False
            logger.disabled = True
            stats = Cleaner(dry_run=False).execute([action])
        finally:
            safety.send_to_trash = old_send
            logger.disabled = old_disabled

        assert stats["success"] == 0
        assert stats["failed"] == 1
        assert stats["skipped"] == 0
        assert stats["freed_mb"] == 0.0
        assert stats["completed_paths"] == []


def test_cleaner_marks_delete_contents_failed_on_partial_failure():
    """delete_contents 只删掉一部分子项时，同样按失败处理，避免误报全部释放。"""
    from core.cleaner import Cleaner
    from core import safety
    from core.safety import logger

    with tempfile.TemporaryDirectory() as tmp:
        cache = os.path.join(tmp, "cache")
        os.makedirs(cache)
        for name in ("a.bin", "b.bin"):
            with open(os.path.join(cache, name), "wb") as f:
                f.write(b"x" * 1024)

        action = CleanupAction(
            name="cache",
            path=cache,
            size_mb=10,
            risk="low",
            action="delete_contents",
            source="rule",
        )
        old_send = safety.send_to_trash
        old_disabled = logger.disabled
        calls = []
        try:
            def fake_send(path):
                calls.append(path)
                return len(calls) == 1  # 只成功第一个

            safety.send_to_trash = fake_send
            logger.disabled = True
            stats = Cleaner(dry_run=False).execute([action])
        finally:
            safety.send_to_trash = old_send
            logger.disabled = old_disabled

        assert stats["success"] == 0
        assert stats["failed"] == 1
        assert stats["freed_mb"] == 0.0
        assert stats["completed_paths"] == []


def test_cleaner_delete_contents_success_counts_freed_space():
    """delete_contents 全部成功时，才计入成功和释放空间。"""
    from core.cleaner import Cleaner
    from core import safety

    with tempfile.TemporaryDirectory() as tmp:
        cache = os.path.join(tmp, "cache")
        os.makedirs(cache)
        with open(os.path.join(cache, "a.bin"), "wb") as f:
            f.write(b"x" * 1024)

        action = CleanupAction(
            name="cache",
            path=cache,
            size_mb=7,
            risk="low",
            action="delete_contents",
            source="rule",
        )
        old_send = safety.send_to_trash
        try:
            safety.send_to_trash = lambda _path: True
            stats = Cleaner(dry_run=False).execute([action])
        finally:
            safety.send_to_trash = old_send

        assert stats["success"] == 1
        assert stats["failed"] == 0
        assert stats["skipped"] == 0
        assert stats["freed_mb"] == 7.0
        assert stats["completed_paths"] == [action.path]


def test_plan_estimated_reclaim_excludes_skip_and_high():
    """计划里的预计释放空间只包含实际可执行项，排除 skip/high/migrate/缺 cmd 项。"""
    from core.models import ScanResult
    from core.plan import build_plan

    actions = [
        CleanupAction("low cache", r"C:\a", 10, risk="low", action="delete_contents"),
        CleanupAction("skip extensions", r"C:\b", 20, risk="medium", action="skip"),
        CleanupAction("high system", r"C:\c", 30, risk="high", action="delete_dir"),
        CleanupAction("safe command", r"C:\d", 5, risk="safe", action="shell_cmd", cmd="echo ok"),
        CleanupAction("migrate candidate", r"C:\e", 40, risk="low", action="migrate"),
        CleanupAction("cmdless shell", r"C:\f", 50, risk="low", action="shell_cmd"),
    ]
    plan = build_plan(ScanResult(), actions)
    assert plan["summary"]["estimated_reclaim_mb"] == 15.0


def test_policy_normalizes_and_filters_actions():
    """可执行/可回收判定集中且一致：safe 原始删除降级，不可执行项不自动选择也不计入释放。"""
    import core.policy as policy
    from core.policy import (
        effective_risk, is_auto_safe_action, is_executable_action,
        normalize_risk, reclaimable_size_mb,
    )

    assert normalize_risk("delete_dir", "safe") == "low"
    assert normalize_risk("delete_contents", "safe") == "low"
    assert normalize_risk("shell_cmd", "safe") == "safe"

    raw_safe = CleanupAction("raw safe delete", "C:/Users/x/a", 10, risk="safe", action="delete_dir")
    assert effective_risk(raw_safe) == "low"
    assert not is_auto_safe_action(raw_safe)
    assert is_executable_action(raw_safe)

    safe_cmd = CleanupAction("safe cmd", "C:/Users/x/b", 5, risk="safe",
                             action="shell_cmd", cmd="echo ok")
    assert is_auto_safe_action(safe_cmd)

    migrate = CleanupAction("migrate", "C:/Users/x/c", 20, risk="low", action="migrate")
    cmdless = CleanupAction("cmdless", "C:/Users/x/d", 30, risk="safe", action="shell_cmd")
    skip = CleanupAction("skip", "C:/Users/x/e", 40, risk="medium", action="skip")
    high = CleanupAction("high", "C:/Users/x/f", 50, risk="high", action="delete_dir")
    low = CleanupAction("low", "C:/Users/x/g", 7, risk="low", action="delete_contents")
    for action in (migrate, cmdless, skip, high):
        assert not is_executable_action(action), action.name
    assert is_executable_action(low)
    assert reclaimable_size_mb(
        [raw_safe, safe_cmd, migrate, cmdless, skip, high, low]
    ) == 22.0

    old_whitelist = policy.is_whitelisted
    try:
        policy.is_whitelisted = lambda path: path == "C:/blocked"
        blocked = CleanupAction("blocked", "C:/blocked", 99, risk="low", action="delete_contents")
        assert not is_executable_action(blocked)
        assert reclaimable_size_mb([blocked]) == 0.0
    finally:
        policy.is_whitelisted = old_whitelist


def test_path_rule_safe_delete_is_normalized():
    """运行时 YAML 规则即使写 safe + delete_dir，也不能产出 safe 删除动作。"""
    with tempfile.TemporaryDirectory() as tmp:
        cache = os.path.join(tmp, "SomeCache")
        os.makedirs(cache)
        with open(os.path.join(cache, "dummy.bin"), "wb") as f:
            f.write(b"x" * (1024 * 1024))

        analyzer = RuleAnalyzer(llm_client=None)
        rule = {
            "id": "bad_safe_rule",
            "name": "Bad Safe Rule",
            "path": cache,
            "action": "delete_dir",
            "risk": "safe",
        }
        actions = analyzer._match_path_rule(rule)

        assert len(actions) == 1
        assert actions[0].action == "delete_dir"
        assert actions[0].risk != "safe"


def test_heuristic_pattern_safe_delete_is_normalized():
    """启发式模式写 safe + delete_contents 时，同样不能产出 safe 删除动作。"""
    import shutil as sh
    from core.models import DirEntry, ScanResult
    import core.analyzer as analyzer_module

    tmp = tempfile.mkdtemp()
    old_load = analyzer_module.load_heuristic_patterns
    try:
        app = os.path.join(tmp, "SomeApp")
        cache = os.path.join(app, "cache")
        os.makedirs(cache)
        with open(os.path.join(cache, "dummy.bin"), "wb") as f:
            f.write(b"x" * (1024 * 1024))

        analyzer_module.load_heuristic_patterns = lambda: [{
            "id": "bad_cache",
            "name": "bad cache",
            "name_regex": "^cache$",
            "risk": "safe",
            "action": "delete_contents",
        }]
        scan = ScanResult()
        scan.appdata_local = [DirEntry(name="SomeApp", path=app, size_mb=1.0, is_dir=True)]
        actions = RuleAnalyzer(llm_client=None)._match_heuristics(scan)

        assert len(actions) == 1
        assert actions[0].action == "delete_contents"
        assert actions[0].risk != "safe"
    finally:
        analyzer_module.load_heuristic_patterns = old_load
        sh.rmtree(tmp, ignore_errors=True)


def test_confirm_actions_only_prompts_executable_actions():
    """交互确认只询问可执行项；high/skip/migrate 不应被选中或计入预计释放。"""
    from core import reporter

    actions = [
        CleanupAction("high system", r"C:\Users\x\a", 30, risk="high", action="delete_dir"),
        CleanupAction("skip extensions", r"C:\Users\x\b", 20, risk="medium", action="skip"),
        CleanupAction("migrate data", r"C:\Users\x\c", 25, risk="low", action="migrate"),
        CleanupAction("safe command", r"C:\Users\x\d", 5, risk="safe",
                      action="shell_cmd", cmd="echo ok"),
        CleanupAction("low cache", r"C:\Users\x\e", 10, risk="low",
                      action="delete_contents"),
    ]
    prompts = []
    old_ask = reporter.Confirm.ask
    try:
        reporter.Confirm.ask = lambda prompt, default=False: prompts.append((prompt, default)) or True
        selected = reporter.confirm_actions(actions)
        assert [a.name for a in selected] == ["safe command", "low cache"]
        assert len(prompts) == 2
        assert prompts[0][1] is True
        assert prompts[1][1] is False
        assert [
            a.name for a in reporter.confirm_actions(actions, auto_yes=True)
        ] == ["safe command", "low cache"]
    finally:
        reporter.Confirm.ask = old_ask


def test_heuristic_scans_children_under_skip_covered_path():
    """被 skip 规则覆盖的目录仍应扫描其子目录，避免隐藏可清理缓存。"""
    import shutil as sh
    from core.models import DirEntry, ScanResult

    tmp = tempfile.mkdtemp()
    try:
        app = os.path.join(tmp, "SomeApp")
        old_version = os.path.join(app, "OldVersion")
        logs = os.path.join(old_version, "logs")
        os.makedirs(logs)
        with open(os.path.join(logs, "dummy.bin"), "wb") as f:
            f.write(b"x" * (1024 * 1024))

        analyzer = RuleAnalyzer(llm_client=None)
        analyzer._mark_covered(CleanupAction(
            "old version", old_version, 1, risk="medium", action="skip",
        ))
        scan = ScanResult()
        scan.appdata_local = [DirEntry(name="SomeApp", path=app, size_mb=2.0, is_dir=True)]

        actions = analyzer._match_heuristics(scan)

        assert [os.path.relpath(a.path, app) for a in actions] == [os.path.join("OldVersion", "logs")]
    finally:
        sh.rmtree(tmp, ignore_errors=True)


def test_dedupe_nested_keeps_children_under_skip_ancestor():
    """skip 祖先不删除任何内容，不应把其子目录的清理 action 去重掉。"""
    parent = "C:/Users/x/AppData/Local/SomeApp/OldVersion"
    child = parent + "/logs"
    actions = [
        CleanupAction("old version", parent, 10, risk="medium", action="skip"),
        CleanupAction("old logs", child, 2, risk="low", action="delete_contents"),
    ]

    deduped = RuleAnalyzer._dedupe_nested(actions)

    assert [a.name for a in deduped] == ["old version", "old logs"]


def test_heuristic_skips_children_under_delete_covered_path():
    """可执行删除动作已覆盖父目录时，不再为其子目录生成嵌套 action。"""
    import shutil as sh
    from core.models import DirEntry, ScanResult

    tmp = tempfile.mkdtemp()
    try:
        app = os.path.join(tmp, "SomeApp")
        old_version = os.path.join(app, "OldVersion")
        logs = os.path.join(old_version, "logs")
        os.makedirs(logs)
        with open(os.path.join(logs, "dummy.bin"), "wb") as f:
            f.write(b"x" * (1024 * 1024))

        analyzer = RuleAnalyzer(llm_client=None)
        analyzer._mark_covered(CleanupAction(
            "old version", old_version, 1, risk="low", action="delete_dir",
        ))
        scan = ScanResult()
        scan.appdata_local = [DirEntry(name="SomeApp", path=app, size_mb=2.0, is_dir=True)]

        assert analyzer._match_heuristics(scan) == []
    finally:
        sh.rmtree(tmp, ignore_errors=True)


def test_cli_version_option():
    """CLI 应暴露正式工具入口需要的 --version。"""
    from click.testing import CliRunner
    import main

    result = CliRunner().invoke(main.cli, ["--version"])
    assert result.exit_code == 0, result.output
    assert "tidyc" in result.output
    assert main.__version__ in result.output


def test_tui_suspends_console_logging_and_restores_it():
    import logging
    import tempfile
    from core.safety import suspend_console_logging

    logger = logging.Logger("tidyc-test")
    logger.setLevel(logging.INFO)
    console_output = io.StringIO()
    console = logging.StreamHandler(console_output)
    with tempfile.TemporaryDirectory() as folder:
        file_handler = logging.FileHandler(Path(folder) / "cleanup.log", encoding="utf-8")
        logger.addHandler(console)
        logger.addHandler(file_handler)
        try:
            with suspend_console_logging(logger):
                assert console not in logger.handlers
                assert file_handler in logger.handlers
                logger.info("during-tui")
                file_handler.flush()
                assert console_output.getvalue() == ""
                assert "during-tui" in (Path(folder) / "cleanup.log").read_text(encoding="utf-8")
            assert console in logger.handlers
            logger.info("after-tui")
            assert "after-tui" in console_output.getvalue()
        finally:
            file_handler.close()


def test_cli_no_args_launches_tui():
    """无参数启动应进入 TUI，方便双击 exe 和直接运行 tidyc。"""
    from click.testing import CliRunner
    import main

    calls = []
    old_launch_tui = main._launch_tui
    try:
        main._launch_tui = lambda config, min_size=50, restore_point=False: calls.append({
            "config": config,
            "min_size": min_size,
            "restore_point": restore_point,
        })
        result = CliRunner().invoke(main.cli, [])
        assert result.exit_code == 0, result.output
        assert len(calls) == 1
        assert calls[0]["min_size"] == 50
        assert calls[0]["restore_point"] is False
    finally:
        main._launch_tui = old_launch_tui


def test_cli_no_args_probe_imports_tui():
    """打包自检可用无参数入口探针验证默认 TUI 路径。"""
    from click.testing import CliRunner
    import main

    old_value = os.environ.get("TIDYC_PROBE_TUI_LAUNCH")
    os.environ["TIDYC_PROBE_TUI_LAUNCH"] = "1"
    try:
        result = CliRunner().invoke(main.cli, [])
        assert result.exit_code == 0, result.output
        assert "default TUI launch probe passed" in result.output
    finally:
        if old_value is None:
            os.environ.pop("TIDYC_PROBE_TUI_LAUNCH", None)
        else:
            os.environ["TIDYC_PROBE_TUI_LAUNCH"] = old_value


def test_frozen_startup_failure_pause_is_scoped():
    """只有双击打包 exe 的启动失败场景才应停留错误窗口。"""
    import main

    old_argv = sys.argv[:]
    had_frozen = hasattr(sys, "frozen")
    old_frozen = getattr(sys, "frozen", None)
    old_no_pause = os.environ.pop("TIDYC_NO_ERROR_PAUSE", None)
    try:
        sys.argv = ["tidyc.exe"]
        sys.frozen = True
        assert main._should_pause_on_frozen_startup_failure(1)
        assert not main._should_pause_on_frozen_startup_failure(0)
        sys.argv = ["tidyc.exe", "--help"]
        assert not main._should_pause_on_frozen_startup_failure(1)
        sys.argv = ["tidyc.exe"]
        os.environ["TIDYC_NO_ERROR_PAUSE"] = "1"
        assert not main._should_pause_on_frozen_startup_failure(1)
    finally:
        sys.argv = old_argv
        if old_no_pause is None:
            os.environ.pop("TIDYC_NO_ERROR_PAUSE", None)
        else:
            os.environ["TIDYC_NO_ERROR_PAUSE"] = old_no_pause
        if had_frozen:
            sys.frozen = old_frozen
        elif hasattr(sys, "frozen"):
            delattr(sys, "frozen")


def test_output_root_avoids_windows_system_directory():
    """双击 exe 落到 system32 时，默认输出必须切到用户目录。"""
    import core.paths as paths

    old_windir = os.environ.get("WINDIR")
    old_localappdata = os.environ.get("LOCALAPPDATA")
    old_output = os.environ.pop("TIDYC_OUTPUT_DIR", None)
    old_cwd = paths.Path.cwd
    with tempfile.TemporaryDirectory() as tmp:
        try:
            os.environ["WINDIR"] = "C:\\Windows"
            os.environ["LOCALAPPDATA"] = tmp
            paths.Path.cwd = classmethod(lambda cls: paths.Path("C:\\Windows\\System32"))
            assert paths.output_root() == paths.Path(tmp) / "TidyC"
        finally:
            paths.Path.cwd = old_cwd
            if old_windir is None:
                os.environ.pop("WINDIR", None)
            else:
                os.environ["WINDIR"] = old_windir
            if old_localappdata is None:
                os.environ.pop("LOCALAPPDATA", None)
            else:
                os.environ["LOCALAPPDATA"] = old_localappdata
            if old_output is not None:
                os.environ["TIDYC_OUTPUT_DIR"] = old_output


def test_relative_log_file_resolves_under_output_root():
    """相对日志路径不能按 process cwd 直接写入 system32。"""
    import main

    old_output = os.environ.get("TIDYC_OUTPUT_DIR")
    with tempfile.TemporaryDirectory() as tmp:
        try:
            os.environ["TIDYC_OUTPUT_DIR"] = tmp
            resolved = main._resolve_log_file("cleanup.log")
            assert resolved == os.path.join(tmp, "cleanup.log")
        finally:
            if old_output is None:
                os.environ.pop("TIDYC_OUTPUT_DIR", None)
            else:
                os.environ["TIDYC_OUTPUT_DIR"] = old_output


def test_match_migration_candidate_does_not_size_all_candidates():
    """迁移前进程匹配不应调用 Migrator.list_candidates 触发慢速大小统计。"""
    import main

    old_load_rules = main.__dict__.get("load_rules")
    # _match_migration_candidate 内部局部导入 load_rules；patch analyzer.load_rules 更直接
    import core.analyzer as analyzer_module
    old_analyzer_load_rules = analyzer_module.load_rules
    try:
        analyzer_module.load_rules = lambda _filename: [{
            "id": "test_app",
            "name": "Test App",
            "source": "C:/Data/App",
            "processes": ["App.exe"],
            "risk": "medium",
        }]
        match = main._match_migration_candidate("C:/Data/App", "D:")
        assert match is not None
        assert match["rule"]["processes"] == ["App.exe"]
    finally:
        analyzer_module.load_rules = old_analyzer_load_rules
        if old_load_rules is not None:
            main.__dict__["load_rules"] = old_load_rules


def test_create_restore_point_uses_checkpoint_command():
    """系统还原点使用 Checkpoint-Computer，失败/成功由返回码决定。"""
    from core import safety

    class Result:
        returncode = 0
        stdout = ""
        stderr = ""

    calls = []
    old_run = safety.subprocess.run
    try:
        safety.subprocess.run = lambda cmd, **kwargs: calls.append(cmd) or Result()
        assert safety.create_restore_point("test point")
        assert any("Checkpoint-Computer" in part for part in calls[0])
    finally:
        safety.subprocess.run = old_run


def test_run_shell_cmd_avoids_shell_true():
    """shell_cmd 通过 cmd.exe 参数列表执行，不使用 shell=True。"""
    from core import safety

    class Result:
        returncode = 0
        stdout = "ok"
        stderr = ""

    calls = []
    old_run = safety.subprocess.run
    try:
        def fake_run(cmd, **kwargs):
            calls.append((cmd, kwargs))
            return Result()

        safety.subprocess.run = fake_run
        rc, out = safety.run_shell_cmd("echo ok")
        assert rc == 0
        assert out == "ok"
        assert calls[0][0] == ["cmd.exe", "/c", "echo ok"]
        assert "shell" not in calls[0][1]
    finally:
        safety.subprocess.run = old_run


def test_create_symlink_uses_single_cmd_wrapper():
    """create_symlink 不应把 cmd /c 嵌套两次。"""
    from core import safety

    calls = []
    old_run_shell_cmd = safety.run_shell_cmd
    try:
        safety.run_shell_cmd = lambda cmd: calls.append(cmd) or (0, "")
        assert safety.create_symlink("D:\\target", "C:\\link")
        assert calls == ['mklink /D "C:\\link" "D:\\target"']
    finally:
        safety.run_shell_cmd = old_run_shell_cmd


def test_analyze_json_suppresses_llm_config_warning():
    """--json 输出必须是纯 JSON，不能混入 LLM 配置提示。"""
    from click.testing import CliRunner
    import main

    runner = CliRunner()
    with runner.isolated_filesystem():
        os.makedirs("core", exist_ok=True)
        with open("config.yaml", "w", encoding="utf-8") as f:
            f.write("llm:\n  model: test-model\n")

        old_load_config = main._load_config
        old_scan_system = main.scan_system
        try:
            main._load_config = lambda: {"llm": {"model": "test-model"}}
            from core.models import ScanResult
            main.scan_system = lambda min_size_mb=50, deep=False: ScanResult()

            result = runner.invoke(main.cli, ["analyze", "--json"])
            assert result.exit_code == 0, result.output
            parsed = json.loads(result.output)
            assert parsed["schema_version"] == 1
            assert "未配置 LLM" not in result.output
        finally:
            main._load_config = old_load_config
            main.scan_system = old_scan_system


def test_llm_errors_go_to_stderr_not_stdout():
    """LLM 异常不能写 stdout，避免污染 --json。"""
    from contextlib import redirect_stdout, redirect_stderr
    from llm.client import LLMClient

    class BrokenCompletions:
        def create(self, **_kwargs):
            raise RuntimeError("boom")

    class BrokenChat:
        completions = BrokenCompletions()

    class BrokenClient:
        chat = BrokenChat()

    client = LLMClient({"api_key": "fake"})
    client._client = BrokenClient()
    client.enabled = True

    stdout = io.StringIO()
    stderr = io.StringIO()
    with redirect_stdout(stdout), redirect_stderr(stderr):
        assert client.analyze_directory("C:\\tmp", 1, "tmp") is None

    assert stdout.getvalue() == ""
    assert "LLM 调用失败" in stderr.getvalue()


def test_jetbrains_detector_no_dir():
    analyzer = RuleAnalyzer(llm_client=None)
    rule = {
        "id": "test", "detector": "jetbrains_old_versions",
        "scan_path": "C:\\NonExistent",
        "action": "delete_dir", "risk": "low", "keep_latest": 1,
    }
    actions = analyzer._detect_jetbrains_old(rule)
    assert actions == []


def test_jetbrains_detector_logic():
    """JetBrains 检测器：保留最新，长期未活跃旧版才作为删除候选。"""
    import shutil as sh
    import time

    tmp = tempfile.mkdtemp()
    try:
        base = os.path.join(tmp, "JetBrains")
        for v in ("GoLand2021.3", "GoLand2023.2", "GoLand2024.2"):
            path = os.path.join(base, v)
            os.makedirs(path)
            dummy = os.path.join(path, "dummy.bin")
            with open(dummy, "wb") as f:
                f.write(b"x" * 1024 * 1024)
            old_time = time.time() - 90 * 24 * 60 * 60
            os.utime(dummy, (old_time, old_time))
            os.utime(path, (old_time, old_time))

        analyzer = RuleAnalyzer(llm_client=None)
        rule = {
            "id": "test", "detector": "jetbrains_old_versions",
            "scan_path": base, "action": "delete_dir",
            "risk": "low", "keep_latest": 1, "active_grace_days": 30,
        }
        actions = analyzer._detect_jetbrains_old(rule)
        assert len(actions) == 2, f"应删除 2 个旧版，实际 {len(actions)}"
        names = {a.name for a in actions}
        # 产品名从目录名解析：GoLand2021.3 → product=GoLand, ver=2021.3
        assert any("GoLand" in n and "2021.3" in n for n in names)
        assert any("GoLand" in n and "2023.2" in n for n in names)
        assert not any("2024.2" in n for n in names)  # 最新版不删
        assert {a.action for a in actions} == {"delete_dir"}
        assert {a.risk for a in actions} == {"low"}
    finally:
        sh.rmtree(tmp, ignore_errors=True)


def test_jetbrains_recently_active_old_version_is_skipped():
    """低版本目录如果最近活跃，只能提示人工核查，不能自动删除。"""
    import shutil as sh
    import time

    tmp = tempfile.mkdtemp()
    try:
        base = os.path.join(tmp, "JetBrains")
        old_path = os.path.join(base, "IntelliJIdea2024.3")
        new_path = os.path.join(base, "IntelliJIdea2025.1")
        os.makedirs(old_path)
        os.makedirs(new_path)
        old_dummy = os.path.join(old_path, "recent.bin")
        new_dummy = os.path.join(new_path, "dummy.bin")
        for path in (old_dummy, new_dummy):
            with open(path, "wb") as f:
                f.write(b"x" * 1024 * 1024)
        recent_time = time.time()
        os.utime(old_dummy, (recent_time, recent_time))
        os.utime(old_path, (recent_time, recent_time))

        analyzer = RuleAnalyzer(llm_client=None)
        rule = {
            "id": "test", "detector": "jetbrains_old_versions",
            "scan_path": base, "action": "delete_dir",
            "risk": "low", "keep_latest": 1, "active_grace_days": 30,
        }
        actions = analyzer._detect_jetbrains_old(rule)
        assert len(actions) == 1
        action = actions[0]
        assert "2024.3" in action.name
        assert action.action == "skip"
        assert action.risk == "medium"
        assert "可能仍在使用" in action.suggestion
    finally:
        sh.rmtree(tmp, ignore_errors=True)


def test_output_probe_preserves_existing_file():
    from core.paths import _can_write_directory
    with tempfile.TemporaryDirectory() as tmp:
        marker = Path(tmp) / ".tidyc-write-test"
        marker.write_bytes(b"keep")
        assert _can_write_directory(Path(tmp))
        assert marker.read_bytes() == b"keep"
        assert list(Path(tmp).iterdir()) == [marker]


def test_missing_and_empty_rules_fail_validation():
    from core.rule_validator import validate_rule_files
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        assert len(validate_rule_files(root)) == 4
        (root / "safe_cleanup.yaml").write_text("rules: []", encoding="utf-8")
        assert any("empty" in error for error in validate_rule_files(root))


def test_audit_failure_preserves_result_and_stops_batch():
    from unittest.mock import Mock, patch
    from core.cleaner import Cleaner
    from core.audit import finish_cleanup
    action = CleanupAction("cache", "sample", 3, action="shell_cmd", cmd="mock")
    for rc in (0, 1):
        audit = Mock()
        audit.event.side_effect = OSError("full")
        with patch("core.safety.run_shell_cmd", return_value=(rc, "")) as command:
            stats = Cleaner(audit=audit).execute([action, action])
            finish_cleanup(audit, stats, "plan")
        assert command.call_count == audit.event.call_count == 1
        assert stats["not_started"] == 1 and "full" in stats["audit_error"]
        assert stats["failed"] == rc and stats["success"] == 1 - rc
        assert stats["completed_paths"] == ([] if rc else ["sample"])
    stats = {"success": 1}
    finish_cleanup(audit, stats, "plan")
    assert stats["success"] == 1 and "execution_summary" in stats["audit_error"]


def test_temp_snapshot_ignores_new_changed_and_recent_files():
    import time
    from unittest.mock import patch
    from core.cleaner import Cleaner
    from core.plan import build_plan
    from core.models import ScanResult
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        old = time.time() - 3 * 86400
        for name in ("keep", "changed", "recent", "gone"):
            f = root / name
            f.write_bytes(b"old")
            if name != "recent":
                os.utime(f, (old, old))
        rule = next(r for r in load_rules("safe_cleanup.yaml") if r["id"] == "user_temp")
        actions = RuleAnalyzer()._match_path_rule(dict(rule, path=str(root)))
        assert len(actions) == 1
        plan = build_plan(ScanResult(), actions)
        assert len(plan["actions"][0]["candidates"]) == 3
        json.dumps(plan)
        (root / "changed").write_bytes(b"new")
        (root / "gone").unlink()
        (root / "new").write_bytes(b"new")
        with patch("core.safety.send_to_trash", return_value=True) as move:
            Cleaner(dry_run=True).execute(actions)
            move.assert_not_called()
            result = Cleaner().execute(actions)
            move.assert_called_once_with(str(root / "keep"))
        assert result["changed_files"] == 2 and result["freed_mb"] == 3 / 1024**2


def test_large_files_read_only_and_bounded():
    from threading import Event
    from core.files import scan_large
    from click.testing import CliRunner
    from main import cli
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        for name, size in (("small", 1), ("disk.vhdx", 2**20), ("model.gguf", 2**21)):
            with (root / name).open("wb") as stream:
                stream.truncate(size)
        report = scan_large(root, 1, 1)
        assert report.matches == 2 and len(report.files) == 1
        assert report.files[0]["kind"] == "模型"
        event = Event()
        event.set()
        assert scan_large(root, cancel=event).coverage.cancelled
        result = CliRunner().invoke(cli, ["large-files", "--root", str(root), "--min-size", "1", "--json"])
        assert result.exit_code == 0, result.output
        assert json.loads(result.output)["files"][1]["kind"] == "虚拟磁盘"
        assert len(list(root.iterdir())) == 3


def test_target_scan_only_reads_named_rules():
    from click.testing import CliRunner
    from unittest.mock import patch
    from main import cli
    from core.policy import is_executable_action
    runner = CliRunner()
    with runner.isolated_filesystem(), patch("main.scan_system") as scan:
        with patch.dict(os.environ, USERPROFILE=str(Path.cwd())):
            folder = Path(".m2/repository")
            folder.mkdir(parents=True)
            (folder / "local.jar").write_bytes(b"x" * 1024**2)
            result = runner.invoke(cli, ["scan", "--target", "maven_repository"])
            assert result.exit_code == 0 and "Maven" in result.output, result.output
            assert runner.invoke(cli, ["scan", "--target", "unknown"]).exit_code != 0
            rule = next(r for r in load_rules("app_signatures.yaml") if r["id"] == "maven_repository")
            assert not is_executable_action(RuleAnalyzer()._match_app_rule(rule)[0])
        scan.assert_not_called()


def test_large_files_tab():
    import asyncio
    from unittest.mock import patch
    from textual.widgets import TabbedContent, DataTable, Button, Static
    from tui.app import DiskCleanerTUI
    from core.files import LargeReport
    from core.models import ScanResult

    async def exercise():
        app = DiskCleanerTUI(config={'language': 'zh', 'history': {'auto_save': False}})
        populated = LargeReport(matches=1, files=[dict(
            path="C:/test/[sample].gguf", size_bytes=1024**3, modified=1,
            kind="模型", advice="核对用途",
        )])
        with patch("tui.app.scan_system", return_value=ScanResult()), patch.object(
            RuleAnalyzer, "analyze", return_value=[]
        ), patch("tui.app.scan_large", side_effect=[LargeReport(), PermissionError("denied"), populated]):
            async with app.run_test(size=(140, 44)) as pilot:
                await app.workers.wait_for_complete()
                app.query_one(TabbedContent).active = "large-tab"
                await pilot.pause()
                for message in ("找到 0", "denied", "找到 1"):
                    app.query_one("#large-start", Button).press()
                    await pilot.pause()
                    await app.workers.wait_for_complete()
                    assert message in str(app.query_one("#large-status", Static).render())
                    assert app.query_one("#large-results", DataTable).row_count == int(message == "找到 1")
                    assert not app.query_one("#large-start", Button).disabled
                app.state.actions = [CleanupAction("cache", "sample", 10, risk="safe",
                                                   action="shell_cmd", cmd="mock")]
                with patch.object(app, "_execute_selected") as execute:
                    await pilot.press("a", "x", "ctrl+x")
                    assert not app.state.selected
                    execute.assert_not_called()
    asyncio.run(exercise())


def test_report_signed_free_delta_and_unavailable():
    from contextlib import redirect_stdout
    from unittest.mock import patch
    from core import reporter
    output = io.StringIO()
    with patch.object(reporter, "_HAS_RICH", False), redirect_stdout(output):
        reporter.print_before_after(100, 130)
        reporter.print_before_after(130, 100)
        reporter.print_before_after(None, 130)
    assert "+30 MiB" in output.getvalue() and "-30 MiB" in output.getvalue()
    assert "未知" in output.getvalue()


def test_cleanup_cli_audit_faults():
    from click.testing import CliRunner
    from unittest.mock import Mock, patch
    from core.models import ScanResult
    import main
    runner = CliRunner()
    action = CleanupAction("cache", "sample", 10, risk="safe", action="shell_cmd", cmd="mock")
    analyzer = Mock()
    analyzer.analyze.return_value = [action]
    for command in ("clean", "run"):
        with runner.isolated_filesystem(), patch("main.scan_system", return_value=ScanResult()), \
                patch("main._make_analyzer", return_value=analyzer), \
                patch("main.get_c_drive_free_mb", return_value=100), \
                patch("core.safety.run_shell_cmd", return_value=(0, "")) as execute:
            with patch("main.AuditLog.event", side_effect=OSError("full")):
                result = runner.invoke(main.cli, [command, "-y", "--execute"])
                assert result.exit_code != 0
                execute.assert_not_called()
            with patch("main.AuditLog.event", side_effect=[None, None, OSError("full")]):
                result = runner.invoke(main.cli, [command, "-y", "--execute"])
                assert result.exit_code != 0 and "审计中断，成功 1" in result.output, result.output
                assert "审计日志已保存" not in result.output
                assert execute.call_count == 1


def test_migration_outcome_survives_audit_failure():
    from unittest.mock import Mock, patch
    from core.migrator import Migrator
    audit = Mock()
    audit.event.side_effect = [None, OSError("full")]
    migrator = Migrator(audit=audit)
    import ntpath
    with patch("core.migrator.os") as filesystem, \
            patch.object(migrator, "_copy_tree", return_value=True), \
            patch.object(migrator, "_verify", return_value=True), \
            patch("core.migrator.shutil.rmtree"), \
            patch("core.safety.create_symlink", return_value=True):
        filesystem.path.exists.return_value = True
        filesystem.path.islink.return_value = False
        filesystem.path.splitdrive.side_effect = ntpath.splitdrive
        assert migrator.migrate("C:/source", "D:/destination")
        assert "migration_success" in migrator.audit_error


def test_missing_scan_blocks_cleanup():
    from click.testing import CliRunner
    from unittest.mock import patch
    from main import cli
    runner = CliRunner()
    with runner.isolated_filesystem(), patch("core.scanner._run_powershell", return_value={}), \
            patch("main.Cleaner") as cleaner:
        for command in ("clean", "run"):
            result = runner.invoke(cli, [command, "--execute", "-y"])
            assert result.exit_code != 0 and "扫描不完整" in result.output
        cleaner.assert_not_called()


def test_large_files_skips_links_and_counts_denied():
    from core.files import scan_large
    from unittest.mock import patch
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        blocked = root / "blocked"
        blocked.mkdir()
        other = root / "other"
        other.mkdir()
        try:
            (root / "alias").symlink_to(other, target_is_directory=True)
        except OSError:
            linked = False
        else:
            linked = True
        scan = os.scandir

        def guarded(path):
            if Path(path) == blocked:
                raise PermissionError("denied")
            return scan(path)

        with patch("core.files.os.scandir", side_effect=guarded):
            report = scan_large(root, 1)
        assert report.coverage.denied == 1
        if linked:
            assert report.coverage.links == 1


def _disk_sample(free, size):
    from core.models import ScanResult, DiskInfo, DirEntry, ProcessInfo
    return ScanResult(disks=[DiskInfo("C:", 256, free), DiskInfo("D:", 500, 200)],
                      appdata_local=[DirEntry("App", r"C:\Data\App", size)],
                      top_processes=[ProcessInfo(name="private-process")])


def test_snapshot_growth_windows_and_privacy():
    from unittest.mock import patch
    from datetime import datetime, timedelta, timezone
    from core import history
    from core.models import DirEntry

    now = datetime.now(timezone.utc)
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, LOCALAPPDATA=tmp):
        assert not history.growth()["trend"]
        history.save(_disk_sample(100, 230), now - timedelta(days=15))
        start = _disk_sample(80, 100)
        start.windows_cache = [DirEntry("missing", r"C:\missing", 500),
                               DirEntry("shrunk", r"C:\shrunk", 400)]
        history.save(start, now - timedelta(days=2))
        end = _disk_sample(70, 125)
        end.appdata_local[0].path = "c:/DATA/app"
        end.windows_cache = [DirEntry("shrunk", r"C:\shrunk", 300),
                             DirEntry("duplicate", r"C:\Data\App", 180),
                             DirEntry("different disk", r"D:\data", 10000)]
        path = history.save(end, now)
        assert "private-process" not in path.read_text(encoding="utf-8")
        (path.parent / "disk-broken.json").write_bytes(b"{")
        report = history.growth(7)
        assert len(report["trend"]) == 2 and report["invalid"] == 1
        assert report["used_delta_gib"] == 10 and report["free_delta_gib"] == -10
        assert report["daily_gib"] == 5 and report["unmatched"] == 1
        assert [row["delta_mib"] for row in report["changes"]] == [25, -100]
        assert history.growth(30)["used_delta_gib"] == 30
        assert history.growth(1)["daily_gib"] is None
        assert history.sparkline(report["trend"]) == "▁█"


def test_failed_snapshot_is_not_a_measurement():
    from unittest.mock import patch
    from core import history
    from core.models import ScanResult
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, LOCALAPPDATA=tmp):
        for scan in [ScanResult(), _disk_sample(-1, 10), _disk_sample(500, 0)]:
            try:
                history.save(scan)
            except ValueError:
                pass
            else:
                assert False, "invalid scan was saved"
        with patch("core.history.os.replace", side_effect=PermissionError("denied")):
            try:
                history.save(_disk_sample(20, 10))
            except PermissionError:
                pass
            else:
                assert False
        assert history.growth()["trend"] == []
        assert not list((Path(tmp) / "TidyC" / "history").iterdir())


def test_snapshot_commands_and_language():
    from unittest.mock import patch
    from click.testing import CliRunner
    from main import cli
    runner = CliRunner()
    with runner.isolated_filesystem(), patch.dict(os.environ, LOCALAPPDATA=str(Path.cwd())), \
            patch("main.scan_system", side_effect=[_disk_sample(80, 100), _disk_sample(85, 10)]):
        for _ in range(2):
            result = runner.invoke(cli, ["--lang", "en", "snapshot"])
            assert result.exit_code == 0 and "Snapshot saved" in result.output, result.output
        report = json.loads(runner.invoke(cli, ["growth", "--json"]).output)
        assert report["used_delta_gib"] == -5 and report["daily_gib"] is None
        assert "已用" in runner.invoke(cli, ["--lang", "zh", "growth"]).output
        assert "Free +5.00" in runner.invoke(cli, ["--lang", "en", "growth"]).output


def test_history_tui_switch_language():
    import asyncio
    from unittest.mock import patch
    from textual.widgets import Button, DataTable, TabbedContent, Static
    from core import history, language
    from core.doctor import analyze_doctor
    from tui.app import DiskCleanerTUI

    async def exercise():
        actions = [CleanupAction("用户临时文件", "sample", 3, risk="low", rule_id="user_temp"),
                   CleanupAction("日志", "logs", 5, risk="low", rule_id="app_logs")]
        app = DiskCleanerTUI(config={"language": "zh"})
        with patch("tui.app.scan_system", side_effect=[_disk_sample(100, 10), _disk_sample(99, 20)]), \
                patch.object(RuleAnalyzer, "analyze", return_value=actions):
            async with app.run_test(size=(120, 40)) as pilot:
                await app.workers.wait_for_complete()
                await pilot.pause()
                assert len(history.growth()["trend"]) == 1
                app.state.select(1)
                app.query_one("#actions", DataTable).move_cursor(row=1)
                app._apply_doctor_report(analyze_doctor({"memory": {"total_gb": 8}}))
                tabs = app.query_one(TabbedContent)
                tabs.active = "history-tab"
                await pilot.pause()
                await pilot.press("l")
                await pilot.pause()
                assert app.lang == language.preferred() == "en"
                assert tabs.active == "history-tab" and app.state.selected == {1}
                assert app.query_one("#actions", DataTable).cursor_row == 1
                assert "Score" in str(app.query_one("#doctor-summary", Static).render())
                assert "One snapshot" in str(app.query_one("#history-status", Static).render())
                app.query_one("#history-save", Button).press()
                await pilot.pause()
                await app.workers.wait_for_complete()
                await pilot.pause()
                assert app.query_one("#history-growth", DataTable).row_count == 1
                assert "Used +1.00" in str(app.query_one("#history-status", Static).render())
                await pilot.click("#language")
                await pilot.pause()
                assert language.preferred() == "zh"
                assert "已用" in str(app.query_one("#history-status", Static).render())
                assert len(history.growth()["trend"]) == 2

    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, LOCALAPPDATA=tmp):
        asyncio.run(exercise())


def test_history_auto_save_scope_and_config():
    from unittest.mock import patch
    from click.testing import CliRunner
    from core import history
    from core.scanner import _parse_entries
    from main import cli
    assert _parse_entries({"name": "one", "path": "C:/one", "size_mb": 20})[0].size_mb == 20
    runner = CliRunner()
    with runner.isolated_filesystem(), patch.dict(os.environ, LOCALAPPDATA=str(Path.cwd())), \
            patch("main.scan_system", return_value=_disk_sample(80, 100)), \
            patch("main.print_scan_report"):
        assert runner.invoke(cli, ["scan"]).exit_code == 0
        assert runner.invoke(cli, ["scan", "--target", "user_temp"]).exit_code == 0
        with patch("main._load_config", return_value={"history": {"auto_save": False}}):
            assert runner.invoke(cli, ["scan"]).exit_code == 0
            assert len(history.growth()["trend"]) == 1
            assert runner.invoke(cli, ["snapshot"]).exit_code == 0
            assert len(history.growth()["trend"]) == 2


def test_windows_motion_preference():
    import ctypes
    from unittest.mock import patch
    from tui.motion import reduced_motion

    def read_setting(code, unused, output, flags):
        assert code == 0x1042
        ctypes.cast(output, ctypes.POINTER(ctypes.c_int))[0] = enabled
        return 1

    with patch.object(sys, "platform", "win32"), patch.object(ctypes, "windll", create=True) as dll, \
            patch.dict(os.environ, TEXTUAL_ANIMATIONS="full"):
        dll.user32.SystemParametersInfoW.side_effect = read_setting
        for enabled in (1, 0):
            assert reduced_motion({}) == (not enabled)
        dll.user32.SystemParametersInfoW.side_effect = OSError()
        assert reduced_motion({})


def test_motion_interruption_and_layout():
    import asyncio
    from unittest.mock import patch
    from textual.widgets import Button, TabbedContent
    from core.models import ScanResult
    from tui.app import DiskCleanerTUI, ConfirmExecuteScreen
    from tui.terminal import CHECKED_ICON

    async def exercise(reduce):
        app = DiskCleanerTUI(config={"language": "en", "reduce_motion": reduce,
                                     "history": {"auto_save": False}})
        async with app.run_test(size=(120, 38)) as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            table = app.query_one("#actions")
            table.move_cursor(row=150, animate=False)
            await pilot.pause()
            offset = table.scroll_offset
            with patch.object(table, "clear", side_effect=AssertionError("table rebuilt")):
                for _ in range(3):
                    app.action_toggle()
                if reduce:
                    assert app.animation_level == "none" and table.emphasis == 0
                await pilot.pause(0.2)
                assert table.cursor_row == 150 and offset == table.scroll_offset
                assert app.state.selected == {150}
                assert CHECKED_ICON in table.render_line(150 - offset.y + table.header_height).text
            with patch.object(app, "_execute_selected") as execute:
                app.action_execute_real()
                await pilot.pause()
                assert isinstance(app.screen, ConfirmExecuteScreen)
                await pilot.press("escape")
                await pilot.pause(0.2)
                assert not isinstance(app.screen, ConfirmExecuteScreen)
                execute.assert_not_called()
            tabs = app.query_one(TabbedContent)
            for width, height, theme in [(32, 22, "textual-dark"), (36, 24, "textual-light"), (78, 22, "textual-dark"),
                                         (140, 45, "textual-light")]:
                app.theme = theme
                await pilot.resize_terminal(width, height)
                app.action_language()
                for pane, group in [("cleanup", "buttons"), ("history", "history-buttons"),
                                    ("large", "large-buttons"), ("doctor", "doctor-buttons")]:
                    tabs.active = pane + "-tab"
                    await pilot.pause()
                    for button in app.query_one("#" + group).query(Button):
                        region = button.region
                        assert 0 <= region.x < region.right <= width and 0 <= region.y < region.bottom <= height, (
                            width, height, button.id, region)
            assert app.state.selected == {150} and table.cursor_row == 150
            for days in (30, 90, 7):
                app.days = days
                latest = app._load_history()
            await latest.wait()
            await pilot.pause()
            assert app._operations["history-tab"][3] == "Last 7 days"
            app._history_ready(app._history_seq - 1, None, "stale")
            assert not app._history_read_error
            with patch("tui.app.scan_doctor_raw", return_value={}) as scan:
                app.action_run_doctor()
                app.action_run_doctor()
                await app.workers.wait_for_complete()
                scan.assert_called_once()
                assert not app._doctor_busy and app._operations["doctor-tab"][1] == "!"
                assert app.query_one("#btn_doctor_save").disabled

    actions = [CleanupAction(f"Cache {i}", f"C:/Sample/{i}", 5, risk="low") for i in range(300)]
    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, LOCALAPPDATA=folder), \
            patch("tui.app.scan_system", return_value=ScanResult()), \
            patch("tui.app.RuleAnalyzer.analyze", return_value=actions), patch("tui.app.language.remember"):
        for reduce in (False, True):
            asyncio.run(exercise(reduce))


def test_disabled_llm_does_not_walk_candidates():
    from unittest.mock import patch
    from core.models import DirEntry, ScanResult

    class Disabled:
        enabled = False

        def analyze_directory(self, *args, **kwargs):
            raise AssertionError("Inactive model should never receive data")

    with tempfile.TemporaryDirectory() as root:
        scan = ScanResult(appdata_local=[DirEntry("App", root, 512)])
        with patch("core.analyzer.load_rules", return_value=[]), \
                patch("core.analyzer.load_heuristic_patterns", return_value=[]), \
                patch("core.analyzer.children_of", side_effect=AssertionError("Redundant directory listing")):
            assert RuleAnalyzer(Disabled()).analyze(scan) == []


def test_jetbrains_active_file_needs_one_pass():
    import time
    from unittest.mock import patch

    with tempfile.TemporaryDirectory() as tmp:
        old = Path(tmp) / "Idea2024.1"
        sub = old / "data"
        sub.mkdir(parents=True)
        (Path(tmp) / "Idea2025.1").mkdir()
        (sub / "fresh").write_bytes(b"x" * 1024**2)
        (sub / "extra").write_bytes(b"x" * 1024**2)
        stamp = time.time() - 90 * 86400
        for folder in (sub, old):
            os.utime(folder, (stamp, stamp))
        visits = []
        scandir = os.scandir

        def record(path):
            visits.append(Path(path))
            return scandir(path)

        with patch.object(os, "scandir", record):
            actions = RuleAnalyzer()._detect_jetbrains_old({"scan_path": tmp})
        assert [(a.action, a.size_mb) for a in actions] == [("skip", 2)]
        assert visits.count(old) == visits.count(sub) == 1, visits


def test_jetbrains_rechecks_activity_before_recommending_removal():
    import time
    from unittest.mock import patch

    with tempfile.TemporaryDirectory() as tmp:
        old = Path(tmp) / "Idea2024.1"
        old.mkdir()
        (Path(tmp) / "Idea2025.1").mkdir()
        file = old / "index"
        file.write_bytes(b"x" * 1024**2)
        stamp = time.time() - 90 * 86400
        for path in (file, old):
            os.utime(path, (stamp, stamp))
        walk = os.walk

        def write_after_first_pass(path):
            yield from walk(path)
            os.utime(file, None)

        with patch.object(os, "walk", write_after_first_pass):
            actions = RuleAnalyzer()._detect_jetbrains_old({"scan_path": tmp})
        assert [(a.action, a.size_mb) for a in actions] == [("skip", 1)]


def test_small_directory_matching_multiple_patterns_is_sized_once():
    import re
    from unittest.mock import patch

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "cache-logs"
        path.mkdir()
        (path / "small").write_text("tiny", encoding="ascii")
        patterns = [(re.compile(expr), {}) for expr in ("cache.*", ".*logs")]
        scans = []
        scandir = os.scandir

        def record(folder):
            scans.append(folder)
            return scandir(folder)

        with patch.object(os, "scandir", record):
            assert not RuleAnalyzer()._try_match(str(path), path.name, "App", patterns, [])
        assert len(scans) == 1, scans


def test_dedupe_keeps_separate_names_and_honors_first_policy():
    items = [
        CleanupAction("blocked", "Apps/A", 1, action="skip"),
        CleanupAction("duplicate", "Apps/./A", 1, risk="low"),
        CleanupAction("allowed", "Apps/A/B", 1, risk="low"),
        CleanupAction("sibling", "Apps/A/BB", 1, risk="low"),
        CleanupAction("descendant", "Apps/A/B/sub/child", 1, risk="low"),
        CleanupAction("other", "Apps/AA", 1, risk="low"),
    ]
    assert [a.name for a in RuleAnalyzer._dedupe_nested(items)] == [
        "blocked", "other", "allowed", "sibling"
    ]


def test_system_scan_reuses_local_temp_even_below_threshold():
    import shutil
    import subprocess

    shell = shutil.which("powershell") or shutil.which("pwsh")
    if not shell:
        if os.name == "nt":
            raise AssertionError("Windows PowerShell unavailable")
        return
    with tempfile.TemporaryDirectory() as tmp:
        for name, size in (("Local", 1), ("Roaming", 3)):
            folder = Path(tmp).resolve() / name / "Temp"
            folder.mkdir(parents=True)
            with (folder / "cache").open("wb") as stream:
                stream.truncate(size * 1024**2)
        script = Path(__file__).resolve().with_name("check_temp_scan.ps1")
        result = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                                 "-File", str(script), str(Path(tmp).resolve())],
                                capture_output=True, timeout=30)
        assert result.returncode == 0, result.stderr.decode(errors="replace")
        assert result.stdout.strip() == b"ok", result.stdout


if __name__ == "__main__":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    test_funcs = [v for k, v in sorted(globals().items())
                  if k.startswith("test_") and callable(v)]
    passed = 0
    for fn in test_funcs:
        try:
            fn()
            print(f"  [PASS] {fn.__name__}")
            passed += 1
        except AssertionError as e:
            print(f"  [FAIL] {fn.__name__}: {e}")
        except Exception as e:
            print(f"  [FAIL] {fn.__name__}: {type(e).__name__} {e}")
    print(f"\n{passed}/{len(test_funcs)} passed")
    sys.exit(0 if passed == len(test_funcs) else 1)
