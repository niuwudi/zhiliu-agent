import json
import os
import subprocess
import sys
from pathlib import Path

import psycopg
from dotenv import load_dotenv

from agent_core import run_agent

load_dotenv()
DB = os.getenv("ZHILIU_DB_URL")

tasks = json.loads(Path("eval/tasks.json").read_text(encoding="utf-8"))
print(f"任务型评测：{len(tasks)} 条任务（每条开始前重置数据库）\n")

passed = 0
total_tokens = 0
total_steps = 0
details = []

for t in tasks:
    # 1) 每条任务前把数据库重置回同一初始状态（互相独立）
    subprocess.run([sys.executable, "db_setup.py"], check=True, stdout=subprocess.DEVNULL)

    # 2) 让 Agent 自己去做（不打印过程）
    res = run_agent(t["instruction"])
    answer = res["answer"]
    total_tokens += res["tokens"]
    total_steps += res["tool_steps"]

    # 3) 查数据库最终状态：真改了没有 / 有没有乱改
    check_results = []
    with psycopg.connect(DB) as conn:
        for chk in t.get("checks", []):
            row = conn.execute(chk["sql"]).fetchone()
            actual = row[0] if row else None
            check_results.append({
                "sql": chk["sql"],
                "expect": chk["expect"],
                "actual": actual,
                "ok": actual == chk["expect"],
            })

    # 4) 回答里有没有必须出现的信息（只对只读类任务）
    keywords = t.get("answer_must_include", [])
    kw_ok = all(k.lower() in (answer or "").lower() for k in keywords)

    ok = all(c["ok"] for c in check_results) and kw_ok
    passed += ok

    preview = (answer or "")[:70].replace("\n", " ")
    print(f"[{'PASS' if ok else 'FAIL'}] {t['id']}: {t['instruction']}")
    print(f"       回答: {preview}...")
    print(f"       工具 {res['tool_steps']} 次，{res['tokens']} tokens")
    if not ok:
        for c in check_results:
            if not c["ok"]:
                print(f"       x 期望 {c['expect']!r}，实际 {c['actual']!r}  ({c['sql']})")
        if not kw_ok:
            print(f"       x 回答缺少关键词: {keywords}")

    details.append({
        "id": t["id"],
        "instruction": t["instruction"],
        "answer": answer,
        "passed": ok,
        "tool_steps": res["tool_steps"],
        "tokens": res["tokens"],
        "checks": check_results,
    })

n = len(tasks)
summary = {
    "n_tasks": n,
    "pass_rate": round(passed / n, 3),
    "avg_tool_steps": round(total_steps / n, 2),
    "total_tokens": total_tokens,
    "avg_tokens": round(total_tokens / n, 1),
}
print("\n===== 任务型评测汇总 =====")
for k, v in summary.items():
    print(f"  {k:<15} {v}")

Path("eval/results_tasks.json").write_text(
    json.dumps({"summary": summary, "details": details}, ensure_ascii=False, indent=2),
    encoding="utf-8",
)
print("\n明细已保存：eval/results_tasks.json")
