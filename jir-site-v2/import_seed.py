"""Jir-Site v2 · U1 导入脚本：把种子数据写进 jir_v2.db

用法：
    python import_seed.py                 # 全量：30 条知识 / 100 条工单 / 5 个用户 / 6 台设备
    python import_seed.py --stage small   # 第一遍：10 条知识 / 20 条工单 / 2 个用户 / 3 台设备

可重复运行：每次先按外键顺序清空 8 张表，再重新导入，结果一致（工单用固定随机种子）。
运行前会校验库文件路径指向本目录下的 jir_v2.db，不碰别处的库。
"""

from __future__ import annotations

import argparse
import sqlite3
import sys

import auth
import build_db
import seed_data
import seed_tickets

# 第一遍用的 10 条知识：覆盖伺服、主轴、超程、电池四类最常遇到的报警
SMALL_CODES = [
    "SV0401", "SV0410", "SV0430", "SV0436", "SV0445",
    "SV0460", "SP1220", "OT0500", "OT0506", "DS0307",
]

# 按外键依赖反序清空
# CLEAR_ORDER = [
#     "ticket_events", "tickets", "knowledge_causes", "knowledge",
#     "sources", "users", "devices", "device_series",
# ]

CLEAR_ORDER = [
    "agent_actions",
    "ticket_events", "tickets", "knowledge_causes", "knowledge",
    "sources", "users", "devices", "device_series",
]

def clear(conn: sqlite3.Connection) -> None:
    for table in CLEAR_ORDER:
        conn.execute(f"DELETE FROM {table}")
    conn.execute("DELETE FROM sqlite_sequence")
    conn.commit()


def pick_subset(stage: str):
    knowledge = seed_data.KNOWLEDGE
    devices = seed_data.DEVICES
    users = seed_data.USERS
    ticket_count = 100
    if stage == "small":
        knowledge = [k for k in knowledge if k["alarm_code"] in SMALL_CODES]
        # 保持 SMALL_CODES 的顺序，方便对照任务单里的第一遍
        order = {code: i for i, code in enumerate(SMALL_CODES)}
        knowledge.sort(key=lambda k: order[k["alarm_code"]])
        devices = devices[:3]
        users = [u for u in users if u["username"] in ("eng_zhang", "mgr_chen")]
        ticket_count = 20
    return knowledge, devices, users, ticket_count


def import_all(conn: sqlite3.Connection, stage: str = "full") -> dict:
    knowledge, devices, users, ticket_count = pick_subset(stage)
    clear(conn)

    # 1. 设备系列
    conn.executemany(
        "INSERT INTO device_series (series_code, vendor, family, note) VALUES (?, ?, ?, ?)",
        [(s["series_code"], s["vendor"], s["family"], s["note"]) for s in seed_data.SERIES],
    )

    # 2. 设备
    conn.executemany(
        """INSERT INTO devices (device_no, name, model, series_code, workshop, commissioned_on)
           VALUES (?, ?, ?, ?, ?, ?)""",
        [(d["device_no"], d["name"], d["model"], "0i-MF", d["workshop"], d["commissioned_on"])
         for d in devices],
    )

    # 3. 用户：口令在本步哈希入库，种子文件里的明文不会进库
    conn.executemany(
        """INSERT INTO users (username, display_name, role, password_hash, created_at)
           VALUES (?, ?, ?, ?, ?)""",
        [(u["username"], u["display_name"], u["role"],
          auth.hash_password(u["password"]), "2026-07-01 09:00:00") for u in users],
    )

    # 4. 来源：只导入本阶段真正用到的来源
    used_source_keys = {k["source_key"] for k in knowledge}
    source_id_by_key: dict[str, int] = {}
    for s in seed_data.SOURCES:
        if s["source_key"] not in used_source_keys:
            continue
        cur = conn.execute(
            """INSERT INTO sources (source_type, title, doc_no, locator, url, checked_on, note)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (s["source_type"], s["title"], s["doc_no"], s["locator"], s["url"] or None,
             s["checked_on"], s["note"]),
        )
        source_id_by_key[s["source_key"]] = cur.lastrowid

    # 5. 知识 + 原因
    for k in knowledge:
        cur = conn.execute(
            """INSERT INTO knowledge (series_code, alarm_code, alarm_title, alarm_desc, applies_to, source_id)
               VALUES (?, ?, ?, ?, ?, ?)""",
            ("0i-MF", k["alarm_code"], k["alarm_title"], k["alarm_desc"], k["applies_to"],
             source_id_by_key[k["source_key"]]),
        )
        knowledge_id = cur.lastrowid
        # U2 硬前置：按行标注 cause/action 是"手册原文"还是"整理"。
        # 标注清单写在 seed_data 各条目的 manual_causes / manual_actions 下标里，
        # 没列出来的默认'整理'。
        for i, (cause, action) in enumerate(k["causes"]):
            conn.execute(
                """INSERT INTO knowledge_causes
                   (knowledge_id, cause_no, cause_text, action_text, cause_basis, action_basis)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (knowledge_id, i + 1, cause, action,
                 "手册原文" if i in k.get("manual_causes", []) else "整理",
                 "手册原文" if i in k.get("manual_actions", []) else "整理"),
            )

    # 6. 工单 + 流转日志
    device_rows = [dict(zip(("device_id", "device_no", "name", "model", "workshop"), row))
                   for row in conn.execute(
                       "SELECT device_id, device_no, name, model, workshop FROM devices ORDER BY device_id")]
    user_rows = [dict(zip(("user_id", "username", "role"), row))
                 for row in conn.execute("SELECT user_id, username, role FROM users ORDER BY user_id")]

    knowledge_titles = {k["alarm_code"]: k["alarm_title"] for k in knowledge}
    knowledge_actions = {k["alarm_code"]: [action for _, action in k["causes"]] for k in knowledge}

    tickets, events = seed_tickets.build_tickets(
        device_rows, user_rows, knowledge_titles, knowledge_actions, ticket_count
    )
    ticket_id_by_no = {}
    for t in tickets:
        cur = conn.execute(
            """INSERT INTO tickets
               (ticket_no, request_no, device_id, alarm_code, fault_desc, priority, action_taken,
                status, created_by, assigned_to, reported_at, accepted_at, closed_at, duration_min)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (t["ticket_no"], t["request_no"], t["device_id"], t["alarm_code"], t["fault_desc"],
             t["priority"], t["action_taken"], t["status"], t["created_by"], t["assigned_to"],
             t["reported_at"], t["accepted_at"], t["closed_at"], t["duration_min"]),
        )
        ticket_id_by_no[t["ticket_no"]] = cur.lastrowid

    conn.executemany(
        """INSERT INTO ticket_events (ticket_id, from_status, to_status, operator_id, event_at, note)
           VALUES (?, ?, ?, ?, ?, ?)""",
        [(ticket_id_by_no[e["ticket_no"]], e["from_status"], e["to_status"],
          e["operator_id"], e["event_at"], e["note"]) for e in events],
    )
    conn.commit()

    return {
        "series": len(seed_data.SERIES),
        "devices": len(devices),
        "users": len(users),
        "sources": len(used_source_keys),
        "knowledge": len(knowledge),
        "causes": sum(len(k["causes"]) for k in knowledge),
        "tickets": len(tickets),
        "events": len(events),
    }


def report(conn: sqlite3.Connection) -> None:
    print("导入结果：")
    for table in ("device_series", "devices", "users", "sources", "knowledge",
                  "knowledge_causes", "tickets", "ticket_events"):
        n = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        print(f"  {table:<18} {n:>4} 行")
    print("\n工单状态分布：")
    for status, n in conn.execute(
            "SELECT status, COUNT(*) FROM tickets GROUP BY status ORDER BY COUNT(*) DESC"):
        print(f"  {status:<6} {n:>4}")
    unknown = conn.execute(
        """SELECT COUNT(*) FROM tickets t
           WHERE NOT EXISTS (SELECT 1 FROM knowledge k
                             WHERE k.series_code = '0i-MF' AND k.alarm_code = t.alarm_code)"""
    ).fetchone()[0]
    print(f"\n报警码不在知识库的工单：{unknown} 条")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="导入 U1 种子数据")
    parser.add_argument("--stage", choices=("small", "full"), default="full",
                        help="small=第一遍 10/20/2；full=扩到 30/100/5")
    args = parser.parse_args(argv)

    if not build_db.SCHEMA_PATH.exists():
        print("找不到建表语句，请先运行 build_db.py", file=sys.stderr)
        return 2
    if not build_db.DB_PATH.exists() or build_db.DB_PATH.stat().st_size == 0:
        print(f"库文件不存在，先建库：{build_db.DB_PATH}", file=sys.stderr)
        build_db.main([])

    conn = build_db.connect(build_db.DB_PATH)   # connect 内部会校验路径
    try:
        if conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='tickets'"
                        ).fetchone()[0] == 0:
            print("表还没建，先运行 build_db.py", file=sys.stderr)
            return 2
        counts = import_all(conn, args.stage)
        print(f"阶段：{args.stage}")
        print("写入：", ", ".join(f"{k}={v}" for k, v in counts.items()))
        print()
        report(conn)
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
