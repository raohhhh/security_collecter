"""本地数据存储 —— 基于 JSON 文件。

仅保存匹配标签库的文章；另用 analyzed_urls.json 跟踪所有已分析过的 URL，
避免模式二重复调用大模型 API。
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Optional

import config
import tag_matcher
from collectors.base import Article

logger = logging.getLogger(__name__)

ANALYZED_URLS_FILE = config.DATA_DIR / "analyzed_urls.json"


class ArticleStore:
    """文章本地存储管理。"""

    def __init__(self, path=None):
        self.path = path or config.ARTICLES_FILE
        self._cache: dict[str, Article] = {}
        self._analyzed_urls: set[str] = set()
        self.load()

    # ---- 读写 ----
    def load(self) -> None:
        """从磁盘加载已有文章 + 已分析 URL 列表。"""
        self._cache.clear()
        if self.path.exists():
            try:
                with self.path.open("r", encoding="utf-8") as f:
                    data = json.load(f)
            except (json.JSONDecodeError, OSError) as exc:
                logger.error("加载存储文件失败: %s", exc)
                data = []
            if isinstance(data, list):
                for item in data:
                    article = Article.from_dict(item)
                    if article.url:
                        self._cache[article.url] = article
                        if article.analyzed:
                            self._analyzed_urls.add(article.url)
            logger.info("已加载 %d 篇匹配文章", len(self._cache))

        # 加载已分析 URL 列表
        if ANALYZED_URLS_FILE.exists():
            try:
                with ANALYZED_URLS_FILE.open("r", encoding="utf-8") as f:
                    self._analyzed_urls.update(json.load(f))
            except (json.JSONDecodeError, OSError):
                pass
        logger.info("已记录 %d 个已分析 URL", len(self._analyzed_urls))

    def save(self) -> None:
        """将缓存写回磁盘。"""
        data = [a.to_dict() for a in self._cache.values()]
        try:
            with self.path.open("w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            logger.info("已保存 %d 篇匹配文章到 %s", len(data), self.path)
        except OSError as exc:
            logger.error("保存存储文件失败: %s", exc)
        self.save_analyzed()

    def save_analyzed(self) -> None:
        """保存已分析 URL 列表。"""
        try:
            with ANALYZED_URLS_FILE.open("w", encoding="utf-8") as f:
                json.dump(sorted(self._analyzed_urls), f, ensure_ascii=False, indent=2)
        except OSError as exc:
            logger.error("保存已分析 URL 列表失败: %s", exc)

    # ---- 增删改查 ----
    def upsert(self, article: Article) -> bool:
        """新增或更新单篇文章。返回是否为新文章。"""
        is_new = article.url not in self._cache
        self._cache[article.url] = article
        return is_new

    def remove(self, url: str) -> bool:
        """从缓存中移除一篇文章。"""
        if url in self._cache:
            del self._cache[url]
            return True
        return False

    def get(self, url: str) -> Optional[Article]:
        return self._cache.get(url)

    def exists(self, url: str) -> bool:
        return url in self._cache

    # ---- 已分析跟踪 ----
    def is_analyzed(self, url: str) -> bool:
        """检查该 URL 是否已分析过（含未匹配的）。"""
        return url in self._analyzed_urls

    def mark_analyzed(self, url: str) -> None:
        self._analyzed_urls.add(url)

    def all(self) -> list[Article]:
        """返回全部文章，按发布日期倒序。"""
        items = list(self._cache.values())
        items.sort(key=lambda a: a.published_date or "", reverse=True)
        return items

    def filter_matched(self) -> list[Article]:
        """仅返回匹配标签库的文章。"""
        return [a for a in self.all() if a.is_matched]

    def filter_by_site(self, site: str) -> list[Article]:
        return [a for a in self.all() if a.site == site]

    def filter_by_tag(self, tag: str) -> list[Article]:
        return [a for a in self.all() if tag in a.tag_groups or tag in a.matched_tags]

    def stats(self) -> dict:
        """返回统计信息。"""
        all_articles = self.all()
        return {
            "total": len(all_articles),
            "matched": sum(1 for a in all_articles if a.is_matched),
            "analyzed": len(self._analyzed_urls),
            "by_site": {s: len(self.filter_by_site(s)) for s in self._sites()},
            "by_tag": self._tag_counts(all_articles),
        }

    @staticmethod
    def _sites() -> list[str]:
        return [s["name"] for s in config.SITES]

    @staticmethod
    def _tag_counts(articles: list[Article]) -> dict:
        counts = dict.fromkeys(tag_matcher.TAG_LIBRARY, 0)
        for a in articles:
            for t in a.tag_groups:
                counts[t] += 1
        return dict(
            sorted(counts.items(), key=lambda x: x[1], reverse=True)
        )
