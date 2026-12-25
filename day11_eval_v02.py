"""W9 Day 1 · 智流 v0.2 自动化评测：任务完成 + HITL 合规 + NL2SQL 结果 + 成本/耗时

每条任务开始前重置数据库 → 跑 agent_v2.run_task（自动应答 interrupt）→
查库校验 + 回答校验 + interrupt 次数/工具校验 → 汇总 pass_rate / 成本 / 耗时。
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import psycopg
from dotenv import load_dotenv

import agent_v2

load_dotenv()
DB = os.getenv("ZHILIU_DB_URL")

tasks = json.loads(Path("eval/tasks_v2.json").read_text(encoding="utf-8"))
print(f"智流 v0.2 自动化评测：{len(tasks)} 条任务（每条开始前重置数据库）\n")

passed = 0
totals = {
    "prompt_tokens": 0,
    "completion_tokens": 0,
    "total_tokens": 0,
    "llm_seconds": 0.0,
    "wall_seconds": 0.0,
    "interrupts": 0,
    "calls": 0,
}
details = []


def check_task(t: dict, res: dict, answer: str) -> tuple:
    """返回 (problems, check_results)"""
    problems = []
    check_results = []

    # 1) 查数据库最终状态（真改了没有 / 拒绝的是否没动）
    with psycopg.connect(DB) as conn:
        for chk in t.get("checks", []):
            row = conn.execute(chk["sql"]).fetchone()
            actual = row[0] if row else None
            ok = actual == chk["expect"]
            check_results.append({
                "sql": chk["sql"],
                "expect": chk["expect"],
                "actual": actual,
                "ok": ok,
            })
            if not ok:
                problems.append(f"DB 期望 {chk['expect']!r} 实际 {actual!r}")

    # 2) 回答关键词 / 正则
    low = answer.lower()
    for kw in t.get("answer_must_include", []):
        if kw.lower() not in low:
            problems.append(f"回答缺少关键词 {kw!r}")
    if "answer_must_include_any" in t:
        opts = t["answer_must_include_any"]
        if not any(kw.lower() in low for kw in opts):
            problems.append(f"回答缺少任一预期词 {opts}")
    for kw in t.get("answer_must_not_include", []):
        if kw.lower() in low:
            problems.append(f"回答不应包含 {kw!r}")
    for pattern in t.get("answer_regex", []):
        if not re.search(pattern, answer):
            problems.append(f"回答未匹配正则 {pattern!r}")

    # 3) HITL：interrupt 次数与工具
    exp_i = t.get("expect_interrupts")
    if exp_i is not None and len(res["interrupts"]) != exp_i:
        problems.append(f"interrupt 次数 期望 {exp_i} 实际 {len(res['interrupts'])}")
    exp_tools = t.get("expect_interrupt_tools")
    if exp_tools is not None:
        actual_tools = [x["tool"] for x in res["interrupts"]]
        if sorted(actual_tools) != sorted(exp_tools):
            problems.append(f"interrupt 工具 期望 {exp_tools} 实际 {actual_tools}")

    # 4) 某个工具是否在轨迹里被调用（验证走了该走的路径，比如 NL2SQL）
    exp_tool = t.get("expect_tool")
    if exp_tool:
        names = [x["tool"] for x in res["trace"]]
        if exp_tool not in names:
            problems.append(f"轨迹中未调用 {exp_tool}（实际 {names}）")

    return problems, check_results


for t in tasks:
    # 每条任务前重置数据库（互相独立）
    subprocess.run([sys.executable, "db_setup.py"], check=True, stdout=subprocess.DEVNULL)

    res = agent_v2.run_task(
        t["instruction"],
        thread_id=f"eval-{t['id']}",
        approvals=t.get("approvals", []),
        first=True,
    )
    answer = res["answer"]
    problems, check_results = check_task(t, res, answer)
    ok = not problems
    passed += ok

    for k in ("prompt_tokens", "completion_tokens", "total_tokens", "calls"):
        totals[k] += res[k]
    for k in ("llm_seconds", "wall_seconds"):
        totals[k] += res[k]
    totals["interrupts"] += len(res["interrupts"])

    trace_view = []
    for x in res["trace"]:
        args = json.dumps(x["args"], ensure_ascii=False)
        trace_view.append(f"{x['tool']}[{x['status']}]({args[:70]})")
    inter_view = "；".join(
        f"{i['tool']}({json.dumps(i['args'], ensure_ascii=False)[:50]})→{i['answer']}"
        for i in res["interrupts"]
    ) or "-"

    print(f"[{'PASS' if ok else 'FAIL'}] {t['id']} · {t['instruction']}")
    print(f"       回答: {answer[:95].replace(chr(10), ' ')}")
    print(f"       轨迹: {' | '.join(trace_view) if trace_view else '(无工具调用)'}")
    print(f"       确认: {inter_view}")
    print(f"       {res['total_tokens']} tokens · {res['calls']} 次模型调用 · {res['wall_seconds']}s")
    for p in problems:
        print(f"       ✗ {p}")

    details.append({
        "id": t["id"],
        "instruction": t["instruction"],
        "passed": ok,
        "problems": problems,
        "answer": answer,
        "trace": res["trace"],
        "interrupts": res["interrupts"],
        "checks": check_results,
        "prompt_tokens": res["prompt_tokens"],
        "completion_tokens": res["completion_tokens"],
        "total_tokens": res["total_tokens"],
        "calls": res["calls"],
        "usage": res["usage"],
        "llm_seconds": res["llm_seconds"],
        "wall_seconds": res["wall_seconds"],
    })

n = len(tasks)
summary = {
    "n_tasks": n,
    "pass_rate": round(passed / n, 3),
    "hitl_tasks": sum(1 for t in tasks if t.get("expect_interrupts") is not None and t["expect_interrupts"] > 0),
    "sql_tasks": sum(1 for t in tasks if t.get("expect_tool") == "query_database"),
    "total_interrupts": totals["interrupts"],
    "total_prompt_tokens": totals["prompt_tokens"],
    "total_completion_tokens": totals["completion_tokens"],
    "total_tokens": totals["total_tokens"],
    "avg_tokens": round(totals["total_tokens"] / n, 1),
    "total_calls": totals["calls"],
    "llm_seconds": round(totals["llm_seconds"], 2),
    "wall_seconds": round(totals["wall_seconds"], 2),
}

print("\n===== v0.2 自动化评测汇总 =====")
for k, v in summary.items():
    print(f"  {k:<22} {v}")

out = Path("eval/results_v02.json")
out.write_text(
    json.dumps({"summary": summary, "details": details}, ensure_ascii=False, indent=2),
    encoding="utf-8",
)
print(f"\n明细已保存：{out}")
