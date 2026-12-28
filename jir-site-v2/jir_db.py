"""Jir-Site v2 · U2 数据访问层：给 API 用的只读查询函数。

设计要点（v1 的已知问题在这里修正，见 启动包v6 第八节）：
- 路径用 __file__ 相对定位，不写死盘符；
- 全库共用一个只读连接（file:...?mode=ro），不是每个请求新开连接；
- 连接带锁，避免 FastAPI 线程池并发时共享同一个 sqlite3 连接出错；
- 查询函数按"知识条目（含原因/处理/来源）"和"知识全文（喂给向量化）"两个口径给。
"""

from __future__ import annotations

import os
import sqlite3
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
# U6：路径可用环境变量覆盖（容器里指向 /data 卷），不设则维持原位——
# 宿主机跑 build_db.py、pytest 行为完全不变，配置外置只影响容器
DB_PATH = Path(os.environ.get("JIR_DB_PATH", str(HERE / "jir_v2.db")))

# 只读连接 + 锁：整个进程共用；SQLite 本地文件读操作很快，锁不会成为瓶颈
# RLock：query() 和 get_conn() 会嵌套持锁，普通 Lock 会死锁
_lock = threading.RLock()
_conn: sqlite3.Connection | None = None


def get_conn() -> sqlite3.Connection:
    """惰性建立只读连接。测试里改 jir_db.DB_PATH 后调用 reset_conn() 即可。"""
    global _conn
    with _lock:                 # 并发首调时防止建出两个连接（check_same_thread=False 下尤其危险）
        if _conn is None:
            _conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True,
                                    check_same_thread=False)
            _conn.row_factory = sqlite3.Row
    return _conn


def reset_conn() -> None:
    """换库文件时用（测试注入临时库）。"""
    global _conn
    with _lock:
        if _conn is not None:
            _conn.close()
        _conn = None


def query(sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    with _lock:
        return get_conn().execute(sql, params).fetchall()


def execute_write(sql: str, params: tuple = ()) -> int:
    """写操作专用：每次短开一个可写连接，用完即关。

    主连接是只读的（mode=ro，U2 定的：知识库查询全是读）；U3 的用户管理
    （停用账号）需要写库，为不破坏"默认只读"这条底线，写操作单独走这里。
    返回受影响的行数。"""
    with _lock:
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=rw", uri=True, timeout=5)
        try:
            conn.execute("PRAGMA foreign_keys = ON")    # 每个新连接都要自己开（U1 结论）
            cur = conn.execute(sql, params)
            conn.commit()
            return cur.rowcount
        finally:
            conn.close()


def run_in_transaction(fn):
    """把 fn(conn) 里的多条写语句包进一个事务（U4）：要么全提交，要么全回滚。

    - fn 收到一个可写连接，在里面随便 execute；返回值原样传回调用方；
    - fn 抛任何异常 → rollback 后原样再抛，库里不留半条（原子性）；
    - BEGIN IMMEDIATE：写事务一开始就拿写锁——建单要先算"下一个工单号"，
      两个并发请求同时算号会算出同一个，拿写锁让后到的排队等前一个提交完；
    - 和 execute_write 一样短开短关，不动只读主连接。
    """
    with _lock:
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=rw", uri=True, timeout=5)
        try:
            conn.row_factory = sqlite3.Row     # 事务体里按列名取值，和只读连接行为一致
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("BEGIN IMMEDIATE")   # 写事务一开始就拿写锁（改动测试后已恢复）
            result = fn(conn)
            conn.commit()
            return result
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def get_knowledge_by_alarm(series_code: str, alarm_code: str) -> dict | None:
    """精确查询：设备系列 + 报警码 → 知识条目（原因/处理/来源全带上）。"""
    rows = query(
        """SELECT k.knowledge_id, k.series_code, k.alarm_code, k.alarm_title,
                  k.alarm_desc, k.applies_to,
                  s.title AS source_title, s.doc_no, s.locator, s.url
           FROM knowledge k JOIN sources s ON s.source_id = k.source_id
           WHERE k.series_code = ? AND k.alarm_code = ?""",
        (series_code, alarm_code),
    )
    if not rows:
        return None
    k = dict(rows[0])
    k["causes"] = [
        {"cause_no": r["cause_no"], "cause_text": r["cause_text"],
         "action_text": r["action_text"], "cause_basis": r["cause_basis"],
         "action_basis": r["action_basis"]}
        for r in query(
            """SELECT cause_no, cause_text, action_text, cause_basis, action_basis
               FROM knowledge_causes WHERE knowledge_id = ? ORDER BY cause_no""",
            (k["knowledge_id"],),
        )
    ]
    return k


def load_knowledge_for_embedding() -> list[dict]:
    """读全部知识条目，拼检索文本（报警码+标题+内容+原因+处理）。

    原因/处理一并进向量：现场工程师常问"XX报警怎么处理"，只有标题和内容
    匹配不上这类问题。
    """
    rows = query(
        """SELECT k.knowledge_id, k.series_code, k.alarm_code, k.alarm_title,
                  k.alarm_desc, s.title AS source_title, s.doc_no, s.locator, s.url
           FROM knowledge k JOIN sources s ON s.source_id = k.source_id
           ORDER BY k.knowledge_id"""
    )
    items = []
    for r in rows:
        causes = query(
            """SELECT cause_text, action_text FROM knowledge_causes
               WHERE knowledge_id = ? ORDER BY cause_no""",
            (r["knowledge_id"],),
        )
        cause_part = "；".join(c["cause_text"] for c in causes)
        action_part = "；".join(c["action_text"] for c in causes)
        items.append({
            "id": r["knowledge_id"],
            "alarm_code": r["alarm_code"],
            "alarm_title": r["alarm_title"],
            "text": f"{r['alarm_code']} {r['alarm_title']}。{r['alarm_desc']} "
                    f"可能原因：{cause_part}。处理方法：{action_part}",
            "source": {"title": r["source_title"], "doc_no": r["doc_no"],
                       "locator": r["locator"], "url": r["url"]},
        })
    return items
