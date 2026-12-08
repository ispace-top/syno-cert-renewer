"""通用工具函数。"""
from typing import Optional

# 企业微信应用 text 消息内容上限为 2048 字节，这里留一点安全余量
WECOM_TEXT_MAX_BYTES = 2000


def truncate_bytes(text: str, max_bytes: int, suffix: str = "…") -> str:
    """按 UTF-8 字节数截断字符串，避免把多字节字符截断成乱码。"""
    if text is None:
        return ""
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    suffix_bytes = suffix.encode("utf-8")
    budget = max(max_bytes - len(suffix_bytes), 0)
    truncated = encoded[:budget]
    # 去掉可能被截断的半个多字节字符
    truncated = truncated.decode("utf-8", errors="ignore")
    return f"{truncated}{suffix}"


def build_notification_text(status: str, domain: str, details: Optional[str] = None) -> str:
    """构建通知正文；details 为空时生成简短的兜底内容。"""
    if details:
        return details
    headline = "✅ 证书续签成功" if status == "success" else "❌ 证书续签失败"
    return f"{headline}\n\n域名: {domain}\n状态: {status.upper()}\n"
