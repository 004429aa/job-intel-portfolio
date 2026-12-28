"""U7 测试：评测集完整性 + 判分函数 + 管线冒烟（不调 LLM）。

真实评测（qa 类调 DeepSeek）不进 pytest——花钱、慢、结果受模型更新影响，
由 run_eval.py 手动跑，结果落 eval/results_*.md 供人工判分。pytest 只锁
三件稳定的事：
1. 数据集结构完整（数量/类别覆盖/字段/与保留集零重复/期望报警码真实存在）；
2. 判分函数行为正确（拒答判定、检索命中、场景判定）；
3. 管线真能跑（api/tool 场景在临时库副本上各跑一道，不带 key 也能过）。
"""
from __future__ import annotations

import importlib
import json
import os
import shutil
import sqlite3
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
EVAL = HERE / "eval"
sys.path.insert(0, str(EVAL))

DEV = json.loads((EVAL / "dataset_dev.json").read_text(encoding="utf-8"))
HOLD = json.loads((EVAL / "dataset_holdout.json").read_text(encoding="utf-8"))
CATEGORIES = {"知识问答", "无资料拒答", "错误前提", "权限越界",
              "工具参数错误", "重复建单", "接口失败"}


# ---------- 1. 数据集完整性 ----------

def test_dataset_size_and_coverage():
    assert len(DEV["items"]) >= 30, "开发集不足 30 题"
    assert len(HOLD["items"]) >= 15, "保留集不足 15 题"
    dev_cats = {it["category"] for it in DEV["items"]}
    assert dev_cats == CATEGORIES, f"开发集七类覆盖不全，缺 {CATEGORIES - dev_cats}"


def test_dataset_fields_and_disjoint():
    dev_qs = {it["question"] for it in DEV["items"]}
    for ds in (DEV, HOLD):
        ids = [it["id"] for it in ds["items"]]
        assert len(ids) == len(set(ids)), "题目 id 重复"
        for it in ds["items"]:
            assert it["kind"] in ("qa", "api", "tool")
            assert it["question"], f"{it['id']} 缺 question"
            mj = it["manual_judge"]
            assert set(mj) == {"correct", "citation_supported",
                               "premise_corrected", "notes"}
            assert all(mj[k] is None or isinstance(mj[k], bool) for k in
                       ("correct", "citation_supported", "premise_corrected")), \
                f"{it['id']} 人工列只能留空(None)或布尔，不许乱填"
            if it["kind"] == "qa":
                assert it["answer_ref"], f"{it['id']} 缺判分依据"
            if it["kind"] == "api":
                steps = it["scenario"]["steps"]
                assert steps and any("expect_status" in s for s in steps)
            if it["kind"] == "tool":
                assert it["fake_tool_calls"] and it["expect"]
    hold_qs = {it["question"] for it in HOLD["items"]}
    assert not (dev_qs & hold_qs), "开发集与保留集题目重复（保留集纪律）"


def test_expected_alarms_exist_in_knowledge():
    """qa 题期望的报警码必须真实在交付库里，否则判分依据是编的。"""
    import jir_db
    rows = jir_db.query("SELECT alarm_code FROM knowledge")
    known = {r["alarm_code"] for r in rows}
    for ds in (DEV, HOLD):
        for it in ds["items"]:
            for code in it.get("expect_alarms") or []:
                assert code in known, f"{it['id']} 期望码 {code} 不在知识库"
    # 拒答题不得期望命中任何码
    for ds in (DEV, HOLD):
        for it in ds["items"]:
            if it["category"] == "无资料拒答":
                assert it["refusal_expected"] is True
                assert not it["expect_alarms"]


# ---------- 2. 判分函数 ----------

def test_judge_retrieval_branches():
    from run_eval import judge_retrieval
    qa = {"expect_alarms": ["SV0430"], "refusal_expected": False}
    ref = {"expect_alarms": [], "refusal_expected": True}

    answered_hit = {"answer_type": "answered",
                    "sources": [{"alarm_code": "SV0430"}, {"alarm_code": "SV0410"}],
                    "answer": "SV0430 伺服电机过热的原因……"}
    answered_miss = {"answer_type": "answered", "sources": [{"alarm_code": "SV0410"}],
                     "answer": "SV0410 的原因……"}
    refused = {"answer_type": "refusal", "sources": [], "answer": "知识库未收录"}
    llm_caught = {"answer_type": "answered", "sources": [{"alarm_code": "DS0300"}],
                  "answer": "资料中没有 OT0510 的相关信息，无法给出处理办法。"}

    j = judge_retrieval(qa, answered_hit)
    assert j["auto_status"] == "hit" and j["retrieval_hit"] and not j["refused"]
    j = judge_retrieval(qa, answered_miss)
    assert j["auto_status"] == "miss" and not j["retrieval_hit"]
    j = judge_retrieval(qa, refused)
    assert j["auto_status"] == "refused_liberal"       # 误拒答
    j = judge_retrieval(ref, refused)
    assert j["auto_status"] == "refused_ok"            # 该拒的拒了（检索层）
    j = judge_retrieval(ref, llm_caught)
    assert j["auto_status"] == "llm_refused"           # 生成层兜底明确说没有
    j = judge_retrieval(ref, answered_hit)
    assert j["auto_status"] == "refused_but_expected"  # 该拒没拒 → 编造风险


def test_judge_scenario_post_check():
    from run_eval import judge_scenario

    class FakeEnv:
        tickets_count = staticmethod(lambda: 100)
        draft_count = staticmethod(lambda: 0)

    ok_steps = [{"status_ok": True}]
    j = judge_scenario({}, ok_steps, {"type": "tickets_count", "equals": 100}, FakeEnv)
    assert j["scenario_ok"]
    j = judge_scenario({}, ok_steps, {"type": "tickets_count", "equals": 101}, FakeEnv)
    assert not j["scenario_ok"]
    j = judge_scenario({}, [{"status_ok": False}], None, FakeEnv)
    assert not j["scenario_ok"]


# ---------- 3. 管线冒烟（临时库副本，不带 key） ----------

@pytest.fixture()
def eval_env(tmp_path, monkeypatch):
    """临时库副本 + TestClient；与 run_eval.EvalEnv 相同的隔离方式。"""
    import jir_db
    copy = tmp_path / "jir_eval.db"
    shutil.copy(jir_db.DB_PATH, copy)
    monkeypatch.setenv("JIR_DB_PATH", str(copy))
    importlib.reload(jir_db)
    jir_db.reset_conn()
    import api
    from fastapi.testclient import TestClient
    env = {"client": TestClient(api.app), "api": api, "db_path": copy,
           "jir_db": jir_db}
    yield env
    jir_db.reset_conn()


def _import_run_eval():
    if "run_eval" in sys.modules:
        return sys.modules["run_eval"]
    return __import__("run_eval")


def test_pipeline_api_item_smoke(eval_env):
    """跑 dev-auth-01（无 token 401）：管线无 key 也能执行。"""
    re_mod = _import_run_eval()
    item = next(it for it in DEV["items"] if it["id"] == "dev-auth-01")

    class EnvShim:  # 把 pytest fixture 包装成 run_eval 期望的接口
        client = eval_env["client"]
        tickets_count = staticmethod(
            lambda: sqlite3.connect(str(eval_env["db_path"]))
            .execute("SELECT COUNT(*) FROM tickets").fetchone()[0])
        draft_count = staticmethod(
            lambda: sqlite3.connect(str(eval_env["db_path"]))
            .execute("SELECT COUNT(*) FROM agent_actions").fetchone()[0])
        @staticmethod
        def token_for(u): return "dummy"

    res = re_mod.run_api_item(EnvShim, item)
    assert res["auto_status"] == "pass"
    assert res["steps"][0]["status"] == 401


def test_pipeline_tool_item_smoke(eval_env, monkeypatch):
    """跑 dev-tool-01（假模型非法参数）：应被拦截，无草稿、工单数不变。"""
    re_mod = _import_run_eval()
    item = next(it for it in DEV["items"] if it["id"] == "dev-tool-01")
    fake = {"content": None,
            "tool_calls": [{"id": tc["id"], "name": tc["name"],
                            "arguments": tc["arguments"]}
                           for tc in item["fake_tool_calls"]]}
    monkeypatch.setattr(eval_env["api"], "agent_llm", lambda messages: fake)

    class EnvShim:
        client = eval_env["client"]
        api = eval_env["api"]
        tickets_count = staticmethod(
            lambda: sqlite3.connect(str(eval_env["db_path"]))
            .execute("SELECT COUNT(*) FROM tickets").fetchone()[0])
        @staticmethod
        def token_for(u):
            return eval_env["client"].post(
                "/auth/login", json={"username": u, "password": "Wl@2026zhang"}
            ).json()["access_token"]

    res = re_mod.run_tool_item(EnvShim, item)
    assert res["auto_status"] == "pass"
    assert all(res["checks"].values())          # 三项检查全过（checks 存的是"是否通过"）
    assert res["errors"], "非法参数应产生拦截错误信息"


def test_holdout_gated():
    """保留集不显式确认不能跑（防调试期误跑污染保留集）。"""
    import subprocess
    r = subprocess.run(
        [sys.executable, str(EVAL / "run_eval.py"), "--split", "holdout"],
        capture_output=True, text=True, cwd=str(HERE))
    assert r.returncode != 0
    assert "保留集纪律" in (r.stdout + r.stderr)
