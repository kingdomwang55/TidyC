"""Headless Textual benchmark with synthetic data. No scans or cleanup."""
import argparse
import asyncio
import os
import statistics
import sys
import tempfile
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from textual.widgets import DataTable
from core.models import CleanupAction, ScanResult
from tui.app import DiskCleanerTUI


async def measure(rows, count, dense=False):
    actions = [CleanupAction(f"Cache {i}", f"C:/Sample/{i}", 5, risk="safe", action="shell_cmd", cmd="echo sample") for i in range(rows)]
    app = DiskCleanerTUI(config={"language": "en", "history": {"auto_save": False}})
    with patch("tui.app.scan_system", return_value=ScanResult()), patch(
        "tui.app.RuleAnalyzer.analyze", return_value=actions
    ):
        async with app.run_test(size=(120, 38)) as pilot:
            await app.workers.wait_for_complete()
            await pilot.pause()
            table = app.query_one("#actions", DataTable)
            if dense:
                app.action_select_safe()
                assert len(app.state.selected) == rows
            table.move_cursor(row=rows // 2, animate=False)
            await pilot.pause()
            cpu, latency, frames, costs = [], [], [], []
            compositor = app.screen._compositor
            render = compositor.render_update

            def timed_render(*args, **kwargs):
                start = perf_counter()
                result = render(*args, **kwargs)
                if result is not None:
                    frames.append(perf_counter())
                    costs.append((frames[-1] - start) * 1000)
                return result

            compositor.render_update = timed_render
            for i in range(count + 3):
                ready = asyncio.Event()
                start = perf_counter()
                app.action_toggle()
                elapsed = perf_counter() - start
                app.call_after_refresh(ready.set)
                await asyncio.wait_for(ready.wait(), 10)
                if i >= 3:
                    cpu.append(elapsed * 1000)
                    latency.append((perf_counter() - start) * 1000)
            compositor.render_update = render
            print(f"rows={rows} dense={dense} samples={count} cursor={table.cursor_row} updates={len(frames)}")
            intervals = [(b - a) * 1000 for a, b in zip(frames, frames[1:])]
            for name, values in (("handler", cpu), ("through refresh", latency),
                                 ("compositor", costs), ("frame interval", intervals)):
                if len(values) < 2:
                    continue
                p95 = statistics.quantiles(values, n=100, method="inclusive")[94]
                print(f"{name} ms: median={statistics.median(values):.2f} p95={p95:.2f} max={max(values):.2f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=5000)
    parser.add_argument("--count", type=int, default=50)
    parser.add_argument("--dense", action="store_true", help="Start with all safe rows selected")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, LOCALAPPDATA=folder):
        asyncio.run(measure(args.rows, args.count, args.dense))
