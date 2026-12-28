# Jir-Site v2 —— 数控机床报警知识库与维修工单助手

一个面向制造业设备维修场景的 AI 应用后端：以 FANUC Series 0i-MODEL F 报警处理知识为底座，
提供**带引用的语义问答、账号鉴权、幂等工单、AI 辅助建单（草稿-确认两段式）**，并配有
**自动化测试基线与可复现的评测体系**。

- 技术栈：Python 3.12 / FastAPI / SQLite / sentence-transformers（bge-small-zh）/ Docker Compose
- 测试：74 个 pytest 用例，`pytest -q` 一条命令全过
- 评测：开发集 33 题 + 保留集 15 题，指标实跑得出（见下）
- 演示：`docker compose up -d` 一条命令启动，容器内自带模型权重与种子数据，离线可跑

## 背景

数控机床报警处理依赖厚重的维修手册，一线排查靠老师傅经验。本项目把某系列机床的报警知识
（报警含义、常见原因、处理方法、出处页码）结构化入库，再在其上叠加问答与工单流程，
让"报了这个警怎么办"变成一句自然语言查询，让报修-建单-留痕变成带防呆的接口。

## 五层能力

| 层 | 能力 | 关键设计 |
|---|---|---|
| 知识库 | 30 条报警知识、60 条原因/处理，逐条标注出处页码与"手册原文/整理" | 来源与转抄内容分列，不冒充原文 |
| 语义问答 | `POST /knowledge/ask`：向量检索 + LLM 生成，回答带 [编号] 引用 | 相似度不足时拒答，生成层兜底"资料没有就明说"，零编造 |
| 登录鉴权 | pbkdf2 慢哈希 + 手写 HS256 JWT，两角色权限矩阵 | 鉴权以数据库当前状态为准，停用账号令牌即刻失效 |
| 幂等工单 | request_no 幂等键：先查后插 + UNIQUE 双防线 | 算号与落库同事务（BEGIN IMMEDIATE），并发不撞号 |
| AI 建单 | Agent 工具调用，模型只出草稿 | 落库唯一路径是 /agent/confirm：本人 token + 参数复验 + 草稿留痕 |

## 架构

```
客户端
  │ Bearer token
  ▼
FastAPI (api.py)
  ├─ /knowledge/*  ── jir_embed.py ── bge-small-zh ── knowledge_vectors.npz
  │        │ ask: 检索 → 阈值 → LLM(DeepSeek) → [编号]引用
  ├─ /auth/login / /users/* ── auth.py (pbkdf2 + JWT)
  ├─ /tickets* ── jir_db.py (run_in_transaction: BEGIN IMMEDIATE + 幂等)
  └─ /agent/chat + /agent/confirm ── agent_actions 草稿留痕表
                    │
SQLite (9 表：knowledge / knowledge_causes / tickets / ticket_events
        / sources / users / devices / device_series / agent_actions)
```

## 快速开始

### Docker（推荐）

```bash
cp .env.example .env        # 填入 DEEPSEEK_API_KEY（Agent 对话需要；其余功能无需 key）
docker compose up -d        # 5 秒 healthy，http://localhost:8000
curl http://localhost:8000/health
```

数据落在具名卷 `jir-site-v2_jir-data`：容器删除/重建工单不丢；`docker compose down -v` 才会清空。

### 本地运行

```bash
pip install -r requirements.txt
python import_seed.py --stage full   # 一条龙：建库（9 表）+ 导入 30 知识/5 用户/100 工单
python -c "import jir_embed; jir_embed.build_vectors()"   # 生成向量库（首次下载 bge 权重）
uvicorn api:app --port 8000
```

## 演示账号（模拟数据）

| 账号 | 角色 | 口令 |
|---|---|---|
| mgr_chen / mgr_zhao | 设备科管理员 | Adm@2026chen / Adm@2026zhao |
| eng_zhang / eng_li / eng_wang | 维修工程师 | Wl@2026zhang / li / wang |

## 测试

```bash
pytest -q                   # 74 passed
```

覆盖：库约束与幂等、权限矩阵（401/403/停用/防枚举）、接口失败回滚、Agent 参数校验与
确认流程、环境变量覆盖/恢复、Docker 接线静态检查，以及评测集完整性与保留集门禁。
其中两个回归来自容器实测踩出的真 bug：Agent 端点无 key 时 503 而非 500；entrypoint
端口被 env_file 注入改写导致映射错位。

## 评测（eval/）

半自动评测器：qa 类调真实 LLM，场景类跑 HTTP，工具类注入非法参数；全程只读临时副本，
不碰交付库。开发集 33 题实跑结果：

| 指标 | 结果 | 说明 |
|---|---|---|
| 检索命中 | 21/21 | 期望报警码出现在 sources |
| 误拒答 | 0/21 | 应答的都答了 |
| 拒答·检索层 | 1/6 | 相似度阈值拦不住近码库外题（底噪 0.55-0.80） |
| 拒答·最终行为 | **6/6** | 生成层兜底：明确说资料没有，零编造 |
| 场景（权限/参数/重复/失败） | 6/6 | 状态码 + 工单数相对口径 |
| 回答正确率 / 引用支持率 / 前提纠错 | 27/27、21/21、6/6 | 人工判分：27/27 覆盖 qa 类全部 27 题（21 应答 + 6 拒答，正确拒答计入）；21/21 为应答题引用支持；6/6 为错误前提题前提纠错 |

关键结论：**检索层拒答在近码场景失效，生成层兜底有效**——阈值上调到 0.85 实测误拒 20/21，
不存在两全的检索层阈值；改进首选报警码字面校验。保留集 15 题带 `--confirm-holdout` 门禁，
调试期不可跑（防评测集污染）。

## 目录

```
api.py / auth.py / jir_db.py / jir_embed.py    # 服务端四件
schema.sql / build_db.py / import_seed.py / seed_data.py / seed_tickets.py   # 库与种子
test_u1~u8.py / pytest.ini                     # 测试基线
eval/                                          # 评测集 + 评测器 + 报告
Dockerfile / docker-compose.yml / docker-entrypoint.sh / requirements.txt / .env.example
docs/方案一页纸.md                              # 项目一页纸
docs/手绘图/                                   # 学习期手绘链路图（验收材料）
照敲/                                          # 学习重走手敲留档
```

## 数据来源与边界

- 报警知识出自《FANUC Series 0i-MODEL F 维修说明书》（B-64605CM/01）附录 A 报警列表
  （p.583-600），本仓库仅收录逐条对照后的摘录并标注出处，**手册版权归 FANUC 所有，
  不随仓库二次分发**；"手册原文/整理"两列分列，整理内容为转抄归纳。
- 工单/设备/用户均为模拟数据，仅用于演示流程。

## 开发方式说明

本项目为学习型作品集项目：代码在 AI 辅助下完成，开发者逐单元进行学习重走
（照敲核心模块、手绘链路图、改动测试、口述验收），单元级工时与验收记录见各任务单。
