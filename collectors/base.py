"""采集器基类与 Article 数据结构。

各站点采集器继承 BaseCollector，实现 get_article_list() 和 extract_article() 两个方法。
通用工具：HTTP 请求、HTML 解析、正文提取、日期解析。
"""

from __future__ import annotations

import re
import time
import html
import logging
from dataclasses import dataclass, field, asdict
from datetime import datetime, date
from typing import Optional

import requests
from bs4 import BeautifulSoup

import config
import tag_matcher

logger = logging.getLogger(__name__)

# 常见日期格式，逐步尝试解析
_DATE_FORMATS = [
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d",
    "%B %d, %Y",      # August 23, 2026
    "%b %d, %Y",      # Aug 23, 2026
    "%d %B %Y",       # 23 August 2026
    "%d %b %Y",
    "%m/%d/%y",       # 08/17/26
    "%m/%d/%Y",
    "%Y/%m/%d",
    "%d-%m-%Y",
    "%d.%m.%Y",
]


@dataclass
class Article:
    """单篇文章的完整数据。"""

    url: str = ""
    title: str = ""                   # 原文标题（英文）
    title_cn: str = ""                # 中文标题（AI 翻译）
    site: str = ""
    author: str = ""
    published_date: str = ""          # ISO 格式 yyyy-mm-dd
    original_tags: list[str] = field(default_factory=list)
    summary: str = ""                # 文章摘要
    content: str = ""                # 正文纯文本
    image_url: str = ""
    # AI 分析结果
    matched_tags: list[str] = field(default_factory=list)
    is_matched: bool = False
    ai_analysis: str = ""
    article_type: str = ""           # 不匹配时输出的实际类型
    analyzed: bool = False
    analyzed_at: str = ""
    collected_at: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Article":
        valid = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        if '核心网网元' in (valid.get('matched_tags') or []):
            valid['matched_tags'] = list(dict.fromkeys(
                '核心网安全' if tag == '核心网网元' else tag for tag in valid['matched_tags']
            ))
        return cls(**valid)

    @property
    def id(self) -> str:
        """以 URL 作为唯一标识。"""
        return self.url

    @property
    def file_id(self) -> str:
        """生成唯一文件名 ID：站点__URL片段__日期。

        同一篇文章多次收集会产生相同文件名，从而覆盖而非重复。
        """
        from urllib.parse import urlparse
        import hashlib

        path = urlparse(self.url).path.strip("/")
        # 取 URL 路径最后一段作为 slug
        slug = path.split("/")[-1] if path else ""
        # 清理非法文件名字符，仅保留字母数字和 - _ .
        slug = re.sub(r"[^a-zA-Z0-9._-]", "-", slug).strip("-")
        if not slug:
            slug = hashlib.md5(self.url.encode()).hexdigest()[:12]
        # 截断避免文件名过长
        slug = slug[:80]
        date_str = self.published_date or "nodate"
        return f"{self.site}__{slug}__{date_str}"

    @property
    def tag_groups(self) -> dict[str, list[str]]:
        return tag_matcher.group_tags(self.matched_tags)

    @property
    def report_path(self) -> str:
        if not re.fullmatch(r'[A-Za-z0-9_-]+', self.site):
            raise ValueError(f'Invalid report site: {self.site!r}')
        return f'{self.site}/{self.file_id}.html'


def parse_date(raw: str) -> Optional[str]:
    """将各种格式的日期字符串解析为 ISO yyyy-mm-dd。"""
    if not raw:
        return None
    raw = raw.strip()
    # RFC 822 / RSS 日期，如 "Mon, 24 Aug 2026 10:00:00 +0000"
    m = re.match(
        r"\w{3},\s*(\d{1,2}\s+\w{3}\s+\d{4})", raw
    )
    if m:
        raw = m.group(1)
    # ISO 带时区，如 2026-08-24T10:00:00+00:00
    m = re.match(r"(\d{4}-\d{2}-\d{2})T", raw)
    if m:
        return m.group(1)
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(raw, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    logger.debug("无法解析日期: %r", raw)
    return None


def to_date(raw: str) -> Optional[date]:
    """将日期字符串解析为 date 对象，用于正确的大小比较。

    字符串比较在非零填充日期时会出错，例如
    "2023-9-30" > "2023-12-30"（字符串比较结果为 True，实际应为 False）。
    转为 date 对象后可正确比较。
    """
    iso = parse_date(raw)
    if iso:
        try:
            return date.fromisoformat(iso)
        except ValueError:
            return None
    return None


class BaseCollector:
    """站点采集器基类。"""

    name: str = "base"

    def __init__(self, site_cfg: dict):
        self.cfg = site_cfg
        self.url: str = site_cfg.get("url", "")
        self.session = requests.Session()
        self.session.headers.update(config.REQUEST_HEADERS)

    # ---- HTTP 工具 ----
    def fetch(self, url: str, **kwargs) -> Optional[str]:
        """发起 GET 请求，返回响应文本；失败返回 None。"""
        kwargs.setdefault("timeout", config.REQUEST_TIMEOUT)
        for attempt in range(1, config.API_MAX_RETRIES + 1):
            try:
                resp = self.session.get(url, **kwargs)
                resp.raise_for_status()
                return resp.text
            except requests.RequestException as exc:
                logger.warning(
                    "[%s] 请求失败 %s (第%d次): %s",
                    self.name, url, attempt, exc,
                )
                time.sleep(2 * attempt)
        logger.error("[%s] 请求最终失败: %s", self.name, url)
        return None

    def fetch_json(self, url: str, **kwargs) -> Optional[object]:
        """发起 GET 请求，返回解析后的 JSON。"""
        kwargs.setdefault("timeout", config.REQUEST_TIMEOUT)
        for attempt in range(1, config.API_MAX_RETRIES + 1):
            try:
                resp = self.session.get(url, **kwargs)
                resp.raise_for_status()
                return resp.json()
            except (requests.RequestException, ValueError) as exc:
                logger.warning(
                    "[%s] JSON 请求失败 %s (第%d次): %s",
                    self.name, url, attempt, exc,
                )
                time.sleep(2 * attempt)
        return None

    def get_soup(self, url: str, **kwargs) -> Optional[BeautifulSoup]:
        """请求并解析 HTML 为 BeautifulSoup。"""
        text = self.fetch(url, **kwargs)
        if text is None:
            return None
        try:
            return BeautifulSoup(text, "lxml")
        except Exception:
            return BeautifulSoup(text, "html.parser")

    # ---- 正文提取工具 ----
    @staticmethod
    def extract_text(soup: BeautifulSoup) -> str:
        """从 BeautifulSoup 提取正文纯文本。

        策略：优先取 article/main/content 容器；否则取 body；
        移除导航/页脚/脚本/样式等噪声；按段落拼接。
        """
        for selector in ("article", "main", '[role="main"]', ".post-content",
                         ".article-content", ".entry-content", ".rich-text",
                         ".blog-post-content", "#content"):
            container = soup.select_one(selector)
            if container and len(container.get_text(strip=True)) > 200:
                soup = container
                break
        # 移除噪声元素
        for tag in soup.find_all(
            ["script", "style", "nav", "footer", "header", "aside", "form"]
        ):
            tag.decompose()
        paragraphs = []
        for el in soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6", "p", "li"]):
            text = el.get_text(" ", strip=True)
            if text:
                paragraphs.append(text)
        return "\n".join(paragraphs)

    @staticmethod
    def clean_title(raw: str) -> str:
        """清理标题中的 HTML 标签与多余空白。"""
        if not raw:
            return ""
        return html.unescape(re.sub(r"<[^>]+>", "", raw)).strip()

    # ---- 抽象接口 ----
    def get_article_list(self) -> list[Article]:
        """获取本站 2025 年至今的文章列表（含标题/URL/日期/原始标签）。"""
        raise NotImplementedError

    def iter_articles(self):
        yield from self.get_article_list()

    def extract_article(self, article: Article) -> Article:
        """抓取并填充单篇文章的正文、作者、摘要等详细信息。"""
        raise NotImplementedError

    @staticmethod
    def _delay():
        time.sleep(config.FETCH_DELAY)
