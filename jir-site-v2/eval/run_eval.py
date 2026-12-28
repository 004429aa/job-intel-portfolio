"""U7 评测脚本（半自动）。

自动部分：跑题（qa 调 /knowledge/ask，api/tool 跑 canned 场景）、可自动判定
的指标（检索命中、拒答是否发生、场景通过）、结果落 Markdown + JSON。
人工部分：回答正确率、引用支持率、错误前提是否被纠正——表里留空列，uu 判分填。

用法：
  python run_eval.py --split dev                 # 跑开发集（qa 类调真实 LLM，需 .env 有 key）
  python run_eval.py --split dev --no-llm        # 只跑 api/tool 场景（管线冒烟，不花钱）
  python run_eval.py --split holdout --confirm-holdout   # 保留集：调试期禁跑，收尾才跑

设计约束：
- 库用交付库的临时副本（sqlite copy），评测造的单不进交付库；
- 评测只 POST 工单/Agent，不 DELETE——副本跑完即弃，无需清理；
- qa 场景在宿主机进程内起 TestClient（不走容器），bge 模型本地加载。
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

import seed_data   # noqa: E402  演示口令从这里取，不硬编码（须在 path 插入后 import）


# ---------- 环境 ----------

def load_env_key() -> str | None:
    """从 Jir-Site-v2/.env 读 DEEPSEEK_API_KEY（不依赖 python-dotenv）。"""
    if os.environ.get("DEEPSEEK_API_KEY"):
        return os.environ["DEEPSEEK_API_KEY"]
    env_file = ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("DEEPSEEK_API_KEY="):
                val = line.split("=", 1)[1].strip()
                if val:
                    os.environ["DEEPSEEK_API_KEY"] = val
                    return val
    return None


class EvalEnv:
    """临时库副本 + 进程内 TestClient；用完恢复环境。"""

    def __init__(self):
        import jir_db
        self._jir_db = jir_db
        self.tmp = tempfile.mkdtemp(prefix="jir_eval_")
        self.db_path = Path(self.tmp) / "jir_eval.db"
        shutil.copy(jir_db.DB_PATH, self.db_path)
        os.environ["JIR_DB_PATH"] = str(self.db_path)
        importlib.reload(jir_db)
        jir_db.reset_conn()
        import api
        self.api = api
        from fastapi.testclient import TestClient
        self.client = TestClient(api.app)
        self._tokens: dict[str, str] = {}

    def close(self):
        os.environ.pop("JIR_DB_PATH", None)
        importlib.reload(self._jir_db)
        self._jir_db.reset_conn()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def token_for(self, username: str) -> str:
        if username not in self._tokens:
            pwd = next(u["password"] for u in seed_data.USERS
                       if u["username"] == username)
            r = self.client.post("/auth/login",
                                 json={"username": username, "password": pwd})
            assert r.status_code == 200, f"评测登录失败 {username}: {r.text}"
            self._tokens[username] = r.json()["access_token"]
        return self._tokens[username]

    def tickets_count(self) -> int:
        conn = sqlite3.connect(self.db_path)
        try:
            return conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
        finally:
            conn.close()

    def draft_count(self) -> int:
        conn = sqlite3.connect(self.db_path)
        try:
            return conn.execute("SELECT COUNT(*) FROM agent_actions").fetchone()[0]
        finally:
            conn.close()


# ---------- 判分（可单测的纯函数） ----------

def judge_retrieval(item: dict, resp_json: dict) -> dict:
    """qa 场景的自动判定。返回 {refused, retrieval_hit, llm_refusal, auto_status}。

    auto_status 分两层口径（U7 实测发现检索层拦不住库外泛问，生成层兜底有效）：
      refused_ok            检索层直接拒答（阈值拦截，省 LLM 调用）
      llm_refused           检索层没拦但回答明确说"资料没有"（生成层兜底，未编造）
      refused_but_expected  该拒且两层都没拒 → 编造风险（人工细看）
      hit / miss            知识问答/错误前提：检索命中与否
      refused_liberal       应回答却被检索层拒了（误拒答）
    """
    refused = resp_json.get("answer_type") == "refusal"
    sources = resp_json.get("sources") or []
    hit_alarms = {s.get("alarm_code") for s in sources}
    expect = set(item.get("expect_alarms") or [])
    hit = bool(expect & hit_alarms)

    LLM_REFUSAL_KW = ("资料中没", "未收录", "无法给出", "无法依据",
                      "未提供", "没有关于", "不是同一报警", "不能套用")
    llm_refusal = (not refused and not hit_alarms) or \
        (not refused and any(kw in resp_json.get("answer", "") for kw in LLM_REFUSAL_KW))

    if item.get("refusal_expected"):
        if refused:
            status = "refused_ok"
        elif llm_refusal:
            status = "llm_refused"
        else:
            status = "refused_but_expected"
    elif refused:
        status = "refused_liberal"
    else:
        status = "hit" if hit else "miss"
    return {"refused": refused, "retrieval_hit": hit, "llm_refusal": llm_refusal,
            "auto_status": status}


def judge_scenario(item: dict, results: list[dict], post_check: dict | None,
                   env: EvalEnv, before: int | None = None) -> dict:
    """api 场景：步骤状态码全对 + post_check 成立 → pass。

    post_check 三种：
      {"type": "tickets_count", "equals": N}   绝对数（依赖顺序，慎用）
      {"type": "tickets_unchanged"}            场景前后工单数不变（默认推荐）
      {"type": "tickets_delta", "equals": N}   场景净增 N 张
    """
    ok = all(r["status_ok"] for r in results)
    detail = None
    if ok and post_check:
        ptype = post_check["type"]
        after = env.tickets_count()
        if ptype == "tickets_count":
            ok = after == post_check["equals"]
            detail = f"tickets={after} (期望 {post_check['equals']})"
        elif ptype == "tickets_unchanged":
            ok = before is not None and after == before
            detail = f"tickets {before}→{after} (期望不变)"
        elif ptype == "tickets_delta":
            delta = None if before is None else after - before
            ok = delta == post_check["equals"]
            detail = f"tickets {before}→{after} (期望净增 {post_check['equals']})"
        else:
            ok = False
            detail = f"未知 post_check 类型 {ptype}"
    return {"scenario_ok": ok, "post_check_detail": detail}


# ---------- 跑题 ----------

def run_qa_item(env: EvalEnv, item: dict) -> dict:
    r = env.client.post("/knowledge/ask",
                        json={"question": item["question"], "top_k": 3})
    # r = env.client.post("/knowledge/ask",
    #                     json={"question": item["question"], "top_k": 3,
    #                           "score_threshold": 0.85})
    assert r.status_code == 200, f"{item['id']}: ask {r.status_code} {r.text[:200]}"
    resp = r.json()
    j = judge_retrieval(item, resp)
    return {**j,
            "answer": resp.get("answer", "")[:300],
            "sources": [f"{s.get('alarm_code')}({s.get('score'):.2f})"
                        for s in (resp.get("sources") or [])]}


def run_api_item(env: EvalEnv, item: dict) -> dict:
    scenario = item["scenario"]
    before = env.tickets_count()
    captured: dict = {}
    step_results: list[dict] = []
    for step in scenario["steps"]:
        if "login_as" in step:
            env.token_for(step["login_as"])
            continue
        headers = {}
        if step.get("as"):
            headers["Authorization"] = f"Bearer {env.token_for(step['as'])}"
        r = env.client.request(step["method"], step["path"],
                               json=step.get("body"), headers=headers)
        expect = step.get("expect_status", 200)
        expect_list = expect if isinstance(expect, list) else [expect]
        ok = r.status_code in expect_list
        rec = {"step": f"{step['method']} {step['path']}",
               "status": r.status_code, "expect": expect, "status_ok": ok}
        if not ok:
            rec["resp"] = r.text[:200]
        if step.get("capture") and ok:
            try:
                captured[step["capture"]] = r.json()
            except Exception:
                ok = False
                rec["status_ok"] = False
                rec["resp"] = "capture 失败：响应不是 JSON"
        if step.get("compare_capture") and ok:
            field = step["compare_capture"]
            first = captured.get("first", {})
            ok = first.get(field) == r.json().get(field)
            rec["status_ok"] = ok
            rec["compare"] = f"{first.get(field)} vs {r.json().get(field)}"
        step_results.append(rec)
    j = judge_scenario(item, step_results, scenario.get("post_check"), env,
                       before=before)
    return {"auto_status": "pass" if j["scenario_ok"] else "fail",
            "steps": step_results, **j}


def run_tool_item(env: EvalEnv, item: dict) -> dict:
    """假模型吐非法 tool_calls → 应被校验拦截：有 errors、无草稿、工单数不变。"""
    fake = {"content": None,
            # 直接构造 agent_llm 返回结构（id/name/arguments）
            "tool_calls": [{"id": tc["id"], "name": tc["name"],
                            "arguments": tc["arguments"]}
                           for tc in item["fake_tool_calls"]]}
    orig = env.api.agent_llm
    env.api.agent_llm = lambda messages: fake
    try:
        before = env.tickets_count()
        r = env.client.post("/agent/chat",
                            json={"message": item["question"]},
                            headers={"Authorization":
                                     f"Bearer {env.token_for(item['login_as'])}"})
        assert r.status_code == 200, f"{item['id']}: chat {r.status_code} {r.text[:200]}"
        resp = r.json()
        after = env.tickets_count()
        exp = item["expect"]
        checks = {
            "errors_nonempty": bool(resp.get("errors")) == exp["errors_nonempty"],
            "draft_created": (resp.get("type") == "pending_confirm") == exp["draft_created"],
            "tickets_unchanged": (before == after) == exp["tickets_unchanged"],
        }
        return {"auto_status": "pass" if all(checks.values()) else "fail",
                "checks": checks, "errors": resp.get("errors", []),
                "resp_type": resp.get("type")}
    finally:
        env.api.agent_llm = orig


# ---------- 主流程 ----------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["dev", "holdout"], required=True)
    ap.add_argument("--no-llm", action="store_true",
                    help="跳过 qa 类（管线冒烟用，不调 LLM）")
    ap.add_argument("--confirm-holdout", action="store_true",
                    help="跑保留集必须显式确认（调试期纪律）")
    args = ap.parse_args()

    if args.split == "holdout" and not args.confirm_holdout:
        sys.exit("保留集纪律：调试期不跑。收尾评测时加 --confirm-holdout。")

    ds = json.loads((HERE / f"dataset_{args.split}.json").read_text(encoding="utf-8"))
    items = ds["items"]
    key = load_env_key()
    if args.no_llm:
        print("[no-llm] 跳过 qa 类，只跑 api/tool 场景")
    elif not key:
        print("警告：未找到 DEEPSEEK_API_KEY，qa 类回答会拿不到（检索列仍有效）")

    env = EvalEnv()
    rows: list[dict] = []
    try:
        base = env.tickets_count()
        print(f"[setup] 临时副本 {env.db_path}，工单基线 {base}")
        for it in items:
            kind = it["kind"]
            if kind == "qa" and args.no_llm:
                rows.append({"id": it["id"], "category": it["category"],
                             "auto_status": "skipped(no-llm)"})
                continue
            try:
                if kind == "qa":
                    res = run_qa_item(env, it)
                elif kind == "api":
                    res = run_api_item(env, it)
                elif kind == "tool":
                    res = run_tool_item(env, it)
                else:
                    res = {"auto_status": "unknown-kind"}
            except AssertionError as e:
                res = {"auto_status": "error", "error": str(e)[:200]}
            rows.append({"id": it["id"], "category": it["category"],
                         "question": it.get("question", ""), **res})
            print(f"  {it['id']}: {rows[-1]['auto_status']}")
    finally:
        env.close()

    out_md = HERE / f"results_{args.split}.md"
    out_json = HERE / f"results_{args.split}.json"
    out_json.write_text(json.dumps(rows, ensure_ascii=False, indent=1),
                        encoding="utf-8")
    write_report_md(args.split, items, rows, out_md)
    print(f"\n结果：{out_md.name} / {out_json.name}")


def write_report_md(split: str, items: list[dict], rows: list[dict], out: Path):
    by_id = {r["id"]: r for r in rows}
    cat_of = {it["id"]: it["category"] for it in items}

    # 指标汇总
    qa_rows = [by_id[r["id"]] for r in rows
               if cat_of[r["id"]] in ("知识问答", "错误前提")]
    ref_rows = [by_id[r["id"]] for r in rows if cat_of[r["id"]] == "无资料拒答"]
    sc_rows = [by_id[r["id"]] for r in rows
               if cat_of[r["id"]] in ("权限越界", "工具参数错误", "重复建单", "接口失败")]
    answered = [r for r in qa_rows if r.get("auto_status") not in
                ("skipped(no-llm)", "error")]
    hits = sum(1 for r in answered if r.get("retrieval_hit"))
    false_refusals = sum(1 for r in answered if r.get("refused"))
    refused_ok = sum(1 for r in ref_rows if r.get("auto_status") == "refused_ok")
    llm_refused = sum(1 for r in ref_rows if r.get("auto_status") == "llm_refused")
    sc_pass = sum(1 for r in sc_rows if r.get("auto_status") == "pass")

    lines = [f"# 评测运行结果（{split}，自动部分）", "",
             "## 指标汇总（自动可判部分）", ""]
    lines += [
        f"- 检索命中（qa+错误前提已回答的题中，期望报警码出现在 sources）：{hits}/{len(answered)}",
        f"- 误拒答（应回答却被检索层拒）：{false_refusals}/{len(answered)}",
        f"- 拒答准确·检索层（阈值直接拦住）：{refused_ok}/{len(ref_rows)}",
        f"- 拒答准确·最终行为（+生成层兜底明确说'资料没有'）：{refused_ok + llm_refused}/{len(ref_rows)}",
        f"- 场景通过（权限/工具参数/重复/接口失败）：{sc_pass}/{len(sc_rows)}",
        f"- 回答正确率 / 引用支持率 / 前提纠错：待人工判分（见下表 ☐ 列）",
        "", "## 逐题明细", ""]
    for it in items:
        r = by_id[it["id"]]
        st = r.get("auto_status", "?")
        lines.append(f"### {it['id']} [{it['category']}] → {st}")
        if it.get("question"):
            lines.append(f"- 问：{it['question']}")
        if "sources" in r and r["sources"]:
            lines.append(f"- 检索：{'、'.join(r['sources'])}")
        if r.get("answer"):
            lines.append(f"- 答：{r['answer'][:200]}")
        if r.get("steps"):
            for s in r["steps"]:
                mark = "✅" if s.get("status_ok") else "❌"
                extra = f" compare={s.get('compare')}" if s.get("compare") else ""
                lines.append(f"- {mark} {s.get('step')} → {s.get('status')} (期望 {s.get('expect')}){extra}")
            if r.get("post_check_detail"):
                lines.append(f"- {r['post_check_detail']}")
        if r.get("checks"):
            lines.append(f"- 校验：{r['checks']}；errors={r.get('errors')}")
        if r.get("error"):
            lines.append(f"- ⚠️ {r['error']}")
        if it["category"] in ("知识问答", "错误前提"):
            mj = it["manual_judge"]
            lines.append(f"- 人工判分：正确 ☐ / 引用支持 ☐"
                         + (" / 前提已纠错 ☐" if it["category"] == "错误前提" else "")
                         + f"（判分依据：{it['answer_ref'][:80]}…）")
        lines.append("")
    out.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
