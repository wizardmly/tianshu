# 天枢 (Tianshu)

**给工具不拴链子（Give AI agents a compass, not a cage.）**

天枢给任意 Agent 和宿主提供一套可按需取用的轻工具：用纯 JSON 做**弹性模型路由与多 Worker 编排**，用不可变 Markdown 胶囊与可选的 **Google OKF v0.3 + Knowledge Compiler 编译知识库**做双层共享记忆与隔离召回。宿主保留任务调度、权限和会话管理，无需迁入新框架；核心只用 Python 3.11+ 标准库，无需常驻服务、数据库或 API 密钥。

- **临时 Worker 退出后，谁还记得首审发现的坑？** 结单时留下几行取舍、排除边界、证据和检索词，沉淀进不可变胶囊；可选再零魔改接入 `knowledge-compiler`，编译成带 `index.md` 渐进披露和图谱展开的 OKF v0.3 知识页。决定反转时用 `supersedes` 指向旧记录。
- **换宿主后，如何沿用选模型与协作规则？** 能力快照记录本机可用项，槽位表记录批准使用的模型、强度与兜底选择；配合快通道分流、依赖并行、弹性熔断、测试证据复用与棘轮沉淀，让小改动不走重流程、复杂改动不丢护栏。
- **多会话并行时，怎么防串味与泄密？** 主聊天可全局召回，子聊天默认受限于当前 `context_scope`（跳过全局 `wiki/`），跨 scope 必须显式授权并校验 Git 分支与完整 HEAD；所有核心与适配边界由 AST 单测持续守门。

## 先选你的使用方式

天枢不强制一次性装全套，可以按需要逐层启用：

| 方式 | 适用场景 | 需要准备 |
| --- | --- | --- |
| **1 · 仅用共享记忆** | 跨会话/跨项目保存决策、踩坑与否定边界 | 仅需 Python 3.11+ 标准库，零配置 |
| **2 · 记忆 + 弹性路由与编排** | 统一管理多模型槽位、快通道分流、并行与盲审 | 复制或探测生成 `routing/catalog.json` 与 `bindings.json` |
| **3 · 双层 OKF v0.3 知识库** | 记忆增多后需要 `index.md` 跳转、BM25 与 1-hop 图谱召回 | 额外官方安装 `knowledge-compiler`（零魔改，随时可升级） |

## 快速上手

### 1. 克隆到本机

```sh
git clone https://github.com/wizardmly/tianshu.git "$HOME/.agent-core"
cd ~/.agent-core
```

以下命令默认在项目根目录执行。Windows PowerShell 中可将 `"$HOME/.agent-core"` 换为 `"$env:USERPROFILE\.agent-core"`；按系统环境可将 `python` 换为 `python3` 或 `py -3`。

### 2. 配置路由表（可选）

只用记忆或运行测试可直接跳到第 3 步。首次启用路由时，复制两份示例（已有本地配置时请保留原文件）：

```sh
cp routing/catalog.example.json routing/catalog.json
cp routing/bindings.example.json routing/bindings.json
```

示例里的模型均为占位符。若本机已安装对应 CLI，可用只读探针生成本机快照，检查输出中的 `warnings`，再按[路由协议](routing/policy.md)核对可用项、禁用项和强度上限后手动更新 `routing/bindings.json`（探针不会自动改写绑定）：

```sh
python -B routing/probe_models.py --write-catalog routing/catalog.json
```

### 3. 跑通胶囊召回与自检

```sh
python -B core/recall.py list --prefer-project demo --query "断网 缓存"
# 子聊天默认只召回当前 context_scope 的胶囊
AGENT_CORE_CONTEXT_ROLE=child python -B core/recall.py list --query "断网 缓存"
python -B core/recall.py check
python -B -m unittest discover -s tests -v
```

新库的列表为空，体检输出 `checked: 0` 且无错误。按[记忆示例](memory/README.md)写入第一条胶囊后，重跑查询，再用 `python -B core/recall.py show cache-revisit` 查看原文与替代关系。

### 4. 零魔改接入 Google OKF v0.3 + Knowledge Compiler（可选）

当历史胶囊增多、想把「每次查多份原文」升级为「平时读 1 张 `index.md` 1-hop 直达结论、需要证据时钻回不可变胶囊」时，按官方渠道安装 [knowledge-compiler](https://github.com/GoogleCloudPlatform/knowledge-compiler)（核心仅需 `pyyaml`，解析 PDF/PPTX/DOCX/XLSX 时可将包名换成 `knowledge-compiler[extract]`）：

```sh
python -B -m pip install "knowledge-compiler @ git+https://github.com/GoogleCloudPlatform/knowledge-compiler.git"
vault-init --target "$HOME/.agent-core/memory/vault" --json
```

如使用 Antigravity，也可选装官方插件，并确认 `hooks.json` 中所有自动 Hook 保持 `enabled: false`（避免后台静默写盘）：

```sh
agy plugin install https://github.com/GoogleCloudPlatform/knowledge-compiler
```

初始化后，将天枢编译约束写入 `memory/vault/purpose.md`（详见[OKF 桥接指南](adapters/okf_kc/README.md)），即可通过统一守卫 CLI 使用双层记忆：

```sh
python -B adapters/okf_kc/cli.py status --json
python -B adapters/okf_kc/cli.py sync-raw --dry-run --json
python -B adapters/okf_kc/cli.py sync-raw --json
python -B adapters/okf_kc/cli.py query "离线缓存" --expand-hops 1 --json
python -B adapters/okf_kc/cli.py check --strict --json
```

未安装上游时，上述命令与检索会自动降级为天枢纯标准库胶囊检索，不会崩溃。

## 日常怎么用（完整工作闭环）

### 第 1 步 · 接需求前先召回

- **主会话**：若已启用本地 OKF Vault，先看 `memory/vault/index.md`（渐进披露）或执行 `python -B adapters/okf_kc/cli.py query "<线索>" --expand-hops 1 --json`；仅用胶囊库时执行 `python -B core/recall.py list --prefer-project <项目> --query "<线索>"`，再用 `show <id>` 核实原文、否定项与 `superseded_by`。
- **子会话 / 并行 Worker**：使用 `--role child`（Orca 适配器自动注入）。受限子会话和单 scope 查询会跳过全局 `wiki/`，只查当前 `context_scope` 的胶囊，防止串味。确需跨 scope 读取时，必须显式授权并附上经[需求边界门禁](routing/policy.md)核验的完整参数（`--requirement`、`--workspace`、`--repo`、`--expected-branch`、`--expected-commit`）。

### 第 2 步 · 按风险选路径与弹性编排

参考[路由协议](routing/policy.md)，按真实风险而不是死板流程推进：

- **快通道 1（主控直改直验）**：满足范围明确、非高危、本地可自证、无不可逆外延 4 条件的文档、配置、独立小脚本或个人工具仓小改，主控直接修改、验证并展示 diff。
- **快通道 2（单 Worker 直出）**：正式业务代码仓的明确小改，派单个日常主力 Worker 在隔离工作区完成并跑通本地自证，跳过额外盲审与独立验收。
- **常规档（Standard · L2）**：常规需求、接口联调或局部修复，隔离实现后安排轻量异构 Diff 审（可与异步 CI 并行），按风险补独立验收。
- **高危档（L3 / Slot 4）**：并发、鉴权、资金、协议、核心重构或关键发版，先对齐方案边界（重大架构按需先做双方案对比，选定后仍单线实现），再按四类依赖（文件归属、接口契约、共享数据、独占运行资源）评估是否并行，最后完成完整异构盲审与独立验收。
- **省重复与防空转**：同一冻结 SHA、干净工作区且环境一致时，可跨角色复用确定性测试证据（高危/并发/净环境/存疑仍重跑）；遇连续同错且无新证据或假设被推翻时，按弹性熔断暂停原路径并重评。
- **自主检定与可回退底线**：路径与封顶内路由默认由 Agent 自主检定并按影响面三档决策（低/适中直接执行、中等可逆抛出默认推荐不干涉即继续、高影响/不可逆暂停等拍板）；涉及未受 Git 跟踪资产的破坏性改造前须先留仓外备份，仅在人类最终验收确认后清理。

### 第 3 步 · 交付收口沉淀不可变胶囊

任务收口时用自然语言记清 3 件事：做了什么（及**明确保留/排除/未完成项**）、首审独有缺陷与冻结 SHA、隔月可能搜的口语词：

- **Orca 宿主**：`python -B adapters/orca/export_episode.py --item <n> --project <项目>` 单向导出。若目标 `memory/vault/raw/` 已存在，会自动将同一份脱敏胶囊镜像至 `raw/episodes/`。
- **其他宿主**：在 `memory/episodes/<项目>/YYYY-MM-DD-<唯一ID>.md` 新建纯文本胶囊（范例见[记忆说明](memory/README.md)），旧胶囊绝不原地改写，推翻旧结论时追加新条并填写 `supersedes`。

### 第 4 步 · 按需编译、联检与棘轮固化

- 用 `python -B adapters/okf_kc/cli.py status --json` 查看 `uncompiled_episodes`，阶段收口或累计多条新胶囊时按需编译进 `memory/vault/wiki/`（保持 `raw/episodes/` 只读，不在无必要时每轮自动编译）。
- 定期或共享前运行 `python -B adapters/okf_kc/cli.py check --strict --json`（联合扫描全量 `vault/` 与 `memory/episodes/` 的凭据/本机路径/替代链，并叠加 OKF 严格合规检查）。
- 对真实发生、稳定可测且低误报的踩坑，优先固化为回归单测或静态检查（棘轮沉淀），避免常驻规则文档无限膨胀。

## 常用命令速查

| 场景 | 命令（在仓库根目录执行） |
| --- | --- |
| 探测本机模型与 CLI | `python -B routing/probe_models.py --json` |
| 刷新能力快照 | `python -B routing/probe_models.py --write-catalog routing/catalog.json` |
| 检索胶囊（纯标准库） | `python -B core/recall.py list --prefer-project <项目> --query "<线索>"` |
| 查胶囊原文与替代链 | `python -B core/recall.py show <id>` |
| 核验需求 Git 边界 | `python -B core/context_guard.py --requirement '<ID>' --workspace '<工作区>' --repo '<仓库>' --expected-branch '<分支>' --expected-commit '<SHA>'` |
| Orca 导出并自动镜像 | `python -B adapters/orca/export_episode.py --item <n> --project <项目>` |
| OKF 状态与上游检查 | `python -B adapters/okf_kc/cli.py status --check-upstream --json` |
| OKF 同步 / 召回 / 体检 | `python -B adapters/okf_kc/cli.py sync-raw --json` / `query "<线索>" --expand-hops 1 --json` / `check --strict --json` |
| 按需整理 Codex 侧栏 | `python -B adapters/orca/tidy_codex_threads.py --dry-run` |
| 全量单测与架构守门 | `python -B -m unittest discover -s tests -v` |

## 接入你的宿主

### Orca · 现成的[薄适配层](adapters/orca/README.md)

天枢不写死 Bot 名称：你可以按习惯给自己的主 Bot 或项目 Bot 自由命名（把下方 `<bot>` / `<name>` 换成你自己的名字即可）；导出胶囊时会自动读取 Orca 条目的归属 Bot 名。

**① 给现有 Bot 挂载（1 分钟）**

打开 `~/.orca/bots/<bot>/SOUL.md`，把[轻地图](adapters/orca/templates/bot-mount-map.md)粘到 `## Never` 之前，保留原有内容。也可以直接发给目标 Bot：

> 读取 `~/.agent-core/adapters/orca/templates/bot-mount-map.md` 并挂载到你的 `SOUL.md`，保留原有的 `## Never`。

**② 按同一模板建多个 Bot**

在 Orca 界面新建空白 Bot 并发送上面那句话；或让主 Bot 替换 `<name>` 与职责后预填创建卡片（PowerShell 写法见[接入指南](adapters/orca/README.md)）：

```sh
orca bot create --offer --name <name> --purpose '负责项目交付' --does "$(cat ~/.agent-core/adapters/orca/templates/bot-mount-map.md)"
```

所有 Bot 共用同一份 `~/.agent-core`：`routing/` 改一次下次读取即生效，`memory/episodes/` 与 `memory/vault/` 可跨项目共享。

**③ 派发、结单与回溯**

派发和续派照[启动模板](adapters/orca/templates/orca-launch.md)选参数。大事结单后单向导出，隔月只记得几个词也能查（PowerShell 下若 `~` 未展开，先 `cd ~/.agent-core` 再去掉脚本路径前缀）：

```sh
python -B ~/.agent-core/adapters/orca/export_episode.py --item <n> --project <project>
python -B ~/.agent-core/adapters/okf_kc/cli.py query "<线索>" --expand-hops 1 --json
python -B ~/.agent-core/core/recall.py --query "<线索>"
```

### Claude Code / Codex CLI / Antigravity / pi / OpenClaw · 30 秒零代码挂载

选一个宿主能持续读取的入口，追加下面的轻地图。新开会话后，试着让它查「上次离线缓存保留了什么」。

| 宿主 | 常驻入口 |
| --- | --- |
| [Claude Code](https://code.claude.com/docs/en/memory) | `~/.claude/CLAUDE.md` 或项目 `CLAUDE.md` |
| [Codex CLI](https://developers.openai.com/codex/guides/agents-md/) / [pi](https://docs.pi.dev/latest/quickstart) | 项目根目录的 `AGENTS.md` |
| [Antigravity](https://antigravity.google/docs/rules/) | 工作区根目录的 `AGENTS.md` 或 `GEMINI.md` |
| [OpenClaw](https://docs.openclaw.ai/help/faq/where-things-live-on-disk) | Agent 工作区的 `AGENTS.md`，也可放在按需调用的 Skill 入口 |
| 其他编码 Agent / 自研 Harness | 支持的 `AGENTS.md`、系统提示或 Skill 入口 |

```text
天枢在 ~/.agent-core，以下路径和命令都相对这个目录，按需取用。
选执行者时参考 routing/policy.md，查 routing/bindings.json 槽位，用 routing/catalog.json 核对能力。
检索记忆时，若已启用 memory/vault/index.md 可先读索引，或运行 python -B adapters/okf_kc/cli.py query "<线索>"。
未装上游也可运行 python -B core/recall.py --query "<线索>"，并用 show <id> 核对原文、否定项和后续变更。
大事收口时，有写权限就在 memory/episodes/<项目>/YYYY-MM-DD-<唯一ID>.md 新建纯文本胶囊。
写下取舍、排除边界、踩坑、证据和检索词，去掉隐私和凭据，保留旧记录。
```

需要自动导出宿主任务记录或封装派发时，按[适配约定](adapter-contract.md)在 `adapters/<host>/` 下补一层薄适配。

## 架构与目录速查

天枢按 Clean Architecture 严格隔离依赖，依赖箭头单向向内，适配器之间互不导入（由 `tests/test_architecture_boundaries.py` 通过 AST 静态与动态导入检查持续守门）：

```text
routing/           （独立路由与能力探测，仅依赖标准库 + core/capsule.py）
adapters/orca/     （Orca 宿主适配 ──▶ 仅依赖 core/）
adapters/okf_kc/   （OKF/KC 上游适配 ──▶ 仅依赖 core/，不改上游源码）
                         │
                         ▼
core/              （ports.py / memory_service.py / capsule.py / recall.py /
                    session_scope.py / context_guard.py — 零外部依赖）
```

| 入口 | 说明 |
| --- | --- |
| [routing/](routing/policy.md) | 弹性路由、快通道、依赖并行、弹性熔断、证据复用与能力探针 |
| [memory/](memory/README.md) | 不可变胶囊写法、可选双层 OKF 接入与 20 条跨月召回样例 |
| [core/](core/) | 端口定义、记忆服务、胶囊解析、凭据检测、原子写入与边界门禁 |
| [adapter-contract.md](adapter-contract.md) | 派发、续派、审批、导出与启动五动作契约 |
| [adapters/orca/](adapters/orca/README.md) | Bot 挂载、派发模板、单向导出（含自动镜像）与侧栏整理 |
| [adapters/okf_kc/](adapters/okf_kc/README.md) | Google OKF v0.3 + Knowledge Compiler 零魔改桥接与升级指南 |

## 跟进上游更新

因为天枢不 Fork、不拷入 `knowledge-compiler` 源码，后续同步上游只需 3 步：

1. `python -B adapters/okf_kc/cli.py status --check-upstream --json` 只读探测状态；
2. 确认无冲突后通过官方渠道升级包或插件，并复核 `hooks.json` 中自动 Hook 仍为 `enabled: false`；
3. 重跑 `python -B -m unittest discover -s tests -v` 与 `python -B adapters/okf_kc/cli.py check --strict --json` 验收。

## 隐私与安全

`.gitignore` 默认排除本机的 `routing/catalog.json`、`routing/bindings.json`、`memory/episodes/**/*.md`、整个 `memory/vault/`（含本地编译知识库与同步的原始胶囊）以及 `.backups/`。快照可能含模型目录和代理端口，胶囊与知识页可能含项目细节，请勿强制提交这些文件；原始任务导出与凭据也应留在仓库外。

跨机同步时，可用独立私有仓库管理记忆目录。共享前运行 `python -B core/recall.py check`（启用 Vault 时运行 `python -B adapters/okf_kc/cli.py check --strict --json`）并人工复核内容与权限。可在本机设置逗号分隔的 `AGENT_CORE_PRIVATE_TERMS`，让单测和同步/体检流程额外检查敏感词。

[MIT License](LICENSE)
