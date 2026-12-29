"""main_loop.py 调度时间的回归测试（issue #2）。

状态文件中的计划时间已过时（旧版本残留、子进程崩溃未保存状态等）
不应立即重跑，而应按失败退避推迟，避免约每分钟一次的重试循环。
"""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

import main_loop

NOW = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)


@pytest.fixture
def loop_env(monkeypatch):
    monkeypatch.setattr(main_loop, "now_local", lambda: NOW)
    monkeypatch.setattr(
        main_loop, "ConfigManager", lambda: SimpleNamespace(cert_check_interval_days=7)
    )
    return monkeypatch


def test_past_scheduled_time_backs_off_one_hour(loop_env) -> None:
    past = (NOW - timedelta(days=20)).isoformat()
    loop_env.setattr(main_loop, "load_scheduler_state", lambda: {"next_run_time": past})

    assert main_loop.calculate_next_run_time() == NOW + timedelta(hours=1)


def test_future_scheduled_time_unchanged(loop_env) -> None:
    future = NOW + timedelta(hours=2)
    loop_env.setattr(
        main_loop, "load_scheduler_state", lambda: {"next_run_time": future.isoformat()}
    )

    assert main_loop.calculate_next_run_time() == future


def test_no_state_uses_check_interval(loop_env) -> None:
    loop_env.setattr(main_loop, "load_scheduler_state", lambda: {})

    assert main_loop.calculate_next_run_time() == NOW + timedelta(days=7)
