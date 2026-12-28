<p align="center">
  <img src="assets/branding/tidyc-deluxe.png" alt="TidyC teddy bear mascot" width="160">
</p>

# TidyC

[![License: MIT](https://img.shields.io/github/license/kingdomwang55/TidyC?label=license)](LICENSE)
[![Latest release](https://img.shields.io/github/v/release/kingdomwang55/TidyC)](https://github.com/kingdomwang55/TidyC/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/kingdomwang55/TidyC/total)](https://github.com/kingdomwang55/TidyC/releases)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)](pyproject.toml)
![Platform: Windows](https://img.shields.io/badge/platform-Windows-0078D4)

简体中文 | [English](README.en.md)

> 开源 Windows C盘清理（C 盘清理）与 AI coding 工作站体检工具：默认只读、回收站删除、审计日志与硬件升级建议。

TidyC is an open-source, advisor-first Windows C drive cleanup and AI coding workstation doctor with a Textual TUI, dry-run-by-default CLI, audit logs, and hardware upgrade checks. See the [English README](README.en.md).

普通用户下载 Windows release 后，双击 `tidyc.exe` 即可进入 TUI。命令行入口是 `tidyc`，无参数时同样启动 TUI；高级用户仍可使用 `scan`、`analyze`、`doctor`、`clean`、`migrate` 等子命令。

## 项目定位

TidyC 的初衷很朴素：很多 Windows 电脑配置并不低，但一进入高强度 vibe coding / AI coding 场景，Cursor、VS Code、JetBrains、Chrome、Docker、WSL、包管理器和模型工具一起跑，机器就开始卡。新电脑又因为 AI 需求变得更贵，所以更现实的路径是先把手头设备诊断清楚：哪些是 C 盘空间和缓存问题，哪些是内存、硬盘、显卡、电源或系统设置瓶颈，哪些优化值得做，哪些硬件升级必须先核验。

这是一个 **advisor-first** 的本地工作站治理工具：默认只扫描、解释和生成计划，不会擅自删除。它包含两个核心方向：

- **Cleanup**：把 C 盘里可疑的大目录、缓存、日志、升级包、开发工具残留解释清楚，并给出带风险分级的操作计划。
- **Doctor**：评估当前电脑是否适合高强度 AI coding，给出软件优化、硬件升级优先级，以及购买内存、NVMe、显卡、电源前需要核验的证据。

默认行为：

- `scan` / `analyze` 只读，不修改系统。
- `doctor` 只读，不修改系统。
- `clean` 默认 dry-run，不加 `--execute` 不会删除。
- `low` / `medium` / `high` 风险项不会被 `clean -y --execute` 自动执行。
- LLM 默认关闭；不配置 API key 时不会联网，不会上传路径或目录结构。

## ✨ 核心设计：三层分析架构

不同于"写死路径等匹配"的传统清理工具，本工具采用**数据驱动 + 模式发现**：

```
扫描发现大目录（ground truth）
  ↓
1. 系统路径规则（Windows Temp/Prefetch 等通用系统路径）
  ↓
2. 应用签名检测器（JetBrains 旧版、npm/pip 缓存、浏览器多 Profile 扫描）
  ↓
3. 启发式模式匹配（任何 app 下名为 cache/temp/log/upgrade/backup 的子目录自动识别）
  ↓
4. LLM 兜底（对仍未匹配的大目录调用 AI 分析）
```

> **这意味着即使工具「不认识」你装的某个软件，只要它有 `cache`/`log`/`upgrade` 等通用命名的子目录，就会被自动发现。**

## ✨ 特性

- **数据驱动，不写死路径**：扫描 → 发现 → 按通用模式分类，不依赖"事先知道你装了腾讯系/Adobe 系"
- **安全优先**：默认 dry-run、删除走回收站（可恢复）、系统目录白名单、风险四级分级
- **工作站体检**：识别 AI coding 场景下的内存、C 盘、NVMe、Docker/WSL、浏览器和 IDE 负载瓶颈
- **升级前核验**：不会臆测 M.2 插槽、内存上限、显卡空间或电源功率；会提示查主板/整机手册
- **LLM 兜底**：完全陌生的超大目录可调 LLM 智能判断（可选，不配 key 则纯规则模式）
- **全流程可视化**：TUI 展示 清理、大文件、空间趋势和体检，CLI 使用 rich 美化扫描报告、清理建议、前后对比

## 📦 安装

从 [GitHub Releases](https://github.com/kingdomwang55/TidyC/releases/latest) 下载 `tidyc-<版本>-windows-x64.zip`，完整解压后双击 `tidyc.exe`。也可以从命令行启动。

```powershell
.\tidyc.exe          # 直接进入 TUI；双击 tidyc.exe 也是这个体验
.\tidyc.exe --help
.\tidyc.exe doctor
.\tidyc.exe scan
```

无需预先安装 Python。维护者可按 [release packaging](docs/release.md) 构建 zip。

如需对比扫描性能，单独下载同一发布页的 `TidyC-Scan-Compare-Windows-x64.zip`，完整解压后双击 `Start.cmd`。工具只读扫描四次，不执行清理。报告保存在 `Results` 下，反馈时只需提供 `summary.json`。

源码/开发安装：

```powershell
cd TidyC

# 推荐：隔离虚拟环境
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
tidyc                 # 启动 TUI
tidyc --help          # 查看命令行子命令
```

如果不使用虚拟环境，在 Windows 上建议安装到用户目录，避免写入系统 Python 的 `Scripts` 目录失败：

```powershell
python -m pip install --user -e .
& "$env:APPDATA\Python\Python310\Scripts\tidyc.exe" --help
```

如果只想用源码方式临时运行，也可以安装依赖：

```bash
python -m pip install -r requirements.txt
```

可选 LLM 增强（不配置则纯规则模式）：
```bash
# 复制配置
copy config.example.yaml config.yaml
# 编辑 config.yaml 填入 api_key，或设环境变量
set LLM_API_KEY=sk-xxxx
set LLM_BASE_URL=https://api.deepseek.com
set LLM_MODEL=deepseek-chat
```

兼容 OpenAI API 格式，支持 DeepSeek、通义千问、本地 Ollama 等。

## 🚀 使用

```bash
# 直接启动 TUI：包含 清理、大文件、空间趋势和体检四个页面
tidyc

# 0. AI coding 工作站体检：评估性能瓶颈和升级优先级
tidyc doctor

# 输出 JSON 报告，便于归档或发给大模型/他人 review
tidyc doctor --json > doctor-report.json

# 如果已配置 LLM，可让模型基于本机证据生成综合建议
tidyc doctor --with-llm

# 1. 扫描系统，查看占用报告
tidyc scan

# 查看支持的目标，按规则 ID 扫描常见默认目录
tidyc targets
tidyc scan --target user_temp --target maven_repository

# 只读查看大文件，默认筛选至少 500 MiB，支持 JSON
tidyc large-files
tidyc large-files --root D:/ --min-size 1024 --limit 50 --json

# 2. 扫描 + 分析，查看清理建议（dry-run，不执行）
tidyc analyze

# 输出 JSON 计划，便于审计、归档或接入其他工具
tidyc analyze --json > plan.json

# 同时保留人类可读报告，并把计划写入文件
tidyc analyze --plan-file plan.json

# 3. 交互式确认执行清理（默认 dry-run）
tidyc clean
# 真正执行：
tidyc clean --execute
# 真正执行前自动保存计划和审计日志；也可指定路径：
tidyc clean --execute --plan-file plans/today.json --audit-file audits/today.jsonl
# 尝试先创建 Windows 系统还原点：
tidyc clean --execute --restore-point

# 4. 迁移大目录到 D 盘
tidyc migrate                      # 列出候选
tidyc migrate --source "C:\..." --execute
tidyc migrate --source "C:\..." --execute --restore-point

# 5. 全流程一键运行
tidyc run --execute

# 6. 校验规则文件（贡献规则前必跑）
tidyc validate-rules

# 7. 启动 TUI 安全驾驶舱
tidyc tui
```

## 空间历史和增长分析

~~~powershell
tidyc --lang zh tui
tidyc --lang en tui
tidyc snapshot
tidyc growth --days 7
tidyc growth --days 30 --json
~~~

完整的命令行 scan 和清理页扫描成功后默认自动保存。定向扫描、大文件扫描和体检不生成快照。可在配置中设置 history.auto_save 为 false，只在点击“采集快照”或运行 snapshot 时采集。程序关闭后没有后台任务。

快照保存在用户目录下的 %LOCALAPPDATA%\TidyC\history，包含采集时间、C 盘容量和可用量、AppData 与部分系统缓存目录的完整路径及大小。文件仅在本地保存，不自动过期，可手动移除不需要的历史记录。分享 JSON 前请检查路径中是否有用户名。

趋势按最新快照回溯，比较范围内首尾两次测量，时间跨度达到 24 小时才计算日均变化。自动快照沿用扫描阈值，手动采集取消 AppData 大小门槛。只有两次均出现的目录才参与比较，路径重叠、权限限制等可能影响估算。目录变化不代表实际可释放空间。

## 🛡️ 安全机制

| 机制 | 说明 |
|------|------|
| **dry-run 默认** | 不加 `--execute` 只预览不删除 |
| **回收站删除** | 用 `send2trash`，删错可从回收站恢复 |
| **系统白名单** | `C:\Windows`、`Program Files`、`ProgramData` 等永不触碰 |
| **风险分级** | safe / low / medium / high；safe 仅表示可控清理命令，不等于零风险 |
| **操作日志** | 全程记录到 `cleanup.log` |
| **执行计划** | `clean` / `run` / `migrate --source` 执行前自动保存 JSON 计划 |
| **审计日志** | 执行后保存 JSONL，记录每个 action、结果、恢复提示 |
| **迁移可回滚** | 复制→校验→建链接→删原目录，任一步失败自动回滚 |
| **迁移前进程检查** | 规则可声明 `processes`，如 VS Code、微信、Docker、WSL 运行中会阻止迁移 |
| **系统还原点** | `--restore-point` 尝试调用 Windows `Checkpoint-Computer` |

用户临时目录默认只列出至少 24 小时未修改的普通文件。执行前复核清单，跳过新增、身份或时间发生变化的文件以及链接。其他目录仍按各自规则处理。计划和审计可能包含完整文件路径，对外分享前请脱敏。

Codex 和 Claude Code 日志、Maven、Gradle、NuGet 依赖及 Ollama、Hugging Face 模型目录仅报告占用。自定义存储位置可能不在扫描范围内。移入回收站的文件仍可能占用磁盘，请以可用空间净变化为准。

## 📄 计划文件

`analyze --json`、`analyze --plan-file`，以及执行命令的 `--plan-file` 会生成 JSON 计划，包含：

- `summary`：建议项数量、预计释放空间、风险分布、来源分布
- `scan`：本次扫描到的系统、磁盘、目录、进程摘要
- `actions`：每条建议的路径、大小、风险、动作、来源、说明

计划文件用于审计和复现分析结果。当前版本不会直接从计划文件执行清理；执行前仍会重新扫描，避免对过期路径做危险操作。

执行命令如果没有传 `--plan-file`，会自动写入：

- `plans/clean-plan-YYYYMMDD-HHMMSS.json`
- `plans/run-plan-YYYYMMDD-HHMMSS.json`
- `plans/migrate-plan-YYYYMMDD-HHMMSS.json`

## 🧾 审计日志与恢复线索

`clean`、`run`、`migrate --source` 会写 JSONL 审计日志。未指定 `--audit-file` 时自动写入：

- `audits/clean-audit-YYYYMMDD-HHMMSS.jsonl`
- `audits/run-audit-YYYYMMDD-HHMMSS.jsonl`
- `audits/migrate-audit-YYYYMMDD-HHMMSS.jsonl`

审计日志会记录：

- 执行前计划文件路径
- 每条 action 的成功、失败、跳过或 dry-run 结果
- 删除项的原始路径和“从回收站恢复”的提示
- 迁移成功后的 source link、target path 和手动 undo 提示
- 执行汇总

当前版本没有自动 `undo` 命令，但日志会保留恢复线索：

- 清理删除：打开 Windows 回收站，按审计日志中的 `original_path` / `original_paths` 恢复。
- 迁移恢复：关闭相关软件，删除 source 位置的符号链接，把 target 目录移动回 source。

详细恢复步骤见 [恢复指南 / Recovery guide](docs/recovery.md)。

默认输出位置：

- 从普通命令行运行时，`cleanup.log`、`plans/`、`audits/` 默认写入当前目录。
- 双击 `tidyc.exe` 或当前目录不可写/位于 Windows 系统目录时，默认写入 `%LOCALAPPDATA%\TidyC`。
- 可通过环境变量 `TIDYC_OUTPUT_DIR` 指定默认输出目录；显式传入 `--plan-file` / `--audit-file` 时优先使用参数路径。

## 🖥️ TUI

TUI 是普通用户的主入口。下载 release 后可双击 `tidyc.exe`，命令行也可以直接运行：

```bash
tidyc
tidyc tui
tidyc tui --min-size 200
tidyc tui --restore-point
```

按 `1` 到 `4` 切换页面，按 `L` 或点击右上角按钮切换中英文。首次启动参考系统语言，之后记住上次选择。切换语言会保留勾选和扫描结果。

1. **清理**　点名称查看原因、路径和风险。点方框或按空格勾选，按 `X` 预演，文件会保留。按 `Ctrl+X` 打开清理确认框，按 `Esc` 返回。按 `F2` 核对最近一次结果及计划、审计文件的位置。
2. **大文件**　按需只读扫描 C 盘，显示最大的 200 个匹配文件。按 `Esc` 可中途取消。结果不会加入清理计划。
3. **空间趋势**　比较最近一次采集往前 7、30 或 90 天的 C 盘用量和目录增减。采集会重新扫描，刷新只读本地记录。
4. **工作站体检**　按 `F5` 查看评分、瓶颈和优先建议。详情可滚动查看证据、预算、软硬件方案，支持保存 JSON 报告。

扫描结束后默认不勾选。按 `A` 只选安全项，按 `N` 清空。预计处理量按勾选项目计算。文件进入回收站后，C 盘可用空间可能不会立即增加，工具命令也可能无法撤销。

![Windows Terminal 实机清理页，使用模拟项目数据](assets/windows-2026-12-28/05-windows-terminal.png)

上图直接截自真实 Windows Terminal，不是 macOS 合成效果图。传统 conhost、80×24 缩放及打包 exe 的验证见 [Windows 实机界面验收](docs/windows-ui-acceptance-2026-12-28.md)。

- [界面设计说明](docs/tui-design.md)
- [首次使用与快捷键](docs/tui-user-guide.md)

## 🧯 系统还原点

真正执行前可加：

```bash
tidyc clean --execute --restore-point
tidyc run --execute --restore-point
tidyc migrate --source "C:\..." --execute --restore-point
```

这会尝试调用 Windows `Checkpoint-Computer`。它通常需要管理员权限，并且要求系统保护已启用。创建失败时工具会记录错误，但不会自动替你修改系统保护设置。

系统还原点由 Windows System Restore / VSS 管理，工具不能指定保存到哪个磁盘。它适合在系统设置、驱动、注册表或已安装程序异常时作为兜底回滚；如果只是误删清理项，优先按审计日志从 Windows 回收站恢复。完整步骤见 [恢复指南 / Recovery guide](docs/recovery.md)。

## 🔐 隐私与联网

- 默认纯本地运行，不联网。
- PowerShell 扫描结果只在本机进程内使用。
- 只有配置 `config.yaml` 或 `LLM_API_KEY` 后，LLM 兜底才会启用。
- 启用 LLM 前请确认你接受把目录路径、大小和有限子目录名发送给配置的模型服务。
- 建议开源使用时默认保持 LLM 关闭。

## 📁 项目结构

```
TidyC/
├── main.py                 # CLI 入口
├── config.example.yaml     # 配置模板
├── requirements.txt
├── core/
│   ├── scanner.py          # 扫描（调 PowerShell，JSON 走文件规避 GBK）
│   ├── analyzer.py         # 三层分析：规则 + 启发式 + LLM
│   ├── cleaner.py          # 清理执行（dry-run + 回收站）
│   ├── migrator.py         # 迁移（复制→校验→符号链接→回滚）
│   ├── reporter.py         # rich 美化报告
│   ├── safety.py           # 风险分级 + 白名单 + 日志
│   └── models.py           # 数据模型
├── llm/
│   ├── client.py           # OpenAI 兼容客户端（无 key 降级）
│   └── prompts.py          # prompt 模板
├── rules/
│   ├── safe_cleanup.yaml   # 系统路径规则（Windows Temp 等）
│   ├── app_signatures.yaml # 应用签名检测器（JetBrains/npm/浏览器）
│   ├── heuristic_patterns.yaml  # 通用模式（cache/temp/log/upgrade/backup）
│   └── migration_candidates.yaml  # 迁移候选建议
├── scripts/powershell/     # Windows 扫描引擎
│   ├── scan_system.ps1
│   └── scan_app.ps1
└── tests/
    └── test_rules.py       # 8 个单测
```

## 📝 扩展规则

规则 schema 文档见 [docs/rule-schema.md](docs/rule-schema.md)。

贡献规则建议流程：

1. 优先判断能否用 `heuristic_patterns.yaml` 的通用模式解决。
2. 特定软件才加入 `app_signatures.yaml` 或 `migration_candidates.yaml`。
3. 社区/实验性规则先放到 `rules/contrib/`。
4. 运行 `tidyc validate-rules`。
5. 涉及新检测器逻辑时补测试。

**添加通用模式**（推荐，对所有 app 生效）——编辑 `rules/heuristic_patterns.yaml`：
```yaml
- id: thumbnail_cache
  name: "缩略图缓存"
  name_regex: "^(?i).*(thumbcache|iconcache).*$"
  risk: low
  action: delete_contents
  suggestion: "缩略图缓存，通常可重建；清理前请确认"
```

**添加应用签名**（特定软件的特殊清理逻辑）——编辑 `rules/app_signatures.yaml`：
```yaml
- id: my_app_old_data
  name: "MyApp 旧数据"
  detector: path_exists
  path: "${LOCALAPPDATA}/MyApp/old_data"
  action: delete_dir
  risk: low
  suggestion: "MyApp 升级前的旧数据"
```

变量：`${LOCALAPPDATA}` `${APPDATA}` `${USERPROFILE}` `${WINDIR}` `${TEMP}`

## 已覆盖的软件 / 场景

| 类别 | 覆盖 |
|---|---|
| IDE / 编辑器 | JetBrains 旧版本、VS Code、Cursor |
| 浏览器 | Chrome、Edge、Brave、Firefox profile 缓存 |
| 聊天 / 协作 | 微信更新缓存、企业微信更新缓存、微信/企业微信迁移候选 |
| 容器 / Linux | Docker Desktop 迁移候选、WSL distro 迁移候选 |
| JS 包管理 | npm、pnpm |
| Python 包管理 | pip、uv、Poetry |
| Go | Go build cache、GOPATH 迁移候选 |
| Rust | Cargo registry/git cache、rustup downloads、Cargo/rustup 迁移候选 |

## ❓ 常见问题（FAQ）

**TidyC 能清理 C盘吗？和普通清理工具有什么区别？**

可以。TidyC 面向 Windows C盘清理场景，会扫描大目录、应用缓存、旧版本、日志和升级包，生成带风险分级的清理计划。它不是"一键删除"工具，而是 advisor-first：先解释每个目录是什么、为什么占空间，再决定是否执行；默认 dry-run，真正删除时走回收站并留下审计日志。

**清理会直接删除文件吗？安全吗？**

不会默认删除。不加 `--execute` 只生成计划；`clean -y --execute` 也不会自动执行 `low` / `medium` / `high` 风险项。删除使用 `send2trash` 进入回收站，系统目录有白名单保护，执行前会保存 JSON 计划，执行后写入 JSONL 审计日志。

**支持 Windows 11 吗？需要安装 Python 吗？**

支持 Windows 10 / 11（依赖 PowerShell）。普通用户下载 Windows release zip，解压后双击 `tidyc.exe` 即可，无需安装 Python；从源码运行需要 Python 3.10+。

**Doctor 能帮我判断 AI coding 工作站瓶颈吗？**

可以。`tidyc doctor` 会评估 Cursor、VS Code、JetBrains、Docker、WSL、浏览器、包管理器等在高强度 AI coding 下的负载，给出软件优化、内存 / NVMe / 显卡 / 电源升级优先级，以及购买前需要核验的主板、插槽和整机信息。

**怎么把 Docker Desktop、WSL、Cargo、Go 等大目录迁移到 D 盘？**

运行 `tidyc migrate` 查看迁移候选，确认后使用 `tidyc migrate --source "C:\..." --execute`。迁移流程是复制 → 校验 → 创建符号链接 → 失败回滚，并在迁移前检查相关进程是否运行；创建符号链接通常需要管理员权限。回滚步骤见 [恢复指南 / Recovery guide](docs/recovery.md)。

**使用 LLM 会联网吗？必须配置 API key 吗？**

LLM 默认关闭。不配置 `config.yaml` 或 `LLM_API_KEY` 时，TidyC 纯本地运行，不会上传路径或目录结构。启用后会把目录路径、大小和有限的子目录名发送给你配置的 OpenAI 兼容服务（DeepSeek、通义千问、Ollama 等）。

**误删或迁移失败怎么恢复？**

删除项会进入 Windows 回收站，可按审计日志中的 `original_path` 恢复；迁移项可按日志关闭软件、删除 source 符号链接并把 target 目录移回。详细步骤见 [恢复指南 / Recovery guide](docs/recovery.md)。执行前也可以加 `--restore-point` 尝试创建 Windows 系统还原点。

**计划文件、审计日志和 `cleanup.log` 保存在哪里？**

普通命令行运行时默认写入当前目录的 `plans/`、`audits/` 和 `cleanup.log`；双击 `tidyc.exe`、当前目录不可写或位于 Windows 系统目录时，默认写入 `%LOCALAPPDATA%\TidyC`。也可以用环境变量 `TIDYC_OUTPUT_DIR` 指定输出目录。

**如何贡献规则或反馈问题？**

规则 schema 见 [docs/rule-schema.md](docs/rule-schema.md)，贡献前请运行 `tidyc validate-rules`；欢迎在 [GitHub](https://github.com/kingdomwang55/TidyC) 提交 Issue 或 Pull Request。如果 TidyC 对你有帮助，欢迎 Star 和分享给更多 Windows 开发者。

## ⚠️ 注意

- 仅支持 Windows（依赖 PowerShell）
- 创建符号链接需管理员权限（迁移功能）
- 迁移前请关闭对应软件
- 首次使用建议先用 `scan` 和 `analyze` 预览，确认无误再 `--execute`
- `backup` / `bak` 等备份目录会被标为 `medium`，需要逐项确认
- 删除依赖 `send2trash` 进入回收站；依赖缺失时工具会拒绝删除，不会永久删除
- `--restore-point` 依赖 Windows 系统保护配置；失败时请手动创建还原点或继续使用 dry-run 计划审计

