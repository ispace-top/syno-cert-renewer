import utils


def test_truncate_short_text_unchanged() -> None:
    assert utils.truncate_bytes("hello", 100) == "hello"


def test_truncate_ascii() -> None:
    result = utils.truncate_bytes("a" * 100, 10)
    assert len(result.encode("utf-8")) <= 10
    assert result.endswith("…")


def test_truncate_multibyte_safely() -> None:
    result = utils.truncate_bytes("中" * 1000, 50)
    assert len(result.encode("utf-8")) <= 50
    assert "�" not in result
    assert result.endswith("…")


def test_truncate_handles_none() -> None:
    assert utils.truncate_bytes(None, 10) == ""


def test_build_notification_text_prefers_details() -> None:
    assert utils.build_notification_text("success", "example.com", "details") == "details"


def test_build_notification_text_fallback() -> None:
    success = utils.build_notification_text("success", "example.com")
    assert "成功" in success
    assert "example.com" in success

    failure = utils.build_notification_text("failure", "example.com", "")
    assert "失败" in failure
