"""修复已保存文章的发布日期。

从文章详情页重新提取准确日期：
- p1sec: JSON-LD datePublished
- crowdstrike: meta og:updated_time
- enea/citizenlab: 日期已正确，跳过

用法：python fix_dates.py
"""

from __future__ import annotations

import sys
import re
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

import config
from storage import ArticleStore
from generator import generate_site
from collectors.base import parse_date

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(str(config.LOG_DIR / "fix_dates.log"), encoding="utf-8"),
    ],
)
logger = logging.getLogger("fix_dates")

try:
    import urllib3
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
except Exception:
    pass

_DATE_TEXT_RE = re.compile(
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?"
    r"|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
    r"\s+\d{1,2},?\s*\d{4}",
    re.IGNORECASE,
)

session = requests.Session()
session.headers.update(config.REQUEST_HEADERS)


def extract_date_from_page(url: str, site: str) -> str | None:
    """从文章详情页提取准确发布日期。"""
    try:
        resp = session.get(url, timeout=30)
        if resp.status_code != 200:
            logger.warning("获取失败 %d: %s", resp.status_code, url)
            return None
    except requests.RequestException as exc:
        logger.warning("请求异常: %s - %s", url[:50], exc)
        return None

    soup = BeautifulSoup(resp.text, "lxml")

    # p1sec 的 JSON-LD datePublished 有 bug（总是返回最新文章日期），跳过
    if site != "p1sec":
        # 1. JSON-LD datePublished（非 p1sec）
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                data = json.loads(script.string or "")
                items = data if isinstance(data, list) else [data]
                for item in items:
                    if isinstance(item, dict):
                        for key in ("datePublished", "dateCreated"):
                            val = item.get(key)
                            if val:
                                parsed = parse_date(val)
                                if parsed:
                                    return parsed
            except (json.JSONDecodeError, TypeError):
                pass

    # 2. meta 标签
    for meta in soup.find_all("meta"):
        prop = meta.get("property", "") or meta.get("name", "") or meta.get("itemprop", "")
        content = meta.get("content", "")
        if not content:
            continue
        if any(k in prop.lower() for k in
               ["article:published_time", "datepublished", "publishdate",
                "og:updated_time"]):
            parsed = parse_date(content)
            if parsed:
                return parsed

    # 3. <time> 标签
    for t in soup.find_all("time"):
        dt = t.get("datetime", "") or t.get_text(strip=True)
        if dt:
            parsed = parse_date(dt)
            if parsed:
                return parsed

    # 4. 页面可见文本中的日期（移除 script/style/nav/footer 后搜索）
    body = soup.find("body")
    if body:
        for tag in body.find_all(["script", "style", "nav", "footer", "aside"]):
            tag.decompose()
        text = body.get_text(" ", strip=True)[:2000]
        m = _DATE_TEXT_RE.search(text)
        if m:
            parsed = parse_date(m.group(0))
            if parsed:
                return parsed

    return None


def fix_one(article) -> tuple[str, str | None]:
    """修复单篇文章日期，返回 (url, new_date or None)。"""
    new_date = extract_date_from_page(article.url, article.site)
    return article.url, new_date


def main():
    store = ArticleStore()
    articles = store.all()
    logger.info("共 %d 篇文章", len(articles))

    # 需要修复的文章（p1sec 和 crowdstrike）
    to_fix = [a for a in articles if a.site in ("p1sec", "crowdstrike")]
    logger.info("需检查日期: p1sec %d 篇, crowdstrike %d 篇",
                sum(1 for a in to_fix if a.site == "p1sec"),
                sum(1 for a in to_fix if a.site == "crowdstrike"))

    fixed = 0
    unchanged = 0
    failed = 0

    with ThreadPoolExecutor(max_workers=5) as pool:
        futures = {pool.submit(fix_one, a): a for a in to_fix}
        done = 0
        for future in as_completed(futures):
            article = futures[future]
            done += 1
            try:
                url, new_date = future.result()
            except Exception as exc:
                logger.error("修复异常: %s - %s", article.title[:30], exc)
                failed += 1
                continue

            if new_date and new_date != article.published_date:
                old = article.published_date
                article.published_date = new_date
                store.upsert(article)
                fixed += 1
                logger.info("[%d/%d] 修复: %s | %s -> %s",
                            done, len(to_fix), article.title_cn[:30] or article.title[:30],
                            old, new_date)
            elif new_date:
                unchanged += 1
            else:
                failed += 1
                logger.warning("[%d/%d] 无法提取日期: %s", done, len(to_fix), article.url)

            if done % 20 == 0:
                store.save()

    store.save()
    logger.info("完成: 修复 %d, 未变 %d, 失败 %d", fixed, unchanged, failed)

    # 重新生成网页
    logger.info("生成可视化网页...")
    generate_site(store)
    logger.info("✅ 完成！")


if __name__ == "__main__":
    main()
