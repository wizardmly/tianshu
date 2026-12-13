# 天枢 (Tianshu)

**给工具不拴链子（Give AI agents a compass, not a cage.）**

天枢给任意 Agent 和宿主提供两件工具：用 JSON 做弹性模型路由，用 Markdown 胶囊共享和召回记忆。宿主保留任务调度、权限和会话管理，无需迁入新框架。核心只用 Python 3.11+ 标准库，无需常驻服务、数据库或 API 密钥。

- **临时 Worker 退出后，谁还记得首审发现的坑？** 结单时留下几行取舍、证据和检索词。多个 Bot 共用一个目录，换个项目也能搜到原文。决定变了，用 `supersedes` 指向旧记录。
- **换宿主后，如何沿用选模型的规则？** 能力快照记录本机可用项，槽位表记录批准使用的模型、强度与兜底选择。适配器把槽位映射到宿主参数，更新快照不会修改绑定。

## 三步上手

### 1. 克隆到本机

```sh
git clone https://github.com/wizardmly/tianshu.git ~/.agent-core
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
python -B core/recall.py check
python -B -m unittest discover -s tests -v
```

新库的列表为空，检查结果应为 `checked: 0`，无错误。按[记忆示例](memory/README.md)保存第一条胶囊后，重跑查询，用 `python -B core/recall.py show cache-revisit` 阅读原文。

## 目录与接入

| 入口 | 从这里开始 |
| --- | --- |
| [routing/](routing/policy.md) | 查看槽位、升档与交接规则，按需运行探针 |
| [memory/](memory/README.md) | 编写胶囊，用 20 条中性查询抽查召回效果 |
| [core/](core/) | 解析、凭据检测、原子写入和本地检索 |
| [adapter-contract.md](adapter-contract.md) | 查看派发、续派、审批、导出与启动五个动作 |
| [adapters/orca/](adapters/orca/README.md) | 参考启动模板与单向导出器 |

接入 pi、Claude Code 或其他宿主，可以先实现 `bootstrap` 和 `export_episode`。启动时把项目名和查询词交给 `recall.py`，结束时把脱敏结论写成胶囊。需要调度时，再把所选槽位转换为宿主支持的参数。

## 隐私与安全

`.gitignore` 默认排除本机的 `routing/catalog.json`、`routing/bindings.json` 和 `memory/episodes/**/*.md`。快照可能含模型目录和代理端口，胶囊可能含项目细节。请勿强制添加这些文件，原始任务导出和凭据也应留在仓库外。

跨机同步时，可用独立私有仓库管理记忆目录。共享前运行 `recall.py check` 并人工复核内容和访问权限。检查器只能识别部分凭据。可在本机设置逗号分隔的 `AGENT_CORE_PRIVATE_TERMS`，让单测额外检查公开文件中的敏感词。

[MIT License](LICENSE)
