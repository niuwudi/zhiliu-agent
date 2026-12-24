import asyncio
import sys
from pathlib import Path

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

SERVER = StdioServerParameters(
    command=sys.executable,                      # 用当前这个 venv 的 python
    args=["mcp_server.py"],
    cwd=str(Path(__file__).resolve().parent),    # 保证找得到 mcp_server.py
)


async def main():
    async with stdio_client(SERVER) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            tools = await session.list_tools()
            print("MCP Server 提供的工具：")
            for t in tools.tools:
                print(" -", t.name, "|", (t.description or "")[:40])

            r1 = await session.call_tool("lookup_ticket", {"ticket_id": "T-1002"})
            print("\n[1] lookup_ticket(T-1002):")
            for c in r1.content:
                print("   ", getattr(c, "text", c))

            r2 = await session.call_tool(
                "update_ticket_status", {"ticket_id": "T-1002", "status": "in_progress"}
            )
            print("\n[2] update_ticket_status(T-1002 -> in_progress):")
            for c in r2.content:
                print("   ", getattr(c, "text", c))

            r3 = await session.call_tool("lookup_ticket", {"ticket_id": "T-1002"})
            print("\n[3] 再查一次 lookup_ticket(T-1002):")
            for c in r3.content:
                print("   ", getattr(c, "text", c))


asyncio.run(main())
