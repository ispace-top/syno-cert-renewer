<div align="center">
  <img src="docs/banner.svg" alt="Syno Cert Renewer — 群晖泛域名证书自动申请与续签" width="100%">

  <h1>Syno Cert Renewer</h1>

  <p><b>为群晖（Synology）NAS 自动申请、续签并部署 Let's Encrypt 泛域名证书。</b><br/>
  Docker 一键部署，DNS-01 验证支持 <code>example.com</code> 与 <code>*.example.com</code>，可自动导入 DSM，并通过企业微信推送结果。</p>

  <p>
    <a href="https://github.com/ispace-top/syno-cert-renewer/releases/latest"><img src="https://img.shields.io/github/v/release/ispace-top/syno-cert-renewer?display_name=tag&style=flat-square&label=release" alt="Latest Release"></a>
    <a href="https://github.com/ispace-top/syno-cert-renewer/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/ispace-top/syno-cert-renewer/ci.yml?branch=main&style=flat-square&label=CI" alt="CI"></a>
    <a href="https://github.com/ispace-top/syno-cert-renewer/actions/workflows/docker-image.yml"><img src="https://img.shields.io/github/actions/workflow/status/ispace-top/syno-cert-renewer/docker-image.yml?style=flat-square&label=docker%20image" alt="Docker Image"></a>
    <a href="https://hub.docker.com/r/wapedkj/syno-cert-renewer"><img src="https://img.shields.io/docker/pulls/wapedkj/syno-cert-renewer?style=flat-square" alt="Docker Pulls"></a>
    <a href="https://hub.docker.com/r/wapedkj/syno-cert-renewer/tags"><img src="https://img.shields.io/docker/v/wapedkj/syno-cert-renewer/latest?style=flat-square&label=image" alt="Docker Image Version"></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue?style=flat-square" alt="License: MIT"></a>
    <a href="https://github.com/ispace-top/syno-cert-renewer/stargazers"><img src="https://img.shields.io/github/stars/ispace-top/syno-cert-renewer?style=flat-square&color=e8b44c" alt="Stars"></a>
  </p>

  <p>
    <img src="https://img.shields.io/badge/Python-3.11-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.11">
    <img src="https://img.shields.io/badge/acme.sh-3.1.7-4E9A06?style=flat-square" alt="acme.sh 3.1.7">
    <img src="https://img.shields.io/badge/amd64%20%2B%20arm64-multi--arch-07C160?style=flat-square" alt="Multi-arch">
    <img src="https://img.shields.io/badge/群晖-DSM%207.x-5B8FF9?style=flat-square" alt="Synology DSM 7.x">
  </p>
</div>

---

## 💡 为什么需要它？

群晖 DSM 自带的 Let's Encrypt 证书申请只支持 **HTTP-01** 验证，因此：

- ❌ 无法申请 **泛域名证书**（`*.example.com`），每个子域名（如 `nas`、`drive`、`photos`）都要单独续；
- ❌ 不擅长纯内网 / 未开放 80 端口的场景；
- ❌ 证书到期后需要手动在 DSM 里导入、逐个服务替换。

本项目通过 acme.sh 的 **DNS-01** 验证申请泛域名证书，并借助 `synology_dsm` deploy hook 自动导入 DSM，补上这块短板：

| 方案 | 泛域名 | DNS-01 | 自动部署 DSM | 结果通知 |
| :--- | :---: | :---: | :---: | :---: |
| DSM 自带 Let's Encrypt | ❌ | ❌ | ✅ | ❌ |
| 手动 acme.sh + 手动导入 | ✅ | ✅ | ❌ | ❌ |
| **Syno Cert Renewer** | ✅ | ✅ | ✅ | ✅（企业微信） |

## ✨ 功能特性

| 能力 | 说明 |
| :--- | :--- |
| 🔐 **泛域名证书** | 一次申请同时覆盖 `example.com` 与 `*.example.com`（DNS-01 验证） |
| 🧠 **智能续签检查** | 每次运行先用本地证书 + `openssl` 检查剩余有效期，仅在到期前 N 天（默认 30 天）才续签，避免频繁申请触发 Let's Encrypt 速率限制 |
| 📦 **自动部署 DSM** | 通过 acme.sh `synology_dsm` deploy hook 自动导入证书，无需手动操作 |
| 📂 **群晖兼容输出** | 输出 `privkey.pem` / `cert.pem` / `chain.pem` / `fullchain.pem`，可直接在 DSM 手动导入 |
| 🔔 **企业微信通知** | 企业微信应用消息推送：成功 / 失败 / 无需续签，包含域名、时间、原因与下次运行时间 |
| ⏰ **常驻调度** | 循环模式首次启动立即执行，之后按「检查间隔」与「证书到期时间」自动安排下一次运行，不依赖 cron |
| 🧩 **灵活配置** | 支持环境变量或挂载 `config.json`，环境变量优先；DNS 服务商凭证直接透传给 acme.sh |
| 🐳 **Docker 多架构** | `amd64` / `arm64` 镜像，群晖 x86 与 ARM 机型均可使用 |
| ✅ **可测试** | 34 个单元测试、GitHub Actions CI（语法检查 + 测试 + 镜像冒烟测试） |

## 🧭 工作原理

```mermaid
flowchart LR
    A["容器启动<br/>entrypoint.sh"] --> B["main_loop.py<br/>常驻循环"]
    B --> C["main.py<br/>单次检查"]
    C --> D{"本地证书<br/>剩余有效期 > N 天?"}
    D -->|"是"| N["发送「无需续签」通知<br/>安排下次运行"]
    D -->|"否"| E["acme.sh<br/>DNS-01 申请泛域名证书"]
    E --> F["acme.sh deploy hook<br/>synology_dsm"]
    F --> G["安装到 /output<br/>privkey / cert / chain / fullchain"]
    G --> H["校验证书<br/>格式 / 域名 / 有效期"]
    H --> I["发送企业微信通知<br/>保存下次运行时间"]
    I --> N

    subgraph DNS["DNS 服务商 API"]
        E -.->|"创建/删除 TXT 记录"| DNSAPI["Cloudflare / DNSPod / 阿里云 ..."]
    end
    subgraph DSM["群晖 DSM"]
        F -.->|"SYNO.API.Auth + 证书接口"| DSMAPI["DSM 证书库"]
    end
```

## 🚀 快速开始

### 0. 前置条件

- 一台运行 Docker 的群晖 / 威联通 / Linux 主机（DSM 7.x，Docker 20+）；
- 一个可管理 DNS 的域名，并准备对应 DNS 服务商的 API 凭证（用于 DNS-01 验证）；
- （可选）用于自动部署的 DSM 管理员账号（建议单独创建一个**权限受限的管理员账号**）；
- （可选）企业微信自建应用（用于接收通知）。

### 1. 准备 DNS API 凭证

本工具依赖 [acme.sh 的 DNS-01 模式](https://github.com/acmesh-official/acme.sh/wiki/dnsapi)，需要 DNS 服务商 API 凭证。变量名直接使用 acme.sh 的定义，常见示例：

| DNS 服务商 | `DNS_API` | 环境变量 |
| :--- | :--- | :--- |
| Cloudflare | `dns_cf` | `CF_Token`（必需）、`CF_Account_ID`（可选）、`CF_Zone_ID`（可选） |
| DNSPod | `dns_dp` | `DP_Id`、`DP_Key` |
| 阿里云 | `dns_ali` | `Ali_Key`、`Ali_Secret` |
| GoDaddy | `dns_gd` | `GD_Key`、`GD_Secret` |
| Route53 | `dns_aws` | `AWS_ACCESS_KEY_ID`、`AWS_SECRET_ACCESS_KEY` |
| Namecheap | `dns_namecheap` | `Namecheap_API_KEY`、`Namecheap_USERNAME` |

> 更多服务商与变量名见 [acme.sh dnsapi 文档](https://github.com/acmesh-official/acme.sh/wiki/dnsapi)。
> 工具会把容器内的全部环境变量透传给 acme.sh，因此任意服务商的凭证变量都可以直接通过环境变量或 `config.json` 传入。

### 2. 编写 `docker-compose.yml`

```yaml
services:
  cert-renewer:
    image: wapedkj/syno-cert-renewer:latest
    container_name: syno-cert-renewer
    restart: unless-stopped
    environment:
      TZ: Asia/Shanghai

      # ---- 基础配置（必填）----
      DOMAIN: example.com
      DNS_API: dns_cf
      ACME_EMAIL: you@example.com

      # ---- DNS API 凭证 ----
      CF_Token: "your-cloudflare-token"
      CF_Account_ID: "your-account-id"

      # ---- 群晖自动部署（可选）----
      AUTO_DEPLOY_TO_SYNOLOGY: "true"
      SYNO_USERNAME: your_dsm_user
      SYNO_PASSWORD: your_dsm_password
      SYNO_HOSTNAME: 192.168.1.100
      SYNO_PORT: "5001"
      SYNO_SCHEME: https
      SYNO_CERTIFICATE: ""     # 证书描述，留空表示默认证书
      SYNO_CREATE: "1"

      # ---- 企业微信通知（可选）----
      WECOM_CORP_ID: ""
      WECOM_CORP_SECRET: ""
      WECOM_AGENT_ID: ""
      WECOM_TOUSER: "@all"

      # ---- 续签策略（可选）----
      RENEW_DAYS_BEFORE_EXPIRY: "30"
      CERT_CHECK_INTERVAL_DAYS: "7"

    volumes:
      - ./output:/output   # 生成的证书文件
      - ./temp:/temp       # 企业微信 access_token 缓存
      # - ./config:/config # 可选：使用 config.json 管理配置
```

### 3. 启动容器

```bash
mkdir -p ./output ./temp
docker compose up -d
docker logs -f syno-cert-renewer
```

容器**首次启动会立即执行一次**证书检查与申请，之后按计划自动运行。

### 方式二：直接 `docker run`

```bash
docker run -d \
  --name syno-cert-renewer \
  --restart unless-stopped \
  -v $(pwd)/output:/output \
  -v $(pwd)/temp:/temp \
  -e TZ=Asia/Shanghai \
  -e DOMAIN=example.com \
  -e DNS_API=dns_cf \
  -e ACME_EMAIL=you@example.com \
  -e CF_Token=your-cloudflare-token \
  -e CF_Account_ID=your-account-id \
  wapedkj/syno-cert-renewer:latest
```

### 单次运行模式

不想常驻运行，可以用 `single` 模式配合宿主机 cron / 群晖任务计划：

```bash
docker run --rm \
  -v $(pwd)/output:/output \
  -e DOMAIN=example.com \
  -e DNS_API=dns_cf \
  -e ACME_EMAIL=you@example.com \
  -e CF_Token=your-token \
  wapedkj/syno-cert-renewer:latest single
```

## ⚙️ 环境变量

### 基础与调度

| 变量 | 必填 | 默认值 | 说明 |
| :--- | :---: | :--- | :--- |
| `DOMAIN` | ✅ | - | 主域名，如 `example.com`（会同时申请 `*.example.com`；无需写 `*.` 前缀） |
| `DNS_API` | ✅ | - | acme.sh 的 DNS 插件名，如 `dns_cf` / `dns_dp` / `dns_ali` |
| `ACME_EMAIL` | ✅ | - | 用于 ACME 账户注册的邮箱 |
| `CERT_OUTPUT_PATH` | ❌ | `/output` | 证书输出目录（容器内） |
| `RENEW_DAYS_BEFORE_EXPIRY` | ❌ | `30` | 证书到期前多少天开始续签 |
| `CERT_CHECK_INTERVAL_DAYS` | ❌ | `7` | 两次检查之间的最长间隔（天）；实际下次运行时间取它与「到期时间 - N 天」的较早者 |
| `TZ` | ❌ | `Asia/Shanghai` | 容器时区（影响日志与通知时间） |
| `TZ_OFFSET_HOURS` | ❌ | - | 旧版兼容参数（固定时区偏移小时数），推荐改用 `TZ` |

### 群晖自动部署

| 变量 | 必填 | 默认值 | 说明 |
| :--- | :---: | :--- | :--- |
| `AUTO_DEPLOY_TO_SYNOLOGY` | ❌ | `false` | 是否自动部署到 DSM |
| `SYNO_USERNAME` | ✅* | - | DSM 管理员用户名 |
| `SYNO_PASSWORD` | ✅* | - | DSM 管理员密码（2FA 用户需先勾选「记住此设备」） |
| `SYNO_HOSTNAME` | ✅* | - | DSM 地址（IP 或域名） |
| `SYNO_PORT` | ✅* | - | DSM 端口（HTTP 5000 / HTTPS 5001） |
| `SYNO_SCHEME` | ✅* | - | `https` 或 `http` |
| `SYNO_CERTIFICATE` | ❌ | 空 | 证书描述名；为空表示使用默认证书 |
| `SYNO_CREATE` | ❌ | `1` | 是否允许创建新证书（`1` 允许，`0` 不允许） |

\* 仅当 `AUTO_DEPLOY_TO_SYNOLOGY=true` 时必填。

### 企业微信通知（可选）

| 变量 | 说明 |
| :--- | :--- |
| `WECOM_CORP_ID` | 企业 ID（我的企业 → 企业信息） |
| `WECOM_CORP_SECRET` | 自建应用 Secret |
| `WECOM_AGENT_ID` | 自建应用 AgentId |
| `WECOM_TOUSER` | 接收人，成员 UserID 或 `@all`（默认 `@all`） |

四个变量都配置后才会发送通知；未配置时静默跳过。

### 使用 `config.json` 管理配置

将配置文件挂载到 `/config/config.json` 即可（**环境变量优先级高于配置文件**）：

```json
{
  "general": {
    "domain": "example.com",
    "dns_api": "dns_cf",
    "acme_email": "you@example.com",
    "cert_output_path": "/output",
    "renew_days_before_expiry": 30,
    "cert_check_interval_days": 7
  },
  "synology": {
    "auto_deploy": true,
    "username": "your_dsm_user",
    "password": "your_dsm_password",
    "hostname": "192.168.1.100",
    "port": 5001,
    "scheme": "https",
    "certificate": "",
    "create": "1"
  },
  "notifiers": {
    "wecom": {
      "corp_id": "",
      "corp_secret": "",
      "agent_id": "",
      "touser": "@all"
    }
  }
}
```

> ⚠️ **安全提示**：启用自动部署需要一个 DSM 管理员账号。建议：① 创建专用账号并限制权限；② 密码等敏感信息写入 `config.json` 并设置 `chmod 600`；③ 不要把未脱敏的 `config.json` / `docker-compose.yml` 提交到公开仓库。

## 📂 证书输出与手动导入

输出目录（默认 `./output`）中会生成：

```
output/
├── privkey.pem    # 私钥（无密码保护）
├── cert.pem       # 域名证书（不含中间证书）
├── chain.pem      # 中间证书
└── fullchain.pem  # 完整证书链（备用）
```

在 DSM「控制面板 → 安全性 → 证书 → 新增 → 导入证书」中：

- **私钥**：`privkey.pem`
- **证书**：`cert.pem`
- **中间证书**：`chain.pem`

## 🖥️ 自动部署到 DSM 的原理与注意点

工具调用 acme.sh 的 `synology_dsm` deploy hook，通过 DSM Web API 登录并导入证书：

1. 使用 `SYNO_USERNAME` / `SYNO_PASSWORD` 登录 `SYNO_SCHEME://SYNO_HOSTNAME:SYNO_PORT`；
2. 按 `SYNO_CERTIFICATE` 匹配（或使用 `SYNO_CREATE=1` 创建）证书；
3. 上传证书并替换，随后尝试重载相关服务。

注意：

- 需要 **DSM 管理员账号**；开启两步验证的账号需先在浏览器登录并勾选「记住此设备」，否则 API 登录会失败；
- `SYNO_CERTIFICATE` 为空表示替换默认证书；如果填写描述名，需要与 DSM 中已有证书描述一致，或由 `SYNO_CREATE=1` 新建；
- 自动部署失败时，证书仍会安装到 `/output`，可手动导入；同时任务会返回失败并发送通知；
- DSM 服务（Web Station、反向代理、VPN 等）需要重启才能加载新证书，工具会尽力重载，必要时请手动重启相关套件。

## 🔁 运行模式与调度

| 模式 | 启动方式 | 行为 |
| :--- | :--- | :--- |
| **loop（默认）** | `docker run ... image` | 启动后立即检查一次，之后按「检查间隔」与「证书到期时间」自动安排下一次 |
| **single** | `docker run ... image single` | 只执行一次检查/续签后退出，适合配合宿主机 cron |

下次运行时间 = `min(当前时间 + CERT_CHECK_INTERVAL_DAYS, 证书到期时间 - (RENEW_DAYS_BEFORE_EXPIRY - 1) 天)`，并保存在容器内 `/app/.scheduler_state`（容器重建后重新计算）。

> 💡 证书文件保存在挂载的 `/output` 中，容器重建后仍会先读取它判断是否需要续签，**不会**因为重建容器而重复申请证书。但请务必挂载 `/output` 并保留，否则每次启动都会重新申请，容易触发 Let's Encrypt 速率限制。

## 🧰 本地开发与测试

```bash
git clone https://github.com/ispace-top/syno-cert-renewer.git
cd syno-cert-renewer

python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt

python -m compileall -q src   # 语法检查
python -m pytest -q           # 运行单元测试（34 个）

# 构建镜像
docker build -t syno-cert-renewer:local .
# 单次运行（需要真实 DNS 凭证才会真正申请证书）
docker run --rm -v $(pwd)/output:/output \
  -e DOMAIN=example.com -e DNS_API=dns_cf -e ACME_EMAIL=you@example.com \
  -e CF_Token=... syno-cert-renewer:local single
```

## 🤖 CI/CD

| 工作流 | 触发 | 内容 |
| :--- | :--- | :--- |
| [`ci.yml`](.github/workflows/ci.yml) | push `main` / PR | Python 语法检查 + 34 个单元测试 + Docker 镜像构建与冒烟测试 |
| [`docker-image.yml`](.github/workflows/docker-image.yml) | 发布 Release（`published`）/ 手动触发 | 构建并推送 `amd64` + `arm64` 多架构镜像到 Docker Hub |

发布新版本：

```bash
git tag 0.0.8
git push origin 0.0.8
gh release create 0.0.8 --generate-notes   # 发布后自动构建镜像
```

Docker 镜像标签：`0.0.8`、`0.0`、`0`、`latest`。

## ❓ 常见问题

<details>
<summary><b>为什么不用 DSM 自带的 Let's Encrypt？</b></summary>

DSM 自带申请只支持 HTTP-01，无法申请泛域名，且要求外网能访问 80 端口。本项目使用 DNS-01，纯内网也能申请 `*.example.com`。
</details>

<details>
<summary><b>遇到 Let's Encrypt 速率限制怎么办？</b></summary>

同一域名每周最多签发 5 张重复证书。触发限制后只能等待限制解除（通常几小时到一周），日志中会给出建议的 retry after 时间。为避免触发：

1. **务必挂载 `/output`**，证书会保留，重新创建容器不会重复申请；
2. 不要把 `RENEW_DAYS_BEFORE_EXPIRY` 设得过大（默认 30 天即可）；
3. 调试时尽量使用 Let's Encrypt 的 staging 环境（可手动执行 `acme.sh --issue ... --staging` 验证配置）。
</details>

<details>
<summary><b>容器重建后 acme.sh 的状态丢失，会有问题吗？</b></summary>

不会重复申请：工具优先检查挂载的 `/output/cert.pem`，证书仍有效就不会续签。只有真正需要续签时才会重新注册 acme.sh 账户并申请。
</details>

<details>
<summary><b>自动部署失败怎么排查？</b></summary>

1. 确认 `AUTO_DEPLOY_TO_SYNOLOGY=true` 时 DSM 相关变量齐全；
2. 从容器内测试连通性：`docker exec syno-cert-renewer curl -k https://DSM_IP:5001`；
3. 检查账号密码、是否管理员、是否开启两步验证；
4. 查看容器日志中的 `synology_dsm` 错误信息；证书仍会输出到 `/output`，可手动导入。
</details>

<details>
<summary><b>证书更新了但浏览器/服务还是旧证书？</b></summary>

DSM 中各服务需要重新加载证书：重启对应套件（Web Station、反向代理、VPN Server 等），或重启 DSM 相关服务。部分套件需要手动重新选择证书。
</details>

<details>
<summary><b>收不到企业微信通知？</b></summary>

1. 确认四个 `WECOM_*` 变量都已配置；
2. 检查自建应用是否在成员可见范围内；
3. 查看日志中企业微信接口返回的 `errcode`；
4. 注意企业微信应用消息有频率限制。
</details>

<details>
<summary><b>通知 / 日志里的时间不对？</b></summary>

设置 `TZ` 环境变量（如 `Asia/Shanghai`）即可；旧版 `TZ_OFFSET_HOURS` 仍兼容，但推荐使用 `TZ`。
</details>

<details>
<summary><b>输出证书文件权限如何设置？</b></summary>

`privkey.pem` 权限为 `600`，其余证书文件为 `644`；如果需要让其他用户读取私钥，请自行调整宿主机目录权限。
</details>

<details>
<summary><b>以前配置过 CRON_SCHEDULE，还有效吗？</b></summary>

`CRON_SCHEDULE` 从未生效（从 v0.0.5 起重构为循环调度）。请改用 `CERT_CHECK_INTERVAL_DAYS` 控制检查间隔，或用 `single` 模式配合宿主机 cron。
</details>

<details>
<summary><b>只想申请证书、不自动部署到 DSM？</b></summary>

不设置 `AUTO_DEPLOY_TO_SYNOLOGY`（默认关闭）即可，证书会输出到 `/output`，可手动导入。
</details>

<details>
<summary><b>如何升级镜像？</b></summary>

```bash
docker compose pull && docker compose up -d
```
</details>

## 🧾 项目结构

```
syno-cert-renewer/
├── .github/workflows/
│   ├── ci.yml                # CI：语法检查 + 单元测试 + 镜像冒烟测试
│   └── docker-image.yml      # Release 时构建多架构镜像
├── src/
│   ├── main.py               # 单次执行入口：检查 → 申请 → 部署 → 输出 → 通知
│   ├── main_loop.py          # 常驻循环调度入口（默认模式）
│   ├── cert_utils.py         # 证书检查 / 解析 / 域名校验
│   ├── config_manager.py     # 配置管理（环境变量优先）
│   ├── time_utils.py         # 时区与本地时间
│   ├── utils.py              # 通用工具（截断等）
│   ├── config/               # 配置示例（config.json / docker-compose.yml）
│   └── notifiers/            # 通知器（企业微信，可扩展更多渠道）
├── tests/                    # pytest 单元测试
├── docs/banner.svg           # README 头图
├── Dockerfile                # 多阶段基础镜像（固定 acme.sh 版本）
├── entrypoint.sh             # 容器入口（时区设置 / loop / single）
├── requirements.txt          # 运行依赖（固定版本）
└── CHANGELOG.md              # 版本更新记录
```

## 🤝 参与贡献

欢迎提 [Issue](https://github.com/ispace-top/syno-cert-renewer/issues) 或 PR：

- 提交前请确保 `python -m pytest -q` 与 `docker build .` 通过；
- 新增 DNS 服务商支持无需改代码 —— 直接在环境变量中传入 acme.sh 对应变量名即可；
- 新增通知渠道可实现 `src/notifiers/base_notifier.py` 中的 `BaseNotifier` 接口，并注册到 `NotificationManager`；
- 如果这个项目帮你省下了证书管理的时间，欢迎点个 **⭐ Star** 支持一下！

## 📄 License

基于 [MIT License](LICENSE) 开源。

---

<div align="center">
  <sub>Made with 💚 by <a href="https://github.com/ispace-top">ispace-top</a> · 让群晖的证书永远不过期</sub>
</div>
