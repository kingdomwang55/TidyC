"""Regression checks for the offline Windows comparison bundle."""
import json
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "scripts" / "scan_compare"
sys.path[:0] = [str(TOOL), str(ROOT)]

from core.files import Candidate
from core.models import CleanupAction, DirEntry, ScanResult


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.file = Candidate("C:/private/秘密.txt", 10, 99, 42, 123, 456)
        self.action = CleanupAction("保密", "C:/private", 1, risk="low", candidates=[self.file])
        self.scan = ScanResult(appdata_local=[DirEntry("private", "C:/private", 75)])

    def sample(self, label, total, scan=None, actions=None):
        import compare
        return dict(side=label, total_ms=total, scan_ms=total-1, rules_ms=1,
                    action_count=1, candidate_count=1, executable_count=1,
                    reclaim_mb=1, resources=None,
                    checks=compare.fingerprints(scan or self.scan, actions or [self.action]))

    def test_complete_alternating_pairs_and_private_report(self):
        import compare
        from report import summarize, render
        self.assertEqual(list(compare.schedule(3)), list("ABBAAB"))
        rows = [self.sample(s, t) for s, t in zip("ABBA", [120, 50, 60, 100])]
        rows[0]["checks"] = compare.fingerprints(
            replace(self.scan, generated_at="later"), [self.action])
        data = summarize(rows, pairs=2)
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["speedup"], 2)
        self.assertEqual(data["medians"]["A"]["total_ms"], 110)
        self.assertIsNone(data["medians"]["A"]["cpu_ms"])
        text = render(data) + json.dumps(data, ensure_ascii=False)
        for secret in ("private", "秘密", "保密", rows[0]["checks"]["actions"]):
            self.assertNotIn(secret, text)

    def test_equal_totals_are_not_equal_actions_or_file_identity(self):
        from report import summarize, render
        for field, change in [
            ("actions", {"actions": [replace(self.action, risk="high")]}),
            ("files", {"actions": [replace(self.action, candidates=[replace(self.file, inode=100)])]}),
            ("directories", {"scan": ScanResult(appdata_local=[DirEntry("private", "C:/private", 76)])}),
        ]:
            with self.subTest(field=field):
                rows = [self.sample("A", 100), self.sample("B", 30, **change)]
                data = summarize(rows, pairs=1)
                self.assertEqual(data["status"], "different")
                self.assertIn(field, data["differences"][0]["fields"])
                self.assertIsNone(data["speedup"])
                self.assertIn("差异", render(data))

    def test_no_acceleration_claim_when_failed_cancelled_or_missing(self):
        from report import summarize, render
        rows = [self.sample("A", 120), self.sample("B", 50)]
        for reason in ("cancelled", "failed"):
            data = summarize(rows, pairs=2, error=reason)
            self.assertEqual(data["status"], reason)
            self.assertIsNone(data["speedup"])
            self.assertIn("未完成", render(data))
        empty = summarize([], pairs=1, error="failed")
        self.assertIsNone(empty["speedup"])
        self.assertIn("未完成", render(empty))
        self.assertNotEqual(summarize(rows, pairs=2)["status"], "ok")

    def test_empty_file_list_does_not_equal_unrestricted_directory(self):
        from report import summarize
        rows = [self.sample("A", 120, actions=[replace(self.action, candidates=[])]),
                self.sample("B", 50, actions=[replace(self.action, candidates=None)])]
        self.assertEqual(summarize(rows, pairs=1)["status"], "different")

    def test_job_counters_require_powershell_and_use_deltas(self):
        from windows_job import usage
        start = (1, 1_000_000, 1048576, 1048576, 1048576)
        self.assertIsNone(usage(start, None))
        self.assertIsNone(usage(start, (1, 3_000_000, 5*1048576, 2*1048576, 25*1048576)))
        self.assertEqual(usage(start, (2, 3_000_000, 5*1048576, 2*1048576, 25*1048576)), {
            "cpu_ms": 200, "read_mib": 4, "write_mib": 1, "peak_mib": 25
        })

    def test_partial_counters_keep_valid_metrics_and_mark_gaps(self):
        from report import summarize, render
        from windows_job import usage
        readings = usage((1, 2, None, None, None), (2, 120002, None, None, 3*1048576))
        rows = [self.sample("A", 120), self.sample("B", 50)]
        for row in rows:
            row["resources"] = readings
        data = summarize(rows, pairs=1)
        self.assertEqual(data["medians"]["A"]["cpu_ms"], 12)
        self.assertEqual(data["medians"]["B"]["peak_mib"], 3)
        self.assertIsNone(data["medians"]["B"]["write_mib"])
        self.assertIn("不可用", render(data))

    def test_inconsistent_policy_totals_are_not_a_speedup(self):
        from report import summarize
        rows = [self.sample("A", 120), self.sample("B", 50)]
        rows[1].update(executable_count=0, reclaim_mb=0)
        data = summarize(rows, pairs=1)
        self.assertEqual(data["status"], "different")
        self.assertIsNone(data["speedup"])

    def test_resource_regression_is_visible(self):
        from report import summarize, render
        rows = [self.sample("A", 120), self.sample("B", 50)]
        for row, memory in zip(rows, (24, 32)):
            row["resources"] = dict(cpu_ms=10, peak_mib=memory, read_mib=10, write_mib=1)
        data = summarize(rows, pairs=1)
        self.assertIn("peak_mib", data["increases"])
        self.assertIn("增加", render(data))

    def test_package_uses_pinned_baseline_and_does_not_include_cleaner_or_user_data(self):
        import build_bundle
        files = build_bundle.sources(ROOT)
        for side in ("A", "B"):
            self.assertIn(f"app/{side}/scripts/powershell/scan_system.ps1", files)
            self.assertNotIn(f"app/{side}/core/cleaner.py", files)
            self.assertFalse(any(name.endswith(("config.yaml", ".log", ".pyc")) for name in files))
        self.assertEqual(files["app/A/core/analyzer.py"], subprocess.check_output(
            ["git", "show", "d1e3421:core/analyzer.py"], cwd=ROOT))
        self.assertEqual(files["app/B/core/analyzer.py"], (ROOT / "core/analyzer.py").read_bytes())
        self.assertNotEqual(files["app/A/core/analyzer.py"], files["app/B/core/analyzer.py"])
        self.assertEqual(files["app/A/rules/safe_cleanup.yaml"], files["app/B/rules/safe_cleanup.yaml"])

    def test_mixed_pair_directions_are_flagged(self):
        from report import summarize, render
        rows = [self.sample(s, t) for s, t in zip("ABBA", [120, 50, 120, 100])]
        data = summarize(rows, pairs=2)
        self.assertEqual(data["faster_pairs"], 1)
        self.assertIn("波动", render(data))

    def test_worker_progress_does_not_drop_or_repeat_input(self):
        import contextlib
        import io
        from compare import wait_for_worker
        output = io.StringIO()
        code = "import sys,time; gate=sys.stdin.buffer.read(); time.sleep(0.15); print(gate.decode())"
        with subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            with contextlib.redirect_stdout(output):
                result = wait_for_worker(proc, True, interval=0.02)
        self.assertEqual(result.strip(), b"1")
        self.assertIn("秒", output.getvalue())

    def test_worker_failure_cleans_private_temp_and_never_reports_raw_output(self):
        import compare
        import contextlib
        import io
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "worker.py"
            marker = Path(tmp) / "marker.txt"
            fake.write_text(
                "import os, sys, pathlib\n"
                "sys.stdin.buffer.read()\n"
                "p = pathlib.Path(os.environ['TIDYC_COMPARE_TEMP']) / 'adc_scan_test.json'\n"
                "p.write_text('secret_name')\n"
                "pathlib.Path(__file__).with_name('marker.txt').write_text(str(p), encoding='utf-8')\n"
                "raise RuntimeError('secret_name')\n", encoding="utf-8")
            output = io.StringIO()
            with patch.object(compare, "__file__", str(fake)), contextlib.redirect_stdout(output):
                data = compare.compare(1, {})
            self.assertTrue(marker.is_file())
            self.assertFalse(Path(marker.read_text(encoding="utf-8")).exists())
            self.assertEqual(data["status"], "failed")
            self.assertNotIn("secret_name", json.dumps(data) + output.getvalue())

    def test_corrupt_runtime_is_rejected_before_unpacking(self):
        import build_bundle
        with tempfile.TemporaryDirectory() as folder:
            bad = Path(folder) / "corrupt.zip"
            bad.write_bytes(b"broken")
            with self.assertRaises(ValueError):
                build_bundle.checked_zip(bad, "0" * 64)


if __name__ == "__main__":
    unittest.main()
