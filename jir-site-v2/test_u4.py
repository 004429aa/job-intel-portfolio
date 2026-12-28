"""Jir-Site v2 · U4 自动化测试：工单查询/创建 + 事务 + 重复建单防护。

启动包 U4 验收口径，三条主测试：
1. 同一个请求编号重试 → 只返回原来那一单（200 + duplicate=True），不新建；
2. 请求编号不同 → 分别建单（各 201），即使内容一模一样；
3. 创建过程出错 → 事务回滚，库里不留半条（接口失败类测试从这里攒）。

故障注入方式：monkeypatch api._insert_first_event 让"第二条写语句"中途炸掉，
断言第一张表也没留下数据——这就是"接口失败"的自动化测法。

运行：cd Jir-Site-v2 && python -m pytest -q
"""

from __future__ import annotations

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
BASE_BODY = {"device_id": 1, "alarm_code": "SV0430", "fault_desc": "伺服电机过热，主轴停转"}


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("u4")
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


def _ticket_count(client) -> int:
    """总数（用查询接口数不出来分页总数，直接查临时库）。"""
    conn = sqlite3.connect(jir_db.DB_PATH)
    try:
        return conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 1. 验收①：同一请求编号重试 → 返回原单，不新建
# ---------------------------------------------------------------------------
def test_retry_same_request_no_returns_original(client):
    eng = _login(client, ENGINEER)
    body = {**BASE_BODY, "request_no": "RQ-test-retry-0001"}

    r1 = client.post("/tickets", json=body, headers=_auth(eng))
    assert r1.status_code == 201, r1.text
    first = r1.json()
    assert first["duplicate"] is False
    assert first["ticket_no"] == "WO-2026-0101", "接口建单接在种子序列（0100）之后"
    assert first["status"] == "待派单"

    # 重试：同一编号、同一内容 → 200 + 原单，库里不加行
    r2 = client.post("/tickets", json=body, headers=_auth(eng))
    assert r2.status_code == 200
    second = r2.json()
    assert second["duplicate"] is True
    assert second["ticket_no"] == first["ticket_no"]
    assert second["ticket_id"] == first["ticket_id"]
    assert _ticket_count(client) == 101, "重试不得新建"

    # 甚至换个用户重试同一个编号也一样返回原单：幂等键是请求编号，不属于某个人
    adm = _login(client, ADMIN)
    r3 = client.post("/tickets", json=body, headers=_auth(adm))
    assert r3.status_code == 200
    assert r3.json()["ticket_id"] == first["ticket_id"]


# ---------------------------------------------------------------------------
# 2. 验收②：请求编号不同 → 分别建单，内容一样也各建各的
# ---------------------------------------------------------------------------
def test_different_request_no_creates_separate_tickets(client):
    eng = _login(client, ENGINEER)
    r1 = client.post("/tickets", json={**BASE_BODY, "request_no": "RQ-diff-0001"},
                     headers=_auth(eng))
    r2 = client.post("/tickets", json={**BASE_BODY, "request_no": "RQ-diff-0002"},
                     headers=_auth(eng))
    assert r1.status_code == r2.status_code == 201
    assert r1.json()["ticket_id"] != r2.json()["ticket_id"]
    assert r1.json()["ticket_no"] != r2.json()["ticket_no"]
    # 内容完全相同，但请求编号不同 = 两次独立上报
    assert r1.json()["alarm_code"] == r2.json()["alarm_code"] == "SV0430"


# ---------------------------------------------------------------------------
# 3. 验收③：创建中途出错 → 事务回滚，不留半条（接口失败类第一例）
# ---------------------------------------------------------------------------
def test_rollback_when_second_write_fails(client, monkeypatch):
    eng = _login(client, ENGINEER)
    before = _ticket_count(client)
    events_before = _event_count()

    def boom(conn, ticket_id, operator_id):
        # 第一条 INSERT（工单）已经执行，这里炸掉——模拟接口失败
        raise RuntimeError("模拟接口失败：写流转日志时挂了")

    monkeypatch.setattr(api, "_insert_first_event", boom)
    # TestClient 默认把未处理的服务端异常直接抛出来（生产里对应 500）：
    # 这里断言"炸了"，下一组断言看库里干不干净
    with pytest.raises(RuntimeError, match="模拟接口失败"):
        client.post("/tickets", json={**BASE_BODY, "request_no": "RQ-fail-0001"},
                    headers=_auth(eng))
    monkeypatch.undo()

    assert _ticket_count(client) == before, "事务必须回滚：工单不能留下"
    assert _event_count() == events_before, "流转日志也不能留下"
    # 回滚后同一个请求编号可以重新建单成功
    r2 = client.post("/tickets", json={**BASE_BODY, "request_no": "RQ-fail-0001"},
                     headers=_auth(eng))
    assert r2.status_code == 201, r2.text
    assert r2.json()["status"] == "待派单"


def _event_count() -> int:
    conn = sqlite3.connect(jir_db.DB_PATH)
    try:
        return conn.execute("SELECT COUNT(*) FROM ticket_events").fetchone()[0]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 4. 底层事务：FK 违规这类真异常也要整段回滚
# ---------------------------------------------------------------------------
def test_transaction_rolls_back_on_fk_violation(client):
    def body(conn):
        conn.execute("INSERT INTO devices (device_no, name, model, series_code, workshop, "
                     "commissioned_on) VALUES ('MC-99', '测试机', 'VMC', '0i-MF', '一车间', '2026-01-01')")
        # 这条违反外键：series_code 不存在 → 整个事务（含第一台设备）必须回滚
        conn.execute("INSERT INTO devices (device_no, name, model, series_code, workshop, "
                     "commissioned_on) VALUES ('MC-98', '测试机2', 'VMC', '不存在', '一车间', '2026-01-01')")

    with pytest.raises(sqlite3.IntegrityError):
        jir_db.run_in_transaction(body)
    conn = sqlite3.connect(jir_db.DB_PATH)
    try:
        n = conn.execute("SELECT COUNT(*) FROM devices WHERE device_no IN ('MC-99','MC-98')").fetchone()[0]
        assert n == 0, "第一条 INSERT 也必须被回滚"
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 5. 入参校验和权限
# ---------------------------------------------------------------------------
def test_create_requires_login(client):
    r = client.post("/tickets", json={**BASE_BODY, "request_no": "RQ-noauth-01"})
    assert r.status_code == 401


def test_create_unknown_device_404(client):
    eng = _login(client, ENGINEER)
    before = _ticket_count(client)
    r = client.post("/tickets",
                    json={**BASE_BODY, "request_no": "RQ-baddev-001", "device_id": 999},
                    headers=_auth(eng))
    assert r.status_code == 404
    assert _ticket_count(client) == before, "设备不存在的建单不能留下任何数据"


def test_create_bad_alarm_code_and_priority_422(client):
    eng = _login(client, ENGINEER)
    r = client.post("/tickets",
                    json={**BASE_BODY, "request_no": "RQ-emptyalarm", "alarm_code": ""},
                    headers=_auth(eng))
    assert r.status_code == 422
    r = client.post("/tickets",
                    json={**BASE_BODY, "request_no": "RQ-badprio-01", "priority": "随便"},
                    headers=_auth(eng))
    assert r.status_code == 422


# ---------------------------------------------------------------------------
# 6. 查询：筛选、详情带流转日志、404
# ---------------------------------------------------------------------------
def test_list_filters(client):
    r = client.get("/tickets", params={"status": "待派单", "limit": 100})
    assert r.status_code == 200
    assert all(t["status"] == "待派单" for t in r.json())
    assert len(r.json()) >= 9  # 种子 8 条 + U4 建的

    r = client.get("/tickets", params={"alarm_code": "SV0430", "limit": 100})
    assert all(t["alarm_code"] == "SV0430" for t in r.json())

    r = client.get("/tickets", params={"device_id": 1, "limit": 5})
    assert len(r.json()) <= 5
    assert all(t["device_no"] == "MC-01" for t in r.json())

    r = client.get("/tickets", params={"status": "不存在"})
    assert r.status_code == 422, "status 枚举外的值必须 422"


def test_ticket_detail_with_events_and_404(client):
    # 种子单：101 号以前的 WO-2026-0001，流转日志应该完整
    r = client.get("/tickets/WO-2026-0001")
    assert r.status_code == 200
    body = r.json()
    assert body["events"], "详情必须带流转日志"
    assert body["events"][0]["from_status"] is None, "首条日志 from_status 为 NULL"
    assert body["creator"], "creator 是用户名"

    r = client.get("/tickets/WO-9999-9999")
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# 7. 交付库锁死：接口建单序列从 0101 起（种子 100 条之后），不冲突
# ---------------------------------------------------------------------------
def test_shipped_db_ticket_seq_ready():
    path = HERE / "jir_v2.db"
    if not path.exists():
        pytest.skip("还没有生成 jir_v2.db")
    conn = sqlite3.connect(path)
    try:
        n = conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
        max_seq = conn.execute(
            "SELECT MAX(CAST(substr(ticket_no,9) AS INTEGER)) FROM tickets").fetchone()[0]
        assert n == 100 and max_seq == 100, "交付库应仍是 100 条种子工单，接口从 0101 接续"
    finally:
        conn.close()
