"""批量翻译已有文章的英文标题为中文。

对已分析过的文章，仅做标题翻译（批量调用，每批 20 篇），不重复完整分析。
用法：python translate_titles.py
"""

from __future__ import annotations

import sys
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
import config
from storage import ArticleStore
from generator import generate_site

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(
            str(config.LOG_DIR / "translate.log"), encoding="utf-8"
        ),
    ],
)
logger = logging.getLogger("translate")

try:
    import urllib3
    urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
except Exception:
    pass

BATCH_SIZE = 20

TRANSLATE_SYSTEM = (
    "你是一位网络安全与通信领域的技术翻译专家。"
    "请将给定的英文技术文章标题翻译为中文，保持技术术语准确、简洁。"
    "只返回 JSON 数组，不要输出其他内容。"
)

TRANSLATE_TEMPLATE = """请将以下 {n} 个英文技术文章标题翻译为中文。
要求：保持技术术语准确（如 5G、SS7、Diameter、SCTP、CHF、NEF 等专有名词保留英文或常用中文译名），简洁通顺。
以 JSON 数组返回，每个元素为 {{"i": 序号, "cn": "中文标题"}}。

{titles}"""


def translate_batch(titles: list[tuple[int, str]]) -> dict[int, str]:
    """翻译一批标题，返回 {index: chinese_title}。"""
    lines = [f'{i+1}. {title}' for i, (_, title) in enumerate(titles)]
    prompt = TRANSLATE_TEMPLATE.format(
        n=len(titles),
        titles="\n".join(lines),
    )

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {config.API_KEY}",
    }
    payload = {
        "model": config.MODEL_NAME,
        "messages": [
            {"role": "system", "content": TRANSLATE_SYSTEM},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.3,
        "stream": False,
    }

    for attempt in range(1, config.API_MAX_RETRIES + 1):
        try:
            resp = requests.post(
                config.API_URL, headers=headers, json=payload,
                timeout=config.API_TIMEOUT, verify=False,
            )
            if resp.status_code != 200:
                logger.warning("翻译API返回 %d (第%d次)", resp.status_code, attempt)
                time.sleep(3 * attempt)
                continue
            raw = resp.json()["choices"][0]["message"]["content"]
            return _parse_translations(raw, len(titles))
        except Exception as exc:
            logger.warning("翻译API异常 (第%d次): %s", attempt, exc)
            time.sleep(3 * attempt)

    logger.error("翻译批次最终失败")
    return {}


def _parse_translations(raw: str, expected: int) -> dict[int, str]:
    """从模型回复解析翻译结果。"""
    text = raw.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1] if "\n" in text else text
        if text.endswith("```"):
            text = text[:-3]
        text = text.strip()
    # 尝试提取 JSON 数组
    start = text.find("[")
    end = text.rfind("]")
    if start != -1 and end != -1:
        try:
            arr = json.loads(text[start:end + 1])
            result = {}
            for item in arr:
                if isinstance(item, dict):
                    idx = item.get("i", item.get("index", 0))
                    cn = item.get("cn", item.get("title", item.get("translated", "")))
                    if cn:
                        result[int(idx)] = cn
                elif isinstance(item, str):
                    # 纯字符串数组，按顺序
                    result[len(result) + 1] = item
            return result
        except json.JSONDecodeError:
            pass
    # 回退：逐行尝试提取
    logger.warning("翻译JSON解析失败，尝试逐行提取")
    result = {}
    for line in text.split("\n"):
        line = line.strip()
        if line and line[0].isdigit():
            parts = line.split(".", 1)
            if len(parts) == 2:
                idx = int(parts[0])
                cn = parts[1].strip().strip('"').strip("'")
                if cn:
                    result[idx] = cn
    return result


def main():
    store = ArticleStore()
    articles = store.all()
    pending = [a for a in articles if not a.title_cn]
    logger.info("共 %d 篇文章，需翻译标题 %d 篇", len(articles), len(pending))

    if not pending:
        logger.info("无需翻译，直接生成网页")
        generate_site(store)
        return

    total_batches = (len(pending) + BATCH_SIZE - 1) // BATCH_SIZE
    logger.info("分为 %d 批，每批最多 %d 篇", total_batches, BATCH_SIZE)

    translated_count = 0
    for bi in range(total_batches):
        batch = pending[bi * BATCH_SIZE:(bi + 1) * BATCH_SIZE]
        logger.info("翻译第 %d/%d 批（%d 篇）...", bi + 1, total_batches, len(batch))

        # 构造 (1-based-index, title) 列表
        titles_with_idx = [(k + 1, batch[k].title) for k in range(len(batch))]
        result = translate_batch(titles_with_idx)

        for k, article in enumerate(batch):
            idx = k + 1
            if idx in result:
                article.title_cn = result[idx]
                store.upsert(article)
                translated_count += 1
            else:
                logger.warning("  未获取到翻译: %s", article.title[:40])

        store.save()
        time.sleep(1)

    store.save()
    logger.info("翻译完成: %d / %d 篇", translated_count, len(pending))

    # 重新生成网页
    logger.info("生成可视化网页...")
    generate_site(store)
    logger.info("✅ 完成！")


if __name__ == "__main__":
    main()
