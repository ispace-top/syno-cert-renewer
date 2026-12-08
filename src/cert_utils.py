"""证书检查、解析与验证工具。

这些函数不依赖全局配置，便于单元测试与复用。
"""
import logging
import os
import re
import subprocess
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Tuple

OPENSSL_TIMEOUT_SECONDS = 10
ACME_STORE_PATH = "/root/.acme.sh"

_ENDDATE_FORMAT = "%b %d %H:%M:%S %Y %Z"


def parse_openssl_enddate(output: str) -> Optional[datetime]:
    """解析 `openssl x509 -noout -enddate` 的输出，返回带 UTC 时区的 datetime。"""
    prefix = "notAfter="
    if not output or not output.startswith(prefix):
        return None
    raw = output[len(prefix):].strip()
    try:
        parsed = datetime.strptime(raw, _ENDDATE_FORMAT)
    except ValueError:
        return None
    return parsed.replace(tzinfo=timezone.utc)


def read_cert_expiry(cert_path: str) -> Optional[datetime]:
    """读取证书到期时间；失败（文件不存在、格式错误、openssl 超时）返回 None。"""
    if not os.path.isfile(cert_path) or os.path.getsize(cert_path) == 0:
        return None
    try:
        process = subprocess.run(
            ["openssl", "x509", "-noout", "-enddate", "-in", cert_path],
            capture_output=True,
            text=True,
            timeout=OPENSSL_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        logging.warning("读取证书文件 '%s' 失败: %s", cert_path, error)
        return None

    if process.returncode != 0:
        logging.warning("解析证书文件 '%s' 失败: %s", cert_path, (process.stderr or "").strip())
        return None
    return parse_openssl_enddate(process.stdout.strip())


def find_existing_certificate(domain: str, output_path: str) -> Optional[str]:
    """按优先级查找本地证书文件：输出目录 → acme.sh 的 EC 证书 → acme.sh 的 RSA 证书。"""
    candidates = [
        os.path.join(output_path, "cert.pem"),
        os.path.join(ACME_STORE_PATH, f"{domain}_ecc", f"{domain}.cer"),
        os.path.join(ACME_STORE_PATH, domain, f"{domain}.cer"),
    ]
    for path in candidates:
        if os.path.exists(path) and os.path.getsize(path) > 0:
            return path
    return None


def needs_renewal(
    domain: str,
    output_path: str,
    days_before_expiry: int,
    now: Optional[datetime] = None,
) -> Tuple[bool, Optional[datetime]]:
    """判断证书是否需要续签。

    :param domain: 域名（不含 `*.` 前缀）
    :param output_path: 证书输出目录
    :param days_before_expiry: 到期前多少天开始续签
    :param now: 当前时间（默认 UTC now，便于测试注入）
    :returns: (是否需要续签, 证书到期时间)
    """
    current = now or datetime.now(timezone.utc)
    logging.info("开始检查域名 '%s' 的证书状态...", domain)

    cert_file = find_existing_certificate(domain, output_path)
    if cert_file is None:
        logging.info("未找到本地证书文件，将申请新证书。")
        return True, None

    logging.info("检查本地证书文件: %s", cert_file)
    expiry = read_cert_expiry(cert_file)
    if expiry is None:
        logging.warning("无法解析证书有效期，将默认需要续签以确保安全。")
        return True, None

    time_left = expiry - current
    logging.info(
        "域名 '%s' 的证书将于 %s 天后过期（%s 到期）。",
        domain,
        max(time_left.days, 0),
        expiry.strftime("%Y-%m-%d"),
    )
    if time_left < timedelta(days=days_before_expiry):
        logging.info("证书剩余时间小于阈值 %s 天，需要续签。", days_before_expiry)
        return True, expiry
    logging.info("证书有效期尚足，无需续签。")
    return False, expiry


def read_certificate_domains(cert_path: str) -> List[str]:
    """读取证书 SAN 中的域名列表。"""
    if not os.path.isfile(cert_path):
        return []
    try:
        process = subprocess.run(
            ["openssl", "x509", "-noout", "-text", "-in", cert_path],
            capture_output=True,
            text=True,
            timeout=OPENSSL_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    if process.returncode != 0:
        return []
    domains = re.findall(r"DNS:([^,\s]+)", process.stdout)
    return list(dict.fromkeys(domain.strip().lower() for domain in domains))


def match_domain(cert_domains: List[str], domain: str) -> bool:
    """判断域名是否被证书覆盖（支持单层通配符）。"""
    target = domain.lower().lstrip("*.")
    for item in cert_domains:
        candidate = item.lower()
        if candidate == target:
            return True
        # 通配符只覆盖一级子域名，不覆盖主域名本身
        if candidate.startswith("*."):
            suffix = candidate[2:]
            if target.endswith("." + suffix):
                prefix = target[: -(len(suffix) + 1)]
                if prefix and "." not in prefix:
                    return True
    return False


def verify_certificate_matches_domain(cert_path: str, domain: str) -> Tuple[bool, str]:
    """校验证书是否同时包含主域名与泛域名。"""
    base_domain = domain.lower().lstrip("*.")
    domains = read_certificate_domains(cert_path)
    if not domains:
        return False, "无法从证书中读取域名（SAN 为空或解析失败）"
    if not match_domain(domains, base_domain):
        return False, f"证书不包含域名 {base_domain}（实际: {', '.join(domains)}）"
    wildcard = f"*.{base_domain}"
    if wildcard not in domains:
        return False, f"证书不包含泛域名 {wildcard}（实际: {', '.join(domains)}）"
    return True, ""


def validate_cert_files(output_path: str) -> Tuple[bool, str]:
    """验证生成的证书文件是否符合群晖要求（PEM 格式、非空、私钥无密码）。"""
    required = [
        (os.path.join(output_path, "privkey.pem"), "私钥", "key"),
        (os.path.join(output_path, "cert.pem"), "证书", "cert"),
        (os.path.join(output_path, "chain.pem"), "中间证书", "cert"),
    ]
    errors: List[str] = []
    for file_path, label, kind in required:
        if not os.path.exists(file_path):
            errors.append(f"{label}文件不存在: {file_path}")
            continue
        if os.path.getsize(file_path) == 0:
            errors.append(f"{label}文件为空: {file_path}")
            continue
        try:
            with open(file_path, "r", encoding="utf-8") as file:
                content = file.read()
        except OSError as error:
            errors.append(f"读取{label}文件时出错: {error}")
            continue

        if kind == "key":
            key_headers = (
                "-----BEGIN PRIVATE KEY-----",
                "-----BEGIN EC PRIVATE KEY-----",
                "-----BEGIN RSA PRIVATE KEY-----",
            )
            if not any(header in content for header in key_headers):
                errors.append(f"{label}文件格式不正确，应为 PEM 格式")
            if "ENCRYPTED" in content.upper():
                errors.append(f"{label}文件不能有密码保护")
        else:
            if "-----BEGIN CERTIFICATE-----" not in content or "-----END CERTIFICATE-----" not in content:
                errors.append(f"{label}文件格式不正确，应为 X.509 PEM 格式")

    if errors:
        return False, "; ".join(errors)
    logging.info("证书文件验证通过，符合群晖要求")
    return True, ""
