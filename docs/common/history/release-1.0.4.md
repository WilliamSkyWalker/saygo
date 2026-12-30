# 1.0.4 发布与验证记录

记录日期：2026-12-30。经用户明确确认，发布 Saygo `1.0.4`（Python 包、托管运行时与客户端插件，标签 `v1.0.4`）及 Saygo Browser 扩展 `1.0.1`，新增 Windows 与 Chrome 操作录制（`saygo record`）、双目标编译（元素定位 `version: 2` `.locator.json` 与中文视觉 BDD `.feature` / `.md`）及双模式/混合回放（`saygo replay --mode tree|image|hybrid`），并同步更新公开隐私政策（`https://saygo.work/privacy.html`）。原生桌面安装包不在本轮发布范围内。

## 修改范围

| 模块 | 问题与行为变化 |
| --- | --- |
| 录制引擎与脱敏（`saygo/recording/`） | 新增 `Sanitizer`（密码框落盘前即刻替换为 `${PASSWORD}`，`.env` / `_accounts.json` 凭据与邮箱脱敏）、`RecordingBundle`（落盘于 `$SAYGO_HOME_DIR/recordings/<rec_id>/`，保存高 DPI 标记裁剪图 `marked.png` / `crop.png`、过滤被拒绝动作、隔离 `needs_review` 并在 `resolve` 后回溯更新、支持 `create_from_task`）、`compile_to_locator`（生成无原始坐标的 `version: 2` `.locator.json`）与 `compile_to_visual_case`（合并连续点击输入与滚动，输出经 `gherkin.parse_feature` 校验的中文 `.feature` / `.md` 用例） |
| CLI 与共享服务 / Runtime 集成 | `saygo/cli.py` 新增 `record` 与 `replay` 子命令（`saygo/commands/record.py`、`replay.py`）；`saygo/devices/service.py` 与 `saygo/runtime/interactive.py` 接入派发前后采集与 `resolve` 对账；`saygo/runtime/schema.py` 保持默认 `version: 1` 严格校验并在 `allow_v2=True` 时校验 `locate_action` / `element_check`；`saygo/runtime/engine.py` 新增 `validate_locator_mode` 静态预检、`_locate_action`、`_element_check` 与 `${VAR}` 注入 |
| Windows 元素定位（UIA + MSAA） | `saygo/platforms/windows_runner.ps1`、`windows_runner.py`、`desktop_win.py` 与 `config.py`（`WIN_BACKGROUND`）新增 `inspect_point` / `locate_element`，结合 UIA 与 MSAA `AccessibleObjectFromWindow`、Win32 `EM_GETPASSWORDCHAR` / `ES_PASSWORD` 密码检测、纯数字句柄 `AutomationId` 过滤及最内层业务容器消歧 |
| Chrome / 浏览器元素定位（扩展 `1.0.1` + CDP + Selenium） | 新增 `saygo/platforms/browser_dom_locator.py` 并同步集成至 `extensions/saygo-browser/background.js`（隔离执行环境 `inspect_point` / `locate_element`）、`browser_extension.py`、`browser_playwright.py` 与 `browser.py`，支持 Shadow DOM、`<input type="password">` 与 `<canvas>` 识别、DFS 业务文本优先的容器消歧及视口外 `scrollIntoView` |
| 隐私政策、文档与版本元数据 | 统一将 Python/Runtime/插件升至 `1.0.4`、扩展 `manifest.json` 升至 `1.0.1`；同步更新 `website-project/privacy.html`、`docs/browser-extension/{privacy,store,README}.md`、`docs/common/{operations,workflows,release-notes}.md` 及 `doc-todo/` |

## 发布前验证

### 真实环境零 Mock 端到端验证（Windows 11 x64 交互桌面会话）

| 测试套件与目标 | 运行环境与范围 | 实际结果 |
| --- | --- | --- |
| `tests/control_demo/test_background_live.py` + `tests/recording_demo/test_windows_recording_live.py`（`SAYGO_TEST_WINDOWS=1`） | 真实 Windows 11 x64 交互桌面会话 + WinForms 订单测试应用（`order_fixture.ps1`）；覆盖后台模式录制、密码框脱敏、双目标编译（`.locator.json` + 中文 `.feature`）、缩放窗口并交换行顺序后的 `tree` 回放、移除目标失败与歧义拒绝 | 3 项通过（43.431s，退出码 0） |
| `tests/recording_demo/test_chrome_recording_live.py`（`SAYGO_TEST_CHROME`） | 真实 Windows 11 x64 交互桌面会话 + Google Chrome 159.0.8154.113（Playwright CDP）与独立 Chromium 161.0.8219.4（真实加载 `extensions/saygo-browser` + `browser_bridge.py` 本地桥）；覆盖录制、Shadow DOM、密码框脱敏、双目标编译、缩窄视口并重排行顺序后的 `tree` 回放、`<canvas>` 严格模式预检拒绝及歧义拒绝 | 2 项通过（143.398s，退出码 0） |

### 本地离线回归与打包预检（macOS arm64 / Python 3.15.2 / Node 26.14.0）

| 命令或检查 | 类型 | 实际结果与范围 |
| --- | --- | --- |
| `saygo/platforms/windows_runner.ps1` 与 `tests/recording_demo/order_fixture.ps1` ASCII 检查 + 官网 HTML 结构校验 | 静态门禁 | 全部纯 ASCII（`<= 0x7F`）；`website-project/privacy.html` 与 `index.html` 标签平衡通过 |
| `node --test tests/extension_demo/test_*.mjs` | 离线 JS 回归 | 90 项通过、0 失败（1 项 opt-in macOS live 跳过，不计通过） |
| `python scripts/render_requirement_cases.py --check` | 契约同步 | 638 条独立 BDD / unittest 契约同步通过 |
| `python scripts/check_mcp_stdio.py` | 协议握手 | MCP 2.3.0 `device` 与 `full` profile 握手、工具集、Schema 及查询检查通过 |
| `tests/recording_demo` + `tests/extension_demo/test_bridge.py` | 离线单元测试 | `recording_demo` 5 项通过（3 项 opt-in live 跳过）；`test_bridge.py` 20 项通过（覆盖 `VERSION="1.0.4"`） |
| `tests/control_demo/{test_*install*,test_update*,test_requirements,test_agent_service}.py` + `runtime_demo` + `desktop_demo/test_desktop.py` + `vision_demo` + `cli_demo`（非 `openai` 4 个文件） | 离线单元测试 | 共 816 项通过（安装 43 + 更新 46 + 需求与共享服务 646 + 运行时 43 + 桌面决策 10 + 视觉 10 + CLI 18；需可选 `appium`/`selenium`/`openai` extra 的用例未在此最小 `[mcp]` 环境执行） |
| 独立 build venv `python -m build` 与 `python -m twine check --strict` | 打包检查 | 生成 `saygo_agent_control-1.0.4.tar.gz` 与由 sdist 构建的 `saygo_agent_control-1.0.4-py3-none-any.whl`，严格检查均 `PASSED` |
| `scripts/check_python_package.py <wheel>` + 独立 venv `saygo record/replay --help` | 干净环境包验收 | 仓库外独立 `venv` 安装 wheel、首次与重复 `--prepare-only` setup、插件 `doctor.py`、MCP 导入、版本核对（`1.0.4`）及 `saygo record --help` / `saygo replay --help` 全部通过 |
| `scripts/build_release.py` + `publish_chrome_store.validate_package` | 发行归档白名单 | 生成 `saygo-1.0.4.zip`（214 项白名单文件，无 `.env`/`saygo.iml`/私有数据）、`install-saygo-1.0.4.py`（哈希锁定）及 `saygo-browser-1.0.1-{development,store}.zip`（store 包校验通过且不含 `key`） |

## 已发布产物与状态

标签 `v1.0.4` 指向提交 `90b5375544ccf6cc20a626ef3680a90bed586b00`（注解标签对象 `e362784d0a901ca530aa56fc0e0699469cc1635b`）。

三项发布/部署工作流全部成功：

- [官网 Cloudflare Pages 部署 #52711897547](https://github.com/WilliamSkyWalker/saygo/actions/runs/52711897547)：在打标前部署成功，实测 `https://saygo.work/privacy.html` 已包含 `1.0.1` 隔离定位操作（`inspect_point` / `locate_element`）披露；执行 `curl -fsSL https://saygo.work/install.sh | /bin/sh -s -- --check` 返回 `Latest Saygo: 1.0.4 (stable)`。
- [Python package 发布流程 #52711997461](https://github.com/WilliamSkyWalker/saygo/actions/runs/52711997461)：成功发布至 PyPI。
- [GitHub Release / 浏览器商店流程 #52711997460](https://github.com/WilliamSkyWalker/saygo/actions/runs/52711997460)：于 2026-12-30 08:28:59 UTC 正式公开 [GitHub Release v1.0.4](https://github.com/WilliamSkyWalker/saygo/releases/tag/v1.0.4)（非草稿、非预发布）；[商店作业 #163136417548](https://github.com/WilliamSkyWalker/saygo/actions/runs/52711997460/job/163136417548) 成功上传并提交浏览器扩展 `1.0.1`，Chrome Web Store v2 API 返回 `submitted.state = PENDING_REVIEW`（`1.0.1` 等待 Google 审核），商店当前正式分发版本仍为 `1.0.0`（`PUBLISHED` / 100%）。

公开 [PyPI 1.0.4](https://pypi.org/project/saygo-agent-control/1.0.4/) 索引确认两个文件均未撤回，已公开下载并逐字节核对大小与 SHA256；GitHub Release 六个公开资产已全部下载并核对与 `SHA256SUMS` 一致：

| 渠道 / 文件 | 字节数 | SHA256 |
| --- | ---: | --- |
| PyPI / `saygo_agent_control-1.0.4-py3-none-any.whl` | 1,286,527 | `e97f692c75087f6e8f205e395ce0b5c1aa43e37b5cb2b164259c089431bf4157` |
| PyPI / `saygo_agent_control-1.0.4.tar.gz` | 691,769 | `42242da076a13c678c380267519c6356073ecff1ab1cc927e1892bc443d93eca` |
| GitHub / `saygo-1.0.4.zip` | 811,847 | `fd588f3b7317afa3bcd259f33a648a458bab519411631db7d0eabfb1ea486b1c` |
| GitHub / `install-saygo-1.0.4.py` | 47,652 | `9834f8e83e271f2e8569a2b3b417116caa0591ff396565476ac7c6363c3fd239` |
| GitHub / `release-manifest.json` | 578 | `c22f8252a69f5040bb8f4b26093e5a7382ec19e643e19159afd75c68579e29eb` |
| GitHub / `SHA256SUMS` | 369 | `ab8a2b05334cba031dfc89017f304405ac0701eafccb67060c4847438c5a0979` |
| GitHub / `saygo-browser-1.0.1-development.zip` | 25,701 | `d3e1c143326a62334470815ea7e5066b1ecb1e1b871187d3c649a1fe472e89af` |
| GitHub / `saygo-browser-1.0.1-store.zip` | 25,360 | `6537b90c44759680dcd4cd08a04a748dba892f1bb9264457fd50485f8dec2917` |

## 本机用户环境状态

发布完成后执行 `saygo update --apply` 检测到可用版本 `v1.0.4`，因当前存在活跃的 Agent MCP 会话，更新器按安全保护返回 `deferred`（`Close other Agent sessions and finish or cancel unfinished tasks before updating.`），未强行覆盖运行中的托管环境，亦未断开或重载在线浏览器扩展。本机托管安装当前保持 `1.0.3`；关闭活跃 Agent 会话后运行 `saygo update --apply` 即可平滑切至 `1.0.4`。

## 兼容性与限制

- 既有会话、`version: 1` `saygo workflow` 与浏览器桥协议（protocol 1）保持兼容。
- 浏览器扩展 `1.0.1` 提交 Chrome 网上应用店审核后需等待 Google 审核通过并由浏览器分发；升级 Python 运行时不会主动断开或重载在线扩展。
- macOS、Android、iOS 元素树定位尚未实现（`--mode tree` 静态预检会明确拒绝不支持的平台）；原生桌面二进制包未在本轮发布。
