"""LLM 客户端：兼容 OpenAI API 格式（DeepSeek/通义/Ollama/本地均可用）。

无 API key 时优雅降级：所有方法返回空结果，工具退化为纯规则模式。
"""
from __future__ import annotations

import json
import os
import sys
from typing import Optional

from .prompts import ANALYZE_DIRECTORY_PROMPT


class LLMClient:
    """OpenAI 兼容的 LLM 客户端。"""

    def __init__(self, config: Optional[dict] = None):
        config = config or {}
        self.api_key = config.get("api_key") or os.environ.get("LLM_API_KEY", "")
        self.base_url = config.get("base_url") or os.environ.get("LLM_BASE_URL", "")
        self.model = config.get("model") or os.environ.get("LLM_MODEL", "deepseek-chat")
        self.enabled = bool(self.api_key)

        self._client = None
        if self.enabled:
            try:
                from openai import OpenAI
                self._client = OpenAI(api_key=self.api_key, base_url=self.base_url or None)
            except ImportError:
                self.enabled = False

    def analyze_directory(self, path: str, size_mb: float, name: str,
                          children: str = "") -> Optional[dict]:
        """让 LLM 分析一个目录是否可清理，返回 dict 或 None。"""
        if not self.enabled:
            return None

        prompt = ANALYZE_DIRECTORY_PROMPT.format(
            name=name, path=path, size_mb=size_mb, children=children or "(未列举)",
        )
        text = self._chat(prompt)
        if not text:
            return None

        # 提取 JSON（兼容前后多余文字）
        try:
            # 尝试直接解析
            return json.loads(text)
        except json.JSONDecodeError:
            # 尝试提取 {...} 片段
            start = text.find("{")
            end = text.rfind("}") + 1
            if start >= 0 and end > start:
                try:
                    return json.loads(text[start:end])
                except json.JSONDecodeError:
                    pass
        return None

    def summarize(self, summary: str) -> Optional[str]:
        """让 LLM 总结扫描报告。"""
        if not self.enabled:
            return None
        from .prompts import SUMMARIZE_REPORT_PROMPT
        return self._chat(SUMMARIZE_REPORT_PROMPT.format(summary=summary))

    def _chat(self, prompt: str) -> Optional[str]:
        """调用 chat completions。"""
        if not self._client:
            return None
        try:
            resp = self._client.chat.completions.create(
                model=self.model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.1,
                max_tokens=512,
            )
            return resp.choices[0].message.content.strip()
        except Exception as e:
            print(f"[!] LLM 调用失败: {e}", file=sys.stderr)
            return None
