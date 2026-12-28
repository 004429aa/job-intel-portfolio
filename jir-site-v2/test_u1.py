"""Jir-Site v2 · U1 自动化测试

逐项检查 U1 任务单要求的 6 条，另加 5 条约束检查。
测试用的是"同一个建表脚本 + 同一个导入脚本"在临时目录里全新搭出来的库，
不是手写几条数据糊弄；最后一组用例再核对真正交付的 jir_v2.db。

运行：cd Jir-Site-v2 && python -m pytest -v
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

import import_seed

HERE = Path(__file__).resolve().parent


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    """临时目录里建一个全新的库，跑真实的 schema.sql + import_seed.import_all。"""
    path = tmp_path_factory.mktemp("u1db") / "jir_test.db"
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript((HERE / "schema.sql").read_text(encoding="utf-8"))
    import_seed.import_all(conn, "full")
    conn.commit()
    yield conn
    conn.close()


def insert_ticket(conn, **over) -> None:
    """插一张工单，字段可覆盖（默认是一张最小的待派单工单）。"""
    base = {
        "ticket_no": "WO-2099-9001",
        "request_no": "req-test-0001",
        "device_id": 1,
        "alarm_code": "SV0410",
        "fault_desc": "测试用工单",
        "priority": "一般",
        "action_taken": None,
        "status": "待派单",
        "created_by": 1,
        "assigned_to": None,
        "reported_at": "2026-12-09 09:00:00",
        "accepted_at": None,
        "closed_at": None,
        "duration_min": None,
    }
    base.update(over)
    conn.execute(
        """INSERT INTO tickets
           (ticket_no, request_no, device_id, alarm_code, fault_desc, priority, action_taken,
            status, created_by, assigned_to, reported_at, accepted_at, closed_at, duration_min)
           VALUES (:ticket_no, :request_no, :device_id, :alarm_code, :fault_desc, :priority,
                   :action_taken, :status, :created_by, :assigned_to, :reported_at,
                   :accepted_at, :closed_at, :duration_min)""",
        base,
    )


# ---------------------------------------------------------------------------
# 1. 每条知识都有来源，来源字段不为空
# ---------------------------------------------------------------------------
def test_every_knowledge_has_source(db):
    rows = db.execute(
        """SELECT k.knowledge_id, k.alarm_code, s.source_id, s.source_type, s.title,
                  s.locator, s.url, s.checked_on
           FROM knowledge AS k LEFT JOIN sources AS s ON s.source_id = k.source_id"""
    ).fetchall()
    assert len(rows) == 30, f"知识条数应为 30，实际 {len(rows)}"
    missing = [r["alarm_code"] for r in rows if r["source_id"] is None]
    assert missing == [], f"这些知识没有来源：{missing}"
    for r in rows:
        assert r["title"] and r["title"].strip(), f"{r['alarm_code']} 来源标题为空"
        assert r["locator"] and r["locator"].strip(), f"{r['alarm_code']} 来源没写章节/页码"
        assert r["checked_on"] and r["checked_on"].strip(), f"{r['alarm_code']} 没写核对日期"
        assert (r["url"] and r["url"].strip()) or r["locator"].strip(), \
            f"{r['alarm_code']} 既没有链接也没有可定位的章节"


# ---------------------------------------------------------------------------
# 2. 知识表 (设备系列 + 报警码) 不重复；唯一约束真的拦得住
# ---------------------------------------------------------------------------
def test_knowledge_series_alarm_unique(db):
    dup = db.execute(
        """SELECT series_code, alarm_code, COUNT(*) AS n FROM knowledge
           GROUP BY series_code, alarm_code HAVING n > 1"""
    ).fetchall()
    assert dup == [], f"存在重复的 系列+报警码：{[tuple(r) for r in dup]}"

    row = db.execute("SELECT series_code, alarm_code, alarm_title, alarm_desc, source_id "
                     "FROM knowledge LIMIT 1").fetchone()
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            """INSERT INTO knowledge (series_code, alarm_code, alarm_title, alarm_desc, source_id)
               VALUES (?, ?, ?, ?, ?)""",
            (row["series_code"], row["alarm_code"], "重复插入", row["alarm_desc"], row["source_id"]),
        )
    db.rollback()

    # 唯一性是"系列 + 码"：换一个真实存在的系列，同号报警应当允许
    db.execute("""INSERT INTO device_series (series_code, vendor, family, note)
                  VALUES ('0i-TF', 'FANUC', '0i-Model F', '车床用机型，仅测试用')""")
    db.execute(
        """INSERT INTO knowledge (series_code, alarm_code, alarm_title, alarm_desc, source_id)
           VALUES ('0i-TF', ?, '另一个系列同号', '测试占位', ?)""",
        (row["alarm_code"], row["source_id"]),
    )
    n = db.execute("SELECT COUNT(*) FROM knowledge WHERE alarm_code = ?",
                   (row["alarm_code"],)).fetchone()[0]
    assert n == 2, "不同系列的同号报警应当各有自己的一条知识"
    db.execute("DELETE FROM knowledge WHERE series_code = '0i-TF' AND alarm_code = ?",
               (row["alarm_code"],))
    db.execute("DELETE FROM device_series WHERE series_code = '0i-TF'")
    db.commit()


# ---------------------------------------------------------------------------
# 3. 每条工单的创建人都存在于用户表
# ---------------------------------------------------------------------------
def test_every_ticket_creator_exists(db):
    orphans = db.execute(
        """SELECT t.ticket_no FROM tickets AS t
           LEFT JOIN users AS u ON u.user_id = t.created_by
           WHERE u.user_id IS NULL"""
    ).fetchall()
    assert orphans == [], f"创建人不在用户表：{[r['ticket_no'] for r in orphans]}"

    with pytest.raises(sqlite3.IntegrityError):
        insert_ticket(db, created_by=9999)
    db.rollback()


# ---------------------------------------------------------------------------
# 4. 每条工单的设备都存在于设备表
# ---------------------------------------------------------------------------
def test_every_ticket_device_exists(db):
    orphans = db.execute(
        """SELECT t.ticket_no FROM tickets AS t
           LEFT JOIN devices AS d ON d.device_id = t.device_id
           WHERE d.device_id IS NULL"""
    ).fetchall()
    assert orphans == [], f"设备不在设备表：{[r['ticket_no'] for r in orphans]}"

    with pytest.raises(sqlite3.IntegrityError):
        insert_ticket(db, device_id=9999)
    db.rollback()


# ---------------------------------------------------------------------------
# 5. 请求编号相同：同一请求重试不能建出第二张单；编号不同则各建各的
# ---------------------------------------------------------------------------
def test_request_no_unique(db):
    exist = db.execute("SELECT request_no, device_id, alarm_code, created_by, reported_at "
                       "FROM tickets LIMIT 1").fetchone()

    # 同一个请求编号再来一次 → 被唯一约束拦下
    with pytest.raises(sqlite3.IntegrityError):
        insert_ticket(db, ticket_no="WO-2099-9002", request_no=exist["request_no"],
                      device_id=exist["device_id"], alarm_code=exist["alarm_code"],
                      created_by=exist["created_by"], reported_at=exist["reported_at"])
    db.rollback()

    # 两次独立上报：内容完全一样，只有请求编号不同 → 允许各建一单
    insert_ticket(db, ticket_no="WO-2099-9003", request_no="req-test-independent-a",
                  device_id=exist["device_id"], alarm_code=exist["alarm_code"],
                  created_by=exist["created_by"], reported_at=exist["reported_at"])
    insert_ticket(db, ticket_no="WO-2099-9004", request_no="req-test-independent-b",
                  device_id=exist["device_id"], alarm_code=exist["alarm_code"],
                  created_by=exist["created_by"], reported_at=exist["reported_at"])
    n = db.execute("SELECT COUNT(*) FROM tickets WHERE request_no IN "
                   "('req-test-independent-a', 'req-test-independent-b')").fetchone()[0]
    assert n == 2, "请求编号不同的两次独立上报应当各建一单"
    db.execute("DELETE FROM tickets WHERE ticket_no IN ('WO-2099-9003', 'WO-2099-9004')")
    db.commit()


# ---------------------------------------------------------------------------
# 6. 报警码不在知识库时，工单照样能插入、能查出来
# ---------------------------------------------------------------------------
def test_ticket_with_unknown_alarm_code(db):
    rows = db.execute(
        """SELECT t.ticket_no, t.alarm_code FROM tickets AS t
           WHERE NOT EXISTS (SELECT 1 FROM knowledge AS k
                             WHERE k.series_code = '0i-MF' AND k.alarm_code = t.alarm_code)"""
    ).fetchall()
    assert rows, "种子数据里应当有报警码不在知识库的工单"
    unknown_code = rows[0]["alarm_code"]

    insert_ticket(db, ticket_no="WO-2099-9005", request_no="req-test-unknown",
                  alarm_code=unknown_code)
    got = db.execute(
        """SELECT t.ticket_no, k.knowledge_id, k.alarm_title
           FROM tickets AS t
           JOIN devices AS d ON d.device_id = t.device_id
           LEFT JOIN knowledge AS k
                  ON k.series_code = d.series_code AND k.alarm_code = t.alarm_code
           WHERE t.ticket_no = 'WO-2099-9005'"""
    ).fetchone()
    assert got is not None, "知识库没有这个码，工单也必须查得出来"
    assert got["knowledge_id"] is None, "这个码不在知识库，知识侧应当是 NULL"

    n = db.execute(
        """SELECT COUNT(*) FROM tickets AS t
           JOIN devices AS d ON d.device_id = t.device_id
           LEFT JOIN knowledge AS k
                  ON k.series_code = d.series_code AND k.alarm_code = t.alarm_code
           WHERE k.knowledge_id IS NULL"""
    ).fetchone()[0]
    assert n >= 1, "至少应当有 1 条未收录报警的工单"
    db.execute("DELETE FROM tickets WHERE ticket_no = 'WO-2099-9005'")
    db.commit()


# ---------------------------------------------------------------------------
# 附加 1：每条知识至少有一条原因/处理
# ---------------------------------------------------------------------------
def test_every_knowledge_has_cause(db):
    empty = db.execute(
        """SELECT k.alarm_code FROM knowledge AS k
           WHERE NOT EXISTS (SELECT 1 FROM knowledge_causes AS c
                             WHERE c.knowledge_id = k.knowledge_id)"""
    ).fetchall()
    assert empty == [], f"这些知识没有原因/处理：{[r['alarm_code'] for r in empty]}"
    n = db.execute("SELECT COUNT(*) FROM knowledge_causes").fetchone()[0]
    assert n >= 30, f"原因行数偏少：{n}"


# ---------------------------------------------------------------------------
# 附加 2：外键真的开着（不是写在注释里）
# ---------------------------------------------------------------------------
def test_foreign_keys_enforced(db):
    assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    # 挑一条确实被知识引用的来源，删它必须被外键拦住
    referenced = db.execute("SELECT source_id FROM knowledge LIMIT 1").fetchone()[0]
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("DELETE FROM sources WHERE source_id = ?", (referenced,))
    db.rollback()


# ---------------------------------------------------------------------------
# 附加 3：状态与时间的约束（已关闭必须有耗时）
# ---------------------------------------------------------------------------
def test_closed_ticket_requires_duration(db):
    with pytest.raises(sqlite3.IntegrityError):
        insert_ticket(db, ticket_no="WO-2099-9006", request_no="req-test-closed",
                      status="已关闭", assigned_to=1, closed_at="2026-12-09 12:00:00")
    db.rollback()


# ---------------------------------------------------------------------------
# 附加 4：交付的 jir_v2.db 与种子口径一致（没有就跑别的库）
# ---------------------------------------------------------------------------
def test_shipped_db_matches_seed():
    path = HERE / "jir_v2.db"
    if not path.exists():
        pytest.skip("还没有生成 jir_v2.db")
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        knowledge = conn.execute("SELECT COUNT(*) FROM knowledge").fetchone()[0]
        tickets = conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
        sources_ok = conn.execute(
            "SELECT COUNT(*) FROM knowledge WHERE source_id IS NULL").fetchone()[0]
        orphans = conn.execute(
            """SELECT COUNT(*) FROM tickets AS t
               LEFT JOIN devices AS d ON d.device_id = t.device_id
               LEFT JOIN users AS u ON u.user_id = t.created_by
               WHERE d.device_id IS NULL OR u.user_id IS NULL"""
        ).fetchone()[0]
    finally:
        conn.close()
    assert (knowledge, tickets) == (30, 100), f"交付库应为 30 条知识 / 100 条工单，实际 {knowledge}/{tickets}"
    assert sources_ok == 0, "交付库里有知识没挂来源"
    assert orphans == 0, "交付库里有工单的设备或创建人查不到"


# ---------------------------------------------------------------------------
# 附加 5（改动测试加的字段）：工单优先级取值受 CHECK 限制，种子数据不是单一值，
# 不写这一列时走默认值"一般"
# ---------------------------------------------------------------------------
def test_ticket_priority(db):
    valid = {"紧急", "一般", "低"}
    used = {r["priority"] for r in db.execute("SELECT DISTINCT priority FROM tickets")}
    assert used <= valid, f"出现非法优先级：{used - valid}"
    assert len(used) >= 2, f"种子数据只有 {used} 一种优先级，等于这个字段没被用上"

    with pytest.raises(sqlite3.IntegrityError):
        insert_ticket(db, ticket_no="WO-2099-9007", request_no="req-test-priority", priority="很急")
    db.rollback()

    db.execute(
        """INSERT INTO tickets
           (ticket_no, request_no, device_id, alarm_code, fault_desc, status, created_by, reported_at)
           VALUES ('WO-2099-9008', 'req-test-priority-default', 1, 'SV0410', '默认优先级',
                   '待派单', 1, '2026-12-09 09:00:00')"""
    )
    got = db.execute("SELECT priority FROM tickets WHERE ticket_no='WO-2099-9008'").fetchone()[0]
    assert got == "一般", f"不写 priority 时应落到默认值 一般，实际 {got}"
    db.execute("DELETE FROM tickets WHERE ticket_no='WO-2099-9008'")
    db.commit()
