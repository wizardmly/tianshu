# PowerShell 派发与续派

首次按[路由协议](../../../routing/policy.md)复制 `routing/*.example.json`，或用 `routing/probe_models.py` 生成 `routing/catalog.json` 后配置本机绑定。

按需从 `routing/bindings.json` 选配置并替换尖括号参数。示例展示两种参数写法，主控可按现场选择执行者。保留本机网关和环境。派发时绑定条目，业务仓重要改动使用独立工作区和异构盲审，避免在 Bot 主目录编码。只读审查和独立验收写清边界与冻结 SHA。

```powershell
$ORCA = if ($env:ORCA_CLI_COMMAND) { $env:ORCA_CLI_COMMAND } else { 'orca' }

# 新需求
& $ORCA orchestration worker-start --environment local --item <n> `
  --worktree new-child --repo <repo> --name <short-name> `
  --agent codex --model <model> --effort <effort> --spec-file <brief.md>

# 已选工作区，含攻坚、同构大窗口接力和反向盲审
& $ORCA orchestration worker-start --environment local --item <n> `
  --worktree <selector> --agent codex --model <model> --effort <effort> `
  --spec-file <brief.md>

# 方案、异构盲审、净环境验收或快查，强度已含在精确标识中
& $ORCA orchestration worker-start --environment local --item <n> `
  --worktree <selector> --agent antigravity --model <model> --spec-file <brief.md>

# 同档续派
& $ORCA orchestration send --environment local --to dispatch:<id> --item <n> `
  --subject '<topic>' --body-file <followup.md>
```

续派不能热切强度。换档前确认旧写者已停，给新会话补充必要现场，交接长短按需决定。双盲首轮分别提供独立任务书，后续只传需要质证的分歧。

每份新任务书还要写明 `context_scope` 和允许使用的证据范围。默认 scope 是当前主控子聊天，其他会话内容只能作为未验证目录线索。跨 scope 复用必须由主控显式写入任务书，并附需求 ID、工作区、仓库、分支和冻结 HEAD。不要把一个子聊天的完整上下文自动复制到另一个子聊天。

## 复杂或并行任务书按需补充项

以下条目按实际需要填写，简单任务不必套用：

- **并行边界与共享资源**：写明本 Worker 负责的文件/模块、禁改公共文件或合入约定，以及独占运行资源（如单机 GPU 串行、端口、测试库）。
- **验证范围与证据复用**：写明须自证的命令，或附可复用的既有验证证据（冻结 SHA、环境、命令与结果）；只读盲审与独立验收首轮不注入作者自述。
- **熔断与续派**：熟悉模块的同档迭代优先 `send` 复用原会话；连续同错且无新证据或关键假设被推翻时及时停止并回报主控重评。
- **非 Git 回退备份**：若任务涉及修改或清理未被 Git 跟踪的本地配置、数据或二进制，写明仓外备份目录与恢复方式，汇报备份路径，**禁止 Worker 自行删除备份**（留待人类最终验收确认后再清理）。
