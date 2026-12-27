# OKF v0.3 与 Knowledge Compiler

天枢保留原始胶囊，用本地 vault 编译可检索的知识页。未安装上游时，检索自动降级到天枢的纯标准库胶囊检索。

## Clean Architecture 依赖方向

- `core/` 只依赖标准库和自身模块。`ports.py` 定义端口，`memory_service.py` 协调记忆访问，`capsule.py` 和 `recall.py` 处理胶囊与检索，`session_scope.py` 和 `context_guard.py` 约束会话边界。端口刻意不向上游透传原始胶囊读取参数。
- `adapters/okf_kc/` 只依赖标准库和 `core/`。上游引擎独立安装，无需 Fork 或复制源码。
- `adapters/orca/` 是宿主适配器，仓内只依赖 `core/`，不与 `adapters/okf_kc/` 交叉导入。
- `routing/` 独立负责路由，不导入 `adapters/`、`core/memory_service.py` 或 `core/recall.py`。

`tests/test_architecture_boundaries.py` 通过静态 AST 检查守住这些依赖边界。

## 安装与初始化

从 [GoogleCloudPlatform/knowledge-compiler](https://github.com/GoogleCloudPlatform/knowledge-compiler) 安装。上游核心只需 `pyyaml`，需要提取文档时可将包名换成 `knowledge-compiler[extract]`。以下示例假定仓库位于 `~/.agent-core`。

```sh
python -B -m pip install "knowledge-compiler @ git+https://github.com/GoogleCloudPlatform/knowledge-compiler.git"
vault-init --target "$HOME/.agent-core/memory/vault" --json
```

可选安装 Antigravity 插件。保留 `hooks.json` 中所有自动 Hook 的默认设置 `enabled: false`，避免后台静默写盘。

```sh
agy plugin install https://github.com/GoogleCloudPlatform/knowledge-compiler
```

## 在 vault/purpose.md 中写入编译规则

将以下约定补入 `memory/vault/purpose.md`，无需改动上游 Skill。

- `raw/episodes/` 中的证据不可变。纠错时追加新胶囊并引用旧 ID。
- 架构页和决策页保留原文的否定项、明确排除的范围及适用条件。
- 坑点页保留首审发现的线索，并反链到回归测试。
- AI 编译页不得虚构 `verified:`，只记录实际核验过的结果。
- 凭据、绝对路径和未经核验的子会话草稿一律不得进入 `wiki/`。

## 常用命令

在仓库根目录运行。首次同步前可先加 `--dry-run` 核对写入范围。

```sh
python -B adapters/okf_kc/cli.py status --json
python -B adapters/okf_kc/cli.py sync-raw --json
python -B adapters/okf_kc/cli.py query "<线索>" --expand-hops 1 --json
python -B adapters/okf_kc/cli.py check --json
```

- `status` 加 `--check-upstream` 可查看上游状态。
- `sync-raw` 将胶囊同步到 `raw/episodes/`，支持预演 `--dry-run` 和强制同步 `--force`。若配置了 `AGENT_CORE_PRIVATE_TERMS`，文件名、相对路径或内容含私词的胶囊会被拒绝同步。
- `query` 可加 `--include-raw` 纳入原始证据。`--project` 限定项目，`--prefer-project` 仅优先指定项目。
- 受限子会话和指定单个 scope 的查询会跳过全局 `wiki/`，只检索该 scope 的胶囊。主会话默认可查全局知识页。子会话只有在显式请求全局范围（如 `--scope all`）并通过跨会话授权校验后才能查询知识页。
- 子会话使用 `--role child`。跨会话读取须先获得明确授权，再按[边界门禁](../../routing/policy.md)提供 `--scope`、`--allow-cross-scope`、`--requirement`、`--workspace`、`--repo`、`--expected-branch` 和 `--expected-commit`。
- `check` 加 `--strict` 可执行严格检查。

## 跟进上游更新

1. 运行 `python -B adapters/okf_kc/cli.py status --check-upstream --json`，只读查看状态。
2. 确认无冲突且所有自动 Hook 仍为 `enabled: false` 后，通过官方渠道升级包或插件。升级后复核 Hook 设置。
3. 运行 `python -B -m unittest discover -s tests -v` 和 `python -B adapters/okf_kc/cli.py check --json`，验证依赖边界与本地知识库。
