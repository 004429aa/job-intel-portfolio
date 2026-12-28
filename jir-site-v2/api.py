"""Jir-Site v2 · U5：知识问答（U2）+ 登录与角色权限（U3）+ 工单查询/创建（U4）
+ Agent 工具调用（U5）。

照 v1 的 jir_site_api.py 模式重写，不复制文件。v1 已知问题的修正：
- 路径用 __file__ 相对定位（v1 写死盘符）；
- embedding 模型懒加载，import 时零开销（v1 模块加载即加载）；
- 向量文件按 mtime 缓存，不是每个请求重读；
- 数据库共用一个只读连接（见 jir_db.py），不是每个请求新开。

端点：
    GET  /                     服务信息
    GET  /health               健康检查
    GET  /knowledge/{alarm}    精确查询：报警码 → 知识+原因+来源          （公开）
    GET  /knowledge/search     语义检索：query → top_k 命中（带分数）    （公开）
    POST /knowledge/ask        RAG 问答                                  （公开）
    POST /auth/login           登录：用户名+口令 → JWT                   （U3）
    GET  /users                用户列表                                  （U3·仅管理员）
    PATCH /users/{user_id}     停用/启用账号                             （U3·仅管理员）
    GET  /tickets              工单列表：设备/状态/报警码筛选+分页       （U4·公开）
    GET  /tickets/{ticket_no}  工单详情：含流转日志                      （U4·公开）
    POST /tickets              建单：request_no 幂等 + 事务              （U4·登录）
    POST /agent/chat           Agent 对话：模型选工具→查工单/起草建单    （U5·登录）
    POST /agent/confirm        确认/拒绝草稿：唯一真正写工单的地方       （U5·登录·本人）

Agent 写路径的安全设计（U5 核心考点）：
    模型永远碰不到写操作。它输出的 create_ticket 参数一律当作不可信输入，
    过 Pydantic + 业务规则校验后只生成"待确认草稿"（agent_actions 表）；
    真正写入只发生在 /agent/confirm，由用户本人触发，且确认前再校验一次。
    request_no 在生成草稿时由服务端发号、绑死在草稿上——确认重发会命中
    U4 的幂等逻辑，不会重复建单。

运行：python api.py   （或 uvicorn api:app --port 8000）
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import uuid
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

import auth
import jir_db
import jir_embed

HERE = Path(__file__).resolve().parent

DEFAULT_THRESHOLD = 0.50    # 拒答阈值：实测无关问题最高 0.37、相关最低 0.59，取中间
REFUSAL_TEXT = ("知识库未收录与该问题相关的资料。本库只覆盖 FANUC 0i-Model F "
                "维修说明书附录A 收录的 30 条报警，资料里没有的内容不回答。")

ADMIN_ROLE = "设备科管理员"

app = FastAPI(title="设备维修知识库 API（v2·U5）", version="0.4")
_bearer = HTTPBearer(auto_error=False)   # auto_error=False：自己把"没带 token"转成统一的 401

# ===== 请求/响应模型 =====
class AskIn(BaseModel):
    question: str = Field(..., min_length=2, description="如：伺服电机过热怎么处理")
    top_k: int = Field(3, ge=1, le=10, description="检索几条知识给模型参考")
    score_threshold: float = Field(DEFAULT_THRESHOLD, ge=0.0, le=1.0,
                                   description="低于此相似度视为未收录，直接拒答（改动测试项）")

class CauseOut(BaseModel):
    cause_no: int
    cause_text: str
    action_text: str
    cause_basis: str     # 手册原文 / 整理
    action_basis: str

class SourceOut(BaseModel):
    title: str
    doc_no: str | None
    locator: str
    url: str | None

class KnowledgeOut(BaseModel):
    knowledge_id: int
    series_code: str
    alarm_code: str
    alarm_title: str
    alarm_desc: str
    applies_to: str | None
    causes: list[CauseOut]
    source: SourceOut

class HitOut(BaseModel):
    knowledge_id: int
    alarm_code: str
    alarm_title: str
    score: float
    source: SourceOut

class SearchOut(BaseModel):
    query: str
    count: int
    hits: list[HitOut]

class AskResponse(BaseModel):
    question: str
    answer_type: str        # answered / refusal
    answer: str
    sources: list[HitOut]

class LoginIn(BaseModel):
    username: str = Field(..., min_length=1)
    password: str = Field(..., min_length=1)

class LoginOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    username: str
    role: str

class UserOut(BaseModel):
    user_id: int
    username: str
    display_name: str
    role: str
    is_active: bool
    created_at: str
    # 注意：没有 password_hash——哈希不出接口，哪怕是管理员

class UserPatchIn(BaseModel):
    is_active: bool

# ===== U4：工单查询/创建 =====
TICKET_NO_PREFIX = "WO-2026-"   # 与种子数据同一序列（seed 用到 0100，接口从 0101 起）

class TicketEventOut(BaseModel):
    event_id: int
    from_status: str | None
    to_status: str
    operator: str            # 操作人用户名
    event_at: str
    note: str | None

class TicketOut(BaseModel):
    ticket_id: int
    ticket_no: str
    request_no: str
    device_no: str
    alarm_code: str
    fault_desc: str
    priority: str
    status: str
    creator: str             # 建单人用户名
    reported_at: str

class TicketDetailOut(TicketOut):
    events: list[TicketEventOut]

class TicketCreatedOut(TicketOut):
    duplicate: bool          # False=首次创建(201)；True=同一请求编号的重试(200)，返回原单

class TicketCreateIn(BaseModel):
    request_no: str = Field(..., min_length=8, max_length=64,
                            description="幂等键：同一次请求重试必须带同一个编号，两次独立上报要编不同的号")
    device_id: int = Field(..., ge=1)
    alarm_code: str = Field(..., min_length=1, max_length=16,
                            description="现场报的报警码；不在知识库也允许建单（U1 设计）")
    fault_desc: str = Field(..., min_length=2, max_length=500)
    priority: Literal["紧急", "一般", "低"] = "一般"

# ===== 端点 =====
@app.get("/", include_in_schema=False)
def root():
    return {"service": "设备维修知识库 API（v2·U5）",
            "docs": "/docs",
            "endpoints": ["GET /health", "GET /knowledge/{alarm_code}",
                          "GET /knowledge/search", "POST /knowledge/ask",
                          "POST /auth/login", "GET /users", "PATCH /users/{user_id}",
                          "GET /tickets", "GET /tickets/{ticket_no}", "POST /tickets",
                          "POST /agent/chat", "POST /agent/confirm"]}

@app.get("/health")
def health():
    n = len(jir_db.query("SELECT 1 FROM knowledge"))
    return {"status": "ok", "knowledge_count": n}

# ===== U3：登录与角色权限 =====
def _user_row(user_id: int) -> dict | None:
    """按 id 查用户当前状态（鉴权以库为准，不看 token 里带的旧值）。"""
    rows = jir_db.query(
        """SELECT user_id, username, display_name, role, is_active, created_at
           FROM users WHERE user_id = ?""", (user_id,))
    return dict(rows[0]) if rows else None


def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> dict:
    """登录态依赖：没带 token / token 无效 / 账号被停用 → 一律 401。"""
    if creds is None:
        raise HTTPException(401, "未登录或缺少 token", headers={"WWW-Authenticate": "Bearer"})
    try:
        payload = auth.decode_token(creds.credentials)
    except auth.TokenError as e:
        raise HTTPException(401, f"token 无效：{e}",
                            headers={"WWW-Authenticate": "Bearer"}) from e
    user = _user_row(payload["user_id"])
    if user is None or not user["is_active"]:
        # token 合法但账号已删/已停用——按库里的现状拦，立即生效
        raise HTTPException(401, "账号不存在或已停用",
                            headers={"WWW-Authenticate": "Bearer"})
    return user


def require_admin(user: dict = Depends(get_current_user)) -> dict:
    """管理员专属依赖：角色不对 → 403（已登录但没权限，和 401 区分开）。"""
    if user["role"] != ADMIN_ROLE:
        raise HTTPException(403, f"需要{ADMIN_ROLE}角色，当前角色：{user['role']}")
    return user


@app.post("/auth/login", response_model=LoginOut)
def login(body: LoginIn):
    """登录换 token。用户名不存在和密码错误返回同一句话，不透露"用户名是否存在"。"""
    rows = jir_db.query(
        """SELECT user_id, username, role, password_hash, is_active
           FROM users WHERE username = ?""", (body.username,))
    if not rows:
        raise HTTPException(401, "用户名或密码不对")
    u = dict(rows[0])
    if not auth.verify_password(body.password, u["password_hash"]):
        raise HTTPException(401, "用户名或密码不对")
    if not u["is_active"]:
        raise HTTPException(401, "账号已停用，请联系管理员")
    token = auth.create_token(u["user_id"], u["username"], u["role"])
    return {"access_token": token, "token_type": "bearer",
            "username": u["username"], "role": u["role"]}


@app.get("/users", response_model=list[UserOut])
def list_users(admin: dict = Depends(require_admin)):
    rows = jir_db.query(
        """SELECT user_id, username, display_name, role, is_active, created_at
           FROM users ORDER BY user_id""")
    return [{**dict(r), "is_active": bool(r["is_active"])} for r in rows]


@app.patch("/users/{user_id}", response_model=UserOut)
def set_user_active(user_id: int, body: UserPatchIn,
                    admin: dict = Depends(require_admin)):
    """停用/启用账号。停用立即生效：该用户已签发的 token 在下一次请求就被 401。"""
    if user_id == admin["user_id"] and not body.is_active:
        raise HTTPException(400, "不能停用自己的账号（会把你自己锁在系统外）")
    if _user_row(user_id) is None:
        raise HTTPException(404, f"用户 {user_id} 不存在")
    jir_db.execute_write("UPDATE users SET is_active = ? WHERE user_id = ?",
                         (1 if body.is_active else 0, user_id))
    row = _user_row(user_id)
    return {**row, "is_active": bool(row["is_active"])}

# ===== U4：工单查询/创建（按启动包口径：不做状态流转，流转以后单独加）=====
_TICKET_SELECT = """SELECT t.ticket_id, t.ticket_no, t.request_no, d.device_no,
           t.alarm_code, t.fault_desc, t.priority, t.status,
           u.username AS creator, t.reported_at
    FROM tickets t
    JOIN devices d ON d.device_id = t.device_id
    JOIN users u ON u.user_id = t.created_by"""

def _ticket_row(conn, ticket_id: int) -> dict | None:
    r = conn.execute(f"{_TICKET_SELECT} WHERE t.ticket_id = ?", (ticket_id,)).fetchone()
    return dict(r) if r else None


def _create_ticket_txn(conn, data: TicketCreateIn, user: dict) -> tuple[int, bool]:
    """建单事务体（在 run_in_transaction 里执行）：查重 → 算号 → 写工单 → 写首条流转日志。

    返回 (ticket_id, created)。created=False 表示 request_no 撞上了已有单。
    """
    # ① 幂等检查：同一请求编号的重试直接返回原单（先查是为了常见路径少一次异常）
    row = conn.execute("SELECT ticket_id FROM tickets WHERE request_no = ?",
                       (data.request_no,)).fetchone()
    if row:
        return row["ticket_id"], False

    # ② 设备必须存在（报警码不查知识库：U1 定的，现场码可以不在库里）
    if not conn.execute("SELECT 1 FROM devices WHERE device_id = ?",
                        (data.device_id,)).fetchone():
        raise HTTPException(404, f"设备 {data.device_id} 不存在")

    # ③ 算下一个工单号；编号 UNIQUE，真撞了（并发兜底）就顺延一个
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
                # 并发下同一个请求编号撞 UNIQUE：别人刚建成，取原单
                other = conn.execute("SELECT ticket_id FROM tickets WHERE request_no = ?",
                                     (data.request_no,)).fetchone()
                return other["ticket_id"], False
            continue          # 工单号撞了，顺延一号再试
        ticket_id, created = cur.lastrowid, True
        break
    if not created:
        raise HTTPException(500, "工单号生成失败，请重试")

    # ④ 首条流转日志：待派单（from_status 为 NULL 表示初始状态）
    _insert_first_event(conn, ticket_id, user["user_id"])
    return ticket_id, created


def _insert_first_event(conn, ticket_id: int, operator_id: int) -> None:
    """单独抽出来：接口失败测试靠 monkeypatch 它来制造'写了一半'的故障。"""
    conn.execute(
        """INSERT INTO ticket_events (ticket_id, from_status, to_status,
               operator_id, event_at, note)
           VALUES (?, NULL, '待派单', ?, datetime('now','localtime'), '报修建单')""",
        (ticket_id, operator_id))


@app.get("/tickets", response_model=list[TicketOut])
def list_tickets(device_id: int | None = None,
                 status: Literal["待派单", "已派单", "处理中", "待验收", "已关闭", "已取消"] | None = None,
                 alarm_code: str | None = None,
                 limit: int = Query(20, ge=1, le=100),
                 offset: int = Query(0, ge=0)):
    """工单列表，公开可查。三个筛选参数都用等值匹配，够现场用；组合查询 U5 再看需求。"""
    where, params = [], []
    if device_id is not None:
        where.append("t.device_id = ?"); params.append(device_id)
    if status is not None:
        where.append("t.status = ?"); params.append(status)
    if alarm_code:
        where.append("t.alarm_code = ?"); params.append(alarm_code)
    sql = _TICKET_SELECT + (" WHERE " + " AND ".join(where) if where else "") \
          + " ORDER BY t.ticket_id DESC LIMIT ? OFFSET ?"
    params += [limit, offset]
    return [dict(r) for r in jir_db.query(sql, tuple(params))]


@app.get("/tickets/{ticket_no}", response_model=TicketDetailOut)
def get_ticket(ticket_no: str):
    rows = jir_db.query(f"{_TICKET_SELECT} WHERE t.ticket_no = ?", (ticket_no,))
    if not rows:
        raise HTTPException(404, f"工单 {ticket_no} 不存在")
    t = dict(rows[0])
    t["events"] = [dict(r) for r in jir_db.query(
        """SELECT e.event_id, e.from_status, e.to_status, u.username AS operator,
                  e.event_at, e.note
           FROM ticket_events e JOIN users u ON u.user_id = e.operator_id
           WHERE e.ticket_id = ? ORDER BY e.event_id""", (t["ticket_id"],))]
    return t


@app.post("/tickets", response_model=TicketCreatedOut,
          status_code=201, responses={200: {"description": "同一请求编号的重试，返回原单"}})
def create_ticket(data: TicketCreateIn, user: dict = Depends(get_current_user)):
    """建单。幂等键是 request_no：重试带同一个号返回原单（200），换号才真正新建（201）。"""
    # 动态状态码：新建 201 / 重试 200。FastAPI 的装饰器给默认 201，这里按结果覆盖
    def _run(conn):
        try:
            return _create_ticket_txn(conn, data, user)
        except HTTPException:
            raise           # 让 404 这类业务错误原样出去（事务会回滚，正好）
    ticket_id, created = jir_db.run_in_transaction(_run)
    row = _ticket_row(jir_db.get_conn(), ticket_id)
    body = {**row, "duplicate": not created}
    return JSONResponse(content=body, status_code=200 if created is False else 201)

@app.get("/knowledge/search", response_model=SearchOut)
def search(query: str = Query(..., min_length=2, description="语义检索词"),
           top_k: int = Query(3, ge=1, le=10),
           score_threshold: float = Query(DEFAULT_THRESHOLD, ge=0.0, le=1.0)):
    hits = _search_hits(query, top_k, score_threshold)
    return {"query": query, "count": len(hits), "hits": hits}

@app.get("/knowledge/{alarm_code}", response_model=KnowledgeOut)
def get_knowledge(alarm_code: str):
    k = jir_db.get_knowledge_by_alarm("0i-MF", alarm_code.upper())
    if k is None:
        raise HTTPException(status_code=404,
                            detail=f"知识库未收录报警码 {alarm_code}（0i-MF 系列）")
    # 注意：/knowledge/search 必须声明在本条之前，否则 "search" 会被当成报警码吞掉
    return {"knowledge_id": k["knowledge_id"], "series_code": k["series_code"],
            "alarm_code": k["alarm_code"], "alarm_title": k["alarm_title"],
            "alarm_desc": k["alarm_desc"], "applies_to": k["applies_to"],
            "causes": k["causes"],
            "source": {"title": k["source_title"], "doc_no": k["doc_no"],
                       "locator": k["locator"], "url": k["url"]}}

@app.post("/knowledge/ask", response_model=AskResponse)
def ask(ask_in: AskIn):
    # ① 检索
    hits = _search_hits(ask_in.question, ask_in.top_k, ask_in.score_threshold)

    # ② 检索不过阈值 → 不调 LLM，直接拒答（省钱、防编造，拒答也不需要 key）
    if not hits:
        return {"question": ask_in.question, "answer_type": "refusal",
                "answer": REFUSAL_TEXT, "sources": []}

    # ③ 有资料才调 LLM：没 key 明确报 503
    key = os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        raise HTTPException(status_code=503, detail="请先设置环境变量 DEEPSEEK_API_KEY")
    answer = ask_llm(build_prompt(ask_in.question, hits))
    return {"question": ask_in.question, "answer_type": "answered",
            "answer": answer, "sources": hits}

# ===== U5：Agent 工具调用 =====
TICKET_STATUSES = ("待派单", "已派单", "处理中", "待验收", "已关闭", "已取消")

class AgentChatIn(BaseModel):
    message: str = Field(..., min_length=2,
                         description="自然语言，如：查一下1号设备SV0430的工单 / 给1号设备报一张SV0430紧急工单")

class ToolTicketOut(BaseModel):
    ticket_no: str
    device_no: str
    alarm_code: str
    priority: str
    status: str
    creator: str
    reported_at: str

class DraftOut(BaseModel):
    action_id: int
    request_no: str
    args: dict
    status: str
    created_at: str

class AgentChatOut(BaseModel):
    type: Literal["answer", "pending_confirm", "blocked"]
    text: str | None = None
    tickets: list[ToolTicketOut] = []
    draft: DraftOut | None = None
    errors: list[str] = []

class AgentConfirmIn(BaseModel):
    action_id: int
    decision: Literal["confirm", "reject"]

class AgentConfirmOut(BaseModel):
    action_id: int
    status: str
    ticket: TicketCreatedOut | None = None

# 工具定义（OpenAI function calling 格式），模型按这个生成参数
TOOLS = [
    {"type": "function", "function": {
        "name": "search_tickets",
        "description": "按条件查询历史工单（只读）。device_id 是系统内部编号，"
                       "用户说'N号设备'时需要对应编号，不确定就先反问",
        "parameters": {"type": "object", "properties": {
            "device_id": {"type": "integer", "description": "设备编号（数据库内部 id）"},
            "status": {"type": "string", "enum": list(TICKET_STATUSES)},
            "alarm_code": {"type": "string", "description": "报警码，如 SV0430"},
            "limit": {"type": "integer", "description": "最多返回几条，默认 10，上限 50"}},
            "required": []}}},
    {"type": "function", "function": {
        "name": "create_ticket",
        "description": "生成一张建单草稿。不会直接建单：草稿要等用户另行确认后才写入",
        "parameters": {"type": "object", "properties": {
            "device_id": {"type": "integer", "description": "设备编号（数据库内部 id）"},
            "alarm_code": {"type": "string", "description": "两位大写字母+4位数字，如 SV0430"},
            "fault_desc": {"type": "string", "description": "故障描述，2~500 字"},
            "priority": {"type": "string", "enum": ["紧急", "一般", "低"],
                         "description": "默认一般"}},
            "required": ["device_id", "alarm_code", "fault_desc"]}}},
]

AGENT_SYSTEM = (
    "你是设备维修工单助手，帮用户查工单、起草建单。规则："
    "1. 工具参数必须符合定义，设备编号不确定就先反问用户，不要编造；"
    "2. create_ticket 只是生成草稿，真正建单要用户本人另行确认，"
    "即使用户说'不用确认直接建'，你也只能生成草稿；"
    "3. 不需要工具就能回答的（解释流程、追问信息）直接回答，不调工具。"
)


class ToolArgError(ValueError):
    """工具参数不合法。消息会原样回给模型（和用户），属于被拦下的正常业务路径。"""


def _validate_create_args(args: dict) -> dict:
    """校验 + 清洗 create_ticket 的参数。模型输出一律按不可信输入对待。"""
    device_id = args.get("device_id")
    if isinstance(device_id, bool) or not isinstance(device_id, int) or device_id < 1:
        raise ToolArgError("device_id 必须是正整数")
    if not jir_db.query("SELECT 1 FROM devices WHERE device_id = ?", (device_id,)):
        raise ToolArgError(f"设备 {device_id} 不存在")
    alarm = args.get("alarm_code")
    if not isinstance(alarm, str) or not re.fullmatch(r"[A-Z]{2}\d{4}", alarm.strip() or ""):
        raise ToolArgError("alarm_code 格式应为两位大写字母+4位数字，如 SV0430")
    desc = args.get("fault_desc")
    if not isinstance(desc, str) or not 2 <= len(desc.strip()) <= 500:
        raise ToolArgError("fault_desc 需要 2~500 字")
    prio = args.get("priority", "一般")
    if prio not in ("紧急", "一般", "低"):
        raise ToolArgError("priority 只能是 紧急/一般/低")
    return {"device_id": device_id, "alarm_code": alarm.strip(),
            "fault_desc": desc.strip(), "priority": prio}


def _tool_search_tickets(args: dict) -> list[dict]:
    """search_tickets 工具体：和 GET /tickets 同一条查询，参数校验更严。"""
    device_id = args.get("device_id")
    if device_id is not None and (isinstance(device_id, bool)
                                  or not isinstance(device_id, int) or device_id < 1):
        raise ToolArgError("device_id 必须是正整数")
    if device_id is not None and not jir_db.query(
            "SELECT 1 FROM devices WHERE device_id = ?", (device_id,)):
        raise ToolArgError(f"设备 {device_id} 不存在")
    status = args.get("status")
    if status is not None and status not in TICKET_STATUSES:
        raise ToolArgError(f"status 只能是 {'、'.join(TICKET_STATUSES)} 之一")
    alarm = args.get("alarm_code")
    if alarm is not None and not isinstance(alarm, str):
        raise ToolArgError("alarm_code 应是字符串，如 SV0430")
    limit = args.get("limit", 10)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 50:
        raise ToolArgError("limit 取 1~50 的整数")
    where, params = [], []
    if device_id is not None:
        where.append("t.device_id = ?"); params.append(device_id)
    if status is not None:
        where.append("t.status = ?"); params.append(status)
    if alarm:
        where.append("t.alarm_code = ?"); params.append(alarm.strip().upper())
    sql = _TICKET_SELECT + (" WHERE " + " AND ".join(where) if where else "") \
          + " ORDER BY t.ticket_id DESC LIMIT ?"
    params.append(limit)
    return [dict(r) for r in jir_db.query(sql, tuple(params))]


def _tool_create_draft(args: dict, user: dict) -> dict:
    """create_ticket 工具体：只生成'待确认'草稿，写 tickets 只可能发生在 confirm。"""
    clean = _validate_create_args(args)
    request_no = "AG-" + uuid.uuid4().hex[:16]   # 服务端发号，绑死在草稿上
    jir_db.execute_write(
        """INSERT INTO agent_actions (request_no, action_type, args_json, status, created_by)
           VALUES (?, 'create_ticket', ?, '待确认', ?)""",
        (request_no, json.dumps(clean, ensure_ascii=False), user["user_id"]))
    row = jir_db.query(
        "SELECT action_id, created_at FROM agent_actions WHERE request_no = ?",
        (request_no,))[0]
    return {"draft": {"action_id": row["action_id"], "request_no": request_no,
                      "args": clean, "status": "待确认",
                      "created_at": row["created_at"]}}


def _run_tool(name: str, arguments_json: str, user: dict) -> dict:
    """模型想调工具 → 这里是唯一入口。返回值会以 JSON 形式回给模型。"""
    try:
        args = json.loads(arguments_json or "{}")
    except json.JSONDecodeError:
        raise ToolArgError("参数不是合法的 JSON 字符串") from None
    if not isinstance(args, dict):
        raise ToolArgError("参数必须是一个 JSON 对象")
    if name == "search_tickets":
        return {"tickets": _tool_search_tickets(args)}
    if name == "create_ticket":
        return _tool_create_draft(args, user)
    raise ToolArgError(f"未知工具 {name}")


def agent_llm(messages: list[dict]) -> dict:
    """调 DeepSeek function calling，返回归一化的 {"content", "tool_calls"}。

    归一化是为了让测试可以干净地 monkeypatch：假模型只要返回同样结构的 dict。
    """
    from openai import OpenAI
    client = OpenAI(api_key=os.environ.get("DEEPSEEK_API_KEY"),
                    base_url="https://api.deepseek.com")
    resp = client.chat.completions.create(
        model="deepseek-chat", messages=messages, tools=TOOLS, temperature=0.2)
    m = resp.choices[0].message
    return {"content": m.content,
            "tool_calls": [{"id": tc.id, "name": tc.function.name,
                            "arguments": tc.function.arguments}
                           for tc in (m.tool_calls or [])]}


@app.post("/agent/chat", response_model=AgentChatOut)
def agent_chat(body: AgentChatIn, user: dict = Depends(get_current_user)):
    """Agent 对话。最多两轮工具调用；模型不给参数就当普通问答。"""
    # 没 key 明确报 503（不拦的话 OpenAI 客户端构造时抛异常 → 500，用户看不出原因）
    if not os.environ.get("DEEPSEEK_API_KEY"):
        raise HTTPException(status_code=503, detail="请先设置环境变量 DEEPSEEK_API_KEY")
    messages = [{"role": "system", "content": AGENT_SYSTEM},
                {"role": "user", "content": body.message}]
    errors: list[str] = []
    found_tickets: list[dict] = []      # 工具查到的工单，随响应带给前端
    for _round in range(2):
        resp = agent_llm(messages)
        calls = resp["tool_calls"]
        if not calls:
            return {"type": "answer", "text": resp["content"],
                    "tickets": found_tickets, "errors": errors}
        # 助手消息（含 tool_calls）原样回填，模型才知道自己在等什么结果
        messages.append({"role": "assistant", "content": resp["content"],
                         "tool_calls": [{"id": c["id"], "type": "function",
                                         "function": {"name": c["name"],
                                                      "arguments": c["arguments"]}}
                                        for c in calls]})
        draft = None
        for c in calls:
            try:
                result = _run_tool(c["name"], c["arguments"], user)
            except ToolArgError as e:
                # 拦下的参数：结果带回给模型让它解释/纠正，同时记进 errors 给用户看
                errors.append(f"{c['name']}: {e}")
                result = {"error": str(e)}
            else:
                if "tickets" in result:
                    found_tickets += result["tickets"]
            messages.append({"role": "tool", "tool_call_id": c["id"],
                             "content": json.dumps(result, ensure_ascii=False)})
            if "draft" in result:
                draft = result["draft"]
        if draft:
            # 草稿已生成：到此为止，等用户确认。不让模型在这一轮继续说话
            return {"type": "pending_confirm", "draft": draft}
    return {"type": "blocked", "errors": errors, "tickets": found_tickets}


@app.post("/agent/confirm", response_model=AgentConfirmOut)
def agent_confirm(body: AgentConfirmIn, user: dict = Depends(get_current_user)):
    """确认/拒绝草稿——整个系统里唯一真正由 Agent 路径写工单的地方。

    整段放进一个事务（BEGIN IMMEDIATE）：查草稿 → 鉴权 → 状态检查 → 建单 →
    更新留痕，要么全成要么全不动；并发下两个确认请求也会被写锁串行化，
    第二个会看到 status 已不是'待确认'而拿到 409。
    """
    def _txn(conn):
        row = conn.execute("SELECT * FROM agent_actions WHERE action_id = ?",
                           (body.action_id,)).fetchone()
        if row is None:
            raise HTTPException(404, f"草稿 {body.action_id} 不存在")
        if row["created_by"] != user["user_id"]:
            raise HTTPException(403, "只能处理自己发起的草稿")
        if row["status"] != "待确认":
            raise HTTPException(409, f"草稿已处理过（{row['status']}），不能重复确认")
        if body.decision == "reject":
            conn.execute("""UPDATE agent_actions SET status = '已拒绝',
                            decided_at = datetime('now', 'localtime') WHERE action_id = ?""",
                         (body.action_id,))
            return {"action_id": body.action_id, "status": "已拒绝", "ticket": None}
        # 确认前再校验一次：草稿生成到确认之间，参数可能已经不再合法
        args = json.loads(row["args_json"])
        try:
            _validate_create_args(args)
        except ToolArgError as e:
            raise HTTPException(422, f"草稿参数已不合法：{e}") from e
        data = TicketCreateIn(request_no=row["request_no"], **args)
        ticket_id, created = _create_ticket_txn(conn, data, user)
        conn.execute("""UPDATE agent_actions SET status = '已确认',
                        decided_at = datetime('now', 'localtime'), ticket_id = ?
                        WHERE action_id = ?""", (ticket_id, body.action_id))
        return {"action_id": body.action_id, "status": "已确认",
                "ticket": {**_ticket_row(conn, ticket_id), "duplicate": not created}}
    return jir_db.run_in_transaction(_txn)

# ===== 内部函数 =====
def _search_hits(query: str, top_k: int, score_threshold: float) -> list[dict]:
    """语义检索 + 从库里补全引用信息。vec_path 调用时取值，测试才能换库。"""
    results = jir_embed.semantic_search(query, top_k=top_k,
                                        score_threshold=score_threshold,
                                        vec_path=jir_embed.VEC_PATH)
    hits = []
    for r in results:
        rows = jir_db.query(
            """SELECT k.knowledge_id, k.alarm_code, k.alarm_title,
                      s.title AS source_title, s.doc_no, s.locator, s.url
               FROM knowledge k JOIN sources s ON s.source_id = k.source_id
               WHERE k.knowledge_id = ?""", (r["id"],))
        if rows:
            row = rows[0]
            hits.append({
                "knowledge_id": row["knowledge_id"],
                "alarm_code": row["alarm_code"],
                "alarm_title": row["alarm_title"],
                "score": r["score"],
                "source": {"title": row["source_title"], "doc_no": row["doc_no"],
                           "locator": row["locator"], "url": row["url"]},
            })
    return hits

def build_prompt(question: str, hits: list[dict]) -> list[dict]:
    """三段式 Prompt：角色 + 资料 + 问题。

    两句防幻觉命门（v1 已验证有效，v2 加一条）：
    1. 资料里没有就明说，不要编造；
    2. 每个[编号]必须来自资料，不许引用没给它的条目。
    """
    causes = jir_db.query(
        """SELECT knowledge_id, cause_no, cause_text, action_text,
                  cause_basis, action_basis FROM knowledge_causes
           WHERE knowledge_id IN (%s) ORDER BY knowledge_id, cause_no"""
        % ",".join("?" * len(hits)),
        tuple(h["knowledge_id"] for h in hits),
    )
    causes_by_kid: dict[int, list] = {}
    for c in causes:
        causes_by_kid.setdefault(c["knowledge_id"], []).append(c)

    lines = []
    for h in hits:
        cs = causes_by_kid.get(h["knowledge_id"], [])
        parts = [f"[{h['knowledge_id']}] 报警 {h['alarm_code']} {h['alarm_title']}"]
        cause_text = "；".join(f"{c['cause_text']}（{c['cause_basis']}）" for c in cs)
        action_text = "；".join(f"{c['action_text']}（{c['action_basis']}）" for c in cs)
        parts.append(f"原因：{cause_text or '资料未列'}")
        parts.append(f"处理：{action_text or '资料未列'}")
        parts.append(f"出处：{h['source']['title']} {h['source']['doc_no']}，"
                     f"{h['source']['locator']}")
        lines.append("\n".join(parts))
    material = "\n\n".join(lines)

    system = ("你是设备维修知识助手。只依据下面的资料回答用户问题；"
              "引用资料时必须带[编号]，编号只能用资料里给出的；"
              "资料里标注了'整理'的内容要说明是整理的排查建议、不是厂商原文；"
              "资料里没有的信息，明确回答资料里没有，不要编造。")
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": f"【知识库资料】\n{material}\n\n【用户问题】\n{question}"},
    ]

def ask_llm(messages: list[dict]) -> str:
    """调 DeepSeek（OpenAI 兼容接口）。单独抽成函数：测试里 monkeypatch 它。"""
    from openai import OpenAI
    client = OpenAI(api_key=os.environ.get("DEEPSEEK_API_KEY"),
                    base_url="https://api.deepseek.com")
    resp = client.chat.completions.create(
        model="deepseek-chat", messages=messages, temperature=0.3)
    return resp.choices[0].message.content

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)
