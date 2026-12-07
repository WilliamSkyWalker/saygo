# 1.0.2 发布与验证记录

记录日期：2026-12-07。在拉取远端 `origin/main`（已含 `pypi-1.0.1` 及后续提交至 `1765242`）后，
用户明确授权变基到最新 `origin/main`、将版本升级至 `1.0.2`（浏览器扩展保持 `1.0.0`）、清理此前基于旧基线误推的 `v1.0.1` Release 与 `v1.0.1` 标签（保留原 `pypi-1.0.1` 标签），并推送 `main` 与 `v1.0.2` 触发 PyPI、GitHub Release 与 Cloudflare Pages 官网正式部署。原生桌面安装包不在本轮发布范围内。

## 修改范围

| 模块 | 问题与行为变化 |
| --- | --- |
| 全局 / PEP 668 `saygo setup` 隔离 | 从全局或受 PEP 668 保护的 Python（如 macOS Homebrew Python、Windows 全局 Python）执行 `saygo setup` 时，`inspect_package_python` 检测到非虚拟环境后不再向全局解释器运行 `pip install`，也不将 MCP 或本地桥绑定到全局解释器，自动改为在托管目录创建独立 `venv`（`runtime_mode="managed"`） |
| 虚拟环境依赖满足跳过 | 在 `pipx`、`uv tool` 或用户自建 `venv`（`in_venv=True` 且非 Saygo 自身托管目录）中保持 `package` 模式；当平台与可选 `extras` 的包版本范围及模块导入均已满足时跳过 `pip install`，仅缺失依赖时在该虚拟环境内补齐 |
| 托管模式 CLI 启动器与运行时跟随 | 托管安装自动在 `~/.local/bin`（POSIX）或 `%LOCALAPPDATA%\Saygo\bin`（Windows `.cmd` 与 POSIX 脚本）生成受归属标记保护的 `saygo` 与 `saygo-mcp` 启动器，并通过 `active-python.txt` 跟随 `updates.activate()` 运行时升级；不覆盖非本安装创建的同名命令，`--uninstall` 与迁移仅清理自身条目 |
| 跨平台一键安装引导 | 新增 `scripts/install.sh`、`scripts/install.ps1` 及 `website-project/` 同名镜像，内置 Python 3.10+ 探测（macOS 自动跳过旧版 3.9，Windows 支持 `py -3`/`PATH`/默认安装目录并避开未配置的 Microsoft Store 别名）与 `stable` 默认通道；`install_saygo.py` 对旧版发布安装器向后兼容补齐 CLI 启动器 |
| 官网、文档与版本元数据 | 官网安装区新增 `macOS / Linux` 与 `Windows` 切换并同步中英文文案与安装指南；在保留 `1.0.1` 全部提交与历史记录的基础上，将 `pyproject.toml`、`distribution/release.json`、`saygo/integrations/browser_bridge.py` 与两个客户端插件 `plugin.json` 统一升至 `1.0.2`，`extensions/saygo-browser/manifest.json` 保持 `1.0.0` |

## 发布前本地验证

环境：macOS 27.0 arm64、Python 3.15.2、Node 26.14.0（基于 `origin/main` `1765242` 变基后的 `1.0.2` 源码）。

| 命令或检查 | 实际结果与范围 |
| --- | --- |
| `python3 -m unittest discover -s tests/control_demo -p 'test_*install*.py' -v` | 41 项通过；含全局/PEP 668 Python 自动切换托管隔离 `venv`、虚拟环境依赖满足跳过与缺依赖补装、托管 CLI 重复 setup 模式保持、POSIX/Windows 启动器生成与运行时激活跟随、非托管命令保护与卸载清理、`install.sh`/`install.ps1` 镜像同步与 `stdin` 管道执行 |
| `python3 -m unittest discover -s tests/control_demo -p 'test_update*.py' -v` | 含 `test_updates.py`、`test_updates_package.py` 与 `1.0.1` 新增 `test_update_decision.py` 全部通过 |
| `python3 -m unittest discover -s tests/extension_demo -p 'test_bridge.py' -v` | 20 项通过；覆盖 `VERSION="1.0.2"` 本地桥握手、分块传输与并发客户端契约 |
| `python3 -m unittest discover -s tests/mobile_demo -p 'test_dependency_commands.py' -v` | 17 项通过；覆盖 PEP 668 移动依赖只读修复命令生成 |
| `python3 scripts/render_requirement_cases.py --check` | 独立 BDD / unittest 契约用例同步通过 |
| `python -m build` 与 `python -m twine check --strict` | 成功构建 `saygo_agent_control-1.0.2.tar.gz` 及由 sdist 构建的 `saygo_agent_control-1.0.2-py3-none-any.whl`；两项严格 twine 检查均 `PASSED` |
| `python scripts/check_python_package.py <wheel>` | 在仓库外独立临时 `venv` 中通过：wheel 安装、CLI/setup 帮助、首次 `--prepare-only` setup（自动补齐 `mac` 依赖）、内嵌资源与插件 doctor、MCP 导入与版本核对（`1.0.2`）、重复 setup（跳过重复 `pip install`），退出码 0 |
| `python3 scripts/build_release.py` | 成功生成 `saygo-1.0.2.zip`、`install-saygo-1.0.2.py` 及保持 `1.0.0` 的开发/商店扩展 ZIP，白名单与排除规则通过；两个扩展 ZIP 的 SHA256 与 1.0.0 发布产物一致 |
| 官网 HTML / JS / i18n 检查 | Python `HTMLParser` 标签平衡、19 个唯一 ID、静态资源存在性通过；Node VM 语法、中英文 96 个对称翻译键及客户端/系统/安装模式矩阵 DOM 检查通过；`git diff --check` 通过 |

## 兼容性与限制

- 现有 `pipx` / `uv tool` / `venv` 环境保留 `package` 模式，升级方式仍为 `pipx upgrade saygo-agent-control`（或 `uv tool upgrade saygo-agent-control`）并重启客户端；一键脚本或托管安装使用 `saygo update --apply`。
- 浏览器扩展未修改，保持 `1.0.0`；标签发布工作流遇到商店中同版本已处于 `PENDING_REVIEW` 或 `PUBLISHED` 时按 `publish_chrome_store.py` 保护逻辑直接跳过重复提交。
- 原生 Windows PowerShell 实机执行 `install.ps1` 与注册表 `HKCU\Environment\Path` 修改在本轮通过跨平台单元测试验证，未在原生 Windows 机器实机运行；Linux 持久浏览器安装、Android/iOS 真机及原生桌面包不在本轮新增验收范围。
- 正式公开产物以标签 `v1.0.2` 触发的 GitHub Actions 构建与 PyPI / GitHub Release / Cloudflare Pages 实际线上核验结果为准。
