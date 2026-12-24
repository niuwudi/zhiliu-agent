from mcp.server.mcpserver import MCPServer

mcp = MCPServer("zhiliu-ticket-tools")

TICKETS = {
    "T-1001": {"title": "无法登录", "status": "open", "user": "Alice", "priority": 1},
    "T-1002": {"title": "发票缺失", "status": "pending", "user": "Bob", "priority": 2},
    "T-1003": {"title": "App 启动闪退", "status": "closed", "user": "Dave", "priority": 1},
    "T-1004": {"title": "无法导出报表", "status": "open", "user": "Alice", "priority": 2},
}


@mcp.tool()
def lookup_ticket(ticket_id: str) -> dict:
    """按工单编号查询工单的标题、状态、提交人、优先级"""
    info = TICKETS.get(ticket_id)
    if not info:
        return {"error": f"未找到工单 {ticket_id}"}
    return {"ticket_id": ticket_id, **info}


@mcp.tool()
def list_user_tickets(user: str) -> dict:
    """列出某个用户提交过的所有工单编号和标题（不含状态）"""
    items = [
        {"ticket_id": tid, "title": info["title"]}
        for tid, info in TICKETS.items()
        if info["user"].lower() == user.lower()
    ]
    return {"user": user, "count": len(items), "tickets": items}


@mcp.tool()
def update_ticket_status(ticket_id: str, status: str) -> dict:
    """修改指定工单的状态，status 只能是 open/pending/in_progress/closed"""
    valid = ("open", "pending", "in_progress", "closed")
    info = TICKETS.get(ticket_id)
    if not info:
        return {"error": f"未找到工单 {ticket_id}"}
    if status not in valid:
        return {"error": f"status 只能是 {'/'.join(valid)}"}
    old = info["status"]
    info["status"] = status
    return {"ticket_id": ticket_id, "old_status": old, "new_status": status}


@mcp.tool()
def calculator(expression: str) -> dict:
    """计算数学表达式，支持 + - * / ( )"""
    allowed = set("0123456789+-*/().% ")
    if not set(expression) <= allowed:
        return {"error": "只支持数字和 + - * / ( ) 运算"}
    try:
        return {"result": eval(expression)}
    except Exception as e:
        return {"error": str(e)}


mcp.run(transport="stdio")
