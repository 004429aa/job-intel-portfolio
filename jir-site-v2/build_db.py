"""Jir-Site v2 · U1 建库脚本

职责：在 Jir-Site-v2 目录下建 / 重建 jir_v2.db，跑 schema.sql 里的建表语句。

用法：
    python build_db.py            # 只建缺的表（IF NOT EXISTS），已有数据不动
    python build_db.py --rebuild  # 明确重建：先按依赖反序 DROP，再建

安全：任何 sqlite3.connect 之前都先校验库文件路径指向本脚本所在目录
（v1 的教训：路径写死绝对路径，跑起来指向别的目录）。
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
DB_PATH = HERE / "jir_v2.db"
SCHEMA_PATH = HERE / "schema.sql"

# 建表要按依赖顺序；DROP 要反过来，否则外键会拦（开了 foreign_keys 时）
TABLES_IN_CREATE_ORDER = [
    "device_series",
    "devices",
    "users",
    "sources",
    "knowledge",
    "knowledge_causes",
    "tickets",
    "ticket_events",
    "agent_actions",
]


def check_db_path(path: Path) -> Path:
    """确认库文件落在 Jir-Site-v2 目录里，且扩展名是 .db。"""
    path = path.resolve()
    if path.suffix.lower() != ".db":
        raise SystemExit(f"库文件扩展名不对：{path}")
    if path.parent != HERE:
        raise SystemExit(f"库文件必须在本目录下：期望 {HERE}，实际 {path.parent}")
    if path == SCHEMA_PATH:
        raise SystemExit("库文件路径指到了 schema.sql，停止")
    return path


def connect(path: Path) -> sqlite3.Connection:
    check_db_path(path)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def rebuild(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA foreign_keys = OFF")
    for table in reversed(TABLES_IN_CREATE_ORDER):
        conn.execute(f"DROP TABLE IF EXISTS {table}")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.commit()


def create(conn: sqlite3.Connection) -> None:
    sql = SCHEMA_PATH.read_text(encoding="utf-8")
    conn.executescript(sql)
    conn.commit()


def report(conn: sqlite3.Connection) -> None:
    print(f"库文件：{DB_PATH}")
    for table in TABLES_IN_CREATE_ORDER:
        n = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        print(f"  {table:<18} {n:>4} 行")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="建 / 重建 jir_v2.db 的表结构")
    parser.add_argument("--rebuild", action="store_true", help="先 DROP 再建（会清空数据）")
    args = parser.parse_args(argv)

    if not SCHEMA_PATH.exists():
        print(f"找不到建表语句：{SCHEMA_PATH}", file=sys.stderr)
        return 2

    conn = connect(DB_PATH)
    try:
        if args.rebuild:
            rebuild(conn)
            print("已按依赖反序 DROP 全部表")
        create(conn)
        print("建表完成" + ("（重建）" if args.rebuild else "（已存在的表跳过）"))
        report(conn)
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
