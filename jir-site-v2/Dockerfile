# Jir-Site v2 · U6：设备维修知识库 API 镜像
# 构建：docker compose build    启动：docker compose up -d
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HF_HOME=/app/hf \
    HF_ENDPOINT=https://hf-mirror.com \
    JIR_DB_PATH=/data/jir_v2.db \
    JIR_VEC_PATH=/data/knowledge_vectors.npz

WORKDIR /app

# 依赖层：先单独装 CPU 版 torch（v1 教训：重依赖先装，代码改动不触发重装）
# torch 走阿里云轮子镜像直装（download.pytorch.org 大陆直连不通，构建实测卡死 20 分钟）；
# 其余依赖走清华 PyPI 镜像，版本照 requirements.txt 钉死不变
COPY requirements.txt .
RUN pip install --no-cache-dir "https://mirrors.aliyun.com/pytorch-wheels/cpu/torch-2.14.0%2Bcpu-cp312-cp312-manylinux_2_28_x86_64.whl" \
 && pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt

# 构建期把 bge-small-zh 权重拉进镜像（HF_HOME=/app/hf），运行期不再下载：
# 演示现场没网也能跑——v1 部署翻车教训的直接应用
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('BAAI/bge-small-zh-v1.5')"

# 代码层
COPY api.py auth.py jir_db.py jir_embed.py ./
COPY schema.sql build_db.py import_seed.py seed_data.py seed_tickets.py ./

# 种子在构建期从源头现做（U8 起仓库不带二进制库文件，新鲜克隆即可复现）：
# import_seed 一条龙（库缺表会自动调 build_db 建表）→ 30 知识向量化落 /app/seed；
# entrypoint 首次启动再把 /app/seed 拷到 /data 卷，只增不覆盖
RUN mkdir -p /app/seed \
 && python import_seed.py --stage full \
 && JIR_DB_PATH=/app/jir_v2.db python -c "import jir_embed, pathlib; n = jir_embed.build_vectors(pathlib.Path('/app/seed/knowledge_vectors.npz')); print('vectors:', n)" \
 && cp jir_v2.db /app/seed/
COPY docker-entrypoint.sh /app/
RUN chmod +x /app/docker-entrypoint.sh

EXPOSE 8000
ENTRYPOINT ["/app/docker-entrypoint.sh"]
