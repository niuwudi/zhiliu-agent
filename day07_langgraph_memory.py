import json
from typing import Annotated, TypedDict

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import START, END, StateGraph
from langgraph.graph.message import add_messages

from agent_core import MODEL, TOOLS, TOOLS_IMPL, client

SYSTEM_PROMPT = (
    "你是「智流」工单助手，可以查询工单、统计数量、修改工单状态。"
    "需要数据时必须调用工具，不要编造；复杂任务分多步完成；"
    "修改状态前先确认工单号来自工具查询结果；指代不明时先看对话历史。"
)


class AgentState(TypedDict):
    messages: Annotated[list, add_messages]   # ← 追加式，不是覆盖


# ========== LangChain 消息 ⇄ OpenAI messages 转换 ==========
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
    """OpenAI SDK 的响应消息 → LangChain AIMessage"""
    tool_calls = []
    for tc in (msg.tool_calls or []):
        tool_calls.append({
            "id": tc.id,
            "name": tc.function.name,
            "args": json.loads(tc.function.arguments or "{}"),
            "type": "tool_call",
        })
    return AIMessage(content=msg.content or "", tool_calls=tool_calls)


# ========== 节点 ==========
def agent_node(state: AgentState) -> dict:
    resp = client.chat.completions.create(
        model=MODEL,
        messages=to_openai_messages(state["messages"]),
        tools=TOOLS,
        extra_body={"thinking": {"type": "disabled"}},
    )
    return {"messages": [to_ai_message(resp.choices[0].message)]}   # 只返回“新增的”


def tools_node(state: AgentState) -> dict:
    last = state["messages"][-1]          # AIMessage.tool_calls 是 list[dict]
    new_messages = []
    for tc in last.tool_calls:
        name, args = tc["name"], tc["args"]
        print(f"  [工具] {name}({args})")
        result = TOOLS_IMPL[name](**args)
        print(f"          → {result}")
        new_messages.append(ToolMessage(
            content=json.dumps(result, ensure_ascii=False),
            tool_call_id=tc["id"],
        ))
    return {"messages": new_messages}


def should_continue(state: AgentState) -> str:
    last = state["messages"][-1]
    if isinstance(last, AIMessage) and last.tool_calls:
        return "tools"
    return "end"


# ========== 拼图 + 装上 checkpointer ==========
builder = StateGraph(AgentState)
builder.add_node("agent", agent_node)
builder.add_node("tools", tools_node)
builder.add_edge(START, "agent")
builder.add_conditional_edges("agent", should_continue, {"tools": "tools", "end": END})
builder.add_edge("tools", "agent")

graph = builder.compile(checkpointer=InMemorySaver())   # ← 记忆在这里

CONFIG = {"configurable": {"thread_id": "demo-1"}, "recursion_limit": 24}


def ask(text: str, first: bool = False):
    print("=" * 64)
    print("用户：", text)
    if first:
        payload = {"messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": text},
        ]}
    else:
        payload = {"messages": [{"role": "user", "content": text}]}   # 后续只发新的一句
    result = graph.invoke(payload, config=CONFIG)
    print(f"  （当前会话共 {len(result['messages'])} 条消息）")
    print("助手：", result["messages"][-1].content)


ask("T-1005 现在是什么状态？是谁提交的？", first=True)
ask("把它改成 in_progress，改完告诉我结果。")
ask("刚才我让你改的是哪张工单？")

# 换一个 thread_id：应该完全不知道 demo-1 的内容
print("\n--- 换 thread_id=demo-2（应不记得 demo-1）---")
other = graph.invoke(
    {"messages": [{"role": "user", "content": "刚才我们改了哪张工单？"}]},
    config={"configurable": {"thread_id": "demo-2"}, "recursion_limit": 24},
)
print("助手：", other["messages"][-1].content)
