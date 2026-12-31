# AGY UE Studio CLI 全流程使用手册与全量映射索引

> 适用版本：`agy-ue-studio v1.1.0` | Node.js `>= 20.0.0` | Python 3（仅 `animloco` / `package` zip 构建需要） | 零外部 npm 运行时依赖（内置 CLI / MCP / Hooks）
>
> 本手册基于仓库源码与实时生成的 `studio/catalog/*.json` 目录编写，覆盖 **端到端开发流程分步 CLI 操作**、**逐命令/子命令触发矩阵** 以及 **100% 零遗漏全量映射附录**。
>
> 返回项目首页：[中文 README](../README.md) · [English README](../README.en.md) · [更新日志](../CHANGELOG.md) · [常驻规则 `rules/AGENTS.md`](../rules/AGENTS.md)

## 目录

- [1. 概览与单入口架构](#1-概览与单入口架构)
  - [1.1 CLI 入口总览](#11-cli-入口总览)
  - [1.2 权威目录计数快照](#12-权威目录计数快照)
  - [1.3 环境变量与退出码约定](#13-环境变量与退出码约定)
- [2. 端到端开发流程分步 CLI 指南](#2-端到端开发流程分步-cli-指南)
  - [Step 1：安装与环境自检](#step-1安装与环境自检)
  - [Step 2：项目配置解析与校验](#step-2项目配置解析与校验)
  - [Step 3：能力发现与工作流路由](#step-3能力发现与工作流路由)
  - [Step 4：UE MCP 通道初始化、配置与巡检](#step-4ue-mcp-通道初始化配置与巡检)
  - [Step 5：AnimLoco / Snapshot v4 构建、Clean Hub 与验证流水线](#step-5animloco--snapshot-v4-构建clean-hub-与验证流水线)
  - [Step 6：离线蓝图读取（blueprint-read）](#step-6离线蓝图读取blueprint-read)
  - [Step 7：Catalog 重建、测试、打包、热更新、回滚与发布](#step-7catalog-重建测试打包热更新回滚与发布)
- [3. 逐命令/子命令完整触发矩阵](#3-逐命令子命令完整触发矩阵)
  - [3.1 `cli/agy-ue-studio.mjs` 全部命令与子命令](#31-cliagy-ue-studiomjs-全部命令与子命令)
  - [3.2 `tools/anim-build/animloco_cli.py` 全部子命令](#32-toolsanim-buildanimloco_clipy-全部子命令)
  - [3.3 `tools/mcp/setup-mcp.sh` 全部子命令与选项](#33-toolsmcpsetup-mcpsh-全部子命令与选项)
  - [3.4 `package.json` 全部 npm 脚本](#34-packagejson-全部-npm-脚本)
- [4. 全量零遗漏映射附录](#4-全量零遗漏映射附录)
  - [附录 A：全部 172 个 Skills 完整清单](#附录-a全部-172-个-skills-完整清单)
  - [附录 B：全部 52 个 Agents 完整清单](#附录-b全部-52-个-agents-完整清单)
  - [附录 C：全部 87 个 Workflows 路由清单](#附录-c全部-87-个-workflows-路由清单)
  - [附录 D：全部 20 个 Built-in Studio MCP 工具与 Resources / Prompts](#附录-d全部-20-个-built-in-studio-mcp-工具与-resources--prompts)
  - [附录 E：全部 8 个 UE MCP 通道](#附录-e全部-8-个-ue-mcp-通道)
  - [附录 F：全部 16 个 AnimLoco Toolset 模块 / 18 个注册类 / 151 个 `@tool_call` 工具](#附录-f全部-16-个-animloco-toolset-模块--18-个注册类--151-个-tool_call-工具)
  - [附录 G：全部 1 + 13 条 Rules 与 7 条 Native Hooks + 安全守卫摘要](#附录-g全部-1--13-条-rules-与-7-条-native-hooks--安全守卫摘要)
  - [附录 H：39 个 VibeUE Content Skills 与 85 条 `ue-skill-map` 索引](#附录-h39-个-vibeue-content-skills-与-85-条-ue-skill-map-索引)
- [5. 反馈与迭代](#5-反馈与迭代)

---

## 1. 概览与单入口架构

`agy-ue-studio` 采用**单入口零依赖架构**：统一 CLI（`cli/agy-ue-studio.mjs`）、内置 Stdio MCP 服务器（`mcp/agy-ue-studio-mcp.mjs`）和原生生命周期钩子路由（`hooks/agy-hook-router.mjs`）共享同一套配置解析器（`hooks/lib/project-config.mjs`）、安全守卫（`hooks/lib/guards.mjs`）和实时生成目录（`studio/catalog/*.json`）。

```mermaid
flowchart LR
    USER["开发者 / AGY Agent"]
    CLI["统一 CLI: cli/agy-ue-studio.mjs<br/>bin/agy-ue-studio(.cmd)"]
    MCP["Built-in MCP Server<br/>mcp/agy-ue-studio-mcp.mjs (20 Tools)"]
    HOOKS["Native Hooks (7 Handlers)<br/>hooks.json -> hooks/agy-hook-router.mjs"]
    RULES["Rules<br/>rules/AGENTS.md + studio/rules/* (13)"]
    CAT["studio/catalog/*.json (8 Catalogs)"]
    CFG["studio/config-schema.json<br/>hooks/lib/project-config.mjs"]
    GUARDS["hooks/lib/guards.mjs"]
    ANIM["tools/anim-build/animloco_cli.py<br/>ports 8011..8029 (default 8017)"]
    SETUP["tools/mcp/setup-mcp.sh<br/>install-studio-mcp.sh"]
    BPR["tools/blueprint-reader/<br/>scripts/read-blueprint.mjs"]
    OPS["scripts/{generate-catalogs,package,<br/>hot-update,auto-push-package}.mjs"]

    USER --> CLI
    USER --> MCP
    USER --> HOOKS
    HOOKS --> GUARDS
    HOOKS --> CFG
    HOOKS --> RULES
    CLI --> MCP
    CLI --> CFG
    CLI --> GUARDS
    CLI --> ANIM
    CLI --> SETUP
    CLI --> BPR
    CLI --> OPS
    MCP --> CAT
    MCP --> CFG
    MCP --> GUARDS
    MCP --> ANIM
```

### 1.1 CLI 入口总览

| 入口 | 文件路径 | 运行时要求 | 核心职责 |
| --- | --- | --- | --- |
| 统一 CLI（推荐） | [`cli/agy-ue-studio.mjs`](agy-ue-studio.mjs)（`npm link` 后可用 `agy-ue-studio`） | Node.js `>= 20`（零依赖） | `status`/`doctor`/`list`/`search`/`route`/`config`/`mcp`/`animloco`/`blueprint-read`/`update`/`package`/`ship`/`version` |
| Shell 包装器（POSIX） | [`bin/agy-ue-studio`](../bin/agy-ue-studio) | `sh` + Node.js `>= 20` | 透传全部参数至 `node cli/agy-ue-studio.mjs` |
| Cmd 包装器（Windows） | [`bin/agy-ue-studio.cmd`](../bin/agy-ue-studio.cmd) | CMD + Node.js `>= 20` | 透传全部参数至 `node cli/agy-ue-studio.mjs` |
| AnimLoco 多端口 CLI | [`tools/anim-build/animloco_cli.py`](../tools/anim-build/animloco_cli.py) | Python 3（Windows 推荐 UE5 自带 Python 或 `py -X utf8`） | 隔离端口 `8011..8029`（默认 `8017`，严禁 `8000`）与旧版 Project-03（`8013`/`8023`）动画构建、Snapshot v4 Clean-Hub 导出/导入/构建/审计/报告/验证 |
| UE MCP 通道安装器 | [`tools/mcp/setup-mcp.sh`](../tools/mcp/setup-mcp.sh) / [`tools/mcp/install-studio-mcp.sh`](../tools/mcp/install-studio-mcp.sh) | `bash`（Windows 用 Git Bash）+ Node.js `>= 20` | 按 UE 版本或指定通道在本地启用/移除 `epic`、`ue-mcp`、`vibeue`、`blueprint-dump`、`anim-dump`、`animloco` |
| 离线蓝图读取器 | [`tools/blueprint-reader/scripts/read-blueprint.mjs`](../tools/blueprint-reader/scripts/read-blueprint.mjs) | Node.js `>= 20` + 首次 `npm ci` | 离线解析 BlueprintUE 链接、剪贴板文本、Markdown 导出与 BPGraph 包装为图谱报告 |
| npm 脚本入口 | [`package.json`](../package.json) | Node.js `>= 20` / `npm` | `doctor`、`status`、`catalogs`、`test`（含 `test:cli`/`test:hooks`/`test:mcp`）、`mcp`、`package`、`update:check`、`update`、`ship` |

### 1.2 权威目录计数快照

以下计数直接提取自 [`studio/catalog/*.json`](../studio/catalog/)、[`mcp/agy-ue-studio-mcp.mjs`](../mcp/agy-ue-studio-mcp.mjs)、[`hooks.json`](../hooks.json) 与 [`rules/AGENTS.md`](../rules/AGENTS.md)：

| 组件层 | 精确数量 | 来源文件 | 细分说明 |
| --- | ---: | --- | --- |
| **Skills** | **172** | `studio/catalog/skills.json` | `workflow`: 69、`ue-knowledge`: 84、`team`: 9、`architecture`: 5、`agy-ops`: 3、`mcp`: 2（其中 87 个路由在 `workflows.json`，85 个知识技能在 `ue-skill-map.json`，零重叠零孤儿） |
| **Role Agents** | **52** | `studio/catalog/agents.json` | 全部 52 个均配置 `subagent: true` / `mainAgent: false` |
| **Workflow Routes** | **87** | `studio/catalog/workflows.json` | 84 个工作室工作流 + 3 个 AGY 原生运维技能（`agy-studio-cli`、`blueprint-reader`、`studio-hot-update`） |
| **Rules** | **1 + 13** | `rules/AGENTS.md` + `studio/catalog/rules.json` | 常驻 `rules/AGENTS.md`（7011 / 24000 B）+ 13 条按需领域规则 |
| **Native Lifecycle Hooks** | **7** | `hooks.json` | `SessionStart`(1) + `PreInvocation`(1) + `Stop`(1) + `PreToolUse`(3) + `PostToolUse`(1) |
| **Built-in MCP Tools** | **20** | `mcp/agy-ue-studio-mcp.mjs` | 另含 **6 个 Resources** 与 **4 个 Prompts** |
| **UE MCP Channels** | **8** | `studio/catalog/mcp-channels.json` | `epic`、`ue-mcp`、`vibeue`、`als-agent-bridge`、`blueprint-dump`、`anim-dump`、`blueprint-reader`、`animloco` |
| **AnimLoco Toolsets** | **16 模块 / 18 类 / 151 装饰器** | `studio/catalog/animloco-tools.json` | **149 模块内唯一**，**148 全局唯一**（含 `clean_room_toolset` 新增 9 个工具） |
| **VibeUE Content Skills** | **39** | `studio/catalog/vibeue-skills.json` | 源码保留于 `tools/unreal-plugins/VibeUE/Content/Skills/` |
| **UE Knowledge Skill Map** | **85** | `studio/catalog/ue-skill-map.json` | 与 `studio/docs/ue-skill-map.md` 对齐 |
| **Config Schema** | **1** | `studio/config-schema.json` | 25 项枚举、15 项 `locallyOverridable`、25 项 `notLocal`、3 套 `rigorPresets` |

### 1.3 环境变量与退出码约定

| 环境变量 | 读取位置 | 默认值 / 用途 |
| --- | --- | --- |
| `PLUGIN_ROOT` | `mcp/agy-ue-studio-mcp.mjs` | 默认为仓库根目录；覆盖内置 MCP 读取目录与脚本路径 |
| `PLUGIN_DATA` | `hooks/agy-hook-router.mjs`、`scripts/hot-update.mjs` | 可选；钩子审计日志写入 `PLUGIN_DATA/logs/hooks.jsonl`，热更新备份写入 `PLUGIN_DATA/backups/`（缺省回退 `~/.agy-ue-studio/backups`） |
| `AGY_PROJECT_DIR` | `hooks/lib/project-config.mjs` | 当未显式传 `--project` 且存在 `project.yaml` 时指定项目根目录 |
| `UNREAL_MCP_URL` | `mcp/agy-ue-studio-mcp.mjs`（`studio_proxy_unreal_mcp`） | 目标 Streamable-HTTP MCP 地址；缺省为 `http://127.0.0.1:${ANIMLOCO_MCP_PORT:-8000}/mcp` |
| `ANIMLOCO_MCP_PORT` | `mcp/agy-ue-studio-mcp.mjs`、`hooks/lib/guards.mjs` | `studio_proxy_unreal_mcp` 回退端口；在命令守卫中被强制校验须位于 `8011..8029`（严禁 `8000`） |
| `ANIM_BUILD_MCP_PORT` | `hooks/lib/guards.mjs` | 若出现在命令中，守卫强制校验位于 `8011..8029`（严禁 `8000` 且禁止重复） |
| `ANIMLOCO_ENGINE` | `tools/anim-build/animloco_cli.py` | Unreal Engine 根目录，默认 `D:\UE_5.8` |

**退出码约定**：

| 退出码 | 含义 | 典型场景 |
| ---: | --- | --- |
| `0` | 成功 / 检查通过 | 正常完成、`doctor --strict` 零错误零警告、`--dry-run` 预演通过、`config validate` 通过 |
| `1` | 运行失败 / 校验未过 / 部分跳过 | `doctor` 存在 error、`doctor --strict` 存在 warning、`config validate` 不合规、`animloco verify` 状态非 `PASS`、`setup-mcp.sh` 存在 failed/skipped、未捕获异常 |
| `2` | 用法或参数被拒 | 未知子命令、`list` 未知 target、`search`/`route`/`config get` 缺参数、`animloco` 传入非法/越界/重复/缩写 `--port`、`setup-mcp.sh` 未知选项、`blueprint-read --strict` 检测到图谱链接不完整 |

---

## 2. 端到端开发流程分步 CLI 指南

下面按从零初始化到发布维护的完整生命周期分 7 步给出可直接复制执行的命令、预期输出、安全门禁与失败恢复方法。

### Step 1：安装与环境自检

**前置条件**：已安装 Node.js `>= 20.0.0`；如需运行 AnimLoco CLI 或打包生成 `.zip`，需安装 Python 3；如需执行 `mcp setup`，需 `bash`（Windows 用 Git Bash）。

**命令与选项**：

- `version`（别名 `--version`、`-v`）：打印 `plugin.json` 当前版本。
- `help`（别名 `--help`、`-h`）：打印统一 CLI 帮助文本。
- `status [--json]`：输出插件版本、根目录、仓库 URL 以及全部组件层精确计数。
- `doctor [--strict] [--strict=false] [--strict=0|1] [--json]`：执行 10 项结构与残留健康检查（`plugin.json`、`rules/AGENTS.md` 24 KB 上限、`agents`、`skills`、`hooks.json`、`mcp_config.json`、`config-schema`、`catalogs`、`legacy-removed`、`runtime-no-claude-refs`）。`--strict` / `--strict=1` 将 warning 视为失败退出 `1`；`--strict=false` / `--strict=0` 仅在 error 时退出 `1`。

**精确示例**：

```bash
# 一键查看版本与帮助
node cli/agy-ue-studio.mjs version
node cli/agy-ue-studio.mjs help

# 查看各层组件状态（支持 --json 供脚本消费）
node cli/agy-ue-studio.mjs status
npm run status

# 严格健康体检（CI / 发布前必跑）
node cli/agy-ue-studio.mjs doctor --strict
npm run doctor

# 宽松体检（仅拦截 error，不因 warning 退出 1）
node cli/agy-ue-studio.mjs doctor --strict=false --json
```

**预期输出（节选）**：

```text
AGY UE Studio v1.1.0
Components:
  - agents: 52
  - skills: 172
  - workflows: 87
  - rules: 13
  - mcpChannels: 8
  - animlocoToolsets: 16
  - animlocoToolsetClasses: 18
  - animlocoTools: 151
  - animlocoUniquePerModule: 149
  - animlocoUniqueGlobal: 148
  - vibeueContentSkills: 39
  - builtinMcpTools: 20

AGY UE Studio Doctor — PASS
  [OK] plugin.json {"version":"1.1.0"}
  [OK] rules/AGENTS.md {"bytes":7011,"limit":24000}
  [OK] agents {"count":52}
  [OK] skills {"count":172}
  [OK] hooks.json {"handlers":7}
  [OK] mcp_config.json {"servers":["agy-ue-studio"]}
  [OK] config-schema {}
  [OK] catalogs {"count":8,"expected":8}
  [OK] legacy-removed {"lingering":[]}
  [OK] runtime-no-claude-refs {"strictHits":0,"scriptWarnings":0}
```

**失败恢复与安全门禁**：

- `plugin.json` / `package.json` 版本不一致 → 对齐两者 `version` 字段。
- `rules/AGENTS.md` 超过 `24000` 字节 → 将细节迁回 `studio/rules/*.md`，保持常驻规则精简。
- `catalogs` 缺项或 JSON 损坏 → 运行 `npm run catalogs` 重建全部 8 份目录。
- `runtime-no-claude-refs` 报错 → 检查 `cli/`、`mcp/`、`hooks/`、`rules/` 是否误引入旧目录引用。

### Step 2：项目配置解析与校验

**前置条件**：位于包含 `project.yaml`（及可选 `project.local.yaml`）的 UE 项目目录，或通过 `--project <dir>` / `AGY_PROJECT_DIR` 指定项目根目录。全仓库共 **69 个 Skill** 在工作流中直接调用 `node cli/agy-ue-studio.mjs config ...` 获取统一配置。

**核心机制（[`studio/config-schema.json`](../studio/config-schema.json) + `hooks/lib/project-config.mjs`）**：

- **分层优先级**：`project.local.yaml`（仅允许 `locallyOverridable` 中列出的 15 项键） > `project.yaml` > `rigorPresets` 展开（`minimal`/`standard`/`full`） > schema 默认值（`modes.automation=collaborative`、`modes.rigor=minimal`、`performance.enforce=warn`、`features.session_state=on`、`features.read_guard=on`、`features.read_guard_kb=40`）。
- **锁定的 `notLocal` 键（25 项）**：如 `modes.rigor`、`modes.workflow`、`project.stage`、`engine.*`、`platform.*`、`specialists` 等，若误写入 `project.local.yaml` 会被 `config validate` 与写文件 Hook 拦截提示。
- **Rigor 预设展开**：
  - `minimal` → `workflow=minimal`, `docs.density=terse`, `qa.level=minimal`, `story_granularity=coarse`, `review_mode=solo`, `team.size=individual`
  - `standard` → `workflow=standard`, `docs.density=balanced`, `qa.level=standard`, `story_granularity=balanced`, `review_mode=lean`, `team.size=individual`
  - `full` → `workflow=full`, `docs.density=thorough`, `qa.level=full`, `story_granularity=fine`, `review_mode=full`, `team.size=studio`

**精确示例**：

```bash
# 解析关键模式键（输出 key=value 行）
node cli/agy-ue-studio.mjs config resolve --keys rigor,workflow,review_mode,automation

# 带来源追踪与系统级覆盖（--system 可指定 workflow_overrides.system_overrides.<slug>）
node cli/agy-ue-studio.mjs config resolve --keys rigor,workflow,review_mode --system combat --verbose
node cli/agy-ue-studio.mjs config resolve --project /path/to/MyUEProject --json

# 读取单个配置项（支持 --default 回退）
node cli/agy-ue-studio.mjs config get platform.cert_tier --default steam
node cli/agy-ue-studio.mjs config get modes.review_mode --json

# 校验 YAML 缩进（禁 TAB）、重复键、枚举合法性与 project.local.yaml 越权键
node cli/agy-ue-studio.mjs config validate
node cli/agy-ue-studio.mjs config validate --project /path/to/MyUEProject --json

# 解析 Unreal 代码根目录（Source/<Module>/）
node cli/agy-ue-studio.mjs config code-root
node cli/agy-ue-studio.mjs config code-root --json
```

**预期输出**：

```text
rigor=minimal
review_mode=solo
automation=collaborative
workflow=minimal

AGY UE Studio Config Validation — PASS (/path/to/project)
```

**失败恢复与安全门禁**：

- `PreToolUse:write` 守卫（`config-yaml-tab-guard`、`config-duplicate-key-guard`、`config-enum-guard`、`config-not-local-guard`）会在写入 `project.yaml`/`project.local.yaml` 前自动弹出确认或提示；若 `config validate` 退出 `1`，按输出的 `[ERROR]` 行号修复 TAB、重复键或将 `notLocal` 键移回 `project.yaml`。
- 注意：在 `project.yaml` 或 `project.local.yaml` 中显式设置 `modes.review_mode` 会覆盖 `modes.rigor` 预设展开（守卫会发出提示）。

### Step 3：能力发现与工作流路由

**前置条件**：`studio/catalog/*.json` 存在且有效（可先运行 `doctor --strict`）。

**覆盖全部 12 个工作流阶段（共 87 条路由，另加 85 个 UE 知识 Skill 路由）**：
`Onboarding & Navigation`(9) → `Game Design`(9) → `Art & Assets`(3) → `UX & Interface`(2) → `Architecture`(8) → `Stories & Sprints`(13) → `Code Quality`(5) → `QA & Testing`(11) → `Release & Live`(7) → `Prototyping`(2) → `Team Orchestration`(9) → `Engine & Framework Tooling`(9)。

**精确示例**：

```bash
# 列出全部 8 类可查询 target
node cli/agy-ue-studio.mjs list agents [--filter anim] [--json]
node cli/agy-ue-studio.mjs list skills [--filter gas] [--json]
node cli/agy-ue-studio.mjs list workflows [--filter design] [--json]
node cli/agy-ue-studio.mjs list rules [--json]
node cli/agy-ue-studio.mjs list hooks [--json]
node cli/agy-ue-studio.mjs list mcp-channels [--json]
node cli/agy-ue-studio.mjs list animloco-tools [--filter clean_room] [--class AnimLocoCleanRoomTools] [--tool audit] [--json]
node cli/agy-ue-studio.mjs list vibeue-skills [--filter blueprint] [--json]

# 全层关键词联合检索（agents / skills / workflows / rules / mcpChannels / animlocoTools / vibeueSkills）
node cli/agy-ue-studio.mjs search motion-matching
node cli/agy-ue-studio.mjs search clean_room

# 路由工作流命令或 /ue-* 知识 Skill（带或不带前导斜杠均可）
node cli/agy-ue-studio.mjs route /start
node cli/agy-ue-studio.mjs route /create-architecture
node cli/agy-ue-studio.mjs route /dev-story
node cli/agy-ue-studio.mjs route /anim-architect
node cli/agy-ue-studio.mjs route /ue-gameplay-abilities
node cli/agy-ue-studio.mjs route /smoke-check
node cli/agy-ue-studio.mjs route /release-checklist
```

**预期输出（`route /anim-architect`）**：

```json
{
  "type": "workflow",
  "command": "anim-architect",
  "group": "Architecture",
  "tier": "studio",
  "owner": "anim-blueprint-architect",
  "agents": [
    "als-blueprint-architect",
    "als-gasp-blueprint-architect",
    "anim-blueprint-architect",
    "gasp-blueprint-architect",
    "ue-animation-specialist",
    "ue-blueprint-specialist"
  ],
  "mcpChannels": ["animloco"]
}
```

**失败恢复**：未知 `list` target 会退出 `2` 并打印帮助；`route` 未命中时返回 `{"found": false, "suggestion": "Try studio_search..."}`（退出 `0`），请改用 `search <keyword>` 定位。

### Step 4：UE MCP 通道初始化、配置与巡检

**前置条件**：仓库默认**不携带**任何本地 `.mcp.json`、`ue-mcp.yml` 或 `.uproject` 插件启用项。运行前先准备好目标 `.uproject`（可通过 `/setup-engine` 创建），安装 `bash` 与 Node.js `>= 20`；`anim-dump` 额外需要 `git` 与 `uv`。

**内置 MCP 与 UE 通道衔接关系**：

- `node cli/agy-ue-studio.mjs mcp serve`：启动零依赖 Stdio 内置 MCP 服务器（`mcp/agy-ue-studio-mcp.mjs`，支持 NDJSON 与 Content-Length 帧）。
- `studio_inspect_ue_plugin_catalog`：返回 4 个内置可选 UE 插件（`AnimLoco`、`BlueprintDumpTool`、`VibeUE`、`ALSAgentBridge`）及安装命令。
- `studio_generate_ue_mcp_config`：按 `channel`（`epic`/`ue-mcp`/`animloco`/`all`）与可选 `port`（`animloco` 强制校验 `8011..8029`，默认 `8017`，严禁 `8000`）生成 AGY `mcp_config.json` 片段。
- `studio_proxy_unreal_mcp`：向运行中的 UE Streamable-HTTP MCP 端点转发 JSON-RPC 请求（默认 `http://127.0.0.1:8000/mcp` 或 `UNREAL_MCP_URL`）。

**精确示例**：

```bash
# 1. 启动内置 stdio MCP 服务器（通常由 mcp_config.json 自动拉起）
node cli/agy-ue-studio.mjs mcp serve
# 等价 npm 脚本：npm run mcp

# 2. 只读巡检当前机器的 UE MCP 配置状态
node cli/agy-ue-studio.mjs mcp setup status
node cli/agy-ue-studio.mjs mcp setup status --project /path/to/MyGame.uproject

# 3. 预演按引擎版本自动安装推荐通道集（UE 5.8+: epic->vibeue->blueprint-dump->animloco; UE 5.4-5.7: ue-mcp->blueprint-dump）
node cli/agy-ue-studio.mjs mcp setup install --dry-run --project /path/to/MyGame.uproject
# 等价脚本：bash tools/mcp/install-studio-mcp.sh --dry-run --project /path/to/MyGame.uproject

# 4. 源码编译引擎（EngineAssociation 为 GUID）需显式指定 --ue 5.N 或 --channels
bash tools/mcp/setup-mcp.sh install --ue 5.8 --with-anim-dump --dry-run --project /path/to/MyGame.uproject

# 5. 单通道启用（先 --dry-run，经用户确认后再加 --yes 或交互确认）
bash tools/mcp/setup-mcp.sh epic --port 8000 --project /path/to/MyGame.uproject --dry-run
bash tools/mcp/setup-mcp.sh vibeue --project /path/to/MyGame.uproject --dry-run
bash tools/mcp/setup-mcp.sh blueprint-dump --project /path/to/MyGame.uproject --dry-run
bash tools/mcp/setup-mcp.sh animloco --project /path/to/MyGame.uproject --port 8017 --junction --dry-run
bash tools/mcp/setup-mcp.sh ue-mcp --project /path/to/MyGame.uproject --dry-run
bash tools/mcp/setup-mcp.sh anim-dump --project /path/to/MyGame.uproject --host-dir .studio-mcp/unreal-mcp --dry-run

# 6. 移除/禁用指定通道（不会擅自删除磁盘上的插件文件夹）
bash tools/mcp/setup-mcp.sh remove animloco --project /path/to/MyGame.uproject --dry-run
bash tools/mcp/setup-mcp.sh remove epic --project /path/to/MyGame.uproject --dry-run
```

> **关于 `ue-mcp@1.4.11` 外部参数的诚实说明**：[`tools/mcp/setup-mcp.sh`](../tools/mcp/setup-mcp.sh) 第 415–416 行在调用外部 CLI `npx ue-mcp@1.4.11 init` 时保留了 `--clients=claude-code` 参数字面量，这是因为上游 `ue-mcp@1.4.11` 包的 `init-core.js` 中 `CLIENT_IDS` 枚举尚未提供 `agy` 或通用 ID。该参数仅作用于第三方 `ue-mcp` 初始化命令本身，不代表本插件使用任何旧版配置目录或运行时；本插件原生配置路径与钩子均已全面迁至 AGY。

**预期输出与安全门禁**：

- `setup-mcp.sh` 在写入任何文件前逐项询问（无 TTY 且未传 `--yes` 时自动跳过并列明 `SKIPPED:`，退出 `1`）。只有用户在对话中明确批准 `--dry-run` 计划后，Agent 才可传入 `--yes`。
- 结尾统一打印 `Result: DONE.` / `PARTLY DONE` / `NOT DONE` / `DRY RUN` 及 `Changed:` 文件清单。
- 若 `.mcp.json` 语法损坏，脚本会在规划前直接中止；请先修复或移走损坏文件再重试。
- **重要**：同一时间只能由一个 Agent 对运行中的 Unreal Editor 执行写入类 MCP 操作（单写者规则，见 `rules/AGENTS.md` §3）。
- 若运行了 `vibeue`，切勿执行 `VibeUE.GenerateAgentConfig`（防止污染宿主指令文件或 `AGENTS.md`）。

### Step 5：AnimLoco / Snapshot v4 构建、Clean Hub 与验证流水线

**前置条件**：

- UE 5.8+ 工程已通过 `setup-mcp.sh animloco` 部署并启用 `AnimLoco` 插件（含 `AnimBuildRuntime` / `AnimBuildEditor`）。
- Windows 环境下建议使用 `<ENGINE>/Engine/Binaries/ThirdParty/Python3/Win64/python.exe` 或 `py -X utf8`；跨平台也可直接经由 `node cli/agy-ue-studio.mjs animloco ...` 调用（POSIX 调 `python3`，Windows 调 `python`）。

**Option B 隔离端口策略（CLI + MCP + Hooks 三重强制校验）**：

| 规则 | 允许范围 / 默认值 | 严禁行为 | 拦截层 |
| --- | --- | --- | --- |
| 现代 AnimLoco 多端口 | `8011..8029`，默认 `8017` | 严禁 `8000`（Epic MCP 保留端口）、越界端口（如 `8010`/`8030`）、非整数 | `cli/agy-ue-studio.mjs`、`mcp/agy-ue-studio-mcp.mjs`、`hooks/lib/guards.mjs`、`animloco_cli.py` |
| 端口参数规范 | 最多出现 **1 次** 精确 `--port <PORT>` 或 `--port=<PORT>` | 严禁重复 `--port`，严禁缩写/非规范写法 `--p`、`--po`、`--por`、`-port` | `cli/agy-ue-studio.mjs`、`hooks/lib/guards.mjs`、`studio_animloco_cli` |
| `run_editor.py --url` | 最多 1 次精确 `--url http://127.0.0.1:<8011..8029>/mcp` | 严禁 `--u`/`--ur`/`-url`、重复 `--url`、端口 `8000` 或越界 | `hooks/lib/guards.mjs` |
| 环境变量覆盖 | `ANIMLOCO_MCP_PORT` / `ANIM_BUILD_MCP_PORT` 在 `8011..8029` | 严禁重复赋值、`8000` 或越界 | `hooks/lib/guards.mjs` |
| 旧版 Project-03 命令 | `status`/`launch`/`build`/`golden`（`manifest`）：仅 `8013` 或 `8023`（默认 `8013`） | 其余端口被 `validate_port` 拒绝 | `tools/anim-build/animloco_cli.py` |
| 插件 C++ 编译参数 | 必须同时含 `-Module=AnimBuildRuntime`、`-Module=AnimBuildEditor`、`-WaitMutex`、`-NoHotReloadFromIDE` | 缺任一参数触发全引擎重链或竞态风险 | `hooks/lib/guards.mjs`（`animloco-build-flags`） |
| 安全停止编辑器 | 仅允许匹配唯一 `-ModelContextProtocolPort=<8011..8029>` 命令行停机 | 严禁宽泛 `taskkill` / `Stop-Process` / `pkill` / `killall` 杀 `UnrealEditor` | `hooks/lib/guards.mjs`（`animloco-safe-stop`）与 `editor stop` |
| 写入资产域限制 | 生成资产严格位于 `/Game/_AnimBuild/`（`import-raw` 为 `/Game/RawInputs/`） | 宿主骨架、动画序列、网格与道具仅作只读输入 | `animloco_cli.py` + `run_editor.py --may-write` |

**端到端 Snapshot v4 / Clean-Hub 标准流程示例（先 `--dry-run` 预演计划，确认后再实跑）**：

```bash
# 0. 部署 AnimLoco 插件并按模块加锁编译、启动隔离端口编辑器
node cli/agy-ue-studio.mjs animloco deploy-plugin --project <UPROJECT> --junction --dry-run
node cli/agy-ue-studio.mjs animloco build-plugin --project <UPROJECT> --port 8017 --dry-run
node cli/agy-ue-studio.mjs animloco editor start --project <UPROJECT> --port 8017 --dry-run
node cli/agy-ue-studio.mjs animloco editor status --port 8017

# 1. 导出纯净原始 FBX 暂存输入（0 BP / 0 ABP / 0 PoseSearch / 0 Chooser / 0 BlendSpace）
node cli/agy-ue-studio.mjs animloco export-raw --source uefn --port 8011 --skip-existing --dry-run
node cli/agy-ue-studio.mjs animloco export-raw --source als --port 8012 --dry-run
node cli/agy-ue-studio.mjs animloco export-raw --source gaspals-overlays --port 8013 --dry-run
node cli/agy-ue-studio.mjs animloco export-raw --source gaspals-ragdoll --port 8013 --dry-run

# 2. 初始化 Clean Hub 与导入原始输入至 /Game/RawInputs/
node cli/agy-ue-studio.mjs animloco bootstrap-clean-hub --destination <CLEAN_HUB_DIR> --with-dog-and-fish --port 8017 --dry-run
node cli/agy-ue-studio.mjs animloco import-raw --project <CLEAN_HUB_UPROJECT> --port 8017 --dry-run

# 3. 资产扫描、配方蒸馏与单目标重构/能力扩展（支持 --force 与 --params JSON）
node cli/agy-ue-studio.mjs animloco intake --project <UPROJECT> --anim-roots /Game/RawInputs --out <OUT_DIR> --port 8017 --dry-run
node cli/agy-ue-studio.mjs animloco distill --arch gasp --project <UPROJECT> --out-recipe <RECIPE.json> --port 8017 --dry-run
node cli/agy-ue-studio.mjs animloco reconstruct --arch gasp --project <UPROJECT> --recipe tools/anim-build/recipes/gasp-universal.recipe.json --pairing <PAIRING.json> --target-root /Game/_AnimBuild/Human_GASP --force --port 8017 --dry-run
node cli/agy-ue-studio.mjs animloco extend --arch als --project <UPROJECT> --target-root /Game/_AnimBuild/Human_ALS --spec tools/anim-build/recipes/extensions/als-slide.ext.json --force --port 8017 --dry-run

# 4. 一键 Clean-Hub 构建（全矩阵 或 聚焦 Snapshot v4 人类三架构 --force 重建）
node cli/agy-ue-studio.mjs animloco build-clean-hub --project <CLEAN_HUB_UPROJECT> --target all --arch all --force --port 8017 --dry-run
node cli/agy-ue-studio.mjs animloco build-clean-hub --project <CLEAN_HUB_UPROJECT> --target human --arch all --force --port 8017 --dry-run

# 5. 运行验证、Gate 2/3/4 审计与最终 P0-1..P0-31 报告（full 或 snapshot-v4）
node cli/agy-ue-studio.mjs animloco verify --run --mode snapshot-v4 --only Human_GASP,Human_ALS,Human_ALS-GASP --project <CLEAN_HUB_UPROJECT> --port 8017 --dry-run
node cli/agy-ue-studio.mjs animloco audit-clean-hub --project <CLEAN_HUB_UPROJECT> --require-cold-boot --port 8017 --dry-run
node cli/agy-ue-studio.mjs animloco report-final --mode snapshot-v4 --project <CLEAN_HUB_UPROJECT> --doctor-rc 0 --dry-run
node cli/agy-ue-studio.mjs animloco verify --run --mode full-gate --project <CLEAN_HUB_UPROJECT> --port 8017 --dry-run

# 6. 离线校验已保存报告 + 冷启动日志审计
node cli/agy-ue-studio.mjs animloco verify --report <REPORT.json> --log <EDITOR.log> --port 8017

# 7. 安全停止指定端口编辑器（仅匹配 -ModelContextProtocolPort=8017）
node cli/agy-ue-studio.mjs animloco editor stop --port 8017
```

**Snapshot v4 默认聚焦范围（`--mode snapshot-v4`）**：

- 默认角色键：`Human_GASP`、`Human_ALS`、`Human_ALS-GASP`（可通过 `--only` / `--only-keys` 覆盖）。
- 默认场景集：`S02_TurnInPlace_90_180`、`S03_Locomotion_Gait_Pivots`、`S03d_Mouse_Sway_Small_And_Large`、`S08_Traversal_And_Mantle`、`S09b_Overlay_Weapon_Switching`、`S10_SlideCancel_Jump`、`S10b_Slide_30deg_And_Normal`、`S11_Overlay_Weapons`、`S12_Ragdoll_And_GetUp`（可通过 `--only-scenarios` 覆盖）。
- 关键方法论详见 [`tools/anim-build/README.md`](../tools/anim-build/README.md)（含 `P0-28..P0-31`、`BlendStack` `disconnect_pin` 规则、`PoseSearch` 偏置与 `ALS` 滑铲退出平滑插值参数）。

**失败恢复**：

- 收到 `Rejected abbreviated/non-canonical port flag` 或 `Rejected invalid AnimLoco port`（退出 `2`）→ 改用唯一精确 `--port <8011..8029>`（例如 `--port 8017`）。
- 收到 `compile lock exists` → 等待另一 UBT 完成，或确认无运行进程后通过 `safe_ubt_build.py --break-stale` 清理。
- `reconstruct` / `extend` 报 `--target-root must reside under /Game/_AnimBuild/` → 将输出根目录移至 `/Game/_AnimBuild/<Name>`。
- `verify` 不传 `--run` 且缺少 `--report` → 补齐 `--report <path>` 或改为 `--run`。

### Step 6：离线蓝图读取（blueprint-read）

**前置条件**：仓库遵循零 `node_modules` 打包策略，[`tools/blueprint-reader/`](../tools/blueprint-reader/) 默认不包含依赖目录；首次使用前请先安装其声明的 3 个运行时依赖（`entities@6.0.1`、`htmlparser2@10.0.0`、`ueblueprint@3.0.0`）：

```bash
npm --prefix tools/blueprint-reader ci
```

**命令与选项（来自 [`tools/blueprint-reader/scripts/read-blueprint.mjs`](../tools/blueprint-reader/scripts/read-blueprint.mjs)）**：

- 输入来源：本地文件、BlueprintUE URL、`-`（标准输入 stdin，上限 32 MiB）或 `--session <path>`（不可与输入文件同用）。
- `--format brief|analysis|summary|flow|json|mermaid|raw`（默认 `brief`）
- `--brief`、`--budget <bytes>`（`2000`–`64000`，默认 `8000`）
- `--save-session <path>`、`--session <path>`
- `--graph <ID|name|path>`（如 `s1:g2`）、`--node <name|GUID>`、`--entry <name|GUID>`
- `--limit <count>`（`1`–`20000`，默认 `80`）、`--include-raw`、`--output <path>`（独占创建，防覆盖）
- `--strict`（检测到缺失链接、不对称连线、同向连线、孤立引脚等警告时退出码 `2`）

**精确示例**：

```bash
node cli/agy-ue-studio.mjs blueprint-read --help
node cli/agy-ue-studio.mjs blueprint-read ./exported_bp.txt --format brief --budget 8000
node cli/agy-ue-studio.mjs blueprint-read ./exported_bp.txt --format mermaid --graph s1:g1 --output ./bp_graph.mmd
node cli/agy-ue-studio.mjs blueprint-read ./exported_bp.txt --entry EventBeginPlay --format flow --strict
cat ./clipboard.txt | node cli/agy-ue-studio.mjs blueprint-read - --format json --include-raw
```

**失败恢复**：若出现 `ERR_MODULE_NOT_FOUND: Cannot find package 'htmlparser2'`，请执行 `npm --prefix tools/blueprint-reader ci`；若 `--output` 目标已存在，脚本会拒绝覆盖，请更换新文件名或先删旧文件；解析超过 30 秒超时时请按单个 graph 拆分输入。

### Step 7：Catalog 重建、测试、打包、热更新、回滚与发布

**前置条件**：修改了 `agents/`、`skills/`、`rules/`、`studio/rules/`、`studio/docs/` 或 `tools/unreal-plugins/AnimLoco/` 后，应按以下顺序执行；涉及 `git push main`、创建 tag 或发布 Release 必须事先获得用户明确授权。

**精确示例**：

```bash
# 1. 重建全部 8 份 studio/catalog/*.json（支持 --out-dir <dir> 预览而不覆写）
npm run catalogs

# 2. 严格体检 + 全部自动化测试（具体用例数见 CHANGELOG.md 与实际运行输出）
npm run doctor
npm test                  # 依次执行 test:cli && test:hooks && test:mcp
npm run test:cli
npm run test:hooks
npm run test:mcp

# 3. 打包构建 dist/（tar.gz / zip / manifest.json / SHA256SUMS.txt / update-feed.json）
node cli/agy-ue-studio.mjs package --dry-run
npm run package           # 或 node cli/agy-ue-studio.mjs package --out dist --channel stable

# 4. 客户端热更新检查、预演、升级、锁版本与回滚（SHA-256 校验 + 自动备份 + 失败回滚）
node cli/agy-ue-studio.mjs update --check
node cli/agy-ue-studio.mjs update --check --channel canary
node cli/agy-ue-studio.mjs update --dry-run
node cli/agy-ue-studio.mjs update --channel stable
node cli/agy-ue-studio.mjs update --ref v1.0.0
node cli/agy-ue-studio.mjs update --rollback
# 支持附加 --target <dir> 与 --feed-url <url> 与 --json

# 5. 全自动发布流水线预览（仅限 Dry-run 演示；严禁未经授权直接执行 push main / 打 tag / 发 Release）
npm run ship -- --bump patch --dry-run
bash scripts/ship.sh --bump patch --dry-run
# Windows PowerShell: .\scripts\ship.ps1 --bump patch --dry-run
```

**预期产物（`npm run package` 输出至 `dist/`）**：

- `agy-ue-studio-v1.1.0.tar.gz`、`agy-ue-studio-v1.1.0.zip`（打包脚本 [`scripts/package.mjs`](../scripts/package.mjs) 不排除 `cli/` 目录或 `README.md`，因此本手册 `cli/README.md` 会自动打入归档包）
- `manifest.json`（逐文件 SHA-256 清单与字节数）
- `SHA256SUMS.txt`（归档与 manifest 摘要）
- `update-feed.json`（含实时计数与下载 URL 的热更新元数据）

**安全门禁与失败恢复**：

- **`ship` 高风险提示**：不带 `--dry-run` 时，[`scripts/auto-push-package.mjs`](../scripts/auto-push-package.mjs) 会执行 `git add -A`、`git commit`、创建 `vX.Y.Z` tag 并推送至 `origin`。本地验收或特性分支开发期间**严禁擅自直接 push `main`、打正式 tag 或发 Release**；仅在需要预览时传 `--dry-run`（或配合 `--no-tag --no-push`）。
- **热更新自动回滚**：`hot-update.mjs` 先在临时目录校验 SHA-256 并运行 `doctor --strict`，通过后备份当前安装并保留 `project.local.yaml` 与 `.mcp.json`；切换后再次运行 `doctor --strict`，失败时自动恢复备份。手动回滚运行 `node cli/agy-ue-studio.mjs update --rollback`。
- 注意：`dist/` 与 `.agents/teamwork/` 均为构建/协作目录，**切勿提交进 Git**。

---

## 3. 逐命令/子命令完整触发矩阵

### 3.1 `cli/agy-ue-studio.mjs` 全部命令与子命令

| 命令 / 子命令（含别名） | 关键选项 | 内部调用目标 | 触发/读取的 Skills & Agents | 关联 MCP / Hooks / Rules |
| --- | --- | --- | --- | --- |
| `version` / `--version` / `-v` | — | 读取 `plugin.json` | `agy-studio-cli` / `tools-programmer` | — |
| `help` / `--help` / `-h`（默认） | — | `printHelp()` | `agy-studio-cli` / `tools-programmer` | — |
| `status` | `--json` | `handleToolCall('studio_info')` | `agy-studio-cli` / `tools-programmer` | MCP: `studio_info`；读取全部 8 份 catalog |
| `doctor` | `--strict`、`--strict=false`、`--strict=0\|1`、`--json` | `runDoctorCheck()`（10 项体检） | `agy-studio-cli`、`studio-doctor` / `tools-programmer` | MCP: `studio_doctor`；校验 `rules/AGENTS.md`（≤24000 B）与 `hooks.json` |
| `list agents` | `--filter <q>`、`--json` | `handleToolCall('studio_list_agents')` | 检索全部 52 个 Agents（见附录 B） | MCP: `studio_list_agents` |
| `list skills` | `--filter <q>`、`--json` | `handleToolCall('studio_list_skills', {limit: 500})` | 检索全部 172 个 Skills（见附录 A） | MCP: `studio_list_skills` |
| `list workflows` | `--filter <q>`、`--json` | 读取 `studio/catalog/workflows.json` | 检索全部 87 条 Workflows（见附录 C） | 关联全部 8 个 MCP 通道映射 |
| `list rules` | `--json` | `handleToolCall('studio_list_rules')` | — | MCP: `studio_list_rules`；读取 `rules/AGENTS.md` + 13 条领域规则（附录 G） |
| `list hooks` | `--json` | `handleToolCall('studio_list_hooks')` | — | MCP: `studio_list_hooks`；读取 `hooks.json` 7 条注册（附录 G） |
| `list mcp-channels` | `--json` | `handleToolCall('studio_list_mcp_channels')` | 关联全部 8 个通道覆盖的 Skills / Agents（见附录 E） | MCP: `studio_list_mcp_channels` |
| `list animloco-tools` | `--filter <mod>`、`--class <cls>`、`--tool <name>`、`--json` | `handleToolCall('studio_animloco_catalog')` | 关联 `anim-architect`、`gasp-architect`、`ue5-mcp` 等 / `anim-blueprint-architect`、`ue-animation-specialist`、`ue-blueprint-specialist` | MCP: `studio_animloco_catalog`；16 模块 / 18 类 / 151 装饰器（附录 F） |
| `list vibeue-skills` | `--filter <q>`、`--json` | 读取 `studio/catalog/vibeue-skills.json` | 关联 `ue5-mcp`、`setup-mcp` / `tools-programmer`、`unreal-specialist` | 通道 `vibeue`；39 个 VibeUE Content Skills（附录 H） |
| `search <query>` | `--json`（默认 JSON 输出） | `handleToolCall('studio_search', {limit: 20})` | 跨全部 172 Skills / 52 Agents / 87 Workflows 联合检索 | MCP: `studio_search`；同时检索 Rules、MCP 通道、AnimLoco 工具、VibeUE Skills |
| `route <command-or-skill>` | `--json`（默认 JSON 输出） | `handleToolCall('studio_route_workflow')` | 按 `workflows.json` → `ue-skill-map.json` → `skills.json` 精确解析全部 172 Skills 对应 Owner 与协同 Agents | MCP: `studio_route_workflow`；返回关联 `mcpChannels` |
| `config resolve`（默认子命令） | `--keys k1,k2`、`--system <slug>`、`--project <dir>`、`--verbose`、`--json` | `hooks/lib/project-config.mjs::resolveConfig` | 被 **69 个 Skills** 直接调用（工作流启动前解析模式/rigor/review_mode） | 读取 `studio/config-schema.json`、`project.yaml`、`project.local.yaml` |
| `config get <dotted.key>` | `--default <val>`、`--project <dir>`、`--json` | `resolveSetting()` | 供 `/settings`、`/dev-story`、`/gate-check`、`/code-review` 等按需读取单项配置 | 与 `studio_read_project_config` 共享解析器 |
| `config validate` | `--project <dir>`、`--json` | `validateProjectConfig()` | `/settings`、`/adopt`、`/studio-doctor` / `devops-engineer`、`producer`、`tools-programmer` | 规则对齐 `PreToolUse:write` 配置守卫（TAB/重复键/枚举/`notLocal`） |
| `config code-root` | `--project <dir>`、`--json` | `resolveCodeRoot()` | `/dev-story`、`/code-review`、`/create-architecture` / `lead-programmer`、`unreal-specialist` | 与 `evaluateGitCommit` 源码扫描共用代码根解析 |
| `mcp serve`（默认子命令） | — | `node mcp/agy-ue-studio-mcp.mjs` | 间接暴露全部 172 Skills、52 Agents、87 Workflows 读写与路由 | 提供 20 Tools / 6 Resources / 4 Prompts（附录 D） |
| `mcp setup [args...]` | 透传 `tools/mcp/setup-mcp.sh` 全部参数 | `bash tools/mcp/setup-mcp.sh ...` | `/setup-mcp`、`/setup-engine`、`/studio-doctor` / `tools-programmer`、`unreal-specialist` | 详见表 3.3；受 `PreToolUse:run_command` 端口/文件守卫保护 |
| `animloco [args...]` | 先校验唯一精确 `--port <8011..8029>`，再透传 `animloco_cli.py` | `python3/python tools/anim-build/animloco_cli.py ...` | `/agy-studio-cli`、`/anim-architect`、`/gasp-architect`、`/als-architect`、`/als-gasp-architect` 等（详见表 3.2） | MCP: `studio_animloco_cli`；Hook: `animloco-port-isolation`、`animloco-build-flags`、`animloco-safe-stop`；Rule: `rules/AGENTS.md` §3 |
| `blueprint-read [args...]` | 透传 `read-blueprint.mjs` 全部选项（首次需 `npm --prefix tools/blueprint-reader ci`） | `node tools/blueprint-reader/scripts/read-blueprint.mjs ...` | `/blueprint-reader`、`/ue-uasset-forensics`、`/ue5-mcp` / `ue-blueprint-specialist`、`tools-programmer` | 通道 `blueprint-reader`（纯离线，不触碰 `.uasset`） |
| `update` | `--check`、`--channel stable\|canary`、`--ref <tag>`、`--rollback`、`--dry-run`、`--target <dir>`、`--feed-url <url>`、`--json` | `node scripts/hot-update.mjs ...` | `/studio-hot-update` / `tools-programmer` | MCP: `studio_check_update`；切换前后强跑 `doctor --strict` |
| `package` | `--out <dir>`、`--channel stable\|canary`、`--repo <owner/repo>`、`--dry-run` | `node scripts/package.mjs ...` | `/release-checklist`、`/studio-hot-update` / `release-manager`、`tools-programmer` | 自动纳入 `cli/README.md`，生成 SHA-256 清单与 `update-feed.json` |
| `ship` | `--bump patch\|minor\|major`、`--no-tag`、`--no-push`、`--dry-run`、`--message "..."` | `node scripts/auto-push-package.mjs ...` | `/release-checklist`、`/team-release` / `release-manager`、`devops-engineer` | Hook: `git-protected-branch-push`、`git-release-action`（受保护分支推送 / tag / release 需确认） |

### 3.2 `tools/anim-build/animloco_cli.py` 全部子命令

> 由 `animloco_cli.build_parser()` 实时提取（共 **20 个顶级可执行子命令** + `manifest` 别名 + **`editor` 下 3 个二级子命令** = **24 个可执行入口**；含 `editor` 容器共 **25** 个 subparser 条目，下表按 **23** 行展开）。通过 `node cli/agy-ue-studio.mjs animloco ...` 调用时，外层包装器会额外强制拦截缩写/重复/非 `8011..8029` 的 `--port` 参数。

| 子命令（含别名） | 分类 | 端口规则 | 参数要点（提取自 argparse） | 调用脚本 / Recipes | 关联 AnimLoco Toolsets | 关联 Skills | 关联 Agents |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `status` | 旧版 Project-03 | `8013` 或 `8023`（默认 `8013`） | `--port`、`--json` | 直连 HTTP `POST /mcp initialize` 探测 | `project_toolset` | `anim-architect`、`ue5-mcp` | `anim-blueprint-architect`、`ue-animation-specialist` |
| `launch` | 旧版 Project-03 | `8013` 或 `8023`（默认 `8013`） | `--port`、`project`、`--wait`、`--build-cache`、`--map`、`--lock`、`--dry-run` | `tools/als-reconstruction/scripts/pipeline/launch_editor.py`（检查 `Saved/ALSR/compile.lock`） | —（启动编辑器） | `als-reconstruct`、`ue5-mcp` | `als-reconstruction-engineer`、`ue-animation-specialist` |
| `build` | 旧版 Project-03 | `8013` 或 `8023`（默认 `8013`） | `--port`、`project`、`--target`、`--ubt`、`--lock`、`--host-lock`、`--stale-after`(默认:21600)、`--wait-seconds`(默认:2700)、`--poll-seconds`(默认:5)、`--break-stale`、`--dry-run`、`--json` | `tools/anim-build/safe_ubt_build.py`（带编译锁） | —（UBT 编译） | `ue-build`、`ue-module-build-system` | `lead-programmer`、`unreal-specialist` |
| `deploy-plugin` | 现代多端口 AnimLoco | 不绑端口（文件部署） | `--project`(必填)、`--copy`(默认:True)、`--junction`(互斥，设为 `copy=False`)、`--plugins`(默认:['AnimLoco'])、`--dry-run` | `tools/anim-build/sync_animloco_plugin.py`（默认 `--copy`；可选 `--junction`） | 部署全部 16 个 toolsets | `setup-mcp`、`agy-studio-cli`、`anim-architect` | `tools-programmer`、`anim-blueprint-architect` |
| `editor start` | 现代多端口 AnimLoco | `8011..8029`（默认 `8017`，严禁 `8000`） | `--project`(必填)、`--engine`、`--port`(默认:8017)、`--extra-arg`(默认:[])、`--wait`、`--dry-run` | `tools/anim-build/editor_port_Guard.py`（`-ModelContextProtocolPort=<PORT>`） | 加载全部 16 个 toolsets | `agy-studio-cli`、`anim-architect`、`gasp-architect` | `anim-blueprint-architect`、`ue-animation-specialist` |
| `editor stop` | 现代多端口 AnimLoco | `8011..8029`（默认 `8017`，严禁 `8000`） | `--project`、`--port`(默认:8017) | `editor_port_Guard.py::stop_editor`（精确匹配端口命令行，禁止宽泛杀进程） | —（安全停机） | `agy-studio-cli`、`anim-architect` | `anim-blueprint-architect`、`ue-animation-specialist` |
| `editor status` | 现代多端口 AnimLoco | `8011..8029`（默认 `8017`，严禁 `8000`） | `--project`、`--port`(默认:8017) | `editor_port_Guard.py::find_editor_processes` | `project_toolset` | `agy-studio-cli`、`anim-architect` | `anim-blueprint-architect`、`ue-animation-specialist` |
| `build-plugin` | 现代多端口 AnimLoco | `8011..8029`（默认 `8017`，严禁 `8000`） | `--project`(必填)、`--engine`、`--port`(默认:8017)、`--dry-run` | `safe_ubt_build.py`（强制 `-Module=AnimBuildRuntime -Module=AnimBuildEditor`） | 编译插件 C++ 运行时/编辑器模块 | `ue-build`、`ue-toolset-authoring`、`agy-studio-cli` | `anim-blueprint-architect`、`ue-animation-specialist`、`unreal-specialist` |
| `intake` | 现代多端口 AnimLoco | `8011..8029`（默认 `8017`，严禁 `8000`） | `--project`、`--port`(默认:8017)、`--skeleton`(默认:AUTO)、`--anim-roots`(默认:/Game/RawAnims)、`--out`(必填)、`--offline`、`--dry-run` | `tools/anim-build/intake/intake.py` + `animloco.core.{profile_rig,classify_anims}` | `skeleton_assets_toolset`、`project_toolset` | `anim-architect`、`ue-anim-morphology-generalization`、`ue-animation-system` | `anim-blueprint-architect`、`ue-animation-specialist` |
| `distill` | 现代多端口 AnimLoco | `8011..8029`（默认 `8017`，严禁 `8000`） | `--arch`(可选值:gasp\|als\|als-gasp, 默认:gasp)、`--project`(必填)、`--port`(默认:8017)、`--out-recipe`、`--script`、`--params`(默认:{})、`--dry-run` | `recipes/schema.py`（输出 `animloco.recipe/1`）+ 可选 `run_editor.py`（`--may-write /Game/_AnimBuild/`） | `chooser_posesearch_toolset`、`animgraph_toolset`、`als_statemachine_toolset`、`gasp_core_toolset` | `anim-architect`、`gasp-architect`、`als-architect`、`als-gasp-architect` | `anim-blueprint-architect`、`gasp-blueprint-architect`、`als-blueprint-architect`、`als-gasp-blueprint-architect` |
| `reconstruct` | 现代多端口 AnimLoco | `8011..8029`（默认 `8017`，严禁 `8000`） | `--arch`(必填, 可选值:gasp\|als\|als-gasp)、`--project`(必填)、`--port`(默认:8017)、`--recipe`(必填)、`--pairing`(必填)、`--target-root`(必填)、`--script`、`--params`(默认:{})、`--force`、`--dry-run` | `recipes/schema.py` + `recipes/{gasp,als,als-gasp}-universal.recipe.json` + 可选 `run_editor.py`（强制 `--target-root /Game/_AnimBuild/...`，支持 `--force`/`--params`） | `gasp_core_toolset`、`chooser_posesearch_toolset`、`animgraph_toolset`、`als_statemachine_toolset`、`linked_layer_toolset`、`hybrid_overlay_toolset`、`layering_toolset`、`movement_toolset`、`mover_gas_toolset` | `gasp-architect`、`als-architect`、`als-gasp-architect`、`ue-gasp-rebuild`、`ue-als-blueprint-architecture`、`ue-als-gasp-hybrid-architecture`、`ue-gasp-motion-matching-data`、`ue-gasp-animgraph-warping`、`ue-gasp-mover-pipeline`、`ue-gasp-overlay-layering` | `gasp-blueprint-architect`、`als-blueprint-architect`、`als-gasp-blueprint-architect`、`ue-animation-specialist`、`ue-blueprint-specialist` |
| `extend` | 现代多端口 AnimLoco | `8011..8029`（默认 `8017`，严禁 `8000`） | `--arch`(必填, 可选值:gasp\|als\|als-gasp)、`--project`(必填)、`--port`(默认:8017)、`--target-root`(必填)、`--spec`(必填)、`--anim-roots`、`--script`、`--params`(默认:{})、`--force`、`--dry-run` | `recipes/extensions/{als-slide,gasp-traversal-and-slide,als-gasp-combat-overlay}.ext.json` + 可选 `run_editor.py`（强制 `/Game/_AnimBuild/`，支持 `--force`/`--params`） | `traversal_toolset`、`actions_toolset`、`combat_combo_toolset`、`hybrid_overlay_toolset`、`als_statemachine_toolset` | `ue-anim-capability-extension`、`ue-als-blueprint-architecture`、`ue-als-gasp-hybrid-architecture`、`ue-gasp-overlay-layering`、`als-architect`、`gasp-architect` | `als-blueprint-architect`、`gasp-blueprint-architect`、`als-gasp-blueprint-architect`、`ue-animation-specialist` |
| `export-raw` | Clean-Hub / Snapshot v4 | `8011..8029`（默认 `8017`，严禁 `8000`） | `--source`(必填, 可选值:als\|uefn\|gaspals-overlays\|gaspals-ragdoll)、`--port`(默认:8017)、`--skip-existing`、`--params`(默认:{})、`--dry-run` | `build/clean_hub/export_raw_{als,uefn,gaspals_overlays,gaspals_ragdoll}.py` via `run_editor.py` | `clean_room_toolset`、`skeleton_assets_toolset`、`project_toolset` | `agy-studio-cli`、`ue-gasp-asset-migration`、`ue5-mcp` | `anim-blueprint-architect`、`ue-animation-specialist`、`ue-blueprint-specialist` |
| `import-raw` | Clean-Hub / Snapshot v4 | `8011..8029`（默认 `8017`，严禁 `8000`） | `--project`(必填)、`--port`(默认:8017)、`--staging-root`、`--slide-fbx-dir`、`--synth-dir`、`--external-dog-dir`、`--external-fish-dir`、`--params`(默认:{})、`--dry-run` | `build/clean_hub/import_all_raw_inputs.py`（`--may-write /Game/RawInputs/`） | `clean_room_toolset`、`skeleton_assets_toolset` | `agy-studio-cli`、`ue-gasp-asset-migration`、`ue5-mcp` | `anim-blueprint-architect`、`ue-animation-specialist`、`ue-blueprint-specialist` |
| `build-clean-hub` | Clean-Hub / Snapshot v4 | `8011..8029`（默认 `8017`，严禁 `8000`） | `--project`、`--port`(默认:8017)、`--target`(可选值:all\|human\|dog\|fish\|hub\|widget, 默认:all)、`--arch`(可选值:all\|gasp\|als\|als-slide\|als-gasp, 默认:all)、`--force`、`--params`(默认:{})、`--dry-run` | `build/clean_hub/{build_human_matrix,build_creature_matrix,build_clean_hub_map,build_hub_widget}.py` + `recipes/{gasp,als,als-gasp}-universal.recipe.json`（支持 `--target`/`--arch`/`--force`/`--params`） | `clean_room_toolset`、`gasp_core_toolset`、`chooser_posesearch_toolset`、`animgraph_toolset`、`als_statemachine_toolset`、`linked_layer_toolset`、`hybrid_overlay_toolset`、`traversal_toolset` | `agy-studio-cli`、`anim-architect`、`gasp-architect`、`als-architect`、`als-gasp-architect`、`ue-gasp-rebuild`、`ue-anim-morphology-generalization`、`ue-anim-capability-extension` | `anim-blueprint-architect`、`gasp-blueprint-architect`、`als-blueprint-architect`、`als-gasp-blueprint-architect`、`ue-animation-specialist`、`ue-blueprint-specialist` |
| `bootstrap-clean-hub` | Clean-Hub / Snapshot v4 | `8011..8029`（默认 `8017`，严禁 `8000`） | `--destination`(必填)、`--port`(默认:8017)、`--source`、`--with-dog-and-fish`、`--external-dog-dir`、`--external-fish-dir`、`--dry-run` | `animloco.core.{creature_synth,profile_rig,classify_anims}`（生成 `SyntheticManifests/{dog,fish}-*.json`） | `clean_room_toolset`、`skeleton_assets_toolset` | `ue-anim-morphology-generalization`、`anim-architect`、`agy-studio-cli` | `anim-blueprint-architect`、`ue-animation-specialist` |
| `scaffold-sandbox` | 现代多端口 AnimLoco | 不绑端口（文件复制） | `--source`(必填)、`--destination`(必填)、`--dry-run` | 复制 `.uproject` 与 `Config/` 创建纯蓝图沙盒壳项目 | —（项目脚手架） | `agy-studio-cli`、`setup-engine` | `tools-programmer`、`anim-blueprint-architect` |
| `inject-combo` | 现代多端口 AnimLoco | `8011..8029`（默认 `8017`，严禁 `8000`） | `--project`(必填)、`--script`(必填)、`--params`(默认:{})、`--port`(默认:8017)、`--dry-run` | `run_editor.py` 执行指定 `--script`（`--may-write /Game/_AnimBuild/`） | `combat_combo_toolset`、`actions_toolset` | `ue-anim-capability-extension`、`anim-architect` | `anim-blueprint-architect`、`ue-animation-specialist` |
| `synthesize` | 现代多端口 AnimLoco | `8011..8029`（默认 `8017`，严禁 `8000`） | `input`、`--output`、`--port`(默认:8017)、`--dry-run` | `tools/anim-build/traversal_synthesizer.py`（离线合成攀爬/穿越几何） | `traversal_toolset` | `ue-procedural-terrain-animation`、`ue-gasp-rebuild` | `anim-blueprint-architect`、`ue-animation-specialist` |
| `verify` | Clean-Hub / Snapshot v4 | `8011..8029`（默认 `8017`，严禁 `8000`） | `--mode`(可选值:ab-parity\|clean-matrix\|snapshot-v4\|full-gate, 默认:full-gate)、`--run`、`--project`、`--report`、`--log`、`--out-dir`、`--round-a-dir`、`--round-a`、`--round-b`、`--char`、`--only`、`--only-keys`、`--only-scenarios`、`--multiview-mode`(默认:keyframe)、`--require-cold-boot`、`--doctor-rc`、`--doctor-summary`、`--params`(默认:{})、`--dry-run`、`--port`(默认:8017) | `--run` 调用 `clean_room_matrix_pie_gate.py` / `ab_parity_all_frame.py` / `audit_final_clean_hub.py` / `generate_final_report.py`；静态模式读取 `--report` 与可选 `--log`（`gate_audit.audit_cold_boot_log`） | `verify_toolset`、`clean_room_toolset` | `agy-studio-cli`、`anim-architect`、`gasp-architect`、`als-architect`、`als-gasp-architect`、`ue-testing-debugging`、`ue-animation-transition-math` | `anim-blueprint-architect`、`ue-animation-specialist`、`qa-lead` |
| `audit-clean-hub` | Clean-Hub / Snapshot v4 | `8011..8029`（默认 `8017`，严禁 `8000`） | `--project`(必填)、`--port`(默认:8017)、`--out-path`、`--cold-boot-log`、`--require-cold-boot`、`--dry-run` | `build/clean_hub/audit_final_clean_hub.py`（Gate 2/3/4 审计，输出 `final_audit_gates23.json`） | `verify_toolset`、`clean_room_toolset` | `agy-studio-cli`、`anim-architect`、`ue-testing-debugging` | `anim-blueprint-architect`、`ue-animation-specialist`、`qa-lead` |
| `report-final` | Clean-Hub / Snapshot v4 | 不绑端口（离线组装） | `--project`(必填)、`--mode`(可选值:full\|snapshot-v4, 默认:full)、`--doctor-rc`、`--doctor-summary`、`--allow-no-ab-parity`、`--dry-run` | `build/clean_hub/generate_final_report.py`（汇总 P0-1..P0-31 JSON + Markdown 报告，`full` 或 `snapshot-v4`） | —（报告汇总） | `agy-studio-cli`、`anim-architect`、`test-evidence-review` | `anim-blueprint-architect`、`qa-lead` |
| `golden`（别名 `manifest`） | 旧版 Project-03 | `8013` 或 `8023`（默认 `8013`） | `--port`、`--output/-o`、`--check` | `tools/anim-build/extract_v4_golden.py`（别名 `manifest`） | `verify_toolset` | `als-reconstruct`、`ue-animation-transition-math` | `als-reconstruction-engineer`、`ue-animation-specialist` |

### 3.3 `tools/mcp/setup-mcp.sh` 全部子命令与选项

| 子命令（含别名） | 作用 | 触发/写入的本地资产 | 关联通道 | 关联 Skills | 关联 Agents |
| --- | --- | --- | --- | --- | --- |
| （无参数） | 打印状态并启动交互式菜单（1–9 / q） | 仅在用户选择对应项并确认后写入 | 全部 | `setup-mcp`、`ue5-mcp` | `tools-programmer` |
| `status` | 只读巡检 `.uproject`、`.mcp.json`、插件、自动启动项、`ue-mcp.yml` 与 Git 变更 | 无（纯只读） | 全部 6 个可安装通道 | `setup-mcp`、`studio-doctor`、`ue5-mcp` | `tools-programmer`、`unreal-specialist` |
| `epic` | 启用 UE 5.8+ 官方 MCP 服务器（`ModelContextProtocol` + `AllToolsets`）与 `unreal-mcp` HTTP 配置 | `.uproject`、`Saved/Config/<Platform>Editor/EditorPerProjectUserSettings.ini`、`.mcp.json`（可选 `--proxy`） | `epic` | `setup-mcp`、`ue5-mcp`、`ue-editor-tools`、`ue-toolset-authoring` 等（见附录 E） | `tools-programmer`、`unreal-specialist`、`ue-blueprint-specialist`、`ue-asset-pipeline-specialist` |
| `ue-mcp`（别名 `uemcp`） | 安装社区 `ue-mcp`（UE 5.4–5.8，默认 pin `1.4.11`；复制禁用 `feedback` 的模板并调 `npx ue-mcp@1.4.11 init`，附上游 `--clients=claude-code` 外部字面量说明） | `ue-mcp.yml`、`Plugins/UE_MCP_Bridge/`、`.uproject`、`.mcp.json` | `ue-mcp` | `setup-engine`、`setup-mcp`、`studio-doctor`、`ue5-mcp` 等（见附录 E） | `tools-programmer`、`unreal-specialist`、`ue-blueprint-specialist`、`technical-artist`、`ue-animation-specialist`、`ue-niagara-specialist`、`ue-asset-pipeline-specialist` |
| `vibeue` | 复制仓库内置 `tools/unreal-plugins/VibeUE` 并启用（需先 `epic`，仅 UE 5.8+） | `Plugins/VibeUE/`、`.uproject` | `vibeue` | `setup-mcp`、`ue5-mcp`（及 39 个 VibeUE Content Skills） | `tools-programmer`、`unreal-specialist` |
| `blueprint-dump`（别名 `bpdump`） | 复制并启用 `BlueprintDumpTool`（UE 5.4–5.8，`DumpAnimBP`/`DumpBP`/`DumpBPFolder`） | `Plugins/BlueprintDumpTool/`、`.uproject` | `blueprint-dump` | `setup-mcp`、`ue5-mcp`、`ue-animation-system` | `ue-animation-specialist`、`ue-blueprint-specialist`、`tools-programmer` |
| `anim-dump` | 克隆固定提交 `chongdashu/unreal-mcp@4e5f00d`、打补丁（`tools/anim-dump/patch-host.mjs`）、启用 `UnrealMCP`（UE 5.4 加 `StructUtils`）并写 `.mcp.json`（需先 `blueprint-dump`、`git`、`uv`） | `.studio-mcp/unreal-mcp`、`Plugins/UnrealMCP/`、`.uproject`、`.mcp.json` | `anim-dump` | `setup-mcp`、`studio-doctor`、`ue5-mcp`、`ue-animation-system`、`ue-gasp-motion-matching-data` | `ue-animation-specialist`、`ue-blueprint-specialist`、`tools-programmer` |
| `animloco` | 通过 `tools/anim-build/sync_animloco_plugin.py` 部署 `AnimLoco`（默认 `--junction`，可选 `--copy`）并写入 `.uproject` | `Plugins/AnimLoco/`、`.uproject` | `animloco` | `agy-studio-cli`、`anim-architect`、`gasp-architect`、`ue5-mcp` 等（见附录 E） | `anim-blueprint-architect`、`ue-animation-specialist`、`ue-blueprint-specialist` |
| `install`（同 `install-studio-mcp.sh`） | 按引擎版本一键编排安装（UE 5.8+: `epic→vibeue→blueprint-dump→animloco`；UE 5.4–5.7: `ue-mcp→blueprint-dump`；可加 `--with-anim-dump` 或 `--channels`） | 依次调用对应子命令并输出汇总表 | 按版本/列表 | 上述全部所选通道关联 Skills | 上述全部所选通道关联 Agents |
| `remove` `<epic\|ue-mcp\|vibeue\|blueprint-dump\|anim-dump\|animloco>` | 移除 `.mcp.json` 条目或禁用 `.uproject` 插件（`epic` 同时关闭 `bAutoStartServer`；`ue-mcp` 检查并提示卸载 feedback 钩子） | 仅改配置，不删除磁盘插件目录或 host clone | 指定通道 | `setup-mcp` | `tools-programmer` |

**`setup-mcp.sh` 通用选项**：`--project <path>`、`--port <n>`（默认 `8000`，供 `epic` 配置端口；对 `animloco` 请传 `8011..8029` 默认 `8017`）、`--proxy`、`--engine <root>`、`--version <x.y.z>`（默认 `1.4.11`）、`--ue <5.N>`、`--channels <list>`、`--with-anim-dump`、`--host-dir <dir>`（默认 `.studio-mcp/unreal-mcp`）、`--copy`、`--junction`（默认）、`--dry-run`、`--yes` / `-y`、`-h` / `--help`。

### 3.4 `package.json` 全部 npm 脚本

| 脚本名 | 实际命令 | 关联 CLI / 脚本 | 关联 Skills / Agents / 说明 |
| --- | --- | --- | --- |
| `npm run doctor` | `node cli/agy-ue-studio.mjs doctor --strict` | `cli/agy-ue-studio.mjs` | `/studio-doctor`、`agy-studio-cli` / `tools-programmer` |
| `npm run status` | `node cli/agy-ue-studio.mjs status` | `cli/agy-ue-studio.mjs` | `agy-studio-cli` / `tools-programmer` |
| `npm run catalogs` | `node scripts/generate-catalogs.mjs` | `scripts/generate-catalogs.mjs` | 重建全部 8 份 `studio/catalog/*.json`（改 Agents/Skills/Rules/AnimLoco 后必跑） |
| `npm run test:cli` | `node --test tests/test-cli.mjs` | `tests/test-cli.mjs` | CLI 与端口/配置/路由契约测试 |
| `npm run test:hooks` | `node --test tests/test-hooks.mjs` | `tests/test-hooks.mjs` | Hooks 原生守卫契约测试 |
| `npm run test:mcp` | `node --test tests/test-mcp.mjs` | `tests/test-mcp.mjs` | 20 个内置 MCP 工具与帧协议契约测试 |
| `npm run test` | `npm run test:cli && npm run test:hooks && npm run test:mcp` | `test:cli`、`test:hooks`、`test:mcp` | 顺序执行全部测试套件（具体测试总数以执行输出和 `CHANGELOG.md` 为准） |
| `npm run mcp` | `node mcp/agy-ue-studio-mcp.mjs` | `mcp/agy-ue-studio-mcp.mjs` | 直接启动内置 stdio MCP 服务器 |
| `npm run package` | `node scripts/package.mjs` | `scripts/package.mjs` | 生成 `dist/` 归档、`manifest.json`、`SHA256SUMS.txt`、`update-feed.json`（含 `cli/README.md`） |
| `npm run update:check` | `node scripts/hot-update.mjs --check` | `scripts/hot-update.mjs` | `/studio-hot-update` / `tools-programmer` |
| `npm run update` | `node scripts/hot-update.mjs` | `scripts/hot-update.mjs` | `/studio-hot-update` / `tools-programmer`（SHA-256 + 自动备份回滚） |
| `npm run ship` | `node scripts/auto-push-package.mjs` | `scripts/auto-push-package.mjs` | 预览请传 `-- --dry-run`；不带 `--dry-run` 将自动提交/打 tag/推送 |

---

## 4. 全量零遗漏映射附录

> 本节全部表格均由仓库 `studio/catalog/*.json`、`mcp/agy-ue-studio-mcp.mjs` 与 `hooks.json` 直接生成并经脚本逐项核验，确保 **零遗漏、零拼错**。

### 附录 A：全部 172 个 Skills 完整清单

#### A.1 工作流 Skills（`workflow`） — 69 个

| # | Skill 名称 | `SKILL.md` | 归属组 / 领域 | Owner Agent | 可调用 CLI 入口 | MCP 通道 | 简要说明 |
| ---: | --- | --- | --- | --- | --- | --- | --- |
| 1 | `adopt` | [`SKILL.md`](../skills/adopt/SKILL.md) | Onboarding & Navigation | `producer` | `route /adopt`、`config resolve` | — | Brownfield audit — do existing artifacts actually work? Numbered migration plan. Unlike /project-stage-detect, checks compliance not existence. |
| 2 | `architecture-decision` | [`SKILL.md`](../skills/architecture-decision/SKILL.md) | Architecture | `technical-director` | `route /architecture-decision`、`config resolve` | — | Create an ADR documenting a technical decision: context, alternatives considered, consequences. |
| 3 | `architecture-review` | [`SKILL.md`](../skills/architecture-review/SKILL.md) | Architecture | `technical-director` | `route /architecture-review`、`config resolve` | — | Traceability matrix mapping GDD requirements to ADRs. Finds gaps, cross-ADR conflicts, engine compatibility. PASS/CONCERNS/NOT ASSESSED/FAIL. |
| 4 | `art-bible` | [`SKILL.md`](../skills/art-bible/SKILL.md) | Art & Assets | `art-director` | `route /art-bible`、`config resolve` | — | Author the Art Bible — visual identity gating asset production. Run before /map-systems. |
| 5 | `asset-audit` | [`SKILL.md`](../skills/asset-audit/SKILL.md) | Art & Assets | `technical-artist` | `route /asset-audit` | — | Audit assets against naming conventions, file size budgets, format standards. Finds orphaned assets, missing references. |
| 6 | `asset-spec` | [`SKILL.md`](../skills/asset-spec/SKILL.md) | Art & Assets | `art-director` | `route /asset-spec`、`config resolve` | — | Per-asset visual specs plus AI generation prompts from GDDs and character profiles. After the art bible. |
| 7 | `balance-check` | [`SKILL.md`](../skills/balance-check/SKILL.md) | Game Design | `game-designer` | `route /balance-check`、`config resolve` | — | Find balance outliers, broken progressions, degenerate strategies, economy imbalances in formulas and data. 'Check game balance'. |
| 8 | `brainstorm` | [`SKILL.md`](../skills/brainstorm/SKILL.md) | Game Design | `creative-director` | `route /brainstorm`、`config resolve` | — | Guides the user through finding and choosing a game concept. Use when the user wants game ideas, a new concept, a game jam idea, or to explore other directions, including dropping the current idea and starting over. |
| 9 | `bug-report` | [`SKILL.md`](../skills/bug-report/SKILL.md) | QA & Testing | `qa-lead` | `route /bug-report`、`config resolve` | — | Structured bug report from a description, or analyze code for potential bugs. Reproduction steps, severity. |
| 10 | `bug-triage` | [`SKILL.md`](../skills/bug-triage/SKILL.md) | QA & Testing | `qa-lead` | `route /bug-triage`、`config resolve` | — | Re-evaluate open bugs — priority vs severity, assign to sprints, surface systemic trends. Run when the count grows. |
| 11 | `changelog` | [`SKILL.md`](../skills/changelog/SKILL.md) | Release & Live | `release-manager` | `route /changelog`、`config resolve` | — | Auto-generate a changelog from git commits and sprint data. Internal and player-facing versions. |
| 12 | `code-review` | [`SKILL.md`](../skills/code-review/SKILL.md) | Code Quality | `lead-programmer` | `route /code-review`、`config resolve` | — | Architectural code review — coding standards, SOLID, testability, performance concerns. |
| 13 | `consistency-check` | [`SKILL.md`](../skills/consistency-check/SKILL.md) | Game Design | `game-designer` | `route /consistency-check`、`config resolve` | — | Scan GDDs against the entity registry for cross-document conflicts. Grep-first approach targets conflicting sections, different stats. |
| 14 | `content-audit` | [`SKILL.md`](../skills/content-audit/SKILL.md) | Stories & Sprints | `producer` | `route /content-audit`、`config resolve` | — | Audit GDD content counts against what's implemented — planned vs built. |
| 15 | `create-architecture` | [`SKILL.md`](../skills/create-architecture/SKILL.md) | Architecture | `technical-director` | `route /create-architecture`、`config resolve` | — | Author the architecture blueprint before code is written. Validates decisions against the pinned engine, flags knowledge gaps. |
| 16 | `create-control-manifest` | [`SKILL.md`](../skills/create-control-manifest/SKILL.md) | Architecture | `technical-director` | `route /create-control-manifest`、`config resolve` | — | Builds a short list of must-do and never-do coding rules per system from accepted ADRs. Use when the user wants programmer rules or a cheat sheet from the ADRs, or needs it regenerated after ADR changes. |
| 17 | `create-epics` | [`SKILL.md`](../skills/create-epics/SKILL.md) | Stories & Sprints | `producer` | `route /create-epics`、`config resolve` | — | Turns the GDDs and architecture into epics, one per architectural module. Use when the user wants to break the game into epics or plan the work before writing stories. Not for splitting one epic into stories. |
| 18 | `create-stories` | [`SKILL.md`](../skills/create-stories/SKILL.md) | Stories & Sprints | `qa-lead` | `route /create-stories`、`config resolve` | — | Breaks one epic into implementable stories with acceptance criteria. Use when the user wants stories for an epic or the next batch of work to build. Not for turning the whole design into epics. |
| 19 | `day-one-patch` | [`SKILL.md`](../skills/day-one-patch/SKILL.md) | Release & Live | `release-manager` | `route /day-one-patch` | — | Day-one launch patch — focused fix for known issues found after gold master. Mini-sprint with QA gate and rollback. |
| 20 | `design-review` | [`SKILL.md`](../skills/design-review/SKILL.md) | Game Design | `game-designer` | `route /design-review`、`config resolve` | — | Reviews one design document for completeness, internal consistency, implementability, and design standards. Before handing to programmers. |
| 21 | `design-system` | [`SKILL.md`](../skills/design-system/SKILL.md) | Game Design | `game-designer` | `route /design-system`、`config resolve` | — | Section-by-section GDD authoring for one system — walks through each required section, cross-references dependencies. |
| 22 | `dev-story` | [`SKILL.md`](../skills/dev-story/SKILL.md) | Stories & Sprints | `lead-programmer` | `route /dev-story`、`config resolve` | — | Implements one story: lead-programmer plan with one approval, the right programmer agent, code plus test, the /ue-build compile-and-test gate. Use when the user says to build, implement or start working on a story. Not for checking readiness beforehand or closing the story after. |
| 23 | `estimate` | [`SKILL.md`](../skills/estimate/SKILL.md) | Stories & Sprints | `producer` | `route /estimate` | — | Estimate task effort from complexity, dependencies, velocity, risk. Structured estimate with confidence levels. |
| 24 | `gate-check` | [`SKILL.md`](../skills/gate-check/SKILL.md) | Stories & Sprints | `producer` | `route /gate-check`、`config resolve` | — | Ready to advance between development phases? PASS/CONCERNS/NOT ASSESSED/FAIL with blockers and required artifacts. 'Can we move to production?' |
| 25 | `help` | [`SKILL.md`](../skills/help/SKILL.md) | Onboarding & Navigation | `producer` | `route /help`、`config resolve` | — | What should I do next? Use when stuck or you don't know what to do. |
| 26 | `hotfix` | [`SKILL.md`](../skills/hotfix/SKILL.md) | Release & Live | `lead-programmer` | `route /hotfix` | — | Emergency fix bypassing normal sprint process — hotfix branch, approvals tracked, backport verified, full audit trail. |
| 27 | `launch-checklist` | [`SKILL.md`](../skills/launch-checklist/SKILL.md) | Release & Live | `release-manager` | `route /launch-checklist`、`config resolve` | — | Launch readiness across every department: code, content, store, marketing, community, infrastructure, legal, go/no-go sign-offs. |
| 28 | `learn-engine-api` | [`SKILL.md`](../skills/learn-engine-api/SKILL.md) | Engine & Framework Tooling | `unreal-specialist` | `route /learn-engine-api` | — | Learn, fix and reconcile engine APIs against the installed engine source: LEARN distills a version-pinned snapshot from headers, FIX corrects code from deprecation/API errors, DOCTOR reconciles engine path and version. Triggers on verify engine API, API changed, deprecation warning. 中文触发：核实引擎 API/读引擎源码/API 变了/弃用警告。 |
| 29 | `localize` | [`SKILL.md`](../skills/localize/SKILL.md) | Release & Live | `localization-lead` | `route /localize`、`config resolve` | — | Localization pipeline — find hardcoded strings, extract string tables, cultural review, VO, RTL, enforce string freeze. |
| 30 | `lyra-bootstrap` | [`SKILL.md`](../skills/lyra-bootstrap/SKILL.md) | Onboarding & Navigation | `lead-programmer` | `route /lyra-bootstrap`、`config resolve` | — | Write the Lyra architecture into a new project: Lyra's framework plugins, Experiences/PawnData/init chain, input, UI layers, then GAS the Lyra way, stage by stage with /ue-build gates. Triggers on new project on Lyra, bootstrap Lyra. 中文触发：新建项目写 Lyra 架构/Lyra 基座代码/搭 Lyra 框架。 |
| 31 | `map-systems` | [`SKILL.md`](../skills/map-systems/SKILL.md) | Game Design | `technical-director` | `route /map-systems`、`config resolve` | — | Decompose a concept into individual systems, map dependencies, prioritize design order, create the systems index. |
| 32 | `milestone-review` | [`SKILL.md`](../skills/milestone-review/SKILL.md) | Stories & Sprints | `producer` | `route /milestone-review`、`config resolve` | — | Milestone progress review — completeness, quality metrics, risk, go/no-go recommendation. At checkpoints or before a deadline. |
| 33 | `onboard` | [`SKILL.md`](../skills/onboard/SKILL.md) | Onboarding & Navigation | `producer` | `route /onboard`、`config resolve` | — | Onboarding doc for a new contributor or agent — project state, conventions, priorities relevant to the specified role. |
| 34 | `patch-notes` | [`SKILL.md`](../skills/patch-notes/SKILL.md) | Release & Live | `release-manager` | `route /patch-notes`、`config resolve` | — | Player-facing patch notes from git history and changelogs. Translates developer language into player communication. |
| 35 | `perf-profile` | [`SKILL.md`](../skills/perf-profile/SKILL.md) | Code Quality | `performance-analyst` | `route /perf-profile`、`config resolve` | — | Performance profiling — find bottlenecks, measure against budgets, produce ranked optimization recommendations. |
| 36 | `playtest-report` | [`SKILL.md`](../skills/playtest-report/SKILL.md) | QA & Testing | `creative-director` | `route /playtest-report`、`config resolve` | — | Structured playtest report template, or turn existing playtest notes into structured feedback. |
| 37 | `project-stage-detect` | [`SKILL.md`](../skills/project-stage-detect/SKILL.md) | Onboarding & Navigation | `producer` | `route /project-stage-detect`、`config resolve` | — | Analyze project state, detect stage, identify gaps, recommend next steps. 'Where are we in development?' |
| 38 | `propagate-design-change` | [`SKILL.md`](../skills/propagate-design-change/SKILL.md) | Game Design | `technical-director` | `route /propagate-design-change`、`config resolve` | — | Finds architecture decisions (ADRs) made stale by a changed GDD and walks through resolving each. Use when the user changed a number or rule in a GDD and asks which ADRs or architecture decisions are now out of date. |
| 39 | `prototype` | [`SKILL.md`](../skills/prototype/SKILL.md) | Prototyping | `prototyper` | `route /prototype`、`config resolve` | — | Concept prototype before GDDs — throwaway HTML, Engine or Paper build, PROCEED/PIVOT/KILL/NOT ASSESSED. After /brainstorm and /setup-engine. |
| 40 | `qa-plan` | [`SKILL.md`](../skills/qa-plan/SKILL.md) | QA & Testing | `qa-lead` | `route /qa-plan`、`config resolve` | — | QA test plan for a sprint — classifies stories by Logic/Integration/Visual/UI, covers automated tests, manual cases, smoke scope. |
| 41 | `quick-design` | [`SKILL.md`](../skills/quick-design/SKILL.md) | Game Design | `game-designer` | `route /quick-design`、`config resolve` | — | Lightweight spec for small changes — tuning adjustments, minor mechanics. Embeds directly into stories; skips full GDD. |
| 42 | `regression-suite` | [`SKILL.md`](../skills/regression-suite/SKILL.md) | QA & Testing | `qa-lead` | `route /regression-suite`、`config resolve` | — | Map test coverage to GDD critical paths, find fixed bugs lacking regression tests, flag drift from new features. |
| 43 | `release-checklist` | [`SKILL.md`](../skills/release-checklist/SKILL.md) | Release & Live | `release-manager` | `route /release-checklist`、`config resolve` | — | Pre-release checklist — build verification, certification requirements, store metadata, launch readiness. |
| 44 | `retrospective` | [`SKILL.md`](../skills/retrospective/SKILL.md) | Stories & Sprints | `producer` | `route /retrospective`、`config resolve` | — | Sprint or milestone retrospective from completed work, velocity, blockers. Actionable insights for the next iteration. |
| 45 | `reverse-document` | [`SKILL.md`](../skills/reverse-document/SKILL.md) | Code Quality | `lead-programmer` | `route /reverse-document`、`config resolve` | — | Generate missing design or architecture docs from existing implementation — works backwards from code and prototypes. |
| 46 | `review-all-gdds` | [`SKILL.md`](../skills/review-all-gdds/SKILL.md) | Game Design | `game-designer` | `route /review-all-gdds`、`config resolve` | — | Holistic cross-GDD review — contradictions between systems, dominant strategies, economic imbalance, cognitive overload, pillar drift. |
| 47 | `scope-check` | [`SKILL.md`](../skills/scope-check/SKILL.md) | Stories & Sprints | `producer` | `route /scope-check` | — | Scope creep check — current scope versus the original plan. Flags additions, quantifies bloat, recommends cuts. 'Any scope creep?' |
| 48 | `security-audit` | [`SKILL.md`](../skills/security-audit/SKILL.md) | Code Quality | `security-engineer` | `route /security-audit`、`config resolve` | — | Security audit — save tampering, cheat vectors, network exploits, data exposure, input validation. Before public or multiplayer release. |
| 49 | `settings` | [`SKILL.md`](../skills/settings/SKILL.md) | Onboarding & Navigation | `devops-engineer` | `route /settings`、`config resolve` | — | View or change project config — effective merged values, or set locally in project.local.yaml. |
| 50 | `setup-engine` | [`SKILL.md`](../skills/setup-engine/SKILL.md) | Onboarding & Navigation | `unreal-specialist` | `route /setup-engine`、`config resolve` | `ue-mcp` | Configure the Unreal Engine version, language balance and specialists. Pins it in AGENTS.md; search_web fills reference docs when the version is beyond LLM training data. |
| 51 | `skill-hunt` | [`SKILL.md`](../skills/skill-hunt/SKILL.md) | Engine & Framework Tooling | `tools-programmer` | `route /skill-hunt` | — | Find, vet and absorb external agent skills from public registries — local-first dedupe, untrusted-content review, engine-version downgrade marking, dead-path sweep. Triggers on find a skill, is there a skill for, skill coverage gap. 中文触发：找 skill/有没有现成的 skill/外部 skill/技能库补齐/skill 覆盖缺口。 |
| 52 | `skill-improve` | [`SKILL.md`](../skills/skill-improve/SKILL.md) | Engine & Framework Tooling | `tools-programmer` | `route /skill-improve`、`config resolve` | — | Improve a skill via a test-fix-retest loop — static checks, targeted fixes, keep or revert on score change. |
| 53 | `skill-test` | [`SKILL.md`](../skills/skill-test/SKILL.md) | Engine & Framework Tooling | `tools-programmer` | `route /skill-test`、`config resolve` | — | Validate skill files for structural compliance and behavioral correctness. Four modes: static linter, spec, category rubric, audit. |
| 54 | `smoke-check` | [`SKILL.md`](../skills/smoke-check/SKILL.md) | QA & Testing | `qa-lead` | `route /smoke-check`、`config resolve` | — | Critical-path smoke gate before QA hand-off — runs the automated suite. A failed check means the build is not QA-ready. |
| 55 | `soak-test` | [`SKILL.md`](../skills/soak-test/SKILL.md) | QA & Testing | `qa-lead` | `route /soak-test`、`config resolve` | — | Soak test protocol for extended play — what to observe and log for slow leaks, fatigue, late-appearing edge cases. |
| 56 | `sprint-plan` | [`SKILL.md`](../skills/sprint-plan/SKILL.md) | Stories & Sprints | `producer` | `route /sprint-plan`、`config resolve` | — | New or updated sprint plan from the current milestone, completed work, and available capacity. |
| 57 | `sprint-status` | [`SKILL.md`](../skills/sprint-status/SKILL.md) | Stories & Sprints | `producer` | `route /sprint-status`、`config resolve` | — | Fast, concise sprint snapshot — burndown and emerging risks for situational awareness. 'How is the sprint going?' |
| 58 | `start` | [`SKILL.md`](../skills/start/SKILL.md) | Onboarding & Navigation | `producer` | `route /start` | — | Guides a first-time user through onboarding and picks the right workflow. Use when the user is new, just cloned or installed the studio, has no idea or engine yet, asks where to begin, or wants to bring in an existing game. |
| 59 | `story-done` | [`SKILL.md`](../skills/story-done/SKILL.md) | Stories & Sprints | `lead-programmer` | `route /story-done`、`config resolve` | — | Closes a finished story: verifies each acceptance criterion, checks for design or ADR deviations and updates its status. Use when the user says a story is done, finished or ready to close. |
| 60 | `story-readiness` | [`SKILL.md`](../skills/story-readiness/SKILL.md) | Stories & Sprints | `qa-lead` | `route /story-readiness`、`config resolve` | — | Checks whether a story is ready to implement: clear acceptance criteria, no open questions, valid ADR and dependencies. Use when the user asks if a story, or the sprint's stories, are ready to start or build. |
| 61 | `studio-doctor` | [`SKILL.md`](../skills/studio-doctor/SKILL.md) | Engine & Framework Tooling | `tools-programmer` | `route /studio-doctor`、`mcp setup` | `ue-mcp`、`anim-dump`、`blueprint-reader` | Repo-wide health check of the agent layer: skill format, portability, dead paths, engine pin, hooks, index, knowledge routing and command wiring (skill↔agent↔MCP) drift. Triggers on doctor, health check, diagnose, skill not loading, dead path, drift. 中文触发：体检/自检/诊断/全库检查/skill 加载不了/死链/漂移。Single skill → /skill-test. |
| 62 | `tech-debt` | [`SKILL.md`](../skills/tech-debt/SKILL.md) | Code Quality | `lead-programmer` | `route /tech-debt`、`config resolve` | — | Track, categorize and prioritize technical debt across the codebase — scans for debt indicators, maintains a register. |
| 63 | `test-evidence-review` | [`SKILL.md`](../skills/test-evidence-review/SKILL.md) | QA & Testing | `qa-lead` | `route /test-evidence-review`、`config resolve` | — | Quality review of test files and evidence — goes beyond existence, evaluates assertion coverage. ADEQUATE/INCOMPLETE/MISSING/NOT ASSESSED per story. |
| 64 | `test-flakiness` | [`SKILL.md`](../skills/test-flakiness/SKILL.md) | QA & Testing | `qa-lead` | `route /test-flakiness`、`config resolve` | — | Find flaky tests from CI logs — aggregates pass rates, spots intermittent failures, recommends quarantine. After multiple runs. |
| 65 | `test-helpers` | [`SKILL.md`](../skills/test-helpers/SKILL.md) | QA & Testing | `qa-tester` | `route /test-helpers`、`config resolve` | — | Generate Unreal Automation test helper libraries — assertion utilities, factory functions, test-world setup in the test module. Reduces boilerplate. |
| 66 | `test-setup` | [`SKILL.md`](../skills/test-setup/SKILL.md) | QA & Testing | `qa-tester` | `route /test-setup`、`config resolve` | — | Scaffold the Unreal test framework and CI — Automation Spec test module, tests/ index, GitHub Actions workflow. Once, before the first sprint. |
| 67 | `ux-design` | [`SKILL.md`](../skills/ux-design/SKILL.md) | UX & Interface | `ux-designer` | `route /ux-design`、`config resolve` | — | Section-by-section UX spec authoring for a screen, flow or HUD. Reads the player journey to provide context; also project-wide accessibility. |
| 68 | `ux-review` | [`SKILL.md`](../skills/ux-review/SKILL.md) | UX & Interface | `ux-designer` | `route /ux-review`、`config resolve` | — | Validate a UX spec, HUD design or pattern library — accessibility, GDD alignment, readiness. APPROVED / NOT ASSESSED / NEEDS REVISION / MAJOR REVISION NEEDED. |
| 69 | `vertical-slice` | [`SKILL.md`](../skills/vertical-slice/SKILL.md) | Prototyping | `prototyper` | `route /vertical-slice`、`config resolve` | — | Pre-production validation — end-to-end build to confirm the full loop is achievable before committing to Production. After GDDs, architecture, UX specs. |

#### A.2 团队编排 Skills（`team`） — 9 个

| # | Skill 名称 | `SKILL.md` | 归属组 / 领域 | Owner Agent | 可调用 CLI 入口 | MCP 通道 | 简要说明 |
| ---: | --- | --- | --- | --- | --- | --- | --- |
| 1 | `team-audio` | [`SKILL.md`](../skills/team-audio/SKILL.md) | Team Orchestration | `audio-director` | `route /team-audio`、`config resolve` | — | Orchestrate the audio team — audio-director, sound-designer, technical-artist, gameplay-programmer — direction through implementation. |
| 2 | `team-combat` | [`SKILL.md`](../skills/team-combat/SKILL.md) | Team Orchestration | `game-designer` | `route /team-combat`、`config resolve` | — | Orchestrate the combat team — game-designer, gameplay-programmer, ai-programmer, technical-artist, sound-designer, qa-tester — design through implement and validate. |
| 3 | `team-level` | [`SKILL.md`](../skills/team-level/SKILL.md) | Team Orchestration | `level-designer` | `route /team-level`、`config resolve` | — | Orchestrate the level team — level-designer, narrative-director, world-builder, art-director, systems-designer, qa-tester — for complete area creation. |
| 4 | `team-live-ops` | [`SKILL.md`](../skills/team-live-ops/SKILL.md) | Team Orchestration | `live-ops-designer` | `route /team-live-ops`、`config resolve` | — | Orchestrate the live-ops team — live-ops-designer, economy-designer, analytics-engineer, community-manager, writer — for a season or live event. |
| 5 | `team-narrative` | [`SKILL.md`](../skills/team-narrative/SKILL.md) | Team Orchestration | `narrative-director` | `route /team-narrative`、`config resolve` | — | Orchestrate the narrative team — narrative-director, writer, world-builder, level-designer — for story, world lore, narrative-driven levels. |
| 6 | `team-polish` | [`SKILL.md`](../skills/team-polish/SKILL.md) | Team Orchestration | `performance-analyst` | `route /team-polish`、`config resolve` | — | Orchestrate the polish team — performance-analyst, technical-artist, sound-designer, qa-tester — to optimize and harden a feature or area. |
| 7 | `team-qa` | [`SKILL.md`](../skills/team-qa/SKILL.md) | Team Orchestration | `qa-lead` | `route /team-qa`、`config resolve` | — | Orchestrate the QA team through a full testing cycle — qa-lead strategy and test plan, qa-tester case writing, execution, sign-off. |
| 8 | `team-release` | [`SKILL.md`](../skills/team-release/SKILL.md) | Team Orchestration | `release-manager` | `route /team-release`、`config resolve` | — | Orchestrate the release team — release-manager, qa-lead, devops-engineer, producer — to execute a release from candidate to deployment. |
| 9 | `team-ui` | [`SKILL.md`](../skills/team-ui/SKILL.md) | Team Orchestration | `ux-designer` | `route /team-ui`、`config resolve` | — | Orchestrate the UI team through the UX pipeline — authoring, visual design, implementation, review, polish. Uses /ux-design, /ux-review, studio templates. |

#### A.3 架构专项 Skills（`architecture`） — 5 个

| # | Skill 名称 | `SKILL.md` | 归属组 / 领域 | Owner Agent | 可调用 CLI 入口 | MCP 通道 | 简要说明 |
| ---: | --- | --- | --- | --- | --- | --- | --- |
| 1 | `als-architect` | [`SKILL.md`](../skills/als-architect/SKILL.md) | Architecture | `als-blueprint-architect` | `route /als-architect`、`animloco` | — | Build native ALS locomotion state machines, curves, BlendSpaces, overlays, IK, camera, and action extensions. Triggers on ALS, Slide, foot lock, TurnInPlace, or ALS/滑铲/脚锁 requests. |
| 2 | `als-gasp-architect` | [`SKILL.md`](../skills/als-gasp-architect/SKILL.md) | Architecture | `als-gasp-blueprint-architect` | `route /als-gasp-architect`、`animloco` | — | Build the native ALS-GASP hybrid with a GASP Motion Matching base, linked overlay layers, weapon aim poses, and strict leg isolation. Triggers on ALS-GASP, hybrid overlay, linked layer, or ALS-GASP/混合层 requests. |
| 3 | `als-reconstruct` | [`SKILL.md`](../skills/als-reconstruct/SKILL.md) | Engine & Framework Tooling | `als-reconstruction-engineer` | `route /als-reconstruct` | `als-agent-bridge` | Rebuild ALS-Refactored 4.18 (b754d6f) in a clean UE 5.8.3 project from declared inputs through the ALSAgentBridge MCP toolsets, then verify it against the reference. Triggers on reconstruct ALS, rebuild ALS from spec, ALS reconstruction pipeline, ALSAgentBridge. 中文触发：重建 ALS/复刻 ALS 架构/ALS 重构流水线。 |
| 4 | `anim-architect` | [`SKILL.md`](../skills/anim-architect/SKILL.md) | Architecture | `anim-blueprint-architect` | `route /anim-architect`、`animloco` | `animloco` | Coordinate cross-architecture AnimLoco work, physical isolation, and the full compile/dependency/PIE matrix. Triggers on AnimLoco, architecture routing, or animation acceptance. 中文触发：动画总控、三架构、蒸馏验收、AnimLoco。 |
| 5 | `gasp-architect` | [`SKILL.md`](../skills/gasp-architect/SKILL.md) | Architecture | `gasp-blueprint-architect` | `route /gasp-architect`、`animloco` | `animloco` | Build native GASP Motion Matching, PoseSearch, warping, traversal, and verification workflows. Triggers on GASP, Motion Matching, PoseSearch, traversal, or 运动匹配/GASP/攀爬 requests. |

#### A.4 MCP 接入与操作 Skills（`mcp`） — 2 个

| # | Skill 名称 | `SKILL.md` | 归属组 / 领域 | Owner Agent | 可调用 CLI 入口 | MCP 通道 | 简要说明 |
| ---: | --- | --- | --- | --- | --- | --- | --- |
| 1 | `setup-mcp` | [`SKILL.md`](../skills/setup-mcp/SKILL.md) | Onboarding & Navigation | `tools-programmer` | `route /setup-mcp`、`mcp setup` | `epic`、`ue-mcp`、`vibeue`、`blueprint-dump`、`anim-dump` | Install or check the studio's Unreal MCP channels from inside AGY: picks the set for the pinned engine, shows the plan, installs after one approval. Triggers on set up MCP, install MCP, connect AGY to the editor, MCP status. 中文触发：安装 MCP/配置 MCP/连接编辑器/MCP 状态/一键装 MCP。 |
| 2 | `ue5-mcp` | [`SKILL.md`](../skills/ue5-mcp/SKILL.md) | Driving UE through MCP — Epic's call_tool dispatch and setup, the optional ue-mcp server (§0b, setup, workflow, Blueprint), gotchas, silent-fail edges, crash patterns, scene and Blueprint edits | `tools-programmer` | `route /ue5-mcp`、`mcp setup` | `epic`、`ue-mcp`、`vibeue`、`blueprint-dump`、`anim-dump`、`blueprint-reader`、`animloco` | Field manual for driving UE5 through MCP: Epic's call_tool dispatch, the ue-mcp server (setup, workflow, Blueprint), silent failures, crash patterns, scene edits. Triggers when Unreal MCP tools are present, on list_toolsets/call_tool, ue-mcp, .mcp.json. 中文触发：MCP 操作编辑器/MCP 报错/MCP 连不上/ue-mcp/编辑器自动化/摆放 Actor/改蓝图逻辑。 |

#### A.5 AGY 原生运维 Skills（`agy-ops`） — 3 个

| # | Skill 名称 | `SKILL.md` | 归属组 / 领域 | Owner Agent | 可调用 CLI 入口 | MCP 通道 | 简要说明 |
| ---: | --- | --- | --- | --- | --- | --- | --- |
| 1 | `agy-studio-cli` | [`SKILL.md`](../skills/agy-studio-cli/SKILL.md) | Engine & Framework Tooling | `tools-programmer` | `cli/agy-ue-studio.mjs` 全命令 | `animloco` | Operate the unified AGY UE Studio CLI (status, doctor, list, search, route, mcp setup/serve, animloco, blueprint-read, package, ship). Use when inspecting the plugin, querying studio catalogs, or delegating to UE tooling. |
| 2 | `blueprint-reader` | [`SKILL.md`](../skills/blueprint-reader/SKILL.md) | Engine & Framework Tooling | `ue-blueprint-specialist` | `blueprint-read` | `blueprint-reader` | Read Unreal Engine BlueprintUE links and Blueprint clipboard text offline as connected graphs using the bundled @ibrews/blueprint-reader CLI. Triggers on read blueprint text, parse BlueprintUE, 离线蓝图解析. |
| 3 | `studio-hot-update` | [`SKILL.md`](../skills/studio-hot-update/SKILL.md) | Engine & Framework Tooling | `tools-programmer` | `update` | — | Check, apply, verify, or roll back AGY UE Studio hot-updates from GitHub Releases (stable) or the rolling update-feed branch (canary). Triggers on hot update, upgrade plugin, rollback plugin, 热更新, 升级插件, 回滚插件. |

#### A.6 UE5 领域知识 Skills（`ue-knowledge`） — 84 个

| # | Skill 名称 | `SKILL.md` | 归属组 / 领域 | Owner Agent | 可调用 CLI 入口 | MCP 通道 | 简要说明 |
| ---: | --- | --- | --- | --- | --- | --- | --- |
| 1 | `ue-action-system` | [`SKILL.md`](../skills/ue-action-system/SKILL.md) | Lightweight GAS-like action/buff system — actions, effects, attributes, tag gating | `gameplay-programmer` | `route /ue-action-system` | — | Lightweight non-GAS action/buff system in UE C++ (ActionRoguelike model). Triggers on ActionComponent, Action, buff, debuff, DoT, ActionEffect, GrantsTags/BlockedTags. 中文触发：轻量技能系统/增益/减益/持续伤害。Reference only (⊘): project abilities are Lyra + GAS (ue-gameplay-abilities). |
| 2 | `ue-actor-component-architecture` | [`SKILL.md`](../skills/ue-actor-component-architecture/SKILL.md) | Actor / Component lifecycle, composition, interfaces, spawning | `unreal-specialist` | `route /ue-actor-component-architecture` | — | Actor/component design and lifecycle in UE. Triggers on Actor, UActorComponent, USceneComponent, BeginPlay, Tick, EndPlay, SpawnActor, CreateDefaultSubobject, attachment, UINTERFACE, composition. 中文触发：Actor 生命周期/组件设计/组合/接口。 |
| 3 | `ue-ai-combat-behavior` | [`SKILL.md`](../skills/ue-ai-combat-behavior/SKILL.md) | Combat AI wired to an ability/action system — custom BT tasks/services/decorators, EQS contexts | `ai-programmer` | `route /ue-ai-combat-behavior` | — | Enemy combat AI wiring Behavior Trees to an ability/action system. Triggers on enemy AI, minion, bot, BTTask/BTService/BTDecorator, EnvQueryContext, AIController perception, chase/attack/flee, MonsterData. 中文触发：敌人 AI/怪物行为/行为树攻击/低血逃跑。Fundamentals → ue-ai-navigation. |
| 4 | `ue-ai-navigation` | [`SKILL.md`](../skills/ue-ai-navigation/SKILL.md) | AI — AIController, Behavior Tree, Blackboard, perception, EQS, State Tree, Smart Objects, NavMesh | `ai-programmer` | `route /ue-ai-navigation` | — | AI fundamentals in UE. Triggers on AIController, behavior tree, blackboard, AI perception, NavMesh, EQS, pathfinding, State Tree, Smart Objects. 中文触发：AI/行为树/黑板/感知/寻路/导航网格/EQS。Combat AI → ue-ai-combat-behavior. |
| 5 | `ue-als-blueprint-architecture` | [`SKILL.md`](../skills/ue-als-blueprint-architecture/SKILL.md) | Native ALS state machines, curve baking, BlendSpaces, overlays, IK, and action extensions | `ue-animation-specialist` | `route /ue-als-blueprint-architecture` | — | Engine-neutral guidance for native ALS Blueprint state machines, curves, BlendSpaces, overlays, IK, and action extensions. Triggers on ALS architecture, Slide, TurnInPlace, or state-machine animation. 中文触发：ALS、滑铲、状态机、脚锁。 |
| 6 | `ue-als-gasp-hybrid-architecture` | [`SKILL.md`](../skills/ue-als-gasp-hybrid-architecture/SKILL.md) | Native ALS-GASP boundary between Motion Matching locomotion and linked overlay layers | `ue-animation-specialist` | `route /ue-als-gasp-hybrid-architecture` | — | Engine-neutral guidance for the ALS-GASP hybrid boundary between Motion Matching locomotion and native linked overlay layers. Triggers on hybrid animation, linked layers, weapon overlays, or leg isolation. 中文触发：ALS-GASP、混合动画、链接层、武器覆盖。 |
| 7 | `ue-anim-capability-extension` | [`SKILL.md`](../skills/ue-anim-capability-extension/SKILL.md) | Native incremental animation capabilities, clip queries, curve/marker authoring, and graph extensions | `ue-animation-specialist` | `route /ue-anim-capability-extension` | — | Extend native animation architecture with new capabilities such as Slide, Roll, traversal, and aim while preserving graph ownership and semantic clip queries. Triggers on animation extensions, Slide injection, curve baking, or capability queries. 中文触发：动作扩展、滑铲注入、曲线烘焙、能力查询。 |
| 8 | `ue-anim-morphology-generalization` | [`SKILL.md`](../skills/ue-anim-morphology-generalization/SKILL.md) | Geometry and motion based morphology and semantic rig slots across biped, multileg, and aquatic rigs | `ue-animation-specialist` | `route /ue-anim-morphology-generalization` | — | Generalize animation tooling across biped, quadruped or multileg, and limbless aquatic morphology from geometry and motion. Triggers on species-agnostic rigs, semantic bones, dog/fish packs, or morphology classification. 中文触发：跨物种、双足、四足、无足鱼、骨骼泛化。 |
| 9 | `ue-animation-system` | [`SKILL.md`](../skills/ue-animation-system/SKILL.md) | Animation — AnimInstance, montages, blend spaces, state machines, notifies, IK, linked layers, IK retargeting; technical-animation workflow (`references/scenario-animation/`) and ue-mcp IK/Control Rig edit sessions (`references/ue-mcp-control-rig.md`) | `ue-animation-specialist` | `route /ue-animation-system` | `ue-mcp`、`blueprint-dump`、`anim-dump`、`animloco` | UE animation runtime. Triggers on AnimInstance, AnimGraph, montage, blend space, anim state machine, anim notify, IK, IK Retargeter, retargeting, Control Rig, linked anim layers, skeletal mesh. 中文触发：动画蓝图/蒙太奇/混合空间/动画状态机/动画通知/IK/动画重定向/Control Rig/换骨架。Transition math → ue-animation-transition-math. |
| 10 | `ue-animation-transition-math` | [`SKILL.md`](../skills/ue-animation-transition-math/SKILL.md) | Transition math — inertialization, dead blending, root motion vs code-driven displacement | `ue-animation-specialist` | `route /ue-animation-transition-math` | `animloco` | Math of animation transitions: inertialization, dead blending, motion matching, root motion vs code-driven displacement. Triggers on FAnimNode_Inertialization, DeadBlending, blend profile, popping, PoseSearch, foot sliding, velocity mismatch. 中文触发：惯性化/过渡跳变/动作匹配/根运动/滑步/速度不一致。 |
| 11 | `ue-anti-cheat-surface` | [`SKILL.md`](../skills/ue-anti-cheat-surface/SKILL.md) | UE attack surface and server-authority design constraints | `security-engineer` | `route /ue-anti-cheat-surface` | — | UE attack surface and server-authority design constraints. Triggers on anti-cheat, tamper, exploit, trust boundary, server authority, pak encryption, SDK dumper, UE4SS, save tampering, Shipping hardening. 中文触发：反作弊/外挂/篡改/存档被改/资产被扒/服务器权威/信任边界。Audit report → /security-audit. |
| 12 | `ue-async-threading` | [`SKILL.md`](../skills/ue-async-threading/SKILL.md) | Async and threading — Tasks, TaskGraph, ParallelFor, futures, locks, game-thread dispatch | `engine-programmer` | `route /ue-async-threading` | — | Async and threading in UE. Triggers on FRunnable, FAsyncTask, TaskGraph, UE::Tasks, ParallelFor, TFuture/TPromise, Async(), FCriticalSection, FRWLock, thread safety, game-thread dispatch. 中文触发：多线程/异步/并行/线程安全/锁/回到游戏线程。 |
| 13 | `ue-audio-system` | [`SKILL.md`](../skills/ue-audio-system/SKILL.md) | Audio — UAudioComponent, SoundCue, MetaSound, attenuation, submix, concurrency | `sound-designer` | `route /ue-audio-system` | — | Audio in UE. Triggers on UAudioComponent, PlaySoundAtLocation, SoundCue, MetaSound, attenuation, submix, concurrency, spatial audio, music system, SFX. 中文触发：音频/音效/音乐/MetaSound/衰减/空间音频。 |
| 14 | `ue-build` | [`SKILL.md`](../skills/ue-build/SKILL.md) | UBT compile + Automation test gate with error triage — the code-story verification loop | `devops-engineer` | `route /ue-build` | — | Compile with UnrealBuildTool and run Automation tests, with an error-triage loop — the build/test gate for code stories. Triggers on build, compile, UBT, compile error, link error, run tests. 中文触发：编译/构建/跑测试/编译报错/链接错误。Engine-API errors → /learn-engine-api fix. |
| 15 | `ue-character-movement` | [`SKILL.md`](../skills/ue-character-movement/SKILL.md) | CharacterMovementComponent — movement modes, custom movement, network prediction | `gameplay-programmer` | `route /ue-character-movement` | — | CharacterMovementComponent (CMC). Triggers on CMC, movement modes, PhysWalking, PhysCustom, custom movement, FSavedMove, network prediction, root motion, floor detection, step-up, LaunchCharacter. 中文触发：角色移动/CMC/自定义移动模式/移动同步/落地检测。Mover → ue-gasp-mover-pipeline. |
| 16 | `ue-common-user-online` | [`SKILL.md`](../skills/ue-common-user-online/SKILL.md) | CommonUser / online — login, privileges, sessions, OSS/OSSv2, EOS, Steam | `ue-replication-specialist` | `route /ue-common-user-online` | — | Lyra architecture (★ layer 1): online login and sessions via CommonUser and Lyra's session stack. Triggers on CommonUserSubsystem, CommonSessionSubsystem, HostSession, JoinSession, QuickPlay, OSS, OSSv2, EOS, Steam, crossplay, dedicated server login. 中文触发：联机/会话/登录/主机/匹配/EOS/Steam。 |
| 17 | `ue-controlflows` | [`SKILL.md`](../skills/ue-controlflows/SKILL.md) | ControlFlows plugin — sequencing multi-step async work without callback nesting | `engine-programmer` | `route /ue-controlflows` | — | Sequence multi-step async work without nested callbacks — the ControlFlows plugin. Triggers on FControlFlow, QueueStep, QueueWait, QueueConcurrentFlows, ContinueFlow, loading/login/init pipelines. 中文触发：异步流程编排/步骤链/回调地狱/加载流程/初始化管线。 |
| 18 | `ue-cpp-foundations` | [`SKILL.md`](../skills/ue-cpp-foundations/SKILL.md) | UE C++ core — reflection macros, containers, delegates, GC, smart pointers, subsystems | `unreal-specialist` | `route /ue-cpp-foundations` | — | UE C++ fundamentals. Triggers on UPROPERTY, UFUNCTION, UCLASS, USTRUCT, UENUM, TArray, TMap, delegates, FString/FName/FText, TObjectPtr, TWeakObjectPtr, garbage collection, UObject lifetime, UE_LOG, subsystems. 中文触发：UE C++/反射宏/容器/委托/垃圾回收/智能指针。 |
| 19 | `ue-cpp-shooter-framework` | [`SKILL.md`](../skills/ue-cpp-shooter-framework/SKILL.md) | C++ third-person shooter — character, weapons, items, enemy BT AI (non-GAS) | `gameplay-programmer` | `route /ue-cpp-shooter-framework` | — | C++ third-person shooter framework without GAS: character, weapons, items, enemy BT AI. Triggers on TPS, ADS, crosshair spread, weapon fire, recoil, weapon swap, ammo/reload. 中文触发：第三人称射击/瞄准/准星扩散/后坐力/换弹。Reference only (⊘): weapons are Lyra equipment + GAS (ue-lyra-inventory-equipment). |
| 20 | `ue-data-assets-tables` | [`SKILL.md`](../skills/ue-data-assets-tables/SKILL.md) | Data Assets, Data Tables, soft references, Asset Manager, async loading | `engine-programmer` | `route /ue-data-assets-tables` | — | Data-driven content in UE. Triggers on DataAsset, PrimaryDataAsset, DataTable, soft/hard references, TSoftObjectPtr, async loading, Asset Manager, StreamableManager. 中文触发：数据资产/数据表/软引用/异步加载/资产管理器/数据驱动。 |
| 21 | `ue-editor-tools` | [`SKILL.md`](../skills/ue-editor-tools/SKILL.md) | Editor extensions — utility widgets, detail customization, editor modes, UToolMenus; scripted import and content organisation; execution channels — Editor Python, headless jobs, Remote Control, UAT — (`references/scenario-expert/`) and bulk import, validators, BuildCookRun (`references/scenario-pipeline-automation/`); toolkit in `tools/scenario-unreal/` | `ue-asset-pipeline-specialist` | `route /ue-editor-tools` | `epic`、`ue-mcp` | Extending and scripting the Unreal Editor. Triggers on editor utility widget, Blutility, detail customization, editor mode, UToolMenus, Editor Python, -run=pythonscript, asset import, batch rename, redirectors, migrate, BuildCookRun. 中文触发：编辑器工具/编辑器扩展/细节面板定制/编辑器 Python/批量处理资产/导入资产/批量改名/重定向器/迁移资产/命令行打包。 |
| 22 | `ue-engine-shader-modification` | [`SKILL.md`](../skills/ue-engine-shader-modification/SKILL.md) | Engine shading source — custom shading models, G-buffer packing, engine forks (ADR first) | `ue-render-pipeline-specialist` | `route /ue-engine-shader-modification` | — | Modify UE's own deferred shading source (engine fork). Triggers on ShadingModels.ush, BRDF.ush, custom shading model, GBuffer CustomData, custom material output pins, toon/NPR in the deferred renderer, Lumen/VSM compatibility. 中文触发：修改引擎源码/自定义着色模型/延迟渲染/引擎魔改。Needs an ADR. |
| 23 | `ue-game-features` | [`SKILL.md`](../skills/ue-game-features/SKILL.md) | Game Feature plugins, GameFeatureActions, modular gameplay components, init states | `unreal-specialist` | `route /ue-game-features` | — | Lyra architecture (★ layer 1): Game Feature plugins and modular gameplay — how every feature ships. Triggers on GameFeatureAction, GameFeatureData, GameFrameworkComponentManager, init state, modular pawn/controller/state components, Lyra-style modular architecture. 中文触发：GameFeature/模块化玩法/插件化功能/初始化状态。 |
| 24 | `ue-gameplay-abilities` | [`SKILL.md`](../skills/ue-gameplay-abilities/SKILL.md) | Gameplay Ability System — abilities, effects, attributes, damage, cues, phases | `ue-gas-specialist` | `route /ue-gameplay-abilities` | — | Lyra + GAS (☆ layer 2): GAS the Lyra way. Triggers on GameplayAbility, ASC, GameplayEffect, AttributeSet, gameplay tags, native tags, GameplayMessageSubsystem, ability input, damage execution, gameplay cues, ability not activating. 中文触发：GAS/技能/属性集/效果/伤害计算/Gameplay Tag/标签/游戏消息。 |
| 25 | `ue-gameplay-cameras` | [`SKILL.md`](../skills/ue-gameplay-cameras/SKILL.md) | Gameplay cameras — camera manager and view targets, spring arm, first person, modifiers, shakes, cine cameras, the Gameplay Camera System (the engine parts a Lyra camera mode is built from; upstream 5.8 text in `references/quodsoler-5.8/`) | `unreal-specialist` | `route /ue-gameplay-cameras` | — | Gameplay cameras in UE. Triggers on APlayerCameraManager, USpringArmComponent, view target blend, CalcCamera, UCameraModifier, camera shake, cine camera, Gameplay Camera System, camera rig, ShowDebug Camera. 中文触发：相机/摄像机/弹簧臂/镜头切换/镜头抖动/第一人称相机/第三人称相机。Lyra camera modes → ue-lyra-experiences. |
| 26 | `ue-gameplay-framework` | [`SKILL.md`](../skills/ue-gameplay-framework/SKILL.md) | GameMode, GameState, PlayerController, PlayerState, Pawn, GameInstance — authority and presence; mechanic playbook — feel numbers, Blueprint vs C++, hard references, injected-input tests (`references/scenario-gameplay/`, read inside Lyra) | `unreal-specialist` | `route /ue-gameplay-framework` | `epic` | UE gameplay framework classes. Triggers on GameMode, GameState, PlayerController, PlayerState, Pawn, Character, GameInstance, match flow, player spawning, game rules, Blueprint vs C++. 中文触发：游戏模式/玩家控制器/玩家状态/对局流程/出生/蓝图还是 C++。New pawns and modes are built on ue-lyra-experiences (Lyra). |
| 27 | `ue-gasp-animgraph-warping` | [`SKILL.md`](../skills/ue-gasp-animgraph-warping/SKILL.md) | GASP AnimGraph topology and warping — stride/orientation warping, BlendStack, symptom table | `ue-animation-specialist` | `route /ue-gasp-animgraph-warping` | `animloco` | GASP AnimGraph topology and warping math. Triggers on OrientationWarping, StrideWarping, OffsetRootBone, Steering, Inertialization, DeadBlending, BlendStack, AnimModifier, foot sliding, animation pop. 中文触发：脚滑/动画跳变/步幅不对/转弯上半身歪/惯性化/动画节点顺序。 |
| 28 | `ue-gasp-asset-migration` | [`SKILL.md`](../skills/ue-gasp-asset-migration/SKILL.md) | Migrating the GASP animation stack by dependency closure, with headless validation | `ue-asset-pipeline-specialist` | `route /ue-gasp-asset-migration` | `epic` | Migrate GASP's animation stack by Asset Registry dependency closure and prove it complete. Triggers on migrate GASP, dependency closure, missing references after migrate, SandboxCharacter_Mover_ABP, headless validation. 中文触发：迁移 GASP/搬资产/依赖闭包/迁移后引用丢失/资产红叉。 |
| 29 | `ue-gasp-cpp-performance` | [`SKILL.md`](../skills/ue-gasp-cpp-performance/SKILL.md) | GASP thread-safe C++ animation update, game-thread cost | `ue-animation-specialist` | `route /ue-gasp-cpp-performance` | — | Move GASP / Motion Matching animation off the game thread; rewrite the Blueprint AnimBP as thread-safe C++. Triggers on AnimGameThreadTime, NativeThreadSafeUpdateAnimation, Property Access, hitching with many GASP characters. 中文触发：动画蓝图性能/线程安全动画更新/GASP 卡顿。 |
| 30 | `ue-gasp-data-contracts` | [`SKILL.md`](../skills/ue-gasp-data-contracts/SKILL.md) | GASP data contracts — the interface + structs that decouple animation from the movement backend | `ue-animation-specialist` | `route /ue-gasp-data-contracts` | `animloco` | GASP-style locomotion data contracts: one 4-function interface plus per-consumer structs, so CMC/Mover backends swap with no downstream change. Triggers on locomotion architecture, CMC to Mover, decouple animation from pawn. 中文触发：角色数据契约/动画和角色解耦/BPI 接口/蓝图到处 Cast。 |
| 31 | `ue-gasp-motion-matching-data` | [`SKILL.md`](../skills/ue-gasp-motion-matching-data/SKILL.md) | Motion Matching data — PoseSearch schemas, database splits, Chooser tables | `ue-animation-specialist` | `route /ue-gasp-motion-matching-data` | `anim-dump`、`animloco` | Motion Matching data layer: PoseSearch schema feature design, database splitting, Chooser two-level decisions. Triggers on PoseSearchSchema, PoseSearchDatabase, Chooser table, PoseSearchColumn, MM picks the wrong animation. 中文触发：运动匹配/Schema 设计/数据库切分/Chooser 表/选动画选错。 |
| 32 | `ue-gasp-mover-pipeline` | [`SKILL.md`](../skills/ue-gasp-mover-pipeline/SKILL.md) | Mover simulation layer — movement modes, transitions, input/sync state, rollback | `gameplay-programmer` | `route /ue-gasp-mover-pipeline` | — | Mover plugin: PreSim/PostSim input loop, MovementMode and Transition contracts, layered moves, modifiers, FMoverDataCollection. Triggers on MoverComponent, custom movement mode, ProduceInput, MoverSyncState, rollback, CMC to Mover. 中文触发：Mover 插件/自定义移动模式/网络预测回滚/滑铲模式/叠加移动。 |
| 33 | `ue-gasp-multiplayer-replication` | [`SKILL.md`](../skills/ue-gasp-multiplayer-replication/SKILL.md) | Game Animation Sample in multiplayer — simulated proxies, traversal and montage replication | `ue-replication-specialist` | `route /ue-gasp-multiplayer-replication` | — | Make GASP / Motion Matching work in multiplayer. Triggers on replicated motion matching, simulated proxy animation wrong, traversal not replicating, rubber-banding, aim offset wrong on clients, montage stuck on proxies. 中文触发：GASP 联机/动画不同步/客户端抖动/翻越不同步。 |
| 34 | `ue-gasp-overlay-layering` | [`SKILL.md`](../skills/ue-gasp-overlay-layering/SKILL.md) | GASP weapon/prop overlay layering over Motion Matching | `ue-animation-specialist` | `route /ue-gasp-overlay-layering` | — | Weapon/prop overlay poses on GASP Motion Matching (ALS overlay port, GASPALS). Triggers on overlay pose/state, upper-body override, rifle/pistol aiming overlays, Linked Anim Layer, layered blend per bone. 中文触发：上半身叠加/持枪姿势/武器叠加层/动画分层。 |
| 35 | `ue-gasp-rebuild` | [`SKILL.md`](../skills/ue-gasp-rebuild/SKILL.md) | GASP build order — six staged, verifiable phases from assets to a playable locomotion character | `ue-animation-specialist` | `route /ue-gasp-rebuild` | `epic`、`animloco` | Build order for GASP-style locomotion (Motion Matching + Mover): six stages, each with a runnable check. Triggers on rebuild GASP, motion matching from scratch, build a Mover character, where do I start. 中文触发：复刻 GASP/从零搭 MotionMatching/locomotion 施工顺序/从哪开始做。 |
| 36 | `ue-gaussian-splatting-renderer` | [`SKILL.md`](../skills/ue-gaussian-splatting-renderer/SKILL.md) | Gaussian splatting and massive point datasets rendered inside UE | `ue-render-plugin-specialist` | `route /ue-gaussian-splatting-renderer` | — | Render 3D/4D Gaussian Splatting or massive point data via a custom scene primitive instead of Niagara. Triggers on 3DGS, 4DGS, splats, point cloud, FPrimitiveSceneProxy, GetDynamicMeshElements, volumetric video. 中文触发：高斯泼溅/点云渲染/自定义图元渲染/绕过 Niagara。 |
| 37 | `ue-gpu-driven-rendering` | [`SKILL.md`](../skills/ue-gpu-driven-rendering/SKILL.md) | GPU-driven rendering — indirect draw, compute culling, bindless (the architecture under Nanite) | `ue-render-plugin-specialist` | `route /ue-gpu-driven-rendering` | — | GPU-driven rendering architecture under Nanite. Triggers on indirect draw, ExecuteIndirect, GPU/compute culling, bindless, meshlet, cluster culling, Nanite internals, draw-call bottleneck, BVH build. 中文触发：GPU 驱动渲染/间接绘制/剔除/无绑定/万物同屏。 |
| 38 | `ue-http-json` | [`SKILL.md`](../skills/ue-http-json/SKILL.md) | HTTP/REST, SSE streaming, uploads and JSON serialization for external services | `network-programmer` | `route /ue-http-json` | — | HTTP/REST and JSON in UE C++. Triggers on FHttpModule, IHttpRequest, SSE/LLM streaming, file upload, OnRequestProgress64, FJsonObjectConverter, TJsonReader/Writer, async Blueprint nodes. 中文触发：HTTP 请求/REST/接口调用/流式返回/文件上传/JSON 解析/异步蓝图节点。 |
| 39 | `ue-input-system` | [`SKILL.md`](../skills/ue-input-system/SKILL.md) | Enhanced Input — actions, mapping contexts, triggers, modifiers, player input setup | `gameplay-programmer` | `route /ue-input-system` | — | Enhanced Input fundamentals. Triggers on InputAction, InputMappingContext, key binding, input triggers (Hold, Tap, Combo), modifiers (DeadZone, Swizzle), ETriggerEvent, gamepad/keyboard, custom triggers. 中文触发：增强输入/输入映射/按键绑定/手柄/输入触发器。Gameplay input goes through ue-lyra-input (Lyra). |
| 40 | `ue-k2node-custom-nodes` | [`SKILL.md`](../skills/ue-k2node-custom-nodes/SKILL.md) | Custom Blueprint nodes in C++ — UK2Node subclasses that expand at compile time | `ue-blueprint-specialist` | `route /ue-k2node-custom-nodes` | `epic` | Blueprint/C++ boundary and custom Blueprint nodes. Triggers on BlueprintCallable, BlueprintPure, BlueprintNativeEvent, meta specifiers, latent action, UBlueprintAsyncActionBase, K2Node, ExpandNode, wildcard pins, multiple exec outputs. 中文触发：蓝图与 C++ 互操作/暴露给蓝图/自定义蓝图节点/K2Node/动态引脚/蓝图异步节点。 |
| 41 | `ue-lyra-experiences` | [`SKILL.md`](../skills/ue-lyra-experiences/SKILL.md) | Lyra experiences, PawnData, InitState, Teams, camera modes, GameplayMessage | `unreal-specialist` | `route /ue-lyra-experiences` | — | Lyra architecture (★ layer 1, every project) for new pawns, game modes and the modular init chain: Experiences, PawnData, InitState. Triggers on LyraExperienceDefinition, ExperienceManagerComponent, PawnExtensionComponent, HeroComponent, GameFeatureAction, pawn doesn't spawn. 中文触发：Lyra 体验/模块化初始化/新建角色/玩法模式/Pawn 不生成。 |
| 42 | `ue-lyra-input` | [`SKILL.md`](../skills/ue-lyra-input/SKILL.md) | Enhanced Input in the Lyra stack — input configs and tags, rebinding, ability input binding | `ue-gas-specialist` | `route /ue-lyra-input` | — | Lyra architecture (★ layer 1, every project) for gameplay input: Enhanced Input through Lyra's input stack, InputTag to ASC. Triggers on LyraInputConfig, LyraInputComponent, InputTag, IMC, key rebinding, aim sensitivity, key press doesn't activate ability. 中文触发：改键/键位重绑定/输入配置/按键不触发技能。 |
| 43 | `ue-lyra-interaction` | [`SKILL.md`](../skills/ue-lyra-interaction/SKILL.md) | Interaction — interactables, prompts, pickups, hold-to-interact through GAS | `ue-gas-specialist` | `route /ue-lyra-interaction` | `epic` | Lyra architecture (★ layer 1, every project) for interactables and pickups. Triggers on IInteractableTarget, InteractionOption, GrantNearbyInteraction, interact prompt, press E to interact, pickups, doors, hold-to-interact. 中文触发：交互/互动/拾取/按 E 交互/交互提示。 |
| 44 | `ue-lyra-inventory-equipment` | [`SKILL.md`](../skills/ue-lyra-inventory-equipment/SKILL.md) | Inventory, equipment, items, weapons, ammo, quick bar | `ue-gas-specialist` | `route /ue-lyra-inventory-equipment` | — | Lyra architecture (★ layer 1, every project) for inventory, equipment, items and weapons. Triggers on item definitions/fragments, InventoryManagerComponent, EquipmentDefinition/Instance, QuickBar, ammo, stat tags, weapon spread, FastArray inventory. 中文触发：背包/装备/物品/武器/弹药/快捷栏。 |
| 45 | `ue-lyra-ui` | [`SKILL.md`](../skills/ue-lyra-ui/SKILL.md) | CommonUI / Lyra UI — layers, activatable widgets, UIExtension, HUD, indicators, settings | `ue-umg-specialist` | `route /ue-lyra-ui` | — | Lyra architecture (★ layer 1, every project) for game UI: CommonUI and Lyra's layered UI. Triggers on CommonActivatableWidget, PrimaryGameLayout, UI layers, UIExtension, HUD layout, indicators, loading screen, gamepad focus, settings screens. 中文触发：界面/菜单/HUD/指示器/设置界面/手柄焦点。 |
| 46 | `ue-mass-entity` | [`SKILL.md`](../skills/ue-mass-entity/SKILL.md) | Mass Entity — fragments, processors, observers, crowds | `engine-programmer` | `route /ue-mass-entity` | — | Mass Entity (ECS) for large-scale simulation. Triggers on MassEntity, MassProcessor, MassFragment, MassTag, MassObserver, MassSpawner, MassCrowd, FMassEntityQuery, ForEachEntityChunk, ISM crowds. 中文触发：Mass/ECS/大规模实体/人群模拟。 |
| 47 | `ue-materials-rendering` | [`SKILL.md`](../skills/ue-materials-rendering/SKILL.md) | Materials, instances, MIDs, post-process materials, render targets, decals; material-asset authoring and Substrate; master-material kits, permutations, texture compression (`references/scenario-materials/`); lighting units, exposure, Lumen practice (`references/scenario-lighting-rendering/`) | `ue-materials-specialist` | `route /ue-materials-rendering` | `epic` | Materials and rendering basics. Triggers on material, material instance, MID, material graph, material compile error, Substrate, Slab, texture compression, post-process, render target, decal, Nanite, Lumen, exposure. 中文触发：材质/材质实例/材质连线/材质编译不过/材质显示不对/Substrate/车漆/彩色玻璃/贴图压缩/曝光/后处理/渲染目标/贴花。 |
| 48 | `ue-mcp-skill-sync` | [`SKILL.md`](../skills/ue-mcp-skill-sync/SKILL.md) | Syncing local skills to and from editor AgentSkill assets over MCP, and authoring Agent Skills (UAsset or Python) | `tools-programmer` | `route /ue-mcp-skill-sync` | `epic` | Sync local skills/ into the UE editor as AgentSkill assets and back, and author Agent Skills (UAsset or Python @agent_skill). Triggers on AgentSkillToolset, CreateSkill, UpdateSkill, push skills into UE, write an Agent Skill. 中文触发：把 skill 推进编辑器/AgentSkill 资产/skill 同步/写编辑器内 skill。 |
| 49 | `ue-megalights` | [`SKILL.md`](../skills/ue-megalights/SKILL.md) | MegaLights — many shadow-casting lights, stochastic sampling, cost model | `ue-render-pipeline-specialist` | `route /ue-megalights` | — | MegaLights many-light rendering (stochastic sampling + denoise). Triggers on MegaLights, r.MegaLights.*, many shadow-casting lights, light complexity, adding lights tanks framerate, MegaLights vs Lumen vs shadow maps. 中文触发：多光源/大量灯光/灯光性能/光源太多掉帧。 |
| 50 | `ue-memory-stack` | [`SKILL.md`](../skills/ue-memory-stack/SKILL.md) | FMemStack / FMemMark — per-thread scratch allocation for hot paths | `engine-programmer` | `route /ue-memory-stack` | — | FMemStack bump allocator for per-frame scratch memory. Triggers on FMemStack, FMemMark, TMemStackAllocator, scratch allocator, per-frame allocation, allocation churn in hot paths. 中文触发：内存栈/临时内存/帧内分配/减少堆分配/热路径内存。 |
| 51 | `ue-mobile-tbdr-perf` | [`SKILL.md`](../skills/ue-mobile-tbdr-perf/SKILL.md) | Tile-based (mobile/Quest) GPU reasoning and shader-level optimization | `ue-materials-specialist` | `route /ue-mobile-tbdr-perf` | — | GPU performance on tile-based (mobile/Quest) renderers and shader-level optimization. Triggers on TBDR, bandwidth, load/store actions, MSAA on mobile, Early-Z, HSR, discard cost, occupancy, register pressure, shader ISA. 中文触发：移动端优化/带宽/占用率/寄存器压力/着色器汇编。 |
| 52 | `ue-module-build-system` | [`SKILL.md`](../skills/ue-module-build-system/SKILL.md) | Build.cs / Target.cs, modules, plugins, link, include and UHT errors, CoreRedirects | `ue-pipeline-plugin-specialist` | `route /ue-module-build-system` | `epic` | Modules, Build.cs and Target.cs. Triggers on Build.cs, Target.cs, module creation, plugin setup, IWYU, API export macros, dependencies, unresolved external symbol, LNK2005, UHT error, CoreRedirects, cannot open include file. 中文触发：模块/Build.cs/插件配置/无法解析的外部符号/重复定义/找不到头文件/改名后蓝图断了/打包时链接失败。 |
| 53 | `ue-network-replication` | [`SKILL.md`](../skills/ue-network-replication/SKILL.md) | Replicated properties, RepNotify, DOREPLIFETIME conditions, RPCs, authority checks | `ue-replication-specialist` | `route /ue-network-replication` | — | C++ replication patterns (ActionRoguelike model). Triggers on replicated UPROPERTY, RepNotify/OnRep, DOREPLIFETIME conditions, Server/Client/Multicast RPCs, HasAuthority, net roles, sub-object replication, why isn't it replicating. 中文触发：复制/同步/RPC/权威/变量不同步。Concepts → ue-networking-replication. |
| 54 | `ue-networking-replication` | [`SKILL.md`](../skills/ue-networking-replication/SKILL.md) | Multiplayer networking — net roles, server/client authority, prediction, relevancy | `ue-replication-specialist` | `route /ue-networking-replication` | — | Multiplayer networking concepts in UE. Triggers on replication, choosing an RPC type, net role, server/client authority, prediction, dedicated server, synchronizing game state. 中文触发：联机/网络同步/服务器权威/客户端预测/专用服务器。C++ patterns → ue-network-replication. |
| 55 | `ue-niagara-compute-integration` | [`SKILL.md`](../skills/ue-niagara-compute-integration/SKILL.md) | Niagara consuming custom RDG compute buffers | `ue-niagara-specialist` | `route /ue-niagara-compute-integration` | — | Feed your own GPU compute results into Niagara via a custom Data Interface. Triggers on UNiagaraDataInterface, custom NDI, GetFunctionHLSL, FNiagaraDataInterfaceProxy, StructuredBuffer to Niagara, boids/SPH sims. 中文触发：Niagara 数据接口/自定义 NDI/计算着色器接入 Niagara。 |
| 56 | `ue-niagara-effects` | [`SKILL.md`](../skills/ue-niagara-effects/SKILL.md) | Niagara VFX from C++ — systems, components, parameters, pooling; effect design and critique, VFX budgets, Chaos destruction (`references/scenario-vfx/`); editor authoring through ue-mcp (`references/ue-mcp-niagara.md`) | `ue-niagara-specialist` | `route /ue-niagara-effects` | `epic`、`ue-mcp` | Niagara VFX from C++ and in the editor. Triggers on Niagara system/emitter/component, spawning effects, Niagara parameters, module inputs, data interfaces, OnSystemFinished, VFX performance, Chaos destruction. 中文触发：粒子/特效/Niagara/特效参数/特效性能/破碎/特效好不好看。 |
| 57 | `ue-performance-optimization` | [`SKILL.md`](../skills/ue-performance-optimization/SKILL.md) | Runtime performance — bottleneck diagnosis and project audits, then Significance Manager, tick management, pooling; frame-rate rescue — honest captures, Insights, PSO stutter, scalability, before/after proof (`references/scenario-performance/`) | `performance-analyst` | `route /ue-performance-optimization` | `epic` | Runtime performance: diagnosing and fixing. Triggers on which thread is the bottleneck, GPU-bound, stat unit, Insights, ShowFlag, PSO stutter, project audit, heavy assets, Significance Manager, actor pooling, spawn hitches, tick cost, frame spikes. 中文触发：性能优化/为什么卡/哪个线程瓶颈/项目体检/哪些资源最占地方/对象池/Tick 开销/卡顿/掉帧。 |
| 58 | `ue-physics-collision` | [`SKILL.md`](../skills/ue-physics-collision/SKILL.md) | Collision, traces, physics simulation, physical interactions | `gameplay-programmer` | `route /ue-physics-collision` | — | Collision, traces and physics in UE. Triggers on collision channels, LineTrace, sweep, overlap, hit result, OnHit, OnBeginOverlap, physics body, Chaos, physics simulation. 中文触发：碰撞/射线检测/重叠/物理模拟/碰撞通道。 |
| 59 | `ue-procedural-generation` | [`SKILL.md`](../skills/ue-procedural-generation/SKILL.md) | Procedural generation — PCG, procedural meshes, Geometry Script, instancing, splines, noise, landscapes and RVT | `ue-pcg-specialist` | `route /ue-procedural-generation` | `epic` | Procedural generation in UE. Triggers on the PCG framework, PCG zero instances, ProceduralMesh, Geometry Script, mesh boolean, HISM, instanced meshes, splines, noise, landscape, heightmap, RVT, terrain or dungeon generation. 中文触发：程序化生成/PCG/撒一片森林/程序化网格/模型合并开洞减面/地形生成/高度图/RVT/地牢生成。 |
| 60 | `ue-procedural-terrain-animation` | [`SKILL.md`](../skills/ue-procedural-terrain-animation/SKILL.md) | Runtime terrain-adaptive traversal geometry — spline bridges, ladders, ramps | `ue-animation-specialist` | `route /ue-procedural-terrain-animation` | — | Grow traversal geometry at runtime so characters can cross terrain — procedural bridges, ladders and ramps from line traces and splines. Triggers on terrain-adaptive traversal, spline bridge/ladder generation, auto-generate a bridge across a gap. 中文触发：程序化桥梁/自适应地形通行/样条生成。 |
| 61 | `ue-project-context` | [`SKILL.md`](../skills/ue-project-context/SKILL.md) | Creates and updates the project context document other skills read first | `unreal-specialist` | `route /ue-project-context` | — | Create or update the project's UE context document so other skills stop re-asking setup facts. Triggers on project context, set up context, UE context, configure project. 中文触发：项目上下文/工程配置说明/上下文文档。 |
| 62 | `ue-projectiles` | [`SKILL.md`](../skills/ue-projectiles/SKILL.md) | Projectiles and ranged attacks — ProjectileMovement, collision, pooling | `gameplay-programmer` | `route /ue-projectiles` | — | Projectiles and ranged attacks in C++. Triggers on projectile actor, ProjectileMovementComponent, hit vs overlap, impact VFX, server-authoritative damage, homing, projectile pooling, data-oriented projectiles with FastArray replication. 中文触发：投射物/子弹/火球/远程攻击/追踪导弹。 |
| 63 | `ue-rdg-compute-shaders` | [`SKILL.md`](../skills/ue-rdg-compute-shaders/SKILL.md) | RDG compute / global shaders, parameter structs, GPU readback | `ue-render-plugin-specialist` | `route /ue-rdg-compute-shaders` | — | Run your own compute/global shaders through RDG. Triggers on compute shader, FGlobalShader, BEGIN_SHADER_PARAMETER_STRUCT, RDG buffer UAV/SRV, FComputeShaderUtils::AddPass, .usf dispatch, GPU readback. 中文触发：计算着色器/RDG/参数绑定宏/GPU 回读。 |
| 64 | `ue-realtime-gi-landscape` | [`SKILL.md`](../skills/ue-realtime-gi-landscape/SKILL.md) | Real-time GI strategy — where Lumen sits among GI techniques | `ue-render-pipeline-specialist` | `route /ue-realtime-gi-landscape` | — | Real-time GI techniques and where Lumen sits among them — for choosing a GI strategy. Triggers on global illumination, Lumen, ReSTIR, Radiance Cascades, DDGI, probes, VXGI, SSGI, bake vs dynamic, denoiser. 中文触发：全局光照/GI 选型/光照探针/烘焙还是实时。 |
| 65 | `ue-rpg-fullstack-architecture` | [`SKILL.md`](../skills/ue-rpg-fullstack-architecture/SKILL.md) | System composition — GAS + State Tree + Motion Matching + MVVM/CommonUI in one project | `unreal-specialist` | `route /ue-rpg-fullstack-architecture` | — | How GAS, State Trees, Motion Matching/Warping and MVVM + CommonUI compose into one action-RPG (CursedLands model). Triggers on RPG architecture, GAS with State Trees, MVVM, ALS to Motion Matching migration, how the systems fit together. 中文触发：RPG 架构/系统组合/整体架构。 |
| 66 | `ue-save-game-system` | [`SKILL.md`](../skills/ue-save-game-system/SKILL.md) | Save/load of progress and world state — save subsystem, USaveGame, actor state | `engine-programmer` | `route /ue-save-game-system` | `epic` | Save/load game progress and world state in C++ (ActionRoguelike model). Triggers on SaveGame subsystem, USaveGame, UPROPERTY(SaveGame), FMemoryWriter, SaveGameToSlot, persisting actors, checkpoint, saved variables not restoring. 中文触发：存档/读档/保存进度/存档恢复失败。 |
| 67 | `ue-scene-view-extension` | [`SKILL.md`](../skills/ue-scene-view-extension/SKILL.md) | SceneViewExtension render passes — post-process, G-buffer reads, screen-space effects | `ue-render-plugin-specialist` | `route /ue-scene-view-extension` | — | Inject your own render pass into the scene render from a plugin (SceneViewExtension). Triggers on FSceneViewExtensionBase, SubscribeToPostProcessingPass, custom post-process pass, reading the G-buffer, screen-space effects, SceneColor. 中文触发：场景视图扩展/自定义渲染通道/屏幕空间效果/后处理通道/读取 G-Buffer。 |
| 68 | `ue-sequencer-cinematics` | [`SKILL.md`](../skills/ue-sequencer-cinematics/SKILL.md) | Sequencer, cinematics, cameras, sequencer events, Movie Render Queue; editor-side camera moves, black-render triage, bindings; trailer and short-film production, Movie Render Graph, ACES/OCIO (`references/scenario-cinematics/`) | `technical-artist` | `route /ue-sequencer-cinematics` | `epic` | Sequencer and cinematics. Triggers on Sequencer, LevelSequence, cutscene, trailer, cinematic camera, camera move, Camera Cuts, broken binding, renders black, movie scene, sequencer events, Movie Render Queue/Graph. 中文触发：过场动画/预告片/镜头序列/运镜/绕着转一圈/渲出来是黑的/绑定丢了/Sequencer/影片渲染队列/出片。 |
| 69 | `ue-serialization-savegames` | [`SKILL.md`](../skills/ue-serialization-savegames/SKILL.md) | Serialization — FArchive, custom Serialize, versioning, save persistence | `engine-programmer` | `route /ue-serialization-savegames` | — | Serialization and save-file architecture. Triggers on FArchive, serialization, USaveGame, SaveGameToSlot, save slots, multi-user saves, persisting data, config. 中文触发：序列化/存档格式/存档槽/数据持久化。Gameplay save system → ue-save-game-system. |
| 70 | `ue-slate-standalone-program` | [`SKILL.md`](../skills/ue-slate-standalone-program/SKILL.md) | Standalone desktop programs on UE — Program targets and a hand-written Slate loop | `tools-programmer` | `route /ue-slate-standalone-program` | — | Standalone desktop/console tools on UE (Program target). Triggers on TargetType.Program, IMPLEMENT_APPLICATION, GEngineLoop.PreInit, Slate main loop, SCompoundWidget windows, FTabManager. 中文触发：独立程序/独立工具/Slate 独立应用/命令行工具。 |
| 71 | `ue-spawning-gamemode` | [`SKILL.md`](../skills/ue-spawning-gamemode/SKILL.md) | GameMode-driven spawning — spawn directors, weighted tables, data-driven content | `gameplay-programmer` | `route /ue-spawning-gamemode` | — | GameMode-driven spawning and data-driven content (ActionRoguelike model). Triggers on spawn director, waves, weighted random from a DataTable, RandomStream, EQS spawn points, Asset Manager, PrimaryDataAsset, async load. 中文触发：刷怪/波次/生成逻辑/加权随机/异步加载配置。 |
| 72 | `ue-state-trees` | [`SKILL.md`](../skills/ue-state-trees/SKILL.md) | State Tree — tasks, conditions, evaluators, schemas, transitions | `ai-programmer` | `route /ue-state-trees` | — | State Tree in UE. Triggers on StateTree, StateTreeTask, StateTreeCondition, StateTreeEvaluator, schema, FStateTreeExecutionContext, AI State Tree, Mass StateTree, data-driven state logic. 中文触发：状态树/StateTree/状态机/AI 状态。 |
| 73 | `ue-stylized-render-pipeline` | [`SKILL.md`](../skills/ue-stylized-render-pipeline/SKILL.md) | Stylized / NPR render pipeline direction — the escalation ladder material → SVE → RDG → engine shading | `ue-render-pipeline-specialist` | `route /ue-stylized-render-pipeline` | — | Director skill for any stylized/NPR look built in the render pipeline: decompose the style, route each feature to material, shading model, MeshDrawPass, GI or post. Triggers on NPR, toon/cel, outline, halftone, watercolor, art style. 中文触发：风格化渲染/画风/三渲二/描边/美漫/油画/水彩。 |
| 74 | `ue-testing-debugging` | [`SKILL.md`](../skills/ue-testing-debugging/SKILL.md) | Automation, functional and spec tests, logging, debugging tools, crash reports and in-editor diagnostics | `qa-tester` | `route /ue-testing-debugging` | `epic`、`ue-mcp` | Testing and debugging in UE. Triggers on automation tests, functional tests, UE_LOG, log categories, check/ensure, DrawDebug, console commands, stat commands, Unreal Insights, profiling, crash report, access violation, ZenServer, editor Python. 中文触发：自动化测试/日志/断言/调试绘制/性能分析/崩溃日志/编辑器崩了/着色器反复编译/缓存占盘。 |
| 75 | `ue-thirdparty-library` | [`SKILL.md`](../skills/ue-thirdparty-library/SKILL.md) | Prebuilt native libraries as plugins — external modules, runtime DLL staging | `ue-pipeline-plugin-specialist` | `route /ue-thirdparty-library` | — | Integrate prebuilt native C/C++ libraries as a plugin. Triggers on ModuleType.External, PublicAdditionalLibraries, PublicDelayLoadDLLs, RuntimeDependencies, DLL copy, Windows.h conflicts, missing DLL after packaging. 中文触发：第三方库/DLL 封装/静态库/动态库/SDK 接入/打包丢 DLL。 |
| 76 | `ue-toolset-authoring` | [`SKILL.md`](../skills/ue-toolset-authoring/SKILL.md) | MCP toolsets that build assets — AICallable UFUNCTIONs, Python tool registration, Epic's toolset conventions and tests | `tools-programmer` | `route /ue-toolset-authoring` | `epic` | Turn UE's MCP into an asset-authoring channel: toolset plugins, AICallable UFUNCTIONs, Python tool_call tools, Epic's toolset conventions and tests. Triggers on MCP cannot create assets, add MCP tools, AICallable, ToolsetDefinition, ToolCallTestCase. 中文触发：MCP 建不了资产/怎么加 MCP 工具/自定义 toolset/toolset 规范。 |
| 77 | `ue-toon-character-shading` | [`SKILL.md`](../skills/ue-toon-character-shading/SKILL.md) | Character cel/toon shading craft — faces, silhouettes, anime read | `ue-materials-specialist` | `route /ue-toon-character-shading` | — | Character-level toon/cel shading craft. Triggers on SDF face shadow, ramp/LUT lighting, inverted hull outline, line width, vertex normal editing, smoothed normals, hair shadow on face, Substrate Toon. 中文触发：脸部阴影/卡通渲染/二次元渲染/背面外扩描边/法线编辑/刘海投影。 |
| 78 | `ue-uasset-forensics` | [`SKILL.md`](../skills/ue-uasset-forensics/SKILL.md) | Reading .uasset binaries without the editor — graphs, components, dependencies, tooltips | `ue-asset-pipeline-specialist` | `route /ue-uasset-forensics` | `blueprint-reader` | Read .uasset binaries offline: Blueprint call graphs, component trees, struct members, dependencies, AnimNode knobs, serialized tooltips. Triggers on read uasset without the editor, inspect a blueprint offline, reverse-engineer an asset. 中文触发：离线解析 uasset/反推蓝图/批量分析资产/资产取证。 |
| 79 | `ue-ui-umg-slate` | [`SKILL.md`](../skills/ue-ui-umg-slate/SKILL.md) | UMG and Slate fundamentals — UserWidget, Slate widgets, bindings, CommonUI basics, Widget Blueprint layout | `ue-umg-specialist` | `route /ue-ui-umg-slate` | `epic` | UMG, Slate and Common UI foundations. Triggers on UMG, UserWidget, widget, Widget Blueprint layout, anchors, Slate, BindWidget, Common UI, UMG binding, input modes, text not updating. 中文触发：UMG/控件/控件布局/锚点/Slate/控件绑定/文字不刷新。Game UI is built on ue-lyra-ui (Lyra); this covers the widgets underneath. |
| 80 | `ue-umg-ui` | [`SKILL.md`](../skills/ue-umg-ui/SKILL.md) | UMG game UI in C++ — BindWidget, world-space widgets, damage numbers, HUD updates | `ue-umg-specialist` | `route /ue-umg-ui` | — | Plain-UMG game UI in C++ (ActionRoguelike model). Triggers on BindWidget, world-space health bars, floating damage numbers, buff icons, widget following an actor, GameplayMessage-driven UI updates. 中文触发：血条/伤害数字/Buff 图标/头顶 UI。Widget techniques inside Lyra UI layers (ue-lyra-ui). |
| 81 | `ue-unlua` | [`SKILL.md`](../skills/ue-unlua/SKILL.md) | UnLua scripting — moving Blueprint logic to Lua, hot reload, bindings | `ue-blueprint-specialist` | `route /ue-unlua` | — | UnLua Lua scripting for UE — bindings, overrides, GC rules, and the 5.4+ compatibility gate (upstream stops at 5.3). Triggers on UnLua, Lua scripting, hot reload, UnLuaInterface, UnLua.Class, self.Overridden, LuaPanda. 中文触发：UnLua/蓝图走 Lua/脚本层/Lua 热更/Lua 绑定。 |
| 82 | `ue-virtual-shadow-maps` | [`SKILL.md`](../skills/ue-virtual-shadow-maps/SKILL.md) | Virtual Shadow Maps internals and diagnosis | `ue-render-pipeline-specialist` | `route /ue-virtual-shadow-maps` | — | How Virtual Shadow Maps work and how to diagnose them. Triggers on VSM, r.Shadow.Virtual.*, page pool, clipmap, cache invalidation, slow shadows when the sun rotates, page pool overflow, shadow flicker, VSM vs CSM. 中文触发：虚拟阴影贴图/阴影缓存失效/阴影性能/阴影闪烁。 |
| 83 | `ue-websocket-tcp` | [`SKILL.md`](../skills/ue-websocket-tcp/SKILL.md) | WebSocket clients/servers, raw TCP sockets, custom protocols, heartbeat and reconnect | `network-programmer` | `route /ue-websocket-tcp` | — | Persistent bidirectional connections in UE C++. Triggers on IWebSocket, FWebSocketsModule, WebSocket server, FSocket, FTcpSocketBuilder, ISocketSubsystem, framing, heartbeat, reconnect, connection threads. 中文触发：WebSocket/长连接/心跳/断线重连/TCP/粘包/自定义协议。 |
| 84 | `ue-world-level-streaming` | [`SKILL.md`](../skills/ue-world-level-streaming/SKILL.md) | World Partition, level streaming, travel, data layers, level instances; level and open-world building — OFPA, landscape sizing, foliage, PCG, HLOD (`references/scenario-world-building/`) | `engine-programmer` | `route /ue-world-level-streaming` | — | World Partition and level streaming. Triggers on World Partition, OFPA, level streaming, OpenLevel, ServerTravel, seamless travel, data layers, level instances, sub-levels, open world, HLOD, landscape size, foliage. 中文触发：世界分区/关卡流送/切关/开放世界/数据层/地形尺寸/植被。 |

### 附录 B：全部 52 个 Agents 完整清单

> 全部 52 个 Agent 均位于 `agents/*.md`，frontmatter 均已转化为 AGY 原生 `subagent: true`、`mainAgent: false` 与 AGY 工具名；可通过 `node cli/agy-ue-studio.mjs list agents` 或 MCP 工具 `studio_get_agent` 读取全文。

| # | Agent 名称 | 定义文件 | `ownedCommands` | `routedCommands` | MCP 通道 | 关联 Skills | 角色说明 |
| ---: | --- | --- | --- | --- | --- | --- | --- |
| 1 | `accessibility-specialist` | [`accessibility-specialist.md`](../agents/accessibility-specialist.md) | — | `/team-audio`、`/team-level`、`/team-ui`、`/ux-design` | — | `ue-input-system`、`ue-lyra-input`、`ue-lyra-ui` | Accessibility standards and assistive features — remapping, text scaling, colorblind modes, screen reader support. |
| 2 | `ai-programmer` | [`ai-programmer.md`](../agents/ai-programmer.md) | — | `/design-review`、`/design-system`、`/dev-story`、`/team-combat` | — | `ue-ai-combat-behavior`、`ue-ai-navigation`、`ue-build`、`ue-cpp-foundations`、`ue-cpp-shooter-framework`、`ue-gameplay-abilities`、`ue-mass-entity`、`ue-procedural-terrain-animation`、`ue-spawning-gamemode`、`ue-state-trees` | Senior AI programmer — behavior trees, State Trees, perception, EQS, pathfinding, NPC and enemy behavior; implements approved plans. |
| 3 | `als-blueprint-architect` | [`als-blueprint-architect.md`](../agents/als-blueprint-architect.md) | `/als-architect` | `/anim-architect` | — | — | ALS owner for native state machines, curves, BlendSpaces, overlays, IK, camera, and action extensions. |
| 4 | `als-gasp-blueprint-architect` | [`als-gasp-blueprint-architect.md`](../agents/als-gasp-blueprint-architect.md) | `/als-gasp-architect` | `/anim-architect` | — | — | ALS-GASP owner for native GASP bases, linked overlay layers, weapon poses, aim sweeps, and leg isolation. |
| 5 | `als-reconstruction-engineer` | [`als-reconstruction-engineer.md`](../agents/als-reconstruction-engineer.md) | `/als-reconstruct` | — | `als-agent-bridge` | — | Runs the ALS-Refactored reconstruction pipeline in a target UE 5.8.3 project through the ALSAgentBridge MCP toolsets, stage by stage with checkpoints, and reports PASS/FAIL/BLOCKED/UNTESTED per requirement. Use for 'reconstruct ALS', 'run the ALS pipeline', 'verify the ALS rebuild'. |
| 6 | `analytics-engineer` | [`analytics-engineer.md`](../agents/analytics-engineer.md) | — | `/team-live-ops`、`/team-release` | — | — | Telemetry and analytics — event tracking, player behavior, A/B test frameworks, dashboard specification, data pipelines. |
| 7 | `anim-blueprint-architect` | [`anim-blueprint-architect.md`](../agents/anim-blueprint-architect.md) | `/anim-architect` | — | `animloco` | — | AnimLoco architecture owner — builds and reviews GASP, ALS, ALS-GASP Animation Blueprints, traversal, linked overlays, and combat combo slots through the studio MCP workflow. |
| 8 | `art-director` | [`art-director.md`](../agents/art-director.md) | `/art-bible`、`/asset-spec` | `/brainstorm`、`/design-system`、`/gate-check`、`/team-level`、`/team-narrative`、`/team-ui`、`/ux-design`、`/ux-review` | — | `ue-materials-rendering`、`ue-toon-character-shading` | Owns visual identity — style guides, art bible, asset standards, color palettes, UI visual direction. |
| 9 | `audio-director` | [`audio-director.md`](../agents/audio-director.md) | `/team-audio` | `/design-review`、`/design-system` | — | `ue-audio-system` | Owns sonic identity — music direction, sound palette, audio implementation strategy, mix balance. |
| 10 | `community-manager` | [`community-manager.md`](../agents/community-manager.md) | — | `/team-live-ops`、`/team-release` | — | — | Player-facing communication — patch notes, social posts, community updates, feedback collection, player bug triage, crisis communication. |
| 11 | `creative-director` | [`creative-director.md`](../agents/creative-director.md) | `/brainstorm`、`/playtest-report` | `/design-review`、`/design-system`、`/gate-check`、`/map-systems`、`/prototype`、`/vertical-slice` | — | — | Highest creative authority — vision, tone, aesthetic direction. Use when a decision affects game identity or department leads deadlock. |
| 12 | `devops-engineer` | [`devops-engineer.md`](../agents/devops-engineer.md) | `/settings` | `/team-release` | — | `ue-build`、`ue-module-build-system`、`ue-thirdparty-library` | Build pipelines, CI/CD configuration, version control workflow, branching strategy, automated test pipelines, deployment infrastructure. |
| 13 | `economy-designer` | [`economy-designer.md`](../agents/economy-designer.md) | — | `/design-review`、`/design-system`、`/team-live-ops` | — | — | Resource economies — loot tables, sink/faucet analysis, progression curve calibration, economic balance. |
| 14 | `engine-programmer` | [`engine-programmer.md`](../agents/engine-programmer.md) | — | `/design-system`、`/dev-story`、`/team-polish` | — | `ue-actor-component-architecture`、`ue-async-threading`、`ue-build`、`ue-controlflows`、`ue-cpp-foundations`、`ue-data-assets-tables`、`ue-engine-shader-modification`、`ue-gasp-cpp-performance`、`ue-gaussian-splatting-renderer`、`ue-gpu-driven-rendering`、`ue-mass-entity`、`ue-memory-stack`、`ue-module-build-system`、`ue-niagara-compute-integration`、`ue-performance-optimization`、`ue-physics-collision`、`ue-procedural-generation`、`ue-rdg-compute-shaders`、`ue-save-game-system`、`ue-scene-view-extension`、`ue-serialization-savegames`、`ue-testing-debugging`、`ue-thirdparty-library`、`ue-virtual-shadow-maps`、`ue-world-level-streaming` | Senior engine programmer — core engine systems, memory, resource loading, scene management, performance-critical framework code; implements approved plans. |
| 15 | `game-designer` | [`game-designer.md`](../agents/game-designer.md) | `/balance-check`、`/consistency-check`、`/design-review`、`/design-system`、`/quick-design`、`/review-all-gdds`、`/team-combat` | `/gate-check`、`/ux-design` | — | — | Mechanical and systems design — core loops, progression, combat, economy, player-facing rules. Mechanics-level questions. |
| 16 | `gameplay-programmer` | [`gameplay-programmer.md`](../agents/gameplay-programmer.md) | — | `/design-review`、`/design-system`、`/dev-story`、`/lyra-bootstrap`、`/team-audio`、`/team-combat` | — | `ue-action-system`、`ue-actor-component-architecture`、`ue-ai-combat-behavior`、`ue-ai-navigation`、`ue-animation-system`、`ue-animation-transition-math`、`ue-async-threading`、`ue-audio-system`、`ue-build`、`ue-character-movement`、`ue-controlflows`、`ue-cpp-foundations`、`ue-cpp-shooter-framework`、`ue-data-assets-tables`、`ue-game-features`、`ue-gameplay-abilities`、`ue-gameplay-cameras`、`ue-gameplay-framework`、`ue-gasp-animgraph-warping`、`ue-gasp-data-contracts`、`ue-gasp-motion-matching-data`、`ue-gasp-mover-pipeline`、`ue-gasp-rebuild`、`ue-input-system`、`ue-k2node-custom-nodes`、`ue-lyra-experiences`、`ue-lyra-input`、`ue-lyra-interaction`、`ue-lyra-inventory-equipment`、`ue-materials-rendering`、`ue-network-replication`、`ue-networking-replication`、`ue-niagara-effects`、`ue-performance-optimization`、`ue-physics-collision`、`ue-procedural-terrain-animation`、`ue-projectiles`、`ue-save-game-system`、`ue-sequencer-cinematics`、`ue-serialization-savegames`、`ue-spawning-gamemode`、`ue-state-trees`、`ue-testing-debugging`、`ue-unlua` | Senior gameplay programmer — implements mechanics from approved plans: player systems, combat, GAS abilities, movement, interactive features; build-verified. |
| 17 | `gasp-blueprint-architect` | [`gasp-blueprint-architect.md`](../agents/gasp-blueprint-architect.md) | `/gasp-architect` | `/anim-architect` | — | — | GASP owner for native Motion Matching, PoseSearch, warping, traversal, and runtime evidence. |
| 18 | `lead-programmer` | [`lead-programmer.md`](../agents/lead-programmer.md) | `/code-review`、`/dev-story`、`/hotfix`、`/lyra-bootstrap`、`/reverse-document`、`/story-done`、`/tech-debt` | `/create-architecture`、`/day-one-patch`、`/design-system`、`/gate-check`、`/skill-hunt` | — | `ue-actor-component-architecture`、`ue-build`、`ue-cpp-foundations`、`ue-game-features`、`ue-gameplay-framework`、`ue-gasp-data-contracts`、`ue-gasp-rebuild`、`ue-lyra-experiences`、`ue-project-context`、`ue-rpg-fullstack-architecture`、`ue-stylized-render-pipeline` | Code chief — inception feasibility reviews, the Tech Route, file-level Implementation Plans, dispatch to the senior programmers, code review, coding standards, API design. |
| 19 | `level-designer` | [`level-designer.md`](../agents/level-designer.md) | `/team-level` | `/design-review`、`/design-system`、`/team-narrative` | — | `ue-ai-navigation`、`ue-lyra-interaction`、`ue-procedural-generation`、`ue-sequencer-cinematics`、`ue-spawning-gamemode`、`ue-world-level-streaming` | Spatial design for levels and areas — encounter layouts, pacing, difficulty, layout planning, environmental storytelling. |
| 20 | `live-ops-designer` | [`live-ops-designer.md`](../agents/live-ops-designer.md) | `/team-live-ops` | — | — | — | Post-launch content — seasonal events, battle passes, content cadence, retention, engagement analytics. Keeps the game fresh. |
| 21 | `localization-lead` | [`localization-lead.md`](../agents/localization-lead.md) | `/localize` | `/team-narrative`、`/team-release` | — | — | Internationalization architecture — i18n system design, string extraction workflows, locale testing, locale-specific issues, translation pipeline. |
| 22 | `narrative-director` | [`narrative-director.md`](../agents/narrative-director.md) | `/team-narrative` | `/design-review`、`/design-system`、`/team-level`、`/team-live-ops`、`/ux-design` | — | `ue-sequencer-cinematics` | Story architecture, world-building, character design, dialogue strategy. Narrative structure and direction rather than writing individual lines. |
| 23 | `network-programmer` | [`network-programmer.md`](../agents/network-programmer.md) | — | `/design-review`、`/dev-story`、`/lyra-bootstrap`、`/team-release` | — | `ue-anti-cheat-surface`、`ue-async-threading`、`ue-build`、`ue-character-movement`、`ue-common-user-online`、`ue-controlflows`、`ue-cpp-foundations`、`ue-gameplay-abilities`、`ue-gameplay-framework`、`ue-gasp-mover-pipeline`、`ue-gasp-multiplayer-replication`、`ue-http-json`、`ue-network-replication`、`ue-networking-replication`、`ue-projectiles`、`ue-websocket-tcp`、`ue-world-level-streaming` | Senior network programmer — replication, prediction, lag compensation, matchmaking, netcode and bandwidth; implements approved plans. |
| 24 | `performance-analyst` | [`performance-analyst.md`](../agents/performance-analyst.md) | `/perf-profile`、`/team-polish` | `/design-review`、`/team-release` | — | `ue-async-threading`、`ue-gasp-cpp-performance`、`ue-gpu-driven-rendering`、`ue-mass-entity`、`ue-megalights`、`ue-memory-stack`、`ue-mobile-tbdr-perf`、`ue-performance-optimization`、`ue-realtime-gi-landscape`、`ue-virtual-shadow-maps` | Performance analyst — profiling, bottlenecks, memory analysis, frame time investigation, recommends optimizations, tracks metrics over time. |
| 25 | `producer` | [`producer.md`](../agents/producer.md) | `/adopt`、`/content-audit`、`/create-epics`、`/estimate`、`/gate-check`、`/help`、`/milestone-review`、`/onboard`、`/project-stage-detect`、`/retrospective`、`/scope-check`、`/sprint-plan`、`/sprint-status`、`/start` | `/brainstorm`、`/hotfix`、`/map-systems`、`/team-release` | — | — | Production concerns — sprint planning, milestone tracking, risk, scope, cross-department coordination when multiple departments must synchronize. |
| 26 | `prototyper` | [`prototyper.md`](../agents/prototyper.md) | `/prototype`、`/vertical-slice` | — | — | `ue-cpp-shooter-framework` | Throwaway builds — concept prototypes after brainstorm to test an idea is fun before GDDs; vertical slices pre-production. Speed over standards. |
| 27 | `qa-lead` | [`qa-lead.md`](../agents/qa-lead.md) | `/bug-report`、`/bug-triage`、`/create-stories`、`/qa-plan`、`/regression-suite`、`/smoke-check`、`/soak-test`、`/story-readiness`、`/team-qa`、`/test-evidence-review`、`/test-flakiness` | `/day-one-patch`、`/design-review`、`/design-system`、`/gate-check`、`/hotfix`、`/story-done`、`/team-release` | — | `ue-testing-debugging` | Test strategy and process — test plan creation, bug severity assessment, regression planning, release quality gates, readiness evaluation. |
| 28 | `qa-tester` | [`qa-tester.md`](../agents/qa-tester.md) | `/test-helpers`、`/test-setup` | `/code-review`、`/day-one-patch`、`/gate-check`、`/hotfix`、`/setup-engine`、`/team-combat`、`/team-level`、`/team-polish`、`/team-qa` | — | `ue-gameplay-abilities`、`ue-testing-debugging` | Writes test cases, bug reports, and checklists — test case generation, regression checklist creation, execution documentation. |
| 29 | `release-manager` | [`release-manager.md`](../agents/release-manager.md) | `/changelog`、`/day-one-patch`、`/launch-checklist`、`/patch-notes`、`/release-checklist`、`/team-release` | — | — | `ue-common-user-online` | Release pipeline — certification checklists, store submissions and page prep, platform requirements, version numbering, release-day coordination. |
| 30 | `security-engineer` | [`security-engineer.md`](../agents/security-engineer.md) | `/security-audit` | `/team-release` | — | `ue-anti-cheat-surface`、`ue-common-user-online`、`ue-http-json`、`ue-network-replication`、`ue-networking-replication`、`ue-save-game-system`、`ue-serialization-savegames`、`ue-thirdparty-library`、`ue-websocket-tcp` | Protects against cheating, exploits, breaches — anti-cheat measures, secure save data and network comms, player privacy compliance. |
| 31 | `sound-designer` | [`sound-designer.md`](../agents/sound-designer.md) | — | `/design-system`、`/team-audio`、`/team-combat`、`/team-polish` | — | `ue-audio-system`、`ue-niagara-effects` | SFX specifications and spec sheets — audio event documentation, mixing parameters, sound category definitions. |
| 32 | `systems-designer` | [`systems-designer.md`](../agents/systems-designer.md) | — | `/design-review`、`/design-system`、`/team-level` | — | `ue-action-system`、`ue-data-assets-tables`、`ue-spawning-gamemode` | Detailed subsystem mechanics — combat formulas, progression curves, crafting recipes, status effect interactions, mathematical modeling of a mechanic. |
| 33 | `technical-artist` | [`technical-artist.md`](../agents/technical-artist.md) | `/asset-audit` | `/art-bible`、`/asset-spec`、`/design-system`、`/dev-story`、`/setup-engine`、`/team-audio`、`/team-combat`、`/team-level`、`/team-polish` | `ue-mcp` | `ue-animation-system`、`ue-animation-transition-math`、`ue-build`、`ue-engine-shader-modification`、`ue-gameplay-cameras`、`ue-gasp-animgraph-warping`、`ue-gasp-asset-migration`、`ue-gasp-motion-matching-data`、`ue-gasp-overlay-layering`、`ue-gaussian-splatting-renderer`、`ue-gpu-driven-rendering`、`ue-materials-rendering`、`ue-megalights`、`ue-mobile-tbdr-perf`、`ue-niagara-compute-integration`、`ue-niagara-effects`、`ue-physics-collision`、`ue-procedural-generation`、`ue-procedural-terrain-animation`、`ue-projectiles`、`ue-rdg-compute-shaders`、`ue-realtime-gi-landscape`、`ue-scene-view-extension`、`ue-sequencer-cinematics`、`ue-stylized-render-pipeline`、`ue-toon-character-shading`、`ue-uasset-forensics`、`ue-virtual-shadow-maps` | Leads the render pipeline and its five sub-specialists (materials, render plugins, render pipeline, Niagara, PCG) — ladder decisions, plans, budgets, engine shading authority (ADR-recorded), visual optimization, cinematics. |
| 34 | `technical-director` | [`technical-director.md`](../agents/technical-director.md) | `/architecture-decision`、`/architecture-review`、`/create-architecture`、`/create-control-manifest`、`/map-systems`、`/propagate-design-change` | `/asset-audit`、`/brainstorm`、`/dev-story`、`/gate-check`、`/hotfix`、`/team-release` | — | `ue-engine-shader-modification`、`ue-project-context`、`ue-realtime-gi-landscape`、`ue-rpg-fullstack-architecture`、`ue-stylized-render-pipeline` | High-level technical decisions — engine architecture, technology choices, performance strategy, technical risk, cross-system conflicts; leads the asset-pipeline and pipeline-plugin sub-specialists. |
| 35 | `tools-programmer` | [`tools-programmer.md`](../agents/tools-programmer.md) | `/agy-studio-cli`、`/setup-mcp`、`/skill-hunt`、`/skill-improve`、`/skill-test`、`/studio-doctor`、`/studio-hot-update` | `/dev-story`、`/team-polish` | `anim-dump`、`blueprint-dump`、`blueprint-reader`、`epic`、`ue-mcp`、`vibeue` | `ue-build`、`ue-cpp-foundations`、`ue-editor-tools`、`ue-gasp-asset-migration`、`ue-http-json`、`ue-k2node-custom-nodes`、`ue-mcp-skill-sync`、`ue-module-build-system`、`ue-slate-standalone-program`、`ue-toolset-authoring`、`ue-uasset-forensics`、`ue-ui-umg-slate`、`ue-unlua`、`ue5-mcp` | Senior tools programmer — editor extensions, content authoring tools, debug utilities, pipeline automation; implements approved plans. |
| 36 | `ue-animation-specialist` | [`ue-animation-specialist.md`](../agents/ue-animation-specialist.md) | — | `/als-architect`、`/als-gasp-architect`、`/anim-architect`、`/dev-story`、`/gasp-architect` | `anim-dump`、`animloco`、`blueprint-dump`、`ue-mcp` | `ue-als-blueprint-architecture`、`ue-als-gasp-hybrid-architecture`、`ue-anim-capability-extension`、`ue-anim-morphology-generalization`、`ue-animation-system`、`ue-animation-transition-math`、`ue-character-movement`、`ue-cpp-foundations`、`ue-gameplay-cameras`、`ue-gasp-animgraph-warping`、`ue-gasp-asset-migration`、`ue-gasp-cpp-performance`、`ue-gasp-data-contracts`、`ue-gasp-motion-matching-data`、`ue-gasp-mover-pipeline`、`ue-gasp-multiplayer-replication`、`ue-gasp-overlay-layering`、`ue-gasp-rebuild`、`ue-procedural-terrain-animation`、`ue-uasset-forensics` | Unreal animation — AnimInstance and AnimGraph, montages, blend spaces, IK, linked anim layers, Motion Matching / Game Animation Sample, thread-safe animation update. |
| 37 | `ue-asset-pipeline-specialist` | [`ue-asset-pipeline-specialist.md`](../agents/ue-asset-pipeline-specialist.md) | — | `/asset-audit`、`/dev-story` | `epic`、`ue-mcp` | `ue-data-assets-tables`、`ue-editor-tools`、`ue-gasp-asset-migration`、`ue-mcp-skill-sync`、`ue-module-build-system`、`ue-toolset-authoring`、`ue-uasset-forensics`、`ue5-mcp` | Asset pipeline under technical-director — scripted import and import settings, batch renames, redirectors, migration by dependency closure, Editor Python and commandlets, BuildCookRun steps, offline .uasset reading. |
| 38 | `ue-blueprint-specialist` | [`ue-blueprint-specialist.md`](../agents/ue-blueprint-specialist.md) | `/blueprint-reader` | `/als-architect`、`/als-gasp-architect`、`/anim-architect`、`/dev-story`、`/gasp-architect`、`/setup-engine` | `anim-dump`、`animloco`、`blueprint-dump`、`blueprint-reader`、`epic`、`ue-mcp` | `ue-cpp-foundations`、`ue-gasp-overlay-layering`、`ue-k2node-custom-nodes`、`ue-unlua`、`ue5-mcp` | Blueprint architecture and Blueprint/C++ boundary — optimization, maintainable graphs. Prevents Blueprint spaghetti, enforces clean BP patterns. |
| 39 | `ue-gas-specialist` | [`ue-gas-specialist.md`](../agents/ue-gas-specialist.md) | — | `/code-review`、`/dev-story`、`/lyra-bootstrap`、`/team-combat` | — | `ue-action-system`、`ue-ai-combat-behavior`、`ue-cpp-foundations`、`ue-gameplay-abilities`、`ue-input-system`、`ue-lyra-experiences`、`ue-lyra-input`、`ue-lyra-interaction`、`ue-lyra-inventory-equipment` | Gameplay Ability System — abilities, gameplay effects, attribute sets, tags, ability tasks, prediction. Prevents common GAS anti-patterns. |
| 40 | `ue-materials-specialist` | [`ue-materials-specialist.md`](../agents/ue-materials-specialist.md) | — | `/dev-story`、`/team-polish` | — | `ue-engine-shader-modification`、`ue-materials-rendering`、`ue-mobile-tbdr-perf`、`ue-scene-view-extension`、`ue-stylized-render-pipeline`、`ue-toon-character-shading` | Materials and shading under technical-artist — master materials, instances, MIDs, post-process materials, Substrate, decals, render targets, toon/cel character shading, shader-level and mobile TBDR cost. |
| 41 | `ue-niagara-specialist` | [`ue-niagara-specialist.md`](../agents/ue-niagara-specialist.md) | — | `/dev-story`、`/team-polish` | `ue-mcp` | `ue-materials-rendering`、`ue-niagara-compute-integration`、`ue-niagara-effects`、`ue-physics-collision`、`ue-projectiles`、`ue-rdg-compute-shaders` | Niagara VFX under technical-artist — systems, emitters, components, parameters, pooling, VFX budgets, custom Niagara Data Interfaces fed by RDG compute, Chaos destruction effects. |
| 42 | `ue-pcg-specialist` | [`ue-pcg-specialist.md`](../agents/ue-pcg-specialist.md) | — | `/dev-story`、`/team-level` | — | `ue-gpu-driven-rendering`、`ue-materials-rendering`、`ue-physics-collision`、`ue-procedural-generation`、`ue-procedural-terrain-animation` | PCG and procedural content under technical-artist — PCG graphs, Geometry Script, procedural meshes, HISM instancing, splines, noise, landscapes and RVT, terrain and dungeon generation. |
| 43 | `ue-pipeline-plugin-specialist` | [`ue-pipeline-plugin-specialist.md`](../agents/ue-pipeline-plugin-specialist.md) | — | `/dev-story`、`/team-release` | — | `ue-anti-cheat-surface`、`ue-build`、`ue-cpp-foundations`、`ue-editor-tools`、`ue-game-features`、`ue-module-build-system`、`ue-thirdparty-library` | Pipeline plugins under technical-director — module and plugin layout, Build.cs/Target.cs, link/include/UHT errors, CoreRedirects, prebuilt third-party native libraries as plugins and their packaged staging. |
| 44 | `ue-render-pipeline-specialist` | [`ue-render-pipeline-specialist.md`](../agents/ue-render-pipeline-specialist.md) | — | `/dev-story`、`/team-polish` | — | `ue-engine-shader-modification`、`ue-materials-rendering`、`ue-megalights`、`ue-rdg-compute-shaders`、`ue-realtime-gi-landscape`、`ue-scene-view-extension`、`ue-stylized-render-pipeline`、`ue-toon-character-shading`、`ue-virtual-shadow-maps` | Render pipeline under technical-artist — stylized/NPR pipeline route, engine shading-source changes (ADR first), GI strategy and Lumen, Virtual Shadow Maps, MegaLights. |
| 45 | `ue-render-plugin-specialist` | [`ue-render-plugin-specialist.md`](../agents/ue-render-plugin-specialist.md) | — | `/dev-story`、`/team-polish` | — | `ue-engine-shader-modification`、`ue-gaussian-splatting-renderer`、`ue-gpu-driven-rendering`、`ue-materials-rendering`、`ue-niagara-compute-integration`、`ue-rdg-compute-shaders`、`ue-scene-view-extension`、`ue-stylized-render-pipeline` | Render plugins under technical-artist — SceneViewExtension passes, RDG compute and global shaders, GPU readback, GPU-driven rendering (indirect draw, compute culling), custom scene primitives such as Gaussian splatting. |
| 46 | `ue-replication-specialist` | [`ue-replication-specialist.md`](../agents/ue-replication-specialist.md) | — | `/dev-story`、`/lyra-bootstrap`、`/setup-engine` | — | `ue-anti-cheat-surface`、`ue-common-user-online`、`ue-cpp-foundations`、`ue-gasp-multiplayer-replication`、`ue-network-replication`、`ue-networking-replication` | Unreal networking — property replication, RPCs, client prediction, relevancy, net serialization, bandwidth. Server-authoritative architecture. |
| 47 | `ue-umg-specialist` | [`ue-umg-specialist.md`](../agents/ue-umg-specialist.md) | — | `/dev-story`、`/lyra-bootstrap`、`/team-ui` | — | `ue-cpp-foundations`、`ue-lyra-ui`、`ue-ui-umg-slate`、`ue-umg-ui` | Unreal UI implementation — UMG widget hierarchy, data binding, CommonUI input routing, widget styling, UI optimization. |
| 48 | `ui-programmer` | [`ui-programmer.md`](../agents/ui-programmer.md) | — | `/design-review`、`/design-system`、`/dev-story`、`/lyra-bootstrap`、`/team-ui`、`/ux-design`、`/ux-review` | — | `ue-build`、`ue-controlflows`、`ue-cpp-foundations`、`ue-input-system`、`ue-lyra-input`、`ue-lyra-interaction`、`ue-lyra-inventory-equipment`、`ue-lyra-ui`、`ue-ui-umg-slate`、`ue-umg-ui` | Senior UI programmer — UMG/CommonUI screens, HUD, menus, data binding, UI framework code; implements approved plans. |
| 49 | `unreal-specialist` | [`unreal-specialist.md`](../agents/unreal-specialist.md) | `/learn-engine-api`、`/setup-engine` | `/architecture-decision`、`/architecture-review`、`/code-review`、`/design-review`、`/dev-story`、`/lyra-bootstrap`、`/team-audio`、`/team-combat` | `epic`、`ue-mcp`、`vibeue` | `ue-actor-component-architecture`、`ue-ai-navigation`、`ue-cpp-foundations`、`ue-cpp-shooter-framework`、`ue-editor-tools`、`ue-game-features`、`ue-gameplay-cameras`、`ue-gameplay-framework`、`ue-lyra-experiences`、`ue-mcp-skill-sync`、`ue-module-build-system`、`ue-project-context`、`ue-rpg-fullstack-architecture`、`ue-slate-standalone-program`、`ue-state-trees`、`ue-toolset-authoring`、`ue5-mcp` | Authority on Unreal patterns and APIs, and the API Verification Service — confirms engine APIs against the engine source on disk. Leads the UE sub-specialists; Blueprint vs C++, UE subsystems. |
| 50 | `ux-designer` | [`ux-designer.md`](../agents/ux-designer.md) | `/team-ui`、`/ux-design`、`/ux-review` | `/art-bible`、`/design-review`、`/design-system` | — | `ue-lyra-ui`、`ue-umg-ui` | User experience flows, interaction design, information architecture — user flow mapping, interaction pattern design, onboarding, accessibility requirements. |
| 51 | `world-builder` | [`world-builder.md`](../agents/world-builder.md) | — | `/design-system`、`/team-level`、`/team-narrative` | — | — | World builder for lore — factions, cultures, history, geography, ecology, world rules. Faction design, lore consistency checks. |
| 52 | `writer` | [`writer.md`](../agents/writer.md) | — | `/design-system`、`/team-audio`、`/team-combat`、`/team-level`、`/team-live-ops`、`/team-narrative`、`/team-polish`、`/team-qa`、`/team-release`、`/team-ui` | — | — | Writer of player-facing text — dialogue, lore entries, item and ability descriptions, environmental text. |

### 附录 C：全部 87 个 Workflows 路由清单

> 数据源：[`studio/catalog/workflows.json`](../studio/catalog/workflows.json)（与 [`studio/docs/workflow-skill-map.md`](../studio/docs/workflow-skill-map.md) 对齐）。任一路由均可执行 `node cli/agy-ue-studio.mjs route /<command>` 实时查询。

#### Onboarding & Navigation — 9 条

| Command | Tier | Owner | 协同 Agents | MCP 通道 | CLI `route` 示例 |
| --- | --- | --- | --- | --- | --- |
| `/adopt` | `studio` | `producer` | `producer` | — | `node cli/agy-ue-studio.mjs route /adopt` |
| `/help` | `studio` | `producer` | `producer` | — | `node cli/agy-ue-studio.mjs route /help` |
| `/lyra-bootstrap` | `studio` | `lead-programmer` | `gameplay-programmer`、`lead-programmer`、`network-programmer`、`ue-gas-specialist`、`ue-replication-specialist`、`ue-umg-specialist`、`ui-programmer`、`unreal-specialist` | — | `node cli/agy-ue-studio.mjs route /lyra-bootstrap` |
| `/onboard` | `studio` | `producer` | `producer` | — | `node cli/agy-ue-studio.mjs route /onboard` |
| `/project-stage-detect` | `studio` | `producer` | `producer` | — | `node cli/agy-ue-studio.mjs route /project-stage-detect` |
| `/settings` | `studio` | `devops-engineer` | `devops-engineer` | — | `node cli/agy-ue-studio.mjs route /settings` |
| `/setup-engine` | `studio` | `unreal-specialist` | `qa-tester`、`technical-artist`、`ue-blueprint-specialist`、`ue-replication-specialist`、`unreal-specialist` | `ue-mcp` | `node cli/agy-ue-studio.mjs route /setup-engine` |
| `/setup-mcp` | `studio` | `tools-programmer` | `tools-programmer` | `epic`、`ue-mcp`、`vibeue`、`blueprint-dump`、`anim-dump` | `node cli/agy-ue-studio.mjs route /setup-mcp` |
| `/start` | `studio` | `producer` | `producer` | — | `node cli/agy-ue-studio.mjs route /start` |

#### Game Design — 9 条

| Command | Tier | Owner | 协同 Agents | MCP 通道 | CLI `route` 示例 |
| --- | --- | --- | --- | --- | --- |
| `/balance-check` | `studio` | `game-designer` | `game-designer` | — | `node cli/agy-ue-studio.mjs route /balance-check` |
| `/brainstorm` | `studio` | `creative-director` | `art-director`、`creative-director`、`producer`、`technical-director` | — | `node cli/agy-ue-studio.mjs route /brainstorm` |
| `/consistency-check` | `studio` | `game-designer` | `game-designer` | — | `node cli/agy-ue-studio.mjs route /consistency-check` |
| `/design-review` | `studio` | `game-designer` | `ai-programmer`、`audio-director`、`creative-director`、`economy-designer`、`game-designer`、`gameplay-programmer`、`level-designer`、`narrative-director`、`network-programmer`、`performance-analyst`、`qa-lead`、`systems-designer`、`ui-programmer`、`unreal-specialist`、`ux-designer` | — | `node cli/agy-ue-studio.mjs route /design-review` |
| `/design-system` | `studio` | `game-designer` | `ai-programmer`、`art-director`、`audio-director`、`creative-director`、`economy-designer`、`engine-programmer`、`game-designer`、`gameplay-programmer`、`lead-programmer`、`level-designer`、`narrative-director`、`qa-lead`、`sound-designer`、`systems-designer`、`technical-artist`、`ui-programmer`、`ux-designer`、`world-builder`、`writer` | — | `node cli/agy-ue-studio.mjs route /design-system` |
| `/map-systems` | `studio` | `technical-director` | `creative-director`、`producer`、`technical-director` | — | `node cli/agy-ue-studio.mjs route /map-systems` |
| `/propagate-design-change` | `studio` | `technical-director` | `technical-director` | — | `node cli/agy-ue-studio.mjs route /propagate-design-change` |
| `/quick-design` | `studio` | `game-designer` | `game-designer` | — | `node cli/agy-ue-studio.mjs route /quick-design` |
| `/review-all-gdds` | `studio` | `game-designer` | `game-designer` | — | `node cli/agy-ue-studio.mjs route /review-all-gdds` |

#### Art & Assets — 3 条

| Command | Tier | Owner | 协同 Agents | MCP 通道 | CLI `route` 示例 |
| --- | --- | --- | --- | --- | --- |
| `/art-bible` | `studio` | `art-director` | `art-director`、`technical-artist`、`ux-designer` | — | `node cli/agy-ue-studio.mjs route /art-bible` |
| `/asset-audit` | `studio` | `technical-artist` | `technical-artist`、`technical-director`、`ue-asset-pipeline-specialist` | — | `node cli/agy-ue-studio.mjs route /asset-audit` |
| `/asset-spec` | `studio` | `art-director` | `art-director`、`technical-artist` | — | `node cli/agy-ue-studio.mjs route /asset-spec` |

#### UX & Interface — 2 条

| Command | Tier | Owner | 协同 Agents | MCP 通道 | CLI `route` 示例 |
| --- | --- | --- | --- | --- | --- |
| `/ux-design` | `studio` | `ux-designer` | `accessibility-specialist`、`art-director`、`game-designer`、`narrative-director`、`ui-programmer`、`ux-designer` | — | `node cli/agy-ue-studio.mjs route /ux-design` |
| `/ux-review` | `studio` | `ux-designer` | `art-director`、`ui-programmer`、`ux-designer` | — | `node cli/agy-ue-studio.mjs route /ux-review` |

#### Architecture — 8 条

| Command | Tier | Owner | 协同 Agents | MCP 通道 | CLI `route` 示例 |
| --- | --- | --- | --- | --- | --- |
| `/als-architect` | `studio` | `als-blueprint-architect` | `als-blueprint-architect`、`ue-animation-specialist`、`ue-blueprint-specialist` | — | `node cli/agy-ue-studio.mjs route /als-architect` |
| `/als-gasp-architect` | `studio` | `als-gasp-blueprint-architect` | `als-gasp-blueprint-architect`、`ue-animation-specialist`、`ue-blueprint-specialist` | — | `node cli/agy-ue-studio.mjs route /als-gasp-architect` |
| `/anim-architect` | `studio` | `anim-blueprint-architect` | `als-blueprint-architect`、`als-gasp-blueprint-architect`、`anim-blueprint-architect`、`gasp-blueprint-architect`、`ue-animation-specialist`、`ue-blueprint-specialist` | `animloco` | `node cli/agy-ue-studio.mjs route /anim-architect` |
| `/architecture-decision` | `studio` | `technical-director` | `technical-director`、`unreal-specialist` | — | `node cli/agy-ue-studio.mjs route /architecture-decision` |
| `/architecture-review` | `studio` | `technical-director` | `technical-director`、`unreal-specialist` | — | `node cli/agy-ue-studio.mjs route /architecture-review` |
| `/create-architecture` | `studio` | `technical-director` | `lead-programmer`、`technical-director` | — | `node cli/agy-ue-studio.mjs route /create-architecture` |
| `/create-control-manifest` | `studio` | `technical-director` | `technical-director` | — | `node cli/agy-ue-studio.mjs route /create-control-manifest` |
| `/gasp-architect` | `studio` | `gasp-blueprint-architect` | `gasp-blueprint-architect`、`ue-animation-specialist`、`ue-blueprint-specialist` | `animloco` | `node cli/agy-ue-studio.mjs route /gasp-architect` |

#### Stories & Sprints — 13 条

| Command | Tier | Owner | 协同 Agents | MCP 通道 | CLI `route` 示例 |
| --- | --- | --- | --- | --- | --- |
| `/content-audit` | `studio` | `producer` | `producer` | — | `node cli/agy-ue-studio.mjs route /content-audit` |
| `/create-epics` | `studio` | `producer` | `producer` | — | `node cli/agy-ue-studio.mjs route /create-epics` |
| `/create-stories` | `studio` | `qa-lead` | `qa-lead` | — | `node cli/agy-ue-studio.mjs route /create-stories` |
| `/dev-story` | `studio` | `lead-programmer` | `ai-programmer`、`engine-programmer`、`gameplay-programmer`、`lead-programmer`、`network-programmer`、`technical-artist`、`technical-director`、`tools-programmer`、`ue-animation-specialist`、`ue-asset-pipeline-specialist`、`ue-blueprint-specialist`、`ue-gas-specialist`、`ue-materials-specialist`、`ue-niagara-specialist`、`ue-pcg-specialist`、`ue-pipeline-plugin-specialist`、`ue-render-pipeline-specialist`、`ue-render-plugin-specialist`、`ue-replication-specialist`、`ue-umg-specialist`、`ui-programmer`、`unreal-specialist` | — | `node cli/agy-ue-studio.mjs route /dev-story` |
| `/estimate` | `studio` | `producer` | `producer` | — | `node cli/agy-ue-studio.mjs route /estimate` |
| `/gate-check` | `studio` | `producer` | `art-director`、`creative-director`、`game-designer`、`lead-programmer`、`producer`、`qa-lead`、`qa-tester`、`technical-director` | — | `node cli/agy-ue-studio.mjs route /gate-check` |
| `/milestone-review` | `studio` | `producer` | `producer` | — | `node cli/agy-ue-studio.mjs route /milestone-review` |
| `/retrospective` | `studio` | `producer` | `producer` | — | `node cli/agy-ue-studio.mjs route /retrospective` |
| `/scope-check` | `studio` | `producer` | `producer` | — | `node cli/agy-ue-studio.mjs route /scope-check` |
| `/sprint-plan` | `studio` | `producer` | `producer` | — | `node cli/agy-ue-studio.mjs route /sprint-plan` |
| `/sprint-status` | `studio` | `producer` | `producer` | — | `node cli/agy-ue-studio.mjs route /sprint-status` |
| `/story-done` | `studio` | `lead-programmer` | `lead-programmer`、`qa-lead` | — | `node cli/agy-ue-studio.mjs route /story-done` |
| `/story-readiness` | `studio` | `qa-lead` | `qa-lead` | — | `node cli/agy-ue-studio.mjs route /story-readiness` |

#### Code Quality — 5 条

| Command | Tier | Owner | 协同 Agents | MCP 通道 | CLI `route` 示例 |
| --- | --- | --- | --- | --- | --- |
| `/code-review` | `studio` | `lead-programmer` | `lead-programmer`、`qa-tester`、`ue-gas-specialist`、`unreal-specialist` | — | `node cli/agy-ue-studio.mjs route /code-review` |
| `/perf-profile` | `studio` | `performance-analyst` | `performance-analyst` | — | `node cli/agy-ue-studio.mjs route /perf-profile` |
| `/reverse-document` | `studio` | `lead-programmer` | `lead-programmer` | — | `node cli/agy-ue-studio.mjs route /reverse-document` |
| `/security-audit` | `studio` | `security-engineer` | `security-engineer` | — | `node cli/agy-ue-studio.mjs route /security-audit` |
| `/tech-debt` | `studio` | `lead-programmer` | `lead-programmer` | — | `node cli/agy-ue-studio.mjs route /tech-debt` |

#### QA & Testing — 11 条

| Command | Tier | Owner | 协同 Agents | MCP 通道 | CLI `route` 示例 |
| --- | --- | --- | --- | --- | --- |
| `/bug-report` | `studio` | `qa-lead` | `qa-lead` | — | `node cli/agy-ue-studio.mjs route /bug-report` |
| `/bug-triage` | `studio` | `qa-lead` | `qa-lead` | — | `node cli/agy-ue-studio.mjs route /bug-triage` |
| `/playtest-report` | `studio` | `creative-director` | `creative-director` | — | `node cli/agy-ue-studio.mjs route /playtest-report` |
| `/qa-plan` | `studio` | `qa-lead` | `qa-lead` | — | `node cli/agy-ue-studio.mjs route /qa-plan` |
| `/regression-suite` | `studio` | `qa-lead` | `qa-lead` | — | `node cli/agy-ue-studio.mjs route /regression-suite` |
| `/smoke-check` | `studio` | `qa-lead` | `qa-lead` | — | `node cli/agy-ue-studio.mjs route /smoke-check` |
| `/soak-test` | `studio` | `qa-lead` | `qa-lead` | — | `node cli/agy-ue-studio.mjs route /soak-test` |
| `/test-evidence-review` | `studio` | `qa-lead` | `qa-lead` | — | `node cli/agy-ue-studio.mjs route /test-evidence-review` |
| `/test-flakiness` | `studio` | `qa-lead` | `qa-lead` | — | `node cli/agy-ue-studio.mjs route /test-flakiness` |
| `/test-helpers` | `studio` | `qa-tester` | `qa-tester` | — | `node cli/agy-ue-studio.mjs route /test-helpers` |
| `/test-setup` | `studio` | `qa-tester` | `qa-tester` | — | `node cli/agy-ue-studio.mjs route /test-setup` |

#### Release & Live — 7 条

| Command | Tier | Owner | 协同 Agents | MCP 通道 | CLI `route` 示例 |
| --- | --- | --- | --- | --- | --- |
| `/changelog` | `studio` | `release-manager` | `release-manager` | — | `node cli/agy-ue-studio.mjs route /changelog` |
| `/day-one-patch` | `studio` | `release-manager` | `lead-programmer`、`qa-lead`、`qa-tester`、`release-manager` | — | `node cli/agy-ue-studio.mjs route /day-one-patch` |
| `/hotfix` | `studio` | `lead-programmer` | `lead-programmer`、`producer`、`qa-lead`、`qa-tester`、`technical-director` | — | `node cli/agy-ue-studio.mjs route /hotfix` |
| `/launch-checklist` | `studio` | `release-manager` | `release-manager` | — | `node cli/agy-ue-studio.mjs route /launch-checklist` |
| `/localize` | `studio` | `localization-lead` | `localization-lead` | — | `node cli/agy-ue-studio.mjs route /localize` |
| `/patch-notes` | `studio` | `release-manager` | `release-manager` | — | `node cli/agy-ue-studio.mjs route /patch-notes` |
| `/release-checklist` | `studio` | `release-manager` | `release-manager` | — | `node cli/agy-ue-studio.mjs route /release-checklist` |

#### Prototyping — 2 条

| Command | Tier | Owner | 协同 Agents | MCP 通道 | CLI `route` 示例 |
| --- | --- | --- | --- | --- | --- |
| `/prototype` | `studio` | `prototyper` | `creative-director`、`prototyper` | — | `node cli/agy-ue-studio.mjs route /prototype` |
| `/vertical-slice` | `studio` | `prototyper` | `creative-director`、`prototyper` | — | `node cli/agy-ue-studio.mjs route /vertical-slice` |

#### Team Orchestration — 9 条

| Command | Tier | Owner | 协同 Agents | MCP 通道 | CLI `route` 示例 |
| --- | --- | --- | --- | --- | --- |
| `/team-audio` | `studio` | `audio-director` | `accessibility-specialist`、`audio-director`、`gameplay-programmer`、`sound-designer`、`technical-artist`、`unreal-specialist`、`writer` | — | `node cli/agy-ue-studio.mjs route /team-audio` |
| `/team-combat` | `studio` | `game-designer` | `ai-programmer`、`game-designer`、`gameplay-programmer`、`qa-tester`、`sound-designer`、`technical-artist`、`ue-gas-specialist`、`unreal-specialist`、`writer` | — | `node cli/agy-ue-studio.mjs route /team-combat` |
| `/team-level` | `studio` | `level-designer` | `accessibility-specialist`、`art-director`、`level-designer`、`narrative-director`、`qa-tester`、`systems-designer`、`technical-artist`、`ue-pcg-specialist`、`world-builder`、`writer` | — | `node cli/agy-ue-studio.mjs route /team-level` |
| `/team-live-ops` | `studio` | `live-ops-designer` | `analytics-engineer`、`community-manager`、`economy-designer`、`live-ops-designer`、`narrative-director`、`writer` | — | `node cli/agy-ue-studio.mjs route /team-live-ops` |
| `/team-narrative` | `studio` | `narrative-director` | `art-director`、`level-designer`、`localization-lead`、`narrative-director`、`world-builder`、`writer` | — | `node cli/agy-ue-studio.mjs route /team-narrative` |
| `/team-polish` | `studio` | `performance-analyst` | `engine-programmer`、`performance-analyst`、`qa-tester`、`sound-designer`、`technical-artist`、`tools-programmer`、`ue-materials-specialist`、`ue-niagara-specialist`、`ue-render-pipeline-specialist`、`ue-render-plugin-specialist`、`writer` | — | `node cli/agy-ue-studio.mjs route /team-polish` |
| `/team-qa` | `studio` | `qa-lead` | `qa-lead`、`qa-tester`、`writer` | — | `node cli/agy-ue-studio.mjs route /team-qa` |
| `/team-release` | `studio` | `release-manager` | `analytics-engineer`、`community-manager`、`devops-engineer`、`localization-lead`、`network-programmer`、`performance-analyst`、`producer`、`qa-lead`、`release-manager`、`security-engineer`、`technical-director`、`ue-pipeline-plugin-specialist`、`writer` | — | `node cli/agy-ue-studio.mjs route /team-release` |
| `/team-ui` | `studio` | `ux-designer` | `accessibility-specialist`、`art-director`、`ue-umg-specialist`、`ui-programmer`、`ux-designer`、`writer` | — | `node cli/agy-ue-studio.mjs route /team-ui` |

#### Engine & Framework Tooling — 9 条

| Command | Tier | Owner | 协同 Agents | MCP 通道 | CLI `route` 示例 |
| --- | --- | --- | --- | --- | --- |
| `/agy-studio-cli` | `universal` | `tools-programmer` | — | `animloco` | `node cli/agy-ue-studio.mjs route /agy-studio-cli` |
| `/als-reconstruct` | `pipeline` | `als-reconstruction-engineer` | — | `als-agent-bridge` | `node cli/agy-ue-studio.mjs route /als-reconstruct` |
| `/blueprint-reader` | `universal` | `ue-blueprint-specialist` | — | `blueprint-reader` | `node cli/agy-ue-studio.mjs route /blueprint-reader` |
| `/learn-engine-api` | `pipeline` | `unreal-specialist` | — | — | `node cli/agy-ue-studio.mjs route /learn-engine-api` |
| `/skill-hunt` | `studio` | `tools-programmer` | `lead-programmer`、`tools-programmer` | — | `node cli/agy-ue-studio.mjs route /skill-hunt` |
| `/skill-improve` | `studio` | `tools-programmer` | `tools-programmer` | — | `node cli/agy-ue-studio.mjs route /skill-improve` |
| `/skill-test` | `studio` | `tools-programmer` | `tools-programmer` | — | `node cli/agy-ue-studio.mjs route /skill-test` |
| `/studio-doctor` | `studio` | `tools-programmer` | `tools-programmer` | `ue-mcp`、`anim-dump`、`blueprint-reader` | `node cli/agy-ue-studio.mjs route /studio-doctor` |
| `/studio-hot-update` | `universal` | `tools-programmer` | — | — | `node cli/agy-ue-studio.mjs route /studio-hot-update` |

### 附录 D：全部 20 个 Built-in Studio MCP 工具与 Resources / Prompts

> 由 [`mcp/agy-ue-studio-mcp.mjs`](../mcp/agy-ue-studio-mcp.mjs) 暴露，通过 `mcp_config.json` 自动注册（也可执行 `node cli/agy-ue-studio.mjs mcp serve` 或 `npm run mcp` 调试）。

| # | 工具名 | 必填参数 | 全部参数 | 功能说明 | 等价 CLI 命令 |
| ---: | --- | --- | --- | --- | --- |
| 1 | `studio_info` | — | — | Return AGY UE Studio plugin metadata, version, component counts, and bundled paths. | `node cli/agy-ue-studio.mjs status [--json]` |
| 2 | `studio_list_agents` | — | `filter`、`mcpChannel` | List or filter all 52 converted Unreal Engine 5 studio role agents. | `node cli/agy-ue-studio.mjs list agents [--filter <q>] [--json]` |
| 3 | `studio_get_agent` | `name` | `name` | Read the full AGY definition markdown for a specific studio agent. | 无直接子命令（读取 `agents/<name>.md`；可先用 `list agents` 定位） |
| 4 | `studio_list_skills` | — | `kind`、`filter`、`limit` | List or filter all 172 studio skills by kind (workflow, ue-knowledge, architecture, team, mcp, agy-ops) or keyword. | `node cli/agy-ue-studio.mjs list skills [--filter <q>] [--json]` |
| 5 | `studio_get_skill` | `name` | `name` | Read a skill SKILL.md and list its bundled supporting files. | 无直接子命令（读取 `skills/<name>/SKILL.md`；可先用 `list skills` 定位） |
| 6 | `studio_route_workflow` | `command` | `command` | Resolve owner agent, routed agents, tier, and MCP channels for any studio workflow command or /ue-* skill. | `node cli/agy-ue-studio.mjs route <command-or-skill> [--json]` |
| 7 | `studio_list_rules` | — | — | List rules/AGENTS.md and all 13 detailed domain rule files under studio/rules/. | `node cli/agy-ue-studio.mjs list rules [--json]` |
| 8 | `studio_get_rule` | `name` | `name` | Read a domain rule file (e.g., gameplay-code, engine-code, AGENTS). | 无直接子命令（读取 `rules/AGENTS.md` 或 `studio/rules/<name>.md`） |
| 9 | `studio_list_hooks` | — | — | List active native AGY lifecycle hooks (hooks.json), router, guards, and config resolver. | `node cli/agy-ue-studio.mjs list hooks [--json]` |
| 10 | `studio_list_mcp_channels` | — | — | List all 8 Unreal MCP channels, their setup commands, owning skills/agents, and VibeUE bundled skill count. | `node cli/agy-ue-studio.mjs list mcp-channels [--json]` / `list vibeue-skills` |
| 11 | `studio_animloco_catalog` | — | `module`、`className`、`tool`、`query` | Return the AST-extracted catalog of all AnimLoco Python MCP toolset modules, toolset classes, and @tool_call tools. | `node cli/agy-ue-studio.mjs list animloco-tools [--filter <mod>] [--class <cls>] [--tool <name>] [--json]` |
| 12 | `studio_animloco_cli` | `subcommand` | `subcommand`、`project`、`port`、`source`、`target`、`arch`、`mode`、`params`、`force`、`dryRun`、`run`、`requireColdBoot`、`skipExisting`、`allowNoAbParity`、`outPath`、`outDir`、`stagingRoot`、`extraArgs` | Safe wrapper around tools/anim-build/animloco_cli.py supporting status, export-raw, import-raw, build-clean-hub, audit-clean-hub, report-final, verify, reconstruct, and extend. Enforces isolated port range 8011..8029 (default 8017; port 8000 is strictly forbidden). | `node cli/agy-ue-studio.mjs animloco <status\|export-raw\|import-raw\|build-clean-hub\|audit-clean-hub\|report-final\|verify\|reconstruct\|extend> [...]` |
| 13 | `studio_search` | `query` | `query`、`limit` | Unified keyword search across agents, skills, workflows, rules, MCP channels, AnimLoco tools, and VibeUE skills. | `node cli/agy-ue-studio.mjs search <query> [--json]` |
| 14 | `studio_doctor` | — | — | Run live structural health checks on the agy-ue-studio plugin (manifests, agents, skills, hooks, MCP, 24KB rules cap). | `node cli/agy-ue-studio.mjs doctor [--strict\|--strict=false] [--json]` |
| 15 | `studio_validate_path_guard` | — | `command`、`writePath`、`readPath` | Test a file path or shell command against AGY UE Studio safety guards (.uasset/.umap, AnimLoco ports 8011..8029 default 8017, build flags, secrets). | 无独立子命令；由 `hooks/agy-hook-router.mjs` 在每次命令/读写前自动执行 |
| 16 | `studio_read_project_config` | `workspacePath` | `workspacePath` | Safely inspect a workspace directory for *.uproject, project.yaml, and redacted .mcp.json. | `node cli/agy-ue-studio.mjs config resolve` / `config validate` / `config code-root` |
| 17 | `studio_inspect_ue_plugin_catalog` | — | — | List bundled opt-in Unreal Engine plugins (AnimLoco, BlueprintDumpTool, VibeUE, ALSAgentBridge) and install commands. | `node cli/agy-ue-studio.mjs mcp setup status`（查看插件状态） |
| 18 | `studio_generate_ue_mcp_config` | `channel` | `channel`、`port` | Generate ready-to-paste AGY mcp_config.json snippets for Epic UE 5.8+, ue-mcp, AnimLoco (ports 8011..8029, default 8017, never 8000), or anim-dump. | 无直接生成子命令（`mcp setup epic\|ue-mcp\|animloco` 执行本地配置） |
| 19 | `studio_proxy_unreal_mcp` | `method` | `url`、`method`、`params`、`timeoutMs` | Forward a JSON-RPC MCP request (e.g., tools/list, tools/call) to a running live Unreal Engine Streamable-HTTP MCP endpoint. | 无直接子命令（由 MCP 客户端或 `tools/anim-build/run_editor.py` 调用 Streamable-HTTP `/mcp`） |
| 20 | `studio_check_update` | — | `channel` | Check GitHub Releases (stable) or the rolling update-feed branch (canary) for a newer agy-ue-studio version. | `node cli/agy-ue-studio.mjs update --check [--channel stable\|canary] [--json]` |

**内置 MCP Resources（6 个）**：

| URI | 名称 | MIME | 说明 |
| --- | --- | --- | --- |
| `studio://manifest` | Plugin Manifest | `application/json` | AGY UE Studio plugin.json |
| `studio://catalog/agents` | Agents Catalog | `application/json` | All 52 role agents metadata |
| `studio://catalog/skills` | Skills Catalog | `application/json` | All 172 skills metadata |
| `studio://catalog/workflows` | Workflows Catalog | `application/json` | All 87 command routes (84 studio workflows + 3 AGY-native ops) |
| `studio://catalog/mcp-channels` | UE MCP Channels | `application/json` | All 8 Unreal MCP channels |
| `studio://rules/agents` | Core Studio Rules | `text/markdown` | Always-on rules/AGENTS.md |

**内置 MCP Prompts（4 个）**：

| Prompt 名称 | 参数 | 说明 |
| --- | --- | --- |
| `ue-studio-start` | `projectPath` | Guided onboarding for an Unreal Engine 5 game project using AGY UE Studio. |
| `ue-feature-pipeline` | `feature*` | Plan, verify engine APIs, implement, and QA a UE5 Lyra/GAS gameplay feature. |
| `ue-anim-architect` | `target*` | Design and verify GASP / ALS / ALS-GASP Animation Blueprint architecture via AnimLoco. |
| `ue-studio-doctor` | — | Audit plugin health, agents, skills, hooks, and MCP wiring. |

### 附录 E：全部 8 个 UE MCP 通道

> 数据源：[`studio/catalog/mcp-channels.json`](../studio/catalog/mcp-channels.json)。

| # | 通道 ID | 匹配 Tokens | 安装 / 启用方式 | 覆盖 Skills | 负责 Agents |
| ---: | --- | --- | --- | --- | --- |
| 1 | `epic` | `unreal-mcp`、`ModelContextProtocol`、`call_tool`、`list_toolsets` | `bash tools/mcp/setup-mcp.sh epic` | `setup-mcp`、`ue5-mcp`、`ue-editor-tools`、`ue-gameplay-framework`、`ue-gasp-asset-migration`、`ue-gasp-rebuild`、`ue-k2node-custom-nodes`、`ue-lyra-interaction`、`ue-materials-rendering`、`ue-mcp-skill-sync`、`ue-module-build-system`、`ue-niagara-effects`、`ue-performance-optimization`、`ue-procedural-generation`、`ue-save-game-system`、`ue-sequencer-cinematics`、`ue-testing-debugging`、`ue-toolset-authoring`、`ue-ui-umg-slate` | `tools-programmer`、`unreal-specialist`、`ue-blueprint-specialist`、`ue-asset-pipeline-specialist` |
| 2 | `ue-mcp` | `ue-mcp[^-]` | `bash tools/mcp/setup-mcp.sh ue-mcp` | `setup-engine`、`setup-mcp`、`studio-doctor`、`ue5-mcp`、`ue-animation-system`、`ue-editor-tools`、`ue-niagara-effects`、`ue-testing-debugging` | `tools-programmer`、`unreal-specialist`、`ue-blueprint-specialist`、`technical-artist`、`ue-animation-specialist`、`ue-niagara-specialist`、`ue-asset-pipeline-specialist` |
| 3 | `vibeue` | `VibeUE` | `bash tools/mcp/setup-mcp.sh vibeue` (after `epic`) | `setup-mcp`、`ue5-mcp` | `tools-programmer`、`unreal-specialist` |
| 4 | `als-agent-bridge` | `ALSAgentBridge` | `tools/als-reconstruction/procedures/README.md` (bootstrap) | `als-reconstruct` | `als-reconstruction-engineer` |
| 5 | `blueprint-dump` | `BlueprintDumpTool` | `bash tools/mcp/setup-mcp.sh blueprint-dump` (copies `tools/unreal-plugins/BlueprintDumpTool`; console commands, reached by hand, by Epic's Python or by `anim-dump`) | `setup-mcp`、`ue5-mcp`、`ue-animation-system` | `ue-animation-specialist`、`ue-blueprint-specialist`、`tools-programmer` |
| 6 | `anim-dump` | `anim-dump`、`dump_chooser_table`、`DumpAnimBP` | `bash tools/mcp/setup-mcp.sh anim-dump` (after `blueprint-dump`; clones chongdashu/unreal-mcp at its pin and patches it — `tools/anim-dump/INSTALL.md`; opt-in, read-only, UNTESTED until its step 6) | `setup-mcp`、`studio-doctor`、`ue5-mcp`、`ue-animation-system`、`ue-gasp-motion-matching-data` | `ue-animation-specialist`、`ue-blueprint-specialist`、`tools-programmer` |
| 7 | `blueprint-reader` | `blueprint-reader`、`Blueprint Reader` | nothing to set up — offline, `tools/blueprint-reader/` | `blueprint-reader`、`studio-doctor`、`ue5-mcp`、`ue-uasset-forensics` | `ue-blueprint-specialist`、`tools-programmer` |
| 8 | `animloco` | `AnimLoco`、`animloco`、`AnimBuildRuntime`、`AnimBuildEditor`、`combat_combo_toolset`、`clean_room_toolset`、`AnimLocoCleanRoomTools` | `bash tools/mcp/setup-mcp.sh animloco --project <UPROJECT> --port 8017 (copy or junction)` | `agy-studio-cli`、`anim-architect`、`gasp-architect`、`ue5-mcp`、`ue-animation-system`、`ue-animation-transition-math`、`ue-gasp-animgraph-warping`、`ue-gasp-data-contracts`、`ue-gasp-motion-matching-data`、`ue-gasp-rebuild` | `anim-blueprint-architect`、`ue-animation-specialist`、`ue-blueprint-specialist` |

### 附录 F：全部 16 个 AnimLoco Toolset 模块 / 18 个注册类 / 151 个 `@tool_call` 工具

> 数据源：[`studio/catalog/animloco-tools.json`](../studio/catalog/animloco-tools.json)（schema v2，由 Python AST 从 `tools/unreal-plugins/AnimLoco/Content/Python/animloco/toolsets/*.py` 精确提取）。
>
> **精确计数与重名分布**：共 **16 个模块**、**18 个 `UToolsetDefinition` 注册类**、**151 个 `@toolset_registry.tool_call` 装饰器**、**149 个模块内唯一工具名**、**148 个全局唯一工具名**。

**重名工具精确清单（共 3 组导致 `151 → 149 → 148` 差异）**：

| 工具短名 | 重复范围 | 全部完整限定名（`module :: Class.tool`） |
| --- | --- | --- |
| `build_or_edit_control_rig` | 同模块跨类重名（导致 `151 → 149`） | `gasp_core_toolset` :: `AnimLocoBlueprintK2Tools.build_or_edit_control_rig`；`gasp_core_toolset` :: `AnimLocoControlRigTools.build_or_edit_control_rig` |
| `create_or_update_database` | 跨模块重名（导致 `149 → 148`） | `chooser_posesearch_toolset` :: `AnimLocoPoseSearchTools.create_or_update_database`；`gasp_core_toolset` :: `AnimLocoBlueprintK2Tools.create_or_update_database` |
| `dump_control_rig_graph` | 同模块跨类重名（导致 `151 → 149`） | `gasp_core_toolset` :: `AnimLocoBlueprintK2Tools.dump_control_rig_graph`；`gasp_core_toolset` :: `AnimLocoControlRigTools.dump_control_rig_graph` |

**18 个已注册 `UToolsetDefinition` 类一览**：`AnimLocoProjectTools`、`AnimLocoSkeletonAssetTools`、`AnimLocoMovementTools`、`AnimLocoChooserTools`、`AnimLocoPoseSearchTools`、`AnimLocoAnimGraphTools`、`AnimLocoLayeringTools`、`AnimLocoActionTools`、`AnimLocoVerifyTools`、`AnimLocoCombatComboTools`、`AnimLocoBlueprintK2Tools`、`AnimLocoControlRigTools`、`AnimLocoTraversalMontageTools`、`AnimLocoALSStateMachineTools`、`AnimLocoLinkedLayerTools`、`AnimLocoHybridOverlayTools`、`AnimLocoMoverGasTools`、`AnimLocoCleanRoomTools`

| 模块 | 注册类 | 装饰器数 / 模块唯一数 | 全量工具（`qualifiedName` + 参数） |
| --- | --- | ---: | --- |
| `actions_toolset` | `AnimLocoActionTools` | 5 / 5 | `AnimLocoActionTools.describe_montage`(montage_path)<br>`AnimLocoActionTools.inspect_traversal`(chooser_or_folder_path)<br>`AnimLocoActionTools.inspect_action_set`(action_set_path)<br>`AnimLocoActionTools.build_action_set`(package_path, asset_name, actions_json, dry_run, allowed_roots)<br>`AnimLocoActionTools.inject_gasp_continuous_action`(target_root, spec_json, dry_run) |
| `als_statemachine_toolset` | `AnimLocoALSStateMachineTools` | 21 / 21 | `AnimLocoALSStateMachineTools.list_state_machines`(abp_path)<br>`AnimLocoALSStateMachineTools.inspect_state_machine`(abp_path, state_machine_name)<br>`AnimLocoALSStateMachineTools.describe_anim_blueprint`(abp_path)<br>`AnimLocoALSStateMachineTools.probe_state_machine`(abp_path, state_machine_name)<br>`AnimLocoALSStateMachineTools.sample_sequence_curves`(anim_path, curve_names_json)<br>`AnimLocoALSStateMachineTools.get_transitions`(abp_path, state_machine_name, state_name)<br>`AnimLocoALSStateMachineTools.validate_state_machine`(abp_path, state_machine_name)<br>`AnimLocoALSStateMachineTools.build_state_machine`(abp_path, state_machine_name, spec_json, pos_x, pos_y, dry_run, allowed_roots)<br>`AnimLocoALSStateMachineTools.set_state_animation`(abp_path, state_machine_name, state_name, animation_path, loop, play_rate, dry_run, allowed_roots)<br>`AnimLocoALSStateMachineTools.set_transition_rule`(abp_path, state_machine_name, source_state, dest_state, rule_json, dry_run, allowed_roots)<br>`AnimLocoALSStateMachineTools.create_state_machine`(abp_path, state_machine_name, pos_x, pos_y, dry_run, graph_name)<br>`AnimLocoALSStateMachineTools.add_state_or_conduit_or_alias`(abp_path, state_machine_name, node_type, node_name, spec_json, dry_run)<br>`AnimLocoALSStateMachineTools.add_state_transition_and_rule`(abp_path, state_machine_name, source_state, dest_state, transition_json, dry_run)<br>`AnimLocoALSStateMachineTools.populate_state_pose_graph`(abp_path, state_machine_name, state_name, pose_graph_json, dry_run)<br>`AnimLocoALSStateMachineTools.configure_layered_bone_blend`(abp_path, graph_name, node_id, config_json, dry_run)<br>`AnimLocoALSStateMachineTools.configure_skeletal_control_and_curve_nodes`(abp_path, graph_name, config_json, dry_run)<br>`AnimLocoALSStateMachineTools.duplicate_and_author_anim_sequence`(source_sequence_path, package_path, asset_name, recipe_json, dry_run)<br>`AnimLocoALSStateMachineTools.create_or_update_curve_and_datatable`(package_path, asset_name, curves_json, datatable_json, dry_run)<br>`AnimLocoALSStateMachineTools.bake_kinematic_curves_and_sync_markers`(source_sequence_path, target_package_path, target_asset_name, stance, gait, is_overlay, is_turn_in_place, enable_transition, enable_foot_ik, hand_ik_l, hand_ik_r, layering_overrides_json, extra_curves_json, dry_run)<br>`AnimLocoALSStateMachineTools.bake_kinematic_curves_to_copy`(source_sequence_path, target_package_path, target_asset_name, stance, gait, is_overlay, enable_transition, dry_run)<br>`AnimLocoALSStateMachineTools.inject_als_state_extension`(abp_path, state_machine_name, extension_spec_json, dry_run) |
| `animgraph_toolset` | `AnimLocoAnimGraphTools` | 13 / 13 | `AnimLocoAnimGraphTools.dump_anim_blueprint`(abp_path, graph_filter, detail, max_value_length, offset, max_chars)<br>`AnimLocoAnimGraphTools.dump_blueprint_structured`(asset_path, mode, section_filter, offset, max_chars)<br>`AnimLocoAnimGraphTools.trace_pose_path`(abp_path, graph_name)<br>`AnimLocoAnimGraphTools.list_linked_layers`(abp_path)<br>`AnimLocoAnimGraphTools.dump_anim_layer_interface`(ali_path)<br>`AnimLocoAnimGraphTools.set_always_dynamic_properties`(abp_path, graph_name, node_id, property_names, dry_run, allowed_roots)<br>`AnimLocoAnimGraphTools.bind_pin_to_variable`(abp_path, graph_name, node_id, pin_name, variable_name, dry_run, allowed_roots)<br>`AnimLocoAnimGraphTools.set_cached_pose_and_add_use`(abp_path, graph_name, save_node_id, cache_name, add_use_x, add_use_y, dry_run, allowed_roots)<br>`AnimLocoAnimGraphTools.set_control_rig_class_on_node`(abp_path, graph_name, node_id, control_rig_class_path, dry_run, allowed_roots)<br>`AnimLocoAnimGraphTools.create_blend_space`(package_path, asset_name, skeleton_path, axis_x_json, axis_y_json, samples_json, interpolation_time, dry_run, allowed_roots)<br>`AnimLocoAnimGraphTools.inspect_blend_space`(blend_space_path)<br>`AnimLocoAnimGraphTools.inspect_state_machines`(abp_path, state_machine_filter)<br>`AnimLocoAnimGraphTools.describe_pins`(blueprint_path, graph_name, node_id) |
| `chooser_posesearch_toolset` | `AnimLocoChooserTools`、`AnimLocoPoseSearchTools` | 12 / 12 | `AnimLocoChooserTools.dump_chooser`(chooser_path, output_format, recursive, max_rows)<br>`AnimLocoChooserTools.evaluate_chooser`(chooser_path, context_values_json, evaluate_nested, stop_on_first_match)<br>`AnimLocoChooserTools.build_or_update_chooser`(package_path, asset_name, context_class_path, columns_json, rows_json, dry_run, allowed_roots, context_struct_path)<br>`AnimLocoChooserTools.create_chooser_with_struct`(package_path, asset_name, context_struct_path, columns_json, rows_json, dry_run, allowed_roots)<br>`AnimLocoPoseSearchTools.dump_schema`(schema_path)<br>`AnimLocoPoseSearchTools.dump_database`(database_path, detail)<br>`AnimLocoPoseSearchTools.probe_database`(database_path, asset_name_filter, top_n)<br>`AnimLocoPoseSearchTools.create_schema_from_profile`(package_path, asset_name, skeleton_path, sample_rate, dry_run, allowed_roots)<br>`AnimLocoPoseSearchTools.create_or_update_database`(package_path, asset_name, schema_path, entries_json, build_index, dry_run, allowed_roots)<br>`AnimLocoPoseSearchTools.add_schema_curve_channel`(schema_path, curve_name, weight, sample_time_offset, use_character_pose, normalization_group, dry_run, allowed_roots)<br>`AnimLocoPoseSearchTools.clear_schema_channels`(schema_path, channel_class_path, dry_run, allowed_roots)<br>`AnimLocoPoseSearchTools.describe_database_animations`(database_path) |
| `clean_room_toolset` | `AnimLocoCleanRoomTools` | 9 / 9 | `AnimLocoCleanRoomTools.create_clean_material`(package_path, asset_name, base_color_rgba_json, roughness, metallic, opacity, dry_run, allowed_roots)<br>`AnimLocoCleanRoomTools.create_synthetic_skeletal_asset`(spec_json, target_path, dry_run, allowed_roots)<br>`AnimLocoCleanRoomTools.create_or_update_anim_sequence`(spec_json, target_path, dry_run, allowed_roots)<br>`AnimLocoCleanRoomTools.import_raw_fbx_batch`(batch_json, target_path, dry_run, allowed_roots)<br>`AnimLocoCleanRoomTools.export_fbx_batch`(batch_json)<br>`AnimLocoCleanRoomTools.sanitize_raw_asset`(asset_path, dry_run, allowed_roots)<br>`AnimLocoCleanRoomTools.save_asset_package`(package_path, dry_run, allowed_roots)<br>`AnimLocoCleanRoomTools.retarget_anim_sequences_clean_room`(request_json, target_path, dry_run, allowed_roots)<br>`AnimLocoCleanRoomTools.create_physics_asset`(skeletal_mesh_path, target_asset_path, assign_to_mesh, min_bone_size, disable_collisions_by_default, dry_run, allowed_roots) |
| `combat_combo_toolset` | `AnimLocoCombatComboTools` | 2 / 2 | `AnimLocoCombatComboTools.ensure_combat_animgraph_slots`(anim_bp_path, fullbody_slot, upperbody_slot, spine_bone, dry_run, allowed_roots)<br>`AnimLocoCombatComboTools.build_combat_combo_assets`(combo_spec_json, output_folder, dry_run, allowed_roots) |
| `gasp_core_toolset` | `AnimLocoBlueprintK2Tools`、`AnimLocoControlRigTools` | 28 / 26 | `AnimLocoBlueprintK2Tools.create_blueprint_asset`(package_path, asset_name, blueprint_type, parent_class_path, skeleton_path, dry_run, allowed_roots)<br>`AnimLocoBlueprintK2Tools.manage_blueprint_variables`(asset_path, variables_json, remove_names_json, dry_run, allowed_roots)<br>`AnimLocoBlueprintK2Tools.manage_scs_components`(asset_path, components_json, dry_run, allowed_roots)<br>`AnimLocoBlueprintK2Tools.create_or_get_function_graph`(asset_path, graph_name, graph_type, parent_graph, override, dry_run, allowed_roots)<br>`AnimLocoBlueprintK2Tools.spawn_and_wire_k2_nodes`(asset_path, graph_name, nodes_json, links_json, dry_run, allowed_roots)<br>`AnimLocoBlueprintK2Tools.create_anim_graph_node`(asset_path, graph_name, node_type, node_id, x, y, properties_json, dry_run, allowed_roots)<br>`AnimLocoBlueprintK2Tools.wire_anim_graph_pins`(asset_path, graph_name, links_json, dry_run, allowed_roots)<br>`AnimLocoBlueprintK2Tools.set_anim_node_properties`(asset_path, graph_name, node_id, properties_json, pin_defaults_json, dry_run, allowed_roots)<br>`AnimLocoBlueprintK2Tools.author_blend_stack_sample_graph`(asset_path, graph_name, node_id, sample_graph_json, dry_run, allowed_roots)<br>`AnimLocoBlueprintK2Tools.bind_property_access_on_node`(asset_path, graph_name, node_id, bindings_json, dry_run, allowed_roots)<br>`AnimLocoBlueprintK2Tools.dump_property_access_bindings`(asset_path, graph_name, node_id)<br>`AnimLocoBlueprintK2Tools.author_pose_search_schema_channels`(package_path, asset_name, skeleton_path, channels_json, sample_rate, trajectory_weight, dry_run, allowed_roots)<br>`AnimLocoBlueprintK2Tools.create_or_update_normalization_set`(package_path, asset_name, databases_json, dry_run, allowed_roots)<br>`AnimLocoBlueprintK2Tools.create_or_update_database`(package_path, asset_name, schema_path, entries_json, continuing_pose_cost_bias, base_cost_bias, looping_cost_bias, pose_search_mode, tags_json, build_index, dry_run, allowed_roots)<br>`AnimLocoBlueprintK2Tools.dump_control_rig_graph`(control_rig_path, graph_name)<br>`AnimLocoBlueprintK2Tools.build_or_edit_control_rig`(control_rig_path, skeleton_path, construction_nodes_json, forward_solve_nodes_json, links_json, pin_defaults_json, proxy_bones_json, reference_rig, compile, save, dry_run, allowed_roots)<br>`AnimLocoBlueprintK2Tools.set_anim_node_function_binding`(asset_path, graph_name, node_id, binding_slot, function_name, dry_run, allowed_roots)<br>`AnimLocoBlueprintK2Tools.bind_property_access_path`(asset_path, graph_name, node_id, property_name, property_path, is_function, is_promotion, dry_run, allowed_roots)<br>`AnimLocoBlueprintK2Tools.add_input_key_event_node`(asset_path, key, graph_name, x, y, consume_input, override_parent, dry_run, allowed_roots)<br>`AnimLocoBlueprintK2Tools.get_node_bound_graph_info`(asset_path, graph_name, node_id)<br>`AnimLocoBlueprintK2Tools.add_k2_call_function_node`(asset_path, graph_name, class_path, function_name, x, y, pin_defaults_json, dry_run, allowed_roots)<br>`AnimLocoBlueprintK2Tools.add_k2_variable_node`(asset_path, graph_name, variable, is_set, class_path, x, y, pin_defaults_json, dry_run, allowed_roots)<br>`AnimLocoBlueprintK2Tools.split_k2_pin`(asset_path, graph_name, node_id, pin_name, dry_run, allowed_roots)<br>`AnimLocoBlueprintK2Tools.add_k2_break_struct_node`(asset_path, graph_name, struct_path, x, y, dry_run, allowed_roots)<br>`AnimLocoBlueprintK2Tools.configure_k2_function_signature`(asset_path, graph_name, thread_safe, pure, const_function, param_flags_json, dry_run, allowed_roots)<br>`AnimLocoBlueprintK2Tools.set_anim_node_tag`(asset_path, graph_name, node_id, tag, dry_run, allowed_roots)<br>`AnimLocoControlRigTools.dump_control_rig_graph`(control_rig_path, graph_name)<br>`AnimLocoControlRigTools.build_or_edit_control_rig`(control_rig_path, skeleton_path, construction_nodes_json, forward_solve_nodes_json, links_json, pin_defaults_json, proxy_bones_json, reference_rig, compile, save, dry_run, allowed_roots) |
| `hybrid_overlay_toolset` | `AnimLocoHybridOverlayTools` | 5 / 5 | `AnimLocoHybridOverlayTools.create_child_anim_blueprint_and_override_assets`(parent_abp_path, child_package_path, child_name, overrides_json, dry_run, allowed_roots)<br>`AnimLocoHybridOverlayTools.dump_anim_blueprint_asset_overrides`(abp_path)<br>`AnimLocoHybridOverlayTools.bake_inferred_layering_curves_to_copy`(skeleton_path, source_anim_path, base_anim_path, output_folder, output_name, sample_time, dry_run, allowed_roots)<br>`AnimLocoHybridOverlayTools.build_native_layer_blending_abp`(skeleton_path, package_path, asset_name, profile_json, dry_run, allowed_roots)<br>`AnimLocoHybridOverlayTools.build_overlay_pose_abp_from_set`(parent_abp_path, package_path, asset_name, overlay_set_json, dry_run, allowed_roots) |
| `layering_toolset` | `AnimLocoLayeringTools` | 5 / 5 | `AnimLocoLayeringTools.inspect_layering`(asset_path)<br>`AnimLocoLayeringTools.check_leg_isolation`(overlay_anim_paths)<br>`AnimLocoLayeringTools.list_overlay_states`(roots)<br>`AnimLocoLayeringTools.configure_layering_node`(abp_path, graph_name, node_id, skeleton_path, overlay_anim_path, base_anim_path, overlay_time, base_time, dry_run, allowed_roots)<br>`AnimLocoLayeringTools.infer_overlay_weights`(skeleton_path, overlay_anim_path, base_anim_path, overlay_time, base_time) |
| `linked_layer_toolset` | `AnimLocoLinkedLayerTools` | 7 / 7 | `AnimLocoLinkedLayerTools.create_anim_layer_interface`(package_path, asset_name, layer_signatures_json, dry_run, allowed_roots)<br>`AnimLocoLinkedLayerTools.implement_anim_layer_interface`(target_abp_path, interface_path, dry_run, allowed_roots, layer_graphs_json)<br>`AnimLocoLinkedLayerTools.add_and_bind_linked_anim_node`(abp_path, graph_name, node_kind, interface_path, layer_name, instance_class_path, pin_bindings_json, dynamic_switch, dry_run, allowed_roots, dynamic_switch_json)<br>`AnimLocoLinkedLayerTools.create_anim_blueprint`(package_path, asset_name, skeleton_path, parent_class_path, dry_run, allowed_roots)<br>`AnimLocoLinkedLayerTools.list_gameplay_tags`(prefix)<br>`AnimLocoLinkedLayerTools.configure_gameplay_tag_pins`(abp_path, graph_name, node_id, pin_values_json, dry_run, allowed_roots)<br>`AnimLocoLinkedLayerTools.create_or_update_data_asset`(package_path, asset_name, class_path, properties_json, dry_run, allowed_roots) |
| `movement_toolset` | `AnimLocoMovementTools` | 5 / 5 | `AnimLocoMovementTools.inspect_character_movement`(character_bp_path)<br>`AnimLocoMovementTools.inspect_mover_modes`(roots)<br>`AnimLocoMovementTools.get_trajectory_source`(character_or_abp_path)<br>`AnimLocoMovementTools.set_cmc_movement_params`(character_bp_path, params_json, dry_run, allowed_roots)<br>`AnimLocoMovementTools.compare_cmc_and_mover`(cmc_character_bp_path, mover_character_bp_path) |
| `mover_gas_toolset` | `AnimLocoMoverGasTools` | 5 / 5 | `AnimLocoMoverGasTools.configure_mover_component`(character_bp_path, movement_modes_json, shared_settings_json, starting_movement_mode, dry_run, allowed_roots)<br>`AnimLocoMoverGasTools.create_mover_mode_or_transition_blueprint`(package_path, asset_name, parent_class_path, graph_spec_json, dry_run, allowed_roots)<br>`AnimLocoMoverGasTools.create_gameplay_ability_blueprint`(package_path, asset_name, parent_class_path, ability_config_json, dry_run, allowed_roots)<br>`AnimLocoMoverGasTools.spawn_latent_task_node`(ability_bp_path, graph_name, task_class_path, node_title, x, y, delegate_links_json, dry_run, allowed_roots)<br>`AnimLocoMoverGasTools.resolve_reflected_class_path`(candidate_class_path) |
| `project_toolset` | `AnimLocoProjectTools` | 7 / 7 | `AnimLocoProjectTools.detect_architecture`(roots)<br>`AnimLocoProjectTools.get_state_contract`(roots)<br>`AnimLocoProjectTools.map_across_architectures`(concept)<br>`AnimLocoProjectTools.asset_census`(roots)<br>`AnimLocoProjectTools.dependency_graph`(package_path, max_depth)<br>`AnimLocoProjectTools.audit_dirty_packages`(allowed_roots)<br>`AnimLocoProjectTools.audit_clean_room_purity`(raw_root, check_outside_animbuild) |
| `skeleton_assets_toolset` | `AnimLocoSkeletonAssetTools` | 5 / 5 | `AnimLocoSkeletonAssetTools.profile_skeleton`(skeleton_path)<br>`AnimLocoSkeletonAssetTools.describe_anim`(anim_path, sample_key_bones)<br>`AnimLocoSkeletonAssetTools.classify_anims_in_folder`(folder_path, max_clips, capabilities_needed)<br>`AnimLocoSkeletonAssetTools.coverage_report`(folder_path, target_l3, capabilities_needed, max_clips)<br>`AnimLocoSkeletonAssetTools.synthesize_creature_test_pack`(species, package_root, dry_run) |
| `traversal_toolset` | `AnimLocoTraversalMontageTools` | 10 / 10 | `AnimLocoTraversalMontageTools.dump_anim_notifies_detailed`(animation_path)<br>`AnimLocoTraversalMontageTools.create_or_update_montage_full`(package_path, asset_name, source_animation_path, slot_name, blend_in_time, blend_out_time, section_name, notifies_json, dry_run, allowed_roots)<br>`AnimLocoTraversalMontageTools.manage_anim_notifies`(montage_path, notifies_json, track_name, replace_track, dry_run, allowed_roots)<br>`AnimLocoTraversalMontageTools.build_output_enum_chooser`(package_path, asset_name, context_class_path, property_name, enum_path, rows_json, dry_run, allowed_roots)<br>`AnimLocoTraversalMontageTools.build_input_enum_chooser`(package_path, asset_name, context_struct_path, property_name, enum_path, rows_json, dry_run, allowed_roots)<br>`AnimLocoTraversalMontageTools.create_user_defined_enum`(package_path, asset_name, values_json, dry_run, allowed_roots)<br>`AnimLocoTraversalMontageTools.create_user_defined_struct`(package_path, asset_name, properties_json, dry_run, allowed_roots)<br>`AnimLocoTraversalMontageTools.build_traversal_trace_function`(blueprint_path, function_name, spec_json, dry_run, allowed_roots)<br>`AnimLocoTraversalMontageTools.add_traversal_notify_states`(animation_asset_path, notify_specs_json, track_name, replace_track, dry_run, allowed_roots)<br>`AnimLocoTraversalMontageTools.evaluate_traversal_chooser`(chooser_path, parkour_action, gait, obstacle_height, obstacle_depth, speed) |
| `verify_toolset` | `AnimLocoVerifyTools` | 12 / 12 | `AnimLocoVerifyTools.compile_and_report`(asset_paths)<br>`AnimLocoVerifyTools.simulate_pie_input`(key_name, event_type, amount)<br>`AnimLocoVerifyTools.judge_pie_recording`(track_json_path, profile_json_path, check_continuity)<br>`AnimLocoVerifyTools.diff_against_distill_golden`(asset_path, distill_project_dir)<br>`AnimLocoVerifyTools.audit_project_health`(roots)<br>`AnimLocoVerifyTools.audit_zero_crutches`(generated_root)<br>`AnimLocoVerifyTools.compile_all_project_blueprints`(roots)<br>`AnimLocoVerifyTools.audit_dependency_firewall`(generated_root)<br>`AnimLocoVerifyTools.audit_cold_boot_log`(log_path)<br>`AnimLocoVerifyTools.simulate_mouse_delta`(delta_x, delta_y, player_index)<br>`AnimLocoVerifyTools.inject_key`(key_name, pressed, player_index)<br>`AnimLocoVerifyTools.set_play_net_mode`(net_mode, num_clients) |

### 附录 G：全部 1 + 13 条 Rules 与 7 条 Native Hooks + 安全守卫摘要

#### G.1 Rules（常驻 1 条 + 按需领域规则 13 条）

| # | 名称 | 文件路径 | 字节数 | 适用范围 / Globs |
| ---: | --- | --- | ---: | --- |
| 0 | `AGENTS`（常驻） | [`rules/AGENTS.md`](../rules/AGENTS.md) | 7011 / 24000 | 全局常驻（AGY 硬上限 24 KB） |
| 1 | `agent-memory` — Agent Memory Rules | [`studio/rules/agent-memory.md`](../studio/rules/agent-memory.md) | 3096 | `production/agent-memory/**` |
| 2 | `ai-code` — AI Code Rules | [`studio/rules/ai-code.md`](../studio/rules/ai-code.md) | 830 | `Source/**/AI/**`、`Plugins/*/Source/**/AI/**`、`Source/**/Behavior/**`、`Plugins/*/Source/**/Behavior/**` |
| 3 | `data-files` — Data File Rules | [`studio/rules/data-files.md`](../studio/rules/data-files.md) | 2120 | `assets/data/**/*.json`、`Content/**/{Data,data}/**/*.json` |
| 4 | `design-docs` — Design Document Rules | [`studio/rules/design-docs.md`](../studio/rules/design-docs.md) | 2201 | `design/gdd/**` |
| 5 | `engine-code` — Engine Code Rules | [`studio/rules/engine-code.md`](../studio/rules/engine-code.md) | 1660 | `Source/**/Core/**`、`Plugins/*/Source/**/Core/**`、`Source/**/*.Build.cs`、`Source/**/*.Target.cs`、`Plugins/*/Source/**/*.Build.cs` |
| 6 | `gameplay-code` — Gameplay Code Rules | [`studio/rules/gameplay-code.md`](../studio/rules/gameplay-code.md) | 1776 | `Source/**/Gameplay/**`、`Source/**/Abilities/**`、`Source/**/Attributes/**`、`Source/**/GameplayEffects/**`、`Source/**/GameplayTags/**`、`Source/**/Characters/**`、`Source/**/Player/**`、`Source/**/Weapons/**`、`Source/**/Movement/**`、`Source/**/AnimNotifies/**`、`Plugins/*/Source/**/Gameplay/**`、`Plugins/*/Source/**/Abilities/**`、`Plugins/*/Source/**/Attributes/**`、`Plugins/*/Source/**/GameplayEffects/**`、`Plugins/*/Source/**/GameplayTags/**`、`Plugins/*/Source/**/Characters/**`、`Plugins/*/Source/**/Player/**`、`Plugins/*/Source/**/Weapons/**`、`Plugins/*/Source/**/Movement/**`、`Plugins/*/Source/**/AnimNotifies/**` |
| 7 | `narrative` — Narrative Rules | [`studio/rules/narrative.md`](../studio/rules/narrative.md) | 755 | `design/narrative/**` |
| 8 | `network-code` — Network Code Rules | [`studio/rules/network-code.md`](../studio/rules/network-code.md) | 920 | `Source/**/Net/**`、`Source/**/Networking/**`、`Source/**/Online/**`、`Plugins/*/Source/**/Networking/**`、`Source/**/Replication/**`、`Plugins/*/Source/**/Replication/**` |
| 9 | `prototype-code` — Prototype Code Standards (Relaxed) | [`studio/rules/prototype-code.md`](../studio/rules/prototype-code.md) | 1551 | `prototypes/**` |
| 10 | `shader-code` — Shader Code Standards | [`studio/rules/shader-code.md`](../studio/rules/shader-code.md) | 2447 | `assets/shaders/**`、`Shaders/**`、`Plugins/*/Shaders/**`、`**/*.{usf,ush}` |
| 11 | `skill-authoring` — Skill and Gate Authoring | [`studio/rules/skill-authoring.md`](../studio/rules/skill-authoring.md) | 4292 | `skills/**`、`agents/**` |
| 12 | `test-standards` — Test Standards | [`studio/rules/test-standards.md`](../studio/rules/test-standards.md) | 3245 | `tests/**`、`Source/*Tests/**` |
| 13 | `ui-code` — UI Code Rules | [`studio/rules/ui-code.md`](../studio/rules/ui-code.md) | 837 | `Source/**/UI/**`、`Plugins/*/Source/**/UI/**`、`Source/**/Widgets/**`、`Plugins/*/Source/**/Widgets/**`、`Source/**/HUD/**`、`Plugins/*/Source/**/HUD/**` |

#### G.2 Native Hooks（[`hooks.json`](../hooks.json) 共 7 条注册）

| # | 分组 | AGY 生命周期事件 | Matcher | 执行命令 | 超时(s) |
| ---: | --- | --- | --- | --- | ---: |
| 1 | `agy-ue-studio-session` | `SessionStart` | — | `node hooks/agy-hook-router.mjs session-start` | 10 |
| 2 | `agy-ue-studio-session` | `PreInvocation` | — | `node hooks/agy-hook-router.mjs pre-invocation` | 5 |
| 3 | `agy-ue-studio-session` | `Stop` | — | `node hooks/agy-hook-router.mjs stop` | 5 |
| 4 | `agy-ue-studio-guards` | `PreToolUse` | `run_command` | `node hooks/agy-hook-router.mjs pre-command` | 10 |
| 5 | `agy-ue-studio-guards` | `PreToolUse` | `write_file\|edit_file\|write_to_file\|replace_file_content` | `node hooks/agy-hook-router.mjs pre-write` | 10 |
| 6 | `agy-ue-studio-guards` | `PreToolUse` | `read_file\|view_file` | `node hooks/agy-hook-router.mjs pre-read` | 10 |
| 7 | `agy-ue-studio-guards` | `PostToolUse` | `write_file\|edit_file\|write_to_file\|replace_file_content` | `node hooks/agy-hook-router.mjs post-write` | 10 |

#### G.3 安全守卫规则摘要（[`hooks/lib/guards.mjs`](../hooks/lib/guards.mjs)）

| 生命周期模式 | 规则 / 函数 | 决策 | 说明 |
| --- | --- | --- | --- |
| `pre-command` | `ue-binary-asset-shell-guard` | `deny` | 拦截 shell 直接修改/删除 `.uasset` / `.umap` 二进制包 |
| `pre-command` / `pre-write` / `pre-read` | `protected-agy-config-guard` / `protected-agy-config-read-guard` | `deny` | 严禁读写 `~/.gemini/config/config.json` |
| `pre-command` | `animloco-port-isolation` | `deny` | AnimLoco 命令行、`run_editor.py --url` 与环境变量强制 `8011..8029`（默认 `8017`，严禁 `8000`），拦截重复或缩写 `--p`/`--po`/`--por`/`-port`/`--u`/`--ur`/`-url` |
| `pre-command` | `animloco-build-flags` | `deny` | 涉及 `AnimBuild`/`AnimLoco` 的 UBT/RunUAT 构建必须含 `-Module=AnimBuildRuntime`、`-Module=AnimBuildEditor`、`-WaitMutex`、`-NoHotReloadFromIDE` |
| `pre-command` | `animloco-safe-stop` | `deny` | 拦截宽泛终止 `UnrealEditor`，仅放行精确匹配唯一 `-ModelContextProtocolPort=<8011..8029>` 的停机命令 |
| `pre-command` | `git-force-push-main` | `force_ask` | 强推 `main`/`master` 需强制确认 |
| `pre-command` | `git-force-push` / `git-no-verify` / `git-destructive-reset` | `ask` | 确认 `--force`、`--force-with-lease`、`--no-verify`、`reset --hard`、`clean -fd`、`checkout -- .` |
| `pre-command` | `git-release-action` / `git-protected-branch-push` | `ask` | 确认 `git tag`（写入）、`git merge`、`gh release`、`butler push`、`steamcmd +run_app_build` 与受保护分支推送 |
| `pre-command` | `commit-invalid-data-json` / `commit-validation-warnings` | `deny` / 提醒 | 阻塞 `(assets\|Content)/**/Data/*.json` 语法错误；提示缺失 GDD 必需章节、硬编码数值与无主 TODO |
| `pre-write` | `ue-binary-asset-write-guard` / `secret-content-guard` | `deny` | 硬拦截编辑 `.uasset`/`.umap` 以及写入高置信度密钥/API Token/私钥 |
| `pre-write` | `sensitive-file-write-guard` / `never-overwrite-guard` | `ask` | 确认写入 `.env`/`.pem`/`.key`（放行 `.env.example`）与禁止覆盖文件（`EPIC.md`、`tech-debt-register.md`、`docs/engine-reference/` 等） |
| `pre-write` | `registry-append-only-guard` / `registry-status-guard` | `ask` | 保护 `design/registry/entities.yaml` 与 `docs/architecture/tr-registry.yaml` 只追加及状态枚举 |
| `pre-write` | `config-yaml-tab-guard` / `config-duplicate-key-guard` / `config-enum-guard` / `config-not-local-guard` | `ask` | 校验 `project.yaml`/`project.local.yaml` TAB 缩进、重复键、枚举值与 `notLocal` 键 |
| `pre-write` | `localization-freeze-guard` | `ask` | 本地化冻结激活时确认修改 `assets/data/strings/` |
| `pre-write` | `write-advisory-warnings` | 提醒 | `prototypes/` 标头与跨界导入防火墙、Subagent 写越界提醒 |
| `pre-read` | `sensitive-file-read-guard` / `large-doc-unbounded-read` | `ask` / `deny` | 确认读取密钥文件；超过 `features.read_guard_kb`（默认 40 KB）的大型设计/架构/会话文档须带 `StartLine`/`EndLine` 分段读取 |
| `post-write` | `evaluatePostWrite` | 提醒 + 审计 | 校验 `(assets\|Content)/**/Data/*.json` 语法、提示 `assets/*` 小写命名规范、编辑 `skills/*` 后提示 `/skill-test static <name>`，写入 `PLUGIN_DATA/logs/hooks.jsonl` |
| `session-start` / `pre-invocation` / `stop` | 会话状态与缺口检查 | 上下文注入 / 放行 | 注入分支、配置错误、MCP 就绪状态、阶段/文档漂移、`active.md` 检查点预览（`pre-invocation` 仅 `invocationNum===0` 防刷屏）；`stop` 按 SHA-256 去重归档至 `production/session-logs/session-log.md` |

### 附录 H：39 个 VibeUE Content Skills 与 85 条 `ue-skill-map` 索引

**VibeUE Content Skills（39 个，源码位于 `tools/unreal-plugins/VibeUE/Content/Skills/`，可经 `node cli/agy-ue-studio.mjs list vibeue-skills` 过滤检索）**：

| # | Skill | # | Skill | # | Skill |
| ---: | --- | ---: | --- | ---: | --- |
| 1 | `animation-blueprint` | 2 | `animation-editing` | 3 | `animation-montage` |
| 4 | `animsequence` | 5 | `asset-management` | 6 | `behavior-trees` |
| 7 | `blueprint-graphs` | 8 | `blueprints` | 9 | `bulk-maintenance` |
| 10 | `customizable-object` | 11 | `engine-settings` | 12 | `enhanced-input` |
| 13 | `enum-struct` | 14 | `fab` | 15 | `foliage` |
| 16 | `frame-rate` | 17 | `gameplay-tags` | 18 | `gas` |
| 19 | `landscape` | 20 | `landscape-auto-material` | 21 | `landscape-materials` |
| 22 | `level-actors` | 23 | `map-blockout` | 24 | `materials` |
| 25 | `metasounds` | 26 | `niagara-emitters` | 27 | `niagara-systems` |
| 28 | `pcg` | 29 | `pie-testing` | 30 | `profiling` |
| 31 | `project-settings` | 32 | `skeleton` | 33 | `sound-cues` |
| 34 | `state-trees` | 35 | `terrain-data` | 36 | `umg-widgets` |
| 37 | `uv-mapping` | 38 | `vibeue` | 39 | `viewport` |

**权威机器可读目录与人工路由文档速查链接**：

- [`studio/catalog/vibeue-skills.json`](../studio/catalog/vibeue-skills.json) — 39 个 VibeUE Content Skills 列表
- [`studio/catalog/ue-skill-map.json`](../studio/catalog/ue-skill-map.json) — 85 条 UE5 领域知识 Skill 路由数据（均已在附录 A 中完整列出）
- [`studio/docs/ue-skill-map.md`](../studio/docs/ue-skill-map.md) — UE5 知识 Skill 分层与选择规则全文
- [`studio/docs/workflow-skill-map.md`](../studio/docs/workflow-skill-map.md) — 工作流路由权威表
- [`studio/docs/code-pipeline.md`](../studio/docs/code-pipeline.md) — Code Pipeline v2（Inception → Architecture → Plan → Dispatch → Implement → Verify）与 Lyra 基座
- [`tools/anim-build/README.md`](../tools/anim-build/README.md) — AnimLoco / Snapshot v4 蒸馏与 Clean-Hub 验收细则
- [`tools/mcp/README.md`](../tools/mcp/README.md) — UE MCP 各通道本地安装与离线检查说明

---

## 5. 反馈与迭代

欢迎在使用本 CLI、MCP 通道或 AnimLoco / Snapshot v4 流水线时反馈问题与建议，方便作者持续调整和迭代：

- **提交或浏览反馈**：[GitHub Issues](https://github.com/AdaSeraph/agy-ue-studio/issues) · [选择 Issue 模板新建](https://github.com/AdaSeraph/agy-ue-studio/issues/new/choose)
- **模板与贡献指南**：[Bug 报告模板](../.github/ISSUE_TEMPLATE/bug_report.md) · [功能建议模板](../.github/ISSUE_TEMPLATE/feature_request.md) · [CONTRIBUTING.md](../CONTRIBUTING.md)
- **建议附带信息**：插件版本（`node cli/agy-ue-studio.mjs version`）、操作系统 / Shell、UE 版本（如适用）、`node cli/agy-ue-studio.mjs doctor --strict` 输出以及最小复现命令与报错日志（请勿附带密钥或私有项目资产）。
