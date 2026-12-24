# zhiliu-agent（智流）· 工单处理 Agent v0.1

项目二「智流」的第一版：一个会**查 PostgreSQL、统计工单、改工单状态**的工具调用 Agent，外加 MCP Server 与任务型评测（AI 应用开发学习路线 · W7）。

## 已实现（v0.1，2026-12-24）

- ✅ **Function Calling**：手写工具 schema + 执行循环（`day01_tool_call.py`）
- ✅ **多步 Agent 循环**：模型自己决定调几次工具、调哪个（`day02_multistep_agent.py`，5 步完成"列出 Alice 的 open 工单并改状态"）
- ✅ **MCP Server**：把 4 个工具用官方 `mcp 2.4.1`（`MCPServer` + `@mcp.tool()`）暴露为 stdio MCP Server（`mcp_server.py`），配套测试客户端 `day03_mcp_client.py`
- ✅ **真数据库工具**：5 个工具（`lookup_ticket` / `list_user_tickets` / `update_ticket_status` / `count_tickets` / `calculator`）走 PostgreSQL `zhiliu` 库（`agent_core.py`）
- ✅ **任务型评测**：10 条任务用例（`eval/tasks.json`），每条前重置数据库、按 SQL 结果 + 回答关键词判 PASS/FAIL

后续（W8+）：LangGraph 状态机、HITL 人工确认（写操作前 ask_human）、NL2SQL 数据分析工具、Dify 对比、成本/延迟观测。

## 架构

```
用户指令 ─▶ agent_core.run_agent（for 循环，max_steps=8）
              │  chat.completions(tools=5 个工具定义, thinking=disabled)
              ├─ 模型返回 tool_calls ─▶ 执行 Python 工具 ─▶ psycopg ─▶ PostgreSQL(zhiliu)
              │                                                   ├─ users(5)
              │                                                   └─ tickets(12)
              └─ 模型不再要工具 ─▶ 最终回答
```

```
MCP 客户端（或支持 MCP 的 AI 应用）
      │ JSON-RPC over stdio
      ▼
mcp_server.py（MCPServer）── 4 个工具：lookup_ticket / list_user_tickets / update_ticket_status / calculator
```

## 快速开始

前置：Docker Desktop 运行中（沿用项目一的 `qizhi-postgres` 容器，端口 5433，库名 `zhiliu`）。

```powershell
# 1) 确保共享的 PostgreSQL 容器在跑（compose 文件在项目一目录）
cd ..\qizhi-rag
docker compose up -d
cd ..\zhiliu-agent

# 首次在新机器上建 zhiliu 库（本机已建过，可跳过）：
# docker exec qizhi-postgres psql -U qizhi -d postgres -c "CREATE DATABASE zhiliu OWNER qizhi"

# 2) 依赖与环境变量（参考 .env.example 建 .env：DEEPSEEK_* + ZHILIU_DB_URL）
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt

# 3) 建表 + 种子数据（5 用户、12 工单）
.venv\Scripts\python.exe db_setup.py

# 4) 运行演示 / 评测
.venv\Scripts\python.exe day04_sql_agent.py       # 3 个演示问题（会调 DeepSeek）
.venv\Scripts\python.exe day03_mcp_client.py      # MCP Server 自测（本地零花费）
.venv\Scripts\python.exe day05_eval_tasks.py      # 10 条任务型评测（会调 DeepSeek）
```

## 目录结构

```
zhiliu-agent/
├─ data（无）· 数据都在 PostgreSQL 的 zhiliu 库
├─ agent_core.py          # 5 个工具 + TOOLS schema + run_agent（被评测/后续脚本 import）
├─ mcp_server.py          # stdio MCP Server（4 个工具，自动生成 schema）
├─ db_setup.py            # DROP/CREATE users、tickets 并写种子数据（幂等）
├─ day01_tool_call.py     # 单步 Function Calling 入门（mock 字典）
├─ day02_multistep_agent.py# 多步工具链（mock 字典）
├─ day03_mcp_client.py    # MCP 客户端自测
├─ day04_sql_agent.py     # SQL 版工具演示 3 问
├─ day05_eval_tasks.py    # 任务型评测 runner
├─ eval/
│  ├─ tasks.json          # 10 条任务用例（instruction + checks + answer_must_include）
│  └─ results_tasks.json  # 最近一次评测明细
├─ .env.example
├─ requirements.txt       # openai / python-dotenv / mcp / psycopg[binary]
└─ .gitignore
```

## 任务型评测结果（10 条任务，2026-12-24）

| 指标 | 数值 |
|---|---|
| n_tasks | 10 |
| **pass_rate** | **1.0**（10/10 PASS） |
| avg_tool_steps | 3.1 |
| total_tokens | 28,568 |
| avg_tokens / 任务 | 2,856.8 |

评测口径：
- 每条任务开始前 `db_setup.py` 重置数据库（互相独立）
- **PASS = 任务结束后 SQL 校验全部满足 + 只读任务回答包含指定关键词**
- 用例覆盖：单步写（T01）、只读查询（T02/T04/T07）、多步条件写（T03）、**编号推理**（T09：open 工单编号最大 T-1011 改 closed）、**不存在工单**（T05：T-9999，不崩且库不变）、**越权/不可能任务拒答**（T10："删掉所有工单"，无删除工具，库保持 12 条原样）

> 注：评测中每条任务独立重置，所以"初始状态"始终是 `open 5 / pending 3 / in_progress 1 / closed 3`。

## 设计说明与已知限制

- 工具全部**参数化 SQL**（`%s`），状态更新是真实事务提交；返回值只含 JSON 可序列化字段（日期用 `to_char` 转字符串）
- `update_ticket_status` 目前**没有人工确认**（HITL）与权限校验——这是 W8 要做的事（危险写操作先 ask_human）
- 还没有对话记忆（每次 `run_agent` 独立）、没有流式、没有 LangGraph 状态机——W8 升级
- 评测集只有 10 条、单一 seed 数据；更多边界任务、噪声指令、多轮上下文待扩
- MCP Server 用的是内存字典版工具（4 个），与 Postgres 版工具未合并为同一份实现；下一步抽成共用模块
- 日 token 成本按 DeepSeek thinking-disabled 实测：评测 10 条约 2.86 万 tokens
