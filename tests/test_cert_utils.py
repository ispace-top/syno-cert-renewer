from datetime import datetime, timedelta, timezone

import pytest

import cert_utils


def utc(*args) -> datetime:
    return datetime(*args, tzinfo=timezone.utc)


def test_parse_openssl_enddate_valid() -> None:
    expiry = cert_utils.parse_openssl_enddate("notAfter=Jun  7 03:13:12 2027 GMT")
    assert expiry == utc(2027, 6, 7, 3, 13, 12)
    assert expiry is not None and expiry.tzinfo is not None


@pytest.mark.parametrize(
    "output",
    ["", "garbage", "notAfter=not-a-date", "notBefore=Jun 7 03:13:12 2027 GMT"],
)
def test_parse_openssl_enddate_invalid(output: str) -> None:
    assert cert_utils.parse_openssl_enddate(output) is None


def test_needs_renewal_without_cert(monkeypatch) -> None:
    monkeypatch.setattr(cert_utils, "find_existing_certificate", lambda *_: None)
    need, expiry = cert_utils.needs_renewal("example.com", "/output", 30)
    assert need is True
    assert expiry is None


def test_needs_renewal_when_expiring_soon(monkeypatch) -> None:
    expiry = utc(2026, 1, 20)
    monkeypatch.setattr(cert_utils, "find_existing_certificate", lambda *_: "/tmp/cert.pem")
    monkeypatch.setattr(cert_utils, "read_cert_expiry", lambda *_: expiry)

    need, result_expiry = cert_utils.needs_renewal(
        "example.com", "/output", 30, now=utc(2026, 1, 1)
    )
    assert need is True
    assert result_expiry == expiry


def test_needs_renewal_when_valid(monkeypatch) -> None:
    expiry = utc(2026, 4, 1)
    monkeypatch.setattr(cert_utils, "find_existing_certificate", lambda *_: "/tmp/cert.pem")
    monkeypatch.setattr(cert_utils, "read_cert_expiry", lambda *_: expiry)

    need, result_expiry = cert_utils.needs_renewal(
        "example.com", "/output", 30, now=utc(2026, 1, 1)
    )
    assert need is False
    assert result_expiry == expiry


def test_match_domain_exact_and_wildcard() -> None:
    domains = ["example.com", "*.example.com"]
    assert cert_utils.match_domain(domains, "example.com") is True
    assert cert_utils.match_domain(domains, "nas.example.com") is True
    # 通配符不覆盖主域名本身
    assert cert_utils.match_domain(["*.example.com"], "example.com") is False
    # 通配符只覆盖一级子域名
    assert cert_utils.match_domain(["*.example.com"], "a.b.example.com") is False
    assert cert_utils.match_domain(domains, "other.com") is False


def test_verify_certificate_matches_domain(monkeypatch) -> None:
    monkeypatch.setattr(
        cert_utils,
        "read_certificate_domains",
        lambda *_: ["example.com", "*.example.com"],
    )
    ok, message = cert_utils.verify_certificate_matches_domain("/tmp/cert.pem", "example.com")
    assert ok is True
    assert message == ""

    monkeypatch.setattr(cert_utils, "read_certificate_domains", lambda *_: ["example.com"])
    ok, message = cert_utils.verify_certificate_matches_domain("/tmp/cert.pem", "example.com")
    assert ok is False
    assert "泛域名" in message


def test_verify_certificate_without_san(monkeypatch) -> None:
    monkeypatch.setattr(cert_utils, "read_certificate_domains", lambda *_: [])
    ok, message = cert_utils.verify_certificate_matches_domain("/tmp/cert.pem", "example.com")
    assert ok is False
    assert "SAN" in message


def test_validate_cert_files_missing(tmp_path) -> None:
    ok, message = cert_utils.validate_cert_files(str(tmp_path))
    assert ok is False
    assert "不存在" in message


def test_validate_cert_files_valid(tmp_path) -> None:
    (tmp_path / "privkey.pem").write_text(
        "-----BEGIN EC PRIVATE KEY-----\nabc\n-----END EC PRIVATE KEY-----\n"
    )
    (tmp_path / "cert.pem").write_text(
        "-----BEGIN CERTIFICATE-----\nabc\n-----END CERTIFICATE-----\n"
    )
    (tmp_path / "chain.pem").write_text(
        "-----BEGIN CERTIFICATE-----\ndef\n-----END CERTIFICATE-----\n"
    )

    ok, message = cert_utils.validate_cert_files(str(tmp_path))
    assert ok is True
    assert message == ""


def test_validate_cert_files_rejects_encrypted_key(tmp_path) -> None:
    (tmp_path / "privkey.pem").write_text(
        "-----BEGIN ENCRYPTED PRIVATE KEY-----\nabc\n-----END ENCRYPTED PRIVATE KEY-----\n"
    )
    (tmp_path / "cert.pem").write_text(
        "-----BEGIN CERTIFICATE-----\nabc\n-----END CERTIFICATE-----\n"
    )
    (tmp_path / "chain.pem").write_text(
        "-----BEGIN CERTIFICATE-----\ndef\n-----END CERTIFICATE-----\n"
    )

    ok, message = cert_utils.validate_cert_files(str(tmp_path))
    assert ok is False
    assert "密码保护" in message


def test_parse_real_certificate_when_openssl_available(tmp_path) -> None:
    cert_path = tmp_path / "cert.pem"
    key_path = tmp_path / "key.pem"
    import subprocess

    process = subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "90",
            "-subj",
            "/CN=example.com",
            "-addext",
            "subjectAltName=DNS:example.com,DNS:*.example.com",
            "-keyout",
            str(key_path),
            "-out",
            str(cert_path),
        ],
        capture_output=True,
        text=True,
    )
    if process.returncode != 0:
        pytest.skip("当前 openssl 不支持生成测试证书（缺少 -addext 等参数）")

    expiry = cert_utils.read_cert_expiry(str(cert_path))
    assert expiry is not None
    assert expiry - datetime.now(timezone.utc) > timedelta(days=80)
    assert cert_utils.match_domain(cert_utils.read_certificate_domains(str(cert_path)), "example.com")
