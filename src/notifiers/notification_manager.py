"""通知管理器：把通知分发给所有已注册的通知器。"""
import logging

from .wecom_notifier import WeComNotifier


class NotificationManager:
    def __init__(self):
        # 后续可以在这里注册更多通知器（钉钉 / 飞书 / Telegram 等）
        self.notifiers = [WeComNotifier()]

    def dispatch(self, status: str, domain: str, details: str = "") -> None:
        """分发通知；单个通知器失败不影响其他通知器。"""
        if not self.notifiers:
            logging.info("没有配置任何通知器，跳过通知。")
            return

        logging.debug("正在向 %s 个通知器分发消息...", len(self.notifiers))
        for notifier in self.notifiers:
            try:
                notifier.send(status, domain, details)
            except Exception as error:  # noqa: BLE001 - 通知失败不应影响主流程
                logging.error("发送通知时遇到错误（%s）: %s", type(notifier).__name__, error)
