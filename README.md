# 天枢 (Tianshu)

**给工具不拴链子（Give AI agents a compass, not a cage.）**

给你的 AI 编程助手配一套本地「长期记忆 + 协作习惯」，换工具不丢经验，多任务并行不串味。

> **原生内置 Google OKF v0.3 记忆引擎**，只用 Python 3.11+ 标准库。零第三方依赖、零外部安装，开箱即用。原始事件与编译知识页都放在本地 `memory/vault/`，无需数据库或常驻服务。

### 它解决哪 3 个烦心事

- **干完活就忘？** 每次重要收口留一张纯文本「记忆胶囊」，写清做了什么、**明确没做什么**和踩过的坑。隔几个月只记得两三个词也能翻回原话；决定推翻时追加新卡，不覆盖历史。
- **换个 AI 工具就得重教一遍？** 协作规矩与模型路由表全存在本地 Markdown / JSON 里，Orca、Claude Code、Codex CLI、Antigravity 等共用同一份，不用每个工具重复配置。
- **多任务并行怕串味、怕泄密？** 子会话按 `context_scope` 隔离，跨范围读取须经授权并实时核验 Git 边界。内置凭据与本机路径检测，还可用 `AGENT_CORE_PRIVATE_TERMS` 拦截私词。

---

## 3 分钟上手

### 1. 克隆到本机

```sh
git clone https://github.com/wizardmly/tianshu.git "$HOME/.agent-core"
cd ~/.agent-core
```

以下命令默认在仓库根目录执行。Windows PowerShell 中可将 `"$HOME/.agent-core"` 换为 `"$env:USERPROFILE\.agent-core"`；按本机环境可将 `python` 换为 `python3` 或 `py -3`。

### 2. 接进你正在用的 AI 工具

#### Orca（开箱适配）

天枢不写死 Bot 名称，你可以按习惯给主 Bot 或项目 Bot 自由命名（把下面的 `<bot>` 换成你的名字即可）。

打开 `~/.orca/bots/<bot>/SOUL.md`，把 [10 行轻地图](adapters/orca/templates/bot-mount-map.md)粘在 `## Never` 之前并保留原有内容；也可以直接发给目标 Bot：

> 读取 `~/.agent-core/adapters/orca/templates/bot-mount-map.md` 并挂载到你的 `SOUL.md`，保留原有的 `## Never`。

多个 Bot 挂载同一份地图即可共享记忆与路由。新建项目 Bot、派发参数与多 Bot 分工详见 [Orca 接入指南](adapters/orca/README.md) 和 [启动模板](adapters/orca/templates/orca-launch.md)。

#### Claude Code / Codex CLI / Antigravity / pi / OpenClaw（30 秒零代码挂载）

在宿主常驻读取的文件末尾追加下面 5 行轻地图即可生效：

| 宿主 | 常驻入口 |
| --- | --- |
| [Claude Code](https://code.claude.com/docs/en/memory) | `~/.claude/CLAUDE.md` 或项目 `CLAUDE.md` |
| [Codex CLI](https://developers.openai.com/codex/guides/agents-md/) / [pi](https://docs.pi.dev/latest/quickstart) | 项目根目录的 `AGENTS.md` |
| [Antigravity](https://antigravity.google/docs/rules/) | 工作区根目录的 `AGENTS.md` 或 `GEMINI.md` |
| [OpenClaw](https://docs.openclaw.ai/help/faq/where-things-live-on-disk) | Agent 工作区的 `AGENTS.md`，或按需调用的 Skill 入口 |
| 其他编码 Agent / 自研 Harness | 对应的 `AGENTS.md`、系统提示或 Skill 入口 |

```text
天枢在 ~/.agent-core，以下路径和命令都相对这个目录，按需取用。
选执行者时参考 routing/policy.md，已配置路由时查 routing/bindings.json 和 routing/catalog.json。
先用 python -B core/recall.py query "<线索>" --include-raw 搜索，再用 show <id> 核对原文和替代关系。
子会话查询和查看都要加 --role child --scope current，跨范围访问须先授权并核验 Git 边界。
有写权限时按 memory/README.md 在 memory/vault/raw/episodes/ 追加脱敏事件，写清取舍、排除项和证据。
```

### 3. 跑一下自检，确认就绪

以下步骤用于新库。已有旧版 `memory/episodes/` 的用户请先按[迁移指南](memory/README.md)在仓外备份，再预演 `migrate-legacy`。

```sh
python -B core/recall.py init
python -B core/recall.py check
python -B -m unittest discover -s tests -v
```

初始化和体检成功、单测通过即可使用。

---

## 日常怎么用

### 1. 干活前：先翻历史老账

- **主会话**：记不清细节时，用几个模糊口语词查出候选，再读原文核对「当初为什么这么定、排除了什么、有没有被后续推翻」：
  ```sh
  python -B core/recall.py query "断网 缓存" --prefer-project demo --include-raw
  python -B core/recall.py show "<id或路径>"
  ```
- **子会话 / 并行 Worker**：自动限定在当前任务范围内（核心调用传 `--role child --scope current`，Orca 适配器自动注入），防止误读其他会话或分支的上下文。确需跨范围读取时，必须显式授权并校验目标 Git 分支与提交。

### 2. 干活中：按风险自动分流，不事事打扰你

天枢默认让 Agent 自己判断任务大小与风险，并单行说明所选路径（你随时可以开口改判）：

- **小改直接快办**：改文档、配置、独立小脚本直接改完验证；业务仓明确小改派单个 Worker 隔离改完自测即可，不硬走重流程。
- **常规与高危才上重装备**：常规需求补轻量跨模型 Diff 审；涉及并发、鉴权、资金或核心重构时，再按依赖拆分并行、做完整异构盲审与独立验收，并复用同版本确定性测试结果减少重复空跑。
- **按影响面决定问不问你**：低影响或局部可逆的改动直接执行；有多种可逆做法时抛出默认推荐，你不干涉就继续；**高影响或不可逆动作（如 `git push`、改系统配置、超额档位）必须停下等你拍板**。
- **非 Git 资产改前必备份**：覆盖或删除未受 Git 跟踪的本地配置、数据或二进制前，先在仓外留好可回退备份，**直到你最终验收确认后才允许清理**。

完整调度、并行、熔断与踩坑固化细则见 [路由与协作协议](routing/policy.md)。

### 3. 干完后：留一张不可变记忆胶囊

收口时用自然语言记清 3 件事：做了什么（尤其是**明确保留、排除或未完成项**）、关键坑点与提交 SHA、以后可能会搜到的口语词。

- **Orca 用户**：把示例中的 `42` 和 `demo` 换成条目号和项目名。导出器只读 Orca，直接写入 `memory/vault/raw/episodes/`，不修改任何任务或配置：
  ```sh
  python -B adapters/orca/export_episode.py --item 42 --project demo
  ```
- **其他宿主**：按[完整范例](memory/README.md)在 `memory/vault/raw/episodes/<项目>/` 新建 OKF v0.3 Markdown 文件。决定反转时追加事件并引用旧记录，保留原文。

把可复用的结论整理到同一 Vault 的 `wiki/`，注明原始证据和适用范围。用 `python -B core/recall.py status` 查看尚未编入知识页的事件。

---

## 按需扩展（全部可选）

以下能力**都不是前置条件**，需要时再开启即可。

### 可选 1 · 配置本机多模型路由表

想统一管理本机多个 CLI 的模型槽位、禁用列表和自动升档上限时，再启用 `routing/`（首次仅复制本机还没有的文件）：

```sh
cp routing/catalog.example.json routing/catalog.json
cp routing/bindings.example.json routing/bindings.json
python -B routing/probe_models.py --write-catalog routing/catalog.json
```

探针只读探测本机已装 CLI，不会自动改写 `bindings.json`；核对输出中的 `warnings` 后，按 [路由协议](routing/policy.md) 调整你的槽位映射即可。

### 可选 2 · 提取 PDF、PPTX、Word 文档或浏览 WebGL 图谱

原生引擎已支持 OKF v0.3 知识库的初始化、检索、原文查看和体检。需要高级文档提取、WebGL 图谱或官方插件时，可通过 [可选桥接指南](adapters/okf_kc/README.md) 在同一 Vault 上叠加 Google [knowledge-compiler](https://github.com/GoogleCloudPlatform/knowledge-compiler)，无需修改上游源码。

### 可选 3 · 按需整理 Orca 派出的 Codex 侧栏会话

如果用 Orca 派出了大量 Codex Worker 导致侧栏杂乱，可按需运行预览并归拢到折叠分区（无需后台常驻，详情见 [Orca 接入指南](adapters/orca/README.md)）：

```sh
python -B adapters/orca/tidy_codex_threads.py --dry-run
```

---

## 常用命令速查

| 场景 | 命令（在仓库根目录执行） |
| --- | --- |
| 初始化与查看状态 | `python -B core/recall.py init`、`python -B core/recall.py status` |
| 检索知识页和原始事件 | `python -B core/recall.py query "<线索>" --prefer-project demo --include-raw` |
| 查看原文、信任分级与替代提示 | `python -B core/recall.py show "<ID或路径>"` |
| 记忆体检（含凭据与断链） | `python -B core/recall.py check` |
| Orca 单向导出胶囊 | `python -B adapters/orca/export_episode.py --item <n> --project <项目>` |
| 刷新本机模型能力快照 | `python -B routing/probe_models.py --write-catalog routing/catalog.json` |
| 核验需求 Git 边界 | `python -B core/context_guard.py --requirement '<ID>' --workspace '<工作区>' --repo '<仓库>' --expected-branch '<分支>' --expected-commit '<SHA>'` |
| 全量单测与架构守门 | `python -B -m unittest discover -s tests -v` |

> 迁移前先做仓外备份，再运行 `python -B core/recall.py migrate-legacy --dry-run`。完整参数及迁移步骤见[记忆指南](memory/README.md)。

## 目录与架构

天枢按 Clean Architecture 严格隔离各模块：`core/` 零外部依赖，适配层单向依赖 `core/` 且适配器之间互不导入，由 `tests/test_architecture_boundaries.py` 通过 AST 静态与动态导入测试持续守门。

| 目录 / 文件 | 作用 |
| --- | --- |
| [core/](core/) | 原生 OKF v0.3 引擎、端口与记忆服务、安全检测和边界门禁 |
| [routing/](routing/policy.md) | 弹性路由与协作协议、能力探针与示例配置 |
| [memory/](memory/README.md) | 单一 Vault 规范、事件和知识页范例、迁移与跨月召回评估 |
| [adapter-contract.md](adapter-contract.md) | 为新宿主编写薄适配层的五动作契约 |
| [adapters/orca/](adapters/orca/README.md) | Orca Bot 挂载地图、派发模板、单向导出与侧栏整理 |
| [adapters/okf_kc/](adapters/okf_kc/README.md) | 可选的 Google knowledge-compiler 零魔改桥接 |

## 隐私与安全

`.gitignore` 默认拦截本机的 `routing/catalog.json`、`routing/bindings.json`、旧目录 `memory/episodes/`、`memory/vault/` 以及 `.backups/`，防止代理端口、模型清单、私有项目细节和临时备份被误推公网。

自定义 Vault 时，用 `KC_VAULT_PATH` 或 `--vault` 指向受限目录，另行确认该目录不会被 Git 跟踪。跨机同步记忆时，建议用独立的私有仓库管理 Vault；共享前先运行 `python -B core/recall.py check` 并人工复核。你也可以在本机设置逗号分隔的环境变量 `AGENT_CORE_PRIVATE_TERMS`，让单测与体检流程额外拦截自定义敏感词。

[MIT License](LICENSE)
