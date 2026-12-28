"""Jir-Site v2 · U1 连表查询

输入：设备系列 + 报警码
输出：
  1) 这个报警在知识库里的原因和处理方法（含来源）
  2) 这个设备系列下报过同一报警码的全部工单（工单号、设备、处理措施、耗时、状态）

报警码不在知识库里时，知识部分明确输出"知识库未收录"，工单部分照常输出。

用法：
    python query_alarm.py --series 0i-MF --alarm SV0410
    python query_alarm.py --alarm SV0458          # 对照查询：库里没收录、但有工单的报警码
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

import build_db

KNOWLEDGE_SQL = """
SELECT k.knowledge_id, k.alarm_code, k.alarm_title, k.alarm_desc, k.applies_to,
       s.source_type, s.title, s.doc_no, s.locator, s.url, s.checked_on, s.note
FROM knowledge AS k
JOIN sources AS s ON s.source_id = k.source_id
WHERE k.series_code = ? AND k.alarm_code = ?
"""

CAUSE_SQL = """
SELECT cause_no, cause_text, action_text
FROM knowledge_causes
WHERE knowledge_id = ?
ORDER BY cause_no
"""

TICKET_SQL = """
SELECT t.ticket_no, d.device_no, d.name AS device_name, t.priority, t.action_taken,
       t.duration_min, t.status, t.reported_at
FROM tickets AS t
JOIN devices AS d ON d.device_id = t.device_id
WHERE d.series_code = ? AND t.alarm_code = ?
ORDER BY CASE t.priority WHEN '紧急' THEN 0 WHEN '一般' THEN 1 ELSE 2 END,
         t.reported_at, t.ticket_no
"""


def fetch(conn: sqlite3.Connection, series: str, alarm: str) -> dict:
    """返回 {'knowledge': row|None, 'causes': [...], 'tickets': [...]}。"""
    conn.row_factory = sqlite3.Row
    knowledge = conn.execute(KNOWLEDGE_SQL, (series, alarm)).fetchone()
    causes = conn.execute(CAUSE_SQL, (knowledge["knowledge_id"],)).fetchall() if knowledge else []
    tickets = conn.execute(TICKET_SQL, (series, alarm)).fetchall()
    return {"knowledge": knowledge, "causes": causes, "tickets": tickets}


def print_result(series: str, alarm: str, result: dict) -> None:
    k = result["knowledge"]
    print("=" * 78)
    print(f"设备系列：{series}    报警码：{alarm}")
    print("=" * 78)

    print("\n【知识库】")
    if k is None:
        print("  知识库未收录该报警码（工单照常列出，见下）")
    else:
        print(f"  报警信息：{k['alarm_title']}")
        print(f"  适用机型：{k['applies_to'] or '—'}")
        print(f"  报警内容：{k['alarm_desc']}")
        print(f"  来源：{k['source_type']}｜{k['title']}")
        print(f"        文档编号 {k['doc_no'] or '—'}｜位置 {k['locator']}")
        print(f"        链接 {k['url'] or '—'}")
        print(f"        核对日期 {k['checked_on']}")
        if k["note"]:
            print(f"        核对备注 {k['note']}")
        print(f"\n  原因与处理方法（{len(result['causes'])} 条）：")
        for c in result["causes"]:
            print(f"   {c['cause_no']}. 原因：{c['cause_text']}")
            print(f"      处理：{c['action_text']}")

    tickets = result["tickets"]
    print(f"\n【工单】{series} 系列下报过 {alarm} 的工单，共 {len(tickets)} 条")
    if not tickets:
        print("  （无）")
        return

    header = "  工单号 | 设备 | 优先级 | 状态 | 耗时(分) | 处理措施"
    print(header)
    print("  " + "-" * 78)
    for t in tickets:
        duration = "—" if t["duration_min"] is None else str(t["duration_min"])
        action = (t["action_taken"] or "—").replace("\n", " ")
        if len(action) > 34:
            action = action[:34] + "…"
        print(f"  {t['ticket_no']} | {t['device_no']} | {t['priority']} | "
              f"{t['status']} | {duration} | {action}")

    if k is not None:
        closed = sum(1 for t in tickets if t["status"] == "已关闭")
        urgent = sum(1 for t in tickets if t["priority"] == "紧急")
        print(f"\n  其中已关闭 {closed} 条；紧急 {urgent} 条；平均耗时 "
              f"{_avg([t['duration_min'] for t in tickets if t['duration_min'] is not None])}")


def _avg(values: list[int]) -> str:
    if not values:
        return "—"
    return f"{sum(values) / len(values):.1f} 分钟"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="按 设备系列 + 报警码 查知识与历史工单")
    parser.add_argument("--series", default="0i-MF", help="设备系列，默认 0i-MF")
    parser.add_argument("--alarm", required=True, help="报警码，例如 SV0410")
    parser.add_argument("--db", default=None, help="库文件路径，默认同目录 jir_v2.db")
    args = parser.parse_args(argv)

    if args.db is None:
        db_path = build_db.DB_PATH
    else:
        db_path = Path(args.db).resolve()
        if db_path.suffix.lower() != ".db":
            print(f"库文件扩展名不对：{db_path}", file=sys.stderr)
            return 2
    if not db_path.exists():
        print(f"库文件不存在：{db_path}", file=sys.stderr)
        return 2

    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        result = fetch(conn, args.series, args.alarm)
    finally:
        conn.close()
    print_result(args.series, args.alarm, result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
