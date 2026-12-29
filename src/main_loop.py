#!/usr/bin/env python3
"""证书续签循环执行程序。

在容器内以「常驻循环」方式运行：启动后立即执行一次检查，之后根据
「检查间隔」与「证书到期时间」计算下次运行时间，替代 cron 定时任务，
避免容器重启导致的 cron 丢失问题。
"""
import json
import logging
import os
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from typing import Optional

# 添加项目 src 目录到 Python 路径（容器内为 /app/src）
sys.path.append("/app/src")

from config_manager import ConfigManager  # noqa: E402
from time_utils import format_local, now_local, to_local  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger(__name__)

STATE_FILE_PATH = "/app/.scheduler_state"
CHECK_TIMEOUT_SECONDS = 900  # acme.sh DNS 验证可能较慢，给足 15 分钟
SLEEP_CHUNK_SECONDS = 60
# 状态文件中的计划时间已过时（旧版本残留、子进程崩溃未保存状态等）的重试退避，
# 与 main.py 的失败退避保持一致，避免立即重跑形成每分钟一次的循环
PAST_SCHEDULE_RETRY_DELAY = timedelta(hours=1)

STOP_REQUESTED = threading.Event()
_current_process: Optional[subprocess.Popen] = None
_process_lock = threading.Lock()


def _handle_signal(signum, _frame) -> None:
    """收到 SIGTERM/SIGINT 时优雅退出，并终止正在执行的子进程。"""
    logger.info("收到退出信号 (%s)，正在停止...", signum)
    STOP_REQUESTED.set()
    with _process_lock:
        process = _current_process
        if process is not None and process.poll() is None:
            process.terminate()


def load_scheduler_state() -> dict:
    if os.path.exists(STATE_FILE_PATH):
        try:
            with open(STATE_FILE_PATH, "r", encoding="utf-8") as file:
                return json.load(file)
        except (OSError, json.JSONDecodeError) as error:
            logger.warning("无法加载调度器状态: %s", error)
    return {}


def save_scheduler_state(state: dict) -> None:
    try:
        with open(STATE_FILE_PATH, "w", encoding="utf-8") as file:
            json.dump(state, file)
    except OSError as error:
        logger.warning("无法保存调度器状态: %s", error)


def run_certificate_check() -> bool:
    """运行一次证书检查与更新子进程，并实时转发日志。"""
    global _current_process
    logger.info("开始执行证书检查与更新任务...")

    try:
        process = subprocess.Popen(
            ["python", "/app/src/main.py"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        with _process_lock:
            _current_process = process

        def pump_output() -> None:
            assert process.stdout is not None
            for line in process.stdout:
                print(line, end="", flush=True)

        reader = threading.Thread(target=pump_output, daemon=True)
        reader.start()

        try:
            process.wait(timeout=CHECK_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            logger.error("证书检查与更新任务执行超时（%s 秒），终止子进程", CHECK_TIMEOUT_SECONDS)
            process.kill()
            process.wait()
            return False

        reader.join(timeout=5)

        if STOP_REQUESTED.is_set():
            logger.info("任务因退出信号被中断")
            return False
        if process.returncode == 0:
            logger.info("证书检查与更新任务执行成功")
        else:
            logger.error("证书检查与更新任务执行失败，返回码: %s", process.returncode)
        return process.returncode == 0
    except OSError as error:
        logger.error("无法启动证书检查任务: %s", error)
        return False
    finally:
        with _process_lock:
            _current_process = None


def calculate_next_run_time() -> datetime:
    """计算下次运行时间：取固定间隔与状态文件中更早的时间。

    本函数只在一次检查刚运行完后调用，因此状态文件中的计划时间若已过，
    说明上一轮没有保存出未来的计划时间（失败退避应由 main.py 保存），
    此时按退避间隔推迟，而不是立即重跑。
    """
    config_manager = ConfigManager()
    now = now_local()
    next_run = now + timedelta(days=config_manager.cert_check_interval_days)

    state = load_scheduler_state()
    raw = state.get("next_run_time")
    if raw:
        try:
            scheduled = datetime.fromisoformat(raw)
            scheduled = to_local(scheduled)
            if scheduled <= now:
                logger.warning(
                    "状态文件中的计划运行时间 %s 已过，按失败退避在 %s 后重试",
                    format_local(scheduled),
                    PAST_SCHEDULE_RETRY_DELAY,
                )
                scheduled = now + PAST_SCHEDULE_RETRY_DELAY
            next_run = min(next_run, scheduled)
        except (TypeError, ValueError) as error:
            logger.warning("无法解析状态文件中的下次运行时间: %s", error)
    return next_run


def _sleep_until(next_run_time: datetime) -> None:
    """分片睡眠，便于及时响应退出信号。"""
    while not STOP_REQUESTED.is_set():
        remaining = (next_run_time - now_local()).total_seconds()
        if remaining <= 0:
            return
        time.sleep(min(remaining, SLEEP_CHUNK_SECONDS))


def main() -> int:
    logger.info("=== 证书续签服务启动 ===")
    logger.info("⭐ 如果这个项目对你有帮助，欢迎点个 Star：https://github.com/ispace-top/syno-cert-renewer")
    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    logger.info("首次启动，立即执行证书检查任务")
    run_certificate_check()

    while not STOP_REQUESTED.is_set():
        try:
            next_run_time = calculate_next_run_time()
            sleep_seconds = (next_run_time - now_local()).total_seconds()
            if sleep_seconds > 0:
                logger.info(
                    "下次运行时间: %s（约 %.1f 小时后）",
                    format_local(next_run_time),
                    sleep_seconds / 3600,
                )
                _sleep_until(next_run_time)
                if STOP_REQUESTED.is_set():
                    break
                run_certificate_check()
            else:
                logger.warning("计划的执行时间已过，立即执行任务")
                run_certificate_check()
                time.sleep(min(60, SLEEP_CHUNK_SECONDS))
        except Exception as error:  # noqa: BLE001 - 主循环需要兜底，避免服务退出
            logger.error("主循环中发生异常: %s", error)
            time.sleep(60)

    logger.info("证书续签服务已退出")
    return 0


if __name__ == "__main__":
    sys.exit(main())
