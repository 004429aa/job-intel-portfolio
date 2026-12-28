"""Jir-Site v2 · U1 种子数据（静态部分）：设备系列、设备、用户、来源、知识条目。

知识条目的 报警信息 / 内容 逐字取自 FANUC Series 0i-MODEL F 维修说明书 B-64605CM/01
附录A 报警列表（厂商原版 PDF，页码见 sources.locator），不做改写；
原因/处理按手册内容与公开排查步骤整理，见 来源核对记录.md。
改数据只改这个文件，建库与导入逻辑不在这里。

【U2 硬前置：手册原文 vs 整理】
手册附录A 的报警表只有"信息 + 内容"两列，没有处置列。所以每条 cause/action 都要
标注出处（schema 里 knowledge_causes.cause_basis / action_basis，默认'整理'）：
- "manual_causes": [下标] —— 手册报警内容里自己列了原因的行（SV0417 的①~④、SV0460 的 1~3），
  对应 cause 标'手册原文'
- "manual_actions": [下标] —— 手册内容里直接写了处置动作的行（DS0300 回参考点、
  DS0306/DS0307 通电换电池），对应 action 标'手册原文'
其余一律'整理'。拿不准的都算'整理'，宁可标轻不标重。
"""

from __future__ import annotations

# 设备系列：本场景只做这一个系列
SERIES = [
    {
        "series_code": "0i-MF",
        "vendor": "FANUC",
        "family": "0i-Model F",
        "note": "加工中心用机型；0i-TF 为同系列车床用机型，同号报警的含义不默认相同",
    },
]

# 设备台账
DEVICES = [
    {"device_no": "MC-01", "name": "立式加工中心", "model": "VMC850", "workshop": "机加一车间", "commissioned_on": "2023-03-15"},
    {"device_no": "MC-02", "name": "立式加工中心", "model": "VMC850", "workshop": "机加一车间", "commissioned_on": "2023-05-20"},
    {"device_no": "MC-03", "name": "卧式加工中心", "model": "HMC630", "workshop": "机加二车间", "commissioned_on": "2022-11-08"},
    {"device_no": "MC-04", "name": "龙门加工中心", "model": "GMC1600", "workshop": "大件车间", "commissioned_on": "2021-09-01"},
    {"device_no": "MC-05", "name": "立式加工中心", "model": "VMC1160", "workshop": "轴类车间", "commissioned_on": "2024-01-10"},
    {"device_no": "MC-06", "name": "卧式加工中心", "model": "HMC500", "workshop": "轴类车间", "commissioned_on": "2024-04-18"},
]

# 用户：两种角色。password 仅存在于本文件（演示口令，入库存的是 pbkdf2 哈希，见 auth.py）。
# 这些是模拟账号的演示口令，不是真实系统口令；面试口径照实说。
USERS = [
    {"username": "eng_zhang", "display_name": "张伟", "role": "维修工程师", "password": "Wl@2026zhang"},
    {"username": "eng_li",    "display_name": "李强", "role": "维修工程师", "password": "Wl@2026li"},
    {"username": "eng_wang",  "display_name": "王敏", "role": "维修工程师", "password": "Wl@2026wang"},
    {"username": "mgr_chen",  "display_name": "陈磊", "role": "设备科管理员", "password": "Adm@2026chen"},
    {"username": "mgr_zhao",  "display_name": "赵红", "role": "设备科管理员", "password": "Adm@2026zhao"},
]

# 来源：一条知识挂一个来源；文档名 + 章节 + 可打开链接 + 实际核对日期
# 30 条知识都出自同一本手册 B-64605CM/01。本机只核到一个公开合集页（不是 FANUC 官方发布渠道，
# 官方购买/客户渠道见 来源核对记录.md），所以 30 条来源共用这个链接；精确位置仍看 locator 的页码。
MANUAL_URL = "https://gitcode.com/open-source-toolkit/340dd"

SOURCES = [
    {"source_key": "SRC_SV0401", "source_type": "厂商手册", "title": "FANUC Series 0i-MODEL F 维修说明书", "doc_no": "B-64605CM/01", "locator": "附录A 报警列表，第 584 页，SV0401 行", "url": MANUAL_URL, "checked_on": "2026-12-09", "note": "2026-12-09 按厂商原版 PDF 逐字摘录（共 674 页）；获取方式与核对记录见 来源核对记录.md"},
    {"source_key": "SRC_SV0404", "source_type": "厂商手册", "title": "FANUC Series 0i-MODEL F 维修说明书", "doc_no": "B-64605CM/01", "locator": "附录A 报警列表，第 584 页，SV0404 行", "url": MANUAL_URL, "checked_on": "2026-12-09", "note": "2026-12-09 按厂商原版 PDF 逐字摘录（共 674 页）；获取方式与核对记录见 来源核对记录.md"},
    {"source_key": "SRC_SV0407", "source_type": "厂商手册", "title": "FANUC Series 0i-MODEL F 维修说明书", "doc_no": "B-64605CM/01", "locator": "附录A 报警列表，第 584 页，SV0407 行", "url": MANUAL_URL, "checked_on": "2026-12-09", "note": "2026-12-09 按厂商原版 PDF 逐字摘录（共 674 页）；获取方式与核对记录见 来源核对记录.md"},
    {"source_key": "SRC_SV0409", "source_type": "厂商手册", "title": "FANUC Series 0i-MODEL F 维修说明书", "doc_no": "B-64605CM/01", "locator": "附录A 报警列表，第 584 页，SV0409 行", "url": MANUAL_URL, "checked_on": "2026-12-09", "note": "2026-12-09 按厂商原版 PDF 逐字摘录（共 674 页）；获取方式与核对记录见 来源核对记录.md"},
    {"source_key": "SRC_SV0410", "source_type": "厂商手册", "title": "FANUC Series 0i-MODEL F 维修说明书", "doc_no": "B-64605CM/01", "locator": "附录A 报警列表，第 584 页，SV0410 行", "url": MANUAL_URL, "checked_on": "2026-12-09", "note": "2026-12-09 按厂商原版 PDF 逐字摘录（共 674 页）；获取方式与核对记录见 来源核对记录.md"},
    {"source_key": "SRC_SV0411", "source_type": "厂商手册", "title": "FANUC Series 0i-MODEL F 维修说明书", "doc_no": "B-64605CM/01", "locator": "附录A 报警列表，第 584 页，SV0411 行", "url": MANUAL_URL, "checked_on": "2026-12-09", "note": "2026-12-09 按厂商原版 PDF 逐字摘录（共 674 页）；获取方式与核对记录见 来源核对记录.md"},
    {"source_key": "SRC_SV0417", "source_type": "厂商手册", "title": "FANUC Series 0i-MODEL F 维修说明书", "doc_no": "B-64605CM/01", "locator": "附录A 报警列表，第 584 页，SV0417 行", "url": MANUAL_URL, "checked_on": "2026-12-09", "note": "2026-12-09 按厂商原版 PDF 逐字摘录（共 674 页）；获取方式与核对记录见 来源核对记录.md"},
    {"source_key": "SRC_SV0430", "source_type": "厂商手册", "title": "FANUC Series 0i-MODEL F 维修说明书", "doc_no": "B-64605CM/01", "locator": "附录A 报警列表，第 584 页，SV0430 行", "url": MANUAL_URL, "checked_on": "2026-12-09", "note": "2026-12-09 按厂商原版 PDF 逐字摘录（共 674 页）；获取方式与核对记录见 来源核对记录.md"},
    {"source_key": "SRC_SV0431", "source_type": "厂商手册", "title": "FANUC Series 0i-MODEL F 维修说明书", "doc_no": "B-64605CM/01", "locator": "附录A 报警列表，第 585 页，SV0431 行", "url": MANUAL_URL, "checked_on": "2026-12-09", "note": "2026-12-09 按厂商原版 PDF 逐字摘录（共 674 页）；获取方式与核对记录见 来源核对记录.md"},
    {"source_key": "SRC_SV0432", "source_type": "厂商手册", "title": "FANUC Series 0i-MODEL F 维修说明书", "doc_no": "B-64605CM/01", "locator": "附录A 报警列表，第 585 页，SV0432 行", "url": MANUAL_URL, "checked_on": "2026-12-09", "note": "2026-12-09 按厂商原版 PDF 逐字摘录（共 674 页）；获取方式与核对记录见 来源核对记录.md"},
    {"source_key": "SRC_SV0436", "source_type": "厂商手册", "title": "FANUC Series 0i-MODEL F 维修说明书", "doc_no": "B-64605CM/01", "locator": "附录A 报警列表，第 585 页，SV0436 行", "url": MANUAL_URL, "checked_on": "2026-12-09", "note": "2026-12-09 按厂商原版 PDF 逐字摘录（共 674 页）；获取方式与核对记录见 来源核对记录.md"},
    {"source_key": "SRC_SV0437", "source_type": "厂商手册", "title": "FANUC Series 0i-MODEL F 维修说明书", "doc_no": "B-64605CM/01", "locator": "附录A 报警列表，第 585 页，SV0437 行", "url": MANUAL_URL, "checked_on": "2026-12-09", "note": "2026-12-09 按厂商原版 PDF 逐字摘录（共 674 页）；获取方式与核对记录见 来源核对记录.md"},
    {"source_key": "SRC_SV0438", "source_type": "厂商手册", "title": "FANUC Series 0i-MODEL F 维修说明书", "doc_no": "B-64605CM/01", "locator": "附录A 报警列表，第 585 页，SV0438 行", "url": MANUAL_URL, "checked_on": "2026-12-09", "note": "2026-12-09 按厂商原版 PDF 逐字摘录（共 674 页）；获取方式与核对记录见 来源核对记录.md"},
    {"source_key": "SRC_SV0445", "source_type": "厂商手册", "title": "FANUC Series 0i-MODEL F 维修说明书", "doc_no": "B-64605CM/01", "locator": "附录A 报警列表，第 585 页，SV0445 行", "url": MANUAL_URL, "checked_on": "2026-12-09", "note": "2026-12-09 按厂商原版 PDF 逐字摘录（共 674 页）；获取方式与核对记录见 来源核对记录.md"},
    {"source_key": "SRC_SV0446", "source_type": "厂商手册", "title": "FANUC Series 0i-MODEL F 维修说明书", "doc_no": "B-64605CM/01", "locator": "附录A 报警列表，第 585 页，SV0446 行", "url": MANUAL_URL, "checked_on": "2026-12-09", "note": "2026-12-09 按厂商原版 PDF 逐字摘录（共 674 页）；获取方式与核对记录见 来源核对记录.md"},
    {"source_key": "SRC_SV0460", "source_type": "厂商手册", "title": "FANUC Series 0i-MODEL F 维修说明书", "doc_no": "B-64605CM/01", "locator": "附录A 报警列表，第 585 页，SV0460 行", "url": MANUAL_URL, "checked_on": "2026-12-09", "note": "2026-12-09 按厂商原版 PDF 逐字摘录（共 674 页）；获取方式与核对记录见 来源核对记录.md"},
    {"source_key": "SRC_SV0301", "source_type": "厂商手册", "title": "FANUC Series 0i-MODEL F 维修说明书", "doc_no": "B-64605CM/01", "locator": "附录A 报警列表，第 583 页，SV0301 行", "url": MANUAL_URL, "checked_on": "2026-12-09", "note": "2026-12-09 按厂商原版 PDF 逐字摘录（共 674 页）；获取方式与核对记录见 来源核对记录.md"},
    {"source_key": "SRC_SV0307", "source_type": "厂商手册", "title": "FANUC Series 0i-MODEL F 维修说明书", "doc_no": "B-64605CM/01", "locator": "附录A 报警列表，第 583 页，SV0307 行", "url": MANUAL_URL, "checked_on": "2026-12-09", "note": "2026-12-09 按厂商原版 PDF 逐字摘录（共 674 页）；获取方式与核对记录见 来源核对记录.md"},
    {"source_key": "SRC_SP1220", "source_type": "厂商手册", "title": "FANUC Series 0i-MODEL F 维修说明书", "doc_no": "B-64605CM/01", "locator": "附录A 报警列表，第 590 页，SP1220 行", "url": MANUAL_URL, "checked_on": "2026-12-09", "note": "2026-12-09 按厂商原版 PDF 逐字摘录（共 674 页）；获取方式与核对记录见 来源核对记录.md"},
    {"source_key": "SRC_SP1221", "source_type": "厂商手册", "title": "FANUC Series 0i-MODEL F 维修说明书", "doc_no": "B-64605CM/01", "locator": "附录A 报警列表，第 590 页，SP1221 行", "url": MANUAL_URL, "checked_on": "2026-12-09", "note": "2026-12-09 按厂商原版 PDF 逐字摘录（共 674 页）；获取方式与核对记录见 来源核对记录.md"},
    {"source_key": "SRC_SP1226", "source_type": "厂商手册", "title": "FANUC Series 0i-MODEL F 维修说明书", "doc_no": "B-64605CM/01", "locator": "附录A 报警列表，第 590 页，SP1226 行", "url": MANUAL_URL, "checked_on": "2026-12-09", "note": "2026-12-09 按厂商原版 PDF 逐字摘录（共 674 页）；获取方式与核对记录见 来源核对记录.md"},
    {"source_key": "SRC_SP0740", "source_type": "厂商手册", "title": "FANUC Series 0i-MODEL F 维修说明书", "doc_no": "B-64605CM/01", "locator": "附录A 报警列表，第 590 页，SP0740 行", "url": MANUAL_URL, "checked_on": "2026-12-09", "note": "2026-12-09 按厂商原版 PDF 逐字摘录（共 674 页）；获取方式与核对记录见 来源核对记录.md"},
    {"source_key": "SRC_SP0754", "source_type": "厂商手册", "title": "FANUC Series 0i-MODEL F 维修说明书", "doc_no": "B-64605CM/01", "locator": "附录A 报警列表，第 590 页，SP0754 行", "url": MANUAL_URL, "checked_on": "2026-12-09", "note": "2026-12-09 按厂商原版 PDF 逐字摘录（共 674 页）；获取方式与核对记录见 来源核对记录.md"},
    {"source_key": "SRC_OT0500", "source_type": "厂商手册", "title": "FANUC Series 0i-MODEL F 维修说明书", "doc_no": "B-64605CM/01", "locator": "附录A 报警列表，第 587 页，OT0500 行", "url": MANUAL_URL, "checked_on": "2026-12-09", "note": "2026-12-09 按厂商原版 PDF 逐字摘录（共 674 页）；获取方式与核对记录见 来源核对记录.md"},
    {"source_key": "SRC_OT0502", "source_type": "厂商手册", "title": "FANUC Series 0i-MODEL F 维修说明书", "doc_no": "B-64605CM/01", "locator": "附录A 报警列表，第 587 页，OT0502 行", "url": MANUAL_URL, "checked_on": "2026-12-09", "note": "2026-12-09 按厂商原版 PDF 逐字摘录（共 674 页）；获取方式与核对记录见 来源核对记录.md"},
    {"source_key": "SRC_OT0506", "source_type": "厂商手册", "title": "FANUC Series 0i-MODEL F 维修说明书", "doc_no": "B-64605CM/01", "locator": "附录A 报警列表，第 587 页，OT0506 行", "url": MANUAL_URL, "checked_on": "2026-12-09", "note": "2026-12-09 按厂商原版 PDF 逐字摘录（共 674 页）；获取方式与核对记录见 来源核对记录.md"},
    {"source_key": "SRC_DS0300", "source_type": "厂商手册", "title": "FANUC Series 0i-MODEL F 维修说明书", "doc_no": "B-64605CM/01", "locator": "附录A 报警列表，第 594 页，DS0300 行", "url": MANUAL_URL, "checked_on": "2026-12-09", "note": "2026-12-09 按厂商原版 PDF 逐字摘录（共 674 页）；获取方式与核对记录见 来源核对记录.md"},
    {"source_key": "SRC_DS0306", "source_type": "厂商手册", "title": "FANUC Series 0i-MODEL F 维修说明书", "doc_no": "B-64605CM/01", "locator": "附录A 报警列表，第 594 页，DS0306 行", "url": MANUAL_URL, "checked_on": "2026-12-09", "note": "2026-12-09 按厂商原版 PDF 逐字摘录（共 674 页）；获取方式与核对记录见 来源核对记录.md"},
    {"source_key": "SRC_DS0307", "source_type": "厂商手册", "title": "FANUC Series 0i-MODEL F 维修说明书", "doc_no": "B-64605CM/01", "locator": "附录A 报警列表，第 594 页，DS0307 行", "url": MANUAL_URL, "checked_on": "2026-12-09", "note": "2026-12-09 按厂商原版 PDF 逐字摘录（共 674 页）；获取方式与核对记录见 来源核对记录.md"},
    {"source_key": "SRC_OH0700", "source_type": "厂商手册", "title": "FANUC Series 0i-MODEL F 维修说明书", "doc_no": "B-64605CM/01", "locator": "附录A 报警列表，第 592 页，OH0700 行", "url": MANUAL_URL, "checked_on": "2026-12-09", "note": "2026-12-09 按厂商原版 PDF 逐字摘录（共 674 页）；获取方式与核对记录见 来源核对记录.md"},
]

# 链接只是第三方合集页，不是厂商官方发布渠道 —— 写进 note，别把"能打开"当成"官方出处"
for _source in SOURCES:
    _source["note"] += "；链接为第三方合集页（非官方发布），仅用于自查定位"

# 知识条目：报警信息与内容逐字取自 B-64605CM/01 附录A；原因/处理见 causes
KNOWLEDGE = [
    {
        "alarm_code": "SV0401",
        "alarm_title": "伺服 V--就绪信号关闭",
        "alarm_desc": "位置控制的待用信号(PRDY)处在接通状态而速度控制的待用信号(VRDY)被断开。",
        "applies_to": "伺服轴，加工中心/车床通用",
        "source_key": "SRC_SV0401",
        "causes": [
            ("速度控制侧未准备好：放大器主接触器(MCC)未吸合，或急停(EMG)回路断开。",
             "查诊断 No.358，把数值转成二进制后按位 5~14 定位是哪一路放大器；检查 MCC 回路与急停链，排除后复位上电。"),
            ("放大器之间的信号电缆接触不良、插头松动或氧化。",
             "断电后重新插拔驱动器之间的信号电缆，检查插头有无氧化、断针。"),
            ("电源单元或伺服放大器本身故障。",
             "更换电源单元；仍报警则更换对应伺服放大器。"),
        ],
    },
    {
        "alarm_code": "SV0404",
        "alarm_title": "伺服 V--就绪信号通",
        "alarm_desc": "位置控制的待用信号(PRDY)处在断开状态而速度控制的待用信号(VRDY)被接通。",
        "applies_to": "伺服轴，加工中心/车床通用",
        "source_key": "SRC_SV0404",
        "causes": [
            ("位置控制就绪信号(PRDY)已断开，速度控制侧(VRDY)却仍接通，多为放大器侧信号异常或信号线短路。",
             "断电重新上电观察是否复现；检查放大器与 CNC 之间的信号电缆；复现则更换放大器。"),
        ],
    },
    {
        "alarm_code": "SV0407",
        "alarm_title": "误差过大",
        "alarm_desc": "同步轴的位置偏差值超出了设定值。（仅限同步控制中）",
        "applies_to": "同步控制轴，加工中心/车床通用",
        "source_key": "SRC_SV0407",
        "causes": [
            ("同步控制中，同步轴的位置偏差量超过设定值（仅在同步控制方式下有效）。",
             "检查同步控制两轴的机械连接与负载，确认从属轴没有卡滞；核对同步控制参数与两轴偏差值。"),
        ],
    },
    {
        "alarm_code": "SV0409",
        "alarm_title": "检测的转矩异常",
        "alarm_desc": "在伺服电机或者Cs 轴、主轴定位轴中检测出异常负载。不能通过RESET 来解除报警。",
        "applies_to": "伺服轴，加工中心/车床通用",
        "source_key": "SRC_SV0409",
        "causes": [
            ("伺服电机或 Cs 轴、主轴定位轴检测到异常负载，多为撞机、卡死或进给量过大。报警不能用 RESET 解除。",
             "停机检查刀具、工件与夹具是否干涉，手动盘轴确认机械是否卡死；确认切削条件，排除机械问题后重新上电。"),
            ("伺服参数设定不当，转矩判定过严或增益异常。",
             "核对伺服参数（与电机匹配的增益、转矩限制），必要时恢复备份参数。"),
            ("电机或驱动器硬件故障。",
             "更换伺服电机；仍报警则更换伺服驱动器。"),
        ],
    },
    {
        "alarm_code": "SV0410",
        "alarm_title": "停止时误差太大",
        "alarm_desc": "停止时的位置偏差值超过了参数(No.1829)中设定的值。",
        "applies_to": "伺服轴，加工中心/车床通用",
        "source_key": "SRC_SV0410",
        "causes": [
            ("机械卡死或负载突然增大，停止时位置偏差超过参数 No.1829 的设定值。",
             "手动/盘轴检查导轨、丝杠、轴承是否卡滞；清理铁屑并检查润滑。"),
            ("重力轴的抱闸未松开（24V 供电异常或抱闸故障）。",
             "测量抱闸 24VDC 供电，确认通电时抱闸正常打开。"),
            ("电机或伺服驱动器故障（机械脱开后仍报警）。",
             "脱开丝杠等机械连接单独驱动电机：正常则请机床厂(MTB)检查机械；仍报警则更换电机或伺服驱动器。"),
        ],
    },
    {
        "alarm_code": "SV0411",
        "alarm_title": "移动时误差太大",
        "alarm_desc": "移动中的位置偏差值比参数设定值大得多。",
        "applies_to": "伺服轴，加工中心/车床通用",
        "source_key": "SRC_SV0411",
        "causes": [
            ("移动中负载过大，位置偏差超过参数 No.1828 的设定值。",
             "降低进给倍率与切削量试运行；检查导轨润滑与机械阻力。"),
            ("机械卡死或抱闸未松开。",
             "盘轴检查卡滞；重力轴测量抱闸 24V 供电与释放状态。"),
            ("电机/驱动器故障或参数与电机不匹配。",
             "脱开机械单驱电机判断；仍报警更换电机或驱动器；按电机铭牌核对参数。"),
        ],
    },
    {
        "alarm_code": "SV0417",
        "alarm_title": "伺服非法 DGTL 参数",
        "alarm_desc": "数字伺服参数的设定值不正确。诊断数据(No.0203)#4=1 时，通过伺服软件检测出了参数非法。利用诊断数据(No.0352)来确定要因。诊断数据(No.0203#4)=0 时，通过CNC 软件检测出了参数非法。可能是因为下列原因所致。（见诊断数据(No.0280)）① 参数(No.2020)的电机型号中设定了指定范围外的数值。② 参数(No.2022)的电机旋转方向中尚未设定正确的数值(111 或－111)。③ 参数(No.2023)的电机每转的速度反馈脉冲数设定了0 以下的错误数值。④ 参数(No.2024)的电机每转的位置反馈脉冲数设定了0 以下的错误数值。",
        "applies_to": "伺服轴，加工中心/车床通用",
        "source_key": "SRC_SV0417",
        # 手册 SV0417 行的内容列自己列了原因①~④，第 1 条原因是它的浓缩 → '手册原文'
        "manual_causes": [0],
        "causes": [
            ("数字伺服参数的设定值非法（换电机、换驱动器、恢复参数后常见）。",
             "查诊断 No.203#4：=1 时看诊断 No.352 定位非法参数，=0 时看诊断 No.280；按电机铭牌改正参数后重新上电。"),
        ],
    },
    {
        "alarm_code": "SV0430",
        "alarm_title": "伺服电机过热",
        "alarm_desc": "伺服电机过热。",
        "applies_to": "伺服轴，加工中心/车床通用",
        "source_key": "SRC_SV0430",
        "causes": [
            ("切削负载过大或机械卡滞，电机长时间过载发热。",
             "停机自然降温；检查负载、导轨与丝杠阻力；改善切削条件。"),
            ("电机散热风扇损坏、风道堵塞。",
             "检查电机风扇与散热片，清理积尘，风扇损坏则更换。"),
            ("温度检测线路或编码器异常造成误报警。",
             "查诊断 No.308 的温度值与电机实际温度比对：显示过热而实际正常则更换电机。"),
        ],
    },
    {
        "alarm_code": "SV0431",
        "alarm_title": "变频器过载",
        "alarm_desc": "过热。",
        "applies_to": "共同电源/伺服放大器，加工中心/车床通用",
        "source_key": "SRC_SV0431",
        "causes": [
            ("共同电源或伺服放大器散热器积尘、风扇损坏，散热不良。",
             "断电清理散热器与风扇，更换损坏的风扇；确认电柜温度与通风。"),
            ("长时间重载切削、环境温度过高。",
             "降低持续负载；改善电柜通风或加装空调。"),
        ],
    },
    {
        "alarm_code": "SV0432",
        "alarm_title": "变频器控制电压低",
        "alarm_desc": "控制电源的电压下降。",
        "applies_to": "共同电源，加工中心/车床通用",
        "source_key": "SRC_SV0432",
        "causes": [
            ("外部控制电源电压下降（变压器、接触器、外部供电波动）。",
             "测量输入控制电源电压，检查变压器与电磁接触器，紧固端子。"),
            ("电源单元故障。",
             "外部供电正常仍报警，更换电源单元。"),
        ],
    },
    {
        "alarm_code": "SV0436",
        "alarm_title": "软过热继电器（OVC）",
        "alarm_desc": "数字伺服软件检测到软发热保护(OVC)。",
        "applies_to": "伺服轴，加工中心/车床通用",
        "source_key": "SRC_SV0436",
        "causes": [
            ("持续过流使软件热保护动作，多为负载过大或机械卡滞。",
             "查看负载表与电机电流，降低切削条件；盘轴检查卡滞。"),
            ("重力轴抱闸未完全打开，电机长期带闸运行。",
             "测量抱闸 24VDC，确认抱闸正常打开。"),
            ("电机故障。",
             "脱开机械单独试机，仍报警则更换电机。"),
        ],
    },
    {
        "alarm_code": "SV0437",
        "alarm_title": "变频器输入回路过电流",
        "alarm_desc": "过电流流入输入电路。",
        "applies_to": "共同电源，加工中心/车床通用",
        "source_key": "SRC_SV0437",
        "causes": [
            ("共同电源输入回路过电流，多为输入侧短路、整流模块或电源单元故障。",
             "断电检查输入电源与接线、测量绝缘；仍报警则更换电源单元。"),
        ],
    },
    {
        "alarm_code": "SV0438",
        "alarm_title": "逆变器电流异常",
        "alarm_desc": "电机电流过大。",
        "applies_to": "伺服放大器，加工中心/车床通用",
        "source_key": "SRC_SV0438",
        "causes": [
            ("电机动力线破损、对地短路。",
             "检查动力线绝缘与相间短路，破损则更换动力线。"),
            ("电机绕组绝缘下降。",
             "测量电机三相对地绝缘，不合格则更换电机。"),
            ("伺服放大器功率模块故障。",
             "线路与电机都正常时更换伺服驱动器。"),
        ],
    },
    {
        "alarm_code": "SV0445",
        "alarm_title": "软断线报警",
        "alarm_desc": "数字伺服软件检测到脉冲编码器断线。",
        "applies_to": "伺服轴，加工中心/车床通用",
        "source_key": "SRC_SV0445",
        "causes": [
            ("脉冲编码器反馈电缆断线或接触不良（软件检出）。",
             "检查反馈电缆插头与线缆，重新插紧；破损则更换电缆。"),
            ("编码器本身故障。",
             "内装式编码器随电机更换，外置式单独更换编码器。"),
        ],
    },
    {
        "alarm_code": "SV0446",
        "alarm_title": "硬断线报警",
        "alarm_desc": "通过硬件检测到内置脉冲编码器断线。",
        "applies_to": "伺服轴，加工中心/车床通用",
        "source_key": "SRC_SV0446",
        "causes": [
            ("内装脉冲编码器断线（硬件检出），多为电缆或插头问题。",
             "检查编码器电缆与插头，破损则更换电缆。"),
            ("编码器内部故障。",
             "更换编码器或电机。"),
        ],
    },
    {
        "alarm_code": "SV0460",
        "alarm_title": "FSSB断线",
        "alarm_desc": "FSSB 通信突然脱开。可能是因为下面的原因。1． FSSB 通信电缆脱开或断线。2． 放大器的电源突然切断。3． 放大器发出低压报警。",
        "applies_to": "FSSB 总线，加工中心/车床通用",
        "source_key": "SRC_SV0460",
        # 手册 SV0460 行的内容列自列原因 1~3：第 1 条（电缆）、第 2 条（电源/低压）
        # 是它的浓缩 → '手册原文'；第 3 条"光纤损坏"是整理补充 → 保持'整理'
        "manual_causes": [0, 1],
        "causes": [
            ("FSSB 通讯电缆脱开或断线。",
             "断电后检查 FSSB 光纤/电缆两端插接，清洁端面，避免过度弯折。"),
            ("放大器电源突然切断，或放大器报低压报警。",
             "检查放大器电源与低压报警，先排除电源问题。"),
            ("光纤/电缆损坏。",
             "更换 FSSB 光纤后重新上电。"),
        ],
    },
    {
        "alarm_code": "SV0301",
        "alarm_title": "APC报警：通讯错误",
        "alarm_desc": "由于A/B 相的绝对位置检测器的通讯错误，机械位置未能正确求得。（数据传输异常）绝对位置检测器、电缆或伺服接口模件可能存在缺陷。",
        "applies_to": "绝对位置检测器，加工中心/车床通用",
        "source_key": "SRC_SV0301",
        "causes": [
            ("绝对位置检测器通讯错误：反馈线接触不良。",
             "检查反馈线插接与破损，更换反馈线。"),
            ("伺服控制侧板通讯接口故障。",
             "更换伺服驱动器控制侧板。"),
            ("编码器故障。",
             "更换脉冲编码器。"),
        ],
    },
    {
        "alarm_code": "SV0307",
        "alarm_title": "APC报警：轴移动超差",
        "alarm_desc": "由于在通电时机床移动幅度较大，机床位置未能正确求得。",
        "applies_to": "绝对位置检测器，加工中心/车床通用",
        "source_key": "SRC_SV0307",
        "causes": [
            ("断电期间轴被移动，通电后机械位置无法正确求得。",
             "检查反馈线是否正常；重新执行回参考点。"),
            ("反馈线故障。",
             "更换反馈线。"),
        ],
    },
    {
        "alarm_code": "SP1220",
        "alarm_title": "无主轴放大器",
        "alarm_desc": "连接于串联主轴放大器的电缆断线，或者尚未连接好串联主轴放大器。",
        "applies_to": "串行主轴，加工中心/车床通用",
        "source_key": "SRC_SP1220",
        "causes": [
            ("连接串行主轴放大器的电缆断线，或未接好。",
             "检查主轴放大器通讯电缆的插接，重新插紧；破损则更换电缆。"),
            ("主轴放大器未上电或故障。",
             "确认主轴放大器电源与显示状态，故障则更换。"),
        ],
    },
    {
        "alarm_code": "SP1221",
        "alarm_title": "主轴电机号非法",
        "alarm_desc": "主轴号与电机号之间的对应关系不正确。",
        "applies_to": "串行主轴，加工中心/车床通用",
        "source_key": "SRC_SP1221",
        "causes": [
            ("主轴号与电机号对应关系不正确，参数中的主轴电机代码与实际电机不符。",
             "核对主轴参数中的电机代码与实际电机铭牌，改正后重新上电。"),
        ],
    },
    {
        "alarm_code": "SP1226",
        "alarm_title": "格式错误 （串行主轴）",
        "alarm_desc": "在CNC 与串联主轴放大器之间的通信中发生了成帧误差。",
        "applies_to": "串行主轴，加工中心/车床通用",
        "source_key": "SRC_SP1226",
        "causes": [
            ("CNC 与串行主轴放大器通讯中发生格式错误，多为电缆或干扰。",
             "检查通讯电缆屏蔽与接地，更换电缆；排除附近干扰源。"),
            ("主轴放大器侧通讯电路故障。",
             "更换主轴放大器。"),
        ],
    },
    {
        "alarm_code": "SP0740",
        "alarm_title": "刚性攻丝报警 : 超差",
        "alarm_desc": "在刚性攻丝期间，主轴停止中的位置偏差值超出了设定值。",
        "applies_to": "串行主轴·刚性攻丝，加工中心/车床通用",
        "source_key": "SRC_SP0740",
        "causes": [
            ("刚性攻丝期间主轴停止中的位置偏差超出设定值，多为底孔偏小、丝锥钝或螺距指令不符。",
             "核对底孔尺寸与丝锥状态；确认 F = 螺距 × 转速 与主轴转速匹配；降低攻丝速度重试。"),
        ],
    },
    {
        "alarm_code": "SP0754",
        "alarm_title": "异常负载检出",
        "alarm_desc": "主轴电机检测出异常负载。报警可以通过RESET 来解除。",
        "applies_to": "串行主轴，加工中心/车床通用",
        "source_key": "SRC_SP0754",
        "causes": [
            ("主轴电机检测到异常负载，多为刀具磨损、切削量过大或刀具卡住。报警可用 RESET 解除。",
             "检查刀具与切削条件，减小进给或切深；解除后先空运转确认。"),
            ("主轴机械部分异常（轴承、拉刀机构）。",
             "手动盘主轴确认阻力，异常则检查主轴机械与拉刀机构。"),
        ],
    },
    {
        "alarm_code": "OT0500",
        "alarm_title": "正向超程 (软限位 1)",
        "alarm_desc": "超出了正端的存储行程检查1。",
        "applies_to": "超程报警，加工中心/车床通用",
        "source_key": "SRC_OT0500",
        "causes": [
            ("程序或手动指令使轴超出正端存储行程检测 1 的软限位。",
             "改为手动/手轮向负方向退出超程区，再按 RESET 解除。"),
            ("工件坐标系(G54~G59)或刀具长度补偿设错，导致指令位置超出行程。",
             "核对工件坐标系与刀补值，改正后重新运行。"),
        ],
    },
    {
        "alarm_code": "OT0502",
        "alarm_title": "正向超程 (软限位 2)",
        "alarm_desc": "超出了正端的存储行程检查2。或者在卡盘尾架隔板中，正向移动中进入了禁止区。",
        "applies_to": "超程报警；屏障条目仅车床(T 系列)适用",
        "source_key": "SRC_OT0502",
        "causes": [
            ("超出正端存储行程检测 2（第二组软限位）。",
             "手动向负方向退出超程区，按 RESET 解除；检查是否误用了第二组行程限位参数。"),
            ("车床正向移动进入卡盘/尾架屏障的禁止区。",
             "手动退出禁止区；核对卡盘屏障参数与程序坐标。"),
        ],
    },
    {
        "alarm_code": "OT0506",
        "alarm_title": "正向超程 (硬限位)",
        "alarm_desc": "启用了正端的行程极限开关。机床到达行程终点时发出报警。发出此报警时，若是自动运行，所有轴的进给都会停止。若是手动运行，仅发出报警的轴停止进给。",
        "applies_to": "超程报警，加工中心/车床通用",
        "source_key": "SRC_OT0506",
        "causes": [
            ("轴向正端硬限位（行程极限开关）被压下，机床已到行程终点。",
             "按住面板上的超程解除按钮，同时向负方向手动退出，再按 RESET。"),
            ("行程开关动作位置变动或线路故障。",
             "检查行程开关动作与接线，调整挡块位置。"),
        ],
    },
    {
        "alarm_code": "DS0300",
        "alarm_title": "APC报警：须回参考点",
        "alarm_desc": "需要进行绝对位置检测器的原点设定（参考点与绝对位置检测器的计数器值之间的对应关系）。请执行返回参考点操作。本报警在某些情况下会与其他报警同时发生。这种情况下请通过其他报警采取对策。",
        "applies_to": "绝对位置检测器，加工中心/车床通用",
        "source_key": "SRC_DS0300",
        # 手册 DS0300 行内容列直接写"请执行返回参考点操作" → action 标'手册原文'
        "manual_actions": [0],
        "causes": [
            ("绝对位置检测器与参考点的对应关系丢失（换电池、长时间断电、编码器更换后）。",
             "逐轴执行返回参考点操作；若与其他报警同时出现，先处理其他报警。"),
        ],
    },
    {
        "alarm_code": "DS0306",
        "alarm_title": "APC报警：电池电压 0",
        "alarm_desc": "绝对位置检测器的电池电压已经下降到不能保持数据的低位。或者脉冲编码器第一次通电。可能是由于电池或电缆的故障所致。请在接通机床电源的状态更换电池。",
        "applies_to": "绝对位置检测器，加工中心/车床通用",
        "source_key": "SRC_DS0306",
        # 手册 DS0306 行内容列写"请在接通机床电源的状态更换电池" → 第 1 条 action '手册原文'
        "manual_actions": [0],
        "causes": [
            ("绝对位置电池电压已低到无法保持数据。",
             "在机床通电状态下更换电池；随后重新回参考点并核对工件坐标。"),
            ("电池或电缆故障导致反复出现。",
             "检查电池盒与电缆，更换电池与电缆。"),
        ],
    },
    {
        "alarm_code": "DS0307",
        "alarm_title": "APC报警：电池电压低 1",
        "alarm_desc": "绝对位置检测器的电池电压下降到更换水准。请在接通机床电源的状态更换电池。",
        "applies_to": "绝对位置检测器，加工中心/车床通用",
        "source_key": "SRC_DS0307",
        # 手册 DS0307 行内容列写"请在接通机床电源的状态更换电池" → action 标'手册原文'
        "manual_actions": [0],
        "causes": [
            ("绝对位置电池电压下降到更换水准（正常寿命约 1~2 年）。",
             "在通电状态下更换电池，避免拆下电池时丢失机床位置。"),
        ],
    },
    {
        "alarm_code": "OH0700",
        "alarm_title": "控制器过热",
        "alarm_desc": "CNC 机柜过热。",
        "applies_to": "CNC 机柜，加工中心/车床通用",
        "source_key": "SRC_OH0700",
        "causes": [
            ("CNC 机柜温度过高：柜内风扇/空调停转、滤网堵塞、柜门未关。",
             "检查机柜风扇/空调与滤网，清洁或更换；确认柜门关闭并测量柜内温度。"),
        ],
    },
]
