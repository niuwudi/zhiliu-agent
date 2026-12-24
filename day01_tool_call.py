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

# ========== ① 工具的真正实现（今天先用写死的模拟数据） ==========

WEATHER = {
    "北京": {"weather": "晴", "temp_c": 8},
    "南宁": {"weather": "多云", "temp_c": 21},
    "上海": {"weather": "小雨", "temp_c": 11},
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


TICKETS = {
    "T-1001": {"title": "无法登录", "status": "open", "user": "Alice", "priority": 1},
    "T-1002": {"title": "发票缺失", "status": "pending", "user": "Bob", "priority": 2},
    "T-1003": {"title": "App 启动闪退", "status": "closed", "user": "Dave", "priority": 1},
}


def lookup_ticket(ticket_id: str) -> dict:
    return TICKETS.get(ticket_id, {"error": f"未找到工单 {ticket_id}"})


TOOLS_IMPL = {
    "get_weather": get_weather,
    "calculator": calculator,
    "lookup_ticket": lookup_ticket,
}

# ========== ② 给模型看的工具说明书（JSON Schema） ==========

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "查询指定城市的当前天气（模拟数据）",
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {"type": "string", "description": "城市名，如 北京、南宁、上海"},
                },
                "required": ["city"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calculator",
            "description": "计算一个数学表达式，支持 + - * / ( )。需要精确计算时必须用它，不要心算",
            "parameters": {
                "type": "object",
                "properties": {
                    "expression": {"type": "string", "description": "如 (128 + 37) * 2"},
                },
                "required": ["expression"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "lookup_ticket",
            "description": "按工单编号查询工单的状态、标题、提交人、优先级",
            "parameters": {
                "type": "object",
                "properties": {
                    "ticket_id": {"type": "string", "description": "工单编号，如 T-1002"},
                },
                "required": ["ticket_id"],
            },
        },
    },
]


# ========== ③ Agent 循环：调模型 → 要不要用工具 → 执行 → 回填 → 再调 ==========

def run_agent(question: str, max_steps: int = 5) -> str:
    messages = [
        {"role": "system", "content": "你是一个工单助手。需要查询实时数据或精确计算时必须调用工具，不要编造。"},
        {"role": "user", "content": question},
    ]

    for _ in range(max_steps):
        resp = client.chat.completions.create(
            model=MODEL,
            messages=messages,
            tools=TOOLS,
            extra_body={"thinking": {"type": "disabled"}},
        )
        msg = resp.choices[0].message

        # 模型没要工具 → 这就是最终回答
        if not msg.tool_calls:
            return msg.content

        # 模型要调工具：先把这条 assistant 消息原样放回历史
        messages.append(msg)
        for tc in msg.tool_calls:
            name = tc.function.name
            args = json.loads(tc.function.arguments or "{}")
            print(f"  [工具调用] {name}({args})")
            result = TOOLS_IMPL[name](**args)
            print(f"  [工具结果] {result}")
            messages.append({
                "role": "tool",
                "tool_call_id": tc.id,          # 和这次调用一一对应
                "content": json.dumps(result, ensure_ascii=False),
            })

    return "超过最大步数，停止。"


for q in [
    "工单 T-1002 现在是什么状态？",
    "帮我算一下 (128 + 37) * 2 等于多少？",
    "北京今天天气怎么样？",
]:
    print("=" * 60)
    print("用户：", q)
    print("助手：", run_agent(q))
