"""Aggregate complete A/B pairs and render a self-contained, path-free report."""
from html import escape
from statistics import median

TIMES = {"total_ms": "合计耗时", "scan_ms": "系统扫描", "rules_ms": "规则分析"}
RESOURCES = {"cpu_ms": "CPU 时间", "peak_mib": "峰值提交内存", "read_mib": "读取量", "write_mib": "写入量"}
CHECKS = {"actions": "清理动作", "files": "候选文件", "directories": "目录统计"}
MESSAGES = {
    "ok": "每组清理动作、文件身份和目录统计均一致。",
    "different": "检测到结果差异，耗时仅供参考。请暂停下载和同步后重测。",
    "failed": "测试未完成。请检查解压是否完整、C 盘和 PowerShell 是否可用，或扫描是否超时。",
    "cancelled": "测试未完成。已中止，未执行清理。",
}


def summarize(rows, pairs, error=None, build=None):
    differences = []
    faster = 0
    if len(rows) != 2*pairs:
        error = error or "failed"
    for i in range(0, len(rows)-1, 2):
        a, b = rows[i:i+2]
        if {a["side"], b["side"]} != {"A", "B"}:
            error = "failed"
        if a["side"] == "B":
            a, b = b, a
        faster += b["total_ms"] < a["total_ms"]
        changed = [k for k in CHECKS if a["checks"][k] != b["checks"][k]]
        if "actions" not in changed and any(a[k] != b[k] for k in (
                "action_count", "candidate_count", "executable_count", "reclaim_mb")):
            changed.append("actions")
        if changed:
            differences.append(dict(pair=i//2+1, fields=changed))
    status = error or ("different" if differences else "ok")
    medians = {}
    for side in "AB":
        samples = [row for row in rows if row["side"] == side]
        metrics = {k: median(r[k] for r in samples) if samples else None for k in TIMES}
        for k in RESOURCES:
            values = [(r["resources"] or {}).get(k) for r in samples]
            metrics[k] = median(values) if values and None not in values else None
        medians[side] = metrics
    a, b = medians["A"], medians["B"]
    increases = [k for k in RESOURCES if a[k] is not None and b[k] is not None and b[k] > a[k]]
    speedup = a["total_ms"] / b["total_ms"] if status == "ok" and b["total_ms"] else None
    return dict(schema=1, build=build or {}, status=status, message=MESSAGES[status],
                pairs=pairs, medians=medians, increases=increases, speedup=speedup,
                faster_pairs=faster if status == "ok" else None,
                differences=differences, samples=[{k: v for k, v in r.items() if k != "checks"} for r in rows])


def number(x):
    return f"{x:,.2f}" if x is not None else "—"


def render(data):
    a, b = data["medians"]["A"], data["medians"]["B"]
    ratio = data["speedup"]
    if ratio is None:
        title = "暂不判定提速"
    else:
        title = f"{ratio:.3f}× · 中位耗时比"
    note = "；".join(f"第 {d['pair']} 组差异 · " + "、".join(CHECKS[k] for k in d["fields"])
                    for d in data["differences"])
    if ratio is not None:
        seconds = (a["total_ms"] - b["total_ms"]) / 1000
        effect = "减少" if seconds > 0 else "增加" if seconds < 0 else "变化"
        note = (f"<p>优化后中位耗时{effect} {abs(seconds):.2f} 秒，"
                f"{data['pairs']} 组中有 {data['faster_pairs']} 组更快。</p>")
        if 0 < data["faster_pairs"] < data["pairs"]:
            note += "<p>各组结果有波动，建议在电脑空闲时增加测试次数。</p>"
    if data["increases"]:
        note += "<p>优化后中位数增加 · " + "、".join(RESOURCES[k] for k in data["increases"]) + "</p>"
    if any(a[k] is None or b[k] is None for k in RESOURCES):
        note += "<p>部分进程组数据不可用。缺失项以 — 显示，不能判断资源是否持平。</p>"

    metrics = ""
    for key, label in {**TIMES, **RESOURCES}.items():
        unit = "ms" if key.endswith("_ms") else "MiB"
        diff = "—" if None in (a[key], b[key]) else f"{b[key]-a[key]:+,.2f}"
        metrics += (f"<tr><td>{label} ({unit})</td><td>{number(a[key])}</td>"
                    f"<td>{number(b[key])}</td><td>{diff}</td></tr>")
    rows = ""
    for i, r in enumerate(data["samples"], 1):
        rows += (f"<tr><td>{i} · {r['side']}</td><td>{number(r['scan_ms'])}</td>"
                 f"<td>{number(r['rules_ms'])}</td><td>{number(r['total_ms'])}</td>"
                 f"<td>{r['executable_count']} / {r['action_count']}</td>"
                 f"<td>{r['candidate_count']}</td><td>{number(r['reclaim_mb'])}</td></tr>")
    info = data["build"]
    version = escape(str(info.get("baseline", ""))[:8] + " / " + str(info.get("candidate", ""))[:12])
    return f"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>TidyC · C 盘扫描对比</title>
<style>
:root {{color-scheme:light dark;--bg:#f5f7fa;--ink:#192233;--card:white;--rule:#d8e0e9;--muted:#48586e;--accent:#007363}}
@media(prefers-color-scheme:dark){{:root{{--bg:#12161b;--ink:#edf2fa;--card:#1b222c;--rule:#37414e;--muted:#b1bdce;--accent:#62d5ba}}}}
body{{font:16px/1.6 'Segoe UI','Microsoft YaHei',sans-serif;margin:4vh auto;padding:0 4vw;max-width:960px;background:var(--bg);color:var(--ink)}}
h1{{font-size:clamp(26px,5vw,42px);margin:12px 0}} h2{{font-size:19px;margin:32px 0 10px}}
header,b{{color:var(--accent)}} header{{font-weight:bold}} p{{margin:8px 0}}
small{{display:block;margin-top:12px;color:var(--muted)}}
section{{overflow:auto;border:1px solid var(--rule);border-radius:14px;background:var(--card)}}
table{{border-collapse:collapse;font-variant-numeric:tabular-nums;white-space:nowrap;width:100%;font-size:15px}}
td,th{{text-align:right;padding:10px 16px}}tr+tr td{{border-top:1px solid var(--rule)}}
th{{color:var(--muted)}}td:first-child,th:first-child{{text-align:left}}td:nth-child(3){{font-weight:600}}
</style>
<header>TidyC　/　C 盘扫描对比　·　只读</header>
<h1>{title}</h1><p>{data["message"]}</p>{note}
<small>A 为优化前，B 为优化后。版本标识 {version}。已测 {len(data["samples"])} / {2*data["pairs"]} 次。
中位耗时比为 A ÷ B，大于 1 表示优化后更快。结果不同或测试中断时不计算比值。</small>
<h2>每个版本的中位数</h2>
<section><table><tr><th>指标</th><th>A 优化前</th><th>B 优化后</th><th>B − A</th></tr>{metrics}</table></section>
<small>耗时从发起系统扫描到返回清理动作。资源数据包含 Python 和 PowerShell，内存为进程组峰值提交量，
I/O 为进程计数，不能等同于物理磁盘读写。少量样本不代表长期表现。</small>
<h2>逐次结果</h2>
<section><table><tr><th>顺序</th><th>扫描 ms</th><th>规则 ms</th><th>总计 ms</th>
<th>可执行 / 全部</th><th>候选文件</th><th>预估 MiB</th></tr>{rows}</table></section>
<small>每相邻两次为一组。候选文件仅计明确列出文件身份的规则，目录类动作不会展开。预估值仅包含可执行动作。
默认阈值 50 MiB，不含深扫、远程模型、界面、历史写入和实际清理。文件随时可能变化，差异不一定由代码引起。</small>
</html>"""
