"""模式一：一次性收集 —— 采集各网站 2025 年至今的所有文章并进行 AI 分析。

核心逻辑：
- 采集文章列表 → 提取正文 → 调用大模型 AI 分析
- 仅匹配标签库的文章保存到本地；不匹配的仅在日志打印 URL + 类型
- 已分析过的 URL 不会重复调用 API

用法：
    python run_collect.py              # 全部站点 + AI分析
    python run_collect.py enea         # 仅指定站点
    python run_collect.py --no-ai      # 仅采集不分析（调试/预抓正文）
    python run_collect.py --concurrency 5  # 设置并发数（默认3）
    python run_collect.py --skip-fetch  # 跳过采集，仅重新生成网页
"""

from __future__ import annotations

import sys
import logging
import importlib
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed

import config
import tag_matcher
from collectors.base import Article, BaseCollector
from ai_analyzer import AIAnalyzer
from storage import ArticleStore
from generator import generate_site

# ---- 日志配置 ----
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(
            str(config.LOG_DIR / "collect.log"), encoding="utf-8"
        ),
    ],
)
logger = logging.getLogger("collect")


def get_collector(site_cfg: dict):
    """根据站点配置动态加载采集器（自动查找 BaseCollector 子类）。"""
    module = importlib.import_module(f"collectors.{site_cfg['module']}")
    for attr_name in dir(module):
        obj = getattr(module, attr_name)
        if (
            isinstance(obj, type)
            and issubclass(obj, BaseCollector)
            and obj is not BaseCollector
        ):
            return obj(site_cfg)
    raise AttributeError(
        f"未在模块 collectors.{site_cfg['module']} 中找到采集器类"
    )


def _analyze_one(article: Article, analyzer: AIAnalyzer) -> Article:
    """在线程池中分析单篇文章（不触碰共享状态）。"""
    try:
        return analyzer.analyze(article)
    except Exception as exc:
        logger.error("AI 分析失败: %s - %s", article.title[:40], exc)
        article.ai_analysis = f"（分析失败: {exc}）"
        article.analyzed = False
        return article


def _print_summary(new_articles: list[dict], site_stats: dict[str, dict]):
    """打印本次采集的汇总报告：各站点更新数 + 新文章列表。"""
    total_new = len(new_articles)
    total_matched = sum(s["matched"] for s in site_stats.values())
    total_unmatched = sum(s["unmatched"] for s in site_stats.values())

    bar = "=" * 70
    logger.info("")
    logger.info(bar)
    logger.info("📊 本次采集汇总报告")
    logger.info(bar)
    logger.info("")
    logger.info("各站点更新统计:")
    for site in [s["name"] for s in config.SITES]:
        s = site_stats.get(site, {"matched": 0, "unmatched": 0, "total": 0})
        if s["total"] == 0:
            logger.info("  %-12s 无更新", site)
        else:
            logger.info(
                "  %-12s 新增 %d 篇（匹配 %d，不匹配 %d）",
                site, s["total"], s["matched"], s["unmatched"],
            )
    logger.info("  %s", "-" * 40)
    logger.info(
        "  %-12s 新增 %d 篇（匹配 %d，不匹配 %d）",
        "合计", total_new, total_matched, total_unmatched,
    )

    if not new_articles:
        logger.info("")
        logger.info("本次无新收集文章。")
        logger.info(bar)
        return

    logger.info("")
    logger.info("新收集文章列表（共 %d 篇）:", total_new)
    logger.info("-" * 70)
    for i, a in enumerate(new_articles, 1):
        status = "✅匹配" if a["matched"] is True else ("⏭️不匹配" if a["matched"] is False else "📥已保存")
        title = a["title"][:45] or "(无标题)"
        detail = a["tags"] if a["tags"] else a["type"]
        logger.info(
            "  %d. [%s][%s] %s | %s | %s | %s",
            i, a["site"], status, a["date"], title, detail, a["url"],
        )
    logger.info(bar)


def run(
    sites_arg: list[str] | None = None,
    do_ai: bool = True,
    skip_fetch: bool = False,
    concurrency: int = 3,
):
    store = ArticleStore()

    if skip_fetch:
        logger.info("跳过采集，直接生成网页")
        generate_site(store)
        return

    # 选择站点
    site_configs = config.SITES
    if sites_arg:
        site_configs = [s for s in config.SITES if s["name"] in sites_arg]
        if not site_configs:
            logger.error("未找到匹配的站点: %s", sites_arg)
            return

    analyzer = AIAnalyzer()
    if do_ai and not analyzer.is_available():
        logger.warning(
            "⚠ API Key 未配置（请设置环境变量 DASHSCOPE_API_KEY 或修改 config.py），"
            "将仅采集不分析"
        )
        do_ai = False

    # 记录本次运行的新文章（用于最终汇总）
    new_articles: list[dict] = []
    site_stats: dict[str, dict] = {}  # {site: {matched, unmatched, total}}

    for site_cfg in site_configs:
        name = site_cfg["name"]
        logger.info("=" * 60)
        logger.info("开始采集站点: %s (%s)", name, site_cfg["url"])

        try:
            collector = get_collector(site_cfg)
        except Exception as exc:
            logger.error("加载采集器 %s 失败: %s", name, exc)
            continue

        # 1. 获取文章列表
        articles = collector.iter_articles()

        # 2. 准备待分析文章（跳过已分析，确保有正文）
        prepared: list[Article] = []
        count = 0
        while True:
            try:
                article = next(articles)
            except StopIteration:
                break
            except Exception as exc:
                logger.error("采集文章列表失败 [%s]: %s", name, exc)
                break
            count += 1
            if store.is_analyzed(article.url):
                continue
            existing = store.get(article.url)
            if existing and existing.content:
                article = existing
            elif not article.content:
                if getattr(collector, 'access_paused', False):
                    continue
                logger.info("[%s] (%d) 提取正文: %s", name, count, article.title[:50])
                try:
                    article = collector.extract_article(article)
                except Exception as exc:
                    logger.warning("提取正文失败: %s - %s", article.title[:40], exc)
                collector._delay()
            if not article.content.strip():
                logger.warning("[%s] 正文为空，跳过并留待下次重试: %s", name, article.url)
                continue
            prepared.append(article)

        logger.info("站点 %s 本轮获取 %d 篇", name, count)
        if not prepared:
            logger.info("站点 %s 无新文章待分析", name)
            site_stats[name] = {"matched": 0, "unmatched": 0, "total": 0}
            continue

        logger.info("站点 %s 待分析 %d 篇（并发=%d）", name, len(prepared), concurrency)

        # 3. AI 分析（并发） + 保存结果
        matched_count = 0
        unmatched_count = 0

        if do_ai:
            with ThreadPoolExecutor(max_workers=concurrency) as pool:
                futures = {
                    pool.submit(_analyze_one, a, analyzer): a
                    for a in prepared
                }
                done = 0
                for future in as_completed(futures):
                    article = future.result()
                    done += 1
                    if not article.analyzed:
                        logger.warning('[%s] AI 分析未完成，下次重试: %s', name, article.url)
                        continue
                    store.mark_analyzed(article.url)

                    if article.is_matched:
                        store.upsert(article)
                        matched_count += 1
                        logger.info(
                            "[%s] (%d/%d) ✅ 匹配保存: %s | 标签: %s",
                            name, done, len(prepared),
                            article.title_cn[:40] or article.title[:40],
                            ", ".join(article.matched_tags),
                        )
                        new_articles.append({
                            "site": name, "matched": True,
                            "title": article.title_cn or article.title,
                            "date": article.published_date, "url": article.url,
                            "tags": ", ".join(article.matched_tags),
                            "type": "",
                        })
                    else:
                        # 不匹配：从 store 移除（可能在旧数据中），仅打日志
                        store.remove(article.url)
                        unmatched_count += 1
                        article_type = article.article_type or "未分类"
                        logger.info(
                            "[%s] (%d/%d) ⏭️ 不匹配跳过: %s | 类型: %s | 链接: %s",
                            name, done, len(prepared),
                            article.title_cn[:40] or article.title[:40],
                            article_type, article.url,
                        )
                        new_articles.append({
                            "site": name, "matched": False,
                            "title": article.title_cn or article.title,
                            "date": article.published_date, "url": article.url,
                            "tags": "", "type": article_type,
                        })

                    if done % 10 == 0:
                        store.save()
        else:
            # 无 AI 模式：全部保存（用于预抓正文）
            for article in prepared:
                store.upsert(article)
                matched_count += 1
                new_articles.append({
                    "site": name, "matched": None,
                    "title": article.title_cn or article.title,
                    "date": article.published_date, "url": article.url,
                    "tags": "", "type": "",
                })

        store.save()
        site_stats[name] = {
            "matched": matched_count, "unmatched": unmatched_count,
            "total": matched_count + unmatched_count,
        }
        logger.info(
            "站点 %s 完成: 匹配/保存 %d 篇, 不匹配 %d 篇",
            name, matched_count, unmatched_count,
        )

    # 4. 生成可视化网页（仅匹配的文章）
    logger.info("=" * 60)
    logger.info("生成可视化网页...")
    out_dir = generate_site(store)
    stats = store.stats()

    # 5. 打印本次采集汇总报告
    _print_summary(new_articles, site_stats)

    logger.info(
        "✅ 完成！已保存 %d 篇匹配文章（共分析 %d 篇），网页已生成到: %s",
        stats["total"], stats["analyzed"], out_dir,
    )
    logger.info("   用浏览器打开: %s", (out_dir / "index.html").resolve())


def main():
    parser = argparse.ArgumentParser(description="知识收集程序 - 模式一：一次性收集")
    parser.add_argument("sites", nargs="*", help="指定站点名（如 enea p1sec），默认全部")
    parser.add_argument("--no-ai", action="store_true", help="仅采集不进行 AI 分析")
    parser.add_argument("--skip-fetch", action="store_true", help="跳过采集，仅重新生成网页")
    parser.add_argument(
        "--concurrency", type=int, default=3,
        help="AI 分析并发数（默认 3）",
    )
    args = parser.parse_args()
    run(
        sites_arg=args.sites or None,
        do_ai=not args.no_ai,
        skip_fetch=args.skip_fetch,
        concurrency=args.concurrency,
    )


if __name__ == "__main__":
    main()
