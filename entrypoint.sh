#!/bin/sh
# 容器入口：设置时区并启动主程序
# 用法：
#   docker run ... image            # 默认 loop 模式（常驻循环）
#   docker run ... image single     # 只执行一次检查
#   docker run ... image sh         # 进入容器调试
set -e

TZ="${TZ:-Asia/Shanghai}"
if [ -f "/usr/share/zoneinfo/$TZ" ]; then
  ln -sf "/usr/share/zoneinfo/$TZ" /etc/localtime
  echo "$TZ" > /etc/timezone
else
  echo "警告: 时区 '$TZ' 不存在，继续使用容器默认时区"
fi

# 确保挂载目录存在（未挂载时也能正常写入 token 缓存与证书）
mkdir -p /temp /output

case "${1:-loop}" in
  loop)
    echo "启动循环模式（常驻运行，按计划自动检查/续签证书）..."
    exec python /app/src/main_loop.py
    ;;
  single)
    echo "启动单次运行模式..."
    exec python /app/src/main.py
    ;;
  *)
    exec "$@"
    ;;
esac
