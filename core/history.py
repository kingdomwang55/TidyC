"""Local, timestamped disk measurements. Never persist file lists or process data."""
from __future__ import annotations

import json
import math
import ntpath
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from .paths import user_data_root


def _number(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def _validate(data):
    if not isinstance(data, dict) or data.get("schema") != 1:
        raise ValueError("Invalid snapshot format")
    stamp = datetime.fromisoformat(data["timestamp"])
    if stamp.tzinfo is None:
        raise ValueError("Missing time zone")
    free, total = data["free_gib"], data["total_gib"]
    if not _number(total) or not _number(free) or not total or free > total:
        raise ValueError("Invalid C: measurement")
    sizes = data["directories"]
    if not isinstance(sizes, dict) or not all(p and _number(v) for p, v in sizes.items()):
        raise ValueError("Invalid directory measurements")
    return stamp.astimezone(timezone.utc)


def capture(scan, now=None):
    disk = next((d for d in scan.disks if d.drive.upper() == "C:"), None)
    if scan.scan_error or not disk:
        raise ValueError(scan.scan_error or "Missing C: measurement")
    sizes = {}
    for entry in (*scan.appdata_local, *scan.appdata_roaming, *scan.windows_cache):
        path = ntpath.normpath(entry.path)
        if path.upper().startswith("C:\\") and _number(entry.size_mb):
            sizes.setdefault(ntpath.normcase(path), entry.size_mb)
    snapshot = dict(schema=1, timestamp=(now or datetime.now(timezone.utc)).isoformat(),
                    total_gib=disk.total_gb, free_gib=disk.free_gb, directories=sizes)
    _validate(snapshot)
    return snapshot


def save(scan, now=None):
    data = capture(scan, now)
    folder = user_data_root() / "history"
    folder.mkdir(exist_ok=True)
    name = datetime.fromisoformat(data["timestamp"]).strftime("%Y%m%d-%H%M%S-%f")
    target = folder / f"disk-{name}-{uuid4().hex}.json"
    temp = tempfile.NamedTemporaryFile(dir=folder, mode="w", encoding="utf-8", delete=False)
    try:
        with temp:
            json.dump(data, temp, ensure_ascii=False, allow_nan=False)
        os.replace(temp.name, target)
    except BaseException:
        Path(temp.name).unlink(missing_ok=True)
        raise
    return target


def growth(days=7):
    """Compare the oldest and newest samples inside the requested window."""
    folder = user_data_root(create=False) / "history"
    samples, invalid = [], 0
    try:
        paths = list(folder.iterdir())
    except FileNotFoundError:
        paths = []
    for path in paths:
        if not path.match("disk-*.json") or not path.is_file() or path.is_symlink():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            samples.append((_validate(data), data))
        except (ValueError, TypeError, KeyError, OverflowError, FileNotFoundError):
            invalid += 1
    samples.sort(key=lambda pair: pair[0])
    if samples:
        start = samples[-1][0] - timedelta(days=days)
        samples = [pair for pair in samples if pair[0] >= start]
    trend = []
    for stamp, sample in samples:
        trend.append(dict(timestamp=stamp.astimezone().isoformat(), free_gib=sample["free_gib"],
                          used_gib=round(sample["total_gib"] - sample["free_gib"], 3)))
    result = dict(days=days, invalid=invalid, trend=trend, changes=[], unmatched=0,
                  used_delta_gib=None, free_delta_gib=None, daily_gib=None)
    if len(samples) < 2:
        return result
    elapsed = (samples[-1][0] - samples[0][0]).total_seconds()
    result["used_delta_gib"] = round(trend[-1]["used_gib"] - trend[0]["used_gib"], 3)
    result["free_delta_gib"] = round(trend[-1]["free_gib"] - trend[0]["free_gib"], 3)
    if elapsed >= 86400:
        result["daily_gib"] = round(result["used_delta_gib"] * 86400 / elapsed, 3)
    before, after = samples[0][1]["directories"], samples[-1][1]["directories"]
    result["unmatched"] = len(before.keys() ^ after.keys())
    for path in before.keys() & after.keys():
        delta = round(after[path] - before[path], 2)
        if delta:
            result["changes"].append(dict(path=path, before_mib=before[path],
                                          after_mib=after[path], delta_mib=delta))
    result["changes"].sort(key=lambda row: (-row["delta_mib"], row["path"]))
    return result


def sparkline(points, width=40):
    """Sample evenly by scan index. Keep the first and last points."""
    if len(points) < 2:
        return ""
    if len(points) > width:
        points = [points[round(i * (len(points) - 1) / (width - 1))] for i in range(width)]
    used = [p["used_gib"] for p in points]
    low, high = min(used), max(used)
    if high == low:
        return "─" * len(used)
    return "".join("▁▂▃▄▅▆▇█"[round(7 * (value - low) / (high - low))] for value in used)


def summary(report, lang):
    zh = lang == "zh"
    points = report["trend"]
    if not points:
        return "还没有快照，请先保存一次扫描。" if zh else "No snapshots yet. Save a scan first."
    if len(points) == 1:
        return ("当前时间范围只有一次快照，请稍后再次采集。" if zh else
                "One snapshot in this window. Capture another later.")
    used, free, daily = report["used_delta_gib"], report["free_delta_gib"], report["daily_gib"]
    span = " → ".join(p["timestamp"][:16].replace("T", " ") for p in (points[0], points[-1]))
    rate = "" if daily is None else (f" · 日均 {daily:+.2f} GiB" if zh else f" · {daily:+.2f} GiB/day")
    return span + (f" · 已用 {used:+.2f} GiB · 可用 {free:+.2f} GiB" if zh else
                   f" · Used {used:+.2f} GiB · Free {free:+.2f} GiB") + rate
