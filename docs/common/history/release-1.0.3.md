# 1.0.3 发布与验证记录

记录日期：2026-12-18。经用户明确确认，按功能拆分提交工作区既有改动（`08e8e53`、`9f75454`），新增 Google Antigravity（`agy` CLI / App / IDE）原生插件、安装器与官网支持，将 Python 包与发行元数据升级至 `1.0.3`（浏览器扩展保持 `1.0.0`），并推送 `main` 与注解标签 `v1.0.3` 触发 PyPI、GitHub Release 与 Cloudflare Pages 官网正式部署。原生桌面安装包不在本轮发布范围内。

## 修改范围

| 模块 | 问题与行为变化 |
| --- | --- |
| Antigravity（`agy`）原生插件与安装器 | 新增 `plugins/saygo-device/.antigravity-plugin/plugin.json` 与 `mcp_config.json`；`scripts/install_agent_plugin.py` 新增 `--client agy`（兼容别名 `antigravity`，纳入 `auto`/`all`），`client_available('agy')` 排除纯 Gemini CLI `~/.gemini/settings.json` 误判；通过 `agy plugin install` 或受归属保护的目录同步安装至 `~/.gemini/config/plugins/saygo-device`，并在 `~/.gemini/antigravity-cli/settings.json` 中仅追加 Saygo 范围规则 `mcp(saygo-device_saygo/*)` 与 `mcp(saygo/*)`（首次备份为 `0o600` 的 `settings.json.before-saygo`），支持幂等重复安装与干净卸载 |
| 项目隔离开发安装与打包校验 | `scripts/install_development.py` 同步写入项目级 `.agents/mcp_config.json`（含冲突保护与备份）及 `.agents/skills/device/SKILL.md`；`scripts/check_python_package.py` 新增校验 `.antigravity-plugin/plugin.json` 与 `mcp_config.json` |
| 官网与文档同步 | `website-project/index.html`、`i18n.js`、`styles.css` 在兼容工具栏和一键安装切换器新增 **Antigravity**（`data-client="agy"`），同步中英文描述与小屏自适应换行；更新 `AGENTS.md`、`docs/README.md`、`docs/common/installation.md`、`docs/browser-extension/README.md`、`docs/common/website.md`、`docs/common/requirements.md`（`INSTALL-003`）与 `docs/common/release-notes.md` |
| 前置功能提交纳入本版 | `08e8e53`：将 `tests/_template` 公共模板打包进 wheel（`saygo/_target_template`）并将 `saygo new/list/run/probes` 与 MCP 发现改为按工作区动态解析 `tests/`，加强 `--force` 名称安全与原子替换；`9f75454`：在 MCP `instructions`、`device_sessions` 描述、设备 Skill 与文档补充 Qoder CLI 细粒度 `/allow Bash(saygo ...)` 授权说明 |
| 版本元数据 | 将 `pyproject.toml`、`distribution/release.json`、`saygo/integrations/browser_bridge.py` 与三个客户端插件 `plugin.json` 统一升至 `1.0.3`，`extensions/saygo-browser/manifest.json` 保持 `1.0.0` |

## 发布前本地验证

环境：macOS arm64、Python 3.15.2（`/opt/homebrew/bin/python3`）、Node 26.14.0、真实 Antigravity CLI（`~/.local/bin/agy`）。

| 命令或检查 | 类型 | 实际结果与范围 |
| --- | --- | --- |
| `TMPDIR=/private/tmp /opt/homebrew/bin/python3 -m unittest discover -s tests/control_demo -p 'test_*install*.py' -v` | 离线单元测试 | 43 项通过；覆盖 `agy` 插件准备/安装/幂等重复运行/仅 Saygo 范围权限/非托管冲突保护/Gemini CLI 不误判/`antigravity` 别名/卸载及既有 Codex/Claude/Qoder/隔离运行/启动器测试 |
| `TMPDIR=/private/tmp /opt/homebrew/bin/python3 -m unittest discover -s tests/control_demo -p 'test_update*.py' -v` | 离线单元测试 | 46 项通过 |
| `TMPDIR=/private/tmp /opt/homebrew/bin/python3 -m unittest discover -s tests/extension_demo -p 'test_bridge.py' -v` | 离线单元测试 | 20 项通过（覆盖 `VERSION="1.0.3"` 桥接契约） |
| `TMPDIR=/private/tmp /opt/homebrew/bin/python3 -m unittest tests/cli_demo/test_cases.py tests/cli_demo/test_commands.py tests/cli_demo/test_account_logging.py tests/cli_demo/test_execution.py -v` | 离线单元测试 | 18 项通过（`test_control_safety.py` 中 2 项依赖可选 `qa`/`openai` extra 的用例未在此 `mcp` 环境执行） |
| `/opt/homebrew/bin/python3 scripts/render_requirement_cases.py --check` | 契约同步检查 | 638 条独立 BDD / unittest 契约同步通过 |
| `/opt/homebrew/bin/python3 scripts/check_mcp_stdio.py` | 协议握手验证 | MCP 2.3.0 `device` 与 `full` profile 握手、工具集、Schema 及指令检查通过 |
| 独立 build venv `python -m build` 与 `python -m twine check --strict` | 打包检查 | 生成 `saygo_agent_control-1.0.3.tar.gz` 与由 sdist 构建的 `saygo_agent_control-1.0.3-py3-none-any.whl`，两项严格 twine 检查均 `PASSED` |
| `/opt/homebrew/bin/python3 scripts/check_python_package.py <wheel>` | 干净环境包验收 | 仓库外独立 `venv` 安装 wheel、`saygo new/list`、`--prepare-only` 首次与重复 setup、`.antigravity-plugin/plugin.json` 与 `mcp_config.json`、插件 `doctor.py`、MCP 导入与版本核对（`1.0.3`）全部通过 |
| `/opt/homebrew/bin/python3 scripts/build_release.py --out dist/release` | 发行归档白名单 | 生成 `saygo-1.0.3.zip`（204 项白名单文件，无 `.env`/`saygo.iml`/私有数据）、`install-saygo-1.0.3.py` 及保持 `1.0.0` 的双扩展 ZIP |
| 真实 `agy` CLI 零 Mock 端到端闭环（隔离 `HOME`） | 真机零 Mock E2E | 使用真实 `~/.local/bin/agy` 与构建产物 `install-saygo-1.0.3.py --archive saygo-1.0.3.zip --client agy --browser none`：`agy plugin validate`（0 error）、`agy plugin list --json`（`saygo-device` enabled、`1.0.3+managed.9dbc7aebcb3eaea1`、skill `device`、MCP `saygo`）、`settings.json` 范围规则、真实拉起安装后 `mcp_config.json` MCP stdio 握手（19 个工具）与 `device_sessions()` 调用、CLI 启动器 `saygo device sessions` 与 `doctor.py --platform desktop --profile device --json`（5 项检查、`blocking=0`）、重复安装幂等及 `--uninstall` 清理（`agy plugin list --json` 返回 `[]`）全部通过 |
| 官网 HTML / JS / i18n / DOM 矩阵检查 | 静态与矩阵验证 | `index.html`（19 个唯一 ID）与 `privacy.html` 标签平衡与本地资源存在性通过；Node VM 语法、96 个中英文对称翻译键及 `codex`/`claude`/`agy` × `unix`/`windows` 命令矩阵通过 |

## 已发布产物与状态

标签 `v1.0.3` 指向提交 `eeffaba9d34de52f562b551896b88e9021fdd8e9`（注解标签对象 `08dc3dcc2524564b22607f2e2ab71ca7c21b5576`，前置功能提交 `08e8e53`、`9f75454`）。

三项发布/部署工作流全部成功：

- [Python package 发布流程 #50265795092](https://github.com/WilliamSkyWalker/saygo/actions/runs/50265795092)：成功发布至 PyPI。
- [GitHub Release / 浏览器商店流程 #50265795074](https://github.com/WilliamSkyWalker/saygo/actions/runs/50265795074)：于 2026-12-18 09:24:17 UTC 正式公开 [GitHub Release v1.0.3](https://github.com/WilliamSkyWalker/saygo/releases/tag/v1.0.3)（非草稿、非预发布）；[商店作业](https://github.com/WilliamSkyWalker/saygo/actions/runs/50265795074/job/155035509891)确认浏览器扩展 `1.0.0` 状态正常，跳过重复上传。
- [官网 Cloudflare Pages 部署 #50265794726](https://github.com/WilliamSkyWalker/saygo/actions/runs/50265794726)：成功部署。实测核对 `https://saygo.work/`（含 `data-client="agy"` 与 `Antigravity`，仅含 Cloudflare 自动注入的 Web Analytics beacon 脚本）及 `https://saygo.work/i18n.js`、`styles.css`、`install.sh`、`install.ps1` 与仓库文件逐字节一致；执行 `curl -fsSL https://saygo.work/install.sh | /bin/sh -s -- --check` 返回 `Latest Saygo: 1.0.3 (stable)`。

公开 [PyPI 1.0.3](https://pypi.org/project/saygo-agent-control/1.0.3/) 索引确认两个文件均未撤回，已公开下载并核对大小与 SHA256；GitHub Release 六个公开资产摘要如下：

| 渠道 / 文件 | 字节数 | SHA256 |
| --- | ---: | --- |
| PyPI / `saygo_agent_control-1.0.3-py3-none-any.whl` | 1,193,073 | `96d40cdef50ed8b7831c6fcf9d32217c9bc9397a9e13690fc7c67b4b136d3286` |
| PyPI / `saygo_agent_control-1.0.3.tar.gz` | 646,371 | `81239cde64c9334cea49cc168d854040896906d06c863fffc428cabf14d6c70d` |
| GitHub / `saygo-1.0.3.zip` | 758,238 | `b36f0b48872bc674d94f3e770c31375b7a88ae85d37d794326201b1472992327` |
| GitHub / `install-saygo-1.0.3.py` | 47,652 | `c8cb0e05568a8f33d252e5163e7e58c953ba5a70efd6536691d9407ed9489c80` |
| GitHub / `release-manifest.json` | 578 | `5f9432bf4761c5c42beb0e175ca8f971d96e8a2b834bb3ada139a41c88b4447f` |
| GitHub / `SHA256SUMS` | 369 | `33082b0478caf9f3ed536a819c6a3d1685c85aa9cecfc70a44ba184be656d23e` |
| GitHub / `saygo-browser-1.0.0-development.zip` | 21,847 | `71a5d94791bd137e65dd85a62f8566b9676500f05263a128f17c952b11e6d0de` |
| GitHub / `saygo-browser-1.0.0-store.zip` | 21,506 | `9d068ea9d2ff9ce87aa61880761a073cc8d020bd17b61a56a0d994d5ed127a44` |

## 本机用户环境实装核验

经用户明确确认，已在本机通过线上 `curl -fsSL https://saygo.work/install.sh | /bin/sh -s -- --client agy` 完成真实安装（未重载或断开现有浏览器扩展）：

- 隔离运行时：`~/.local/share/saygo/agent-plugin/runtimes/9dbc7aebcb3eaea1/bin/python`（`1.0.3`）。
- 实测 `~/.local/bin/agy plugin list --json` 显示 `saygo-device` 已启用（`1.0.3+managed.9dbc7aebcb3eaea1`，含 `device` Skill 与 `saygo` MCP）。
- 实测 `~/.gemini/antigravity-cli/settings.json` 保留全部原有配置并仅新增 `mcp(saygo-device_saygo/*)` 与 `mcp(saygo/*)`，原文件已备份为 `settings.json.before-saygo`。新开 `agy` 会话即可加载 Saygo 工具。

## 兼容性与限制

- 现有 Codex / Claude / Qoder / QoderCN 安装、`pipx` / `uv tool` / `venv` 环境与浏览器扩展 `1.0.0` 保持兼容；升级后需重启对应 Agent 客户端。
- 本机原生 Windows PowerShell 实机安装、Linux 持久浏览器、Android/iOS 真机、Qoder IDE 与原生桌面二进制未在本轮新增实机验收。
