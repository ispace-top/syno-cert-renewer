from datetime import datetime, timedelta, timezone

import time_utils


def test_now_local_is_timezone_aware(monkeypatch) -> None:
    monkeypatch.delenv("TZ_OFFSET_HOURS", raising=False)
    value = time_utils.now_local()
    assert value.tzinfo is not None


def test_legacy_fixed_offset(monkeypatch) -> None:
    monkeypatch.setenv("TZ_OFFSET_HOURS", "8")
    value = time_utils.now_local()
    assert value.utcoffset() == timedelta(hours=8)

    monkeypatch.setenv("TZ_OFFSET_HOURS", "-5")
    value = time_utils.now_local()
    assert value.utcoffset() == timedelta(hours=-5)


def test_legacy_fixed_offset_invalid(monkeypatch) -> None:
    monkeypatch.setenv("TZ_OFFSET_HOURS", "abc")
    value = time_utils.now_local()
    assert value.tzinfo is not None


def test_to_local_for_naive_and_aware(monkeypatch) -> None:
    monkeypatch.delenv("TZ_OFFSET_HOURS", raising=False)
    naive = datetime(2026, 1, 1, 12, 0, 0)
    assert time_utils.to_local(naive).tzinfo is not None

    aware = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
    converted = time_utils.to_local(aware)
    assert converted.utcoffset() == aware.astimezone().utcoffset()


def test_format_local() -> None:
    value = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    formatted = time_utils.format_local(value)
    assert formatted == "2026-01-02 03:04:05"
