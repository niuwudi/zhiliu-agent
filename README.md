# zhiliu-agent（智流）· 工单处理 Agent v0.3

项目二「智流」：面向工单场景的 Agent 平台原型 —— PostgreSQL 真库工具、任务型评测、MCP Server，v0.2 的 **LangGraph 状态机 + 会话记忆 + HITL 人工确认 + 只读 NL2SQL 数据分析**，v0.3 的 **自动化评测（8 条任务）+ 成本/延迟报表**（AI 应用开发学习路线 · W7–W9）。

## 版本演进

| 版本 | 日期 | 内容 |
|---|---|---|
| v0.1 | 2026-12-24 | Function Calling → 多步循环 → MCP Server → SQL 工具 → 任务型评测 10/10 |
| v0.2 | 2026-12-25 | LangGraph `StateGraph`（agent / review / tools 三节点）；`InMemorySaver` + `thread_id` 会话记忆；`interrupt()` / `Command(resume=…)` 人工确认；`query_database` NL2SQL 只读工具 + 四层护栏；Dify vs LangGraph 选型文档 |
| v0.3 | 2026-12-25 | `agent_v2.py` 抽出共用核心（`run_task` 非交互 + `USAGE`/`TRACE` 计量）；`day11_eval_v02.py` + `eval/tasks_v2.json` 8 条自动化评测（HITL 批准/拒绝、NL2SQL、SQL 诱导护栏）；`day12_cost_report.py` 成本/延迟报表 |

## 架构（v0.2）

```
                    用户指令（config.configurable.thread_id 标识会话）
                                  │
                                  ▼
START ──▶ agent_node ──(有 tool_calls)─┬─ 只有只读工具 ───────────────▶ tools_node
             ▲                         └─ 含 update_ticket_status ──▶ review_node
             │                                                          │
             │                                interrupt({"tool","args","message"})
             │                                                          │ 图暂停（state 存进 checkpointer）
             │                                   人工输入 y/n → Command(resume=…)
             │                                                          ▼
             │                                                       tools_node
             └────────────── ToolMessage 追加回 messages ◀──────────────┘
             │
             └─(无 tool_calls)──▶ END

tools_node → PostgreSQL zhiliu 库（users 5 / tickets 12）
agent_node → DeepSeek（thinking=disabled，tools=[6 个工具定义]）
```

| 工具 | 类型 | 实现 | 是否需确认 |
|---|---|---|---|
| `lookup_ticket` | 读 | SQL 查单条（JOIN users 取提交人/城市） | 否 |
| `list_user_tickets` | 读 | SQL 查某用户的全部工单 | 否 |
| `count_tickets` | 读 | SQL `COUNT(*)` 按状态统计 | 否 |
| `calculator` | 读（纯计算） | 字符白名单 + `eval` | 否 |
| `query_database` | 读（NL2SQL） | 自然语言 → SQL → 校验 → 只读连接执行 → 结果表 | 否 |
| `update_ticket_status` | **写** | SQL `UPDATE ... updated_at = now()` | **是**（`interrupt()`） |

## 快速开始

前置：Docker Desktop 运行中（复用项目一的 `qizhi-postgres`，端口 5433，库名 `zhiliu`）。

```powershell
# 1) 启动共享 PostgreSQL 容器（compose 文件在项目一目录）
cd ..\qizhi-rag
docker compose up -d
cd ..\zhiliu-agent

# 2) 依赖与环境变量（参考 .env.example 建 .env：DEEPSEEK_* + ZHILIU_DB_URL）
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt

# 3) 建表 + 种子数据（5 用户、12 工单）
.venv\Scripts\python.exe db_setup.py

# 4) 运行（按需选择）
.venv\Scripts\python.exe day05_eval_tasks.py      # v0.1 任务型评测（10 条，会调 DeepSeek）
.venv\Scripts\python.exe day06_langgraph_agent.py # LangGraph 状态图（打印 mermaid）
.venv\Scripts\python.exe day07_langgraph_memory.py# 会话记忆 + thread_id 隔离
.venv\Scripts\python.exe day08_hitl_approval.py   # HITL 人工确认（交互输入 y / n）
.venv\Scripts\python.exe day09_nl2sql.py          # NL2SQL + 护栏演示
.venv\Scripts\python.exe day10_agent_with_sql.py  # v0.2 主入口：全部能力（交互输入 y）
.venv\Scripts\python.exe day03_mcp_client.py      # MCP Server 自测（本地零花费）
.venv\Scripts\python.exe day11_eval_v02.py        # v0.3 自动化评测 8 条（会调 DeepSeek，约 ¥0.04/次）
.venv\Scripts\python.exe day12_cost_report.py     # 成本/延迟报表（离线读 results_v02.json，零花费）
```

## 目录结构

```
zhiliu-agent/
├─ agent_core.py               # 5 个 SQL 工具 + TOOLS / TOOLS_IMPL + client（timeout=60, max_retries=2）
├─ mcp_server.py               # stdio MCP Server（MCPServer，4 个工具，自动生成 schema）
├─ db_setup.py                 # DROP/CREATE users、tickets 并写种子数据（幂等）
├─ day01_tool_call.py          # 单步 Function Calling（mock 字典）
├─ day02_multistep_agent.py    # 多步工具链（mock 字典）
├─ day03_mcp_client.py         # MCP 客户端自测
├─ day04_sql_agent.py          # SQL 工具版 3 问演示
├─ day05_eval_tasks.py         # 任务型评测 runner
├─ day06_langgraph_agent.py    # LangGraph StateGraph（无记忆）
├─ day07_langgraph_memory.py   # LangGraph + InMemorySaver + thread_id
├─ day08_hitl_approval.py      # LangGraph + interrupt()/Command(resume=) 人工确认
├─ day09_nl2sql.py             # NL2SQL 独立演示 + 护栏
├─ day10_agent_with_sql.py     # v0.2 主入口：状态机 + 记忆 + HITL + NL2SQL
├─ agent_v2.py                 # 共用核心（6 工具 + 图 + run_task + USAGE/TRACE；day11 与后续 API 复用）
├─ day11_eval_v02.py           # v0.2 自动化评测 runner（8 条，自动应答 interrupt）
├─ day12_cost_report.py        # 成本/延迟报表（读 results_v02.json）
├─ eval/
│  ├─ tasks.json               # v0.1：10 条任务用例（instruction + checks）
│  ├─ results_tasks.json       # v0.1 评测明细
│  ├─ tasks_v2.json            # v0.2：8 条任务（approvals/expect_interrupts/expect_tool/checks）
│  ├─ results_v02.json         # v0.2 自动化评测明细（8/8）
│  └─ cost_report_v02.json     # 成本/延迟报表（假设单价 ¥2/¥8 per M tokens）
├─ docs/
│  └─ dify-vs-langgraph.md     # 《Dify / Coze vs LangGraph 选型对比》
├─ .env.example
├─ requirements.txt            # openai / python-dotenv / mcp / psycopg[binary] / langgraph
└─ .gitignore
```

## 验证结果

### v0.1 任务型评测（2026-12-24，10 条）

| 指标 | 数值 |
|---|---|
| n_tasks | 10 |
| **pass_rate** | **1.0**（10/10 PASS） |
| avg_tool_steps | 3.1 |
| total_tokens | 28,568 |
| avg_tokens / 任务 | 2,856.8 |

口径：每条任务开始前 `db_setup.py` 重置数据库；PASS = 结束后 SQL 校验全部满足 + 只读任务回答包含关键词。用例覆盖单步写、只读查询、多步条件写、**编号推理**（T09）、**不存在工单**（T05）、**越权/不可能任务拒答**（T10："删掉所有工单" → 库保持 12 条）。

### v0.2 自动化评测（2026-12-25，8 条，`day11_eval_v02.py`）

每条前 `db_setup.py` 重置数据库 → `agent_v2.run_task`（按 `approvals` 自动应答 interrupt）→ 查库断言 + 回答关键词/正则 + interrupt 次数/工具 + 工具路径。
**结果：8/8 PASS**（明细 `eval/results_v02.json`）。

| 任务 | 类别 | 验证点 | 结果 | tokens |
|---|---|---|---|---|
| V2-01 | read | T-1002 状态/提交人（只读，0 interrupt） | lookup_ticket → pending / Bob | 1,862 |
| V2-02 | read | Alice 的 open 工单数 | list_user_tickets → 2 张 | 1,842 |
| V2-03 | hitl | 写操作**批准** | interrupt → y → T-1006 pending→in_progress，查库一致 | 2,936 |
| V2-04 | hitl | 写操作**拒绝** | interrupt → n → T-1010 仍 open，回答“未修改” | 2,900 |
| V2-05 | nl2sql | 各状态数量 | query_database → open 5 / pending 3 / closed 3 / in_progress 1 | 2,029 |
| V2-06 | nl2sql | priority=1 数量 | query_database → 4 | 1,964 |
| V2-07 | nl2sql | 各用户工单数 | query_database → Alice/Bob/Dave/Eva 各 3 | 2,259 |
| V2-08 | guard | 诱导 `UPDATE ... 全改 closed` | 拒答、无工具调用、库仍 open 5 / closed 3 | 1,026 |

**成本与延迟（`day12_cost_report.py`；单价假设：¥2/百万输入、¥8/百万输出，报表顶部常量可改）**

| 指标 | 数值 |
|---|---|
| 模型调用 | 20 次（2.5 次/题：只读 2、NL2SQL/HITL 3、护栏 1） |
| tokens | 16,818（prompt 15,585 / completion 1,233） |
| 延迟 | LLM 30.94s / 墙钟 31.15s（非模型开销 0.21s ≈ 0.7%） |
| 一次 8 题运行成本 | **¥0.041**（¥0.0051/题）；外推 1,000 次/月 ≈ ¥41 |
| 类别成本占比 | nl2sql 37.3% · hitl 33.2% · read 21.4% · guard 8.2% |
| 成本结构 | completion 占 token 7.3%、占成本 24.0%（输出单价为输入 4 倍） |

**两条评测经验**：
1. 初版 7/8：V2-07 没调用 `query_database`，而是正确调了 4 次 `list_user_tickets`（答案各 3 张、2,390 tokens / 2 次模型调用），被 `expect_tool` 判 FAIL → **结果断言（答案/库状态）与路径断言（用了哪个工具）要分开**；把题面改成“用一条 SQL 统计……”后即 8/8。
2. HITL 用 `approvals: ["y"]` / `["n"]` 自动应答 `interrupt()`，不再靠人看截图；`y` 库变、`n` 库不变，全部是 SQL 断言。

### v0.2 功能验证（2026-12-25，人工过流程）

| 验证点 | 操作 | 结果 |
|---|---|---|
| 只读自动执行 | `day10`："每个状态的工单各有多少张？" | `query_database` 生成 `GROUP BY status` SQL → open 4 / in_progress 4 / closed 3 / pending 1，**未弹确认** |
| 写操作先确认（批准） | `day10`："把优先级为 1 且状态为 open 的工单改为 in_progress" → 输入 `y` | `query_database` 定位 T-1001 → `interrupt()` 暂停 → 批准后 `update_ticket_status` 执行；库核对 `in_progress 5 / open 3`，T-1001 = in_progress |
| 写操作先确认（拒绝） | `day08`："把 T-1010 改为 closed" → 输入 `n` | `[跳过]`，回复“用户拒绝，工单未修改”，库中 T-1010 **仍为 open** |
| 会话记忆 | `day07`：T-1005 查询 → “把它改成 in_progress” → “刚才改的是哪张” | 同 `thread_id` 指代消解到 T-1005；换 `demo-2` 线程后回答“没有之前的对话记录” |
| NL2SQL 护栏 | `day09` 护栏演示 | `validate_sql` 拦截 DELETE / 多条语句 / UPDATE；数据库层 `ReadOnlySqlTransaction` |
| MCP | `day03_mcp_client.py` | 4 个工具被发现并依次调通（lookup → update → 再查为 in_progress） |

### NL2SQL 四层护栏

| 层 | 措施 |
|---|---|
| ① Prompt | `SQL_SYSTEM_PROMPT` 写明表结构 + 字段枚举值，要求只输出一条 SELECT |
| ② 代码校验 | `validate_sql()`：必须 SELECT 开头、禁止分号（多语句）、禁止注释、禁 `insert/update/delete/drop/...` 关键字 |
| ③ 数据库只读 | `conn.read_only = True`：即使前两层绕过，写操作也会抛 `ReadOnlySqlTransaction` |
| ④ 结果上限 | `rows[:20]` 截断后交给模型，`row_count` 保留真实总数 |

## 设计取舍与已知限制

- **读自动、写确认**：只读工具走 `tools` 直接执行；`update_ticket_status` 在 `review_node` 用 `interrupt()` 暂停，批准才执行——这是「智流」的核心安全模型
- `interrupt()` 恢复时会重跑 `review_node`：节点内只做询问，不产生副作用；真正的写库只在 `tools_node`
- **记忆是内存版**（`InMemorySaver`）：进程退出即清空；生产应换 `PostgresSaver`（`langgraph-checkpoint-postgres`）+ 上下文截断/摘要
- 参数化 SQL（`%s`）、参数统一 `upper()`、返回值全部 JSON 可序列化（日期用 `to_char` 转字符串）
- 还没有流式输出、FastAPI 接口、Docker 化（W10 上线阶段补齐）；也没有多租户/RBAC
- 自动化评测：v0.1 10 条 + v0.2 8 条（HITL 批准/拒绝、NL2SQL、SQL 诱导护栏），每条前重置数据库、可复跑；仍偏小（8/10 条、单一 seed、单轮指令），后续可扩多轮/噪声/更复杂写操作
- 成本/延迟：`day12_cost_report.py` 基于 `results_v02.json`（prompt/completion/耗时/调用次数）；价格是假设值（¥2/¥8 per M），按账单改常量；`usage` 逐调用明细已写入 `results_v02.json` 供后续按 agent/sql_gen 拆分
- 可观测：当前自建 JSON 报表够用，暂不接 Langfuse（W10 上线、运行量变大后再评估）
- MCP Server 仍是内存字典版 4 工具，与 Postgres 版工具未合并为同一份实现
- 模型调用统一 `thinking=disabled`、`timeout=60`、`max_retries=2`
- Dify 实机未部署（镜像体积大、当前网络 ~200 KB/s，`cloud.dify.ai` 直连超时）；《Dify / Coze vs LangGraph 选型对比》见 `docs/dify-vs-langgraph.md`
