# 群晖（Synology）泛域名证书自动申请 / 续签工具
# 基于 python:3.11-alpine，多架构（amd64 / arm64）可用
FROM python:3.11-alpine

# acme.sh 版本固定，避免上游变更导致行为不一致（可用 --build-arg 覆盖）
ARG ACME_SH_VERSION=3.1.7

ENV TZ=Asia/Shanghai \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    CERT_OUTPUT_PATH=/output

# acme.sh 运行依赖（DNS-01 模式需要 curl 与 openssl）
RUN apk add --no-cache \
        curl \
        socat \
        openssl \
    && rm -rf /var/cache/apk/*

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# 安装指定版本的 acme.sh（不使用 git，镜像更小、构建更可复现）
RUN mkdir -p /root/.acme.sh \
    && curl -fsSL "https://github.com/acmesh-official/acme.sh/archive/refs/tags/${ACME_SH_VERSION}.tar.gz" \
        | tar -xz -C /tmp \
    && cp -r "/tmp/acme.sh-${ACME_SH_VERSION}/." /root/.acme.sh/ \
    && rm -rf "/tmp/acme.sh-${ACME_SH_VERSION}" \
    && chmod +x /root/.acme.sh/acme.sh

# 默认配置文件（如挂载 /config 则以挂载内容为准）；/temp 用于缓存企业微信 token
COPY src/config/config.json /config/config.json
RUN mkdir -p /temp /output

WORKDIR /app

COPY src/ /app/src
COPY entrypoint.sh .
RUN chmod +x entrypoint.sh

LABEL org.opencontainers.image.title="syno-cert-renewer" \
      org.opencontainers.image.description="Synology 泛域名证书自动申请/续签工具（acme.sh + DSM 自动部署 + 企业微信通知）" \
      org.opencontainers.image.source="https://github.com/ispace-top/syno-cert-renewer" \
      org.opencontainers.image.licenses="MIT"

ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["loop"]
