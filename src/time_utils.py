"""时区与本地时间工具。

容器内通过 TZ 环境变量设置时区（entrypoint 会同步 /etc/localtime）。
为兼容旧版本，仍然支持 TZ_OFFSET_HOURS（固定偏移小时数）。
"""
import os
from datetime import datetime, timedelta, timezone
from typing import Optional

DEFAULT_TIMEZONE = "Asia/Shanghai"


def _legacy_fixed_offset() -> Optional[timezone]:
    """解析旧版 TZ_OFFSET_HOURS 环境变量，返回固定偏移时区。"""
    raw = os.environ.get("TZ_OFFSET_HOURS")
    if raw is None or str(raw).strip() == "":
        return None
    try:
        hours = float(str(raw).strip())
    except ValueError:
        return None
    return timezone(timedelta(hours=hours))


def now_local() -> datetime:
    """返回当前本地时间（带时区信息）。

    优先使用容器 TZ 设置的本地时区；若设置了旧版 TZ_OFFSET_HOURS 则使用该固定偏移。
    """
    offset = _legacy_fixed_offset()
    if offset is not None:
        return datetime.now(timezone.utc).astimezone(offset)
    return datetime.now().astimezone()


def to_local(value: datetime) -> datetime:
    """把任意 datetime 转换为本地时区；naive datetime 按本地时区解释。"""
    offset = _legacy_fixed_offset()
    target = offset if offset is not None else None
    if value.tzinfo is None:
        value = value.astimezone()
    return value.astimezone(target) if target is not None else value.astimezone()


def format_local(value: Optional[datetime] = None) -> str:
    """格式化本地时间，用于日志与通知中的时间展示。"""
    return (value or now_local()).strftime("%Y-%m-%d %H:%M:%S")
