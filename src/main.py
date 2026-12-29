"""Synology 泛域名证书自动申请 / 续签工具（单次执行入口）。

流程：
1. 校验配置
2. 检查本地证书是否需要续签（openssl 本地文件检查，避免 CDN/代理干扰）
3. 需要续签时：注册 acme.sh 账户 → DNS-01 申请/续签泛域名证书
4. 可选：通过 acme.sh 的 synology_dsm deploy hook 自动部署到 DSM
5. 安装证书到输出目录并校验（PEM 格式 / 域名 / 有效期）
6. 发送企业微信通知，并保存下次运行时间供 main_loop.py 使用
"""
import json
import logging
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta
from typing import List, Optional, Tuple

from cert_utils import (
    needs_renewal,
    read_cert_expiry,
    validate_cert_files,
    verify_certificate_matches_domain,
)
from config_manager import ConfigManager
from notifiers.notification_manager import NotificationManager
from time_utils import format_local, now_local, to_local

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    stream=sys.stdout,
)

config_mgr = ConfigManager()
notification_mgr = NotificationManager()

ACME_SH_PATH = "/root/.acme.sh/acme.sh"
STATE_FILE_PATH = "/app/.last_run"
SCHEDULER_STATE_FILE_PATH = "/app/.scheduler_state"
DEFAULT_RENEW_DAYS = 30
DEFAULT_CHECK_INTERVAL_DAYS = 7
ACME_COMMAND_TIMEOUT = 600
# 失败退避：失败后至少间隔这么久再重试，避免持续性故障时每分钟重试并刷通知
FAILURE_RETRY_DELAY = timedelta(hours=1)
DOMAIN_PATTERN = re.compile(r"^(?!-)[A-Za-z0-9-]{1,63}(?<!-)(\.(?!-)[A-Za-z0-9-]{1,63}(?<!-))+$")
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
RATE_LIMIT_MARKERS = ("urn:ietf:params:acme:error:rateLimited", "too many certificates", "rateLimited")


# ---------------------------------------------------------------------------
# 配置加载
# ---------------------------------------------------------------------------
def _to_int(value, default: int, minimum: int = 0) -> int:
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        logging.warning("配置值 '%s' 不是合法整数，使用默认值 %s", value, default)
        return default
    return max(parsed, minimum)


def _load_domain() -> str:
    raw = str(config_mgr.get("general.domain", "DOMAIN") or "").strip()
    if raw.startswith("*."):
        logging.warning("DOMAIN 不需要包含 '*.' 前缀，已自动去除（会同时申请泛域名）。")
        raw = raw[2:]
    return raw


DOMAIN = _load_domain()
DNS_API = str(config_mgr.get("general.dns_api", "DNS_API") or "").strip()
ACME_EMAIL = str(config_mgr.get("general.acme_email", "ACME_EMAIL") or "").strip()
CERT_OUTPUT_PATH = str(
    config_mgr.get("general.cert_output_path", "CERT_OUTPUT_PATH", "/output") or "/output"
)
RENEW_DAYS_BEFORE_EXPIRY = _to_int(
    config_mgr.get("general.renew_days_before_expiry", "RENEW_DAYS_BEFORE_EXPIRY", DEFAULT_RENEW_DAYS),
    DEFAULT_RENEW_DAYS,
    minimum=1,
)

AUTO_DEPLOY_TO_SYNOLOGY = config_mgr.get("synology.auto_deploy", "AUTO_DEPLOY_TO_SYNOLOGY", False)
SYNO_USERNAME = str(config_mgr.get("synology.username", "SYNO_USERNAME") or "").strip()
SYNO_PASSWORD = str(config_mgr.get("synology.password", "SYNO_PASSWORD") or "")
SYNO_PORT = str(config_mgr.get("synology.port", "SYNO_PORT") or "").strip()
SYNO_SCHEME = str(config_mgr.get("synology.scheme", "SYNO_SCHEME") or "").strip()
SYNO_HOSTNAME = str(config_mgr.get("synology.hostname", "SYNO_HOSTNAME") or "").strip()
SYNO_CERTIFICATE = str(config_mgr.get("synology.certificate", "SYNO_CERTIFICATE", "") or "").strip()
SYNO_CREATE = str(config_mgr.get("synology.create", "SYNO_CREATE", "1") or "1").strip()


# ---------------------------------------------------------------------------
# 通知 / 状态
# ---------------------------------------------------------------------------
def dispatch_notification(status: str, details: str) -> None:
    """发送通知；通知器自身异常不影响主流程。"""
    notification_mgr.dispatch(status, DOMAIN, details=details)


def save_scheduler_state(next_run_time: datetime) -> None:
    """保存调度器状态（下次运行时间）。"""
    try:
        with open(SCHEDULER_STATE_FILE_PATH, "w", encoding="utf-8") as file:
            json.dump({"next_run_time": next_run_time.isoformat()}, file)
    except OSError as error:
        logging.warning("无法保存调度器状态: %s", error)


def save_run_state(expiry_date: Optional[datetime], need_renew: bool, next_run_time: datetime) -> None:
    """保存最近一次运行信息（便于排查问题）。"""
    try:
        with open(STATE_FILE_PATH, "w", encoding="utf-8") as file:
            json.dump(
                {
                    "last_run": now_local().isoformat(),
                    "expiry_date": expiry_date.isoformat() if expiry_date else None,
                    "need_renew": need_renew,
                    "next_run_time": next_run_time.isoformat(),
                },
                file,
            )
    except OSError as error:
        logging.warning("无法保存运行状态: %s", error)


def compute_next_run_time(expiry_date: Optional[datetime]) -> datetime:
    """计算下次运行时间：取「固定检查间隔」与「证书到期前 N 天」中较早者。"""
    next_run = now_local() + timedelta(days=config_mgr.cert_check_interval_days)
    if expiry_date is not None:
        horizon = expiry_date - timedelta(days=max(RENEW_DAYS_BEFORE_EXPIRY - 1, 0))
        next_run = min(next_run, to_local(horizon))
    return next_run


def compute_failure_next_run_time() -> datetime:
    """计算失败后的下次运行时间：固定退避 FAILURE_RETRY_DELAY 后重试。

    不能复用 compute_next_run_time()：证书进入续签窗口后它算出的时间
    已经在过去，main_loop 看到计划时间已过会立即重跑，形成约每分钟
    一次的重试与失败通知；无证书时它又是完整的检查间隔（默认 7 天），
    临时故障恢复后要等太久。
    """
    return now_local() + FAILURE_RETRY_DELAY


# ---------------------------------------------------------------------------
# 命令执行
# ---------------------------------------------------------------------------
def run_command(command: List[str], env_vars: Optional[dict] = None, timeout: int = ACME_COMMAND_TIMEOUT):
    """执行命令并返回 (是否成功, 输出)。失败时输出同时包含 stdout 与 stderr。"""
    env = os.environ.copy()
    if env_vars:
        env.update(env_vars)
    readable_command = " ".join(command)
    try:
        process = subprocess.run(
            command,
            check=True,
            capture_output=True,
            text=True,
            env=env,
            timeout=timeout,
        )
        logging.info("命令 '%s' 执行成功。", readable_command)
        logging.debug("输出:\n%s", process.stdout)
        return True, process.stdout
    except subprocess.TimeoutExpired:
        error_message = f"命令 '{readable_command}' 执行超时（{timeout} 秒）"
        logging.error(error_message)
        return False, error_message
    except subprocess.CalledProcessError as error:
        combined = f"{error.stdout or ''}\n{error.stderr or ''}".strip()
        logging.error(
            "命令 '%s' 执行失败（返回码 %s）。\n标准输出:\n%s\n标准错误:\n%s",
            readable_command,
            error.returncode,
            error.stdout,
            error.stderr,
        )
        return False, combined
    except OSError as error:
        error_message = f"命令 '{readable_command}' 无法执行: {error}"
        logging.error(error_message)
        return False, error_message


# ---------------------------------------------------------------------------
# 配置校验
# ---------------------------------------------------------------------------
def validate_config() -> List[str]:
    """校验核心配置，返回错误列表（空列表表示通过）。"""
    logging.info("开始验证配置...")
    errors: List[str] = []

    if not DOMAIN:
        errors.append("缺少 DOMAIN")
    elif not DOMAIN_PATTERN.match(DOMAIN):
        errors.append(f"DOMAIN 格式不合法: {DOMAIN}")

    if not DNS_API:
        errors.append("缺少 DNS_API")
    elif not DNS_API.startswith("dns_"):
        errors.append(f"DNS_API 应为 acme.sh 的 DNS 插件名（以 dns_ 开头），当前为: {DNS_API}")

    if not ACME_EMAIL:
        errors.append("缺少 ACME_EMAIL")
    elif not EMAIL_PATTERN.match(ACME_EMAIL):
        errors.append(f"ACME_EMAIL 格式不合法: {ACME_EMAIL}")

    if AUTO_DEPLOY_TO_SYNOLOGY:
        logging.info("检测到已启用 Synology 自动部署，将验证 DSM 相关配置。")
        required_syno = {
            "SYNO_USERNAME": SYNO_USERNAME,
            "SYNO_PASSWORD": SYNO_PASSWORD,
            "SYNO_HOSTNAME": SYNO_HOSTNAME,
            "SYNO_PORT": SYNO_PORT,
            "SYNO_SCHEME": SYNO_SCHEME,
        }
        errors.extend(f"启用自动部署时缺少配置: {name}" for name, value in required_syno.items() if not value)
        if SYNO_SCHEME and SYNO_SCHEME not in ("http", "https"):
            errors.append(f"SYNO_SCHEME 只能是 http 或 https，当前为: {SYNO_SCHEME}")
        if SYNO_CREATE not in ("0", "1"):
            errors.append(f"SYNO_CREATE 只能是 0 或 1，当前为: {SYNO_CREATE}")

    if errors:
        logging.error("配置校验失败：%s", "; ".join(errors))
    else:
        logging.info("配置验证通过。")
    return errors


def _validate_or_exit() -> None:
    errors = validate_config()
    if not errors:
        return
    message = "❌ 配置错误，程序终止\n\n" + "\n".join(f"• {error}" for error in errors)
    message += "\n\n请检查环境变量或 /config/config.json 中的配置。"
    # 保存退避后的下次运行时间，避免状态文件残留的过去时间让 main_loop 每分钟重跑
    save_scheduler_state(compute_failure_next_run_time())
    dispatch_notification("failure", message)
    sys.exit(1)


# ---------------------------------------------------------------------------
# acme.sh 操作
# ---------------------------------------------------------------------------
def setup_acme_account() -> bool:
    """注册 acme.sh 账户并设置默认 CA（Let's Encrypt）。"""
    logging.info("正在设置 acme.sh 账户...")
    success, _ = run_command([ACME_SH_PATH, "--register-account", "-m", ACME_EMAIL])
    if not success:
        logging.warning("账户注册命令失败，可能已经注册过，将继续执行。")

    success, _ = run_command([ACME_SH_PATH, "--set-default-ca", "--server", "letsencrypt"])
    if not success:
        logging.error("设置默认 CA 失败。")
        return False
    return True


def issue_or_renew_cert() -> Tuple[bool, str]:
    """申请或续签泛域名证书。acme.sh 会继承当前进程的全部环境变量（含 DNS API 凭证）。"""
    logging.info("开始为域名 %s 和 *.%s 申请/续签证书...", DOMAIN, DOMAIN)
    issue_command = [
        ACME_SH_PATH,
        "--issue",
        "--dns",
        DNS_API,
        "-d",
        DOMAIN,
        "-d",
        f"*.{DOMAIN}",
        "--keylength",
        "ec-256",
        "--log",
    ]
    success, output = run_command(issue_command)
    if not success:
        logging.error("证书申请/续签失败。错误详情:\n%s", output)
        return False, output
    logging.info("证书申请/续签命令执行成功。")
    return True, ""


def deploy_to_synology() -> Tuple[bool, str]:
    """通过 acme.sh 的 synology_dsm deploy hook 将证书部署到 DSM。"""
    if not AUTO_DEPLOY_TO_SYNOLOGY:
        return True, ""

    logging.info("开始将证书部署到 Synology DSM...")
    deploy_command = [
        ACME_SH_PATH,
        "--deploy",
        "-d",
        DOMAIN,
        "--deploy-hook",
        "synology_dsm",
        "--ecc",
    ]
    # acme.sh 的 synology_dsm hook 通过 _getdeployconf 读取环境变量，大小写敏感
    deploy_env = {
        "SYNO_Username": SYNO_USERNAME,
        "SYNO_Password": SYNO_PASSWORD,
        "SYNO_Hostname": SYNO_HOSTNAME,
        "SYNO_Port": str(SYNO_PORT),
        "SYNO_Scheme": SYNO_SCHEME,
        "SYNO_Certificate": SYNO_CERTIFICATE,
        "SYNO_Create": str(SYNO_CREATE),
    }
    logging.info(
        "部署参数: 主机=%s:%s, 协议=%s, 创建新证书=%s",
        SYNO_HOSTNAME,
        SYNO_PORT,
        SYNO_SCHEME,
        SYNO_CREATE,
    )

    success, output = run_command(deploy_command, env_vars=deploy_env)
    if not success:
        error_message = f"部署到 Synology DSM 失败。错误详情:\n{output}"
        logging.error(error_message)
        return False, error_message
    logging.info("证书已成功部署到 Synology DSM。")
    return True, ""


def install_cert() -> Tuple[bool, str]:
    """把证书安装到输出目录，生成群晖需要的三个独立文件。"""
    logging.info("开始将证书安装到输出目录: %s", CERT_OUTPUT_PATH)
    try:
        os.makedirs(CERT_OUTPUT_PATH, exist_ok=True)
    except OSError as error:
        message = f"创建输出目录 {CERT_OUTPUT_PATH} 失败: {error}"
        logging.error(message)
        return False, message

    privkey_path = os.path.join(CERT_OUTPUT_PATH, "privkey.pem")
    cert_path = os.path.join(CERT_OUTPUT_PATH, "cert.pem")
    ca_path = os.path.join(CERT_OUTPUT_PATH, "chain.pem")
    fullchain_path = os.path.join(CERT_OUTPUT_PATH, "fullchain.pem")

    install_command = [
        ACME_SH_PATH,
        "--install-cert",
        "-d",
        DOMAIN,
        "--ecc",
        "--key-file",
        privkey_path,
        "--cert-file",
        cert_path,
        "--ca-file",
        ca_path,
        "--fullchain-file",
        fullchain_path,
    ]
    success, error_output = run_command(install_command)
    if not success:
        message = f"将证书文件安装到 {CERT_OUTPUT_PATH} 失败: {error_output}"
        logging.error(message)
        return False, message

    # 私钥仅允许 root 读取，证书文件允许其它用户读取（方便 NAS 用户复制）
    for path, mode in ((privkey_path, 0o600), (cert_path, 0o644), (ca_path, 0o644), (fullchain_path, 0o644)):
        try:
            os.chmod(path, mode)
        except OSError:
            pass

    logging.info("证书已成功安装到 %s", CERT_OUTPUT_PATH)
    return True, ""


# ---------------------------------------------------------------------------
# 通知内容
# ---------------------------------------------------------------------------
def build_success_details(
    next_run_time: datetime,
    deploy_success: bool,
    deploy_error: str,
    expiry_date: Optional[datetime],
) -> str:
    lines = [
        "✅ 证书续签成功",
        "",
        f"域名: {DOMAIN} 和 *.{DOMAIN}",
        "状态: SUCCESS",
        f"时间: {format_local()}",
        f"证书保存位置: {CERT_OUTPUT_PATH}",
        "生成的群晖证书文件:",
        "  • privkey.pem (私钥文件)",
        "  • cert.pem (证书文件)",
        "  • chain.pem (中间证书)",
        "  • fullchain.pem (完整证书链，备用)",
    ]
    if expiry_date is not None:
        lines.append(f"新证书到期时间: {to_local(expiry_date).strftime('%Y-%m-%d %H:%M:%S')}")
    if AUTO_DEPLOY_TO_SYNOLOGY:
        if deploy_success:
            lines.append("✅ 已成功自动部署到 Synology DSM。")
        else:
            lines.append(f"❌ 自动部署到 Synology DSM 失败: {deploy_error}")
    lines.append(f"下次计划运行时间: {next_run_time.strftime('%Y-%m-%d %H:%M:%S')}")
    return "\n".join(lines)


def build_noop_details(next_run_time: datetime, expiry_date: Optional[datetime]) -> str:
    return "\n".join(
        [
            "✅ 证书续签检查完成",
            "",
            f"域名: {DOMAIN}",
            "状态: SUCCESS",
            "事件: 证书有效期尚足，无需续签",
            f"时间: {format_local()}",
            (
                f"证书到期时间: {to_local(expiry_date).strftime('%Y-%m-%d %H:%M:%S')}"
                if expiry_date
                else "证书到期时间: 未知"
            ),
            f"下次计划运行时间: {next_run_time.strftime('%Y-%m-%d %H:%M:%S')}",
        ]
    )


def build_failure_details(reason: str, next_run_time: datetime) -> str:
    return "\n".join(
        [
            "❌ 证书续签失败",
            "",
            f"域名: {DOMAIN}",
            "状态: FAILURE",
            f"时间: {format_local()}",
            f"原因: {reason}",
            f"下次计划运行时间: {next_run_time.strftime('%Y-%m-%d %H:%M:%S')}",
        ]
    )


def is_rate_limited(output: str) -> bool:
    return any(marker in output for marker in RATE_LIMIT_MARKERS)


def build_rate_limited_reason(output: str) -> str:
    return (
        "证书申请失败：达到 Let's Encrypt 的速率限制。\n\n"
        "原因: 这通常是因为在短时间内重复申请了太多次新证书"
        "（同一域名每周最多 5 张证书）。\n\n"
        "解决方案:\n"
        "1. 等待限制解除: 请查看原始错误日志中的 retry after 时间点。\n"
        "2. 避免频繁重建容器: 已签发的证书会保存在 /output 中，"
        "删除容器不会导致重复申请；只有在证书临近过期时才会续签。\n\n"
        f"原始错误详情:\n{output}"
    )


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def main() -> int:
    logging.info("--- Synology 证书续签工具启动 ---")
    logging.info("⭐ 如果这个项目对你有帮助，欢迎点个 Star：https://github.com/ispace-top/syno-cert-renewer")
    _validate_or_exit()

    need_renew, expiry_date = needs_renewal(DOMAIN, CERT_OUTPUT_PATH, RENEW_DAYS_BEFORE_EXPIRY)

    if not need_renew:
        logging.info("--- 证书检查完成，无需操作 ---")
        next_run_time = compute_next_run_time(expiry_date)
        save_run_state(expiry_date, False, next_run_time)
        save_scheduler_state(next_run_time)
        dispatch_notification("success", build_noop_details(next_run_time, expiry_date))
        return 0

    logging.info("证书需要续签，开始执行 acme.sh 流程...")
    if not setup_acme_account():
        reason = "acme.sh 账户设置失败"
        next_run_time = compute_failure_next_run_time()
        save_run_state(expiry_date, True, next_run_time)
        save_scheduler_state(next_run_time)
        dispatch_notification("failure", build_failure_details(reason, next_run_time))
        return 1

    issue_success, issue_output = issue_or_renew_cert()
    if not issue_success:
        if is_rate_limited(issue_output):
            reason = build_rate_limited_reason(issue_output)
            else:
            reason = issue_output or "证书申请/续签失败"
        next_run_time = compute_failure_next_run_time()
        save_run_state(expiry_date, True, next_run_time)
        save_scheduler_state(next_run_time)
        dispatch_notification("failure", build_failure_details(reason, next_run_time))
        return 1

    deploy_success, deploy_error = deploy_to_synology()

    install_success, install_error = install_cert()
    if not install_success:
        next_run_time = compute_failure_next_run_time()
        save_run_state(expiry_date, True, next_run_time)
        save_scheduler_state(next_run_time)
        dispatch_notification("failure", build_failure_details(install_error, next_run_time))
        return 1

    # 校验安装后的证书：PEM 格式、域名覆盖、有效期
    cert_path = os.path.join(CERT_OUTPUT_PATH, "cert.pem")
    files_ok, files_error = validate_cert_files(CERT_OUTPUT_PATH)
    domain_ok, domain_error = verify_certificate_matches_domain(cert_path, DOMAIN)
    new_expiry = read_cert_expiry(cert_path)
    next_run_time = compute_next_run_time(new_expiry)

    problems: List[str] = []
    if not files_ok:
        problems.append(f"证书文件校验失败: {files_error}")
    if not domain_ok:
        problems.append(f"证书域名校验失败: {domain_error}")
    if new_expiry is None:
        problems.append("无法读取新证书的有效期")
    if AUTO_DEPLOY_TO_SYNOLOGY and not deploy_success:
        problems.append(f"自动部署到 Synology DSM 失败: {deploy_error}")

    if problems:
        next_run_time = compute_failure_next_run_time()
    save_run_state(new_expiry, True, next_run_time)
    save_scheduler_state(next_run_time)

    if problems:
        logging.error("--- 证书更新完成，但存在以下问题 ---\n%s", "\n".join(problems))
        dispatch_notification("failure", build_failure_details("\n".join(problems), next_run_time))
        return 1

    logging.info("--- 证书自动化任务成功完成 ---")
    dispatch_notification(
        "success",
        build_success_details(next_run_time, deploy_success, deploy_error, new_expiry),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
