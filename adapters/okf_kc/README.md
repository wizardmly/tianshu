# 可选增强 · Google knowledge-compiler

天枢在 `core/` 原生内置 Google OKF v0.3 记忆引擎。只需 Python 3.11+ 标准库即可初始化、检索、查看和检查[完整知识库](../../memory/README.md)。`adapters/okf_kc/` 提供完全可选的零魔改桥接，供需要 PDF、PPTX、Word 提取、WebGL 图谱、官方插件或上游状态检查的用户选用。

原始事件直接写入 `memory/vault/raw/episodes/`，知识页放在同一库的 `wiki/`。桥接与原生 CLI 共用 `memory/vault/`，更换位置时统一指定 `KC_VAULT_PATH` 或 `--vault`，并让上游工具指向同一目录。

## Clean Architecture 依赖方向

- `core/` 只依赖标准库和自身模块。`ports.py` 定义端口，`memory_service.py` 协调记忆访问，`core/okf_format.py` 和 `core/okf_engine.py` 负责格式与引擎，`core/security.py` 执行安全检测，`recall.py` 提供 CLI，`session_scope.py` 和 `context_guard.py` 约束会话边界。子会话的范围和授权由核心核验。
- `adapters/okf_kc/` 只依赖标准库和 `core/`。上游引擎独立安装，无需 Fork 或复制源码。
- `adapters/orca/` 是宿主适配器，仓内只依赖 `core/`，不与 `adapters/okf_kc/` 交叉导入。
- `routing/` 独立负责路由，不导入 `adapters/`、`core/memory_service.py` 或 `core/recall.py`。

`tests/test_architecture_boundaries.py` 通过静态 AST 检查守住这些依赖边界。

## 按需安装

首次建库在仓库根目录运行 `python -B core/recall.py init`，已有 Vault 直接复用。旧库先按[迁移指南](../../memory/README.md)做好仓外备份。以下两种增强可按需选择，详见 [Google 官方安装指南](https://github.com/GoogleCloudPlatform/knowledge-compiler)。

- 需要独立提取和图谱命令时，在独立 Python 环境中安装带提取功能的上游 CLI。安装后可用 `vault-extract --help` 和 `vault-graph --help` 查看参数。
  ```sh
  python -B -m pip install "knowledge-compiler[extract] @ git+https://github.com/GoogleCloudPlatform/knowledge-compiler.git"
  ```
- 需要 Antigravity 插件时，运行以下命令。检查 `hooks.json`，将自动 Hook 保持在 `enabled: false`，避免后台静默写盘。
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

在仓库根目录运行。`init` 仅用于首次建库，已有库从 `status` 开始。

```sh
python -B adapters/okf_kc/cli.py init
python -B adapters/okf_kc/cli.py status --check-upstream --json
python -B adapters/okf_kc/cli.py query "<线索>" --expand-hops 1 --json
python -B adapters/okf_kc/cli.py show "<ID或路径>" --json
python -B adapters/okf_kc/cli.py check --strict --json
```

- 全局模式下，`status` 加 `--check-upstream` 可查看上游状态。
- `show` 用于核对原文、信任分级与替代关系。
- `query` 可加 `--include-raw` 纳入原始证据。`--project` 限定项目，`--prefer-project` 仅优先指定项目。
- 主会话默认可查全局知识页。受限子会话和指定单个 scope 的查询须遵循范围限制，不能借助全局知识页读取其他范围的内容。
- 子会话使用 `--role child --scope current`。跨会话读取须先获得明确授权，再按[边界门禁](../../routing/policy.md)提供 `--scope`、`--allow-cross-scope`、`--requirement`、`--workspace`、`--repo`、`--expected-branch` 和 `--expected-commit`。
- `check` 加 `--strict` 可执行严格检查。全局检查仍校验 `raw/` 附件的路径和文件名，无法按 UTF-8 解码的非 Markdown 附件仅列入 `binary_assets`。所有 Markdown 文件和 `wiki/` 下的文件若无法按 UTF-8 解码，检查会失败。

## 跟进上游更新

1. 运行 `python -B adapters/okf_kc/cli.py status --check-upstream --json`，只读查看状态。
2. 确认无冲突且所有自动 Hook 仍为 `enabled: false` 后，通过官方渠道升级包或插件。升级后复核 Hook 设置。
3. 运行 `python -B -m unittest discover -s tests -v` 和 `python -B adapters/okf_kc/cli.py check --strict --json`，验证依赖边界与本地知识库。
