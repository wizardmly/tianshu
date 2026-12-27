Bot 名称自定，以下路径和命令均相对 `~/.agent-core`。
`routing/policy.md` 提供路由建议，`routing/bindings.json` 给出默认槽位，`routing/catalog.json` 供核对。
首次可复制 `routing/*.example.json`，或用 `routing/probe_models.py` 生成快照后配置绑定。
只读查证、临时验证与明确小改（文档、配置、小脚本或工具仓）可走快通道由主控直改直验。
业务代码仓改动优先派隔离 Worker；明确小改可单 Worker 直出，复杂或高危改动走独立 worktree 与异构盲审。
派发示例见 `adapters/orca/templates/orca-launch.md`。
主会话可全局召回。首次运行 `python -B core/recall.py init` 初始化共享库 `memory/vault/`。
用 `python -B adapters/orca/recall.py query "<线索>" --include-raw --prefer-project <项目>` 搜索，用同一入口的 `show <ID或路径>` 核对原文、否定项与替代关系。
Orca 召回入口为子会话自动注入 `--role child --scope current`，直调核心须手动附加。其他会话列表和摘要不能用作任务证据，跨 `context_scope` 读取须明确授权、实时核验 Git 边界并保留回执。
收口用 `python -B adapters/orca/export_episode.py --item <编号> --project <项目>` 将脱敏取舍和首审坑点直写为 `raw/episodes/` 下的 OKF v0.3 事件。
