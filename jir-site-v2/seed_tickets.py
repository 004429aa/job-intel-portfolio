"""Jir-Site v2 · U1 模拟工单生成器

按 表结构设计.md 第 5 节的状态机生成工单与流转日志，用固定随机种子保证可复现。
状态流转依据（写进设计文档，不凭常识）：
  - 阿里云开发者社区《工单系统的工程实现：工单状态机、派单规则引擎与 SLA 计时》
    https://developer.aliyun.com/article/1768443
  - 中国设备管理协会 T/CAPE 10001—2017《设备管理体系 要求》7.7.4 维修过程管理、7.8.3 故障管理闭环

工单是模拟数据：只能证明"实现了设定的流程"，不能证明真实工厂就是这样运作。
"""

from __future__ import annotations

import hashlib
import random
import uuid
from datetime import datetime, timedelta

# 生成时可选的报警码权重：现场高频的排前面，稀有报警排后面
ALARM_WEIGHTS = [
    ("SV0410", 14), ("SV0430", 12), ("SV0401", 10), ("SV0436", 8),
    ("OT0500", 9), ("DS0307", 7), ("SP0754", 7), ("SV0445", 6),
    ("SV0460", 5), ("SV0411", 5), ("OT0506", 4), ("SP1220", 4),
    ("SV0409", 4), ("SV0431", 3), ("SV0432", 3), ("DS0300", 3),
    ("SV0446", 3), ("SP1226", 2), ("OT0502", 2), ("DS0306", 2),
    ("SV0407", 2), ("SP1221", 2), ("SP0740", 2), ("SV0417", 2),
    ("SV0438", 2), ("SV0301", 2), ("SV0307", 1), ("OH0700", 2),
    ("SV0404", 1), ("SV0437", 1),
]

# 故意留出的"知识库未收录"报警码：都是 0i-F 真实存在的报警，但本库只收 30 条，没收这几个，
# 用来测"现场报警码不在知识库里"的工单能不能存、能不能查，以及 U2 的拒答。
UNKNOWN_ALARMS = ["SV0453", "SV0454", "SV0458", "PW0001", "DS0608", "OH0701"]

AXES = ["X", "Y", "Z", "主轴"]

# 工单优先级：按报警类型给基线——停机/过热/断线类紧急，电池/超程类低，其余一般。
# 再加一点"报修人主观判断"的偏移（按 ticket_no+code 做稳定散列，不占随机种子，保证可复现）。
URGENT_ALARMS = {
    "SV0401", "SV0410", "SV0430", "SV0431", "SV0436", "SV0437",
    "SV0438", "SV0445", "SV0446", "SV0460", "OH0700", "SP1220",
}
LOW_ALARMS = {"DS0300", "DS0306", "DS0307", "OT0500", "OT0502", "OT0506"}
PRIORITY_LEVELS = ["紧急", "一般", "低"]

STATUS_PLAN = (
    [("已关闭", 62), ("待验收", 8), ("处理中", 12),
     ("已派单", 6), ("待派单", 8), ("已取消", 4)]
)

FAULT_TEMPLATES = {
    "SV": "{device} 加工中 {axis} 轴动作异常后停机，屏幕显示 {code}（{title}）。",
    "SP": "{device} 主轴转动时声音异常，屏幕显示 {code}（{title}）。",
    "OT": "{device} 移动 {axis} 轴时撞到限位，屏幕显示 {code}（{title}）。",
    "DS": "{device} 早上开机后屏幕显示 {code}（{title}），机床不能回参考点。",
    "OH": "{device} 连续加工两小时后屏幕显示 {code}（{title}）。",
}

ACTION_TAIL = {
    "已关闭": "处理后空运转确认正常，已通知操作工恢复生产。",
    "待验收": "已按排查步骤处理并试运行，等待操作工验收。",
}


def _statuses(total: int, rng: random.Random) -> list[str]:
    """按权重把 total 张工单分到各状态，打散顺序；每种状态至少 1 张。"""
    base = sum(weight for _, weight in STATUS_PLAN)
    quotas = {status: max(1, round(total * weight / base)) for status, weight in STATUS_PLAN}
    quotas["已关闭"] += total - sum(quotas.values())   # 差额记到最大的一类上
    bag: list[str] = []
    for status, n in quotas.items():
        bag.extend([status] * n)
    assert len(bag) == total, f"状态配额 {len(bag)} 与工单数 {total} 不一致"
    rng.shuffle(bag)
    return bag


def _pick_alarm(rng: random.Random, knowledge: dict) -> str:
    """按现场频率加权挑报警码，但只从本阶段知识库里有的码里挑。"""
    pairs = [(code, w) for code, w in ALARM_WEIGHTS if code in knowledge]
    if not pairs:                      # 知识库为空时的兜底，正常不会走到
        pairs = [(code, 1) for code in knowledge] or [("SV0410", 1)]
    codes = [code for code, _ in pairs]
    weights = [w for _, w in pairs]
    return rng.choices(codes, weights=weights, k=1)[0]


def priority_for(code: str, ticket_no: str) -> str:
    """按报警类型定优先级基线，再按 工单号+报警码 的稳定散列上下浮动一级。

    不用 rng：这样加字段不会改动已有工单的时间、处理措施和耗时，改动前后可以逐行对照。
    """
    if code in URGENT_ALARMS:
        base = 0
    elif code in LOW_ALARMS:
        base = 2
    else:
        base = 1
    roll = int(hashlib.sha1(f"{ticket_no}/{code}".encode("utf-8")).hexdigest()[:8], 16) % 100
    if roll < 20:
        base = max(0, base - 1)       # 上调一级：报修人觉得更急
    elif roll < 40:
        base = min(2, base + 1)       # 下调一级：报修人觉得不急
    return PRIORITY_LEVELS[base]


def build_tickets(devices, users, knowledge, actions, count: int, seed: int = 20261209):
    """返回 (tickets, events)。

    devices/users 是 dict 列表；knowledge 是 {报警码: 报警信息}；actions 是 {报警码: [处理措施, ...]}。
    """
    rng = random.Random(seed)
    engineers = [u for u in users if u["role"] == "维修工程师"]
    admins = [u for u in users if u["role"] == "设备科管理员"]
    statuses = _statuses(count, rng)

    # 约 8% 的工单使用知识库未收录的报警码：固定抽样，保证可复现，也保证小样本里至少 2 条
    unknown_idx = set(rng.sample(range(count), k=max(2, round(count * 0.08))))
    assert not (set(UNKNOWN_ALARMS) & set(knowledge)), "未收录报警码不能出现在知识库里"

    start = datetime(2026, 7, 1, 8, 0)
    end = datetime(2026, 12, 8, 18, 0)
    span_minutes = int((end - start).total_seconds() // 60)

    tickets: list[dict] = []
    events: list[dict] = []

    for i in range(count):
        status = statuses[i]
        ticket_no = f"WO-2026-{i + 1:04d}"
        request_no = str(uuid.uuid5(uuid.NAMESPACE_URL, f"jir-site-v2/ticket/{ticket_no}"))

        device = devices[i % len(devices)]
        reported = start + timedelta(minutes=rng.randrange(span_minutes))
        reported = reported.replace(minute=rng.choice([0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55]))

        # 现场报出来的报警码可能不在知识库里，这类工单同样要能存下来
        if i in unknown_idx:
            code = rng.choice(UNKNOWN_ALARMS)
        else:
            code = _pick_alarm(rng, knowledge)
        title = knowledge.get(code, "知识库未收录")
        if code in knowledge:
            family = code[:2]
            tpl = FAULT_TEMPLATES.get(family, FAULT_TEMPLATES["SV"])
            fault_desc = tpl.format(device=device["device_no"], axis=rng.choice(AXES),
                                    code=code, title=title)
        else:
            fault_desc = (f"{device['device_no']} 屏幕出现 {code}，现象与常见报警不同，"
                          f"现场无法判断处理方式，已上报设备科。")

        reporter = engineers[i % len(engineers)]
        handler = engineers[(i + 1) % len(engineers)]
        admin = admins[i % len(admins)]

        dispatched = reported + timedelta(minutes=rng.randrange(10, 150))
        accepted = dispatched + timedelta(minutes=rng.randrange(5, 90))
        submitted = accepted + timedelta(minutes=rng.randrange(20, 260))
        closed = submitted + timedelta(minutes=rng.randrange(10, 180))

        row = {
            "ticket_no": ticket_no,
            "request_no": request_no,
            "device_id": device["device_id"],
            "alarm_code": code,
            "fault_desc": fault_desc,
            "priority": priority_for(code, ticket_no),
            "status": status,
            "created_by": reporter["user_id"],
            "assigned_to": None,
            "reported_at": reported.strftime("%Y-%m-%d %H:%M:%S"),
            "accepted_at": None,
            "closed_at": None,
            "duration_min": None,
            "action_taken": None,
        }

        chain = [(None, "待派单", reporter, reported)]
        if status == "已取消":
            chain.append(("待派单", "已取消", admin, dispatched))
            row["assigned_to"] = None
        elif status == "待派单":
            pass
        else:
            row["assigned_to"] = handler["user_id"]
            chain.append(("待派单", "已派单", admin, dispatched))
            if status in ("处理中", "待验收", "已关闭"):
                row["accepted_at"] = accepted.strftime("%Y-%m-%d %H:%M:%S")
                chain.append(("已派单", "处理中", handler, accepted))
            if status in ("待验收", "已关闭"):
                row["action_taken"] = _action_text(actions, code) + ACTION_TAIL["待验收"]
                chain.append(("处理中", "待验收", handler, submitted))
            if status == "已关闭":
                row["closed_at"] = closed.strftime("%Y-%m-%d %H:%M:%S")
                row["duration_min"] = int((closed - accepted).total_seconds() // 60)
                row["action_taken"] = _action_text(actions, code) + ACTION_TAIL["已关闭"]
                chain.append(("待验收", "已关闭", reporter, closed))

        tickets.append(row)
        for from_status, to_status, operator, when in chain:
            events.append({
                "ticket_no": ticket_no,
                "from_status": from_status,
                "to_status": to_status,
                "operator_id": operator["user_id"],
                "event_at": when.strftime("%Y-%m-%d %H:%M:%S"),
                "note": None,
            })

    return tickets, events


def _action_text(actions: dict, code: str) -> str:
    """取该报警第一条处理措施，模拟维修工填的“处理措施”。"""
    steps = actions.get(code)
    if not steps:
        return "现场无法判断，已联系设备科与厂家支持。"
    return steps[0]
