# Job Intel Portfolio

这个作品集包含岗位情报分析、深度学习、岗位情报站后端三个实践项目。岗位情报站采集了30条广深 AI 交叉岗位 JD，使用 DeepSeek 批量解析，并通过 pandas 完成统计和图表报告；NEU 钢面缺陷分类项目使用 PyTorch 从零训练 CNN，对六类缺陷进行分类。将输入分辨率从64提高到128、训练轮数从10增加到15后，准确率从60%多提升至约82%。

## 在线体验

Jir-Site 已双线部署上线：

- **托管平台版**（可直接访问）：
  - 首页（API 欢迎页）：https://job-intel-rag.app.workbuddy.host/?sharecode=PP7HFLNZRJ
  - 交互式文档（Swagger UI，可在网页上直接调试每个接口）：https://job-intel-rag.app.workbuddy.host/docs?sharecode=PP7HFLNZRJ
- **自有云服务器版**：部署在自购的腾讯云轻量服务器（Ubuntu 24.04）上，nginx 反向代理 + systemd 守护 + SSH 密钥登录/禁密码认证，完整运维过程见下方部署段。该实例私用，IP 不公开。

线上可用接口：`GET /jobs`（四参过滤）、`GET /jobs/{id}`、`GET /jobs/semantic`（语义检索）、`POST /jobs/ask`（RAG 问答）。

## 四个项目一览

| 项目 | 目录 | 技术栈 | 做了什么 |
|---|---|---|---|
| Jir-Py 岗位数据分析 | `jir-py/` | requests / pandas / matplotlib | 30条JD采集→DeepSeek解析→SQLite→统计图表→HTML报告 |
| Jir-DL 缺陷分类 | `jir-dl/` | PyTorch / CNN | NEU钢面缺陷6分类，U1-U10单元制学习，准确率约82% |
| Jir-Site 岗位情报API | `jir-site/` | FastAPI / BGE / DeepSeek | 四参过滤API→语义检索→RAG问答→pytest→云端部署 |
| Jir-Site v2 设备维修助手 | `jir-site-v2/` | FastAPI / SQLite / bge / Docker / 评测 | 报警知识库+幂等工单+Agent草稿确认，68测试+48题评测，容器一条命令 |

**Jir-Site 岗位情报站后端（FastAPI + RAG）**：开发了一套全链路的岗位情报 API 服务。底层用 Pandas 和 SQLite 搭建全量数据导入管道；中间层利用 BGE 模型将岗位 JD 向量化并存入本地 NPZ 库，实现毫秒级的语义检索（打破了传统关键词死板匹配的局限）；上层接入 DeepSeek API 实现 RAG 问答。核心亮点：设计了严格的 Prompt 防幻觉机制（带编号溯源、拒答无资料问题），并实现了 A/B 控制变量测试与边界防崩溃的全套 Pytest 单元测试。

部署是这个项目的最后一环，分两条线踩坑：

**托管平台线**：云沙箱启动命令不展开 `$PORT`（改用 Python 进程内读环境变量）；torch 在弱配沙箱加载超过健康检查60秒窗口（改为懒加载仍不行，最终把 BGE 模型导出为 ONNX，用 onnxruntime 推理，导入约1秒，与原模型输出对齐验证余弦相似度=1.000000）；数据库改用相对路径避免线上找不到文件。完整踩坑记录见 `jir-site线上版/README`。

**云服务器线（Linux运维）**：自购腾讯云轻量服务器手动部署——SSH 密钥登录并禁用密码认证（密码爆破失效）；FastAPI 交给 systemd 守护（kill 进程3秒自动拉活、开机自启实测验证）；nginx 反向代理统一走80端口，应用3000收回内网；journalctl 日志里可见上线15分钟即被扫描器探测 `GET /.env` 的完整记录；SSH 连续密码输错触发防暴力封禁，重启光猫换公网 IP 绕开。架构：浏览器 → nginx:80 → 127.0.0.1:3000 FastAPI（systemd） → SQLite/向量库/ONNX模型。

## 本地运行 Jir-Site

```bash
cd jir-site
pip install fastapi uvicorn numpy openai sentence-transformers pytest pandas openpyxl

# 1. 首次运行：建库+导入30条JD，再生成向量库
#    注意：jir_site_db.py 顶部配置区是本机绝对路径，需先改成你的目录
python jir_site_db.py             # 读 xlsx → SQLite（需 pandas）
python jir_site_embed.py          # BGE向量化 → jd_vectors.npz

# 2. 启动 API
python jir_site_api.py            # 默认 127.0.0.1:8000，浏览器开 /docs

# 3. 跑测试（20项，含真实LLM调用用例默认跳过）
pytest jir_site_test_api.py jir_site_test_ask.py

# 4. RAG 问答需要设置 DeepSeek key
setx DEEPSEEK_API_KEY <你的key>
```

注：向量库 `jd_vectors.npz` 和数据库 `情报站.db` 未随仓库提交（见 .gitignore），需先运行 `jir_site_db.py`（建库）和 `jir_site_embed.py`（向量化）生成。`jir-site线上版/` 是部署用的最小运行集，含模型本地化导出脚本与沙箱适配版代码（ONNX 推理版 API）。

## Jir-Site v2 设备维修助手（2026-12）

第二个后端项目，换了业务域、补齐了 v1 没有的三块：**账号鉴权、幂等工单、AI 辅助建单（草稿-确认两段式）**，并新增**评测体系**。报警知识摘录自 FANUC 0i-MF 维修说明书附录 A（逐条标注出处页码，原文/整理分列）；问答带 [编号] 引用、无资料拒答；工单用 request_no 幂等键（先查后插 + UNIQUE 双防线，算号落库同一事务）；模型只出草稿、落库唯一路径是 /agent/confirm（本人 token + 参数复验）。**68 个 pytest 全过；开发集 33 题实跑评测：检索命中 21/21、误拒答 0/21、生成层兜底拒答 6/6、场景 6/6**；实测挖出并修掉两个真 bug（Agent 端点无 key 500、entrypoint 端口被 env_file 注入改写）。`docker compose up -d` 一条命令起，权重烙进镜像离线可演示。项目 README 与方案一页纸见 `jir-site-v2/`。

## AI 参与程度（如实标注）

我主要参与岗位数据采集、脚本理解与调试，以及图表和报告核对；岗位项目的主体代码由 AI agent 编写。NEU 项目基于 agent 模板完成训练，我亲自调整参数并记录结果，网络结构并非原创设计。Jir-Site 项目约70%代码由 AI 生成，AI 负责基础 CRUD 路由、Pydantic 校验模型的拼装、SQL/向量检索的底层实现；我负责整体架构设计、业务逻辑串联、Prompt 的防幻觉调优、Windows 环境（国内镜像/文件占用）的踩坑与修复，以及控制变量测试方案的设计。部署环节：托管平台的 ONNX 迁移方案由 AI 提出，我完成导出脚本、对齐验证和部署实操；云服务器部署由 AI 设计单元和给步骤，SSH/systemd/nginx/防火墙全部命令由我亲手敲入并完成排障（防暴力封禁、换 IP 绕开）。目前岗位分析只有30条样本，适合展示流程和观察趋势；NEU 项目尚未使用预训练模型或数据增强，仍存在过拟合风险，结果还有改进空间。

Jir-Site v2 采用单元制协作：AI 负责各单元代码实现、验收核对与文档同步；我负责需求决策、逐单元学习重走（照敲核心模块、手绘链路图、设计并实跑改动测试、口述说人话验收），并保留了完整的过程账（各单元工时口径、验收挖出的问题、学习留档 `jir-site-v2/照敲/` 与 `jir-site-v2/docs/手绘图/`）。v2 的两个生产 bug 都是在我的改动测试/容器实测环节踩出来的，改进方向（报警码字面校验）也来自我对评测结果的判读。
