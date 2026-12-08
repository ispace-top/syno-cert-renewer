"""企业微信应用通知器：纯文本消息，支持 token 缓存与失败重试。"""
import json
import logging
import os
import time
from typing import Optional

import requests

from config_manager import ConfigManager
from utils import WECOM_TEXT_MAX_BYTES, build_notification_text, truncate_bytes

from .base_notifier import BaseNotifier

API_ORIGIN = "https://qyapi.weixin.qq.com"
REQUEST_TIMEOUT = 10
MAX_ATTEMPTS = 2
RETRY_DELAY_SECONDS = 2
TOKEN_INVALID_ERRCODES = (40001, 40014, 42001)


class WeComNotifier(BaseNotifier):
    """通过企业微信应用发送纯文本消息。"""

    def __init__(self):
        config_mgr = ConfigManager()
        self.corp_id = config_mgr.get("notifiers.wecom.corp_id", "WECOM_CORP_ID")
        self.corp_secret = config_mgr.get("notifiers.wecom.corp_secret", "WECOM_CORP_SECRET")
        self.agent_id = config_mgr.get("notifiers.wecom.agent_id", "WECOM_AGENT_ID")
        self.touser = config_mgr.get("notifiers.wecom.touser", "WECOM_TOUSER", "@all")

        self.token_cache_path = "/temp/wecom_token.json"
        self.access_token: Optional[str] = None
        self.token_expires_at = 0

    # -- token 管理 ---------------------------------------------------------
    def _load_cached_token(self) -> Optional[str]:
        try:
            if not os.path.exists(self.token_cache_path):
                return None
            with open(self.token_cache_path, "r", encoding="utf-8") as file:
                cache = json.load(file)
            if time.time() < cache.get("expires_at", 0):
                self.access_token = cache.get("access_token")
                self.token_expires_at = cache.get("expires_at", 0)
                logging.info("从文件缓存加载了有效的 access_token。")
                return self.access_token
        except (OSError, json.JSONDecodeError) as error:
            logging.warning("读取 token 缓存文件失败: %s，将重新获取。", error)
        return None

    def _save_cached_token(self) -> None:
        try:
            os.makedirs(os.path.dirname(self.token_cache_path), exist_ok=True)
            with open(self.token_cache_path, "w", encoding="utf-8") as file:
                json.dump(
                    {"access_token": self.access_token, "expires_at": self.token_expires_at},
                    file,
                )
        except OSError as error:
            logging.warning("写入 token 缓存文件失败: %s", error)

    def _get_access_token(self) -> Optional[str]:
        if self.access_token and time.time() < self.token_expires_at:
            return self.access_token
        cached = self._load_cached_token()
        if cached:
            return cached

        if not all([self.corp_id, self.corp_secret]):
            logging.error("获取 access_token 失败：corp_id 或 corp_secret 未配置。")
            return None

        logging.info("access_token 无效或已过期，正在从企业微信 API 获取新的 token...")
        url = f"{API_ORIGIN}/cgi-bin/gettoken"
        try:
            response = self._request(
                "GET", url, params={"corpid": self.corp_id, "corpsecret": self.corp_secret}
            )
            data = response.json()
        except (requests.RequestException, ValueError) as error:
            logging.error("请求 access_token 时发生错误: %s", error)
            return None

        if data.get("errcode") != 0:
            logging.error(
                "获取 access_token 失败: %s (errcode: %s)",
                data.get("errmsg"),
                data.get("errcode"),
            )
            return None

        self.access_token = data.get("access_token")
        self.token_expires_at = time.time() + data.get("expires_in", 7200) - 200
        self._save_cached_token()
        logging.info("成功获取并缓存了新的 access_token。")
        return self.access_token

    # -- 请求重试 -----------------------------------------------------------
    def _request(self, method: str, url: str, **kwargs) -> requests.Response:
        last_error: Optional[requests.RequestException] = None
        for attempt in range(MAX_ATTEMPTS):
            try:
                response = requests.request(method, url, timeout=REQUEST_TIMEOUT, **kwargs)
                response.raise_for_status()
                return response
            except requests.RequestException as error:
                last_error = error
                if attempt < MAX_ATTEMPTS - 1:
                    logging.warning("请求企业微信接口失败（第 %s 次），%s 秒后重试: %s", attempt + 1, RETRY_DELAY_SECONDS, error)
                    time.sleep(RETRY_DELAY_SECONDS)
        assert last_error is not None
        raise last_error

    # -- 发送 ---------------------------------------------------------------
    def _send_payload(self, token: str, payload: dict) -> dict:
        response = self._request(
            "POST", f"{API_ORIGIN}/cgi-bin/message/send", params={"access_token": token}, json=payload
        )
        return response.json()

    def send(self, status: str, domain: str, details: str = "") -> None:
        if not all([self.corp_id, self.corp_secret, self.agent_id]):
            logging.warning(
                "企业微信通知缺少必要参数 (corp_id, corp_secret, agent_id)，跳过发送通知。"
            )
            return

        token = self._get_access_token()
        if not token:
            logging.error("无法发送通知：access_token 获取失败。")
            return

        content = truncate_bytes(
            build_notification_text(status, domain, details), WECOM_TEXT_MAX_BYTES
        )
        payload = {
            "touser": self.touser,
            "msgtype": "text",
            "agentid": self.agent_id,
            "text": {"content": content},
            "safe": 0,
            "enable_id_trans": 0,
            "enable_duplicate_check": 0,
            "duplicate_check_interval": 1800,
        }

        try:
            result = self._send_payload(token, payload)
            if result.get("errcode") in TOKEN_INVALID_ERRCODES:
                logging.warning("access_token 已失效，刷新后重试发送通知。")
                self.access_token = None
                self.token_expires_at = 0
                token = self._get_access_token()
                if token:
                    result = self._send_payload(token, payload)
        except (requests.RequestException, ValueError) as error:
            logging.error("发送企业微信通知时发生错误: %s", error)
            return

        if result.get("errcode") == 0:
            logging.info("企业微信通知发送成功。")
        else:
            logging.error(
                "企业微信通知发送失败: %s (errcode: %s)",
                result.get("errmsg"),
                result.get("errcode"),
            )
