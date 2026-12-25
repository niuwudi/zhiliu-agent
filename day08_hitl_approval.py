import json
from typing import Annotated, TypedDict

import psycopg
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import START, END, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import Command, interrupt

from agent_core import DB, MODEL, TOOLS, TOOLS_IMPL, client

SYSTEM_PROMPT = (
    "你是「智流」工单助手，可以查询工单、统计数量、修改工单状态。"
    "需要数据时必须调用工具，不要编造；复杂任务分多步完成；"
    "修改工单状态属于写操作，系统会向用户发起确认；如果用户拒绝，不要再次尝试。"
)

DANGEROUS = {"update_ticket_status"}   # 需要人工确认的工具（写操作）


class AgentState(TypedDict):
    messages: Annotated[list, add_messages]
    approvals: dict          # tool_call_id -> True/False（这次工具调用批准了没）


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


def agent_node(state: AgentState) -> dict:
    resp = client.chat.completions.create(
        model=MODEL,
        messages=to_openai_messages(state["messages"]),
        tools=TOOLS,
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
    """人工确认节点：遇到写操作就 interrupt 暂停，等用户决定"""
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
            print(f"  [跳过] {name}({args}) —— 用户未批准")
            new_messages.append(ToolMessage(
                content=json.dumps({"error": "用户拒绝执行该写操作，工单未修改"}, ensure_ascii=False),
                tool_call_id=tc["id"],
            ))
            continue
        print(f"  [工具] {name}({args})")
        result = TOOLS_IMPL[name](**args)
        print(f"          → {result}")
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
CONFIG = {"configurable": {"thread_id": "hitl-demo"}, "recursion_limit": 24}


def ask(text: str, first: bool = False):
    print("=" * 64)
    print("用户：", text)
    msgs = []
    if first:
        msgs.append({"role": "system", "content": SYSTEM_PROMPT})
    msgs.append({"role": "user", "content": text})

    result = graph.invoke({"messages": msgs}, config=CONFIG)

    # 如果被 interrupt 暂停了，就向真人要决定，再把决定 resume 回去（可能不止一次）
    while result.get("__interrupt__"):
        req = result["__interrupt__"][0].value
        print("\n  >>> 需要人工确认 <<<")
        print(f"  模型请求: {req['tool']}({req['args']})")
        print(f"  {req['message']}")
        answer = input("  输入 y 批准 / n 拒绝：").strip().lower()
        result = graph.invoke(Command(resume=answer), config=CONFIG)

    print("助手：", result["messages"][-1].content)


ask("把工单 T-1006 的状态改为 in_progress，改完告诉我。", first=True)  # 输入 y
ask("把工单 T-1010 的状态改为 closed。")                              # 输入 n
ask("T-1008 现在是什么状态？")                                        # 只读，不会弹确认

# 直接查库看“批准/拒绝”是否真的生效
with psycopg.connect(DB) as conn:
    print("\n数据库核对：")
    for no in ("T-1006", "T-1010", "T-1008"):
        status = conn.execute("SELECT status FROM tickets WHERE ticket_no = %s", (no,)).fetchone()[0]
        print(f"  {no}: {status}")
