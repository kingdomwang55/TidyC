"""Headless Textual benchmark with synthetic data. No scans or cleanup."""
import argparse
import asyncio
import os
import statistics
import sys
import tempfile
from pathlib import Path
from time import perf_counter, process_time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from textual.widgets import DataTable
from core.models import CleanupAction, ScanResult
from tui.app import DiskCleanerTUI


async def measure(rows, count, dense=False, language=False):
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
            interact = app.action_language if language else app.action_toggle
            handlers, latency, cpu, frames, costs = [], [], [], [], []
            compositor = app.screen._compositor
            render = compositor.render_update

            def timed_render(*args, **kwargs):
                start = perf_counter()
                result = render(*args, **kwargs)
                if result is not None:
                    frames.append(perf_counter())
                    costs.append((frames[-1] - start) * 1000)
                return result

            with patch.object(compositor, "render_update", timed_render):
                for i in range(count + 3):
                    ready = asyncio.Event()
                    cpu_start = process_time()
                    start = perf_counter()
                    interact()
                    elapsed = perf_counter() - start
                    app.call_after_refresh(ready.set)
                    await asyncio.wait_for(ready.wait(), 10)
                    if i >= 3:
                        latency.append((perf_counter() - start) * 1000)
                        cpu.append((process_time() - cpu_start) * 1000)
                        handlers.append(elapsed * 1000)
            # Drain any queued row events before tearing down the screen.
            # This happens after sampling and restores the default renderer.
            await pilot.pause()
            if language:
                assert table.cursor_row == rows // 2 and table.row_count == rows
                assert len(app.state.selected) == (rows if dense else 0)
                print("action=language")
            print(f"rows={rows} dense={dense} samples={count} cursor={table.cursor_row} updates={len(frames)}")
            intervals = [(b - a) * 1000 for a, b in zip(frames, frames[1:])]
            for name, values in (("handler", handlers), ("through refresh", latency),
                                 ("process CPU", cpu), ("compositor", costs), ("frame interval", intervals)):
                if len(values) < 2:
                    continue
                p95 = statistics.quantiles(values, n=100, method="inclusive")[94]
                print(f"{name} ms: median={statistics.median(values):.2f} p95={p95:.2f} max={max(values):.2f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=5000)
    parser.add_argument("--count", type=int, default=50)
    parser.add_argument("--dense", action="store_true", help="Start with all safe rows selected")
    parser.add_argument("--language", action="store_true", help="Switch languages instead of toggling a row")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, LOCALAPPDATA=folder):
        asyncio.run(measure(args.rows, args.count, args.dense, args.language))
