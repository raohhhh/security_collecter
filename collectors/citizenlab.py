"""Citizen Lab 采集器 —— RSS 分页 + Sitemap 逐篇提取真实发布日期。

citizenlab.ca 有两类内容：
1. 博客文章（根路径）—— 主 RSS feed (/feed)，支持分页
2. 研究报告（/research/ 路径）—— 不在 RSS 中，用 research-sitemap.xml 获取所有 URL

/reports/ 页面通过 JS 动态加载（REST API 被封锁），无法直接抓取。
sitemap 的 <lastmod> 是最后修改日期（不可靠，老文章可能被批量修改），
因此必须逐篇抓取文章页，从 research-single__meta-date-published 提取真实发布日期，
再按 SINCE_DATE 过滤。
"""

from __future__ import annotations

import re
import logging
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import Optional
from urllib.parse import urlparse
from xml.etree import ElementTree as ET

import config
from .base import BaseCollector, Article, parse_date, to_date
from datetime import date as date_type

logger = logging.getLogger(__name__)

try:
    import feedparser
except ImportError:  # pragma: no cover
    feedparser = None

try:
    from bs4 import BeautifulSoup
except ImportError:  # pragma: no cover
    BeautifulSoup = None

_DATE_TEXT_RE = re.compile(
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?"
    r"|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
    r"\s+\d{1,2},?\s*\d{4}",
    re.IGNORECASE,
)

_SITEMAP_NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}


class CitizenLabCollector(BaseCollector):
    name = "citizenlab"
    FEED_URL = "https://citizenlab.ca/feed"
    RESEARCH_SITEMAP = "https://citizenlab.ca/research-sitemap.xml"

    def get_article_list(self) -> list[Article]:
        seen: set[str] = set()
        articles: list[Article] = []
        cutoff = to_date(config.SINCE_DATE)

        # 1. 主 RSS feed 分页（博客文章，根路径）
        if feedparser:
            for page in range(1, 15):
                feed = feedparser.parse(f"{self.FEED_URL}/?paged={page}")
                if not feed.entries:
                    break
                stop = False
                for entry in feed.entries:
                    link = entry.get("link", "")
                    if not link or link in seen:
                        continue
                    seen.add(link)
                    published = self._parse_entry_date(entry)
                    if published and (pd := to_date(published)) is not None and pd < cutoff:
                        stop = True
                        continue
                    if not published:
                        continue
                    tags = [t.get("term", "") for t in entry.get("tags", []) if t.get("term")]
                    articles.append(Article(
                        url=link,
                        title=entry.get("title", ""),
                        site=self.name,
                        author=entry.get("author", ""),
                        published_date=published,
                        original_tags=tags,
                        summary=(entry.get("summary", "") or "")[:500],
                        collected_at=datetime.now().isoformat(timespec="seconds"),
                    ))
                logger.info("[citizenlab] RSS 第 %d 页: %d 条", page, len(feed.entries))
                if stop:
                    break
                self._delay()

        # 2. Research Sitemap：逐篇抓取提取真实发布日期
        research = self._get_research_articles(seen, cutoff)
        articles.extend(research)

        logger.info("[citizenlab] 获取到 %d 篇文章 (>=%s)", len(articles), cutoff)
        return articles

    def _get_research_articles(self, seen: set[str], cutoff) -> list[Article]:
        """从 sitemap 获取所有 research URL，逐篇抓取提取真实发布日期，按 cutoff 过滤。"""
        text = self.fetch(self.RESEARCH_SITEMAP)
        if not text:
            logger.warning("[citizenlab] 无法获取 research sitemap")
            return []

        try:
            root = ET.fromstring(text)
        except ET.ParseError as exc:
            logger.error("[citizenlab] sitemap XML 解析失败: %s", exc)
            return []

        # 收集所有符合条件的 URL（两段路径）
        urls: list[str] = []
        for url_elem in root.findall(".//sm:url", _SITEMAP_NS):
            loc = url_elem.find("sm:loc", _SITEMAP_NS)
            if loc is None:
                continue
            url = loc.text.strip()
            path = urlparse(url).path.strip("/")
            if len(path.split("/")) != 2:
                continue
            if url in seen:
                continue
            seen.add(url)
            urls.append(url)

        logger.info("[citizenlab] Sitemap: %d 个 research URL，逐篇提取日期", len(urls))

        articles: list[Article] = []
        skipped = 0
        for i, url in enumerate(urls, 1):
            soup = self.get_soup(url)
            if soup is None:
                continue

            # 提取真实发布日期（只用 research-single__meta-date-published）
            published = self._extract_publish_date(soup)
            # logger.info("[citizenlab] 文章 %s，日期：%s", url, published)
            if not published or ((pd := to_date(published)) is not None and pd < cutoff):
                skipped += 1
                # if i % 50 == 0:
                #     logger.info("[citizenlab] 已检查 %d/%d，跳过 %d 篇(日期<%s)",
                #                 i, len(urls), skipped, cutoff)
                continue

            # 提取标题
            title = ""
            h1 = soup.find("h1")
            if h1:
                title = h1.get_text(" ", strip=True)

            # 提取作者
            author = ""
            author_el = soup.find(class_=re.compile("research-single__meta-author"))
            if author_el:
                author = author_el.get_text(" ", strip=True)[:100]

            # 顺便提取正文（避免 extract_article 重复抓取）
            content = self.extract_text(soup)

            articles.append(Article(
                url=url,
                title=title,
                site=self.name,
                author=author,
                published_date=published,
                original_tags=["research"],
                content=content,
                collected_at=datetime.now().isoformat(timespec="seconds"),
            ))
            logger.info("[citizenlab] ✅ (%d/%d) %s | %s",
                        i, len(urls), published, title[:40])

        logger.info("[citizenlab] Sitemap: 检查 %d 篇，通过 %d 篇，跳过 %d 篇",
                    len(urls), len(articles), skipped)
        return articles

    @staticmethod
    def _extract_publish_date(soup) -> str:
        """从文章页提取真实发布日期。

        只从 research-single__meta-date-published 提取，
        不用 content-card__date（那是"相关文章"的日期）。
        """
        date_el = soup.find(class_=re.compile("research-single__meta-date-published"))
        if date_el:
            text = date_el.get_text(" ", strip=True)
            m = _DATE_TEXT_RE.search(text)
            if m:
                return parse_date(m.group(0)) or ""
        # 回退：meta 标签
        for meta in soup.find_all("meta"):
            prop = meta.get("property", "") or meta.get("name", "")
            content = meta.get("content", "")
            if content and "article:modified" in prop.lower():
                return parse_date(content) or ""
        return ""

    @staticmethod
    def _parse_entry_date(entry) -> str:
        """从 RSS entry 解析发布日期。"""
        for field_name in ("published_parsed", "updated_parsed"):
            tp = entry.get(field_name)
            if tp:
                try:
                    return datetime(*tp[:6]).strftime("%Y-%m-%d")
                except Exception:
                    pass
        raw = entry.get("published") or entry.get("updated") or ""
        if raw:
            parsed = parse_date(raw)
            if parsed:
                return parsed
            try:
                dt = parsedate_to_datetime(raw)
                return dt.strftime("%Y-%m-%d")
            except Exception:
                pass
        return ""

    def extract_article(self, article: Article) -> Article:
        # 如果 get_article_list 已提取了正文和日期，直接返回
        if article.content:
            return article
        soup = self.get_soup(article.url)
        if soup is None:
            return article
        article.content = self.extract_text(soup)
        if not article.title:
            h1 = soup.find("h1")
            if h1:
                article.title = h1.get_text(" ", strip=True)
        if not article.published_date:
            article.published_date = self._extract_publish_date(soup)
        if not article.author:
            author_el = soup.find(class_=re.compile("research-single__meta-author"))
            if author_el:
                article.author = author_el.get_text(" ", strip=True)[:100]
        return article
