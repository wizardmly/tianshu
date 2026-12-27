# 天枢记忆库 · Google OKF v0.3

天枢原生引擎只用 Python 3.11+ 标准库。所有宿主共用一个 Vault，默认是仓库根目录下的 `memory/vault/`。可用环境变量 `KC_VAULT_PATH` 或命令参数 `--vault` 指定其他位置。导出和召回应指向同一目录。无需配置模型路由或安装外部工具。

## 一份原文，多种整理方式

```text
memory/vault/
├── raw/episodes/     不可变的原始事件，按项目保留子目录
├── wiki/
│   ├── sources/      来源摘要与出处
│   ├── entities/     实体及其关系
│   ├── concepts/     术语、概念和边界
│   ├── patterns/     可复用的做法和踩坑记录
│   └── synthesis/    跨来源归纳与决策
├── index.md          导航
├── log.md            变更记录
└── purpose.md        本库用途、编译规则与隐私约束
```

在仓库根目录运行 `python -B core/recall.py init`。收口时让 [Orca 导出器](../adapters/orca/README.md)直接写入原始事件，或按下面的示例手写 UTF-8 Markdown。把值得复用的结论编成知识页，保留原文的否定项、证据和适用条件。查看待整理事件用 `status`，直接搜原文用 `query` 加 `--include-raw`。

## 两份可以配对使用的示例

[OKF v0.3 §4.1](https://github.com/open-knowledge-format/open-knowledge-format/blob/main/SPEC.md) 规定概念文档的 Frontmatter 要有非空 `type`。天枢用 `x-tianshu-*` 扩展记录唯一 ID、项目、会话范围、提交 SHA、检索词、Bot 和条目号。下面的标识和提交均为演示值。实际写入时沿用任务的 `context_scope`，只填有依据的来源字段，缺少核验记录就省略 `verified`。

### 原始事件

保存为 `raw/episodes/demo/2026-03-21-cache-review.md`。每个事件一个文件，ID 在库内唯一。

```md
---
type: Episode
title: 保留离线缓存
description: 只清理已过期项，修正跨时区误删。
tags: [缓存, 离线]
status: stable
x-tianshu-id: cache-review
x-tianshu-project: demo
x-tianshu-scope: demo-cache
x-tianshu-commit-sha: "0123456789abcdef0123456789abcdef01234567"
x-tianshu-anchors: [断网, 时区, 缓存到底删没删]
x-tianshu-bot: demo-bot
x-tianshu-item: 42
---

# 保留离线缓存

只删除到期的记录，保留断网读取能力。没有修改容量上限。
首审发现按本地日期比较会误删当天数据，回归用例覆盖了跨时区午夜。
```

### 编译知识页

保存为 `wiki/patterns/cache-expiry.md`。来源路径指向上面的原始事件。知识页有独立 ID，正文说明结论适用于什么场景。

```md
---
type: Pattern
title: 跨时区判断缓存过期
description: 离线缓存按到期时刻清理，避免按本地日期误删。
tags: [缓存, 过期策略]
status: draft
sources:
  - resource: ../../raw/episodes/demo/2026-03-21-cache-review.md
    title: 保留离线缓存
x-tianshu-id: cache-expiry
x-tianshu-project: demo
x-tianshu-scope: demo-cache
x-tianshu-commit-sha: "0123456789abcdef0123456789abcdef01234567"
x-tianshu-anchors: [跨时区, 午夜, 过期清理]
x-tianshu-bot: demo-bot
x-tianshu-item: 42
---

# 跨时区判断缓存过期

缓存按时刻过期时，统一比较时间基准。回归测试要覆盖时区切换前后的午夜。
容量淘汰另行处理。原始事件见 cache-review。
```

新建知识页后，在 `wiki/index.md` 中添加指向 `patterns/cache-expiry.md` 的链接，或在根目录 `index.md` 中链接到 `wiki/patterns/cache-expiry.md`，以通过全局 `check --strict` 的孤立页检查。

决定变更时追加新事件，注明旧事件 ID 和反转原因，绝不回写原始事件。知识页被替代时，可在旧页标记 `status: deprecated`，用 `superseded_by` 指向新页路径。看到替代提示后继续读新页，回查原始事件与提交。不要把检索排名或草稿当作核验结果。

## 原生 CLI

以下命令都在仓库根目录运行。参数中的尖括号表示待替换值。

| 命令（接在 `python -B core/recall.py` 后） | 用途 |
| --- | --- |
| `init [--force]` | 初始化 Vault。已有内容先备份，确认需要重建时才使用强制选项。 |
| `status [--check-upstream]` | 查看引擎、可见知识页与未编译事件 `uncompiled_episodes`。仅全局模式统计旧目录余项 `legacy_episodes_remaining` 并支持上游检查。 |
| `query "<线索>" [--limit N] [--expand-hops {0,1}] [--include-raw] [--project P] [--prefer-project P]` | 默认仅搜 `wiki/`，最多返回 10 条。用 `--limit` 改变上限，`--include-raw` 纳入原始事件。`--project` 限定项目，`--prefer-project` 仅调整优先级。 |
| `list [--query "<线索>"] [--limit N]` | 默认搜索 `wiki/` 和 `raw/`，不限条数。省略线索时列出全部可见记录，可用 `--limit` 限制条数。 |
| `show <id_or_path>` | 按 ID 或路径读取原文，查看信任分级和 `superseded_by` 提示。 |
| `check [--strict]` | 扫描凭据、本机路径和已配置私词，检查断链、环路并执行原生 OKF v0.3 Lint。可开启严格检查。 |
| `migrate-legacy [--legacy-dir PATH] [--dry-run] [--force]` | 一次性迁移旧事件。可指定来源、预演或在确认后强制重导，始终保留源文件。 |

```sh
python -B core/recall.py status --json
python -B core/recall.py query "断网 缓存" --prefer-project demo --include-raw --limit 5 --expand-hops 1
python -B core/recall.py show cache-review --json
python -B core/recall.py check --strict
```

全局体检会校验 `raw/` 附件的路径和文件名，将无法按 UTF-8 解码的非 Markdown 附件列入 `binary_assets`，不阻断检查。所有 Markdown 文件及 `wiki/` 下的文件均须使用 UTF-8。

[跨月召回样例](recall-eval.jsonl)可用于抽查模糊问法。需要 PDF、PPTX、Word 提取、WebGL 图谱或官方插件时，可按需叠加 [knowledge-compiler 桥接](../adapters/okf_kc/README.md)。

### 子会话与跨范围读取

状态、查询、查看和体检均支持 `--json` 以及下列边界参数。主会话可全局召回。子会话直接调用核心时始终传 `--role child --scope current`，Orca 召回入口会自动注入这两个参数。限定范围时只使用当前授权范围内的证据，不能用全局知识页绕过隔离。

```sh
python -B core/recall.py query "缓存" --role child --scope current --include-raw
```

仅当任务明确授权跨 scope 读取时，按[需求边界门禁](../routing/policy.md)提供完整回执。引擎实时核对工作区内的仓库、分支与 HEAD，缺项或不符即停止。

```sh
python -B core/recall.py query "缓存" --include-raw --role child --scope "<目标范围>" --allow-cross-scope --requirement "<需求ID>" --workspace "<隔离工作区>" --repo "<工作区内仓库>" --expected-branch "<分支>" --expected-commit "<完整SHA>"
```

## 从旧版一次性迁移

旧的 `memory/episodes/` 已废弃，只作为迁移来源。新记录直接写入 Vault。

1. 暂停旧写者。先将旧目录和已有 Vault 备份到仓外受限目录，记录原位置、时间和恢复命令，确认备份可读。**人类最终验收确认前严禁删除备份。**
2. 初始化目标库并预演。若旧目录已移位，预演和正式迁移都传同一个 `--legacy-dir`。核对条数、相对子路径和冲突。
   ```sh
   python -B core/recall.py init
   python -B core/recall.py migrate-legacy --dry-run
   ```
3. 确认后迁移，按原相对子路径写入 `raw/episodes/`。遇到冲突先比对原文，不要直接加 `--force`。
   ```sh
   python -B core/recall.py migrate-legacy
   python -B core/recall.py status --json
   python -B core/recall.py check --strict
   ```
4. 用 `query "<线索>" --include-raw` 检索，再用 `show` 抽查原文、范围和替代关系。迁移命令绝不删除源文件，核对余项时要区分旧文件仍在与目标缺失。若需回退，先停写并保全新记录，再依据恢复清单还原。

默认 Vault 与旧目录均被 Git 忽略。自定义路径须自行限制访问和版本跟踪。写入前去除原始日志片段、凭据和本机路径，可在本机设置逗号分隔的 `AGENT_CORE_PRIVATE_TERMS` 拦截私词。共享前再运行体检并人工复核。
