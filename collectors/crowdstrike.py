"""CrowdStrike 采集器 —— HTML 列表页抓取。

crowdstrike.com/en-us/blog/ 列表页按分类展示最新文章。每篇文章含
标题、链接、日期（格式多样）。正文需抓取文章页提取。
"""

from __future__ import annotations

import re
import logging
from datetime import datetime
from urllib.parse import urljoin
from typing import Optional

import config
from .base import BaseCollector, Article, parse_date, to_date

logger = logging.getLogger(__name__)

try:
    from bs4 import BeautifulSoup, Tag
except Exception:  # pragma: no cover
    BeautifulSoup = None
    Tag = object

# 文章链接 /en-us/blog/<slug>/
_ARTICLE_HREF = re.compile(r"^/en-us/blog/[^/?#]+/?$")
# 排除导航/分类前缀链接
_EXCLUDE = re.compile(r"/en-us/blog/(featured|recent|videos|categories|category\.|author\.|page\.)")
# 日期匹配（支持 "Aug 20, 2026"、"August 17, 2026"、"08/17/26"）
_DATE_RE = re.compile(
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?"
    r"|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
    r"\s+\d{1,2},\s+\d{4}"
    r"|\d{1,2}/\d{1,2}/\d{2,4}",
    re.IGNORECASE,
)


class CrowdStrikeCollector(BaseCollector):
    name = "crowdstrike"
    BASE = "https://www.crowdstrike.com"

    # 采集入口页（主页 + recent-articles + 各分类页）
    _ENTRY_PAGES = [
        "/en-us/blog/",
        "/en-us/blog/recent-articles/",
        "/en-us/blog/category.ai-machine-learning/",
        "/en-us/blog/category.cloud-security/",
        "/en-us/blog/category.counter-adversary-operations/",
        "/en-us/blog/category.endpoint-protection/",
        "/en-us/blog/category.engineering-and-technology/",
        "/en-us/blog/category.executive-viewpoint/",
        "/en-us/blog/category.exposure-management/",
        "/en-us/blog/category.from-the-front-lines/",
        "/en-us/blog/category.identity-protection/",
        "/en-us/blog/category.observability-and-log-management/",
        "/en-us/blog/category.public-sector/",
        "/en-us/blog/category.securing-ai/",
        "/en-us/blog/category.data-security/",
    ]

    def get_article_list(self) -> list[Article]:
        seen: set[str] = set()
        articles: list[Article] = []

        for path in self._ENTRY_PAGES:
            url = urljoin(self.BASE, path)
            soup = self.get_soup(url)
            if soup is None:
                logger.warning("[crowdstrike] 无法获取 %s", url)
                continue

            for article in self._parse_articles(soup):
                if article.url in seen:
                    continue
                seen.add(article.url)
                articles.append(article)
            self._delay()

        cutoff = to_date(config.SINCE_DATE)
        filtered = [
            a for a in articles
            if a.published_date and (d := to_date(a.published_date)) is not None and d >= cutoff
        ]
        logger.info("[crowdstrike] 获取到 %d 篇文章 (日期限制:%s)", len(filtered), config.SINCE_DATE)
        return filtered

    def _parse_articles(self, soup) -> list[Article]:
        """从列表页解析所有文章。"""
        if BeautifulSoup is None:
            return []
        results: list[Article] = []
        seen_local: set[str] = set()

        for a in soup.find_all("a", href=True):
            href = a["href"]
            if not _ARTICLE_HREF.match(href) or _EXCLUDE.search(href):
                continue
            full_url = urljoin(self.BASE, href)
            if full_url in seen_local:
                continue
            seen_local.add(full_url)

            title = self._extract_title(a)
            date_str, category = self._extract_meta(a)
            published = parse_date(date_str) or ""

            if title and len(title) > 5:
                results.append(Article(
                    url=full_url,
                    title=title,
                    site=self.name,
                    published_date=published,
                    original_tags=[category] if category else [],
                    collected_at=datetime.now().isoformat(timespec="seconds"),
                ))
        return results

    def _extract_title(self, card) -> str:
        """从链接元素中提取纯标题，去除日期等噪声。"""
        for tag_name in ("h1", "h2", "h3", "h4", "h5", "h6"):
            heading = card.find(tag_name)
            if heading:
                return heading.get_text(" ", strip=True)
        full = card.get_text(" ", strip=True)
        full = _DATE_RE.sub("", full)
        return full.strip()

    def _extract_meta(self, card) -> tuple[str, str]:
        """从链接元素及其父容器中提取日期与分类。"""
        container = card
        for _ in range(8):
            if container is None:
                break
            parent = getattr(container, "parent", None)
            if parent is None:
                break
            container = parent
            text = container.get_text(" ", strip=True)
            m = _DATE_RE.search(text)
            if m:
                date_str = m.group(0)
                # 提取分类名称（日期前后的短文本）
                category = ""
                for span in container.find_all(["span", "div", "p"], string=True):
                    val = span.get_text(strip=True)
                    if val and 2 < len(val) < 40 and not _DATE_RE.match(val):
                        if not any(c.isdigit() for c in val[:3]):
                            category = val
                            break
                return date_str, category
        return "", ""

    def extract_article(self, article: Article) -> Article:
        soup = self.get_soup(article.url)
        if soup is None:
            return article
        article.content = self.extract_text(soup)
        # 从 meta 标签提取准确发布日期
        for meta in soup.find_all("meta"):
            prop = meta.get("property", "") or meta.get("name", "")
            content = meta.get("content", "")
            if content and any(k in prop.lower() for k in
                               ["article:published_time", "og:updated_time",
                                "datepublished", "publishdate"]):
                parsed = parse_date(content)
                if parsed:
                    article.published_date = parsed
                    break
        # 补充作者
        if not article.author:
            meta = soup.find("meta", attrs={"name": "author"})
            if meta:
                article.author = meta.get("content", "")
        if not article.summary:
            desc = soup.find("meta", attrs={"name": "description"})
            if desc:
                article.summary = desc.get("content", "")
        return article
