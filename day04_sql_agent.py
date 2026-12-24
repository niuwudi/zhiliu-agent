import json
import os

import psycopg
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

client = OpenAI(
    api_key=os.getenv("DEEPSEEK_API_KEY"),
    base_url=os.getenv("DEEPSEEK_BASE_URL"),
)
MODEL = os.getenv("DEEPSEEK_MODEL")
DB = os.getenv("ZHILIU_DB_URL")

VALID_STATUS = ("open", "pending", "in_progress", "closed")


# ========== 工具实现：真的查 PostgreSQL zhiliu 库 ==========

def lookup_ticket(ticket_no: str) -> dict:
    """按工单编号查询工单详情：标题、状态、提交人、优先级、创建日期"""
    with psycopg.connect(DB) as conn:
        row = conn.execute(
            """
            SELECT t.ticket_no, t.title, t.status, t.priority,
                   u.name, u.city, to_char(t.created_at, 'YYYY-MM-DD')
            FROM tickets t
            JOIN users u ON u.id = t.user_id
            WHERE t.ticket_no = %s
            """,
            (ticket_no.upper(),),
        ).fetchone()
    if not row:
        return {"error": f"未找到工单 {ticket_no}"}
    return {
        "ticket_no": row[0],
        "title": row[1],
        "status": row[2],
        "priority": row[3],
        "user": row[4],
        "city": row[5],
        "created_at": row[6],
    }


def list_user_tickets(user: str) -> dict:
    """列出某个用户提交过的全部工单（编号、标题、状态）"""
    with psycopg.connect(DB) as conn:
        rows = conn.execute(
            """
            SELECT t.ticket_no, t.title, t.status
            FROM tickets t
            JOIN users u ON u.id = t.user_id
            WHERE lower(u.name) = lower(%s)
            ORDER BY t.ticket_no
            """,
            (user,),
        ).fetchall()
    return {
        "user": user,
        "count": len(rows),
        "tickets": [{"ticket_no": r[0], "title": r[1], "status": r[2]} for r in rows],
    }


def update_ticket_status(ticket_no: str, status: str) -> dict:
    """修改指定工单的状态（status 只能是 open/pending/in_progress/closed）"""
    if status not in VALID_STATUS:
        return {"error": f"status 只能是 {'/'.join(VALID_STATUS)}"}
    with psycopg.connect(DB) as conn:
        row = conn.execute(
            "SELECT status FROM tickets WHERE ticket_no = %s", (ticket_no.upper(),)
        ).fetchone()
        if not row:
            return {"error": f"未找到工单 {ticket_no}"}
        old = row[0]
        conn.execute(
            "UPDATE tickets SET status = %s, updated_at = now() WHERE ticket_no = %s",
            (status, ticket_no.upper()),
        )
    return {"ticket_no": ticket_no.upper(), "old_status": old, "new_status": status}


def count_tickets(status: str) -> dict:
    """统计某个状态的工单数量"""
    with psycopg.connect(DB) as conn:
        row = conn.execute(
            "SELECT COUNT(*) FROM tickets WHERE status = %s", (status,)
        ).fetchone()
    return {"status": status, "count": row[0]}


def calculator(expression: str) -> dict:
    """计算数学表达式，支持 + - * / ( )"""
    allowed = set("0123456789+-*/().% ")
    if not set(expression) <= allowed:
        return {"error": "只支持数字和 + - * / ( ) 运算"}
    try:
        return {"result": eval(expression)}
    except Exception as e:
        return {"error": str(e)}


TOOLS_IMPL = {
    "lookup_ticket": lookup_ticket,
    "list_user_tickets": list_user_tickets,
    "update_ticket_status": update_ticket_status,
    "count_tickets": count_tickets,
    "calculator": calculator,
}

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "lookup_ticket",
            "description": "按工单编号查询工单的标题、状态、提交人、优先级、创建日期",
            "parameters": {
                "type": "object",
                "properties": {"ticket_no": {"type": "string", "description": "工单编号，如 T-1002"}},
                "required": ["ticket_no"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_user_tickets",
            "description": "列出某个用户提交过的全部工单（编号、标题、状态）",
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
                    "ticket_no": {"type": "string", "description": "工单编号"},
                    "status": {
                        "type": "string",
                        "enum": ["open", "pending", "in_progress", "closed"],
                        "description": "新状态",
                    },
                },
                "required": ["ticket_no", "status"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "count_tickets",
            "description": "统计某个状态的工单数量",
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {
                        "type": "string",
                        "enum": ["open", "pending", "in_progress", "closed"],
                        "description": "要统计的状态",
                    }
                },
                "required": ["status"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calculator",
            "description": "计算数学表达式，支持 + - * / ( )",
            "parameters": {
                "type": "object",
                "properties": {"expression": {"type": "string", "description": "如 (128 + 37) * 2"}},
                "required": ["expression"],
            },
        },
    },
]


def run_agent(question: str, max_steps: int = 8) -> str:
    messages = [
        {
            "role": "system",
            "content": (
                "你是「智流」工单助手，可以查询工单、统计数量、修改工单状态。"
                "需要数据时必须调用工具，不要编造；复杂任务分多步完成；"
                "修改状态前先确认工单号来自工具查询结果。"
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

        if not msg.tool_calls:
            print(f"  （共 {tool_steps} 次工具调用，合计 {total_tokens} tokens）")
            return msg.content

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
    "T-1002 现在是什么状态？是谁提交的？",
    "现在还有多少张状态为 open 的工单？",
    "Alice 提交过哪些工单？把其中状态为 open 的工单改成 in_progress，改完告诉我结果。",
]:
    print("=" * 64)
    print("用户：", q)
    print("助手：", run_agent(q))

# 直接查库确认修改真的落库了
with psycopg.connect(DB) as conn:
    rows = conn.execute("SELECT status, COUNT(*) FROM tickets GROUP BY status ORDER BY status").fetchall()
print("\n工单状态统计：", dict(rows))
