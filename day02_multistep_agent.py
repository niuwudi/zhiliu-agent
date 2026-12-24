import json
import os

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

client = OpenAI(
    api_key=os.getenv("DEEPSEEK_API_KEY"),
    base_url=os.getenv("DEEPSEEK_BASE_URL"),
)
MODEL = os.getenv("DEEPSEEK_MODEL")

# ========== 工具实现（模拟数据，直接存在字典里） ==========

WEATHER = {
    "北京": {"weather": "晴", "temp_c": 8},
    "南宁": {"weather": "多云", "temp_c": 21},
    "上海": {"weather": "小雨", "temp_c": 11},
}

TICKETS = {
    "T-1001": {"title": "无法登录", "status": "open", "user": "Alice", "priority": 1},
    "T-1002": {"title": "发票缺失", "status": "pending", "user": "Bob", "priority": 2},
    "T-1003": {"title": "App 启动闪退", "status": "closed", "user": "Dave", "priority": 1},
    "T-1004": {"title": "无法导出报表", "status": "open", "user": "Alice", "priority": 2},
}


def get_weather(city: str) -> dict:
    return WEATHER.get(city, {"weather": "未知", "temp_c": None})


def calculator(expression: str) -> dict:
    allowed = set("0123456789+-*/().% ")
    if not set(expression) <= allowed:
        return {"error": "只支持数字和 + - * / ( ) 运算"}
    try:
        return {"result": eval(expression)}
    except Exception as e:
        return {"error": str(e)}


def lookup_ticket(ticket_id: str) -> dict:
    info = TICKETS.get(ticket_id)
    if not info:
        return {"error": f"未找到工单 {ticket_id}"}
    return {"ticket_id": ticket_id, **info}


def list_user_tickets(user: str) -> dict:
    """只返回编号和标题，不返回状态（想看状态得再查 detail）"""
    items = [
        {"ticket_id": tid, "title": info["title"]}
        for tid, info in TICKETS.items()
        if info["user"].lower() == user.lower()
    ]
    return {"user": user, "count": len(items), "tickets": items}


def update_ticket_status(ticket_id: str, status: str) -> dict:
    valid = ("open", "pending", "in_progress", "closed")
    info = TICKETS.get(ticket_id)
    if not info:
        return {"error": f"未找到工单 {ticket_id}"}
    if status not in valid:
        return {"error": f"status 只能是 {'/'.join(valid)}"}
    old = info["status"]
    info["status"] = status
    return {"ticket_id": ticket_id, "old_status": old, "new_status": status}


TOOLS_IMPL = {
    "get_weather": get_weather,
    "calculator": calculator,
    "lookup_ticket": lookup_ticket,
    "list_user_tickets": list_user_tickets,
    "update_ticket_status": update_ticket_status,
}

# ========== 工具说明书 ==========

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "查询指定城市的当前天气（模拟数据）",
            "parameters": {
                "type": "object",
                "properties": {"city": {"type": "string", "description": "城市名，如 北京、南宁"}},
                "required": ["city"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calculator",
            "description": "计算数学表达式，支持 + - * / ( )。需要精确计算时必须用它，不要心算",
            "parameters": {
                "type": "object",
                "properties": {"expression": {"type": "string", "description": "如 (128 + 37) * 2"}},
                "required": ["expression"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "lookup_ticket",
            "description": "按工单编号查询工单的标题、状态、提交人、优先级",
            "parameters": {
                "type": "object",
                "properties": {"ticket_id": {"type": "string", "description": "工单编号，如 T-1002"}},
                "required": ["ticket_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_user_tickets",
            "description": "列出某个用户提交过的所有工单编号和标题（不含状态）",
            "parameters": {
                "type": "object",
                "properties": {"user": {"type": "string", "description": "提交人姓名，如 Alice"}},
                "required": ["user"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_ticket_status",
            "description": "修改指定工单的状态",
            "parameters": {
                "type": "object",
                "properties": {
                    "ticket_id": {"type": "string", "description": "工单编号"},
                    "status": {
                        "type": "string",
                        "enum": ["open", "pending", "in_progress", "closed"],
                        "description": "新状态",
                    },
                },
                "required": ["ticket_id", "status"],
            },
        },
    },
]


# ========== Agent 主循环 ==========

def run_agent(question: str, max_steps: int = 8) -> str:
    messages = [
        {
            "role": "system",
            "content": (
                "你是一个工单助手。需要查数据或精确计算时必须调用工具，不要编造。"
                "复杂任务可以分多步完成：先调用工具获取信息，看清结果后再决定下一步。"
            ),
        },
        {"role": "user", "content": question},
    ]
    total_tokens = 0
    tool_steps = 0

    for _ in range(max_steps):
        resp = client.chat.completions.create(
            model=MODEL,
            messages=messages,
            tools=TOOLS,
            extra_body={"thinking": {"type": "disabled"}},
        )
        total_tokens += resp.usage.total_tokens
        msg = resp.choices[0].message

        # 模型不再调工具 → 最终回答
        if not msg.tool_calls:
            print(f"  （共 {tool_steps} 次工具调用，合计 {total_tokens} tokens）")
            return msg.content

        # 把模型这条“调用单”消息放回历史
        messages.append(msg)
        for tc in msg.tool_calls:
            tool_steps += 1
            name = tc.function.name
            args = json.loads(tc.function.arguments or "{}")
            print(f"  [第 {tool_steps} 次工具调用] {name}({args})")
            result = TOOLS_IMPL[name](**args)
            print(f"      → {result}")
            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,
                "content": json.dumps(result, ensure_ascii=False),
            })

    return "超过最大步数，停止。"


for q in [
    "Alice 提交过哪些工单？把其中状态为 open 的工单改成 in_progress，并告诉我改完的结果。",
    "T-1002 是谁提交的？他还有没有别的工单？",
]:
    print("=" * 64)
    print("用户：", q)
    print("助手：", run_agent(q))

print("\n当前工单状态：", {k: v["status"] for k, v in TICKETS.items()})
