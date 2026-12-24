---
name: studio-doctor
description: "Repo-wide health check of the agent layer: skill format, portability, dead paths, engine pin, hooks, index, knowledge routing and command wiring (skill↔agent↔MCP) drift. Triggers on doctor, health check, diagnose, skill not loading, dead path, drift. 中文触发：体检/自检/诊断/全库检查/skill 加载不了/死链/漂移。Single skill → /skill-test."
---

> **AGY Skill Meta** — Arguments: `[all | structure | conventions | deadpaths | format | engine | hooks | index | routing | wiring | autoinvoke | lyra]` | Portability: `studio` | Source model hint: `haiku` | Version: `1.0.0` | Risk: `safe` | Source tool scope: `Read, Glob, Grep, Bash, Edit, Agent`

# Studio Doctor — agent 层体检

上百条 skill、十几个 hook、几十个 agent 定义、一条引擎路径。这些东西**坏掉的时候不报错**——
skill 加载不到只是"没被用上"，死链只是让 agent 白跑一次工具调用，hook 没接上只是静默不执行。
**本 skill 是唯一会主动去看它们还在不在的东西。**

它不是 lint。它查的是**这一层的连接是否还成立**，而不是文本好不好看。

> **实测佐证（2026-08-09，首次运行）**：跑出 3 个 FAIL，全部指向同一个真 bug ——
> `ue-common-user-online` 的 `SKILL.md` 嵌在 `skills/ue-common-user-online/ue-common-user-online/`，
> 深了一层。Skill 工具按目录解析，**这条 skill 在磁盘上看着好好的，实际从未被加载过**。
> 修好后它立刻出现在可用列表里。这个 bug 靠读代码永远发现不了。

## Activation / 何时用

- **Mandatory** —— 用 `/skill-hunt` 吸收任何外部 skill 之后（外来约定就是从这里进来的）
- **Mandatory** —— 换机器、换引擎路径、或引擎升版之后
- Trigger —— 「某条 skill 好像没生效 / 没被路由到」
- Trigger —— 批量改过 `skills/` 或 `hooks/legacy-bash/` 之后
- Trigger —— 定期（每个 sprint 一次足够）

> **实测耗时：全量约 60 秒**（147 个 skill，Windows + Git Bash，进程创建开销占大头）。
> 迭代时按节跑，单节通常 5–15 秒。别把它接进 pre-commit —— 它是 sprint 级检查，不是提交级。

**不适用**：
- **单条 skill 的结构合规校验** → `/skill-test`（本条是全库连接性，不查单条内容质量）
- **改进某条 skill 的写法** → `/skill-improve`
- **引擎路径单项核对** → `/learn-engine-api doctor`（本条含这项，但那条能修）
- **游戏代码的健康** → `/code-review`、`/perf-profile`、`/security-audit`。
  本条**只看 agent 层**，一行游戏代码都不读

---

## 用法

```bash
bash skills/studio-doctor/doctor.sh
```

单跑一节（调试或 CI 分段时用）：

```bash
bash skills/studio-doctor/doctor.sh conventions
```

节名：`structure` / `conventions` / `deadpaths` / `format` / `engine` / `hooks` / `index` / `routing` / `wiring` / `autoinvoke` / `lyra`。
**退出码 1 = 有 FAIL**，可直接接进 CI 或 hook。

---

## 各节查什么、以及为什么值得查

| 节 | 查什么 | 坏了会怎样（这才是它存在的理由） |
|---|---|---|
| `structure` | `SKILL.md` 是否在 `skills/<name>/SKILL.md`；目录是否缺 SKILL.md | **嵌套一层 = 该 skill 永不加载**，但磁盘上看不出来。首次运行就抓到一个 |
| `conventions` | `.agents/`、`src/`、`jq`、裸 `python`、Godot/Unity 残留 | 外部 skill 带进来的**它原生态的约定**。在本 studio全是死的，且**不报错** |
| `deadpaths` | 正文引用的文件路径是否存在——**只报基线之外的新增** | 死链让 agent 白跑工具调用，或误判成"缺上下文"而停下来问 |
| `format` | `ue-*` 是否有 `## Activation` 与 `## Verification Checklist`；`name:` 是否等于目录名 | `name` ≠ 目录名 → Skill 工具按目录解析，**名字对不上就调不到** |
| `format` §3b **可移植性** | 每条是否声明 `portability:`；有无硬编码工程身份/机器路径；`universal` 层有无越级依赖工作室文档树 | 本库服务多个 UE5 工程。硬编码在**别的**工程不报错，只会静默跑错构建目标或 glob 到空路径——是最难发现的一类。契约见 `studio/docs/skill-portability.md` |
| `engine` | `engine-path.local` 存在、指向真实目录、`Build.version` 等于项目 pin（`project.yaml` engine.version，否则 `VERSION.md`） | 引擎路径漂过（D: → E:）。路径错 = 所有"对源码核实"的动作静默失败 |
| `hooks` | 所有 hook 存在、有 shebang、`settings.json` 引用的都在 | **settings.json 引用一个不存在的 hook = 静默不执行**，没有任何提示 |
| `index` | slash command 与 `ue-*` 知识 skill 是否登记在 `skills-reference.md`；`skills-index.json` 是否与磁盘同步 | 手维护的索引会漂；漂了就没人知道库里到底有什么 |
| `autoinvoke` | 没有 skill 写 `disable-model-invocation`；每个 agent 的 `tools:` 含 `Skill`；每条 description ≤ 320 字符；项目 skill 清单总量在 `skillListingBudgetFraction` 估算预算内 | 全 skill 自动调用模式靠这四条成立；任何一条破了，skill 只是**不再被自动加载**，不报错 |
| `lyra` | Lyra 模板：`render-template.sh --dry-run` 无 `missing-template` / `unlisted`（清单与文件一致）；`templates/` 下没有 Epic 版权头；每个模板源文件首行带 CCGS 出处行 | 路线 B 不下载任何东西、全靠这套模板。清单漂了 = `/lyra-bootstrap` 漏写或写不出；混进 Epic 源码 = 违反 UE EULA 的公开分发。契约见 `studio/docs/lyra-source-resolution.md` |
| `routing` | 每个 `ue-*` 知识 skill 在 `ue-skill-map.md` 有唯一 owner 行、owner agent 的知识表列出了它、已核实的 skill 能从 `code-pipeline.md` 装载表选到、`engine: UNVERIFIED` 的不在表里 | 知识 skill 本身不带路由（可移植性契约），路由散在三处；新 skill 没登记 = `/dev-story` 永远选不到它，且不报错 |
| `wiring` | 每条 workflow 命令在 `workflow-skill-map.md` 有 owner 行且 owner 是真 agent；`studio` 层命令在自己的文件里点名 owner（派发、gate、briefing 或 `## Agent handoff`）；写了 "via `invoke_subagent`" 的命令 `allowed-tools` 含 `Agent`；每个 agent 至少被一条命令 own 或路由到；`setup-mcp.sh` 能开的每个 MCP 通道都有行，每个通道至少一条 skill + 一个 agent；`gen-wiring.sh --check` 无漂移（派生列 + 每个 agent 的 `## Studio Commands` 节） | skill、agent、MCP 三层**互相孤立时不报错**：命令跑完没人接、agent 没有任何命令会叫到它、MCP 通道开了没 agent 会用。集合全部从磁盘派生（skill 目录、agent 文件、`setup-mcp.sh` 自己的分派表），新加的东西躲不过 |

### 死链基线 / Dead-path baseline

全库有 ~116 条指向**尚未产出的项目产物**（art bible、control manifest、sprint 文件）
和引擎相对路径的引用。这些在 2026-08-09 按 `skill-hunt` §5c 分类过，冻结进
`deadpath-baseline.txt`。**每次都重报它们会把信号埋掉**，所以只报基线之外的新增。

新候选出现时，按三类判：

| 类别 | 判据 | 处理 |
|---|---|---|
| **(a) 外来约定** ❌ | 上游生态的路径，本 studio从无也不打算有 | **改指本 studio正解，不改不合入** |
| **(b) 尚未产出的项目产物** ✅ | 符合 `studio/docs/directory-structure.md` | 追加进基线 |
| **(c) 引擎 / 外部 / 示意** ✅ | 引擎相对、外部仓库、模板名 | 追加进基线 |

关键一问：**这个路径符合 `directory-structure.md` 吗？** 符合 = (b)，不符合 = (a)。
**(a) 类永远不进基线**——把它加进基线就等于把这道闸焊死了。

追加：

```bash
printf '%s\n' 'some-skill/SKILL.md|design/art/art-bible.md' >> skills/studio-doctor/deadpath-baseline.txt
```

### 命令接线 / workflow-skill-map.md

```bash
bash skills/studio-doctor/gen-wiring.sh          # 重写派生部分
bash skills/studio-doctor/gen-wiring.sh --check  # 只比对，漂了退出 1（wiring 节就跑这个）
```

人只改 `studio/docs/workflow-skill-map.md` 里每条命令的 **Owner** 列，以及 § MCP channels
的 **Match** / **Agents** 列。其余——命令行的 Tier / Agents / MCP 列、MCP 行的 Skills 列、
48 个 agent 的 `## Studio Commands` 节——都由脚本从文件派生并重写。**新增 workflow skill**：
在对应分组加一行（填 owner），`studio` 层的话在 skill 里点名 owner（或加 `## Agent handoff` 节），
再跑一次 `gen-wiring.sh`。

### 机读索引 / skills-index.json

```bash
bash skills/studio-doctor/gen-index.sh
```

生成 `studio/docs/skills-index.json`（**生成物，不要手改**）。每条含
`name / dir / nameMatchesDir / description / userInvocable / model / risk / provenance /
engineVerified / kind / hasActivation / hasChecklist`，外加一个 `counts` 汇总。

`skills-reference.md` 是给人读的 slash command 目录，会漂且无人察觉；
这个是给脚本读的，doctor 拿它跟磁盘比对。两者分工，不互相替代。

---

## 精度优先：本脚本刻意收窄过的三处

一个会喊狼来了的体检脚本没人会用。首次运行产生过三处假阳性，都已收窄——
**改脚本时别把它们放宽回去**：

1. **`format` 只查 `ue-*`。** `skill-authoring-conventions.md` §6 的审计范围就是 `ue-*`；
   74 条 workflow skill 早于该约定，是**单独的 backlog**，不是 FAIL。放宽会一次性刷出 74 条噪声。
2. **硬编码引擎路径只在命令上下文里算问题。** `verified: checked against UE 5.8 source`
   是约定 §1 **要求**的出处记录。不区分上下文会误报 21 条全部正确的 skill。
3. **`skills-reference.md` 只对 slash command 生效。** 那份文档从来不索引 `ue-*` 知识 skill；
   逐条报会刷 71 行，现在压成一行提示。

第 4 条同理但方向相反：`.agents/` 的白名单只放行**确实该提它的 4 条**
（产出它的、声明"本 studio没有"的、以及记录该事故的两条）。白名单再宽就等于关掉这道闸。

---

## Verification Checklist

- [ ] `bash skills/studio-doctor/doctor.sh` 退出码为 0（有 FAIL 就是 1）
- [ ] `structure` 节全 PASS —— 没有 `SKILL.md` 嵌套过深（嵌套 = 该 skill 从未被加载）
- [ ] `conventions` 节全 PASS —— 无 `.agents/` 意外引用、无 `jq`、无裸 `python`
- [ ] `deadpaths` 报 "no new unresolved path references"；若有新增，每条已分 (a)/(b)/(c)，
      **且无 (a) 类被写进基线**
- [ ] `format` 节的 `name:`/目录名全部匹配
- [ ] `engine` 节 `Build.version` 与项目 pin 一致（不一致时所有引擎 API 断言都要重核）
- [ ] `hooks` 节确认 `settings.json` 引用的每个 hook 都存在（缺失 = 静默不执行）
- [ ] 增删 skill 后跑过 `gen-index.sh`，`index` 节报 in sync
- [ ] 增删 skill / agent / MCP 通道后跑过 `gen-wiring.sh`，`wiring` 节全 PASS（无孤立的 skill、agent、MCP）
- [ ] 新加的检查项**在真实仓库上跑过**，确认它抓到的是真问题而非噪声

## Agent handoff

**Owner: `tools-programmer`** — routing authority `studio/docs/workflow-skill-map.md`.

This command runs in the session that invoked it. When it ends with findings or
a document, offer once:

> "Hand this to `tools-programmer` to fix a FAIL in the agent layer?"

On yes, spawn `tools-programmer` via `invoke_subagent` with the output (or its path) and the user's
answers. On no, or when nothing was found, end without spawning. Inside an agent
that has no `invoke_subagent` tool, end the report with `Next: tools-programmer — fix a FAIL in the agent layer` instead.
Either way the report's last line names what happened:
`Handoff: tools-programmer spawned | declined | named | not needed`.

## Related / 相关

- `/skill-test` —— 单条 skill 的结构合规（本条是全库连接性）
- `/skill-hunt` —— 吸收外部 skill；§5c 是死链三类判定的规则原文，**本条跑的是它的回归版**
- `/skill-improve` —— 改进单条 skill 的写法
- `/learn-engine-api doctor` —— 引擎路径与版本的**修复**通道（本条只报告）
- `studio/docs/skill-authoring-conventions.md` —— `format` 节的判据来源
- `studio/docs/run-journal.md` —— 同源机制（babysitter）的另一半：事件日志与质量门
