# WorkBuddy MCP

[![checks](https://github.com/Rick2857/codex-workbuddy-MCP/actions/workflows/checks.yml/badge.svg)](https://github.com/Rick2857/codex-workbuddy-MCP/actions/workflows/checks.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](pyproject.toml)

[English guide](README.en.md) · [配置示例](examples/codex.example.toml) · [开发与验证](docs/verification.md) · [贡献指南](CONTRIBUTING.md) · [安全策略](SECURITY.md) · [更新日志](CHANGELOG.md)

用 Codex 等本地 MCP 客户端给 WorkBuddy 安排任务，在后续会话中查询排期、取回执行结果和核对模型参数。服务通过 stdio 通信，无需操作桌面或监听端口。任务由运行中的 WorkBuddy 执行，关闭 MCP 客户端不会撤销排期。

> **适用范围与免责声明**
> 本项目是非官方的第三方适配器，与 WorkBuddy、腾讯及其关联公司没有隶属、赞助或背书关系。它直接读写 Windows 上 WorkBuddy AI（已验证 5.12.5 与 5.13.4）的本地 SQLite 数据库，仅支持单个个人账号；桥接实际使用的表、列、类型或插入约束不兼容，或触发器、账号不匹配时会拒绝操作。版本号本身不再是门禁，详见下方「版本兼容策略」。启用任务可能消耗积分。使用前请自行核对 WorkBuddy 的产品协议与授权范围，账号、数据与费用风险由使用者承担。

## 快速开始

从 PyPI 安装：

```powershell
uvx codex-workbuddy-mcp                 # 直接启动 stdio 服务
uv tool install codex-workbuddy-mcp     # 安装 codex-workbuddy-mcp 与 codex-workbuddy-mcp-client
```

发布由 `.github/workflows/publish.yml` 在创建 GitHub Release 时自动构建并上传（PyPI trusted publishing，仓库不保存令牌）。也可以直接从源码使用：在仓库根目录用 PowerShell 和 uv 安装。以下命令只创建项目内的虚拟环境并运行隔离测试，不注册服务，不读取日常任务。

```powershell
uv sync --locked --python 3.10
uv run --locked python -X utf8 -m unittest -v
```

要查询本机数据，先启动并登录 WorkBuddy，再运行以下只读命令。

```powershell
uv run --locked codex-workbuddy-mcp-client models
uv run --locked codex-workbuddy-mcp-client list
```

也可以从仓库根目录运行 `uvx --from . codex-workbuddy-mcp` 启动 stdio 服务，等待 MCP 客户端连接。日常使用建议让客户端直接启动本项目的虚拟环境，避免启动时重新解析依赖。旧的命令名 `workbuddy-mcp` / `workbuddy-mcp-client` 仍作为兼容别名保留。

### 接入 Codex

已在使用 `workbuddy_local` 的机器无需改动。克隆、编辑和测试这个仓库都不会自动更新独立安装的服务。

新机器可按 [TOML 示例](examples/codex.example.toml)填写本地绝对路径，再把该段配置加到 Codex 用户配置中。示例使用独立的 `workbuddy_project` 名称，默认只读。需要管理任务时，在 `args` 的脚本路径后加上 `'--write'`，在新会话中检查工具列表。

**两个服务名仍指向同一 Windows 账号的任务库。** 在日常机器上做开发验证请用隔离测试。只给可信客户端开放写入权限。

## 工具与命令

| MCP 工具 | CLI 子命令 | 行为 |
| --- | --- | --- |
| `wb_models` | `models` | 查询可选模型、思考开关、推理强度、上下文档位和桥接默认值 |
| `wb_list` | `list` | 分页列出任务及读写模式；`include_deleted` / `include_drifted` 可显式列出已软删除或漂移的桥接任务 |
| `wb_get` | `get` | 查看提示词、工作目录与运行历史：正文/证据按预算分页续读（`offset`/`evidence_offset`），旧 run 用 `runs_cursor` 翻页，`include_deleted=true` 可读已软删除任务，runtime 含实际用量/积分（如可得） |
| `wb_doctor` | `doctor` | 自检版本、表结构、触发器、账号、模型清单、备份、任务数、漂移任务、运行中/疑似卡住的任务与本地预算；`--deep` 的 quick_check 失败会计入 `ok`，`--redact` 脱敏分享用字段 |
| `wb_backups` | `backups` | 列出状态目录下的数据库快照；`check=true`/`--check` 对每份快照只读执行 quick_check 与结构校验 |
| `wb_outbox` | `outbox` | 读取/确认本地完成通知（仅元数据，不含正文）；`ack=true`/`--ack` 读取后删除；已通知/已确认的 run 指纹持久化，之后不会被重复通知 |
| `wb_acp_status` | `acp-status` | 只读 ACP/原生发现探针：报告 WorkBuddy 进程、发现文件键名与候选端口，不连接、不握手、不输出密钥 |
| `wb_wait` | `wait` | 只读等待：等待 `after_run_id` 之后的新 run 进入终止态，返回 run 概览（不含正文）；可选 `after_created_at_ms` 与 MCP 取消失效轮询；检测到完成时自动写入本地发件箱 |
| `wb_create` | `create` | 创建暂停的任务；传 `task_id` 可幂等重试 |
| `wb_create_times` | `create-times` | 按多个本地 `HH:MM`（1–12 个不重复时间）创建一组独立暂停任务，每个时间一个任务；传 `group_id` 可幂等重试（绑定该时间集合与重复规则）；不做自动级联 |
| `wb_configure` | `configure` | 整体替换暂停任务的模型设置，保留排期和提示词 |
| `wb_update` | `update` | 修改暂停任务的标题、提示词或排期 |
| `wb_enable` | `enable --yes` | 启用任务并计算下次执行时间；已 ACTIVE 也会复查权限、目录和模型设置；默认需要用户确认 |
| `wb_run_once` | `run-once --yes` | 让已启用任务立即执行一次，会消耗积分；返回触发前的 `baseline_run_id`、`previous_next_run_at` 与 `triggered_at_ms`；默认需要用户确认 |
| `wb_pause` | `pause` | 暂停后续排期 |
| `wb_pause_all` | `pause-all` | 一键暂停所有 ACTIVE 的桥接任务（不打断排队/运行中的任务，并在结果中列出被跳过的任务） |
| `wb_delete` | `delete --yes` | 软删除已暂停任务，保留历史与文件；默认需要用户确认 |

前七项为只读工具（`wb_models`、`wb_list`、`wb_get`、`wb_doctor`、`wb_backups`、`wb_acp_status`、`wb_wait`），其余九项需要写入权限；`wb_outbox` 不读写 WorkBuddy 数据库，只维护状态目录下的发件箱文件，因此只读模式下也可用。命令行客户端会根据子命令启动对应模式的临时服务。原有 `python server.py [--write]` 与 `python client.py <子命令>` 入口仍可使用。

**写操作确认**：`wb_enable`、`wb_run_once`、`wb_delete` 默认要求用户确认。服务端**先做只读预检**：任务不存在、漂移、排队/运行中、状态不符（如删除未暂停任务、运行未启用任务）或预算超限会直接返回原有错误（`TASK_NOT_FOUND` / `TASK_DRIFTED` / `TASK_BUSY` / `TASK_STATE` / `BUDGET_EXCEEDED` 等），不会弹出确认；已 `ACTIVE` 且复查通过的 `wb_enable` 是无操作，也不弹确认。预检同时计算任务内容指纹（名称/提示词/排期/状态/模型设置等字段的 SHA-256），最终写入事务内再次计算并比对：若确认期间任务被其他客户端或并发调用修改，返回 `TASK_CHANGED`（`details` 带 `task_id / expected_fingerprint / actual_fingerprint`），不执行启用/删除/立即运行，需重新读取并重新确认。客户端支持 MCP elicitation 时，确认提示包含任务名称、状态、排期、启用后的下次执行时间、模型、本地预算（若启用）以及提示词摘要（不可信文本，仅供识别），用户拒绝或取消返回 `USER_DECLINED`；客户端不支持 elicitation 时返回 `CONFIRMATION_REQUIRED`，调用方必须先向用户展示任务并取得明确同意，再传入 `confirmed=true` 重试。命令行客户端对 `enable` / `delete` / `run-once` 需要 `--yes` 表示已获用户授权。`wb_pause_all` **故意不要求确认**：它只暂停桥接自有任务（安全方向）、可通过需确认的 `wb_enable` 恢复，并作为预算超限时的紧急止损通道；它不会触碰非桥接任务。

只读的 MCP 资源提供同样的数据：`workbuddy://tasks`、`workbuddy://tasks/{task_id}`、`workbuddy://tasks/{task_id}/runs/{run_id}`（JSON），另有 `workbuddy://tasks/deleted`、`workbuddy://tasks/drifted`、`workbuddy://tasks/all` 分别包含软删除、漂移或两者兼有的任务；任务集合可用 `workbuddy://tasks/pages/{cursor}`、`workbuddy://tasks/deleted/pages/{cursor}`、`workbuddy://tasks/drifted/pages/{cursor}`、`workbuddy://tasks/all/pages/{cursor}`（把上一页 `next_cursor` 填进路径）翻到下一页。还有两个资源模板 `workbuddy://tasks/{task_id}/runs/{run_id}/pages/{offset}`（按字符偏移翻页一条 run 的正文）与 `workbuddy://tasks/{task_id}/run-pages/{runs_cursor}`（用 `next_runs_cursor` 取更早的 run 概览）。还有两个 prompt 模板：`schedule_digest`（起草一个待审的简报任务）与 `review_task`（启用前汇总任务内容）。`wb_list` 用 `limit`（1–200）和上一次返回的 `next_cursor` 分页，`count` 是符合过滤条件的任务总数，不是本页条数。默认只列出未删除、归属完整的桥接任务；`include_deleted=true` 额外列出已软删除任务（`deleted` / `deleted_at`），`include_drifted=true` 额外列出名称前缀或目录漂移的桥接任务（`drifted` / `drift_reason`），两个标志可同时使用。

### 创建并核对任务

例如对 Codex 说「让 WorkBuddy 每个工作日上午九点汇总三条公开的 AI 新闻，附上来源链接。先给我看排期，确认后再启用。」对应的 `wb_create` 参数如下。

```json
{
  "name": "晨间简报",
  "prompt": "汇总三条公开的 AI 新闻，附上来源链接，只返回文字。",
  "when": "09:00",
  "repeat": "weekdays"
}
```

1. 保存返回的 `id`，用 `wb_get(task_id=...)` 核对提示词、时间和模型。新建任务为 `PAUSED`。
2. 获得授权后调用 `wb_enable`（按上面的确认机制完成确认），记录返回的 `next_run_at`。调用 `wb_create` 时可传入自己的 `task_id`（UUID）：字段完全相同时（包括解析后的模型设置）会返回原任务并把 `idempotent` 置为 `true`（新建时为 `false`），写入超时后可直接重试，不会重复创建；字段不同则拒绝。
3. 后续会话可用 `wb_list` 找回 ID，再用 `wb_get` 取回结果。默认只返回最近 1 条运行且不含正文，先用 `output_chars` 判断有多少内容；需要正文时传 `include_output=true`，配合 `page_size`（400–20000，默认 4000）和 `runs_limit`（1–5）取回，续读同一运行固定 `task_id` 和 `run_id`，把 `next_offset` 传给 `offset`，直到返回空值。要看更早的**其它运行**，把上一次返回的 `next_runs_cursor` 传给 `runs_cursor`（不能与 `run_id` 同时用），每页最多 5 条，直到 `next_runs_cursor` 为空。一次运行含多个子步骤时，`output` 是各步骤正文按顺序拼接的结果，`subrun_count` 给出步骤数。`evidence` 默认返回最多 `page_size` 个字符，`evidence_chars` 是原长度、`evidence_truncated` 标明后续是否还有内容；需要继续读取同一条运行的证据时，固定 `task_id` 与 `run_id`，把 `next_evidence_offset` 传给 `evidence_offset`（保持 `include_evidence=true`），直到 `next_evidence_offset` 为空；`include_evidence=false` 可完全关闭证据。若 WorkBuddy 把某条记录写成无法解析的 JSON，该次运行仍会返回，并在 `parse_errors` 中列出字段名。
4. 改标题、提示词或排期用 `wb_update`（需先暂停，改排期要同时给 `when` 和 `repeat`），不必删了重建。想马上验证已启用任务，用 `wb_run_once`（默认需要用户确认或 `confirmed=true`）：它把 `next_run_at` 设为当前时间，由 WorkBuddy 轮询执行，会消耗积分，排期规则不变。它返回触发前最新一条 run 的 `baseline_run_id`（没有则 null）、`previous_next_run_at` 和触发的 `triggered_at_ms`；把 `baseline_run_id` 传给 `wb_wait(task_id=..., after_run_id=..., after_created_at_ms=triggered_at_ms, timeout_seconds=60)` 即可等待新 run 进入终止态（`timeout_seconds` 0–600，可重复调用，返回 `found` / `finished` / `timed_out` / `elapsed_seconds` 和不含正文的 `run` 概览）；`after_created_at_ms` 会忽略更早创建的 run，有助于减少并发干扰，但仍不是 WorkBuddy 原生的 trigger-id 绑定。再用 `wb_get(task_id=..., run_id=run.run_id, include_output=true)` 取结果。`wb_wait` 只读，不花积分；服务端使用异步轮询，客户端发来的 MCP 取消通知可在约 1 秒内停止轮询（客户端超时本身不会自动发送取消）。检测到 run 完成时会自动写入本地发件箱（可用 `wb_outbox` 读取），运行中且超过 `WORKBUDDY_MCP_STALE_RUN_MINUTES`（默认 30 分钟）未更新的 run 会带 `stale=true`。
5. 要停止任务，等排队或运行中的工作结束后先暂停，再按需软删除（`wb_delete` 同样需要用户确认或 `confirmed=true`）。需要一次性止损时用 `wb_pause_all`：它会暂停所有 ACTIVE 的桥接任务，跳过并列出仍在排队/运行中的任务，不会触碰非桥接任务。停用 MCP 不会停止已排期的任务。软删除后默认 `wb_list` 和常规 `wb_get` 不再显示该任务；需要回看历史时用 `wb_get(task_id=..., include_deleted=true)`，返回的 `deleted=true`、`deleted_at` 标明状态，仍会列出 prompt 与运行记录，但不会因此恢复或启用它。如果已经不知道任务 ID，用 `wb_list(include_deleted=true)` 找回；漂移任务用 `wb_list(include_drifted=true)`，结果带 `drifted=true` 与 `drift_reason`。

### 排期和模型

- 单次任务使用 `repeat="once"` 和带时区的未来时间，例如 `2030-01-02T09:00:00+08:00`。重复任务使用系统本地时间 `HH:MM`，支持 `daily`、`weekdays`（周一至周五，忽略调休）、单个星期代码 `MO` 至 `SU`，或用逗号组合的多个星期（如 `MO,WE,FR`，会按 `MO` 至 `SU` 顺序规范化并去重）。返回的排期时间为 UTC，运行记录时间戳为 Unix 毫秒。**一天多次**：已核对 WorkBuddy 5.13.4 的 `parseRRule` 只按单个整数解析 `BYHOUR`/`BYMINUTE`，原生不支持一条规则里多个时间点；桥接不把它伪装成单条规则，而提供 `wb_create_times`（CLI `create-times`）按多个时间创建一组**相互独立**的暂停任务（同一名称/提示词/重复规则，每个时间一个任务；传 `group_id` 可用确定性 UUID 幂等重试，并把该 `group_id` 绑定到该时间集合与重复规则——用子集或不同规则复用同一 `group_id` 会被 `INVALID_ARGUMENT` 拒绝；不做自动级联更新/暂停/删除），逐个核对后再分别 `wb_enable`。
- 默认使用 `deepseek-v4.1-flash`、`thinking=true`、`reasoning_effort="max"`、`context_window=1000000`。可逐项覆盖。换用其他模型时仅继承兼容设置。默认模型或档位不可用时会拒绝写入，请通过 `wb_models` 选择有效值。
- 推理强度档位完全取自 WorkBuddy 模型清单，不再受内置档位列表限制。桥接默认值可用环境变量覆盖：`WORKBUDDY_MCP_DEFAULT_MODEL`、`WORKBUDDY_MCP_DEFAULT_THINKING`（true/false）、`WORKBUDDY_MCP_DEFAULT_REASONING_EFFORT`（空或 none 表示不指定；thinking=false 时不能指定强度）、`WORKBUDDY_MCP_DEFAULT_CONTEXT_WINDOW`（整数或十进制 K/M；空或 none 表示交给 WorkBuddy 原生默认）。`wb_models` 的 `bridge_defaults` 会反映覆盖后的值，MCP 指令里的默认值描述也会同步；CLI 客户端会把这些变量传给子服务。这些变量配置非法时服务不会崩溃：`wb_doctor.models.ok=false`、`reason=INVALID_CONFIGURATION`、`models.defaults_error` 给出变量名与原值；`wb_models` 仍返回模型清单，把 `bridge_defaults` 置为 `null` 并附 `bridge_defaults_error`；调用时完整显式提供 `model_id`、`thinking`、推理强度与 `context_window`（例如 `thinking=false` 时不必给强度）即可绕过坏默认值继续创建/配置，未提供的字段仍会因 `INVALID_CONFIGURATION` 被拒。
- 数据/状态目录可用环境变量 `WORKBUDDY_MCP_PROFILE`、`WORKBUDDY_MCP_STATE` 覆盖 `~/.workbuddy-ai` 与 `%LOCALAPPDATA%\WorkBuddyMCP`；直接运行服务端也可用 `--profile` / `--state`，CLI 客户端会传递这两个环境变量。
- `wb_configure` 需提供 `task_id` 和 `model_id`。省略的参数会重新应用兼容的默认值。只有允许关闭思考的模型才接受 `thinking=false`，此时不要传推理强度。窗口支持整数或十进制 K/M，1M 等于 1,000,000，窗口大小不会限制累计费用。`wb_update` 只改文字和排期，不动模型设置。
- `wb_get` 顶层返回保存的模型设置。`runs[].runtime` 在能关联到相应后台会话时返回实际模型、推理强度、窗口及用量（`used` / `capacity`）；若 `session_usage.credit_json` 可解析，还返回 `used_credits`（该会话积分 JSON 各数值项之和）。在 WorkBuddy 5.13.4 的真实库中观察到的 `credit_json` 是扁平的“模型 ID → 数值”映射（无嵌套），因此逐项求和口径正确；若未来结构变化为含合计/明细的非扁平结构，该字段会按现有校验规则拒绝推测。模型权益与实际执行由 WorkBuddy 决定。

### 本地积分预算（可选）

- 设置 `WORKBUDDY_MCP_DAILY_CREDIT_LIMIT=<非负数>` 可启用本地“每日观察积分”预算。它只统计**本桥接创建/关联任务**（`[WB-MCP]` 前缀或专用目录）在本地当天（本地午夜起）运行中能读取到的 `session_usage.credit_json` 数值和，与 `runs[].runtime.used_credits` 同口径。
- `wb_doctor.budget` 返回 `ok / limit / spent_today / remaining / exceeded / credited_runs / source`；当 `spent_today >= limit` 时 `exceeded=true`、`budget.ok=false`、顶层 `ok=false`，`wb_enable`（新的启用，不含已 ACTIVE 的幂等复查）与 `wb_run_once` 返回不可重试的 `BUDGET_EXCEEDED`，`details` 带同样的数值。
- **限制**：这是保守的本地守卫，不是 WorkBuddy 计费控制。它只拦桥接发起的 `wb_enable`/`wb_run_once`；已经排期的 WorkBuddy 任务自动到点执行不受此守卫控制。若 `credit_json` 全为 0、缺失、不可解析或写入延迟，预算无法准确反映；设为 0 会拒绝新的执行。不要把它当作硬性费用上限。
- `WORKBUDDY_MCP_DAILY_CREDIT_LIMIT` 非法（非数字、负数、NaN/Inf）时 `wb_doctor.budget` 报 `INVALID_CONFIGURATION`，`wb_enable`/`wb_run_once` 同样拒绝。CLI 客户端会透传该变量给子服务。

### 本地审计、完成通知与卡住检测

- **写入审计**：有写权限时，每次写入类工具调用（`wb_create` / `wb_create_times` / `wb_configure` / `wb_update` / `wb_enable` / `wb_pause` / `wb_pause_all` / `wb_delete` / `wb_run_once`）都会向 `%LOCALAPPDATA%\WorkBuddyMCP\audit.jsonl` 追加一行 JSON，包含 UTC 时间、工具名、任务 ID、结果（`outcome` 为 `OK`/`ERROR`）与错误码、`details` 的键名以及 `status/idempotent/deleted/paused_count/skipped_count` 等摘要字段；**不会记录提示词、任务名或输出正文**。对需要确认的三个工具还记录 `confirmation`（`argument` / `elicitation` / `declined` / `required` / `preflight_failed` / `none`）与 `confirmed` 布尔值（仅 `argument` 或 `elicitation` 为 `true`），用于审计用户同意来源。设置 `WORKBUDDY_MCP_AUDIT=false`（或 `0`/`no`/`off`）可关闭审计。审计写入失败不会影响工具调用。日志默认在超过 `WORKBUDDY_MCP_AUDIT_MAX_BYTES`（默认 2,000,000 字节；`0`/`off`/`none` 关闭轮转）时轮转为 `audit.jsonl.1`–`.3`（保留最近 3 份）；非法值回退默认并在 `wb_doctor.storage.audit_max_bytes_reason` 报 `INVALID_CONFIGURATION`。
- **完成通知（本地发件箱）**：`wb_wait` 检测到 run 进入终态时会自动把一条仅含元数据的通知写入 `%LOCALAPPDATA%\WorkBuddyMCP\outbox\`。`wb_outbox` 会扫描自上次水位以来（首次扫描向前看 24 小时）已完成/失败的桥接 run 并返回待处理通知；每条包含 `task_id`、`task_name`、`run_id`、`status`、`result_success`、`failure_code`、`reason_code`、时间戳与 `detected_at_ms`，不含正文；`wb_outbox(ack=true)` 读取后删除这些文件。扫描按 `(updated_at, run_id)` 游标分页处理**全部**匹配记录（大于 500 条也不会被截断），且只有所有页都处理成功后才推进水位；某批通知写入失败时保留旧水位，下次扫描会重试（已成功写入的靠 `processed` 指纹跳过）。`outbox-state.json` 记录已通知/已确认的 run 指纹（`task_id/run_id` 哈希与 `updated_at`，最多保留最近 2000 条），其读-改-写由跨进程锁文件 `outbox-state.lock` 串行化（等待上限 10 秒，超过 30 秒的陈旧锁会被清理）；水位只增不减，ack 后同一 run 即使之后又被更新也不会重复生成通知。发件箱默认最多保留 `WORKBUDDY_MCP_OUTBOX_KEEP`（默认 500）条，超出时丢弃最旧通知；非法值回退默认并在 `wb_doctor.storage.outbox_keep_reason` 报 `INVALID_CONFIGURATION`。这是纯本地文件，不联网、不起后台进程；需要正文再用 `wb_get(run_id=...)`。
- **疑似卡住的 run**：`wb_get` 返回的 `runs[]` 新增 `stale`（仍处于 `QUEUED`/`IN_PROGRESS` 且最后更新时间早于阈值时为 `true`）与 `stale_seconds`。`wb_doctor.tasks` 新增 `running`（存在排队/运行中 run 或 `running=1` 标记的任务数）、`stale_running`、`stale_running_runs`（`task_id / run_id / status / age_seconds / reason`）；`running` 始终统计，不受阈值配置影响。阈值由 `WORKBUDDY_MCP_STALE_RUN_MINUTES` 设置（大于 0 的有限分钟数，默认 30）；非法时 `wb_doctor.ok=false`、`tasks.stale_reason=INVALID_CONFIGURATION` 并带 `tasks.stale_error`（code/message/env/value），`wb_get` 跳过该标记但仍可读。`redact=true` 会同时脱敏 `stale_running_runs` 的 `task_id` 与 `run_id`。
- **存储概览**：`wb_doctor.storage` 报告 `audit_enabled`、`audit_bytes`、`audit_rotated_files`、`audit_max_bytes`（+`audit_max_bytes_reason`）、`outbox_count`、`outbox_bytes`、`outbox_keep`（+`outbox_keep_reason`），便于观察审计/发件箱占用并发现非法环境变量回退。
- **ACP/原生后端探测**：`wb_acp_status`（CLI `acp-status`）只读检查 WorkBuddy 进程是否存在、`editor-sdk-recent-port.json` 是否存在及其键名/候选端口、`wbipc` 目录条目名；**不打开网络连接、不做 ACP 握手、不认证、不返回发现文件里的密钥值**，`verified` 恒为 `false`。它只是下一步真实适配器的发现探针，不代表 ACP 可用；详见 `docs/acp-backend-evaluation.md`。
- 说明：桥接只做检测，**不会也不应在 DB 层强行取消 run**；疑似卡住时请到 WorkBuddy 界面确认或处理。

### 备份查看与恢复

- `wb_backups(check=true)`（CLI `backups --check`）只读打开每份快照，返回大小、时间、年龄以及 `quick_check` / `schema_ok` / `ok`，不打开运行中的数据库。
- 恢复必须使用脚本而不是 MCP 工具：先完全退出 WorkBuddy，再运行 `uv run --locked python scripts/restore.py <快照文件名或路径> --yes`（可用 `--profile` / `--state`）。脚本分阶段执行：校验待恢复快照的 `quick_check`、结构门禁与账号目录匹配 → 探测当前库是否被占用 → 对当前库先拍一份 `before-restore-*.db` 安全快照（只要求 `quick_check`，**不因当前库结构已漂移/不兼容而阻断**）→ 通过 SQLite backup API 写回并校验待恢复快照。安全快照阶段失败会停止恢复且不动当前库；写回/校验失败会**自动用安全快照回滚**（回滚写入只做 `quick_check` 完整性校验，不要求当前库结构兼容）并在结果中报告 `rolled_back`。若 `tasklist` 仍看到 `WorkBuddy.exe`/`WorkBuddyAI.exe`，默认拒绝；确认已关闭后才可加 `--force`。失败时输出 JSON 带 `phase`（`validate` / `safety_snapshot` / `restore`）、`safety_backup`、`rolled_back`、`rollback_error`。恢复可能丢失快照之后的记录，操作前请自行核对；恢复完成后重新启动 WorkBuddy 并调用 `wb_doctor` 复核。
- 快照是**整库副本**（包含非桥接任务的私人数据），仍然只有最近 20 份/可选最大年龄清理；请按敏感数据处理。`WORKBUDDY_MCP_BACKUP_MAX_AGE_DAYS` 仅对 `before-*.db` 生效，手动保留的其他文件不受影响。

## 错误码

工具出错时返回 `isError: true`。为兼容旧调用，文本内容仍形如 `Error executing tool wb_get: TASK_NOT_FOUND: 找不到该桥接任务…`；同时结果带结构化 `structuredContent`：

```json
{"code": "TASK_NOT_FOUND", "message": "找不到该桥接任务…", "retryable": false, "details": {}}
```

调用方应读取 `structuredContent.code`，不必解析文本或匹配中文描述：

`INVALID_ARGUMENT`、`INVALID_SCHEDULE`、`INVALID_CONFIGURATION`、`BUDGET_EXCEEDED`、`INVALID_MODEL`、`MODEL_UNKNOWN`、`MODEL_CATALOG_UNAVAILABLE`、`MODEL_CATALOG_AMBIGUOUS`、`MODEL_CATALOG_EMPTY`、`TASK_NOT_FOUND`、`TASK_DRIFTED`、`RUN_NOT_FOUND`、`TASK_STATE`、`TASK_CHANGED`、`TASK_BUSY`、`DB_BUSY`、`DB_ERROR`、`READ_ONLY`、`PROFILE_NOT_FOUND`、`SCHEMA_UNVERIFIED`、`ACCOUNT_MISMATCH`、`ACCOUNT_AMBIGUOUS`、`BACKUP_FAILED`、`CONFIRMATION_REQUIRED`、`USER_DECLINED`。

`retryable` 目前只对 `TASK_BUSY` 和 `DB_BUSY` 为 `true`。`TASK_BUSY` 表示目标任务正在排队或运行；`DB_BUSY` 表示 SQLite 数据库正被其它写入方占用（例如 WorkBuddy 正在写入）。两者都可以稍后重试，但原因不同，不应混用。`DB_ERROR` 表示其它 SQLite 读取/写入失败（如数据库文件缺失或损坏），详情带 `cause`（异常类名），应先用 `wb_doctor` 检查。`BUDGET_EXCEEDED` 表示本地每日积分预算已达到，不可重试，`details` 带 `limit / spent_today / remaining / credited_runs`；`INVALID_CONFIGURATION` 表示启动配置非法，也不是重试错误，覆盖 `WORKBUDDY_MCP_DEFAULT_MODEL`、`WORKBUDDY_MCP_DEFAULT_THINKING`、`WORKBUDDY_MCP_DEFAULT_REASONING_EFFORT`、`WORKBUDDY_MCP_DEFAULT_CONTEXT_WINDOW`、`WORKBUDDY_MCP_DAILY_CREDIT_LIMIT`、`WORKBUDDY_MCP_BACKUP_MAX_AGE_DAYS`、`WORKBUDDY_MCP_STALE_RUN_MINUTES`，`details` 通常带 `env` 与 `value`。`CONFIRMATION_REQUIRED` 表示写操作尚未获得用户确认（客户端不支持 elicitation 时需取得用户同意后传 `confirmed=true`）；`USER_DECLINED` 表示用户在确认提示中拒绝或取消；两者 `details` 带 `action`、`task_id`，后者还带 `elicitation_action`。

`TASK_NOT_FOUND` 表示任务不存在或已被软删除；`TASK_DRIFTED` 表示任务仍属于本账号、尚未删除，但名称前缀或专用工作目录已被改动，桥接已停止读写它（详情在错误文本中说明）。这类任务不会被静默忽略：`wb_doctor.tasks.drifted` / `drifted_active` 给出数量，`wb_doctor.tasks.drifted_tasks` 列出 `id / name / status / reason`，便于在 WorkBuddy 中核对或恢复。

被拒绝时先调用 `wb_doctor`：它不会抛错，而是分别报告 WorkBuddy 版本（最近验证版本、实际值、是否已验证）、三张任务表的哈希与兼容状态（`mode` 为 `verified` / `compatible` / `incompatible`，不兼容时带原因）、触发器、账号、模型清单（含 `defaults_error`）、数据库可读性、备份新鲜度、任务数、漂移任务（`tasks.drifted` / `drifted_active` / `drifted_tasks`）、运行中/疑似卡住任务（`tasks.running` / `stale_running` / `stale_running_runs`）和本地预算（`budget`）。`deep=true` 会额外对数据库执行只读的 `quick_check`；`quick_check` 不是 `"ok"`（或返回多行错误）时 `database.ok` 与顶层 `ok` 都会是 `false`。`redact=true` 会把 `profile.path`、`account.user_id`、漂移任务 `id/name`、`stale_running_runs` 的 `task_id/run_id`、`backups.latest` 替换为 `<redacted>` 并设 `redacted=true`，便于把报告发给别人。

`TASK_CHANGED` 表示写操作预检（用户确认时看到的内容）与最终写事务之间的任务内容指纹不一致，已拒绝执行且任务未改动；`details` 带 `task_id / expected_fingerprint / actual_fingerprint`，调用方应重新 `wb_get` 并重新确认。

`details` 现在会提供可自纠的机器可读信息：模型错误的 `field / allowed / available`、`SCHEMA_UNVERIFIED` 的 `table / problem / columns`、`TASK_DRIFTED` 的 `task_id / reason`、`TASK_CHANGED` 的 `task_id / expected_fingerprint / actual_fingerprint`、`TASK_BUSY` 与 `DB_BUSY` 的 `cause`，以及 MCP 参数类型校验失败时的 `errors` 列表（`code` 为 `INVALID_ARGUMENT`）。普通业务错误不需要解析中文 message；只有其它未归类的错误才可能仍有空 `details`。

### 版本兼容策略

- WorkBuddy 的版本号只用于诊断，不再是读取或写入的门禁。`wb_list.version` 与本仓库的 `VERSION` 是最近验证过的 WorkBuddy 版本；`wb_doctor.version` 给出 `actual`（实际版本）、`expected`（最近验证版本）与 `verified`（实际版本是否在已验证列表 5.12.5、5.13.4 中）。版本号未验证不影响工具可用。
- 真正的门禁是数据库能力：三张任务表的已验证 DDL 哈希命中时直接通过；哈希不一致时核对桥接实际使用的列是否存在、声明类型亲和性是否兼容，以及 `automations` 是否有新增的、没有默认值的必填列（否则桥接的 INSERT 会缺值）。`sessions`、`spaces`、`session_usage` 中用到的列总是同样核对。新增可空列或带默认值的列会被视为兼容（`wb_doctor` 的 `schema.tables[].mode` 为 `compatible`），无需改代码。
- 若缺少必需列、声明类型不兼容、新增无默认值的必填列，或 `automations` 上出现触发器，仍会以 `SCHEMA_UNVERIFIED` 拒绝；`wb_doctor` 的 `schema.tables[].reason` 或 `schema.reason` 会给出具体列名或原因，`mode` 为 `incompatible`。
- 自动兼容只覆盖结构。若新版 WorkBuddy 改变了状态取值、排期语义等行为而表结构看起来兼容，桥接无法自动发现。升级后建议先调用 `wb_doctor`，重要操作先在隔离副本上用 `scripts/verify.py` 验证。
- 关于未来是否接入 ACP / 原生接口以补齐实时触发、取消与事件流，见 [docs/acp-backend-evaluation.md](docs/acp-backend-evaluation.md)。

## 参与贡献

- 开发、测试与提交流程见 [CONTRIBUTING.md](CONTRIBUTING.md)，社区行为规范见 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。
- 安全问题请按 [SECURITY.md](SECURITY.md) 私下报告，不要在公开 issue 里贴数据库、任务 ID、提示词或凭据。
- 这是只在本机 Windows 上运行的工具：不接受为远程访问、多账号或 SQL 转发所做的改动。

## 许可证

[MIT](LICENSE)。

## 数据与恢复

任务必须匹配账号、`[WB-MCP]` 前缀与专用目录。每次实际写入前都会先创建并校验一份完整数据库快照：写入进程首次尝试修改前拍一份，成功提交后标记为过期，下一次写入前重新拍摄。长驻的 MCP 服务因此每次写操作前都有一份新快照；被拒绝的重试会复用已有快照，不会反复轮换备份。备份只保留最近 20 份，更早的会在下次写入时删除；设置 `WORKBUDDY_MCP_BACKUP_MAX_AGE_DAYS=<大于 0 的天数>` 时，即使仍在最近 20 份内，超过该 mtime 年龄的快照也会在下次写入时删除（必须是有限正数，否则报 `INVALID_CONFIGURATION`）。

| 本地位置 | 内容 |
| --- | --- |
| `%USERPROFILE%\.workbuddy-ai` | WorkBuddy 数据库、版本与模型清单 |
| `%LOCALAPPDATA%\WorkBuddyMCP\tasks\<ID>` | 任务工作目录，使用 WorkBuddy 默认权限 |
| `%LOCALAPPDATA%\WorkBuddyMCP\backups` | 含私人数据的完整数据库快照 |
| `%LOCALAPPDATA%\WorkBuddyMCP\audit.jsonl` | 写入工具审计日志（元数据，不含提示词/正文） |
| `%LOCALAPPDATA%\WorkBuddyMCP\outbox`、`outbox-state.json` | 本地完成通知（元数据）、扫描水位与已通知/已确认的 run 指纹 |
| `%LOCALAPPDATA%\WorkBuddyMCP\outbox-state.lock` | 发件箱状态读改写的跨进程锁文件（短暂存在，崩溃后超时清理） |
| `%LOCALAPPDATA%\WorkBuddyMCP\groups\<group_id>.json` | `wb_create_times` 的组绑定记录（时间集合与重复规则，不含提示词） |

本服务不联网：不监听端口、不上报遥测、不收集任务或数据库内容，模型推理由 WorkBuddy 自己完成。专用目录不提供安全隔离。请将模型返回内容当作不可信数据，避免将密钥写入提示词、日志或命令行。只读工具也可能把提示词和正文返回给调用方。不要提交真实数据库、模型清单或审计记录。

通常只需暂停和软删除目标任务。若数据异常，先停止写入并保存现状。不要在客户端运行中覆盖数据库，恢复旧快照可能丢失后续记录；如需恢复请使用上面的 `scripts/restore.py`（它会先校验并保存当前库的安全快照，且在 WorkBuddy 仍在运行或数据库被占用时拒绝执行）。升级 WorkBuddy 后先调用 `wb_doctor`：若只是新增可空/带默认值的列会自动兼容；若出现 `incompatible`，按 `reason` 查看缺少的列或约束，也可以用 `scripts/schema_diff.py <静态副本>` 对比新旧表结构差异。即使结构兼容，重要操作也建议先在隔离副本上验证行为。
