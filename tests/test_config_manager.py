import json

import pytest

from config_manager import ConfigManager


@pytest.fixture(autouse=True)
def reset_singleton(monkeypatch):
    ConfigManager._instance = None
    ConfigManager._initialized = False
    monkeypatch.delenv("TZ_OFFSET_HOURS", raising=False)
    yield
    ConfigManager._instance = None
    ConfigManager._initialized = False


def write_config(tmp_path, payload: dict) -> str:
    path = tmp_path / "config.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return str(path)


def new_manager(path: str) -> ConfigManager:
    """重置单例后创建新的 ConfigManager（环境变量在初始化时缓存）。"""
    ConfigManager._instance = None
    ConfigManager._initialized = False
    return ConfigManager(path)


def test_loads_nested_file_config(tmp_path) -> None:
    path = write_config(
        tmp_path,
        {"general": {"domain": "example.com", "renew_days_before_expiry": 21}},
    )
    manager = ConfigManager(path)
    assert manager.get("general.domain") == "example.com"
    assert manager.renew_days_before_expiry == 21


def test_env_overrides_file(tmp_path, monkeypatch) -> None:
    path = write_config(tmp_path, {"general": {"domain": "file.example.com"}})
    monkeypatch.setenv("DOMAIN", "env.example.com")
    manager = ConfigManager(path)
    assert manager.get("general.domain", "DOMAIN") == "env.example.com"


def test_env_lookup_is_case_insensitive(tmp_path, monkeypatch) -> None:
    path = write_config(tmp_path, {})
    monkeypatch.setenv("wecom_corp_id", "corp-id")
    manager = ConfigManager(path)
    assert manager.get("notifiers.wecom.corp_id", "WECOM_CORP_ID") == "corp-id"


def test_boolean_env_conversion(tmp_path, monkeypatch) -> None:
    path = write_config(tmp_path, {})
    monkeypatch.setenv("AUTO_DEPLOY_TO_SYNOLOGY", "yes")
    manager = new_manager(path)
    assert manager.get("synology.auto_deploy", "AUTO_DEPLOY_TO_SYNOLOGY", False) is True

    monkeypatch.setenv("AUTO_DEPLOY_TO_SYNOLOGY", "0")
    manager = new_manager(path)
    assert manager.get("synology.auto_deploy", "AUTO_DEPLOY_TO_SYNOLOGY", True) is False


def test_missing_config_file_falls_back_to_env(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOMAIN", "env.example.com")
    manager = ConfigManager(str(tmp_path / "missing.json"))
    assert manager.get("general.domain", "DOMAIN") == "env.example.com"


def test_invalid_json_file_does_not_crash(tmp_path, monkeypatch) -> None:
    path = tmp_path / "config.json"
    path.write_text("{invalid", encoding="utf-8")
    monkeypatch.setenv("DOMAIN", "env.example.com")
    manager = ConfigManager(str(path))
    assert manager.get("general.domain", "DOMAIN") == "env.example.com"


def test_interval_days_valid_and_invalid(tmp_path, monkeypatch) -> None:
    path = write_config(tmp_path, {"general": {"cert_check_interval_days": 3}})
    manager = new_manager(path)
    assert manager.cert_check_interval_days == 3

    monkeypatch.setenv("CERT_CHECK_INTERVAL_DAYS", "abc")
    assert new_manager(path).cert_check_interval_days == 7

    monkeypatch.setenv("CERT_CHECK_INTERVAL_DAYS", "0")
    assert new_manager(path).cert_check_interval_days == 1


def test_default_values_when_nothing_configured(tmp_path) -> None:
    path = write_config(tmp_path, {})
    manager = ConfigManager(path)
    assert manager.get("general.missing", default="fallback") == "fallback"
    assert manager.cert_check_interval_days == 7
    assert manager.renew_days_before_expiry == 30
