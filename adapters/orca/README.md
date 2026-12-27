# Orca 接入指南

## 第 1 步 · 挂载到现有 Bot

主 Bot 和项目 Bot 都可自由命名。把 `<bot>` 换成你的 Bot 名称，将 [10 行轻地图](templates/bot-mount-map.md)粘到 `~/.orca/bots/<bot>/SOUL.md` 的 `## Never` 之前，保留 Bot 原有职责和限制。也可以直接发给它这句话。

> 读取 `~/.agent-core/adapters/orca/templates/bot-mount-map.md` 并挂载到你的 `SOUL.md`，保留原有的 `## Never`。

在 `~/.agent-core` 下运行 `python -B core/recall.py init` 初始化共用的 `memory/vault/`。已有旧版记忆时先按[迁移指南](../../memory/README.md)在仓外备份并预演迁移。

只用导出与召回可以跳过路由。首次配置路由时只复制本机还没有的文件。

```sh
cp routing/catalog.example.json routing/catalog.json
cp routing/bindings.example.json routing/bindings.json
```

示例里是占位符。可用 `python -B routing/probe_models.py --write-catalog routing/catalog.json` 更新本机快照，再按[路由协议](../../routing/policy.md)核对可用模型、强度和禁用项，手动更新 `routing/bindings.json`。

## 第 2 步 · 一份地图，多种分工

- **玩法 A · 单 Bot 加临时支线**。主 Bot 按需派发 Worker，收回结果后由主 Bot 导出一次。
- **玩法 B · 主 Bot 加项目 Bot**。主 Bot 协调，项目 Bot 各自结单。共用同一份 `routing/`，下次读取就能用到更新。原始事件在 `memory/vault/raw/episodes/` 下按项目分区。主会话可跨项目召回，子会话按 `context_scope` 隔离。

玩法 B 可以在界面新建空白 Bot，发第 1 步那句话。也可以让主 Bot 在聊天里运行下面的 PowerShell 命令，把整份地图预填到创建卡片。替换名称和职责，核对卡片后点「Create bot」。

```powershell
$map = Get-Content -Raw -Encoding utf8 ~/.agent-core/adapters/orca/templates/bot-mount-map.md
orca bot create --offer --name '<name>' --purpose '负责项目交付' --does "$map"
```

## 第 3 步 · 派发、结单、隔月召回

**派发**时按[启动模板](templates/orca-launch.md)选槽位、工作区和任务书。续派沿用原会话，换档时按模板交接。

**结单**时在 `closeNote` 里用自然语言写清取舍和首审坑点。旧式 `对象｜动作｜检索词｜证据` 也能读。留空时只把描述、验收条件或标题当作线索。

以下在 `~/.agent-core` 下运行。把 `42` 和 `demo` 换成条目号和项目名，先预演核对路径，再单向写入胶囊。导出器只读 Orca，不改任务或配置。

```sh
python -B adapters/orca/export_episode.py --item 42 --project demo --dry-run --json
python -B adapters/orca/export_episode.py --item 42 --project demo
```

导出器以 OKF v0.3 格式直接写入 `memory/vault/raw/episodes/`，保留项目和归档子目录。自定义库可设置 `KC_VAULT_PATH` 或传 `--vault`，导出和召回选用同一库。用 `python -B core/recall.py status` 查看未编译事件，用 `python -B core/recall.py check --strict` 体检。

**隔月召回**时先搜记得的词，再把命中的 ID 或路径填进第二条命令，读原文并核对替代关系。`--prefer-project` 只在同分时优先当前项目，其他项目也能搜到。

```sh
python -B adapters/orca/recall.py query "断网 缓存 时区" --prefer-project demo --include-raw
python -B adapters/orca/recall.py show "<ID或路径>"
```

Orca 召回入口为子会话自动注入 `--role child --scope current`。直接调用 `python -B core/recall.py query "缓存" --include-raw` 或 `show`、`check` 时，子会话须自行附上这两个参数。跨 scope 读取须有明确授权，并通过[实时 Git 边界核验](../../routing/policy.md)。

### 已有 JSON 时直接导入

原始文件放在库外。批量示例先预演，核对后去掉 `--dry-run` 写入。条目详情的事件能补足首审线索，列表只处理所给页。按来源任选一条。

```sh
python -B adapters/orca/export_episode.py --from-file ../item.json --project demo
python -B adapters/orca/export_episode.py --from-list ../items.json --dry-run --json
```

项目优先取显式参数，再看项目标记、标题前缀和工作区。路径只取 `workspaces`、`repos` 或 `projects` 后的第一级目录。无法安全推断时归入 `_general`，显式指定非法项目名会拒绝导出。

数字时间戳按 UTC 记日。默认跳过已有文件，`--force` 仅用于已做仓外备份且明确授权的同路径重导。决定反转请另立新条。批量按条处理，拒绝项返回非零并标明序号。摘要及首审线索可能截短，完整结论请回查原条目和冻结 SHA。

### 可选 · 按需整理 Codex 侧栏

在仓库根目录先运行第一行预览，核对后运行第二行。工具只读本地状态库，通过官方 `codex app-server` RPC 将未归档的 Orca 会话移入可折叠的 `Orca Workers` 分区，补齐标题并保留自定义名称。找不到数据库或结构不兼容时会报错退出。

macOS、Linux 和 Windows PowerShell

```sh
python -B adapters/orca/tidy_codex_threads.py --dry-run
python -B adapters/orca/tidy_codex_threads.py
```

无需后台常驻或开机自启。已打开的 Codex Desktop 窗口可能需要重启才能刷新侧栏缓存。
