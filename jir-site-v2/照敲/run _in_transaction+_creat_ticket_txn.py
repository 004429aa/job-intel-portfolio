def run_in_transaction(fn):
    with _lock:
        conn = sqlite3.connect(f"file:{DB_PATH}?mode=rw", uri=True, timeout=5)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("BEGIN IMMEDIATE")
            result = fn(conn)
            conn.commit()
            return result
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

def _create_ticket_txn(conn, data: TicketCreateIn, user: dict) -> tuple[int, bool]:
    row = conn.execute("SELECT ticket_id FROM tickets WHERE request_no = ?",
                       (data.request_no,)).fetchone()
    if row:
        return row["ticket_id"], False

    if not conn.execute("SELECT 1 FROM devices WHERE device_id = ?",
                        (data.device_id,)).fetchone():
        raise HTTPException(404, f"设备 {data.device_id} 不存在")

    created = False
    ticket_id = None
    base = conn.execute(
        """SELECT COALESCE(MAX(CAST(substr(ticket_no, 9) AS INTEGER)), 0)
           FROM tickets WHERE ticket_no LIKE ?""",
        (TICKET_NO_PREFIX + "%",)).fetchone()[0]
    for attempt in range(5):
        try:
            cur = conn.execute(
                """INSERT INTO tickets (ticket_no, request_no, device_id, alarm_code,
                       fault_desc, priority, status, created_by, reported_at)
                   VALUES (?, ?, ?, ?, ?, ?, '待派单', ?, datetime('now','localtime'))""",
                (f"{TICKET_NO_PREFIX}{base + 1 + attempt:04d}", data.request_no,
                 data.device_id, data.alarm_code, data.fault_desc, data.priority,
                 user["user_id"]))
        except sqlite3.IntegrityError as e:
            if "tickets.request_no" in str(e):
                other = conn.execute("SELECT ticket_id FROM tickets WHERE request_no = ?",
                                     (data.request_no,)).fetchone()
                return other["ticket_id"], False
            continue          # 工单号撞了，顺延一号再试
        ticket_id, created = cur.lastrowid, True
        break
    if not created:
        raise HTTPException(500, "工单号生成失败，请重试")
    _insert_first_event(conn, ticket_id, user["user_id"])
    return ticket_id, created
