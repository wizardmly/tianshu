核心工具箱在 `~/.agent-core`，按需取用。
`routing/policy.md` 提供路由建议，`routing/bindings.json` 给出默认槽位，`routing/catalog.json` 供核对。
首次可复制 `routing/*.example.json`，或用 `routing/probe_models.py` 生成快照后配置绑定。
只读查证、临时验证与明确小改（文档、配置、小脚本或工具仓）可走快通道由主控直改直验。
业务代码仓改动优先派隔离 Worker；明确小改可单 Worker 直出，复杂或高危改动走独立 worktree 与异构盲审。
派发示例见 `adapters/orca/templates/orca-launch.md`。
共享记忆在 `memory/episodes/`，各项目默认可读。
在核心目录运行 `python -B core/recall.py --prefer-project <项目> --query "<线索>"`。
用 `python -B core/recall.py show <id>` 查原文、否定项和替代关系。
大事收口可用 `python -B adapters/orca/export_episode.py --item <编号>` 记下取舍和首审坑点。
