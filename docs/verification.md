# 开发与验证

## 模块

- `workbuddy_mcp/server.py` 定义 stdio 工具、参数类型和读写模式。
- `workbuddy_mcp/tasks.py` 管理数据库事务、任务归属/漂移、分页回读、run 等待与 doctor，并重导出下列模块的符号。
- `workbuddy_mcp/schema.py` 持有已验证版本列表、任务表 DDL 哈希与能力合同（必需列、类型亲和性、INSERT 约束）。
- `workbuddy_mcp/scheduling.py` 负责排期解析与时间换算。
- `workbuddy_mcp/backups.py` 负责校验过的数据库快照与备份轮换。
- `workbuddy_mcp/budget.py` 解析可选每日积分预算和本地日界。
- `workbuddy_mcp/audit.py` 向状态目录追加写入审计日志（仅元数据，无提示词/任务名/正文）。
- `workbuddy_mcp/outbox.py` 维护本地完成通知（`outbox/` 文件与 `outbox-state.json` 水位）。
- `workbuddy_mcp/models.py` 读取模型清单并校验默认值及逐项覆盖；推理档位完全来自清单，桥接默认值可由 `WORKBUDDY_MCP_DEFAULT_*` 环境变量覆盖。
- `workbuddy_mcp/client.py` 启动子进程，通过 MCP 调用同一套工具。仓库根目录保留两个旧脚本入口。
- `workbuddy_mcp/errors.py` 定义稳定错误码，报错文本形如 `CODE: 说明`。
- `workbuddy_mcp/schemas.py` 定义工具的 pydantic 输出模型，MCP 据此生成 `outputSchema`。
- `scripts/` 存放可选的本机验证、审计与表结构对比脚本，不进入安装包。

## 日常检查

贡献流程与提交要求见 `CONTRIBUTING.md`，下面的命令与 CI 一致。测试使用 Windows、uv 和 Python 3.10–3.13 矩阵（lint 固定 3.10）。依赖由 `pyproject.toml` 声明，`uv.lock` 固定完整解析结果；ruff、mypy 与 coverage 位于锁定的 `dev` 依赖组。

```powershell
uv sync --locked --python 3.10
uv pip check
uv run --locked coverage run -m unittest -v
uv run --locked coverage report --fail-under=80
uv run --locked ruff check .
uv run --locked mypy
uv build
```

默认测试仅在系统临时目录中创建模拟账号、模型清单和 SQLite 表。测试进程将预期哈希替换为模拟表定义的哈希，仍执行结构、触发器和账号校验；版本号只作诊断。此测试设置不会进入安装包。跨进程测试使用三个 stdio 会话，覆盖幂等创建、修改、配置、启用、立即执行、只读分页回收、暂停和软删除，并检查工具注解、`outputSchema`、只读资源与 prompt 模板。单元测试还覆盖排期规则损坏、写入失败后的目录清理、损坏 JSON 的降级读取、跨子步骤的结果拼接与分页、输出预算参数、`wb_doctor` 的正常与故障报告、`wb_list` 游标分页，以及 `task_id` 幂等（含模型参数比较）与 `wb_run_once` 的状态约束。模型清单字段类型异常时 `wb_doctor` 的降级报告、SQLite 锁争用的 `DB_BUSY` 错误码，以及长驻写入进程每次成功提交后刷新备份的行为也有专门测试。版本兼容方面，测试覆盖未验证版本号仍可读写、仅新增可空/带默认值列时自动放行、缺列/类型/新增无默认值必填列/依赖表列/触发器时拒绝，以及 `sqlite_master` 哈希与能力检查的 doctor 报告和 `schema_diff.py` 结论。另有测试覆盖 `deep=true` 时损坏索引导致 `quick_check` 失败并拉低顶层 `ok`、`evidence` 按 `page_size` 截断及其长度/截断字段、`TASK_DRIFTED` 与 `wb_doctor.tasks.drifted_tasks`（名称前缀与工作目录两种漂移）、已 ACTIVE 任务 `wb_enable` 的权限复查、`include_deleted=true` 读取软删除历史、`runs_cursor`/`next_runs_cursor` 向更早 run 翻页，以及 stdio 错误结果的 `structuredContent` 形状与 `retryable` 标记。闭环方面新增测试覆盖 `wb_run_once` 的 baseline/previous_next_run_at、`wb_wait` 的终止态/超时/非法 baseline/参数边界、`runs[].runtime.used_credits` 与损坏 credit_json 的降级、`wb_list` 的 include_deleted/include_drifted 及分页、结构化 details（schema/model/drift/busy），以及 stdio 对 Pydantic 参数类型错误返回 `INVALID_ARGUMENT` 结构化错误。资源/配置/发布方面新增断言覆盖 `workbuddy://tasks/{deleted,drifted,all}`、run text page 模板、动态推理档位、`WORKBUDDY_MCP_DEFAULT_*` 解析、`WORKBUDDY_MCP_PROFILE/STATE` 子进程覆盖与 `scripts/check_release_tag.py`。

错误路径与文档/发布方面还新增覆盖：损坏的 `when`、存储的损坏 `scheduled_at` 以及缺失/损坏 `workbuddy.db` 分别返回结构化 `INVALID_SCHEDULE` / `DB_ERROR`；预存任务工作目录返回 `INVALID_ARGUMENT` 且事务回滚；`WORKBUDDY_MCP_DEFAULT_MODEL` 归一化；`schema_diff.py` 拒绝把运行中的数据库作为 `--baseline`。`scripts/verify.py` 的 live 路径、`wb_wait`、发布 tag 校验与安装态 CLI smoke 另有记录。

本轮（0.2.2）新增测试覆盖：`WORKBUDDY_MCP_DAILY_CREDIT_LIMIT` 本地日界积分统计、预算超限时 `wb_doctor.budget` 与 `wb_enable`/`wb_run_once` 拒绝、无效预算配置、`wb_doctor(redact=true)` 脱敏、`WORKBUDDY_MCP_BACKUP_MAX_AGE_DAYS` 清理及校验、`wb_wait` 的 `cancel_event`/`after_created_at_ms`、stdio 资源任务分页与异步 `wb_wait` 调用。`wb_list`/doctor 只读取摘要列而不读取 prompt 文本。

本轮改进新增测试覆盖：非法 `WORKBUDDY_MCP_DEFAULT_*` 在子进程中启动不崩溃、`wb_doctor.models.defaults_error`、`wb_models` 与创建调用返回结构化 `INVALID_CONFIGURATION`；`wb_pause_all` 仅暂停归属 ACTIVE 任务并跳过运行中任务；多星期组合（如 `MO,WE,FR`）规范化、启用与幂等创建；`audit.jsonl` 记录写工具与错误码且不含提示词正文；`wb_backups(check=true)` 校验快照；`scripts/restore.py` 的确认、运行中进程、损坏快照、账号匹配、恢复前安全快照与恢复正常路径；卡住 run 的 doctor/get 标记、阈值与脱敏；`wb_wait` 写入发件箱、`wb_outbox` 去重/水位/确认；MCP elicitation 的接受/拒绝路径以及无 elicitation 客户端返回 `CONFIRMATION_REQUIRED`。stdio 测试断言工具集合在最初改动时更新为 15 个，P2 后为 17 个。

2026-12-27 对一台已登录 WorkBuddy 5.13.4 的本机真实数据库做了只读结构核对（不读取提示词/输出正文）：`automation_runs` 观察到的状态为 `ACCEPTED` 且 `result_success` 非空；`automation_runtime_state` 全部 `running=0`；`credit_json` 的 87 条非空样本均为扁平的“模型 ID → int/float”映射，无嵌套；数据库为 WAL 模式。另外在 5.13.4 安装包的 `edge-sync` 代码中核对到 `parseRRule` 用 `parseClampedInt(map.get("BYHOUR"), 0, 23, 0)` 解析单个 `BYHOUR`、`parseByDay` 解析多个 `BYDAY`，因此多星期组合与原生兼容，而一天多次需要拆成多个任务。上述真实数据仅用于核对结构，未写入真实库。

2026-12-27 P1 复审修复新增测试覆盖：确认前只读预检（不存在/状态不符/预算超限/已 ACTIVE no-op，`prompt_excerpt` 单行截断）；确认文案包含任务名/模型/提示词摘要；审计记录 `confirmation` 来源（`argument`/`elicitation`/`declined`/`required`/`preflight_failed`）与 `confirmed`；`audit.jsonl` 按 `WORKBUDDY_MCP_AUDIT_MAX_BYTES` 轮转并保留最近 3 份；`WORKBUDDY_MCP_OUTBOX_KEEP` 保留最新通知；`wb_doctor.storage` 统计；`restore.py` 的安全快照失败不改动当前库、写回后失败自动回滚到安全快照、`main()` 输出 `phase`/`rolled_back` 等字段；`WORKBUDDY_MCP_STALE_RUN_MINUTES` 非法时 `tasks.running` 仍正确计数并输出 `stale_error`。这轮共 85 个测试通过。

2026-12-27 P2 复审改进新增测试覆盖：发件箱已处理指纹去重（ack 后同一 run 晚更新不重发）、水位只增不减；非法默认模型配置时 `wb_models` 仍返回模型清单与 `bridge_defaults_error`、全显式模型参数可绕过坏默认值（stdio 与单元测试）；中断终态（`interrupted=true`、`resultState=failed`、`result_success=0`）被 `wb_wait` 判为 finished（真实 5.13.4 库 111 行中 `result_success` 全非空、其中 6 行 `interrupted=true`）；`wb_create_times` 按时间创建独立暂停任务、排序规范化、`group_id` 幂等重试、非法时间/重复时间/once 拒绝（含 stdio）；新增 `tests/test_cli.py` 覆盖 CLI 全流程与 `--yes` 确认失败路径、`create-times`、`backups --check`、`outbox --ack`、`pause-all`、`acp-status`；`tests/test_restore.py` 增加 `main()` 成功与进程探测测试；`wb_acp_status`/`acp.probe` 只返回键名/候选端口、不包含发现文件中的 token 值；CI 覆盖率门槛 `--fail-under=80`。这轮共 93 个测试通过。

2026-12-27 第三轮 P1 修复新增测试覆盖：确认指纹漂移（单元：enable/run_once/delete 在预检后修改字段均返回 `TASK_CHANGED`；stdio：elicitation 回调期间修改 prompt 后启用被拒，任务保持 PAUSED/内容已变为被替换值）；`restore.py` 在当前 live schema 不兼容时仍能拍安全快照并恢复兼容源快照、回滚到不兼容安全快照仅走 quick_check、不兼容的源快照仍被 validate 阶段拒绝；发件箱跨页扫描（测试把 `OUTBOX_PAGE_SIZE` 缩为 50、造 55 条候选）全部通知无遗漏、`record_entries` 批量落盘加速、通知写入失败时水位不推进且下次扫描重试。这轮共 100 个测试通过。

2026-12-27 第三轮 P2 新增测试覆盖：发件箱跨进程锁文件 `outbox-state.lock` 下 8 个并发线程写不同通知，最终 8 条文件与 8 个 processed 指纹全部保留、锁文件清理（`test_outbox_state_lock_preserves_concurrent_updates`）；`group_id` 绑定完整时间集合与重复规则（子集/不同规则复用被 `INVALID_ARGUMENT` 拒绝，反序同集合仍幂等，生成 `groups/<id>.json`）；`audit_max_bytes_reason`/`outbox_keep_reason` 非法值回退默认并报 `INVALID_CONFIGURATION`；`evidence` 按 400 字符页偏移续读（1000 字符三段拼接等于原文，缺少 `run_id`/关闭证据/负偏移均返回 `INVALID_ARGUMENT`）。这轮共 103 个测试通过。

若需验证原版表结构，可把当前终端的 `WB_TEST_SCHEMA_DB` 指向已完成的、静态的 5.12.5 或 5.13.4 数据库备份，再运行同一组测试。测试以只读方式打开备份，保留生产哈希校验，只复制三张任务表的定义。不要指定运行中的数据库。测试后移除该环境变量。若表结构不匹配，先看 `wb_doctor` 或 `schema_diff.py` 给出的原因再调查。

## 可选的本机验证

下列脚本只随仓库提供，默认单元测试不会执行它们。运行前请确认所选 Windows 账号和数据目录。

| 脚本 | 作用与影响 |
| --- | --- |
| `scripts/verify.py` | 只读检查当前账号，在临时完整数据库副本中写入测试任务并验证清理。需要已登录的本地配置和足够磁盘空间 |
| `scripts/verify.py --live` | **向真实 WorkBuddy 派发一条任务，可能产生费用。** 用 `wb_wait` 等新 run 进入终止态并核对真实输出/成功状态；写入或覆盖 `live-check.json`，结束时尝试暂停并软删除测试任务 |
| `scripts/restore.py <快照> --yes` | **覆盖当前 WorkBuddy 数据库。** 先完全退出 WorkBuddy；脚本校验快照、探测占用、保存 `before-restore-*.db` 安全快照后再恢复并复核。`--force` 仅跳过进程名检查 |
| `scripts/audit.py` | 根据本地 `live-check.json` 核对运行记录和助手回复，在副本中重放结果并写入 `run-proof.json` |
| `scripts/audit_model.py` | 复核历史定时计算实验，依赖该次的本地 `model-live.json`、请求日志和对应会话，写入 `model-proof.json` |
| `scripts/schema_diff.py <静态副本>` | 对比备份中的三张任务表 DDL 与已验证哈希，并给出桥接是否接受的结论：哈希命中为 `verified`，仅新增兼容列为 `compatible`，缺列/类型/必填列/触发器会打印 `refused` 原因并以退出码 1 结束；`--baseline` 可加一份旧副本输出 DDL 差异。WorkBuddy 升级后先用它看清变化 |
| `scripts/check_release_tag.py <tag>` | 校验发布 tag（可带 `v`）与 `pyproject.toml` 的 `project.version` 一致；`publish.yml` 在 release 事件里自动调用，不一致会失败并退出 1 |

真实任务若在清理前异常中断，请用 `list` 查找对应任务，核对 ID 与内容后再处理。两种审计都依赖原始记录。仓库刻意排除了这些私人文件。所有测试与审计都无需修改 Codex 全局注册。

## 验证范围

隔离测试可证明数据库读写、任务生命周期、模型参数校验和 MCP 通信表现。原始安装曾在 Windows 个人版 5.12.5 上完成单次真实调度并跨会话读取结果。2026-12-25 在 Windows 个人版 5.13.4 上用新代码做了只读 `doctor`（`ok`、版本 `verified`、三张任务表哈希命中、34 个模型）和隔离副本上的非 live `scripts/verify.py`（完整创建/配置/启用/暂停/软删除通过）。同日完成 `scripts/verify.py --live` 的真实 5.13.4 验证：创建一条 45 秒后的单次定时任务，WorkBuddy 实际到点执行，`wb_wait` 等待 52.6 秒返回 `finished=true` 且 `run` 为 `status=ACCEPTED, result_success=1`，读回的输出精确等于预期标记；`runs[].runtime` 返回 `model_id=deepseek-v4.1-flash, thought_level=max, context_window=1000000, used=39582, capacity=1000000, used_credits=0.0`。随后任务被暂停并软删除，独立只读连接确认 `soft_deleted=true, paused=true, no_next_run=true, quick_check=ok`。仍不验证重复排期能长期稳定运行、睡眠唤醒、其他账号，或结构兼容但行为改变的新版本。
