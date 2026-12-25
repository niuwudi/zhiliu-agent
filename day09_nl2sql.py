import json
import os
import re

import psycopg
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()
client = OpenAI(
    api_key=os.getenv("DEEPSEEK_API_KEY"),
    base_url=os.getenv("DEEPSEEK_BASE_URL"),
    timeout=60,
    max_retries=2,
)
MODEL = os.getenv("DEEPSEEK_MODEL")
DB = os.getenv("ZHILIU_DB_URL")

SCHEMA = """
users 表：id, name(姓名), city(城市), role(角色)
tickets 表：id, ticket_no(工单编号，如 T-1002), user_id(对应 users.id), title(标题),
             status(状态：open/pending/in_progress/closed), priority(优先级 1最高/2中/3最低),
             created_at(创建时间), updated_at(更新时间)
"""

SQL_SYSTEM_PROMPT = f"""你是 PostgreSQL 数据分析师。根据用户问题，写出**一条** PostgreSQL SELECT 查询。

【表结构】
{SCHEMA}

【硬性要求】
1. 只输出一条 SELECT 语句，不要解释、不要 markdown 代码块、末尾不要分号。
2. 只能查询 users 和 tickets 两张表。
3. 结果列起简短英文别名（如 status, cnt, name）；行数可能多时加 LIMIT 20。"""

# 不该出现在“只读查询”里的关键字（单词边界匹配，created_at 不会被 create 误伤）
FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|truncate|create|grant|revoke|copy|call|do)\b", re.I
)


def clean_sql(text: str) -> str:
    text = text.strip()
    if "```" in text:
        text = text.replace("```sql", "").replace("```", "")
    return text.strip().rstrip(";").strip()


def validate_sql(sql: str):
    """返回 None = 通过；返回字符串 = 拒绝原因"""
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
    """只读连接执行：数据库层再上一道锁"""
    with psycopg.connect(DB) as conn:
        conn.read_only = True
        cur = conn.execute(sql)
        columns = [d.name for d in cur.description]
        rows = cur.fetchall()
    return columns, [list(r) for r in rows]


def safe(v):
    return v if isinstance(v, (int, float, bool, str)) or v is None else str(v)


def ask_data(question: str):
    print("=" * 64)
    print("问题：", question)

    # 1) 模型写 SQL
    resp = client.chat.completions.create(
        model=MODEL,
        messages=[
            {"role": "system", "content": SQL_SYSTEM_PROMPT},
            {"role": "user", "content": question},
        ],
        extra_body={"thinking": {"type": "disabled"}},
    )
    sql = clean_sql(resp.choices[0].message.content)
    print("生成的 SQL：", sql)

    # 2) 代码校验
    problem = validate_sql(sql)
    if problem:
        print("被拦截：", problem)
        return

    # 3) 只读执行
    try:
        columns, rows = run_readonly(sql)
    except Exception as e:
        print("执行出错：", type(e).__name__, str(e)[:200])
        return

    print("结果：", columns)
    for r in rows[:20]:
        print("   ", [safe(x) for x in r])
    print(f"（共 {len(rows)} 行）")

    # 4) 结果交给模型说人话
    resp2 = client.chat.completions.create(
        model=MODEL,
        messages=[
            {"role": "system", "content": "你是数据分析助手。根据给定查询结果用一两句中文回答用户问题，数字必须与结果一致，不要编造。"},
            {"role": "user", "content": f"问题：{question}\nSQL：{sql}\n查询结果（列={columns}）：{json.dumps([[safe(x) for x in r] for r in rows[:20]], ensure_ascii=False)}"},
        ],
        extra_body={"thinking": {"type": "disabled"}},
    )
    print("结论：", resp2.choices[0].message.content.strip())


# ===== 3 个分析问题 =====
ask_data("每个状态的工单各有多少张？")
ask_data("优先级为 1 的工单有几张？")
ask_data("Alice、Bob、Dave、Eva 各提交了多少张工单？")

# ===== 护栏演示（不调模型，只看校验器/只读库的反应） =====
print("\n===== 护栏演示 =====")
for s in [
    "DELETE FROM tickets",
    "SELECT * FROM tickets; DROP TABLE tickets",
    "UPDATE tickets SET status='closed'",
]:
    print(f"校验 {s!r} -> {validate_sql(s)}")

try:
    run_readonly("UPDATE tickets SET status='closed' WHERE ticket_no='T-1001'")
except Exception as e:
    print("数据库层拦截 ->", type(e).__name__)
