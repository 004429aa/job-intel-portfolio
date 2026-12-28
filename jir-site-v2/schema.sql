-- Jir-Site v2 · U1 建表脚本（SQLite）
-- 用法：python build_db.py            → 只建缺的表（IF NOT EXISTS），已有数据不动
--       python build_db.py --rebuild  → 先按依赖反序 DROP 再建（会清空数据）
-- 设计说明见 同目录 表结构设计.md
-- 注意：建表前必须打开 PRAGMA foreign_keys = ON，否则外键只写在注释里，不生效。

PRAGMA foreign_keys = ON;

-- ---------------------------------------------------------------------------
-- 1. 设备系列：本场景只有 FANUC 0i-Model F（0i-MF）一行
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS device_series (
    series_code TEXT PRIMARY KEY,
    vendor      TEXT NOT NULL,
    family      TEXT NOT NULL,
    note        TEXT
);

-- ---------------------------------------------------------------------------
-- 2. 设备台账：一台机床一行，工单只引用 device_id
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS devices (
    device_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    device_no       TEXT NOT NULL UNIQUE,
    name            TEXT NOT NULL,
    model           TEXT NOT NULL,
    series_code     TEXT NOT NULL REFERENCES device_series(series_code),
    workshop        TEXT NOT NULL,
    commissioned_on TEXT
);

-- ---------------------------------------------------------------------------
-- 3. 用户：两种角色；密码只存 pbkdf2 哈希（U3 定，格式见 auth.py，库中无明文）
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS users (
    user_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE,
    display_name  TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('维修工程师', '设备科管理员')),
    password_hash TEXT NOT NULL,
    is_active     INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at    TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

-- ---------------------------------------------------------------------------
-- 4. 来源：一条知识至少能追到"文档名 + 章节/页码"，有链接就存链接
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS sources (
    source_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    source_type TEXT NOT NULL CHECK (source_type IN ('厂商手册', '厂商代理', '第三方整理')),
    title       TEXT NOT NULL,
    doc_no      TEXT,
    locator     TEXT NOT NULL,
    url         TEXT,
    checked_on  TEXT NOT NULL,
    note        TEXT,
    -- 没有链接时，至少要能靠 文档名 + 章节 定位；locator 已在上面卡成非空
    CHECK (url IS NOT NULL OR length(trim(locator)) > 0)
);

-- ---------------------------------------------------------------------------
-- 5. 知识：一条 = 一个设备系列 + 一个报警码
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS knowledge (
    knowledge_id INTEGER PRIMARY KEY AUTOINCREMENT,
    series_code  TEXT NOT NULL REFERENCES device_series(series_code),
    alarm_code   TEXT NOT NULL CHECK (alarm_code GLOB '[A-Z][A-Z][0-9][0-9][0-9][0-9]'),
    alarm_title  TEXT NOT NULL CHECK (length(trim(alarm_title)) > 0),
    alarm_desc   TEXT NOT NULL,
    applies_to   TEXT,
    source_id    INTEGER NOT NULL REFERENCES sources(source_id),
    UNIQUE (series_code, alarm_code)
);

-- ---------------------------------------------------------------------------
-- 6. 原因与处理：一个原因一行，挂 knowledge_id
--    basis 两列是 U2 的硬前置（见 来源核对记录.md 第六节）：手册附录A 的报警表只有
--    "信息 + 内容"两列，没有处置列。cause/action 的文字凡整行直接摘自手册原文的标
--    '手册原文'，凡按内容说明和公开排查步骤整理的标'整理'。混合/改写的一律算'整理'。
--    手册原文列在报警内容里自列了原因的（如 SV0417 的①~④、SV0460 的 1~3），对应行
--    的 cause 标'手册原文'。
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS knowledge_causes (
    cause_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    knowledge_id INTEGER NOT NULL REFERENCES knowledge(knowledge_id) ON DELETE CASCADE,
    cause_no     INTEGER NOT NULL CHECK (cause_no >= 1),
    cause_text   TEXT NOT NULL,
    action_text  TEXT NOT NULL,
    cause_basis  TEXT NOT NULL DEFAULT '整理'
                 CHECK (cause_basis IN ('手册原文', '整理')),
    action_basis TEXT NOT NULL DEFAULT '整理'
                 CHECK (action_basis IN ('手册原文', '整理')),
    UNIQUE (knowledge_id, cause_no)
);

-- ---------------------------------------------------------------------------
-- 7. 工单
--    request_no：客户端为"一次上报"生成的幂等键，NOT NULL + UNIQUE 是防重复建单的底线
--    alarm_code：现场原始报警码，故意不做外键——报警码不在知识库里时工单也要能存
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS tickets (
    ticket_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_no    TEXT NOT NULL UNIQUE
                 CHECK (ticket_no GLOB 'WO-[0-9][0-9][0-9][0-9]-[0-9][0-9][0-9][0-9]'),
    request_no   TEXT NOT NULL UNIQUE,
    device_id    INTEGER NOT NULL REFERENCES devices(device_id),
    alarm_code   TEXT NOT NULL CHECK (length(trim(alarm_code)) > 0),
    fault_desc   TEXT NOT NULL,
    priority     TEXT NOT NULL DEFAULT '一般'
                 CHECK (priority IN ('紧急', '一般', '低')),
    action_taken TEXT,
    status       TEXT NOT NULL CHECK (status IN
                 ('待派单', '已派单', '处理中', '待验收', '已关闭', '已取消')),
    created_by   INTEGER NOT NULL REFERENCES users(user_id),
    assigned_to  INTEGER REFERENCES users(user_id),
    reported_at  TEXT NOT NULL,
    accepted_at  TEXT,
    closed_at    TEXT,
    duration_min INTEGER CHECK (duration_min IS NULL OR duration_min >= 0),

    -- 数据自己说得通：闭单时间只在已关闭时出现；进处理必须有处理人；关单必须有耗时
    CHECK (closed_at IS NULL OR status = '已关闭'),
    CHECK (status NOT IN ('处理中', '待验收', '已关闭') OR assigned_to IS NOT NULL),
    CHECK (status <> '已关闭' OR (closed_at IS NOT NULL AND duration_min IS NOT NULL)),
    CHECK (closed_at IS NULL OR closed_at >= reported_at)
);

-- ---------------------------------------------------------------------------
-- 8. 工单流转日志
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ticket_events (
    event_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id   INTEGER NOT NULL REFERENCES tickets(ticket_id) ON DELETE CASCADE,
    from_status TEXT CHECK (from_status IS NULL OR from_status IN
                 ('待派单', '已派单', '处理中', '待验收', '已关闭', '已取消')),
    to_status   TEXT NOT NULL CHECK (to_status IN
                 ('待派单', '已派单', '处理中', '待验收', '已关闭', '已取消')),
    operator_id INTEGER NOT NULL REFERENCES users(user_id),
    event_at    TEXT NOT NULL,
    note        TEXT,
    CHECK (from_status IS NULL OR from_status <> to_status)
);

-- ---------------------------------------------------------------------------
-- 9. Agent 动作留痕（U5）：模型生成的写操作草稿，确认之前不落 tickets
--    request_no：服务端生成草稿时一次性发号，一个草稿绑一个编号。
--    确认时这个编号直接用作建单幂等键——确认请求重发会命中 U4 的幂等逻辑，
--    不会重复建单。args_json 存校验清洗后的参数，连同状态、处理人一起留痕。
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS agent_actions (
    action_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    request_no  TEXT NOT NULL UNIQUE,
    action_type TEXT NOT NULL CHECK (action_type IN ('create_ticket')),
    args_json   TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT '待确认'
                CHECK (status IN ('待确认', '已确认', '已拒绝')),
    created_by  INTEGER NOT NULL REFERENCES users(user_id),
    created_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    decided_at  TEXT,
    ticket_id   INTEGER REFERENCES tickets(ticket_id),
    CHECK (status = '待确认' OR decided_at IS NOT NULL),
    CHECK (status <> '已确认' OR ticket_id IS NOT NULL)
);

-- ---------------------------------------------------------------------------
-- 索引
-- ---------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_knowledge_alarm ON knowledge(alarm_code);
CREATE INDEX IF NOT EXISTS idx_devices_series  ON devices(series_code);
CREATE INDEX IF NOT EXISTS idx_tickets_device  ON tickets(device_id);
CREATE INDEX IF NOT EXISTS idx_tickets_alarm   ON tickets(alarm_code);
CREATE INDEX IF NOT EXISTS idx_tickets_status  ON tickets(status);
CREATE INDEX IF NOT EXISTS idx_events_ticket   ON ticket_events(ticket_id);
CREATE INDEX IF NOT EXISTS idx_actions_status  ON agent_actions(status);
