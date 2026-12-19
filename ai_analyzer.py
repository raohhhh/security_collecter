"""AI 分析器 —— 调用阿里百炼 GLM-5.2 大模型对文章进行分析。

分析流程（两步合一）：
1. 判断文章是否匹配标签库中的类型；
2. 匹配则输出详细分析（攻击事件背景/时间线/攻击原理/攻击详情/攻击特征等）；
   不匹配则输出文章实际类型。

输出以 JSON 解析后回填到 Article 字段。
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime
from typing import Optional

import requests

import config
import tag_matcher
from collectors.base import Article

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "你是一位网络安全与通信领域的技术分析专家，擅长分析移动通信安全、"
    "信令安全、核心网安全、主机安全、后量子密码、AI 安全等技术博客文章。"
    "你需要对给定文章进行标签匹配判断和深度分析。"
    "请始终以合法的 JSON 格式回复，不要输出 JSON 以外的内容。"
)

USER_TEMPLATE = """## 标签库（需要匹配的文章类型）
{tag_lib}

## 待分析文章
- 标题：{title}
- 原始标签：{tags}
- 发布日期：{date}
- 正文内容：
{content}

## 分析要求
请判断该文章是否匹配上述标签库中的某个或多个类型，并按如下 JSON 格式输出：

如果匹配标签库：
{{
  "title_cn": "将原标题翻译为中文，保持技术术语准确",
  "is_matched": true,
  "matched_tags": ["匹配的子标签，如 5G安全、信令攻击 等"],
  "analysis": "详细分析，请包含以下方面（有则详述，无则省略）：\\n- 攻击事件背景\\n- 时间线\\n- 攻击原理\\n- 攻击详情\\n- 攻击特征"
}}

如果不匹配标签库：
{{
  "title_cn": "将原标题翻译为中文，保持技术术语准确",
  "is_matched": false,
  "matched_tags": [],
  "analysis": "",
  "article_type": "该文章的实际类型/主题描述"
}}

注意：matched_tags 只能从上述标签库各类别冒号后的子标签中选择，使用子标签原名。请以中文输出分析内容。"""


class AIAnalyzer:
    """大模型文章分析器。"""

    def __init__(self):
        self.api_key = config.API_KEY
        self.api_url = config.API_URL
        self.model = config.MODEL_NAME
        self.temperature = config.TEMPERATURE

    def is_available(self) -> bool:
        """检查 API Key 是否已正确配置。"""
        return self.api_key and not self.api_key.startswith("sk-xxxx")

    def analyze(self, article: Article) -> Article:
        """对单篇文章执行 AI 分析，回填分析结果。"""
        if not self.is_available():
            logger.warning("API Key 未配置，跳过 AI 分析: %s", article.title)
            article.ai_analysis = "（未配置 API Key，跳过分析）"
            return article

        content = self._truncate(article.content or article.summary)
        if not content:
            logger.warning("文章无正文内容，跳过: %s", article.title)
            article.ai_analysis = "（无正文内容）"
            return article

        prompt = USER_TEMPLATE.format(
            tag_lib=tag_matcher.tag_library_text(),
            title=article.title,
            tags=", ".join(article.original_tags) if article.original_tags else "无",
            date=article.published_date or "未知",
            content=content,
        )

        raw = self._call_api(prompt)
        if raw is None:
            article.ai_analysis = "（API 调用失败）"
            return article

        result = self._parse_response(raw)
        if result is None:
            # 解析失败，将原始文本作为分析内容
            article.ai_analysis = raw
            return article

        article.is_matched = result.get("is_matched", False)
        article.matched_tags = tag_matcher.parse_model_tags(
            result.get("matched_tags", [])
        )
        article.ai_analysis = result.get("analysis", "")
        article.article_type = result.get("article_type", "")
        title_cn = result.get("title_cn", "")
        if title_cn:
            article.title_cn = title_cn
        article.analyzed = True
        article.analyzed_at = datetime.now().isoformat(timespec="seconds")
        return article

    def _truncate(self, text: str) -> str:
        if len(text) <= config.MAX_CONTENT_CHARS:
            return text
        return text[: config.MAX_CONTENT_CHARS] + "\n...(内容已截断)"

    def _call_api(self, user_prompt: str) -> Optional[str]:
        """调用 GLM-5.2 API，返回模型回复文本。"""
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": self.temperature,
            "stream": False,
        }

        for attempt in range(1, config.API_MAX_RETRIES + 1):
            try:
                resp = requests.post(
                    self.api_url,
                    headers=headers,
                    json=payload,
                    timeout=config.API_TIMEOUT,
                )
                if resp.status_code != 200:
                    logger.warning(
                        "API 返回 %d (第%d次): %s",
                        resp.status_code, attempt, resp.text[:300],
                    )
                    time.sleep(3 * attempt)
                    continue
                data = resp.json()
                return data["choices"][0]["message"]["content"]
            except (requests.RequestException, KeyError, ValueError) as exc:
                logger.warning("API 调用异常 (第%d次): %s", attempt, exc)
                time.sleep(3 * attempt)

        logger.error("API 调用最终失败")
        return None

    @staticmethod
    def _parse_response(raw: str) -> Optional[dict]:
        """从模型回复中解析 JSON。"""
        if not raw:
            return None
        # 去除可能的 markdown 代码块标记
        text = raw.strip()
        if text.startswith("```"):
            text = text.split("\n", 1)[-1] if "\n" in text else text
            if text.endswith("```"):
                text = text[:-3]
            text = text.strip()
        # 尝试直接解析
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass
        # 尝试提取首个 {...} 块
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            try:
                return json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                pass
        logger.warning("无法从模型回复解析 JSON: %s", raw[:200])
        return None
