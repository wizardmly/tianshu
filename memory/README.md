# 共享记忆

每条一个 UTF-8 文件，存放在 `memory/episodes/<project>/YYYY-MM-DD-<id>.md`。通用或跨项目事项放 `_general/`。能读取这个目录的宿主都可跨项目检索。胶囊默认不进公开 Git 仓库，跨机同步可另用私有仓库。

召回无需 `catalog.json` 或 `bindings.json`。需要路由时，按[路由协议](../routing/policy.md)复制 `routing/*.example.json`，或用 `probe_models.py` 生成本机快照后配置绑定。

推荐约二十行，顺手写三段即可。小事几行，大事二三十行，由记录者拿捏，标题和段落都可省略。

1. 做了什么，哪些明确保留、排除或未完成。
2. 临时执行者踩过的坑、首审独有缺陷及复核证据。
3. 隔月可能想起的模糊问法、别称和关键词。

导入的 `closeNote` 可以是普通自然语言，无需凑字段。旧式 `对象｜动作｜检索词｜证据` 仍可拆读。空白结单说明只用背景和验收线索补摘要，不推断完成情况。

在仓库根目录创建 `memory/episodes/demo/`，将下面的内容保存为其中的 `2026-03-21-cache-revisit.md`。

```md
---
id: cache-revisit
date: 2026-03-21
project: demo
status: done
supersedes: []
anchors: [缓存, 离线, 断网]
artifacts: [reports/review.md]
---
保留离线缓存，只清理过期项。
一审发现时区边界会误删当天数据。
搜「断网那版」「缓存到底删没删」。
```

可省略头部，工具会从文件名、父目录和正文补齐线索。写入时用全库唯一 ID，按需加 `summary`、`commit_sha` 和指向 L3 脱敏报告的 `artifacts`。推翻决定另写新条，以 `supersedes` 引用旧 ID，不改旧文件。索引反查 `superseded_by`，展示旧文时按提示继续追至最新证据。

先用 `python -B core/recall.py --query "离线缓存" --prefer-project demo` 看索引，再用 `show <id>` 读全文并核实否定项。`show <id> --json` 返回正文、元数据和替代关系。中文按相邻两字检索，英文标识符单独匹配。有查询时按相关度排序，命中同分时优先当前项目。无查询时当前项目排在最前。默认列出前 50 条，可增大 `--limit`，只有 `--project` 主动限定项目。用 `recall-eval.jsonl` 抽查跨月问法，命中关键词后仍需核查证据。

`python -B core/recall.py check` 检查可读性、重复 ID、悬空引用、循环替代与高置信凭据。Git SHA、UUID 和脱敏任务 ID 可保留。写入前仍需人工去除隐私、原始日志和未识别的凭据。异常断电若遗留同名隐藏 `.tmp`，确认没有写者后再清理。

## 可选：接入 OKF v0.3 与 Knowledge Compiler

`memory/episodes/` 是不可变的证据源。`memory/vault/` 是本地编译知识库，`raw/episodes/` 保存胶囊镜像，`wiki/` 存放编译页。纠正决定时追加胶囊，再同步证据。天枢通过 `vault/purpose.md` 注入规则，无需修改上游源码或 Skill。未安装上游时仍可用标准库检索胶囊。

按[接入指南](../adapters/okf_kc/README.md)初始化后，在仓库根目录预演同步，核对后去掉 `--dry-run` 执行写入。

```sh
python -B adapters/okf_kc/cli.py status --json
python -B adapters/okf_kc/cli.py sync-raw --dry-run --json
python -B adapters/okf_kc/cli.py query "离线缓存" --expand-hops 1 --json
python -B adapters/okf_kc/cli.py check --json
```
