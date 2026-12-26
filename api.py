"""W10 Day 1 · 智流 HTTP 服务：把 LangGraph Agent（含 HITL）包成 FastAPI。

接口：
  GET  /health   健康检查
  POST /chat     发一句话；正常返回 status=completed + answer；需要人工确认时返回 status=pending_approval + approval
  POST /approve  对 pending_approval 做决定（approved true/false）并继续执行
  GET  /docs     自动接口文档（Swagger UI）

会话：一个 thread_id = 一个会话；checkpointer 仍是 InMemorySaver（进程内存版，重启服务后会话清空）。
"""
import uuid

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from langgraph.types import Command
from pydantic import BaseModel, Field

import agent_v2

app = FastAPI(title="智流 Agent API", version="0.3.0")
app.mount("/static", StaticFiles(directory="static"), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse("static/index.html")

# 待确认的写操作：thread_id -> interrupt 请求（/approve 时校验用；重启清空）
PENDING: dict = {}


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)
    thread_id: str | None = None


class ApproveRequest(BaseModel):
    thread_id: str = Field(min_length=1)
    approved: bool


def _invoke(payload, tid: str):
    """调图并统计本次请求花掉的模型 tokens；返回 (result, tokens)"""
    before = len(agent_v2.USAGE)
    result = agent_v2.graph.invoke(payload, config=agent_v2.new_config(tid))
    tokens = sum(x["total_tokens"] for x in agent_v2.USAGE[before:])
    return result, tokens


def _pending_response(tid: str, req: dict, tokens: int) -> dict:
    PENDING[tid] = req
    return {
        "thread_id": tid,
        "status": "pending_approval",
        "approval": req,
        "tokens_this_request": tokens,
    }


def _completed_response(tid: str, result: dict, tokens: int) -> dict:
    PENDING.pop(tid, None)
    return {
        "thread_id": tid,
        "status": "completed",
        "answer": result["messages"][-1].content or "",
        "tokens_this_request": tokens,
    }


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/chat")
def chat(req: ChatRequest):
    tid = req.thread_id or uuid.uuid4().hex[:8]
    if tid in PENDING:
        raise HTTPException(status_code=409, detail="该会话有待确认的写操作，请先调用 POST /approve")

    cfg = agent_v2.new_config(tid)
    state = agent_v2.graph.get_state(cfg).values or {}
    msgs = []
    if not state.get("messages"):
        msgs.append({"role": "system", "content": agent_v2.SYSTEM_PROMPT})
    msgs.append({"role": "user", "content": req.message})

    result, tokens = _invoke({"messages": msgs}, tid)
    if result.get("__interrupt__"):
        return _pending_response(tid, result["__interrupt__"][0].value, tokens)
    return _completed_response(tid, result, tokens)


@app.post("/approve")
def approve(req: ApproveRequest):
    if req.thread_id not in PENDING:
        raise HTTPException(status_code=409, detail="该会话没有待确认的操作（请先 POST /chat 触发）")

    answer = "y" if req.approved else "n"
    result, tokens = _invoke(Command(resume=answer), req.thread_id)
    if result.get("__interrupt__"):
        return _pending_response(req.thread_id, result["__interrupt__"][0].value, tokens)
    return _completed_response(req.thread_id, result, tokens)
