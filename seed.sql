-- W10 · 智流演示数据库初始化（postgres 容器首次启动时自动执行）
-- 用户 / 库名由 compose 的 POSTGRES_USER=qizhi / POSTGRES_DB=zhiliu 创建

CREATE TABLE IF NOT EXISTS users (
    id SERIAL PRIMARY KEY,
    name TEXT UNIQUE NOT NULL,
    city TEXT,
    role TEXT NOT NULL DEFAULT 'customer'
);

CREATE TABLE IF NOT EXISTS tickets (
    id SERIAL PRIMARY KEY,
    ticket_no TEXT UNIQUE NOT NULL,
    user_id INT NOT NULL REFERENCES users(id),
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    priority INT NOT NULL DEFAULT 2,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

INSERT INTO users (name, city, role) VALUES
    ('Alice', '南宁', 'customer'),
    ('Bob',   '柳州', 'customer'),
    ('Carol', '桂林', 'agent'),
    ('Dave',  '南宁', 'customer'),
    ('Eva',   '北京', 'customer')
ON CONFLICT (name) DO NOTHING;

INSERT INTO tickets (ticket_no, user_id, title, status, priority, created_at)
SELECT v.ticket_no, u.id, v.title, v.status, v.priority, v.created_at::timestamptz
FROM (VALUES
    ('T-1001', 'Alice', '无法登录',       'open',        1, '2026-12-10'),
    ('T-1002', 'Bob',   '发票缺失',       'pending',     2, '2026-12-11'),
    ('T-1003', 'Dave',  'App 启动闪退',   'closed',      1, '2026-12-12'),
    ('T-1004', 'Alice', '无法导出报表',   'open',        2, '2026-12-13'),
    ('T-1005', 'Eva',   '会员未到账',     'open',        1, '2026-12-14'),
    ('T-1006', 'Bob',   '退款申请',       'pending',     1, '2026-12-15'),
    ('T-1007', 'Dave',  '修改绑定手机号', 'closed',      3, '2026-12-15'),
    ('T-1008', 'Eva',   '账号被锁定',     'in_progress', 2, '2026-12-16'),
    ('T-1009', 'Alice', '优惠券无法使用', 'pending',     3, '2026-12-16'),
    ('T-1010', 'Bob',   '订单状态错误',   'open',        2, '2026-12-17'),
    ('T-1011', 'Dave',  '响应速度慢',     'open',        3, '2026-12-17'),
    ('T-1012', 'Eva',   '密码重置失败',   'closed',      2, '2026-12-18')
) AS v(ticket_no, user_name, title, status, priority, created_at)
JOIN users u ON u.name = v.user_name
ON CONFLICT (ticket_no) DO NOTHING;
