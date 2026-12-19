# -*- coding: utf-8 -*-
"""排查 citizenlab research-sitemap.xml 的 URL 过滤与发布时间。

复现 citizenlab.py 中 _get_research_articles 的过滤逻辑：
  path 段数必须恰好为 2（即 /research/<slug> 形式）。
sitemap 共 ~467 个 URL，过滤后 ~370 个被采集，~97 个被遗漏。

为每个 URL 提取真实发布时间（复用 CitizenLabCollector._extract_publish_date），
抓取失败或页面无日期时回退到 sitemap <lastmod> 的日期部分。

输出三个文件到 temp/：
  sitemap_all_urls_dates.txt       全部 URL + 发布时间
  sitemap_collected_urls_dates.txt  通过过滤（会被采集）
  sitemap_missed_urls_dates.txt     被过滤掉（遗漏）
"""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urlparse
from xml.etree import ElementTree as ET

import requests
from bs4 import BeautifulSoup

from collectors.citizenlab import CitizenLabCollector

SITEMAP_URL = "https://citizenlab.ca/research-sitemap.xml"
SITEMAP_NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8",
}
TEMP_DIR = Path(__file__).resolve().parent / "temp"
TEMP_DIR.mkdir(parents=True, exist_ok=True)
MAX_WORKERS = 8


def fetch_sitemap() -> str:
    print(f"抓取 sitemap: {SITEMAP_URL}")
    resp = requests.get(SITEMAP_URL, headers=HEADERS, timeout=30)
    resp.raise_for_status()
    return resp.text


def parse_sitemap(xml_text: str) -> list[tuple[str, str]]:
    """返回 [(url, lastmod), ...]，保持顺序、去重。"""
    root = ET.fromstring(xml_text)
    result: list[tuple[str, str]] = []
    seen: set[str] = set()
    for url_elem in root.findall(".//sm:url", SITEMAP_NS):
        loc = url_elem.find("sm:loc", SITEMAP_NS)
        if loc is None or not loc.text:
            continue
        url = loc.text.strip()
        if url in seen:
            continue
        seen.add(url)
        lm_elem = url_elem.find("sm:lastmod", SITEMAP_NS)
        lastmod = lm_elem.text.strip() if lm_elem is not None and lm_elem.text else ""
        result.append((url, lastmod))
    return result


def passes_filter(url: str) -> bool:
    """复现 citizenlab.py 的过滤逻辑：path 段数恰好为 2。"""
    path = urlparse(url).path.strip("/")
    return len(path.split("/")) == 2


def path_segments(url: str) -> int:
    path = urlparse(url).path.strip("/")
    return len(path.split("/")) if path else 0


def lastmod_to_date(lastmod: str) -> str:
    if not lastmod:
        return ""
    m = re.match(r"(\d{4}-\d{2}-\d{2})", lastmod)
    return m.group(1) if m else ""


def extract_publish_date(url: str) -> tuple[str, str]:
    """抓取文章页，复用采集器的 _extract_publish_date 提取真实发布日期。

    返回 (publish_date, source)。
    source 含义：
      page            从 research-single__meta-date-published / meta 提取成功
      page+lastmod    页面无日期，回退到 sitemap lastmod
      page-no-date    页面无日期且无 lastmod
      fetch-fail:XXX  抓取失败（回退 lastmod 或未知）
    """
    try:
        resp = requests.get(url, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        try:
            soup = BeautifulSoup(resp.text, "lxml")
        except Exception:
            soup = BeautifulSoup(resp.text, "html.parser")
        pub = CitizenLabCollector._extract_publish_date(soup)
        if pub:
            return pub, "page"
        return "", "page-no-date"
    except Exception as exc:
        return "", f"fetch-fail:{type(exc).__name__}"


def get_dates_concurrent(items: list[tuple[str, str]]) -> dict:
    """并发获取发布时间。items=[(url, lastmod), ...]

    返回 {url: (publish_date, lastmod_date, source)}
    """
    results: dict[str, tuple[str, str, str]] = {}
    total = len(items)
    done = 0
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        future_map = {
            pool.submit(extract_publish_date, url): (url, lastmod)
            for url, lastmod in items
        }
        for future in as_completed(future_map):
            url, lastmod = future_map[future]
            try:
                pub, src = future.result()
            except Exception as exc:
                pub, src = "", f"err:{exc}"
            lm_date = lastmod_to_date(lastmod)
            if not pub:
                pub = lm_date
                src = src + "+lastmod" if lm_date else src
            results[url] = (pub or "未知", lm_date, src)
            done += 1
            if done % 50 == 0 or done == total:
                print(f"  进度 {done}/{total}")
    return results


def sort_items(items, dates):
    """按发布时间倒序，未知日期排最后。"""
    def is_unknown(item):
        return dates.get(item[0], ("", "", ""))[0] in ("未知", "", "?")
    normal = [it for it in items if not is_unknown(it)]
    unknown = [it for it in items if is_unknown(it)]
    normal.sort(key=lambda x: dates[x[0]][0], reverse=True)
    return normal + unknown


def write_list(filename: str, items, dates, header: str,
               show_segs: bool = False) -> None:
    out = TEMP_DIR / filename
    col = "# 格式: 序号. 发布时间 | lastmod | 来源 | 段数 | URL" if show_segs \
        else "# 格式: 序号. 发布时间 | lastmod | 来源 | URL"
    with out.open("w", encoding="utf-8") as f:
        f.write(f"# {header}\n")
        f.write(f"# 共 {len(items)} 个 URL\n")
        f.write(col + "\n")
        f.write("#" + "-" * 70 + "\n")
        for i, (url, lastmod) in enumerate(sort_items(items, dates), 1):
            pub, lm, src = dates.get(url, ("?", "?", "?"))
            if show_segs:
                f.write(f"{i:3d}. {pub} | {lm} | {src} | {path_segments(url)} | {url}\n")
            else:
                f.write(f"{i:3d}. {pub} | {lm} | {src} | {url}\n")
    print(f"  -> {out} ({len(items)} 个)")


def main() -> None:
    xml_text = fetch_sitemap()
    all_items = parse_sitemap(xml_text)
    print(f"\nSitemap 解析得到 {len(all_items)} 个 URL")

    collected = [(u, lm) for u, lm in all_items if passes_filter(u)]
    missed = [(u, lm) for u, lm in all_items if not passes_filter(u)]
    print(f"通过过滤（会被采集）: {len(collected)}")
    print(f"被过滤掉（被遗漏）  : {len(missed)}")

    by_seg: dict[int, list[str]] = {}
    for u, _ in missed:
        n = path_segments(u)
        by_seg.setdefault(n, []).append(u)
    print("\n遗漏 URL 按 path 段数分布:")
    for n in sorted(by_seg):
        print(f"  段数 {n}: {len(by_seg[n])} 个  (示例: {by_seg[n][0]})")

    print(f"\n并发抓取发布时间（{MAX_WORKERS} 线程）...")
    dates = get_dates_concurrent(all_items)

    pub_page = sum(1 for u, _ in all_items
                   if dates[u][2] == "page")
    pub_fallback = sum(1 for u, _ in all_items
                       if "+lastmod" in dates[u][2] and dates[u][0] != "未知")
    pub_unknown = sum(1 for u, _ in all_items if dates[u][0] == "未知")
    print(f"\n发布时间来源: 页面提取 {pub_page}, "
          f"回退 lastmod {pub_fallback}, 未知 {pub_unknown}")

    print("\n写入 temp/ 目录:")
    write_list("sitemap_all_urls_dates.txt", all_items, dates,
               "Sitemap 全部 URL + 发布时间")
    write_list("sitemap_collected_urls_dates.txt", collected, dates,
               "通过过滤会被采集的 URL")
    write_list("sitemap_missed_urls_dates.txt", missed, dates,
               "被过滤掉的 URL（遗漏）", show_segs=True)

    print("\n完成。")


if __name__ == "__main__":
    main()
