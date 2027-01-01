"""main.py 失败退避的回归测试（issue #2）。

证书进入续签窗口后 compute_next_run_time() 算出的时间在过去，失败分支
若保存该时间，main_loop 会约每分钟重跑一次并重复发送失败通知；
无证书时首次失败又要等满检查间隔。失败分支应统一退避 1 小时，
成功 / 无需续签的调度保持不变。
"""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

import main

NOW = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)
# 已进入续签窗口（剩余 10 天 < 阈值 30 天）：compute_next_run_time 结果在过去
EXPIRY_IN_WINDOW = NOW + timedelta(days=10)


@pytest.fixture
def scheduled(monkeypatch):
    """固定当前时间与检查间隔，捕获保存的下次运行时间。"""
    captured = {}
    monkeypatch.setattr(main, "now_local", lambda: NOW)
    monkeypatch.setattr(main, "config_mgr", SimpleNamespace(cert_check_interval_days=7))
    monkeypatch.setattr(main, "RENEW_DAYS_BEFORE_EXPIRY", 30)
    monkeypatch.setattr(main, "_validate_or_exit", lambda: None)
    monkeypatch.setattr(
        main, "save_scheduler_state", lambda next_run: captured.update(next_run=next_run)
    )
    monkeypatch.setattr(main, "save_run_state", lambda *args: None)
    monkeypatch.setattr(main, "dispatch_notification", lambda *args, **kwargs: None)
    return captured


def test_failure_next_run_time_is_one_hour_later(monkeypatch) -> None:
    monkeypatch.setattr(main, "now_local", lambda: NOW)
    assert main.compute_failure_next_run_time() == NOW + timedelta(hours=1)


@pytest.mark.parametrize("expiry", [EXPIRY_IN_WINDOW, None])
def test_issue_failure_backs_off_one_hour(scheduled, monkeypatch, expiry) -> None:
    monkeypatch.setattr(main, "needs_renewal", lambda *args: (True, expiry))
    monkeypatch.setattr(main, "setup_acme_account", lambda: True)
    monkeypatch.setattr(main, "issue_or_renew_cert", lambda: (False, "DNS 凭证错误"))

    assert main.main() == 1
    assert scheduled["next_run"] == NOW + timedelta(hours=1)


def test_rate_limited_failure_still_backs_off_one_hour(scheduled, monkeypatch) -> None:
    monkeypatch.setattr(main, "needs_renewal", lambda *args: (True, EXPIRY_IN_WINDOW))
    monkeypatch.setattr(main, "setup_acme_account", lambda: True)
    monkeypatch.setattr(
        main, "issue_or_renew_cert", lambda: (False, "urn:ietf:params:acme:error:rateLimited")
    )

    assert main.main() == 1
    assert scheduled["next_run"] == NOW + timedelta(hours=1)


def test_account_setup_failure_backs_off_one_hour(scheduled, monkeypatch) -> None:
    monkeypatch.setattr(main, "needs_renewal", lambda *args: (True, EXPIRY_IN_WINDOW))
    monkeypatch.setattr(main, "setup_acme_account", lambda: False)

    assert main.main() == 1
    assert scheduled["next_run"] == NOW + timedelta(hours=1)


def test_install_failure_backs_off_one_hour(scheduled, monkeypatch) -> None:
    monkeypatch.setattr(main, "needs_renewal", lambda *args: (True, EXPIRY_IN_WINDOW))
    monkeypatch.setattr(main, "setup_acme_account", lambda: True)
    monkeypatch.setattr(main, "issue_or_renew_cert", lambda: (True, ""))
    monkeypatch.setattr(main, "deploy_to_synology", lambda: (True, ""))
    monkeypatch.setattr(main, "install_cert", lambda: (False, "安装失败"))

    assert main.main() == 1
    assert scheduled["next_run"] == NOW + timedelta(hours=1)


def test_validation_failure_backs_off_one_hour(scheduled, monkeypatch) -> None:
    monkeypatch.setattr(main, "needs_renewal", lambda *args: (True, EXPIRY_IN_WINDOW))
    monkeypatch.setattr(main, "setup_acme_account", lambda: True)
    monkeypatch.setattr(main, "issue_or_renew_cert", lambda: (True, ""))
    monkeypatch.setattr(main, "deploy_to_synology", lambda: (True, ""))
    monkeypatch.setattr(main, "install_cert", lambda: (True, ""))
    monkeypatch.setattr(main, "validate_cert_files", lambda path: (False, "文件损坏"))
    monkeypatch.setattr(
        main, "verify_certificate_matches_domain", lambda path, domain: (True, "")
    )
    monkeypatch.setattr(main, "read_cert_expiry", lambda path: NOW + timedelta(days=90))

    assert main.main() == 1
    assert scheduled["next_run"] == NOW + timedelta(hours=1)


def test_config_error_saves_backoff_schedule(monkeypatch) -> None:
    captured = {}
    monkeypatch.setattr(main, "now_local", lambda: NOW)
    monkeypatch.setattr(main, "validate_config", lambda: ["缺少 DOMAIN"])
    monkeypatch.setattr(
        main, "save_scheduler_state", lambda next_run: captured.update(next_run=next_run)
    )
    monkeypatch.setattr(main, "dispatch_notification", lambda *args, **kwargs: None)

    with pytest.raises(SystemExit) as excinfo:
        main._validate_or_exit()

    assert excinfo.value.code == 1
    assert captured["next_run"] == NOW + timedelta(hours=1)


def test_noop_schedule_unchanged(scheduled, monkeypatch) -> None:
    # 证书还剩 60 天：下次运行取检查间隔（7 天），与修复前一致
    monkeypatch.setattr(
        main, "needs_renewal", lambda *args: (False, NOW + timedelta(days=60))
    )

    assert main.main() == 0
    assert scheduled["next_run"] == NOW + timedelta(days=7)
