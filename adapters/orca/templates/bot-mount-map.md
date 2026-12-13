核心工具箱在 `~/.agent-core`，按需取用。
`routing/policy.md` 提供路由建议，`routing/bindings.json` 给出默认槽位，`routing/catalog.json` 供核对。
首次可复制 `routing/*.example.json`，或用 `routing/probe_models.py` 生成快照后配置绑定。
只读查证、一次性临时验证和轻量配置维护可由主控直接处理。
业务代码仓实质改动优先派隔离 Worker，重要改动用独立 worktree 和异构盲审。
派发示例见 `adapters/orca/templates/orca-launch.md`。
共享记忆在 `memory/episodes/`，各项目默认可读。
在核心目录运行 `python -B core/recall.py --prefer-project <项目> --query "<线索>"`。
用 `python -B core/recall.py show <id>` 查原文、否定项和替代关系。
大事收口可用 `python -B adapters/orca/export_episode.py --item <编号>` 记下取舍和首审坑点。
