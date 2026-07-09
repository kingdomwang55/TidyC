"""LLM prompt 模板。"""

ANALYZE_DIRECTORY_PROMPT = """你是一个 Windows 磁盘清理专家。判断以下目录是否可以安全清理/删除。

目录信息：
- 名称: {name}
- 路径: {path}
- 大小: {size_mb:.0f} MB
- 子项示例: {children}

判断标准：
1. 这是哪个软件的数据目录？（根据路径和名称推断）
2. 该目录是缓存/临时数据（可删），还是用户数据/配置（不可删）？
3. 删除后软件能否自动重建？是否会丢失用户数据？

返回严格的 JSON，格式如下：
{{
  "risk": "safe|low|medium|high|skip",
  "action": "delete_dir|delete_contents|skip",
  "suggestion": "中文说明，包括软件名和清理影响",
  "confidence": "high|medium|low"
}}

风险等级说明：
- safe: 纯缓存/临时文件，删除零风险
- low: 旧版本残留、升级包，删除不影响当前使用
- medium: 可能含部分配置，删除后需重新登录/设置
- high: 含用户数据（聊天记录、文档、项目），不应自动删
- skip: 无法判断或属于系统关键目录

注意：若路径包含 system32、Windows、Program Files 等系统目录，risk 必须为 high 或 skip。
只返回 JSON，不要其他文字。"""


SUMMARIZE_REPORT_PROMPT = """以下是 Windows C 盘扫描结果摘要。请用中文给出：
1. 主要空间占用分析（哪些是合理的，哪些可清理）
2. 优先清理建议（按收益排序）
3. 潜在风险点

扫描摘要：
{summary}

请简洁输出，分点说明。"""
