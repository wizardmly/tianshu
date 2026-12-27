# 天枢 (Tianshu)

**给工具不拴链子（Give AI agents a compass, not a cage.）**

给你的 AI 编程助手配一套本地「长期记忆 + 协作习惯」，换工具不丢经验，多任务并行不串味。

> **开箱即用，零第三方依赖**：核心只用 Python 3.11+ 标准库——无需数据库、无需后台常驻服务、**不需要额外安装任何第三方插件或知识库工具**。

### 它解决哪 3 个烦心事

- **干完活就忘？** 每次重要收口留一张纯文本「记忆胶囊」，写清做了什么、**明确没做什么**和踩过的坑。隔几个月只记得两三个词也能翻回原话；决定推翻时追加新卡，不覆盖历史。
- **换个 AI 工具就得重教一遍？** 协作规矩与模型路由表全存在本地 Markdown / JSON 里，Orca、Claude Code、Codex CLI、Antigravity 等共用同一份，不用每个工具重复配置。
- **多任务并行怕串味、怕泄密？** 主会话可跨项目翻老账，子会话和临时 Worker 默认锁定在当前任务范围内；本机模型快照、私有记忆和回退备份默认全部被 `.gitignore` 拦在公网外。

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
选执行者与协作路径时参考 routing/policy.md，查 routing/bindings.json 槽位，用 routing/catalog.json 核对能力。
检索历史记忆运行 python -B core/recall.py list --query "<线索>"，再用 show <id> 核对原文、否定项和后续替代关系。
大事收口时，有写权限就在 memory/episodes/<项目>/YYYY-MM-DD-<唯一ID>.md 新建纯文本胶囊。
写下取舍、排除边界、踩坑、证据和检索词，去掉隐私和凭据，保留旧记录不覆写。
```

### 3. 跑一下自检，确认就绪

```sh
python -B core/recall.py check
python -B -m unittest discover -s tests
```

新库体检返回 `checked: 0` 且全量单测通过即已就绪。写第一条记忆胶囊可照 [记忆说明与范例](memory/README.md) 操作。

---

## 日常怎么用

### 1. 干活前：先翻历史老账

- **主会话**：记不清细节时，用几个模糊口语词查出候选，再读原文核对「当初为什么这么定、排除了什么、有没有被后续推翻」：
  ```sh
  python -B core/recall.py list --prefer-project demo --query "断网 缓存"
  python -B core/recall.py show <id>
  ```
- **子会话 / 并行 Worker**：自动限定在当前任务范围内（核心调用传 `--role child`，Orca 适配器自动注入），防止误读其他会话或分支的上下文。确需跨范围读取时，必须显式授权并校验目标 Git 分支与提交。

### 2. 干活中：按风险自动分流，不事事打扰你

天枢默认让 Agent 自己判断任务大小与风险，并单行说明所选路径（你随时可以开口改判）：

- **小改直接快办**：改文档、配置、独立小脚本直接改完验证；业务仓明确小改派单个 Worker 隔离改完自测即可，不硬走重流程。
- **常规与高危才上重装备**：常规需求补轻量跨模型 Diff 审；涉及并发、鉴权、资金或核心重构时，再按依赖拆分并行、做完整异构盲审与独立验收，并复用同版本确定性测试结果减少重复空跑。
- **按影响面决定问不问你**：低影响或局部可逆的改动直接执行；有多种可逆做法时抛出默认推荐，你不干涉就继续；**高影响或不可逆动作（如 `git push`、改系统配置、超额档位）必须停下等你拍板**。
- **非 Git 资产改前必备份**：覆盖或删除未受 Git 跟踪的本地配置、数据或二进制前，先在仓外留好可回退备份，**直到你最终验收确认后才允许清理**。

完整调度、并行、熔断与踩坑固化细则见 [路由与协作协议](routing/policy.md)。

### 3. 干完后：留一张不可变记忆胶囊

收口时用自然语言记清 3 件事：做了什么（尤其是**明确保留、排除或未完成项**）、关键坑点与提交 SHA、以后可能会搜到的口语词。

- **Orca 用户**：一行单向导出，导出器只读 Orca，不修改任何任务或配置：
  ```sh
  python -B adapters/orca/export_episode.py --item <n> --project <项目>
  ```
- **其他宿主**：在 `memory/episodes/<项目>/YYYY-MM-DD-<唯一ID>.md` 新建纯文本胶囊即可。旧胶囊绝不原地覆盖，决定反转时另立新条并用 `supersedes` 指向旧 ID。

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

### 可选 2 · 叠加编译型知识库（Google OKF v0.3 + Knowledge Compiler）

> **不装它也能 100% 完整使用天枢。** 只有当你的记忆胶囊攒到几十上百条，想把零散记录归纳成按主题组织的 Markdown Wiki（带 `index.md` 目录与关联跳转），或顺带收录 PDF / PPTX / Word 文档时，才需要考虑这一项。

天枢通过独立的 `adapters/okf_kc/` 零魔改桥接官方 [knowledge-compiler](https://github.com/GoogleCloudPlatform/knowledge-compiler)，不 Fork 上游源码、可随时跟进官方更新；未安装时相关命令会自动降级回纯标准库检索。完整的安装、初始化、编译规则与升级步骤请见 [OKF / Knowledge Compiler 可选接入指南](adapters/okf_kc/README.md)。

### 可选 3 · 按需整理 Orca 派出的 Codex 侧栏会话

如果用 Orca 派出了大量 Codex Worker 导致侧栏杂乱，可按需运行预览并归拢到折叠分区（无需后台常驻，详情见 [Orca 接入指南](adapters/orca/README.md)）：

```sh
python -B adapters/orca/tidy_codex_threads.py --dry-run
```

---

## 常用命令速查

| 场景 | 命令（在仓库根目录执行） |
| --- | --- |
| 检索历史记忆 | `python -B core/recall.py list --prefer-project <项目> --query "<线索>"` |
| 查看记忆原文与替代链 | `python -B core/recall.py show <id>` |
| 记忆体检（含凭据与断链） | `python -B core/recall.py check` |
| Orca 单向导出胶囊 | `python -B adapters/orca/export_episode.py --item <n> --project <项目>` |
| 刷新本机模型能力快照 | `python -B routing/probe_models.py --write-catalog routing/catalog.json` |
| 核验需求 Git 边界 | `python -B core/context_guard.py --requirement '<ID>' --workspace '<工作区>' --repo '<仓库>' --expected-branch '<分支>' --expected-commit '<SHA>'` |
| 全量单测与架构守门 | `python -B -m unittest discover -s tests -v` |

> 若已按需启用可选的 OKF 知识库，对应的 `status` / `sync-raw` / `query` / `check` 命令见 [OKF 可选接入指南](adapters/okf_kc/README.md)。

## 目录与架构

天枢按 Clean Architecture 严格隔离各模块：`core/` 零外部依赖，适配层单向依赖 `core/` 且适配器之间互不导入，由 `tests/test_architecture_boundaries.py` 通过 AST 静态与动态导入测试持续守门。

| 目录 / 文件 | 作用 |
| --- | --- |
| [core/](core/) | 端口定义、记忆服务、胶囊解析、凭据检测、原子写入与边界门禁 |
| [routing/](routing/policy.md) | 弹性路由与协作协议、能力探针与示例配置 |
| [memory/](memory/README.md) | 不可变胶囊写法、范例与 20 条跨月召回评估样例 |
| [adapter-contract.md](adapter-contract.md) | 为新宿主编写薄适配层的五动作契约 |
| [adapters/orca/](adapters/orca/README.md) | Orca Bot 挂载地图、派发模板、单向导出与侧栏整理 |
| [adapters/okf_kc/](adapters/okf_kc/README.md) | 可选的 Google OKF v0.3 + Knowledge Compiler 零魔改桥接 |

## 隐私与安全

`.gitignore` 默认拦截本机的 `routing/catalog.json`、`routing/bindings.json`、`memory/episodes/**/*.md`、`memory/vault/` 以及 `.backups/`，防止代理端口、模型清单、私有项目细节和临时备份被误推公网。

跨机同步记忆时，建议用独立的私有仓库管理记忆目录；共享前先运行 `python -B core/recall.py check` 并人工复核。你也可以在本机设置逗号分隔的环境变量 `AGENT_CORE_PRIVATE_TERMS`，让单测与体检流程额外拦截自定义敏感词。

[MIT License](LICENSE)
