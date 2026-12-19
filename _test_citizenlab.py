# -*- coding: utf-8 -*-
"""测试更新后的 citizenlab 采集器。"""
import logging
logging.basicConfig(level=logging.INFO, format="%(message)s")

import config
from run_collect import get_collector

cfg = [s for s in config.SITES if s["name"] == "citizenlab"][0]
collector = get_collector(cfg)
articles = collector.get_article_list()

print(f"\n总文章数: {len(articles)}")

# 搜索目标文章
target = "uncovering-global-telecom"
found = [a for a in articles if target in a.url]
print(f"\n目标文章找到: {len(found)} 篇")
if found:
    a = found[0]
    print(f"  URL: {a.url}")
    print(f"  标题: {a.title}")
    print(f"  日期: {a.published_date}")

# 显示所有文章
print("\n所有文章:")
for a in articles:
    print(f"  {a.published_date} | {a.title[:50]} | {a.url[-40:]}")
