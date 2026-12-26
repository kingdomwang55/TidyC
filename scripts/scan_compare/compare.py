"""One fresh process per side, no application config, cleanup, LLM or history."""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
import tempfile
from dataclasses import astuple, fields
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # isolated Windows embeddable Python


def schedule(pairs):
    for index in range(pairs):
        yield from ("AB" if index % 2 == 0 else "BA")


def fingerprints(scan, actions):
    """Compare ordered business results in memory. Never report hashes or names."""
    def digest(records):
        checksum = hashlib.sha256()
        for record in records:
            checksum.update(json.dumps(record, ensure_ascii=True).encode("ascii"))
            checksum.update(b"\n")
        return checksum.hexdigest()

    return {
        "directories": digest((key, astuple(entry))
                              for key in ("appdata_local", "appdata_roaming", "windows_cache", "c_top_dirs")
                              for entry in getattr(scan, key)),
        "actions": digest([getattr(a, f.name) for f in fields(a) if f.name != "candidates"]
                          for a in actions),
        "files": digest((i, astuple(item) if item else None)
                        for i, a in enumerate(actions)
                        for item in (a.candidates if a.candidates is not None else (None,))),
    }


def measure(side, monitored):
    sys.path.insert(0, str(HERE / side))
    from core.analyzer import RuleAnalyzer
    from core.policy import is_executable_action, reclaimable_size_mb
    from core.scanner import scan_system
    from windows_job import counters, usage

    before = counters() if monitored else None
    start = time.perf_counter_ns()
    scan = scan_system(min_size_mb=50)
    scanned = time.perf_counter_ns()
    if scan.scan_error or not any(d.drive.upper() == "C:" for d in scan.disks) or not scan.windows_cache:
        raise RuntimeError("incomplete scan")
    actions = RuleAnalyzer().analyze(scan)
    done = time.perf_counter_ns()
    resources = usage(before, counters()) if before else None
    return dict(side=side, scan_ms=(scanned-start)/1e6, rules_ms=(done-scanned)/1e6,
                total_ms=(done-start)/1e6, action_count=len(actions),
                executable_count=sum(map(is_executable_action, actions)),
                reclaim_mb=reclaimable_size_mb(actions),
                candidate_count=sum(len(a.candidates or ()) for a in actions),
                resources=resources, checks=fingerprints(scan, actions))


def wait_for_worker(proc, monitored, interval=10):
    start = time.monotonic()
    gate = b"1" if monitored else b"0"
    while True:
        try:
            stdout, _ = proc.communicate(gate, timeout=interval)
            return stdout
        except subprocess.TimeoutExpired:
            gate = None  # communicate() retains the pipes and partial output
            elapsed = time.monotonic() - start
            if elapsed >= 900:
                raise
            print(f"  本轮已等待 {elapsed:.0f} 秒，仍在处理中…", flush=True)


def run_one(side):
    from windows_job import track
    command = [sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).resolve()), "--worker", side]
    # The controller also removes the PowerShell handoff file on worker failure.
    with tempfile.TemporaryDirectory(prefix="tidyc-compare-") as tmp, subprocess.Popen(
        command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env={**os.environ, "TIDYC_COMPARE_TEMP": tmp},
    ) as proc:
        try:
            with track(proc.pid) as monitored:
                stdout = wait_for_worker(proc, monitored)
        except BaseException:
            if proc.poll() is None:
                proc.kill()
            raise
    if proc.returncode:
        raise RuntimeError("worker failed")
    return json.loads(stdout)


def compare(pairs, build):
    from report import summarize

    rows, error = [], None
    try:
        for index, side in enumerate(schedule(pairs), 1):
            name = "优化前" if side == "A" else "优化后"
            print(f"\n[{index}/{2*pairs}] {side} {name} · 扫描和分析中，请稍候…", flush=True)
            row = run_one(side)
            rows.append(row)
            print(f"  共 {row['total_ms']/1000:.2f} 秒 · 可执行 {row['executable_count']} 项"
                  f" · 预估 {row['reclaim_mb']:.1f} MiB", flush=True)
    except KeyboardInterrupt:
        error = "cancelled"
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired):
        error = "failed"
    return summarize(rows, pairs, error, build)


def main():
    from report import render
    parser = argparse.ArgumentParser(description="TidyC 扫描耗时对比")
    parser.add_argument("--pairs", type=int, default=2)
    parser.add_argument("--open", action="store_true", help="打开本地 HTML 报告")
    parser.add_argument("--worker", choices=("A", "B"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        # Do not launch PowerShell until the controller has attached the job.
        gate = sys.stdin.buffer.read(1)
        if not gate:
            return 1
        tempfile.tempdir = os.environ["TIDYC_COMPARE_TEMP"]
        print(json.dumps(measure(args.worker, gate == b"1")))
        return 0
    if os.name != "nt":
        print("此工具需要 Windows x64 和 Windows PowerShell。")
        return 1
    if not 1 <= args.pairs <= 30:
        parser.error("--pairs 应在 1 到 30 之间")

    print("TidyC  /  C 盘扫描对比\n")
    print(f"将顺序运行 {args.pairs * 2} 次。只扫描，不清理，不联网。按 Ctrl+C 可中止。")
    print("请关闭下载、同步等写盘任务。每次扫描可能需要数分钟。")
    try:
        build = json.loads((HERE / "build.json").read_text(encoding="utf-8"))
        folder = HERE.parent / "Results" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        folder.mkdir(parents=True)
    except (OSError, ValueError):
        print("请完整解压到可写目录，再双击 Start.cmd。")
        return 1
    data = compare(args.pairs, build)
    target = folder / "report.html"
    try:
        (folder / "summary.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        target.write_text(render(data), encoding="utf-8")
    except OSError:
        print("报告写入失败，请检查可用空间和目录权限。")
        return 1
    print("\n" + data["message"])
    if data["speedup"] is not None:
        print(f"中位耗时比 A/B = {data['speedup']:.3f}×，大于 1 表示优化版更快。")
    print(f"本地报告  {target}\n可反馈的汇总  {folder / 'summary.json'}")
    if args.open and data["status"] != "cancelled":
        try:
            os.startfile(str(target))
        except OSError:
            print("请手动打开报告。")
    return 0 if data["status"] == "ok" else 2


if __name__ == "__main__":
    sys.exit(main())
