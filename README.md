<div align="center">

<img src="assets/logo.svg" alt="AGY UE Studio Logo" width="128" height="128" />

# AGY UE Studio

**将完整的 Unreal Engine 5 游戏研发工作室全量细化转化为 Google Antigravity (AGY) 原生插件**

[![CI](https://github.com/AdaSeraph/agy-ue-studio/actions/workflows/ci.yml/badge.svg)](https://github.com/AdaSeraph/agy-ue-studio/actions/workflows/ci.yml)
[![Release](https://github.com/AdaSeraph/agy-ue-studio/actions/workflows/release.yml/badge.svg)](https://github.com/AdaSeraph/agy-ue-studio/actions/workflows/release.yml)
[![Hot-Update](https://github.com/AdaSeraph/agy-ue-studio/actions/workflows/hot-update.yml/badge.svg)](https://github.com/AdaSeraph/agy-ue-studio/actions/workflows/hot-update.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Node >= 20](https://img.shields.io/badge/Node-%3E%3D20-green.svg)](package.json)

[CLI 全流程手册](cli/README.md) · [English README](README.en.md) · [更新日志](CHANGELOG.md) · [第三方许可](THIRD_PARTY_NOTICES.md) · [安全策略](SECURITY.md)

</div>

---

## 项目简介

`agy-ue-studio` 将 `Claude-Code-Game-Studios`（`1.2.0+ue.7`，`ec31413`）的**全部**工作室资产——流程、Skill、Agent、Rule、Hook、脚本、文档、CLI、MCP 服务器、MCP Tool 以及可选 UE5 编辑器插件——全量细化转化为可直接加载、可测试、可发布、可热更新的 **Google Antigravity (AGY) 原生插件 (`v1.1.0`)**。

| 层级 | 数量 | 目录 / 入口 | 说明 |
| --- | ---: | --- | --- |
| **Role Agents** | **52** | `agents/*.md` | 总监 / 主程 / 策划 / QA / 发布 / 11 个 UE5 子专家 / 4 个动画蓝图架构师，全部已转为 AGY `subagent: true` 前置元数据与原生工具映射 |
| **Skills** | **172** | `skills/*/SKILL.md` | 169 个全量迁移（84 工作流 + 85 UE5/架构/MCP 知识，含完整 `lyra-bootstrap` 模板与参考）+ 3 个 AGY 原生运维技能（`agy-studio-cli`, `studio-hot-update`, `blueprint-reader`） |
| **Workflow Routes** | **87** | `studio/catalog/workflows.json` | 完整映射 `命令 -> Owner Agent -> 协同 Agents -> MCP 通道`（84 个工作室工作流 + 3 个 AGY 原生运维技能） |
| **Rules** | **1 + 13** | `rules/AGENTS.md` + `studio/rules/*.md` | 常驻精简规则（严格 < 24 KB 上限，防截断）+ 13 份完整领域细则（含 `production/agent-memory/**`） |
| **Native Lifecycle Hooks** | **7** | `hooks.json` + `hooks/agy-hook-router.mjs` | 跨平台零依赖 Node.js 严格 camelCase protojson 钩子路由（覆盖 `SessionStart` / `PreInvocation` / `PreToolUse` / `PostToolUse` / `Stop`），已原生吸收全部活跃安全与质量守卫 |
| **Config Schema** | **1** | `studio/config-schema.json` + `hooks/lib/project-config.mjs` | 零依赖 YAML 配置解析、分层覆盖、严格枚举校验与 rigor 预设展开，供 Node (`cli`/`mcp`/`hooks`) 与 `scripts/studio/` 共享 |
| **Built-in MCP Tools** | **20** | `mcp/agy-ue-studio-mcp.mjs` | 零依赖 Stdio MCP 服务器（支持 NDJSON 与 Content-Length 帧），新增 `studio_animloco_cli` 安全封装；含 6 个 Resources、4 个 Prompts 与可选实时 UE Streamable-HTTP 代理 |
| **UE MCP Channels** | **8** | `studio/catalog/mcp-channels.json` | `epic`、`ue-mcp`、`vibeue`、`blueprint-dump`、`anim-dump`、`blueprint-reader`、`animloco`、`als-agent-bridge` |
| **AnimLoco MCP Tools** | **151** | `studio/catalog/animloco-tools.json` | 从 `AnimLoco` Python toolsets（`16` 个模块 / `18` 个注册类 / `151` 个 `@tool_call` 装饰器，`149` 模块内唯一，`148` 全局唯一，含新增 `clean_room_toolset`）由 Python AST 精确提取 |
| **VibeUE Content Skills** | **39** | `tools/unreal-plugins/VibeUE/Content/Skills/` | 完整保留源码并已纳入统一检索索引 |
| **Studio Scripts** | **34** | `scripts/studio/` | 全部原工作室辅助脚本完成 AGY 路径化重构并与 `studio/config-schema.json` 协同 |
| **UE & Tool Suites** | **11** | `tools/` | 源码级保留：`mcp`, `anim-build`, `anim-dump`, `als-reconstruction`, `blueprint-reader`, `scenario-unreal`, `ue-ecosystem`, `ue-specifiers`, `unrealxu`, `unreal-plugins`, `migration`（零二进制、零 `node_modules`） |

---

## 整体架构

```mermaid
flowchart TB
    AGY["Google Antigravity (AGY)"]
    AGY --> PJ["plugin.json (v1.1.0) + assets/logo.svg"]
    AGY --> RULES["rules/AGENTS.md (<24KB) -> studio/rules/* (13)"]
    AGY --> AGENTS["agents/*.md (52 Subagents)"]
    AGY --> SKILLS["skills/*/SKILL.md (172 Skills / 87 Workflows)"]
    AGY --> HOOKS["hooks.json -> hooks/agy-hook-router.mjs + lib/{guards,project-config}.mjs"]
    AGY --> MCP["mcp_config.json -> mcp/agy-ue-studio-mcp.mjs (20 Tools)"]

    MCP --> CAT["studio/catalog/*.json (8 Live Catalogs)"]
    MCP --> CFG["studio/config-schema.json"]
    MCP --> PROXY["studio_proxy_unreal_mcp (Live HTTP Bridge)"]
    PROXY --> UE8000["Epic UE 5.8+ MCP (:8000/mcp) / VibeUE"]
    PROXY --> UE8017["AnimLoco MCP (:8011..8029/mcp, default 8017, 16 modules / 18 classes / 151 decorators)"]

    CLI["cli/agy-ue-studio.mjs (Unified CLI)"] --> CAT
    CLI --> CFG
    CLI --> DOCTOR["doctor --strict"]
    CLI --> UPD["scripts/hot-update.mjs (SHA-256 + Rollback)"]
    CLI --> PKG["scripts/package.mjs (tar.gz / zip / feed)"]
    CLI --> SHIP["scripts/auto-push-package.mjs (Auto Ship)"]
```

---

## 快速安装

### 方式一：Git Clone 直接作为 AGY 全局插件加载

```bash
git clone https://github.com/AdaSeraph/agy-ue-studio.git ~/.gemini/config/plugins/agy-ue-studio
```

Windows PowerShell：

```powershell
git clone https://github.com/AdaSeraph/agy-ue-studio.git "$env:USERPROFILE\.gemini\config\plugins\agy-ue-studio"
```

### 方式二：一键脚本安装（校验 SHA-256 + 自动体检）

**Windows (PowerShell):**

```powershell
irm https://raw.githubusercontent.com/AdaSeraph/agy-ue-studio/main/scripts/install.ps1 | iex
```

**macOS / Linux:**

```bash
curl -fsSL https://raw.githubusercontent.com/AdaSeraph/agy-ue-studio/main/scripts/install.sh | bash
```

> 插件**无必填环境变量/密钥变量**，克隆或安装后默认启用；内置 MCP 服务器 `agy-ue-studio` 与原生 Hooks 即刻可用。

---

## CLI 命令行手册

> 完整端到端开发流程分步指南、全部 CLI/子命令触发矩阵，以及 **172 个 Skills / 52 个 Agents / 87 个 Workflows / 20 个内置 MCP 工具 / 8 个 MCP 通道 / 151 个 AnimLoco `@tool_call` 装饰器 / 1 + 13 条 Rules / 7 条 Hooks** 全量零遗漏映射，请参阅 **[`cli/README.md`](cli/README.md)**。

```bash
# 状态与健康体检
node cli/agy-ue-studio.mjs status
node cli/agy-ue-studio.mjs doctor --strict

# 配置解析与校验（替代旧脚本，共享 studio/config-schema.json）
node cli/agy-ue-studio.mjs config resolve --keys rigor,workflow,review_mode,automation
node cli/agy-ue-studio.mjs config get platform.cert_tier --default steam
node cli/agy-ue-studio.mjs config validate
node cli/agy-ue-studio.mjs config code-root

# 检索与路由
node cli/agy-ue-studio.mjs list agents
node cli/agy-ue-studio.mjs list skills --filter gas
node cli/agy-ue-studio.mjs list mcp-channels
node cli/agy-ue-studio.mjs list animloco-tools --class AnimLocoCleanRoomTools
node cli/agy-ue-studio.mjs search motion-matching
node cli/agy-ue-studio.mjs route /anim-architect

# 内置 MCP 服务 & UE MCP 安装器
node cli/agy-ue-studio.mjs mcp serve
node cli/agy-ue-studio.mjs mcp setup status

# 动画 Snapshot v4 Clean-Hub 工具链 & 离线蓝图读取
node cli/agy-ue-studio.mjs animloco --help
# 支持: export-raw | import-raw | build-clean-hub --force | audit-clean-hub | report-final --mode snapshot-v4 | verify --run --mode snapshot-v4
node cli/agy-ue-studio.mjs blueprint-read --help
```

---

## 内置 MCP 服务器 (`agy-ue-studio`) 与工具列表

在 `mcp_config.json` 中自动注册，零外部 npm 依赖，提供 **20 个工具、6 个资源、4 个提示模板**：

| 工具名 | 功能 |
| --- | --- |
| `studio_info` | 插件版本、路径与各层组件统计 |
| `studio_list_agents` / `studio_get_agent` | 检索或读取全部 52 个角色 Agent |
| `studio_list_skills` / `studio_get_skill` | 按分类过滤或读取全部 172 个 Skill 与附属文件列表 |
| `studio_route_workflow` | 解析工作流或 `/ue-*` Skill 的 Owner Agent、协同 Agent 与 MCP 通道 |
| `studio_list_rules` / `studio_get_rule` | 列出与读取 `AGENTS.md` 及 13 份领域规则 |
| `studio_list_hooks` | 查看原生 `hooks.json` 全部 7 条生命周期钩子路由 |
| `studio_list_mcp_channels` | 列出 8 个 UE MCP 通道与 39 个 VibeUE Content Skills |
| `studio_animloco_catalog` | 返回 AST 提取的 16 个模块 / 18 个类 / 151 个 `@tool_call` 装饰器（`149` 模块内唯一，`148` 全局唯一），支持按 `module`/`className`/`tool`/`query` 过滤 |
| `studio_animloco_cli` | 安全封装调用 `tools/anim-build/animloco_cli.py`（支持 `status`/`export-raw`/`import-raw`/`build-clean-hub`/`audit-clean-hub`/`report-final`/`verify`/`reconstruct`/`extend`、`--force`、`snapshot-v4`，强制隔离端口 `8011..8029`，默认 `8017`，严禁 `8000`） |
| `studio_search` | 跨全层关键词联合搜索 |
| `studio_doctor` | 在线运行 10 项结构与残留健康体检 |
| `studio_validate_path_guard` | 预检命令或文件路径是否触发安全守卫 |
| `studio_read_project_config` | 安全读取 UE 项目 `*.uproject`、解析 `project.yaml`/`project.local.yaml` 与脱敏 `.mcp.json` |
| `studio_inspect_ue_plugin_catalog` | 查看内置可选 UE 插件（`AnimLoco`、`BlueprintDumpTool`、`VibeUE`、`ALSAgentBridge`）安装方式 |
| `studio_generate_ue_mcp_config` | 生成 Epic UE 5.8+ / `ue-mcp` / `AnimLoco` (8011..8029，默认 8017，严禁 8000) 的 AGY `mcp_config.json` 配置片段 |
| `studio_proxy_unreal_mcp` | 可选实时 Streamable-HTTP 桥接，转发 JSON-RPC 请求至运行中的 UE 编辑器 |
| `studio_check_update` | 检查 GitHub Release (`stable`) 或 `update-feed` 分支 (`canary`) 是否有新版本 |

---

## 安全守卫 Hooks（`hooks.json`）

| AGY 生命周期事件 | Matcher | 守卫能力 |
| --- | --- | --- |
| `SessionStart` | — | 注入版本与组件摘要、git 分支、`project.yaml` 校验、Epic/`ue-mcp`/`AnimLoco` 就绪状态、文档/阶段漂移及 `active.md` 检查点预览 |
| `PreInvocation` | — | 仅在 `invocationNum === 0` 时提示恢复检查点（严格防刷屏） |
| `PreToolUse` | `run_command` | 拦截直接修改/删除 `.uasset`/`.umap` 与 `config.json`、强制 AnimLoco 隔离端口 `8011..8029`（默认 `8017`，严禁 `8000`）与 4 项安全编译参数、拦截宽泛 `UnrealEditor` 杀进程、校验证据/JSON/GDD（`git commit`）、确认受保护分支推送 / `git push --force` / `--no-verify` / `git tag` / `git merge` / `gh release` |
| `PreToolUse` | `write_file\|edit_file\|write_to_file\|replace_file_content` | 硬拦截 `.uasset`/`.umap`、`config.json` 与高置信度密钥泄漏；强制防覆盖、`project.yaml`/`project.local.yaml` 枚举/TAB/重复键与锁校验、`prototypes/` 边界、本地化冻结与只追加注册表校验 |
| `PreToolUse` | `read_file\|view_file` | 硬拦截读取 `config.json`、确认读取密钥文件（放行 `.env.example`），并对大型设计/架构文档执行有界分段读取提示 |
| `PostToolUse` | `write_file\|edit_file\|write_to_file\|replace_file_content` | 校验 `(assets\|Content)/**/Data/*.json` 语法、提示 `assets/*` 小写命名规范、编辑 `skills/*` 后提示 `/skill-test static`，并写入 `PLUGIN_DATA/logs/hooks.jsonl` |
| `Stop` | — | 按内容哈希去重归档 `active.md` 与 git 摘要至 `production/session-logs/session-log.md`（受 `features.session_state` 控制）并放行 |

---

## GitHub 编译、发布、热更新与全自动推送打包

### 1. CI 编译与验证（`.github/workflows/ci.yml`）
- 每次 `push` / `PR` 在 **Ubuntu + Windows** 双平台矩阵运行：
  - JSON 清单与目录校验
  - `doctor --strict`
  - `test-cli.mjs` / `test-hooks.mjs` / `test-mcp.mjs`
  - 全量 Python `py_compile` 检查与 Shell `bash -n` 语法检查
  - 打包构建 `dist/` 并校验 `SHA256SUMS.txt`、上传 Artifact

### 2. 发布流程（`.github/workflows/release.yml`）
- 推送 `v*.*.*` 标签或手动触发 `workflow_dispatch`：
  - 生成 `agy-ue-studio-v<ver>.tar.gz`、`agy-ue-studio-v<ver>.zip`、`manifest.json`、`SHA256SUMS.txt`、`update-feed.json`
  - 自动创建 GitHub Release 并附带发布说明
  - 更新 `update-feed` 分支上的 `stable/update-feed.json`

### 3. 热更新流程（`.github/workflows/hot-update.yml` + `scripts/hot-update.mjs`）
- 推送 `main` 分支后自动刷新滚动 `canary-latest` 预发布与 `update-feed` 分支
- 客户端执行热更新（**下载临时目录 → SHA-256 校验 → 预检 `doctor --strict` → 备份旧版并保留 `project.local.yaml`/`.mcp.json` → 原子切换 → 失败自动回滚**）：

```bash
# 检查更新
node cli/agy-ue-studio.mjs update --check
node cli/agy-ue-studio.mjs update --check --channel canary

# 执行热更新 / 指定版本 / 回滚
node cli/agy-ue-studio.mjs update --channel stable
node cli/agy-ue-studio.mjs update --ref v1.0.0
node cli/agy-ue-studio.mjs update --rollback
```

### 4. 全自动推送打包（`scripts/auto-push-package.mjs` + `.github/workflows/auto-package.yml`）

本地一键完成 **目录更新 → 体检 → 全量测试 → 版本递增 → 打包 → 提交 → 打 Tag → 推送**：

```bash
# 预览流程
npm run ship -- --bump patch --dry-run

# 全自动执行并推送至 GitHub（触发 CI -> Release -> Hot-Update）
npm run ship -- --bump patch
```

Windows PowerShell / Unix 快捷脚本：`scripts/ship.ps1`、`scripts/ship.sh`。
也可直接在提交信息中包含 **`[release]`** 推送至 `main`，由 GitHub Actions 自动递增版本、打标签并完成打包发布。

---

## 反馈与迭代（Feedback & Issues）

欢迎各位在实际项目中使用 `agy-ue-studio` 后积极反馈体验——无论是 Bug、文档遗漏、工作流改进想法、UE5 / AnimLoco 兼容性问题，还是新功能建议，都欢迎提 Issue 告诉我们，方便作者持续调整和迭代。

- **提交或浏览反馈**：[GitHub Issues](https://github.com/AdaSeraph/agy-ue-studio/issues) · [选择 Issue 模板新建](https://github.com/AdaSeraph/agy-ue-studio/issues/new/choose)
- **Issue 模板**：[Bug 报告模板](.github/ISSUE_TEMPLATE/bug_report.md) · [功能建议模板](.github/ISSUE_TEMPLATE/feature_request.md)
- **参与贡献**：请参阅 [CONTRIBUTING.md](CONTRIBUTING.md)

反馈问题时建议附上以下信息（便于快速定位）：

- 插件版本（`node cli/agy-ue-studio.mjs version`）与操作系统 / Shell
- Unreal Engine 版本（如涉及 UE MCP 或 AnimLoco）
- `node cli/agy-ue-studio.mjs doctor --strict` 的完整输出
- 最小复现步骤、触发的 Skill / Agent / CLI 命令及报错日志（请勿附带密钥或私有项目资产）

---

## 许可证与致谢

本项目基于 [MIT License](LICENSE) 开源。部分内置工具与 UE 编辑器插件遵循各自原开源协议（MIT / Apache-2.0），详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
