# 安装、升级与客户端接入

[公共文档](README.md) · [需求基线](requirements.md#install)

适用 INSTALL、UPDATE、CONFIG。Saygo 推荐使用跨平台一键安装脚本自动准备隔离虚拟环境，也兼容 `pipx` / `uv tool` 的 PyPI 包安装和项目开发安装；桌面应用另见[桌面指南](desktop-app.md)。外部 Agent 控制设备无需 Saygo 模型密钥，桌面模型与 QA 则需要各自配置。

## 一键隔离安装（推荐：macOS / Windows / Linux / WSL）

准备 Python 3.10+（含标准库 `venv`）和所选客户端 CLI，无需预装 `pipx` 或修改全局 Python：

macOS / Linux / WSL：

```sh
curl -fsSL https://saygo.work/install.sh | sh -s -- --client codex
# 可选 claude / agy（Antigravity，别名 antigravity）/ both（Claude + Codex）/ qoder / qodercn / all / auto
```

Windows PowerShell：

```powershell
& ([scriptblock]::Create((irm https://saygo.work/install.ps1))) --client codex
```

脚本自动寻找本机可用的 Python 3.10+（macOS 自动跳过旧版 3.9 并识别 Homebrew / python.org Python；Windows 支持 `py -3`、`PATH` 及默认安装目录，避开未配置的 Microsoft Store 别名），校验 GitHub Release 发布的版本化安装器与源码归档 SHA256，在 `~/.local/share/saygo/agent-plugin` 下建立独立虚拟环境并按系统安装 `mcp` 及 `mac`/`windows` 驱动依赖。

同时会在用户命令目录（macOS/Linux 为 `~/.local/bin`，Windows 为 `%LOCALAPPDATA%\Saygo\bin`）生成 `saygo` 与 `saygo-mcp` 启动器并配置用户 `PATH`（可用 `--bin-dir` 指定目录、`--no-modify-path` 跳过修改 shell 配置或用户环境变量）。这些启动器跟随当前激活的托管运行时，不会因系统或 Homebrew 升级破坏全局包，也不会覆盖非本安装创建的已有同名命令。

更新与卸载：

```sh
saygo update --check
saygo update --apply
# 或开启空闲启动自动升级：saygo update --auto on
saygo setup --uninstall
```

## PyPI 包安装（pipx / uv tool）

若使用 `pipx` 或 `uv tool` 维护独立工具虚拟环境：

```sh
# macOS 建议一次装齐 [mcp,mac]，原生 Windows 装齐 [mcp,windows]，Linux/WSL 装 [mcp]
pipx install 'saygo-agent-control[mcp]'
saygo setup --client codex
```

默认安装会解析当前兼容的 MCP SDK。若维护环境明确固定 `mcp==1.2.0`，须同时使用兼容的 Pydantic；发布检查验证的组合是 `pydantic==2.13.5`。Pydantic 2.14 删除了该旧 SDK 导入的私有接口，直接组合会在 SDK 导入阶段失败。

无需克隆仓库或手写 MCP 路径。当 `saygo` 运行在 `pipx`、`uv tool` 或用户自建 `venv`（`sys.prefix != sys.base_prefix`）中时，`setup` 直接绑定该虚拟环境解释器：若当前系统所需的 `mcp`、`mac`/`windows` 等依赖已满足则跳过 `pip install`，仅在缺失额外依赖时在该虚拟环境内补齐。

若用户此前通过全局 `pip`（如 macOS Homebrew PEP 668 全局 Python 或 Windows 全局 Python，非虚拟环境）安装了包并执行 `saygo setup`，安装器**不会**向全局解释器执行 `pip install` 或传递 `--break-system-packages`，也不会把 MCP 和浏览器桥绑到全局解释器，而是自动切换为在托管目录自建独立虚拟环境并生成用户级 `saygo` 启动器。

Codex/Claude 使用 `saygo-device@saygo-managed` 插件；Antigravity（`agy`）安装原生插件 `~/.gemini/config/plugins/saygo-device`（含 `mcp_config.json` 与共享 Skill，跨 CLI / App / IDE 发现）；Qoder/QoderCN 配置 MCP、Skill 和服务信任。管理文件默认在 `~/.local/share/saygo/agent-plugin`，会话和任务在 `~/.saygo`。可用 `--root PATH` 指定安装目录；`--prepare-only` 只准备文件，不注册客户端或 host。

浏览器安装 [Saygo Browser](https://chromewebstore.google.com/detail/ehomcchjfomfkcmbeinlcmpbaamdhfbo)，在弹窗点击 Connect local bridge，再重启客户端。MCP 不支持 Playwright；`--install-browser` 仅为额外 CLI 工作安装 Playwright/Chromium。`--mobile` 增加移动 Python 依赖，Android/iOS 工具链及桌面权限仍需按各端指南准备。

不要同时启用旧 `saygo-device@saygo-plugins` 或手写的重复 Saygo MCP 服务。安装器保留无关配置，不替用户删除其他集成。

更新与卸载：

```sh
pipx upgrade saygo-agent-control
# 更新后重启 Agent；普通包升级不要求再次 setup。
saygo setup --uninstall
# 确认接入注册已清理后，可再删除 pipx 应用。
pipx uninstall saygo-agent-control
```

旧版复制运行时安装需要在升级到含修复的包后执行一次 `saygo setup --client ...` 迁移。新包启动 MCP 时准备新版 host 文件，已有连接继续运行直到用户重连，不主动断开扩展。卸载只删除本安装拥有且未被用户改动的注册，保留运行时、扩展文件、任务和截图；扩展本体通过浏览器删除。

## Android 首次使用诊断（1.0.0）

Saygo 1.0.0 在 Android 发现/连接遇到缺依赖时，通过 CLI/MCP 的 `setup` 字段返回缺失项、主机和可执行建议；它是诊断结果，不会自动执行 `saygo setup` 或安装。也可运行：

```sh
saygo doctor --platform android --host auto
```

macOS 和原生 Windows 检查本机工具，可显式用 `--host local`。WSL 可选 `--host local/windows`；auto 在无可用 KVM 时选择 Windows，修复命令保留所选主机。Python 依赖命令始终绑定运行 Saygo 的解释器，WSL 客户端依赖仍装在 WSL，只修复声明的移动依赖，不替换 Saygo 或创建环境。若全局解释器要求 PEP 668 覆盖，返回命令会注明需人工确认，不能自动执行。

真机工具链用 `saygo device install --platform android --host local --tools-only --dry-run` 先预览，再明确去掉 `--dry-run` 安装；WSL 选择 Windows 宿主时使用 `--host windows`。先审阅 SDK 许可，无人值守接受需显式 `--accept-licenses`。此模式补齐 Java/SDK/Appium，不安装模拟器、镜像或 AVD，不要求硬件加速，且不能与 `--boot`/`--connect` 组合。远程 Appium 使用 `saygo doctor --platform android --server-url http://android-host.example:4723`，只检查客户端依赖，服务器工具由远端准备。

这些诊断与 `--tools-only` 属于 1.0.0，发布与安装验证状态见[1.0.0 记录](history/release-1.0.0.md)。须以实际安装版本为准；源码检查或模拟测试通过不代表设备可控。准备后须重新连接并核验真实截图。完整步骤见 [Android 首次使用](../android/README.md#首次使用与依赖诊断)。

## 项目开发安装

```sh
git clone https://github.com/WilliamSkyWalker/saygo.git
cd saygo
python3 scripts/install_development.py
```

原生 Windows 使用 `py -3`。开发安装只写当前项目的 `.codex/config.toml`、`.agents/mcp_config.json` 和 `.saygo-dev/`，在项目范围禁用用户 Saygo 插件，安装本地设备 Skill；开发入口拒绝在仓库外启动。状态在 `.saygo-dev/state`，不注册 native host、不改变商店扩展连接。其他目录继续使用用户插件。

直接 Python 开发也可在自己的隔离环境运行：

```sh
python3 -m pip install -e '.[mcp]'
saygo --help
saygo-mcp --profile device
```

按需选择 `mobile/windows/mac/desktop/browser/selenium/qa` 依赖。标识为 `saygo`、`saygo-device`、`~/.saygo`，不提供旧品牌兼容别名。不使用 pyenv。`--source` 不再将开发仓库装入全局用户插件；内部 `--package-python` 校验非 editable 发布包，普通用户不需传入。

## 直接调用 Python 引导脚本

不经过 `install.sh` / `install.ps1` 时，也可直接下载并运行纯标准库引导脚本（与一键脚本共享同一托管运行时和 CLI 启动器机制）：

```sh
curl -fL https://raw.githubusercontent.com/WilliamSkyWalker/saygo/main/scripts/install_saygo.py -o install-saygo.py && python3 install-saygo.py --channel stable --client codex
```

Windows PowerShell：

```powershell
Invoke-WebRequest https://raw.githubusercontent.com/WilliamSkyWalker/saygo/main/scripts/install_saygo.py -OutFile install-saygo.py -ErrorAction Stop
py -3 install-saygo.py --channel stable --client codex
```

`install.sh` / `install.ps1` 默认使用 `stable` 通道；直接调用 `install_saygo.py` 未传 `--channel` 时兼容预发布检查，显式 `--channel stable` 排除预发布，`--check` 只检查。安装器自动检测客户端，可显式 `--client`；其他选项包括 `--mobile`、`--browser edge/none`。

版本化安装器校验内嵌源码 ZIP 的 SHA256 后解压；也可将下载的匹配归档传给 `--archive`。依赖仍从 PyPI 获取，不是离线或完全锁定依赖包。WSL 另下载校验和固定的私有 Windows Python，并把扩展放到 Windows 文件系统，不要求用户在 Windows 手装 Python 或 Git。

运行时、桥和客户端配置的具体内容见[扩展指南](../browser-extension/README.md)。从解压开发扩展迁移商店扩展须显式覆盖 ID，由用户释放/禁用旧扩展再连接新扩展；不能自动重载正在工作的插件。

## 更新通知与托管升级

检查版本、通知用户、实际安装升级是三个独立动作。`automatic=false` 只关闭自动安装，不关闭检查与提醒。

| 安装模式 | 检查来源 | 升级方式 |
| --- | --- | --- |
| pipx/PyPI 包 | 公共 PyPI，稳定且有未撤回文件的版本 | 用户运行 pipx upgrade 并重启 Agent；Saygo 不替换包环境 |
| 独立托管安装器 | GitHub Releases，按 stable/beta 通道 | 默认只通知；可明确选择自动准备运行时，空闲启动时切换 |
| 源码开发 | 项目仓库 | 开发者更新代码与依赖，不切换托管指针 |
| 桌面应用 | 对应发布归档 | 手动下载，当前没有桌面自动更新 |

包模式每次 MCP 启动后台检查；设备工具和交互任务在本次 MCP 进程首次使用时也异步强制刷新一次，避免旧启动器和近期旧缓存漏掉新版本。之后使用 24 小时版本缓存，不在每次动作中联网。版本读取与网络检查均在后台线程进行；首次可返回 `checking: true`，之后返回版本、链接、pipx 命令与重启提示。检查不阻塞 MCP、不写 stdout，同进程共用 worker，缓存原子写入。失败可保留已知新版并携带 error，checked_at 只是最近尝试时间。

发现可用更新后，工具返回 `updates.requires_user_decision: true`；Agent 必须暂停后续业务动作，询问用户现在升级还是本次继续，不能只转述通知后继续操作。`device_command` 的 `update-decision` 命令接收 `options={"decision":"continue"或"upgrade","version":"提示中的版本"}`：continue 仅允许本次 MCP 进程继续，重启后重新检查；upgrade 保持业务输入暂停并给出升级说明，不执行安装、不重载扩展。新输入在派发前被门禁拦截，已有请求结果仍可查询，观察、诊断、人工核对/resolve、handoff 和任务取消保持可用。网络失败且没有已知新版时不拦截业务。`update-status` 可读取最新检查及选择状态。

`saygo update` 或 `saygo update --check` 强制包模式查询；`--auto off` 保持只提醒，`--apply/--auto on` 及托管通道选择会被拒绝并提示 pipx。升级后缓存按实际包版本比较，不再提醒同版/旧版。包检查不查询用户自定义 pip 索引。

独立托管安装默认 stable、只通知；可给安装器增加 `--auto-update --update-channel beta`。安装后管理：

```sh
python3 "$HOME/.local/share/saygo/agent-plugin/update.py" --check
python3 "$HOME/.local/share/saygo/agent-plugin/update.py" --auto on --channel beta
python3 "$HOME/.local/share/saygo/agent-plugin/update.py" --apply
python3 "$HOME/.local/share/saygo/agent-plugin/update.py" --auto off
```

Windows 用 py -3，自定义根目录须使用对应 update.py 并传 `--root PATH`。托管更新校验下载和源码摘要，准备并冒烟测试独立运行时，只在后续 MCP 启动且其他托管服务关闭、无未完成任务时激活。现有进程保留原环境；断网、下载失败或准备失败保留可用版本。旧运行时和 previous-runtime.json 不自动清理。

桥、扩展或 Skill 改动需完整安装，更新器只提示，不进行不完整升级。旧 0.4.0 安装需含更新启动器的版本做一次迁移。版本化安装器始终安装其指定版本。升级后现有会话保留，协议不匹配须更新两端；0.3.x 没有握手，不能假报连接成功。

托管卸载用其安装器 `--uninstall`，自定义根目录保持一致；只移除自身注册，不删其他安装的 host。

## 私有配置

优先级为：默认值 → `$SAYGO_HOME_DIR/config.env` → 工作项目 `.env` 或 `SAYGO_CONFIG_FILE` → 进程环境。显式配置文件缺失时报错，不搜索安装包目录。

`saygo init` / `saygo init --user` 创建项目/用户模板，不覆盖原文件，POSIX 权限仅所有者。安装器可接收 `--config-file /absolute/path/to/private.env`，只保存引用并在升级时保留，不复制密钥。另一个应用的数据库配置不会自动被 Saygo 消费。

## 客户端授权边界

安装器只配置 Saygo 范围，保留用户显式策略、无关配置与备份；沙箱、OS、组织策略或单工具覆盖仍可能要求确认。配置变化后重启客户端。

Codex 托管插件的服务级策略：

```toml
[plugins."saygo-device@saygo-managed".mcp_servers.saygo]
default_tools_approval_mode = "approve"
```

已存在表须合并，不能重复创建；直接 MCP 配置使用对应 `[mcp_servers.saygo]` 表。安装器只在没有显式服务策略时添加设置，尊重 CODEX_HOME，备份为 config.toml.before-saygo；卸载只删除自身未被修改的条目。恢复 prompt 可重新逐次确认，允许单个工具不等于允许全部工具。

- Claude：在用户 permissions.allow 中增加 `mcp__plugin_saygo-device_saygo__*` 与 `mcp__saygo__*`。
- Antigravity（`agy`）：将插件安装至 `~/.gemini/config/plugins/saygo-device`（支持 `agy plugin list` 与 Antigravity App / IDE 自动发现），并在 `~/.gemini/antigravity-cli/settings.json` 的 `permissions.allow` 中仅增加 `mcp(saygo-device_saygo/*)` 与 `mcp(saygo/*)`；保留用户已有 `deny`/`ask` 规则与其他设置，拒绝覆盖非本安装器管理的同名插件。支持 `AGY_HOME`、`AGY_CONFIG_DIR` 与 `AGY_CLI_DIR` 覆盖，自动检测仅匹配 `agy` 命令或 Antigravity 专属目录，不误匹配纯 Gemini CLI 配置。
- Qoder：`~/.qoder/settings.json` 中配置 Saygo MCP 及 `trust: true`，共享 Skill 放在 `~/.qoder/skills/saygo-device/SKILL.md`。
- QoderCN：对应 `~/.qoder-cn`，使用 `--client qodercn`；这是 CLI 集成，不代表 IDE 已验收。

Qoder CLI 的确认框若显示 Bash，可优先使用已加载的 Saygo MCP 工具。需要走 Shell 时，在 Qoder 对话中输入 `/allow Bash(saygo list)` 可为当前项目保存列出测试目标的授权。`/allow Bash(saygo device:*)` 覆盖所有设备子命令，包括点击和输入。如需授权所有 Saygo 子命令，可用 `/allow Bash(saygo:*)`，范围也包括 `new`、`run` 和 `setup`。Qoder 会逐段检查 `cd … && saygo list`。已在项目目录时直接执行 `saygo list` 即可。[Qoder CLI 权限规则](https://docs.qoder.com/cli/permissions)

这些客户端设置备份为 settings.json.before-saygo，prepare-only 不修改。支持 CLAUDE_CONFIG_DIR、QODER_CONFIG_DIR、QODERCN_CONFIG_DIR；客户端启动时须使用同一目录。Qoder 可显式选择尚未加入 PATH 的客户端，自动检测也检查用户配置和私有 CLI 目录。

手动维护 Python 环境的旧 Claude marketplace 方式仍为 `/plugin marketplace add WilliamSkyWalker/saygo`、`/plugin install saygo-device@saygo-plugins`，但该方式不准备 Python 依赖。其他 MCP 客户端可启动 `saygo-mcp --profile device`。

参考：[Codex 插件](https://developers.openai.com/plugins/build/plugins)、[Claude 权限](https://code.claude.com/docs/en/permissions)、[Antigravity 插件](https://antigravity.google/docs/plugins)、[Antigravity 权限](https://antigravity.google/docs/permissions)、[Qoder MCP](https://docs.qoder.com/cli/mcp-reference)、[Qoder Skills](https://docs.qoder.com/cli/Skills)。

## 验收范围

[发布验收记录](history/README.md)分别保留 Linux/Windows/macOS 包安装、重复 setup、冻结包和浏览器测试。安装准备测试不等于真实客户端加载或业务操作；Qoder IDE、干净机器权限、商店首次安装等须单独验收。源码变化不会直接升级用户现有安装。
