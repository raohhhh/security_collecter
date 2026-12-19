"""Enea 采集器 —— 基于 WordPress REST API。

enea.com 是 WordPress 站点，提供 /wp-json/wp/v2/posts 接口，可一次性获取
标题、日期、链接、正文、标签、作者等完整数据，无需额外抓取文章页。
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Optional

import config
from .base import BaseCollector, Article, parse_date

logger = logging.getLogger(__name__)

try:
    from bs4 import BeautifulSoup
except Exception:  # pragma: no cover
    BeautifulSoup = None


class EneaCollector(BaseCollector):
    name = "enea"

    API_BASE = "https://www.enea.com/wp-json/wp/v2/posts"

    def get_article_list(self) -> list[Article]:
        articles: list[Article] = []
        page = 1
        per_page = 20
        after = f"{parse_date(config.SINCE_DATE) or config.SINCE_DATE}T00:00:00"
        max_pages = 50  # 安全上限

        while page <= max_pages:
            params = {
                "per_page": per_page,
                "after": after,
                "_embed": "true",
                "page": page,
                "orderby": "date",
                "order": "desc",
            }
            try:
                resp = self.session.get(
                    self.API_BASE, params=params, timeout=60
                )
                if resp.status_code == 400:
                    # 超出总页数时 WP 返回 400
                    break
                resp.raise_for_status()
                posts = resp.json()
            except Exception as exc:
                logger.error("[enea] 第 %d 页获取失败: %s", page, exc)
                break

            if not posts:
                break

            for post in posts:
                article = self._post_to_article(post)
                if article:
                    articles.append(article)

            total_pages = int(resp.headers.get("X-WP-TotalPages", "1"))
            if page >= total_pages or len(posts) < per_page:
                break
            page += 1
            self._delay()

        logger.info("[enea] 获取到 %d 篇文章 (2025+)", len(articles))
        return articles

    def _post_to_article(self, post: dict) -> Optional[Article]:
        link = post.get("link", "")
        if not link:
            return None
        title = self.clean_title(post.get("title", {}).get("rendered", ""))
        published = parse_date(post.get("date", "")) or ""

        # 标签与分类
        tags: list[str] = []
        embedded = post.get("_embedded", {})
        for term_group in embedded.get("wp:term", []):
            for term in term_group:
                name = term.get("name", "")
                if name:
                    tags.append(name)
        tags = list(dict.fromkeys(tags))  # 去重保序

        # 正文
        content_html = post.get("content", {}).get("rendered", "")
        content = self._html_to_text(content_html)

        # 摘要
        summary = self.clean_title(post.get("excerpt", {}).get("rendered", ""))

        # 作者
        author = ""
        authors = embedded.get("author", [])
        if authors:
            author = authors[0].get("name", "")

        # 特色图片
        image_url = ""
        media = embedded.get("wp:featuredmedia", [])
        if media:
            image_url = media[0].get("source_url", "")

        return Article(
            url=link,
            title=title,
            site=self.name,
            author=author,
            published_date=published,
            original_tags=tags,
            summary=summary,
            content=content,
            image_url=image_url,
            collected_at=datetime.now().isoformat(timespec="seconds"),
        )

    @staticmethod
    def _html_to_text(html_str: str) -> str:
        if not html_str or BeautifulSoup is None:
            return html_str or ""
        soup = BeautifulSoup(html_str, "lxml")
        for tag in soup.find_all(["script", "style"]):
            tag.decompose()
        paragraphs = []
        for el in soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6", "p", "li"]):
            text = el.get_text(" ", strip=True)
            if text:
                paragraphs.append(text)
        return "\n".join(paragraphs)

    def extract_article(self, article: Article) -> Article:
        # REST API 已提供完整正文，无需二次抓取
        return article
