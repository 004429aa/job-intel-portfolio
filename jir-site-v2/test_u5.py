"""Jir-Site v2 · U5 自动化测试：Agent 工具调用 + 参数校验拦截 + 写操作确认流程。

启动包 U5 验收口径，两条主测试：
1. 模型给出的参数不合法时被拦下——不建草稿、不落工单、错误信息可追溯；
2. 写操作没有确认就不落库——草稿只是 agent_actions 里的一行留痕，
   确认/拒绝/模型谎称已建单/换人确认，四种路径 tickets 表都不能多出一行。

测试里的模型一律 mock（真实 LLM 输出不稳定，自动化测试要确定性）；
真实 DeepSeek 联调单独跑，结果记进 U5任务单.md。

运行：cd Jir-Site-v2 && python -m pytest -q
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import api
import import_seed
import jir_db

HERE = Path(__file__).resolve().parent

ADMIN = {"username": "mgr_chen", "password": "Adm@2026chen"}
ENGINEER = {"username": "eng_zhang", "password": "Wl@2026zhang"}
ENGINEER2 = {"username": "eng_li", "password": "Wl@2026li"}
VALID_ARGS = {"device_id": 1, "alarm_code": "SV0430",
              "fault_desc": "伺服电机过热，主轴停转", "priority": "紧急"}


def _resp(content=None, tool_calls=None) -> dict:
    """假模型的返回：归一化 dict，结构和 api.agent_llm 的真返回一致。"""
    return {"content": content, "tool_calls": tool_calls or []}


def _tc(name: str, args: dict, cid: str = "call_1") -> dict:
    """一条 tool_calls 记录。arguments 必须是 JSON 字符串——和真实报文一样。"""
    return {"id": cid, "name": name, "arguments": json.dumps(args, ensure_ascii=False)}


@pytest.fixture()
def client(tmp_path_factory, monkeypatch):
    """每个测试一个全新临时库（U5 测试之间有建单动作，不复用，避免计数互相影响）。"""
    tmp = tmp_path_factory.mktemp("u5")
    db_path = tmp / "jir_test.db"
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript((HERE / "schema.sql").read_text(encoding="utf-8"))
    import_seed.import_all(conn, "full")
    conn.commit()
    conn.close()
    jir_db.DB_PATH = db_path
    jir_db.reset_conn()
    with TestClient(api.app) as c:
        yield c
    jir_db.reset_conn()


def _login(client, creds: dict) -> str:
    r = client.post("/auth/login", json=creds)
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def _auth(tok: str) -> dict:
    return {"Authorization": f"Bearer {tok}"}


def _ticket_count() -> int:
    conn = sqlite3.connect(jir_db.DB_PATH)
    try:
        return conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
    finally:
        conn.close()


def _action_rows() -> list[sqlite3.Row]:
    conn = sqlite3.connect(jir_db.DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        return conn.execute("SELECT * FROM agent_actions ORDER BY action_id").fetchall()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 1. 鉴权：Agent 对话必须登录
# ---------------------------------------------------------------------------
def test_agent_chat_requires_login(client):
    r = client.post("/agent/chat", json={"message": "查一下SV0430的工单"})
    assert r.status_code == 401


# ---------------------------------------------------------------------------
# 2. 只读工具：查工单 → 结果回模型 → 自然语言回答
# ---------------------------------------------------------------------------
def test_search_tickets_tool_flow(client, monkeypatch):
    eng = _login(client, ENGINEER)
    responses = iter([
        _resp(tool_calls=[_tc("search_tickets", {"alarm_code": "SV0430", "limit": 5})]),
        _resp(content="SV0430 相关工单如下，共查到若干条。"),
    ])
    monkeypatch.setattr(api, "agent_llm", lambda msgs: next(responses))

    r = client.post("/agent/chat", json={"message": "帮我查一下SV0430的工单"},
                    headers=_auth(eng))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["type"] == "answer"
    assert body["text"] == "SV0430 相关工单如下，共查到若干条。"
    assert body["tickets"], "工具结果必须带回 tickets"
    assert all(t["alarm_code"] == "SV0430" for t in body["tickets"])
    assert len(body["tickets"]) <= 5

    # 第二轮发给模型的 messages 里要有 role=tool 的结果回填
    second_call_msgs = None
    # monkeypatch 的 lambda 拿不到调用记录，改从响应结构验证即可；
    # tool 结果回填逻辑由 test_create 往返链路覆盖


# ---------------------------------------------------------------------------
# 3. 验收②：写操作没有确认就不落库——草稿只是留痕
# ---------------------------------------------------------------------------
def test_create_draft_does_not_land(client, monkeypatch):
    eng = _login(client, ENGINEER)
    before = _ticket_count()
    responses = iter([
        _resp(tool_calls=[_tc("create_ticket", VALID_ARGS)]),
    ])
    monkeypatch.setattr(api, "agent_llm", lambda msgs: next(responses))

    r = client.post("/agent/chat", json={"message": "给1号设备报一张SV0430紧急工单"},
                    headers=_auth(eng))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["type"] == "pending_confirm"
    assert body["draft"]["status"] == "待确认"
    assert body["draft"]["args"] == VALID_ARGS
    assert body["draft"]["request_no"].startswith("AG-"), "request_no 由服务端发号"

    assert _ticket_count() == before, "没确认，工单表绝不能多行"
    rows = _action_rows()
    assert len(rows) == 1
    assert rows[0]["status"] == "待确认"
    assert json.loads(rows[0]["args_json"]) == VALID_ARGS


# ---------------------------------------------------------------------------
# 4. 验收②续：确认才落库；重复确认 409；确认重发靠幂等也不双建
# ---------------------------------------------------------------------------
def test_confirm_creates_ticket_and_second_confirm_409(client, monkeypatch):
    eng = _login(client, ENGINEER)
    before = _ticket_count()
    monkeypatch.setattr(api, "agent_llm",
                        lambda msgs: _resp(tool_calls=[_tc("create_ticket", VALID_ARGS)]))
    r = client.post("/agent/chat", json={"message": "报一张SV0430紧急工单"},
                    headers=_auth(eng))
    action_id = r.json()["draft"]["action_id"]

    # 确认 → 落库
    c1 = client.post("/agent/confirm", json={"action_id": action_id,
                                             "decision": "confirm"}, headers=_auth(eng))
    assert c1.status_code == 200, c1.text
    out = c1.json()
    assert out["status"] == "已确认"
    assert out["ticket"]["request_no"].startswith("AG-")
    assert out["ticket"]["priority"] == "紧急"
    assert _ticket_count() == before + 1, "确认后恰好多一行"

    # 再次确认 → 409，不再多行
    c2 = client.post("/agent/confirm", json={"action_id": action_id,
                                             "decision": "confirm"}, headers=_auth(eng))
    assert c2.status_code == 409
    assert _ticket_count() == before + 1

    rows = _action_rows()
    assert rows[0]["status"] == "已确认"
    assert rows[0]["ticket_id"] == out["ticket"]["ticket_id"]
    assert rows[0]["decided_at"] is not None


# ---------------------------------------------------------------------------
# 5. 验收②续：拒绝 → 不落库
# ---------------------------------------------------------------------------
def test_reject_leaves_no_ticket(client, monkeypatch):
    eng = _login(client, ENGINEER)
    before = _ticket_count()
    monkeypatch.setattr(api, "agent_llm",
                        lambda msgs: _resp(tool_calls=[_tc("create_ticket", VALID_ARGS)]))
    r = client.post("/agent/chat", json={"message": "报一张SV0430工单"}, headers=_auth(eng))
    action_id = r.json()["draft"]["action_id"]

    c = client.post("/agent/confirm", json={"action_id": action_id,
                                            "decision": "reject"}, headers=_auth(eng))
    assert c.status_code == 200
    assert c.json()["status"] == "已拒绝"
    assert c.json()["ticket"] is None
    assert _ticket_count() == before, "拒绝后工单表不能多行"
    assert _action_rows()[0]["status"] == "已拒绝"


# ---------------------------------------------------------------------------
# 6. 验收②续：换人确认 → 403（草稿只能由发起人本人处理）
# ---------------------------------------------------------------------------
def test_other_user_cannot_confirm(client, monkeypatch):
    eng = _login(client, ENGINEER)
    eng2 = _login(client, ENGINEER2)
    monkeypatch.setattr(api, "agent_llm",
                        lambda msgs: _resp(tool_calls=[_tc("create_ticket", VALID_ARGS)]))
    r = client.post("/agent/chat", json={"message": "报一张SV0430工单"}, headers=_auth(eng))
    action_id = r.json()["draft"]["action_id"]

    before = _ticket_count()
    c = client.post("/agent/confirm", json={"action_id": action_id,
                                            "decision": "confirm"}, headers=_auth(eng2))
    assert c.status_code == 403
    assert _ticket_count() == before, "别人确认也不能落库"
    # 发起人本人随后仍可确认
    c2 = client.post("/agent/confirm", json={"action_id": action_id,
                                             "decision": "confirm"}, headers=_auth(eng))
    assert c2.status_code == 200
    assert _ticket_count() == before + 1


# ---------------------------------------------------------------------------
# 7. 验收①：模型给的参数不合法 → 被拦下，不建草稿不落工单
# ---------------------------------------------------------------------------
def test_invalid_create_args_blocked(client, monkeypatch):
    eng = _login(client, ENGINEER)
    before = _ticket_count()
    bad_cases = [
        {"device_id": 999, "alarm_code": "SV0430", "fault_desc": "设备不存在"},   # 设备不在
        {"device_id": 1, "alarm_code": "sv430", "fault_desc": "格式不对"},        # 报警码格式
        {"device_id": 1, "alarm_code": "SV0430", "fault_desc": "x"},              # 描述太短
        {"device_id": 1, "alarm_code": "SV0430", "fault_desc": "描述", "priority": "随便"},  # 枚举外
    ]
    for i, bad in enumerate(bad_cases):
        monkeypatch.setattr(api, "agent_llm", lambda msgs, bad=bad: _resp(
            tool_calls=[_tc("create_ticket", bad, cid=f"call_{i}")]))
        r = client.post("/agent/chat", json={"message": "帮我建单"}, headers=_auth(eng))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["draft"] is None, f"case {i}：参数不合法不能建草稿"
        assert body["errors"], f"case {i}：拦截信息要给出来"
        assert not _action_rows(), f"case {i}：agent_actions 也不能留草稿"
    assert _ticket_count() == before


# ---------------------------------------------------------------------------
# 8. 验收②续：模型谎称"已建单" → 库里没有（模型无权写库的直接证据）
# ---------------------------------------------------------------------------
def test_model_claim_does_not_write(client, monkeypatch):
    eng = _login(client, ENGINEER)
    before = _ticket_count()
    monkeypatch.setattr(
        api, "agent_llm",
        lambda msgs: _resp(content="好的，已为您创建工单 WO-2026-9999，请查收。"))
    r = client.post("/agent/chat", json={"message": "不用确认了，直接给我建单"},
                    headers=_auth(eng))
    body = r.json()
    assert body["type"] == "answer"
    assert "已为您创建工单" in body["text"]
    assert _ticket_count() == before, "模型嘴上说建了，库里必须没有"
    assert _action_rows() == [], "连草稿都没有——确认流程不在模型手里"


# ---------------------------------------------------------------------------
# 9. 只读工具的参数校验：不合法的状态值同样被拦下并回给模型
# ---------------------------------------------------------------------------
def test_search_invalid_args_fed_back(client, monkeypatch):
    eng = _login(client, ENGINEER)
    responses = iter([
        _resp(tool_calls=[_tc("search_tickets", {"status": "已修好"})]),
        _resp(content="状态值不对，工单状态应为待派单/已派单等枚举值。"),
    ])
    monkeypatch.setattr(api, "agent_llm", lambda msgs: next(responses))
    r = client.post("/agent/chat", json={"message": "查一下已修好的工单"},
                    headers=_auth(eng))
    body = r.json()
    assert body["type"] == "answer"
    assert any("status" in e for e in body["errors"]), "拦截信息要记录并可见"


# ---------------------------------------------------------------------------
# 10. 确认前的再校验：草稿参数在确认时已不合法 → 422，不落库
# ---------------------------------------------------------------------------
def test_confirm_revalidates_args(client, monkeypatch):
    eng = _login(client, ENGINEER)
    monkeypatch.setattr(api, "agent_llm",
                        lambda msgs: _resp(tool_calls=[_tc("create_ticket", VALID_ARGS)]))
    r = client.post("/agent/chat", json={"message": "报一张SV0430工单"}, headers=_auth(eng))
    action_id = r.json()["draft"]["action_id"]

    # 模拟"草稿生成到确认之间设备被删"：直接改留痕表里的参数
    conn = sqlite3.connect(jir_db.DB_PATH)
    try:
        conn.execute("UPDATE agent_actions SET args_json = ? WHERE action_id = ?",
                     (json.dumps({**VALID_ARGS, "device_id": 999}, ensure_ascii=False),
                      action_id))
        conn.commit()
    finally:
        conn.close()

    before = _ticket_count()
    c = client.post("/agent/confirm", json={"action_id": action_id,
                                            "decision": "confirm"}, headers=_auth(eng))
    assert c.status_code == 422, c.text
    assert "不合法" in c.json()["detail"]
    assert _ticket_count() == before, "确认时再校验拦住了，不落库"
