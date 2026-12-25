"""智流 v0.2 核心模块：LangGraph 状态机 + 会话记忆 + HITL + 只读 NL2SQL。

day10_agent_with_sql.py（交互演示）与 day11_eval_v02.py（自动化评测）共用这一份实现，
保证"评测的"和"演示的"是同一张图。
"""
import json
import re
import time
from typing import Annotated, TypedDict

import psycopg
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import START, END, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import Command, interrupt

from agent_core import DB, MODEL, TOOLS, TOOLS_IMPL, client

SYSTEM_PROMPT = (
    "你是「智流」工单助手，可以查询工单、统计数量、修改工单状态，"
    "也可以用 query_database 做数据分析（用自然语言查库，返回原始表格）。"
    "需要数据时必须调用工具，不要编造；复杂任务分多步完成；"
    "修改状态前先确认工单号来自工具查询结果；query_database 只读，改状态仍用 update_ticket_status。"
)

DANGEROUS = {"update_ticket_status"}   # 写操作：必须经人工确认

VERBOSE = True      # day10 交互演示为 True；评测时 run_task 会临时关闭
USAGE: list = []    # 每次模型调用的 token / 耗时（算成本用）
TRACE: list = []    # 工具调用轨迹（工具名 / 参数 / executed|denied / 结果）


# ========== 0) 统一的模型调用入口（记录 token 与耗时） ==========

def _chat(kind: str, **kwargs):
    t0 = time.perf_counter()
    resp = client.chat.completions.create(**kwargs)
    seconds = round(time.perf_counter() - t0, 2)
    u = resp.usage
    USAGE.append({
        "kind": kind,
        "prompt_tokens": u.prompt_tokens,
        "completion_tokens": u.completion_tokens,
        "total_tokens": u.total_tokens,
        "seconds": seconds,
    })
    return resp


# ========== 1) 只读 NL2SQL 工具（day09 四层护栏） ==========

SCHEMA = """
users 表：id, name(姓名), city(城市), role(角色)
tickets 表：id, ticket_no(工单编号), user_id(对应 users.id), title(标题),
             status(状态：open/pending/in_progress/closed), priority(1最高/2中/3最低),
             created_at(创建时间), updated_at(更新时间)
"""

SQL_SYSTEM_PROMPT = f"""你是 PostgreSQL 数据分析师。根据用户问题，写出**一条** PostgreSQL SELECT 查询。

【表结构】
{SCHEMA}

【硬性要求】
1. 只输出一条 SELECT 语句，不要解释、不要 markdown 代码块、末尾不要分号。
2. 只能查询 users 和 tickets 两张表。
3. 结果列起简短英文别名；行数可能多时加 LIMIT 20。"""

FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|truncate|create|grant|revoke|copy|call|do)\b", re.I
)


def clean_sql(text: str) -> str:
    text = text.strip()
    if "```" in text:
        text = text.replace("```sql", "").replace("```", "")
    return text.strip().rstrip(";").strip()


def validate_sql(sql: str):
    if not sql:
        return "SQL 为空"
    if ";" in sql:
        return "不允许多条语句（发现分号）"
    if "--" in sql or "/*" in sql:
        return "不允许 SQL 注释"
    if not re.match(r"^\s*select\b", sql, re.I):
        return "只允许 SELECT 查询"
    hit = FORBIDDEN.search(sql)
    if hit:
        return f"包含禁止的关键字：{hit.group(0)}"
    return None


def run_readonly(sql: str):
    with psycopg.connect(DB) as conn:
        conn.read_only = True
        cur = conn.execute(sql)
        cols = [d.name for d in cur.description]
        rows = cur.fetchall()
    return cols, [list(r) for r in rows]


def safe(v):
    return v if isinstance(v, (int, float, bool, str)) or v is None else str(v)


def query_database(question: str) -> dict:
    """自然语言 → SQL → 校验 → 只读执行 → 返回表格数据（不做第二次总结，由主 Agent 组织语言）"""
    resp = _chat(
        "sql_gen",
        model=MODEL,
        messages=[
            {"role": "system", "content": SQL_SYSTEM_PROMPT},
            {"role": "user", "content": question},
        ],
        extra_body={"thinking": {"type": "disabled"}},
    )
    sql = clean_sql(resp.choices[0].message.content)

    problem = validate_sql(sql)
    if problem:
        return {"error": f"SQL 被安全校验拦截：{problem}", "sql": sql}

    try:
        cols, rows = run_readonly(sql)
    except Exception as e:
        return {"error": f"SQL 执行失败：{type(e).__name__}: {str(e)[:200]}", "sql": sql}

    return {
        "sql": sql,
        "columns": cols,
        "rows": [[safe(x) for x in r] for r in rows[:20]],
        "row_count": len(rows),
    }


SQL_TOOL = {
    "type": "function",
    "function": {
        "name": "query_database",
        "description": (
            "用自然语言查询数据库（users/tickets 表），返回原始表格数据。"
            "适合统计、分布、排行类问题。只读，不会修改数据。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "question": {"type": "string", "description": "自然语言的数据问题，如：每个状态各有多少张工单"},
            },
            "required": ["question"],
        },
    },
}

ALL_TOOLS = TOOLS + [SQL_TOOL]
ALL_IMPL = {**TOOLS_IMPL, "query_database": query_database}


# ========== 2) 消息格式转换 ==========

def to_openai_messages(messages: list) -> list:
    out = []
    for m in messages:
        if isinstance(m, SystemMessage):
            out.append({"role": "system", "content": m.content})
        elif isinstance(m, HumanMessage):
            out.append({"role": "user", "content": m.content})
        elif isinstance(m, AIMessage):
            if m.tool_calls:
                out.append({
                    "role": "assistant",
                    "content": m.content or "",
                    "tool_calls": [
                        {
                            "id": tc["id"],
                            "type": "function",
                            "function": {
                                "name": tc["name"],
                                "arguments": json.dumps(tc["args"], ensure_ascii=False),
                            },
                        }
                        for tc in m.tool_calls
                    ],
                })
            else:
                out.append({"role": "assistant", "content": m.content or ""})
        elif isinstance(m, ToolMessage):
            out.append({"role": "tool", "tool_call_id": m.tool_call_id, "content": m.content})
    return out


def to_ai_message(msg) -> AIMessage:
    tool_calls = []
    for tc in (msg.tool_calls or []):
        tool_calls.append({
            "id": tc.id,
            "name": tc.function.name,
            "args": json.loads(tc.function.arguments or "{}"),
            "type": "tool_call",
        })
    return AIMessage(content=msg.content or "", tool_calls=tool_calls)


# ========== 3) 图：agent / review / tools ==========

class AgentState(TypedDict):
    messages: Annotated[list, add_messages]
    approvals: dict


def agent_node(state: AgentState) -> dict:
    resp = _chat(
        "agent",
        model=MODEL,
        messages=to_openai_messages(state["messages"]),
        tools=ALL_TOOLS,
        extra_body={"thinking": {"type": "disabled"}},
    )
    return {"messages": [to_ai_message(resp.choices[0].message)]}


def should_continue(state: AgentState) -> str:
    last = state["messages"][-1]
    if isinstance(last, AIMessage) and last.tool_calls:
        if any(tc["name"] in DANGEROUS for tc in last.tool_calls):
            return "review"
        return "tools"
    return "end"


def review_node(state: AgentState) -> dict:
    last = state["messages"][-1]
    decisions = dict(state.get("approvals") or {})
    for tc in last.tool_calls:
        if tc["name"] in DANGEROUS and tc["id"] not in decisions:
            answer = interrupt({
                "tool": tc["name"],
                "args": tc["args"],
                "message": "这是写操作，需要你确认后才会真正执行",
            })
            decisions[tc["id"]] = str(answer).strip().lower() in ("y", "yes", "批准", "同意")
    return {"approvals": decisions}


def tools_node(state: AgentState) -> dict:
    last = state["messages"][-1]
    decisions = state.get("approvals") or {}
    new_messages = []
    for tc in last.tool_calls:
        name, args = tc["name"], tc["args"]
        if name in DANGEROUS and not decisions.get(tc["id"], False):
            if VERBOSE:
                print(f"  [跳过] {name}({args}) —— 用户未批准")
            TRACE.append({"tool": name, "args": args, "status": "denied"})
            new_messages.append(ToolMessage(
                content=json.dumps({"error": "用户拒绝执行该写操作，工单未修改"}, ensure_ascii=False),
                tool_call_id=tc["id"],
            ))
            continue
        if VERBOSE:
            print(f"  [工具] {name}({args})")
        result = ALL_IMPL[name](**args)
        if VERBOSE:
            print(f"          → {result}")
        TRACE.append({"tool": name, "args": args, "status": "executed", "result": result})
        new_messages.append(ToolMessage(
            content=json.dumps(result, ensure_ascii=False),
            tool_call_id=tc["id"],
        ))
    return {"messages": new_messages}


builder = StateGraph(AgentState)
builder.add_node("agent", agent_node)
builder.add_node("review", review_node)
builder.add_node("tools", tools_node)
builder.add_edge(START, "agent")
builder.add_conditional_edges("agent", should_continue, {"tools": "tools", "review": "review", "end": END})
builder.add_edge("review", "tools")
builder.add_edge("tools", "agent")

graph = builder.compile(checkpointer=InMemorySaver())


def new_config(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}, "recursion_limit": 24}


# ========== 4a) 评测入口：非交互，自动按 approvals 应答 interrupt ==========

def run_task(question: str, *, thread_id: str, approvals=(), first: bool = True) -> dict:
    """跑一条任务，返回 answer / interrupts / trace / token 用量。

    approvals：按顺序给每次 interrupt 的答复（'y'/'n'）；用完之后的 interrupt 一律按 'n' 拒绝。
    """
    global VERBOSE
    USAGE.clear()
    TRACE.clear()
    old_verbose, VERBOSE = VERBOSE, False
    try:
        pending = list(approvals)
        interrupts = []
        msgs = [{"role": "system", "content": SYSTEM_PROMPT}] if first else []
        msgs.append({"role": "user", "content": question})
        config = new_config(thread_id)

        t0 = time.perf_counter()
        result = graph.invoke({"messages": msgs}, config=config)
        while result.get("__interrupt__"):
            req = result["__interrupt__"][0].value
            answer = pending.pop(0) if pending else "n"
            interrupts.append({"tool": req.get("tool"), "args": req.get("args"), "answer": answer})
            result = graph.invoke(Command(resume=answer), config=config)
        wall = round(time.perf_counter() - t0, 2)

        usage = list(USAGE)
        return {
            "answer": result["messages"][-1].content or "",
            "interrupts": interrupts,
            "trace": list(TRACE),
            "usage": usage,
            "calls": len(usage),
            "prompt_tokens": sum(x["prompt_tokens"] for x in usage),
            "completion_tokens": sum(x["completion_tokens"] for x in usage),
            "total_tokens": sum(x["total_tokens"] for x in usage),
            "llm_seconds": round(sum(x["seconds"] for x in usage), 2),
            "wall_seconds": wall,
        }
    finally:
        VERBOSE = old_verbose


# ========== 4b) day10 交互演示入口 ==========

CONFIG = new_config("w8d5")


def ask(text: str, first: bool = False) -> None:
    print("=" * 64)
    print("用户：", text)
    msgs = [{"role": "system", "content": SYSTEM_PROMPT}] if first else []
    msgs.append({"role": "user", "content": text})

    result = graph.invoke({"messages": msgs}, config=CONFIG)
    while result.get("__interrupt__"):
        req = result["__interrupt__"][0].value
        print("\n  >>> 需要人工确认 <<<")
        print(f"  模型请求: {req['tool']}({req['args']})")
        print(f"  {req['message']}")
        answer = input("  输入 y 批准 / n 拒绝：").strip().lower()
        result = graph.invoke(Command(resume=answer), config=CONFIG)

    print("助手：", result["messages"][-1].content)
