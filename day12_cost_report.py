"""W9 Day 2 · 智流 v0.2 成本与延迟报表（离线读 eval/results_v02.json，不调模型、零花费）

单价是假设值：按你 DeepSeek 控制台账单改下面两个常量即可，报表会自动重算。
"""

import json
from pathlib import Path

PRICE_IN = 2.0    # 元 / 百万 prompt tokens（假设值）
PRICE_OUT = 8.0   # 元 / 百万 completion tokens（假设值）
RUNS_PER_MONTH = 1000   # 外推用：假设每月跑多少次任务（8 条/次）

data = json.loads(Path("eval/results_v02.json").read_text(encoding="utf-8"))
tasks = {t["id"]: t for t in json.loads(Path("eval/tasks_v2.json").read_text(encoding="utf-8"))}


def category(t):
    if not t:
        return "other"
    if t["id"] == "V2-08":
        return "guard"      # 安全护栏（诱导 SQL 改库，应拒答）
    if t.get("expect_interrupts"):
        return "hitl"       # 写操作人工确认
    if t.get("expect_tool") == "query_database":
        return "nl2sql"     # 自然语言 → SQL 数据分析
    return "read"           # 只读查询 / 统计


def cost_of(prompt_tokens: int, completion_tokens: int) -> float:
    return prompt_tokens / 1_000_000 * PRICE_IN + completion_tokens / 1_000_000 * PRICE_OUT


rows = []
for d in data["details"]:
    calls = d["calls"] or 1
    cost = cost_of(d["prompt_tokens"], d["completion_tokens"])
    rows.append({
        "id": d["id"],
        "category": category(tasks.get(d["id"])),
        "passed": d["passed"],
        "calls": d["calls"],
        "prompt_tokens": d["prompt_tokens"],
        "completion_tokens": d["completion_tokens"],
        "total_tokens": d["total_tokens"],
        "tokens_per_call": round(d["total_tokens"] / calls, 1),
        "llm_seconds": d["llm_seconds"],
        "wall_seconds": d["wall_seconds"],
        "cost_cny": round(cost, 5),
    })

print(f"单价假设：prompt {PRICE_IN} 元/百万 tokens，completion {PRICE_OUT} 元/百万 tokens\n")
print("===== 每条任务（v0.2 自动化评测，8 条 = 1 次完整运行）=====")
print(f"{'id':<7}{'类别':<8}{'通过':<5}{'调用':>4}{'prompt':>8}{'compl':>7}{'total':>8}{'tok/次':>8}{'LLM秒':>7}{'耗时s':>7}{'成本¥':>9}")
for r in rows:
    print(
        f"{r['id']:<7}{r['category']:<8}{'Y' if r['passed'] else 'N':<5}{r['calls']:>4}"
        f"{r['prompt_tokens']:>8}{r['completion_tokens']:>7}{r['total_tokens']:>8}"
        f"{r['tokens_per_call']:>8}{r['llm_seconds']:>7}{r['wall_seconds']:>7}{r['cost_cny']:>9.5f}"
    )

# ===== 按类别汇总 =====
cats = {}
for r in rows:
    c = cats.setdefault(r["category"], {
        "n": 0, "calls": 0, "prompt": 0, "completion": 0, "total": 0,
        "llm_s": 0.0, "wall_s": 0.0, "cost": 0.0,
    })
    c["n"] += 1
    c["calls"] += r["calls"]
    c["prompt"] += r["prompt_tokens"]
    c["completion"] += r["completion_tokens"]
    c["total"] += r["total_tokens"]
    c["llm_s"] += r["llm_seconds"]
    c["wall_s"] += r["wall_seconds"]
    c["cost"] += r["cost_cny"]

print("\n===== 按任务类别汇总 =====")
print(f"{'类别':<8}{'题数':>4}{'调用':>4}{'total':>8}{'平均tok/题':>11}{'LLM秒':>8}{'成本¥':>9}{'占比':>7}")
grand_cost = sum(r["cost_cny"] for r in rows)
for name, c in sorted(cats.items(), key=lambda kv: -kv[1]["cost"]):
    share = c["cost"] / grand_cost if grand_cost else 0
    print(
        f"{name:<8}{c['n']:>4}{c['calls']:>4}{c['total']:>8}{c['total'] / c['n']:>11.1f}"
        f"{c['llm_s']:>8.2f}{c['cost']:>9.5f}{share:>7.1%}"
    )

# ===== 总计 + 外推 =====
total_prompt = sum(r["prompt_tokens"] for r in rows)
total_completion = sum(r["completion_tokens"] for r in rows)
total_tokens = sum(r["total_tokens"] for r in rows)
total_calls = sum(r["calls"] for r in rows)
total_llm_s = round(sum(r["llm_seconds"] for r in rows), 2)
total_wall_s = round(sum(r["wall_seconds"] for r in rows), 2)
per_run_cost = round(grand_cost, 4)
per_task_cost = round(grand_cost / len(rows), 5)

print("\n===== 总计 =====")
print(f"  任务数            {len(rows)}")
print(f"  模型调用次数      {total_calls}（平均 {total_calls / len(rows):.1f} 次/题）")
print(f"  prompt tokens     {total_prompt}")
print(f"  completion tokens {total_completion}")
print(f"  total tokens      {total_tokens}（平均 {total_tokens / len(rows):.1f} tokens/题）")
print(f"  LLM 耗时          {total_llm_s}s（墙钟 {total_wall_s}s，非模型开销 {round(total_wall_s - total_llm_s, 2)}s）")
print(f"  一次完整运行成本  ¥{per_run_cost}")
print(f"  单条任务成本      ¥{per_task_cost}")
print(f"  外推 {RUNS_PER_MONTH} 次/月 ≈ ¥{round(per_run_cost * RUNS_PER_MONTH, 2)}")

token_share_out = total_completion / total_tokens if total_tokens else 0
cost_out = (total_completion / 1_000_000 * PRICE_OUT) / grand_cost if grand_cost else 0
print("\n===== 成本结构 =====")
print(f"  completion 占 token 的 {token_share_out:.1%}，但占成本的 {cost_out:.1%}（输出单价是输入的 {PRICE_OUT / PRICE_IN:.0f} 倍）")
print(f"  每条任务平均 {total_calls / len(rows):.1f} 次模型调用：只读题 2 次；走 query_database 的题 3 次（多 1 次写 SQL）")

report = {
    "assumptions": {"price_in_per_m": PRICE_IN, "price_out_per_m": PRICE_OUT, "runs_per_month": RUNS_PER_MONTH},
    "totals": {
        "n_tasks": len(rows),
        "calls": total_calls,
        "prompt_tokens": total_prompt,
        "completion_tokens": total_completion,
        "total_tokens": total_tokens,
        "llm_seconds": total_llm_s,
        "wall_seconds": total_wall_s,
        "cost_cny": per_run_cost,
        "cost_per_task_cny": per_task_cost,
        "monthly_cost_at_runs": round(per_run_cost * RUNS_PER_MONTH, 2),
    },
    "categories": {k: {**v, "cost": round(v["cost"], 5)} for k, v in cats.items()},
    "tasks": rows,
}
Path("eval/cost_report_v02.json").write_text(
    json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
)
print("\n报表已保存：eval/cost_report_v02.json")
