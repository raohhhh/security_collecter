"""全局配置：API Key、站点列表、采集设置。

API Key 通过环境变量 DASHSCOPE_API_KEY 读取；也可在此处直接填写。
优先级：环境变量 > 本文件 API_KEY 变量。
"""

import os
from pathlib import Path

# ---------- 路径配置 ----------
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
OUTPUT_DIR = BASE_DIR / "output"
TEMPLATE_DIR = BASE_DIR / "templates"
LOG_DIR = BASE_DIR / "logs"
ARTICLES_FILE = DATA_DIR / "articles.json"

for _d in (DATA_DIR, OUTPUT_DIR, LOG_DIR):
    _d.mkdir(parents=True, exist_ok=True)

# ---------- 大模型 API 配置 ----------
# 阿里百炼 GLM-5.3（OpenAI 兼容接口）
# API_KEY = os.environ.get("DASHSCOPE_API_KEY", "sk-15410d534bd040498b2a083f08bb2dac")
API_KEY = os.environ.get("DASHSCOPE_API_KEY", "sk-51e7055ba0404ff7bd3cb772c0a78d35")
API_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
MODEL_NAME = "glm-5.3"
TEMPERATURE = 0.3
# 单篇文章送入大模型的最大正文字符数（防止超长）
MAX_CONTENT_CHARS = 12000
# API 请求超时（秒）
API_TIMEOUT = 120
# API 失败重试次数
API_MAX_RETRIES = 3

# ---------- 采集配置 ----------
# 仅采集此日期之后发布的文章（2025 年至今）
SINCE_DATE = "2026-01-01"
# HTTP 请求通用设置
REQUEST_TIMEOUT = 30
REQUEST_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8",
}
# 每篇文章抓取之间的间隔（秒），降低被封风险
FETCH_DELAY = 0.8

# ---------- 站点列表 ----------
# 每个站点对应 collectors 目录下的一个采集器模块（去掉 collectors. 前缀的模块名）。
SITES = [
    {"name": "enea", "module": "enea", "url": "https://www.enea.com/insights/"},
    {"name": "p1sec", "module": "p1sec", "url": "https://www.p1sec.com/blog"},
    {
        "name": "citizenlab",
        "module": "citizenlab",
        "url": "https://citizenlab.ca/reports/",
        "rss": "https://citizenlab.ca/feed",
    },
    {
        "name": "crowdstrike",
        "module": "crowdstrike",
        "url": "https://www.crowdstrike.com/en-us/blog/",
    },
    {
        "name": "ptsecurity",
        "module": "ptsecurity",
        "url": "https://global.ptsecurity.com/en/research/pt-esc-threat-intelligence/",
        "analytics_url": "https://global.ptsecurity.com/en/research/analytics/",
    },
    {"name": "checkpoint", "module": "checkpoint", "url": "https://blog.checkpoint.com/security/"},
    {"name": "cellusys", "module": "cellusys", "url": "https://cellusys.com/telecoms-conversation"},
    {"name": "xz", "module": "xz", "url": "https://xz.aliyun.com/"},
    {"name": "anquanke", "module": "anquanke", "url": "https://www.anquanke.com/"},
]

# ---------- 模式二调度配置 ----------
# 每天执行一次的触发时间（24h 制）
MONITOR_RUN_TIME = {"hour": 9, "minute": 0}
