# Orca 薄适配

[启动模板](templates/orca-launch.md) 只映射派发与续派，[地图](templates/bot-mount-map.md) 可按需挂载。导出器只读 Orca，单向写共享库，不反向更新任务或配置。

导出无需路由配置。首次派发前，按[路由协议](../../routing/policy.md)从 `routing/*.example.json` 复制出 `catalog.json` 和 `bindings.json`，也可用 `probe_models.py` 生成快照，再核对本机绑定。

- 玩法 A · 主控 Bot 和临时支线共用地图，主控在重要交付结单后导出一次。
- 玩法 B · 主控 Bot 和项目 Bot 共用同一核心目录，各自优先检索当前项目，所属 Bot 负责结单导出。胶囊以 Bot 名与条目号溯源，项目间可交叉召回。

`closeNote` 直接写自然语言即可。旧式 `对象｜动作｜检索词｜证据` 会拆成结论、召回词和证据。留空时只将描述、验收条件或标题作为线索，不推断已经交付。

在仓库根目录任选一个来源。文件模式使用已保存的条目详情或列表 JSON，原始文件放在库外。列表只处理所给页，详情中的事件可补足首审线索。

```sh
python adapters/orca/export_episode.py --item 42 --dry-run --json
python adapters/orca/export_episode.py --from-file item.json --project demo
python adapters/orca/export_episode.py --from-list items.json --root ~/.agent-core
```

项目优先取显式参数，再看项目标记、标题前缀和工作区。路径只取 `workspaces`、`repos` 或 `projects` 后的第一级目录。无法安全推断时归入 `_general`，显式指定非法项目名会拒绝导出。

数字时间戳按 UTC 记日。先预演核对归类，默认跳过已有文件，`--force` 仅用于明确授权的同路径重导。决定反转请另立新条。批量按条处理，拒绝项返回非零并标明序号。摘要及首审线索可能截短，完整结论请回查原条目和冻结 SHA。
