"""模式二：持久化监控 —— 每天定时检查各网站更新并处理新文章。

使用 APScheduler 进程内调度，启动后常驻运行。
按 config.MONITOR_RUN_TIME 配置每天触发一次，仅处理新增文章。

用法：
    python run_monitor.py                 # 每天 09:00 自动运行
    python run_monitor.py --run-now       # 启动时立即执行一次再进入定时
    python run_monitor.py --interval 6    # 改为每 6 小时执行一次
"""

from __future__ import annotations

import sys
import threading
import logging
import argparse
from datetime import datetime

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

import config
from run_collect import run as run_collect

# ---- 日志配置 ----
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(
            str(config.LOG_DIR / "monitor.log"), encoding="utf-8"
        ),
    ],
)
logger = logging.getLogger("monitor")

# 防止定时任务和 --run-now 并发执行
_job_lock = threading.Lock()


def monitor_job():
    """定时任务：执行一次采集与分析。"""
    # 非阻塞获取锁，若上一个任务仍在运行则跳过
    if not _job_lock.acquire(blocking=False):
        logger.info("⏭️ 上一个采集任务仍在运行，跳过本次调度")
        return
    try:
        start = datetime.now()
        logger.info("🔄 定时采集任务开始 @ %s", start.strftime("%Y-%m-%d %H:%M:%S"))
        run_collect()
        elapsed = (datetime.now() - start).total_seconds()
        logger.info("✅ 定时采集任务完成，耗时 %.0f 秒", elapsed)
    except Exception:
        logger.exception("定时采集任务异常")
    finally:
        _job_lock.release()


def main():
    parser = argparse.ArgumentParser(description="知识收集程序 - 模式二：持久化监控")
    parser.add_argument("--run-now", action="store_true", help="启动时立即执行一次")
    parser.add_argument(
        "--interval", type=int, metavar="HOURS",
        help="改为每 N 小时执行一次（默认每天一次）",
    )
    args = parser.parse_args()

    scheduler = BlockingScheduler(timezone="Asia/Shanghai")

    if args.interval:
        trigger = IntervalTrigger(hours=args.interval)
        logger.info("调度模式：每 %d 小时执行一次", args.interval)
    else:
        trigger = CronTrigger(**config.MONITOR_RUN_TIME)
        run_time = "{hour:02d}:{minute:02d}".format(**config.MONITOR_RUN_TIME)
        logger.info("调度模式：每天 %s 执行一次", run_time)

    scheduler.add_job(
        monitor_job, trigger,
        id="daily_collect",
        max_instances=1,
        coalesce=True,            # 多次漏触只补执行一次
        misfire_grace_time=3600,  # 允许 1 小时内的延迟补执行
    )

    if args.run_now:
        logger.info("立即执行一次采集...")
        # 用调度器添加一次性任务（而非裸线程），受 max_instances 约束
        from apscheduler.triggers.date import DateTrigger
        scheduler.add_job(
            monitor_job, DateTrigger(),
            id="run_now",
            misfire_grace_time=60,
        )

    logger.info("监控服务已启动，按 Ctrl+C 退出")
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        logger.info("监控服务已停止")


if __name__ == "__main__":
    main()
