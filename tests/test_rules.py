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
        CleanupAction("safe cache", "C:\\a", 10, risk="safe", action="delete_contents"),
        CleanupAction("medium data", "C:\\b", 20, risk="medium", action="delete_dir"),
        CleanupAction("high system", "C:\\c", 30, risk="high", action="delete_dir"),
        CleanupAction("skip extensions", "C:\\d", 40, risk="medium", action="skip"),
    ]
    state = TuiState(actions=actions)
    assert state.selected == set()
    state.auto_select_safe()
    assert state.selected == {0}
    assert state.select(1)
    assert not state.select(1)
    assert not state.select(2)
    assert state.selected == {0, 1}
    assert state.deselect(1)
    assert state.toggle(1)
    assert not state.toggle(2)
    assert not state.toggle(3)
    assert state.selected == {0, 1}
    selected = state.selected_actions()
    assert [a.name for a in selected] == ["safe cache", "medium data"]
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
    assert [a.name for a in state.actions] == ["medium data", "high system", "skip extensions"]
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


def test_cleaner_reports_completed_paths_for_tui_refresh():
    """Cleaner 返回成功完成路径，TUI 执行后可从列表移除成功项。"""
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
        assert stats["success"] == 1
        assert stats["completed_paths"] == [action.path]


def test_cli_version_option():
    """CLI 应暴露正式工具入口需要的 --version。"""
    from click.testing import CliRunner
    import main

    result = CliRunner().invoke(main.cli, ["--version"])
    assert result.exit_code == 0, result.output
    assert "tidyc" in result.output
    assert main.__version__ in result.output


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
