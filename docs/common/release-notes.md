# Saygo 1.0.3：支持 Google Antigravity (`agy`)、官网更新与打包目标模板修复

Saygo 1.0.3 面向 PyPI（`saygo-agent-control==1.0.3`）、GitHub Release `v1.0.3` 与官网一键安装入口发布；浏览器扩展文件未变更，商店正式分发版本保持 `1.0.0`（`PUBLISHED` / 100%）。原生桌面安装包不在本轮发布范围内。

## 行为变化

- **原生支持 Google Antigravity（`agy` CLI / App / IDE）。** 在 `plugins/saygo-device/` 新增 `.antigravity-plugin/plugin.json` 与 `mcp_config.json`，与 Codex / Claude / Qoder 共享同一隔离 Python 运行时与设备操作 Skill。一键安装脚本与 `saygo setup` 新增 `--client agy`（兼容别名 `--client antigravity`，纳入 `auto` 自动探测与 `all` 全量安装），安装插件至 `~/.gemini/config/plugins/saygo-device`，仅在 `~/.gemini/antigravity-cli/settings.json` 的 `permissions.allow` 中写入 Saygo 范围规则 `mcp(saygo-device_saygo/*)` 与 `mcp(saygo/*)`，保留用户现有策略并支持干净卸载；开发安装 `scripts/install_development.py` 同步写入项目级 `.agents/mcp_config.json` 与 `.agents/skills/device/SKILL.md`。
- **官网支持 Antigravity 快速接入。** 官网（`https://saygo.work/`）兼容工具栏与一键安装切换器新增 **Antigravity**（`--client agy`），同步更新中英文介绍与小屏自适应换行。
- **安装版 `saygo new` / `saygo list` 动态工作区支持。** 将 `tests/_template` 公共模板文件打包进发布包（`saygo/_target_template`），并将 `saygo new`、`saygo list`、`saygo run`、`saygo probes` 与 MCP `list_targets` / `list_cases` 改为按当前工作目录动态解析 `tests/`，同时加强 `--force` 名称安全校验与原子替换。
- **Qoder CLI 细粒度 Shell 授权提示。** 在 MCP 服务 `instructions`、`device_sessions` 描述、设备 Skill 与安装文档补充 `/allow Bash(saygo ...)` 项目级授权说明。

## 升级与已有会话

- **Antigravity 新接入（macOS / Linux / WSL）：** `curl -fsSL https://saygo.work/install.sh | sh -s -- --client agy`
- **Antigravity 新接入（Windows PowerShell）：** `& ([scriptblock]::Create((irm https://saygo.work/install.ps1))) --client agy`
- **已有托管安装或 `pipx` 升级：** 托管安装运行 `saygo update --apply`（新增接入 Antigravity 可运行 `saygo setup --client agy`）；`pipx` 安装运行 `pipx upgrade saygo-agent-control`，升级后重启 Agent 客户端。
- **已有会话与浏览器扩展：** 会话、任务数据库与在线浏览器桥保持兼容；浏览器扩展保持 `1.0.0`，不主动断开在线 native host 或重载扩展。

## 验证范围与限制

本地在 macOS arm64 / Python 3.15.2 / Node 26.14.0 完成安装器、更新、桥接与 CLI 单元测试、需求契约同步、MCP stdio 握手（2.3.0）、sdist→wheel 构建、`twine check --strict`、仓库外干净虚拟环境 `check_python_package.py`、`build_release.py` 白名单归档、官网静态与 DOM 矩阵检查，以及基于本机真实 `agy` CLI 与真实构建产物的零 Mock 端到端安装/验证/MCP 握手/卸载闭环。

原生 Windows、Linux 实机安装、Android/iOS 真机、Qoder IDE 与原生桌面包未在本轮新增实机验收；详见发布后归档的 `docs/common/history/release-1.0.3.md`。
