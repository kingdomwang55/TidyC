# Workstation Doctor

`tidyc doctor` evaluates whether the current Windows machine is suitable for
intensive AI coding and what to optimize before buying a new PC.

## Why this exists / 为什么做这个

TidyC started from a common Windows developer problem: the machine is not
obviously low-end, but intensive AI coding still feels laggy once Cursor or VS
Code, JetBrains IDEs, Chrome, Docker, WSL, package managers, and build tools run
together. Buying a new AI-era PC can be expensive, so the first useful step is a
local, evidence-based assessment of the current machine.

TidyC 的 Doctor 不是跑分工具，也不是硬件销售建议。它的目标是帮用户判断：
当前电脑还有哪些低成本优化空间，哪些瓶颈值得升级，购买内存、NVMe SSD、
独立显卡或电源之前还需要查哪些主板/整机资料。

## Goals

- Identify likely bottlenecks for Cursor/VS Code, JetBrains IDEs, Chrome,
  Docker, WSL, package managers, and local build workloads.
- Separate software fixes from hardware upgrade decisions.
- Give a prioritized plan for extending the useful life of the current machine.
- Avoid claiming hardware upgrade support that cannot be proven locally.

## Evidence collected

- Machine manufacturer/model, baseboard, BIOS summary.
- CPU model, physical cores, logical processors.
- Memory total/free, memory slots used/total, reported maximum memory, module
  details.
- Physical disks, logical disks, rough SSD/NVMe detection.
- GPU names and VRAM when Windows reports it.
- Page file current/peak usage.
- Active power plan and Windows visual effects mode.
- Top memory processes.
- Development workload traces such as Docker, WSL packages, JetBrains, VS Code,
  Cursor, npm, pnpm, pip, uv, and Go caches.

## Conservative hardware rules

The tool may say:

- memory appears upgradeable when Windows reports free memory slots;
- memory may be replace-upgradeable when slots are full but reported max memory
  exceeds installed memory;
- NVMe is already present when Windows reports an NVMe disk;
- M.2 PCIe NVMe support must be confirmed from the motherboard/laptop manual
  when no NVMe disk is currently detected;
- GPU upgrades require separate checks for PCIe slot, case clearance, PSU wattage,
  and power connectors.

The tool must not invent:

- empty M.2 slots;
- PSU wattage;
- GPU clearance;
- exact maximum memory when firmware does not report it;
- laptop upgradeability when memory may be soldered.

## Command

```powershell
tidyc
tidyc doctor
tidyc doctor --json > doctor-report.json
tidyc doctor --with-llm
```

`tidyc` without arguments opens the TUI, where the Doctor tab shows the same
workstation assessment in a lower-friction interface.

`--with-llm` is optional and uses the configured OpenAI-compatible provider. The
local rule-based report is always generated first; the LLM only summarizes from
that evidence.

## Report experience

The report is designed to be actionable before it is exhaustive:

- `findings`: bottlenecks and supporting evidence.
- `priority_plan`: the next steps to try first.
- `budget_plan`: a rough ladder from 0-cost software tuning to hardware spend.
- `verification_needed`: items that require manufacturer/manual confirmation
  before buying parts.
- `not_recommended`: tempting actions that are not a good first move for the
  detected situation.
- `software_plan` and `upgrade_plan`: detailed remediation lists used by the CLI
  and TUI.

The TUI Doctor tab shows the same structure so users can make decisions without
opening the JSON report.
