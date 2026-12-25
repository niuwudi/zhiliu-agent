import json
from typing import TypedDict

from langgraph.graph import StateGraph, START, END

from agent_core import client, MODEL, TOOLS, TOOLS_IMPL

SYSTEM_PROMPT = (
    "你是「智流」工单助手，可以查询工单、统计数量、修改工单状态。"
    "需要数据时必须调用工具，不要编造；复杂任务分多步完成；"
    "修改状态前先确认工单号来自工具查询结果。"
)


class AgentState(TypedDict):
    messages: list


def agent_node(state: AgentState) -> dict:
    """节点 1 · 问模型：要调工具，还是给最终答案"""
    resp = client.chat.completions.create(
        model=MODEL,
        messages=state["messages"],
        tools=TOOLS,
        extra_body={"thinking": {"type": "disabled"}},
    )
    msg = resp.choices[0].message
    return {"messages": state["messages"] + [msg]}


def tools_node(state: AgentState) -> dict:
    """节点 2 · 执行模型要的工具，把结果追加回消息"""
    last = state["messages"][-1]
    new_messages = []
    for tc in last.tool_calls:
        name = tc.function.name
        args = json.loads(tc.function.arguments or "{}")
        print(f"  [工具] {name}({args})")
        result = TOOLS_IMPL[name](**args)
        print(f"          → {result}")
        new_messages.append({
            "role": "tool",
            "tool_call_id": tc.id,
            "content": json.dumps(result, ensure_ascii=False),
        })
    return {"messages": state["messages"] + new_messages}


def should_continue(state: AgentState) -> str:
    """条件边：最后一条消息带 tool_calls 就去 tools，否则结束"""
    last = state["messages"][-1]
    if getattr(last, "tool_calls", None):
        return "tools"
    return "end"


# ========== 拼图：节点 + 边 ==========
builder = StateGraph(AgentState)
builder.add_node("agent", agent_node)
builder.add_node("tools", tools_node)
builder.add_edge(START, "agent")                                        # 起点 → agent
builder.add_conditional_edges("agent", should_continue, {"tools": "tools", "end": END})
builder.add_edge("tools", "agent")                                      # 工具跑完 → 回到 agent

graph = builder.compile()

print("=== 状态图结构（mermaid）===")
print(graph.get_graph().draw_mermaid())
print()

for q in [
    "T-1002 现在是什么状态？是谁提交的？",
    "把工单 T-1002 的状态改为 in_progress，改完告诉我结果。",
]:
    print("=" * 64)
    print("用户：", q)
    result = graph.invoke(
        {
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": q},
            ]
        },
        config={"recursion_limit": 24},   # 对应以前的 max_steps：最多 24 个图步（约 12 轮工具）
    )
    print("助手：", result["messages"][-1].content)
