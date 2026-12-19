"""P1 Security 采集器 —— Webflow 站点 HTML 抓取。

p1sec.com/blog 是 Webflow 构建的站点，文章列表页通过 ?<collection>_page=N 分页。
策略：抓取列表页提取文章卡片（标题/链接/日期/分类），再逐篇抓取正文。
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

# 匹配文章链接 /blog/<slug>（排除 /blog 自身和分类等）
_ARTICLE_HREF = re.compile(r"^/blog/[^/?#]+/?$")
# 日期文本
_DATE_RE = re.compile(
    r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{1,2},\s+\d{4}",
    re.IGNORECASE,
)


class P1SecCollector(BaseCollector):
    name = "p1sec"
    BASE = "https://www.p1sec.com"

    def get_article_list(self) -> list[Article]:
        seen: set[str] = set()
        articles: list[Article] = []
        page = 1
        max_pages = 30

        while page <= max_pages:
            url = self.url if page == 1 else f"{self.url}?{self._page_param(page)}"
            soup = self.get_soup(url)
            if soup is None:
                break

            found = 0
            for card in self._iter_article_cards(soup):
                link = card.get("href", "")
                if not link:
                    continue
                full_url = urljoin(self.BASE, link)
                if full_url in seen:
                    continue
                seen.add(full_url)

                title = self._extract_title(card)
                date_str, category = self._extract_meta(card)
                published = parse_date(date_str) or ""

                # 过滤日期
                _d = to_date(published)
                if _d and _d < to_date(config.SINCE_DATE):
                    # 列表按时间倒序，遇到过老的可提前结束
                    pass

                articles.append(Article(
                    url=full_url,
                    title=title,
                    site=self.name,
                    published_date=published,
                    original_tags=[category] if category else [],
                    collected_at=datetime.now().isoformat(timespec="seconds"),
                ))
                found += 1

            logger.info("[p1sec] 第 %d 页找到 %d 篇", page, found)
            if not found:
                break

            # 查找下一页链接
            next_url = self._find_next_page(soup, page)
            if not next_url:
                break
            page += 1
            self._delay()

        # 按日期过滤（使用 date 对象比较，避免字符串比较错误）
        cutoff = to_date(config.SINCE_DATE)
        articles = [
            a for a in articles
            if a.published_date and (d := to_date(a.published_date)) is not None and d >= cutoff
        ]
        logger.info("[p1sec] 获取到 %d 篇文章 (2025+)", len(articles))
        return articles

    def _page_param(self, page: int) -> str:
        # Webflow 分页参数名可能变化，尝试已知格式
        return f"a65bb796_page={page}"

    def _iter_article_cards(self, soup):
        """遍历列表页中的文章链接元素。"""
        if BeautifulSoup is None:
            return []
        cards = []
        for a in soup.find_all("a", href=True):
            href = a["href"]
            if _ARTICLE_HREF.match(href):
                cards.append(a)
        return cards

    def _extract_title(self, card) -> str:
        """从卡片元素中提取纯标题文本。

        Webflow 博客卡片常把图片/日期/分类/标题/摘要都包在一个 <a> 内，
        优先取内部标题元素；否则从全文中去除日期与分类前缀。
        """
        for tag_name in ("h1", "h2", "h3", "h4", "h5", "h6"):
            heading = card.find(tag_name)
            if heading:
                return heading.get_text(" ", strip=True)
        # 回退：取全文后去掉日期和 "Research" 等分类前缀
        full = card.get_text(" ", strip=True)
        full = _DATE_RE.sub("", full)
        for prefix in ("Research", "News", "Press Release", "Announcement", "Learn more"):
            full = full.replace(prefix, "")
        return full.strip()

    def _extract_meta(self, card) -> tuple[str, str]:
        """从卡片元素及紧邻的父容器中提取日期与分类。

        仅向上搜索 2 层，避免从侧边栏误取主列表其他文章的日期。
        """
        container = card
        for _ in range(2):
            if container is None:
                break
            parent = container.parent
            if parent is None or (Tag and not isinstance(parent, Tag)):
                break
            container = parent
            text = container.get_text(" ", strip=True)
            m = _DATE_RE.search(text)
            if m:
                date_str = m.group(0)
                category = ""
                for span in container.find_all(["span", "div", "p"], string=True):
                    val = span.get_text(strip=True)
                    if val and val.lower() in (
                        "research", "news", "press release", "announcement"
                    ):
                        category = val
                        break
                return date_str, category
        return "", ""

    def _find_next_page(self, soup, current_page: int) -> Optional[str]:
        """查找下一页 URL。"""
        if BeautifulSoup is None:
            return None
        # 优先找含 _page= 的"Next"链接
        for a in soup.find_all("a", href=True):
            href = a["href"]
            text = a.get_text(" ", strip=True).lower()
            if "next" in text or "_page=" in href:
                next_num = current_page + 1
                if f"_page={next_num}" in href or "next" in text:
                    return urljoin(self.BASE, href)
        return None

    def extract_article(self, article: Article) -> Article:
        soup = self.get_soup(article.url)
        if soup is None:
            return article
        article.content = self.extract_text(soup)
        # 从文章详情页提取准确发布日期
        self._extract_date_from_page(soup, article)
        # 尝试提取作者/摘要
        if not article.summary:
            desc = soup.find("meta", attrs={"name": "description"})
            if desc:
                article.summary = desc.get("content", "")
        return article

    def _extract_date_from_page(self, soup, article: Article) -> None:
        """从文章页提取发布日期，覆盖列表页可能错误的日期。

        注意：p1sec 的 JSON-LD datePublished 有 bug（总是返回最新文章日期），
        因此仅从可见文本中提取日期。
        """
        # 移除 script/style/nav/footer/aside 后搜索可见文本
        body = soup.find("body") or soup
        for tag in body.find_all(["script", "style", "nav", "footer", "aside"]):
            tag.decompose()
        text = body.get_text(" ", strip=True)[:2000]
        m = _DATE_RE.search(text)
        if m:
            parsed = parse_date(m.group(0))
            if parsed:
                article.published_date = parsed
