"""配置管理：环境变量优先，其次读取 /config/config.json。"""
import json
import logging
import os
from typing import Any, Optional


class ConfigManager:
    """单例配置管理器。"""

    _instance = None
    _initialized = False

    def __new__(cls, *args, **kwargs):
        if not cls._instance:
            cls._instance = super(ConfigManager, cls).__new__(cls)
        return cls._instance

    def __init__(self, config_path: str = "/config/config.json"):
        if self._initialized:
            return

        self.config = {}
        # 环境变量本身在进程生命周期内不变，预先构建大写索引，避免每次读取都遍历
        self._env_upper = {key.upper(): value for key, value in os.environ.items()}

        try:
            with open(config_path, "r", encoding="utf-8") as file:
                self.config = json.load(file)
            logging.info("成功从 %s 加载配置文件。", config_path)
        except FileNotFoundError:
            logging.info("配置文件 %s 未找到，将仅依赖环境变量。", config_path)
        except json.JSONDecodeError:
            logging.warning("无法解析配置文件 %s，请检查其格式。", config_path)
        except OSError as error:
            logging.error("加载配置文件 %s 时发生错误: %s", config_path, error)

        self._initialized = True

    def get(self, key_path: str, env_var: Optional[str] = None, default: Any = None) -> Any:
        """按点分隔路径读取配置；环境变量优先级最高（名称不区分大小写）。"""
        if env_var:
            env_value = self._env_upper.get(env_var.upper())
            if env_value is not None:
                # 仅当调用方期望布尔值时做布尔转换，避免把数字配置（如 "1"）误转成 True
                if isinstance(default, bool):
                    lowered = env_value.lower()
                    if lowered in ("true", "yes", "1"):
                        return True
                    if lowered in ("false", "no", "0"):
                        return False
                    logging.warning("环境变量 %s 的值 '%s' 不是合法布尔值，按 false 处理", env_var, env_value)
                    return False
                return env_value

        current: Any = self.config
        for key in key_path.split("."):
            if not isinstance(current, dict):
                return default
            current = current.get(key)
            if current is None:
                return default
        return current

    @property
    def cert_check_interval_days(self) -> int:
        """证书检查间隔天数，默认 7 天；非法值回退默认值。"""
        raw = self.get("general.cert_check_interval_days", "CERT_CHECK_INTERVAL_DAYS", 7)
        try:
            value = int(str(raw).strip())
        except (TypeError, ValueError):
            logging.warning("CERT_CHECK_INTERVAL_DAYS 不是合法整数（%s），使用默认值 7", raw)
            return 7
        return max(value, 1)

    @property
    def renew_days_before_expiry(self) -> int:
        """证书到期前多少天开始续签，默认 30 天。"""
        raw = self.get("general.renew_days_before_expiry", "RENEW_DAYS_BEFORE_EXPIRY", 30)
        try:
            value = int(str(raw).strip())
        except (TypeError, ValueError):
            logging.warning("RENEW_DAYS_BEFORE_EXPIRY 不是合法整数（%s），使用默认值 30", raw)
            return 30
        return max(value, 1)
