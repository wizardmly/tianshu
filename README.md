# 天枢 (Tianshu)

**给工具不拴链子（Give AI agents a compass, not a cage.）**

天枢给任意 Agent 和宿主提供两件工具：用 JSON 做弹性模型路由，用 Markdown 胶囊共享和召回记忆。宿主保留任务调度、权限和会话管理，无需迁入新框架。核心只用 Python 3.11+ 标准库，无需常驻服务、数据库或 API 密钥。

- **临时 Worker 退出后，谁还记得首审发现的坑？** 结单时留下几行取舍、证据和检索词。多个 Bot 共用一个目录，换个项目也能搜到原文。决定变了，用 `supersedes` 指向旧记录。
- **换宿主后，如何沿用选模型的规则？** 能力快照记录本机可用项，槽位表记录批准使用的模型、强度与兜底选择。适配器把槽位映射到宿主参数，更新快照不会修改绑定。

## 三步上手

### 1. 克隆到本机

```sh
git clone https://github.com/wizardmly/tianshu.git "$HOME/.agent-core"
cd ~/.agent-core
```

以下命令在项目根目录执行。按系统环境可将 `python` 换为 `python3` 或 `py -3`。

### 2. 试用路由表（可选）

只用记忆或运行测试，可以直接跳到第 3 步。首次体验路由时，复制两份示例。已有本地配置时请保留原文件。

```sh
cp routing/catalog.example.json routing/catalog.json
cp routing/bindings.example.json routing/bindings.json
```

示例模型均为占位符。若已配置相应 CLI，可用下面的命令生成本机快照。探针读取本机配置和模型目录，检查输出中的 `warnings`，再按[路由协议](routing/policy.md)手动核对并替换绑定。

```sh
python -B routing/probe_models.py --write-catalog routing/catalog.json
```

### 3. 召回与自检

```sh
python -B core/recall.py list --prefer-project demo --query "断网 缓存"
# 子聊天只召回当前 context_scope 的胶囊
AGENT_CORE_CONTEXT_ROLE=child python -B core/recall.py list --query "断网 缓存"
python -B core/recall.py check
python -B -m unittest discover -s tests -v
```

新库的列表为空，检查结果应为 `checked: 0`，无错误。按[记忆示例](memory/README.md)保存第一条胶囊后，重跑查询，用 `python -B core/recall.py show cache-revisit` 阅读原文。

## 接入你的宿主

### Orca · 现成的[薄适配层](adapters/orca/README.md)

**① 给现有 Bot 挂载（1 分钟）**

打开 `~/.orca/bots/<bot>/SOUL.md`，把[轻地图](adapters/orca/templates/bot-mount-map.md)的 10 行粘到 `## Never` 之前，保留原有内容。也可以直接把这句话发给目标 Bot。

> 读取 `~/.agent-core/adapters/orca/templates/bot-mount-map.md` 并挂载到你的 `SOUL.md`，保留原有的 `## Never`。

**② 按同一模板建多个 Bot**

在 Orca 界面新建空白 Bot，发上面那句话即可。也可以让主 Bot 替换 `<name>` 和职责后运行下面的命令，把地图预填到卡片里，收到后点「Create bot」。PowerShell 写法见[接入指南](adapters/orca/README.md)。

```sh
orca bot create --offer --name <name> --purpose '负责项目交付' --does "$(cat ~/.agent-core/adapters/orca/templates/bot-mount-map.md)"
```

所有 Bot 都指向同一个 `~/.agent-core`。`routing/` 改一次，各 Bot 下次读取就生效。`memory/episodes/` 按项目分目录，全局只读召回，能跨 Bot、跨项目查原文。重要交付由负责结单的 Bot 追加一张胶囊。

**③ 派发、结单与回溯**

派发和续派照[启动模板](adapters/orca/templates/orca-launch.md)选参数。大事结单后单向导出，隔月只记得几个词也能查。把尖括号换成实际值。PowerShell 下若脚本路径里的 `~` 未展开，先运行 `cd ~/.agent-core`，再去掉脚本路径的 `~/.agent-core/` 前缀。

```sh
python -B ~/.agent-core/adapters/orca/export_episode.py --item <n> --project <project>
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
选执行者时可参考 routing/policy.md，查 routing/bindings.json 的槽位，用 routing/catalog.json 核对能力。
没配路由也能查共享记忆。运行 python -B core/recall.py --query "<线索>" 跨项目检索。
用 python -B core/recall.py show <id> 核对原文、否定项和后续变更。
大事收口时，有写权限就顺手在 memory/episodes/<项目>/YYYY-MM-DD-<唯一ID>.md 新建一张纯文本胶囊。
写下取舍、踩坑、证据和下次会搜的词，去掉隐私和凭据，保留旧记录。
```

需要自动导出宿主任务记录或封装派发时，再按[适配约定](adapter-contract.md)在 `adapters/<host>/` 下补一层薄适配。

### 目录速查

| 入口 | 从这里开始 |
| --- | --- |
| [routing/](routing/policy.md) | 槽位、升档与能力探针 |
| [memory/](memory/README.md) | 胶囊写法与 20 条召回样例 |
| [core/](core/) | 解析、凭据检测、原子写入和本地检索 |
| [adapter-contract.md](adapter-contract.md) | 派发、续派、审批、导出与启动 |
| [adapters/orca/](adapters/orca/README.md) | Bot 挂载、派发模板与单向导出 |
| [adapters/okf_kc/](adapters/okf_kc/README.md) | OKF v0.3 + Knowledge Compiler 零魔改桥接 |

天枢按 Clean Architecture 隔离依赖。`core/` 定义记忆端口和检索规则，`routing/` 独立负责路由。`adapters/orca/` 对接宿主，`adapters/okf_kc/` 对接知识库，两者只向内依赖核心，互不导入。

## 隐私与安全

`.gitignore` 默认排除本机的 `routing/catalog.json`、`routing/bindings.json`、`memory/episodes/**/*.md` 和整个 `memory/vault/`（含本地编译知识库与同步的原始胶囊）。快照可能含模型目录和代理端口，胶囊可能含项目细节。请勿强制添加这些文件，原始任务导出和凭据也应留在仓库外。

跨机同步时，可用独立私有仓库管理记忆目录。共享前运行 `python -B core/recall.py check` 并人工复核内容和访问权限。检查器只能识别部分凭据。可在本机设置逗号分隔的 `AGENT_CORE_PRIVATE_TERMS`，让单测额外检查公开文件中的敏感词。

[MIT License](LICENSE)
