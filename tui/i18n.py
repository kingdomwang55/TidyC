"""Display labels only. Actions, findings, plans and audit codes stay unchanged."""
import re

LABELS = {
    "safe": "安全", "low": "低", "medium": "中", "high": "高", "critical": "严重", "info": "提示",
    "rule": "规则", "heuristic": "模式识别", "llm": "模型建议",
    "delete_contents": "清理内容", "delete_dir": "移除目录", "shell_cmd": "工具命令",
    "skip": "仅查看", "migrate": "迁移", "memory": "内存", "storage": "存储",
    "hardware": "硬件", "software": "软件", "developer_load": "开发负载",
    "performance": "性能", "general": "通用", "upgrade": "升级", "cpu": "处理器", "gpu": "显卡",
}
BUTTONS = {
    "btn_rescan": ("重新扫描", "Rescan"), "btn_select": ("选择", "Select"),
    "btn_safe": ("选安全项", "Select safe"), "btn_deselect": ("取消选择", "Deselect"),
    "btn_clear": ("清空选择", "Clear"), "btn_dry": ("预演", "Dry run"),
    "btn_exec": ("执行", "Execute"), "btn_doctor": ("运行体检", "Run doctor"),
    "btn_doctor_save": ("保存 JSON", "Save JSON"), "btn_open_cleanup": ("进入清理", "Open cleanup"),
    "large-start": ("扫描大文件", "Scan large files"), "large-cancel": ("取消扫描", "Cancel scan"),
    "history-save": ("采集快照", "Capture"), "history-reload": ("刷新历史", "Refresh"),
    "history-week": ("7 天", "7 days"), "history-month": ("30 天", "30 days"),
    "history-quarter": ("90 天", "90 days"),
}
COMPACT = {
    "btn_rescan": ("扫描", "Scan"), "btn_select": ("选中", "Select"),
    "btn_safe": ("安全项", "Safe"), "btn_deselect": ("取消", "Unpick"),
    "btn_clear": ("清空", "Clear"), "btn_dry": ("预演", "DryRun"),
    "btn_exec": ("执行", "Run"), "history-week": ("7天", "7d"),
    "history-month": ("30天", "30d"), "history-quarter": ("90天", "90d"),
    "history-save": ("采集", "Save"), "history-reload": ("刷新", "Load"),
    "btn_doctor": ("体检", "Check"), "btn_doctor_save": ("保存", "Save"),
    "btn_open_cleanup": ("清理", "Cleanup"), "large-start": ("扫描", "Scan"),
    "large-cancel": ("取消", "Cancel"),
}
TABS = {"cleanup-tab": ("清理", "Cleanup"), "large-tab": ("大文件", "Large files"),
        "history-tab": ("空间趋势", "Disk history"), "doctor-tab": ("工作站体检", "Doctor")}
COLUMNS = {
    "actions": ("选中 风险 大小 操作 来源 名称 说明", "Sel Risk Size Action Source Name Reason"),
    "large-results": ("MiB 类型 文件名 建议 最近修改 完整路径", "MiB Type File Advice Modified Path"),
    "history-data": ("采集时间 已用GiB 可用GiB 较上次GiB", "Time Used(GiB) Free(GiB) ΔUsed(GiB)"),
    "history-growth": ("变化MiB 期初MiB 期末MiB 目录", "ΔMiB Start(MiB) End(MiB) Directory"),
    "doctor-findings": ("级别 类别 发现 依据", "Severity Category Title Evidence"),
}
FILE_LABELS = {
    "虚拟磁盘": ("Virtual disk", "Review Docker, WSL or VM storage settings. Do not delete directly."),
    "模型": ("Model", "Consider download costs and moving the model."),
    "数据或备份": ("Data or backup", "Check ownership and copies. Keep the original."),
    "系统组件": ("System", "Keep this file. Check it with system tools."),
    "版本库或同步数据": ("Repository or sync", "Check history and sync scope before making changes."),
    "诊断资料": ("Diagnostics", "Check for active writes and troubleshooting needs."),
    "待核实": ("Unknown", "Check the file in its application."),
}
NAMES = {
    "user_temp": "User temporary files", "windows_temp": "Windows temporary files",
    "windows_update_cache": "Windows Update cache", "prefetch": "Windows Prefetch",
    "winre_agent": "Windows recovery updates", "error_reports": "Windows error reports",
    "thumbnail_cache": "Thumbnail cache", "jetbrains_backup": "IDE upgrade backup",
    "vscode_cached_vsix": "VS Code extension installers", "cursor_cached_vsix": "Cursor extension installers",
    "vscode_extensions": "VS Code extensions", "cursor_extensions": "Cursor extensions",
    "wechat_update_cache": "WeChat update cache", "wxwork_update_cache": "WeCom update cache",
    "codex_logs": "Codex logs", "claude_debug": "Claude Code debug logs",
    "maven_repository": "Maven local repository", "gradle_caches": "Gradle caches",
    "nuget_packages": "NuGet packages", "ollama_models": "Ollama models",
    "huggingface_hub": "Hugging Face Hub", "app_cache": "Application cache",
    "app_temp": "Temporary data", "app_logs": "Application logs", "crash_reports": "Crash reports",
    "upgrade_cache": "Upgrade cache", "backup_dir": "Backup folder",
}


def action_text(action, lang):
    if lang == "zh" or action.source == "llm":
        return action.name, action.suggestion
    key = action.rule_id or ""
    name = NAMES.get(key, key.replace("_", " ") or action.name)
    if key == "jetbrains_old_versions":
        name = action.name.split(" (")[0]
        hint = ("Recently active. Keep this version." if action.action == "skip" else
                "Older IDE version. Check that it is no longer in use.")
    elif key == "browser_caches":
        name = action.name.removesuffix(" 缓存") + " cache"
        hint = "Close the browser first. Cached pages may need to reload."
    elif action.candidates is not None:
        days = re.search(r"至少 (\d+) 天", action.suggestion)
        hint = f"{len(action.candidates)} files at least {days[1] if days else 1} days old. Changed files are skipped."
        if "无法读取" in action.suggestion:
            hint += " Some entries could not be read."
    elif key == "user_temp":
        hint = "Unable to inspect this folder. Check access and links."
    elif key in ("vscode_extensions", "cursor_extensions"):
        hint = "Installed extensions. Keep them or review migration options."
    elif key in ("codex_logs", "claude_debug"):
        hint = "Review only. Preserve debugging evidence, sessions and settings."
    elif key in ("ollama_models", "huggingface_hub"):
        hint = "Review model references and download cost. Consider moving active models."
    elif key in ("uv_cache", "poetry_cache", "cargo_registry_cache", "cargo_git_cache", "rustup_downloads", "pnpm_store"):
        hint = "Dependencies may need downloading again. Keep them if working offline."
    elif key in ("cursor_cached_vsix", "vscode_cached_vsix"):
        hint = "Downloaded installers, separate from installed extensions."
    elif action.action == "skip":
        hint = "Review only. Check dependencies, backups and download costs before moving data."
    elif action.action == "shell_cmd":
        hint = f"Tool command (may be irreversible): {action.cmd}"
    elif key in ("backup_dir", "jetbrains_backup"):
        hint = "May contain backups. Verify a second copy before removal."
    else:
        hint = "Review the path and close the application. Keep offline data and active projects."
    return name, hint


DOCTOR = {
    "内存明显不足": "Insufficient RAM",
    "优先升级到 32 GB；如果要同时跑 Docker/WSL/多个 IDE，建议 64 GB。": "Consider 32 GB, or 64 GB for concurrent Docker, WSL and IDE workloads.",
    "内存可能是主要瓶颈": "RAM may be the main bottleneck",
    "优先评估升级到 32 GB；重度容器和本地模型用户可考虑 64 GB。": "Check whether 32 GB is supported. Consider 64 GB for containers or local models.",
    "内存容量基本够用": "Adequate RAM",
    "除非经常运行本地模型或多套容器，内存不是第一升级优先级。": "Prioritize other upgrades unless running local models or multiple containers.",
    "当前可用内存偏低": "Low available memory",
    "排查常驻进程、浏览器标签和 Docker/WSL；必要时重启后复测。": "Check background processes, browser tabs and Docker or WSL. Retest after a restart.",
    "内存仍有空插槽": "Unused memory slots",
    "升级内存可行性较高；购买前确认 DDR 代际、频率、单条容量和兼容列表。": "Verify DDR generation, speed, capacity and compatibility before buying.",
    "内存插槽已满但可能可替换升级": "All slots occupied",
    "需要替换现有内存条；确认设备是否板载内存和最大单条容量。": "Check for soldered RAM and per-slot limits before replacing modules.",
    "系统盘空间已经影响开发体验": "Low system drive space",
    "优先清理/迁移开发缓存、Docker/WSL 数据和 IDE 缓存；保持至少 50-100 GB 余量。": "Review developer caches and Docker, WSL and IDE data. Aim for 50–100 GB free.",
    "系统盘余量偏紧": "Limited system drive headroom",
    "建议保持 15%-20% 空闲空间，避免索引、构建缓存和页面文件受影响。": "Keep 15–20% free for indexing, build caches and paging.",
    "未检测到 NVMe 磁盘。": "No NVMe drive detected.",
    "未能识别物理磁盘类型。": "Physical drive type unknown.",
    "未确认使用 NVMe SSD": "NVMe storage unconfirmed",
    "如果主板/笔记本支持 M.2 PCIe NVMe，把系统盘和开发工作区迁到 NVMe 会明显改善索引、依赖安装和构建体验。": "If the machine supports PCIe NVMe, consider moving Windows and projects to it.",
    "已检测到 NVMe SSD": "NVMe SSD detected",
    "系统中存在 NVMe 磁盘。": "NVMe storage present.",
    "优先确认系统盘、项目目录、Docker/WSL 数据是否放在 NVMe 上。": "Check whether Windows, projects and Docker or WSL data use NVMe.",
    "页面文件峰值偏高": "High peak page file usage",
    "这通常意味着内存压力真实存在；优先加内存，并把页面文件放在 SSD/NVMe。": "Check memory pressure and consider more RAM and an SSD for paging.",
    "CPU 并发能力偏弱": "Limited CPU parallelism",
    "多 IDE、构建、Docker 和浏览器并行时会吃紧；优先优化后台进程，硬件升级需结合整机平台。": "Reduce background workloads before considering a platform upgrade.",
    "未识别到可用 GPU": "GPU unavailable",
    "未检测到显卡信息。": "No graphics adapter information.",
    "云端 AI coding 通常不需要独显；只有本地跑大模型/图形任务时再评估 GPU、电源和机箱空间。": "Cloud tools rarely need a dedicated GPU. Check power and space for local workloads.",
    "GPU 不是默认优先升级项": "GPU upgrade is a lower priority",
    "检测到显卡。": "Graphics adapter detected.",
    "如果主要使用云端模型，优先升级内存和 NVMe；本地模型再评估显存、电源功率和 PCIe 空间。": "Prioritize RAM and NVMe for cloud models. Check VRAM, power and PCIe for local models.",
    "电源计划可能偏保守": "Conservative power plan",
    "台式机或插电使用时可考虑高性能/卓越性能；笔记本需权衡温度和续航。": "Consider a higher performance plan on AC power. Check heat and battery life.",
    "视觉效果已偏性能优先": "Performance-oriented visual effects",
    "Windows 视觉效果设置为最佳性能。": "Windows is set for best performance.",
    "这类优化对卡顿有帮助，但不能替代内存和磁盘瓶颈治理。": "Check RAM and storage if responsiveness remains poor.",
    "检测到重型开发负载痕迹": "Heavy developer workloads detected",
    "这些数据会放大内存、磁盘 IO 和 C 盘空间压力；建议结合 clean/migrate 管理缓存和大目录。": "Review large development directories and move caches where appropriate.",
    "当前内存占用 Top 进程": "Top memory consumers",
    "如果卡顿复现时这些进程持续占用靠前，优先定位浏览器、IDE、Docker/WSL 和杀毒扫描。": "Check browser, IDE, container and antivirus activity during slowdowns.",
    "适合高强度 AI coding，主要做日常维护即可": "Ready for heavy AI coding. Maintain regularly.",
    "基本可用，但存在一两个明显瓶颈": "Usable with a few bottlenecks.",
    "能用但会频繁卡顿，建议按优先级升级/优化": "Frequent slowdowns likely. Address the top findings first.",
    "不适合高强度 AI coding，优先处理硬件瓶颈": "Address hardware constraints before intensive AI coding.",
    "优先加内存到 32 GB：检测到空闲内存插槽，升级成本通常较低。": "Check the available slots for a possible upgrade to 32 GB.",
    "优先评估内存升级到 32 GB：可能需要替换现有内存或确认是否板载。": "Check whether a 32 GB upgrade requires replacements or is limited by soldered RAM.",
    "确认主板/整机是否支持 M.2 PCIe NVMe；若支持，优先把系统盘/项目目录迁到 NVMe SSD。": "Verify M.2 PCIe NVMe support before moving Windows and projects.",
    "扩容或迁移系统盘数据：为 C 盘保留至少 50-100 GB 可用空间。": "Move data or expand storage to leave 50–100 GB free on C:.",
    "显卡不是默认优先项：只有本地跑大模型/图形任务时，再评估显存、电源功率、机箱空间和 PCIe 插槽。": "For local AI or graphics workloads, verify VRAM, PSU, case and PCIe space.",
    "先释放 C 盘空间：用 tidyc tui/analyze 逐项审核，优先处理缓存、升级包、Docker/WSL/IDE 数据。": "Review caches, installers and Docker, WSL and IDE data with tidyc analyze.",
    "再确认内存升级：目标至少 32 GB；如果常开 Docker/WSL、多 IDE 或本地模型，按 64 GB 评估。": "Check support for 32 GB or 64 GB for multiple IDEs, containers or local models.",
    "确认是否能上 NVMe：不要只凭扫描结论购买硬盘，先查整机/主板规格和现有硬盘占位。": "Verify the motherboard and available slots before buying an NVMe drive.",
    "复测卡顿现场：打开任务管理器观察内存、磁盘活动时间和 Top 进程，确认瓶颈是否稳定复现。": "Use Task Manager to check memory, disk activity and top processes during slowdowns.",
    "当前硬件不急着升级：先治理启动项、后台进程、开发缓存和电源/视觉效果设置。": "Review startup apps, caches, power settings and visual effects before upgrading.",
    "先保存本次 doctor JSON，等卡顿复现时再次运行，对比内存、磁盘和进程变化。": "Save the doctor JSON and compare memory, disk and process data during a slowdown.",
    "查厂商规格确认内存代际、最大容量、是否板载、空槽数量和推荐组合": "Check vendor RAM specifications, limits, soldered modules, slots and combinations",
    "扫描未拿到可靠内存插槽信息；升级前需要用厂商规格页或 CPU-Z/HWiNFO 复核。": "Verify slot information with vendor specifications or a hardware utility.",
    "查厂商/主板规格确认是否有 M.2 插槽、是否支持 PCIe NVMe、长度规格和是否已被占用": "Check M.2 slots, supported lengths, PCIe NVMe compatibility and occupancy",
    "如果考虑独显，先确认机箱空间、PCIe 插槽、电源额定功率和供电接口；云端 AI coding 通常不用优先加显卡。": "Verify case space, PCIe slots, PSU rating and connectors before adding a GPU.",
    "扫描未识别 GPU；只有本地跑大模型或图形任务时，才需要继续核对独显升级条件。": "Confirm GPU requirements only for local models or graphics workloads.",
    "不建议一键删除所有 safe 项；safe 代表风险较低，仍应看路径、软件和用途后再执行。": "Review paths and purpose even for low-risk actions.",
    "不建议在未确认厂商规格前购买内存、NVMe 或显卡；扫描结果只能提示方向，不能替代兼容性确认。": "Verify compatibility with the vendor before buying RAM, NVMe storage or a GPU.",
    "不建议先升级显卡来解决云端 AI coding 卡顿；内存和系统盘 IO 通常更关键。": "Check RAM and disk I/O before buying a GPU for cloud coding.",
    "不建议把项目、Docker/WSL 数据长期放在慢速或空间紧张的系统盘上。": "Avoid keeping projects, Docker or WSL on a slow or nearly full system drive.",
    "0 成本：清理/迁移缓存，减少启动项，关闭不必要常驻软件，保留高性能电源和最佳性能视觉效果。": "Free · Review caches, startup apps, background software, power and visual effects.",
    "低到中成本：优先把内存补到 32 GB；重度 Docker/WSL/本地模型再考虑 64 GB。": "Low to moderate · Consider 32 GB RAM or 64 GB for heavy workloads.",
    "中成本：确认支持后加装/更换 NVMe SSD，把系统、项目、包缓存、Docker/WSL 数据放到高速盘。": "Moderate · Verify compatibility, then consider NVMe for Windows and development data.",
    "高成本：只有确认 CPU 平台过旧或需要本地模型/图形计算时，再评估整机、显卡和电源升级。": "High · Consider a new machine, GPU or PSU only for confirmed platform limitations.",
    "先运行 tidyc analyze/tui 审核 C 盘缓存、升级包和开发工具残留。": "Review caches, upgrade packages and developer files with tidyc analyze.",
    "关闭不必要启动项和常驻进程，复测卡顿时的 Top 进程。": "Disable unnecessary startup apps and check top processes during slowdowns.",
    "保持 Windows 视觉效果偏性能优先；插电使用时考虑高性能电源计划。": "Favor performance in visual effects and consider a high performance plan on AC.",
    "重点治理 Docker/WSL/JetBrains/Cursor/VS Code 的缓存和数据目录，必要时迁移到非系统盘或 NVMe。": "Review Docker, WSL, JetBrains, Cursor and VS Code data. Consider a second drive or NVMe."
}


def doctor_text(text, lang):
    if lang == "zh":
        return text
    if text in DOCTOR:
        return DOCTOR[text]
    for prefix in ("查厂商规格确认", "查厂商/主板规格"):
        if text.startswith(prefix):
            base = next(k for k in DOCTOR if k.startswith(prefix))
            return DOCTOR[base] + text[len(base):].replace("（当前识别：", " (").replace("）", ")").replace("。", ".")
    if text.startswith(("当前内存", "扫描时可用内存", "插槽 ", "检测到内存插槽", "CPU 为", "C 盘剩余", "页面文件峰值")):
        for src, dst in (
            ("当前内存 ", "Installed RAM: "), ("扫描时可用内存约 ", "Available RAM: "),
            ("，低于高强度 AI coding 的最低舒适线。", ", below the recommended baseline."),
            ("。Cursor/浏览器/IDE/Docker/WSL 并行时容易触发换页。", ". Concurrent IDEs, browsers and containers may cause paging."),
            ("检测到内存插槽 ", "RAM slots: "), ("插槽 ", "Slots: "), (" 已使用", " used"),
            ("，系统报告最大支持约 ", ", reported maximum "), ("CPU 为 ", ""),
            (" 核 / ", " cores / "), (" 线程", " threads"), ("C 盘剩余 ", "C: free "),
            ("，使用率 ", ", used "), ("页面文件峰值约 ", "Peak paging: "), ("。", "."),
        ):
            text = text.replace(src, dst)
    return text.replace("、", ", ")
