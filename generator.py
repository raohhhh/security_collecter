"""静态网页生成器 —— 基于 Jinja2 模板渲染 matery 风格可视化页面。

仅生成匹配标签库的文章：
- output/index.html          文章列表页
- output/{site}/{file_id}.html  单篇文章详情（唯一命名，可覆盖）
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

import config
import tag_matcher
from storage import ArticleStore

logger = logging.getLogger(__name__)


def generate_site(store: ArticleStore) -> Path:
    """根据存储中的文章生成静态网站，返回输出目录。"""
    env = Environment(
        loader=FileSystemLoader(str(config.TEMPLATE_DIR)),
        autoescape=select_autoescape(["html", "xml"]),
    )
    env.trim_blocks = True
    env.lstrip_blocks = True
    env.globals['known_subtags'] = tag_matcher.all_subtags()

    sites = [s["name"] for s in config.SITES]
    stats = store.stats()
    articles = store.all()  # 仅含匹配文章

    output_dir = config.OUTPUT_DIR
    output_dir.mkdir(parents=True, exist_ok=True)

    index_path = output_dir / 'index.html'
    old_index = index_path.read_text(encoding='utf-8') if index_path.exists() else ''
    previous = set(re.findall(r'href="((?:[\w-]+/)?[\w.-]+__[\w.-]+__[\w.-]+\.html)"', old_index))
    index_tpl = env.get_template("index.html")
    index_html = index_tpl.render(articles=articles, stats=stats, sites=sites)

    # ---- 文章详情页（唯一命名：站点__URL片段__日期）----
    detail_tpl = env.get_template("article.html")
    current = {a.report_path for a in articles}
    if len(current) != len(articles):
        raise ValueError('报告文件名重复，已停止生成以避免覆盖')
    for site in {a.site for a in articles}:
        (output_dir / site).mkdir(exist_ok=True)
    written = 0
    for article in articles:
        detail_html = detail_tpl.render(article=article, sites=[article.site])
        filename = output_dir / article.report_path
        source = filename
        if not filename.exists() and filename.name in previous:
            source = output_dir / filename.name
        if source.exists():
            old = source.read_text(encoding='utf-8')
            if source != filename:
                old = old.replace('class="back-link" href="index.html"',
                                  'class="back-link" href="../index.html"', 1)
            # 旧版页头和页脚包含全站统计与来源，正文未变时保留原文件。
            if '<div class="stats">' in old:
                marker = '<div class="detail">'
                if marker in old and marker in detail_html and (
                    old.partition(marker)[2].rpartition('<footer>')[0]
                    == detail_html.partition(marker)[2].rpartition('<footer>')[0]
                ):
                    detail_html = old
            if source == filename and old == detail_html:
                continue
        filename.write_text(detail_html, encoding="utf-8")
        written += 1

    if index_html != old_index:
        index_path.write_text(index_html, encoding='utf-8')

    # 只清理上次首页引用、此次已移除的报告，不碰其他 HTML。
    for name in previous - current:
        (output_dir / name).unlink(missing_ok=True)
    logger.info('共 %d 篇，写入详情页 %d 个，保留 %d 个', len(articles), written, len(articles) - written)
    return output_dir
