# ACP / 原生接口后端评估（2026-12-27）

本文档评估是否应为桥接增加一个不直接读写 WorkBuddy 内部 SQLite 的执行后端（WorkBuddy 的 ACP / Remote Gateway / 原生会话接口）。结论先行：**短期保留现有 DB 适配器作为排期管理核心；中期以可选、只读优先的 ACP `runner` 适配器补齐实时执行、取消与事件流，不建议直接替换现有实现。**

## 现状与边界

现有实现直接读写 `workbuddy.db`，优势已经被测试与真实库验证：

- 能管理 WorkBuddy **持久定时任务**（`automations` / `automation_runs` / `automation_runtime_state`），支持创建、改排期、启停、软删除、立即执行与结果回读；
- schema 能力门禁（DDL 哈希 + 列/类型/必填列/触发器）+ 写前整库快照 + 账号/前缀/目录三要素归属，能拒绝结构漂移；
- 跨会话不依赖桌面常驻 MCP 进程，关闭客户端不会撤销排期。

但它的固有限制也很清楚：

- 依赖未公开的内部表与状态语义，WorkBuddy 升级可能在结构兼容时改变行为；
- `wb_run_once` 依靠把 `next_run_at` 设为当前时间、再由 WorkBuddy 轮询执行，**不是同步触发**；有社区桥接 README 提到 WorkBuddy 自动化轮询粒度较粗，实际延迟取决于客户端轮询；
- 无法安全取消一次 `QUEUED`/`IN_PROGRESS` 的 run；只能检测疑似卡住并提示用户去 UI 处理；
- 没有实时事件流，只能轮询 `wb_wait` 或读取本地发件箱。

## 生态现状（2026-12 检索）

| 项目 | 接入方式 | 提供的能力 | 注意事项 |
| --- | --- | --- | --- |
| [dudu555-djiao/codex-workbuddy-gateway](https://github.com/dudu555-djiao/codex-workbuddy-gateway) | 本机任务队列 + 持久服务；经 WorkBuddy 原生接口/CDP 创建项目会话并派工，不写 `workbuddy.db` | 项目级会话复用、持久任务/事件/返工、HTTP API + CLI + MCP、断线补读事件；明确积分消耗未知 | 面向"派任务并验收"，主要面向 macOS（README 提到 LaunchAgent）；与本项目"定时排期管理"互补 |
| [gosick233-cloud/Codex-WorkBuddy-Desktop-Bridge](https://github.com/gosick233-cloud/Codex-WorkBuddy-Desktop-Bridge) | 从 sidecar 控制管道发现动态 ACP 端口与临时密码，通过 ACP HTTP/SSE 创建会话 | 异步派发、`workbuddy_wait` 轮询、取消、列表；每个任务独立临时 CLI Host 并行 | Worker 会话默认 `fullAccess`，权限边界靠提示词约束，安全取舍明显 |
| [jie023/workbuddy-acp-bridge](https://github.com/jie023/workbuddy-acp-bridge) | MCP → ACP HTTP+SSE → WorkBuddy Remote Gateway | 复用已登录连接器（飞书、腾讯文档等），实时进入 ACP 通道，不同 CLI/MCP 进程串行复用持久会话 | README 称其"绕开了 WorkBuddy 自动化的小时级轮询限制"；面向实时任务，不管理 `automations` |
| [hanhan1223/workbuddy-bridge](https://github.com/hanhan1223/workbuddy-bridge) | 把 WorkBuddy 桌面账号暴露为 OpenAI/Anthropic 兼容 API + MCP | 模型供给、工具调用、两区自动识别 | 与本项目互补；同样依赖桌面登录与内部接口 |
| [FrymeAI/codex_workbuddy-orchestrator](https://github.com/FrymeAI/codex_workbuddy-orchestrator) | Codex 规划 + WorkBuddy API 执行 + 自动验收重试 | 任务拆解、执行、验收闭环 | 走 API Key/执行器，不涉及桌面排期 |

观察：生态里已经有多条**不碰数据库**的 ACP/原生桥接路线，但它们多数解决"实时派一个任务并拿结果"，**没有谁提供本项目这种对 WorkBuddy 持久定时任务的生命周期管理**。因此本项目的差异化仍然成立，缺的是实时能力而不是排期管理。

## 可选方案

### 方案 A：保持纯 DB 适配器，仅明确边界（立即采用）

- 不改架构，文档声明本项目管理排期，实时派工请搭配 ACP 桥接；
- 继续用 `wb_doctor`、schema 门禁与 `scripts/verify.py` 降低升级风险。
- 成本最低，但卡住 run / 取消 / 完成通知仍只有检测与轮询。

### 方案 B：保留 DB 为 `scheduler`，新增可选 ACP `runner`（推荐中期）

抽象一个窄接口，让"管理排期"和"实时执行/取消/事件"解耦：

```text
Tasks (SQLite scheduler)         AcpRunner (optional)
  wb_create/update/enable/...       start_now(task_id) -> run handle
  wb_list/get/doctor                cancel(run_id)
  wb_wait / outbox                  event stream (run started/finished/failed)
```

- **触发**：`wb_run_once` 默认仍走现有"置为 due"路径；当 ACP runner 已配置且可用时，可由它发起一次对应的即时会话，并把 run 记录与原任务关联；失败时回退现有路径或返回明确错误；
- **取消**：`wb_cancel_run(task_id, run_id)` 只通过原生/ACP 通道请求取消，**不**在 SQLite 层直接改运行状态；
- **事件**：ACP 的 SSE/事件流可驱动本地发件箱或更为即时的状态更新，替代纯轮询；
- **安全**：ACP 适配器必须默认最小权限（不使用类似 `fullAccess` 的默认），不监听公网、不转发 SQL/原始请求；连接信息仅本机发现，不落盘凭据；
- **兼容性**：ACP 端口、临时密码与协议可能随 WorkBuddy 版本变化，需探测式发现与快速失败；不可用时不影响现有 DB 排期工具。

实现顺序建议：先做一个只读的 `wb_acp_status`（探测本机 ACP/Remote Gateway 是否可达、协议版本）→ 验证取消能力 → 再考虑接入触发与事件；在真实 5.12.5/5.13.4 上分别确认，不把社区项目 README 的描述当作本机已验证事实。

### 方案 C：用 ACP 完全替换 DB 适配器（不建议近期做）

- 会失去对持久定时任务的管理能力与本项目独有的 schema/快照/归属保护；
- ACP 原生会话与 `automations` 的排期语义、幂等、历史 run 结构不是一一对应，迁移成本高且难以回滚；
- 除非 WorkBuddy 官方提供稳定的定时任务管理 API，否则不建议放弃 DB 适配器。

## 尚未验证的问题

- 本机 5.13.4 的 ACP/Remote Gateway 是否默认启用、发现路径与认证方式（需在隔离环境验证，注意不要打印凭据）；
- ACP 触发的一次会话能否稳定关联回 `automations`/`automation_runs`，以及 WorkBuddy 是否允许外部取消自动化 run；
- 并发限制与积分计费口径是否与自动化任务一致；
- 社区项目提到的"小时级轮询"是否为所有版本/账号的固定行为，需要实测 `wb_run_once` 到实际开始的延迟分布。

## 建议决策

1. **现在**：保留当前 DB 实现，不引入 ACP 依赖；用 `wb_pause_all`、卡住 run 检测与本地发件箱补足运维体验。
2. **下一步**：在 issue/文档中收集用户对实时触发与取消的需求；若需求明确，按方案 B 先做只读探测与取消 spike，保持可选、失败可回退。
3. **不要做**：在 SQLite 层伪造取消状态、用 ACP 传递任意 SQL、把远程访问/多账号纳入范围。

## 已完成的只读探测（2026-12-27）

- 新增 `wb_acp_status`（CLI `acp-status`）与 `workbuddy_mcp/acp.py`：仅检查 WorkBuddy 进程名、`editor-sdk-recent-port.json` 是否存在及其**键名**/数字候选端口、`wbipc` 条目名；不打开 socket、不做 ACP 握手/认证、不返回发现文件中的 token/密码值，`verified` 恒为 false。
- 本机未运行 WorkBuddy 时实测 `wbipc` 为空且 `editor-sdk-recent-port.json` 不存在；因此 ACP 端口发现、协议版本、认证与取消能力仍需在运行中的 WorkBuddy 上单独验证，不在本次改动中声称可用。
