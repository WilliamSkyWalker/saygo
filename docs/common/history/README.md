# 历史变更与验收记录

[公共文档](../README.md) · [当前需求](../requirements.md)

本目录保留当时的提交、环境、结果与发布核对，文中的“本次”“已发布”仅对应记录的日期和版本，不构成今天的在线状态或后续发布授权。文档整理没有重新执行这些历史测试。

| 记录 | 范围 |
| --- | --- |
| [更新历史](CHANGELOG.md) | 各版本主要改动、迁移及历史发布状态 |
| [1.0.4 发布与验证](release-1.0.4.md) | 新增操作录制（`saygo record`）与双模式回放（`saygo replay`），支持 Windows（UIA+MSAA）与 Chrome（扩展 1.0.1 + Playwright CDP）双目标编译（元素定位脚本 + 中文视觉 BDD 用例）；Windows 与 Chrome 真机零 Mock 闭环通过，扩展 1.0.1 提交商店审核 |
| [1.0.3 发布与验证](release-1.0.3.md) | 原生支持 Google Antigravity (`agy`)、官网新增 Antigravity 入口、安装版 `saygo new/list` 模板打包与动态工作区解析及 Qoder 授权说明；PyPI/GitHub/官网同步，本机真实 `agy` 闭环通过，浏览器扩展保持 1.0.0 |
| [1.0.2 发布与验证](release-1.0.2.md) | 全局/PEP 668 Python `saygo setup` 自动隔离、venv 依赖满足跳过、跨平台 `install.sh`/`install.ps1` 与托管 `saygo` CLI 启动器；PyPI/GitHub/官网同步，浏览器扩展保持 1.0.0 |
| [1.0.1 发布与验证](release-1.0.1.md) | 局部画面保护、拒绝证据与用户升级选择；PyPI 已发布并核对公开 wheel/sdist 与 SHA256，扩展保持 1.0.0 |
| [1.0.0 发布与验证](release-1.0.0.md) | 逻辑选页、后台链接 URL 打开与 Android 设置指引；macOS 27 / Chrome 157.0.8103.50 实机 1 项通过；PyPI/GitHub 已发布并核对公开下载，扩展 1.0.0 待审核、正式分发仍为 0.4.21；云端检查已移除，失败记录保留 |
| [0.4.21 验收](release-0.4.21.md) | 60 秒观察、动作后证据复用、浏览器焦点/启动连接；PyPI/GitHub 发布核验、三平台安装通过，扩展 0.4.21 待审核 |
| [0.4.20 验收](release-0.4.20.md) | 补齐 sdist/wheel 的三个插件文件、安装完整性与 PyPI 发布 |
| [0.4.19 验收](release-0.4.19.md) | 人工接管键盘修复、性能重构与 PyPI 发布 |
| [0.4.18 验收](release-0.4.18.md) | 用户追加授权的新版本发布与网络完整性验证 |
| [0.4.17 验收](release-0.4.17.md) | 输入安全与完整网络正文修复 |
| [0.4.16 验收](release-0.4.16.md) | 共享浏览器桥、桌面打包与三平台发布检查 |
| [0.4.14 验收](release-0.4.14.md) | 更新提醒修复、633 条自动化、包安装与发布 |
| [0219ef3 桌面改动](desktop-change-0219ef3.md) | 自动连接、应用清单与整机任务的提交说明 |

持续有效的行为在需求和各端指南维护；当前版本对外说明单独保留在[发布说明](../release-notes.md)，供发布工作流读取。待办与已否决方案见[需求差异](../requirements.md#待验收与后续计划)和[性能计划](../performance.md)。
