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

## 已发布产物与状态

标签 `v1.0.2` 固定指向提交 `d38468e18c2664e6b5afb2cdeccf083695633c65`（功能提交 `833b6f9`），注解标签对象为 `40b2da221d32cd529cf19e44be069302f711305c`。此前误从旧基线创建的 `v1.0.1` GitHub Release 与远端 `v1.0.1` 标签已按用户明确授权删除，原有 `pypi-1.0.1` 标签保留不动。

三项发布/部署工作流全部成功：

- [Python package 发布流程 #47979735987](https://github.com/WilliamSkyWalker/saygo/actions/runs/47979735987)：成功发布至 PyPI。
- [GitHub Release / 浏览器商店流程 #47979735717](https://github.com/WilliamSkyWalker/saygo/actions/runs/47979735717)：于 2026-12-08 03:33:40 UTC 正式公开 [GitHub Release v1.0.2](https://github.com/WilliamSkyWalker/saygo/releases/tag/v1.0.2)（非草稿、非预发布）；[商店作业](https://github.com/WilliamSkyWalker/saygo/actions/runs/47979735717/job/147185965341)确认浏览器扩展 `1.0.0` 已处于 `PUBLISHED` / 100% 状态，无在审草稿、无警告，跳过重复上传。
- [官网 Cloudflare Pages 部署 #47979735746](https://github.com/WilliamSkyWalker/saygo/actions/runs/47979735746)：成功部署。通过 `curl` 实测核对 `https://saygo.work/`、`https://saygo.work/install.sh` 与 `https://saygo.work/install.ps1` 与仓库文件逐字节一致，且执行 `curl -fsSL https://saygo.work/install.sh | /bin/sh -s -- --check` 实际解析返回 `Latest Saygo: 1.0.2 (stable)`。

公开 [PyPI 1.0.2](https://pypi.org/project/saygo-agent-control/1.0.2/) 索引确认两个文件均未撤回，已公开下载并核对大小与 SHA256；GitHub Release 六个公开资产摘要如下：

| 渠道 / 文件 | 字节数 | SHA256 |
| --- | ---: | --- |
| PyPI / `saygo_agent_control-1.0.2-py3-none-any.whl` | 1,169,488 | `daf6373748a000b8e8b81cc0deaae28a8a7c4858bc7af3732bba8899ecfc08ea` |
| PyPI / `saygo_agent_control-1.0.2.tar.gz` | 634,896 | `27c26097e71f50bb778a90ee37751576daaf3279165fea4e366ece4d84fc5c2b` |
| GitHub / `saygo-1.0.2.zip` | 744,082 | `f8e3bf71bdf3e127491fe4b801779f31fc8650c41dfde2ba2a8034f26468ef69` |
| GitHub / `install-saygo-1.0.2.py` | 42,495 | `6aedf2ef335d58cb3c9b89cc2315acebe445ac36a8eee87d0954ce30986d3a7b` |
| GitHub / `release-manifest.json` | 578 | `5490f0b4421a1337984ec8b27b68d79a77bd8f0ad3107707a6059055cb1162fb` |
| GitHub / `SHA256SUMS` | 369 | `cad016122d8bca4c00c5de482831b7569bedab74100da5dbef5413672b0f7706` |
| GitHub / `saygo-browser-1.0.0-development.zip` | 21,847 | `71a5d94791bd137e65dd85a62f8566b9676500f05263a128f17c952b11e6d0de` |
| GitHub / `saygo-browser-1.0.0-store.zip` | 21,506 | `9d068ea9d2ff9ce87aa61880761a073cc8d020bd17b61a56a0d994d5ed127a44` |

## 兼容性与限制

- 现有 `pipx` / `uv tool` / `venv` 环境保留 `package` 模式，升级方式仍为 `pipx upgrade saygo-agent-control`（或 `uv tool upgrade saygo-agent-control`）并重启客户端；一键脚本或托管安装使用 `saygo update --apply`。
- 浏览器扩展未修改，商店线上正式版本已核实为 `1.0.0` `PUBLISHED` / 100%；本轮发布未主动升级当前用户本机安装、未重载浏览器扩展或断开在线 native host。
- 云端工作流仅执行构建、上传和部署，不含云端测试。原生 Windows PowerShell 实机执行 `install.ps1` 与注册表 `HKCU\Environment\Path` 修改在本轮通过跨平台单元测试验证，未在原生 Windows 机器实机运行；Linux 持久浏览器安装、Android/iOS 真机及原生桌面包不在本轮新增验收范围。
