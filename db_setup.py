import os

import psycopg
from dotenv import load_dotenv

load_dotenv()
DB = os.getenv("ZHILIU_DB_URL")

USERS = [
    ("Alice", "南宁", "customer"),
    ("Bob", "柳州", "customer"),
    ("Carol", "桂林", "agent"),
    ("Dave", "南宁", "customer"),
    ("Eva", "北京", "customer"),
]

TICKETS = [
    ("T-1001", "Alice", "无法登录", "open", 1, "2026-12-10"),
    ("T-1002", "Bob", "发票缺失", "pending", 2, "2026-12-11"),
    ("T-1003", "Dave", "App 启动闪退", "closed", 1, "2026-12-12"),
    ("T-1004", "Alice", "无法导出报表", "open", 2, "2026-12-13"),
    ("T-1005", "Eva", "会员未到账", "open", 1, "2026-12-14"),
    ("T-1006", "Bob", "退款申请", "pending", 1, "2026-12-15"),
    ("T-1007", "Dave", "修改绑定手机号", "closed", 3, "2026-12-15"),
    ("T-1008", "Eva", "账号被锁定", "in_progress", 2, "2026-12-16"),
    ("T-1009", "Alice", "优惠券无法使用", "pending", 3, "2026-12-16"),
    ("T-1010", "Bob", "订单状态错误", "open", 2, "2026-12-17"),
    ("T-1011", "Dave", "响应速度慢", "open", 3, "2026-12-17"),
    ("T-1012", "Eva", "密码重置失败", "closed", 2, "2026-12-18"),
]

with psycopg.connect(DB) as conn:
    conn.execute("DROP TABLE IF EXISTS tickets")
    conn.execute("DROP TABLE IF EXISTS users")
    conn.execute(
        """
        CREATE TABLE users (
            id SERIAL PRIMARY KEY,
            name TEXT UNIQUE NOT NULL,
            city TEXT,
            role TEXT NOT NULL DEFAULT 'customer'
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE tickets (
            id SERIAL PRIMARY KEY,
            ticket_no TEXT UNIQUE NOT NULL,
            user_id INT NOT NULL REFERENCES users(id),
            title TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'open',
            priority INT NOT NULL DEFAULT 2,
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """
    )
    for name, city, role in USERS:
        conn.execute("INSERT INTO users (name, city, role) VALUES (%s, %s, %s)", (name, city, role))
    for ticket_no, user, title, status, priority, created_at in TICKETS:
        conn.execute(
            """
            INSERT INTO tickets (ticket_no, user_id, title, status, priority, created_at)
            VALUES (%s, (SELECT id FROM users WHERE name = %s), %s, %s, %s, %s::date)
            """,
            (ticket_no, user, title, status, priority, created_at),
        )
    users_n = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    tickets_n = conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]

print(f"数据库重建完成：users {users_n} 行，tickets {tickets_n} 行")
