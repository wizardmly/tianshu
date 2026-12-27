# 天枢 (Tianshu)

**给工具不拴链子（Give AI agents a compass, not a cage.）**

给你的 AI 编程助手配一套本地「长期记忆 + 协作习惯」，换工具不丢经验，多任务并行不串味。

> **原生内置 Google OKF v0.3 记忆引擎**，只用 Python 3.11+ 标准库——**零第三方依赖、零外部安装、无需数据库或常驻服务，克隆即用**。所有原始事件与编译知识页统一存放在本地 `memory/vault/`。

### 核心能力一览

- **原生 OKF v0.3 长期记忆**：按三层结构（`raw/episodes/` 不可变原始事件 + `wiki/` 编译知识页 + `index.md` / `log.md` / `purpose.md`）落盘；内置中英文多字段 BM25 + 1-hop 图谱召回、信任分级（`unverified` / `machine-confirmed` / `human-reviewed`）、冲突/替代告警与严格体检（`check --strict`，兼容谷歌官方 `vault-lint --strict`）。决定推翻时追加新记录，绝不覆盖历史。
- **天枢四大安全与隔离护栏**（基于 OKF v0.3 §4.1 合法扩展 `x-tianshu-*`）：
  - `context_scope` 子会话强隔离（覆盖 `query` / `list` / `show` / `status` / `check`）；
  - 跨 scope 授权必须核验 5 项实时 Git 边界参数（需求 ID、工作区、仓库、分支、完整 HEAD）；
  - 全链路凭据检测与本机路径自动脱敏（含防符号链接逃逸与独占原子写）；
  - 可选环境变量 `AGENT_CORE_PRIVATE_TERMS` 拦截自定义敏感词。
- **跨宿主弹性协作**：协作协议与模型路由表全存在本地 Markdown / JSON 里，Orca、Claude Code、Codex CLI、Antigravity、pi、OpenClaw 共用同一份，不用每个工具重配一遍。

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

打开 `~/.orca/bots/<bot>/SOUL.md`，把 [轻地图](adapters/orca/templates/bot-mount-map.md)粘在 `## Never` 之前并保留原有内容；也可以直接发给目标 Bot：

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
选执行者与协作路径时参考 routing/policy.md，已配置路由时查 routing/bindings.json 和 routing/catalog.json。
先用 python -B core/recall.py query "<线索>" --include-raw 检索，再用 show "<ID或路径>" 核对原文、否定项和替代关系。
子会话查询、查看和体检都要加 --role child --scope current，跨范围访问须先授权并核验 Git 边界。
大事收口时按 memory/README.md 在 memory/vault/raw/episodes/ 追加脱敏事件，写清取舍、排除项和证据。
```

### 3. 初始化并跑一次自检

```sh
python -B core/recall.py init
python -B core/recall.py check --strict
python -B -m unittest discover -s tests -v
```

初始化成功、严格体检返回 `ok: true` 且全量单测通过即已就绪。

---

## 日常怎么用

### 1. 干活前：先翻历史老账

- **主会话**：记不清细节时，用几个模糊口语词查出候选，再读原文核对「当初为什么这么定、排除了什么、有没有被后续推翻」：
  ```sh
  python -B core/recall.py query "断网 缓存" --prefer-project demo --include-raw
  python -B core/recall.py show "<ID或路径>"
  ```
- **子会话 / 并行 Worker**：自动限定在当前 `context_scope` 内（核心调用传 `--role child --scope current`，Orca 适配器自动注入），跳过无归属的全局 `wiki/`，防止误读其他会话或分支的上下文。确需跨 scope 读取时，必须显式授权并校验目标 Git 分支与完整提交 SHA。

### 2. 干活中：按风险自动分流，不事事打扰你

天枢默认让 Agent 自主判断任务大小与风险，并单行说明所选路径（你随时可以开口改判）：

- **小改直接快办**：改文档、配置、独立小脚本直接改完验证；业务仓明确小改派单个 Worker 隔离改完自测即可，不硬走重流程。
- **常规与高危才上重装备**：常规需求补轻量跨模型 Diff 审；涉及并发、鉴权、资金或核心重构时，再按依赖拆分并行、做完整异构盲审与独立验收，并复用同版本确定性测试结果减少重复空跑。
- **按影响面决定问不问你**：低影响或局部可逆的改动直接执行；有多种可逆做法时抛出默认推荐，你不干涉就继续；**高影响或不可逆动作（如 `git push`、改系统配置、超额档位）必须停下等你拍板**。
- **非 Git 资产改前必备份**：覆盖或删除未受 Git 跟踪的本地配置、数据或二进制前，先在仓外留好可回退备份，**直到你最终验收确认后才允许清理**。

完整调度、并行、熔断与踩坑固化细则见 [路由与协作协议](routing/policy.md)。

### 3. 干完后：沉淀不可变原始事件，按需整理进 Wiki

收口时用自然语言记清 3 件事：做了什么（尤其是**明确保留、排除或未完成项**）、关键坑点与提交 SHA、以后可能会搜到的口语词。

- **Orca 用户**：把示例中的 `42` 和 `demo` 换成条目号和项目名。导出器只读 Orca，自动脱敏本机路径并拒导凭据，直接以 OKF v0.3 格式写入 `memory/vault/raw/episodes/`：
  ```sh
  python -B adapters/orca/export_episode.py --item 42 --project demo
  ```
- **其他宿主**：按 [记忆指南与完整范例](memory/README.md) 在 `memory/vault/raw/episodes/<项目>/` 新建 OKF v0.3 Markdown 文件。决定反转时追加新记录并引用旧条目，不覆盖原文。
- **按需提炼知识页**：把可复用的架构结论与踩坑规律归纳进同一 Vault 的 `wiki/` 并补录根索引 `index.md`；随时用 `python -B core/recall.py status` 查看尚未编入知识页的原始事件。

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

探针只读探测本机已装 CLI，不会自动改写 `bindings.json`；核对输出中的 `warnings` 后，按 [路由协议](routing/policy.md) 调整槽位映射即可。

### 可选 2 · 叠加 Google `knowledge-compiler`（PDF / PPTX / Word 提取与 WebGL 图谱）

原生引擎已覆盖 OKF v0.3 知识库的初始化、BM25 + 1-hop 图谱检索、原文查看与严格体检，**不装上游也能 100% 完整使用**。只有在需要提取 PDF / PPTX / Word 原件、浏览 WebGL 图谱或检查上游规范版本时，再按 [可选桥接指南](adapters/okf_kc/README.md) 在同一 `memory/vault/` 上零魔改叠加 [knowledge-compiler](https://github.com/GoogleCloudPlatform/knowledge-compiler)。

### 可选 3 · 按需整理 Orca 派出的 Codex 侧栏会话

如果用 Orca 派出了大量 Codex Worker 导致侧栏杂乱，可按需运行预览并归拢到折叠分区（无需后台常驻，详情见 [Orca 接入指南](adapters/orca/README.md)）：

```sh
python -B adapters/orca/tidy_codex_threads.py --dry-run
```

---

## 常用命令速查

| 场景 | 命令（在仓库根目录执行） |
| --- | --- |
| 初始化与查看状态 | `python -B core/recall.py init` / `python -B core/recall.py status` |
| 检索知识页（加 `--include-raw` 含原始事件） | `python -B core/recall.py query "<线索>" --prefer-project demo --include-raw` |
| 列出全部匹配（默认含原始事件、不限条数） | `python -B core/recall.py list --prefer-project demo --query "<线索>"` |
| 查看原文、信任分级与替代提示 | `python -B core/recall.py show "<ID或路径>"` |
| 严格体检（凭据、路径、断链与 OKF 合规） | `python -B core/recall.py check --strict` |
| Orca 单向导出事件 | `python -B adapters/orca/export_episode.py --item <n> --project <项目>` |
| 刷新本机模型能力快照 | `python -B routing/probe_models.py --write-catalog routing/catalog.json` |
| 核验需求 Git 边界 | `python -B core/context_guard.py --requirement '<ID>' --workspace '<工作区>' --repo '<仓库>' --expected-branch '<分支>' --expected-commit '<SHA>'` |
| 全量单测与架构守门 | `python -B -m unittest discover -s tests -v` |

> 从旧版 `memory/episodes/` 升级的老用户，请先做仓外备份，再执行 `python -B core/recall.py migrate-legacy --dry-run` 预演一次性迁移（不会删除源目录；完整步骤见 [记忆指南](memory/README.md)）。

## 目录与架构

天枢按 Clean Architecture 严格隔离各模块：`core/` 零外部依赖，适配层单向依赖 `core/` 且适配器之间互不导入，由 `tests/test_architecture_boundaries.py` 通过 AST 静态与动态导入测试持续守门。

| 目录 / 文件 | 作用 |
| --- | --- |
| [core/](core/) | 原生 OKF v0.3 内核（`okf_format`、`okf_engine`、`ports`、`memory_service`、`recall`、`security`、`session_scope`、`context_guard`） |
| [routing/](routing/policy.md) | 弹性路由与协作协议、能力探针与示例配置 |
| [memory/](memory/README.md) | 单一 OKF v0.3 Vault 规范、事件与知识页范例、迁移与跨月召回评估 |
| [adapter-contract.md](adapter-contract.md) | 为新宿主编写薄适配层的五动作契约 |
| [adapters/orca/](adapters/orca/README.md) | Orca Bot 挂载地图、派发模板、直写导出与侧栏整理 |
| [adapters/okf_kc/](adapters/okf_kc/README.md) | 可选的 Google `knowledge-compiler` 零魔改桥接 |

## 隐私与安全

`.gitignore` 默认拦截本机的 `routing/catalog.json`、`routing/bindings.json`、旧目录 `memory/episodes/`、`memory/vault/` 以及 `.backups/`，防止代理端口、模型清单、私有项目细节和临时备份被误推公网。

自定义 Vault 时，用 `KC_VAULT_PATH` 或 `--vault` 指向受限目录，并确认该目录未被 Git 跟踪。跨机同步记忆建议用独立私有仓库管理 Vault；共享前运行 `python -B core/recall.py check --strict` 并人工复核。也可在本机设置逗号分隔的环境变量 `AGENT_CORE_PRIVATE_TERMS`，让单测与体检流程额外拦截自定义敏感词。

[MIT License](LICENSE)
