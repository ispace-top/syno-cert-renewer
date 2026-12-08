# 更新日志

本项目遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

## 0.0.8（2026-12）

### ✨ 新增
- 新增单元测试（34 个）与 CI 工作流：语法检查 + pytest + Docker 镜像冒烟测试。
- 新增 `docs/banner.svg` 头图、`LICENSE`（MIT）、`requirements.txt` / `requirements-dev.txt`（固定依赖版本）。
- 新增单次运行模式说明：`docker run ... single`。
- 启动时对配置做更完整的校验（域名 / 邮箱格式、`DNS_API` 前缀、DSM 配置、`SYNO_SCHEME`、`SYNO_CREATE`）。

### 🐞 修复
- 修复 `get()` 把数字型环境变量（如 `CERT_CHECK_INTERVAL_DAYS=1`）误转为布尔值，导致回退默认值的问题。
- 修复 `needs_renewal` 使用 `shell=True` 拼接证书路径的问题（改为参数列表，避免命令注入）。
- 修复 DNS API 凭证被前缀白名单过滤的问题（此前 `Ali_Key` 等不符合大写前缀的变量会被丢弃），现在 acme.sh 继承全部环境变量。
- 修复时区处理：改用容器 `TZ` 的真实本地时区（`TZ_OFFSET_HOURS` 作为兼容保留），通知/日志时间不再固定东八区。
- 修复企业微信通知内容可能超过 2048 字节导致发送失败的问题（自动安全截断）。
- 修复企业微信 token 失效（40001/40014/42001）后不会自动刷新重试的问题，并增加网络请求失败重试。
- 修复 `/temp` 目录未创建时 token 缓存写入失败的问题。
- 修复自动部署失败但任务仍以成功退出码结束的问题：现在会发送失败通知并返回非零退出码。
- 修复证书文件名与域名不匹配时无校验的问题：新增域名 / 泛域名覆盖校验。
- 修复时区状态文件（naive/aware datetime）混用可能导致调度异常的问题。
- 修复 `entrypoint.sh` 中生成但从未使用的 `/app/env.sh`，并补充 `single` 模式与自定义命令支持。

### 🛠️ 变更
- Dockerfile 重构：去掉 `apk upgrade`、固定 acme.sh 版本（`3.1.7`）、`pip` 依赖固定、移除 `git`/`busybox-extras`、新增 OCI 标签。
- 主流程重构：拆分为配置加载 / 校验 / acme.sh 操作 / 通知内容构建等函数，新增 `cert_utils.py`、`time_utils.py`、`utils.py`。
- 循环调度支持优雅退出（SIGTERM/SIGINT 时终止子进程），修复日志笔误。
- 工作流升级：`docker-image.yml` 改为 Release `published` 触发、升级到最新 Actions、增加构建缓存；新增 `ci.yml`。
- README 全面重写：新增头图、架构流程图、完整环境变量表、DNS 服务商示例、DSM 部署说明与 FAQ。

### 🔄 兼容性
- 原有环境变量与配置项保持兼容；`CRON_SCHEDULE` 实际从未生效，新的调度使用 `CERT_CHECK_INTERVAL_DAYS`（默认 7 天）。
- `TZ_OFFSET_HOURS` 仍可用，但推荐使用 `TZ` 环境变量。
- 循环模式下自动部署失败现在会返回非零退出码（仅影响日志，不影响后续调度）。

## 0.0.7（2026-06）
- 🐞 证书申请失败时返回非零退出码。
- 🐞 修复日志重复前缀问题。
- 🐞 修复超时保护失效并清理无用代码。

## 0.0.6（2026-06）
- 🐞 修复 acme.sh 首次挂载初始化、群晖部署失败、证书申请超时等问题。

## 0.0.5（2025-12）
- ✨ 重构通知逻辑，合并为完整通知消息（时间、事件、状态、原因、下次执行时间）。
- ✨ 增加时区支持（`TZ_OFFSET_HOURS`）与 entrypoint 时区设置。
- 🐞 修复连续重启、自动更新、环境变量非法等问题。

## 0.0.4 / 0.0.3 / 0.0.2 / 0.0.1
- 初始版本迭代：Docker 化、acme.sh 泛域名申请、DSM 自动部署、企业微信通知。
