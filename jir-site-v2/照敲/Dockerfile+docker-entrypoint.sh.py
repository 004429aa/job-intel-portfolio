"""Dockerfile"""
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HF_HOME=/app/hf \
    HF_ENDPOINT=https://hf-mirror.com \
    JIR_DB_PATH=/data/jir_v2.db \
    JIR_VEC_PATH=/data/knowledge_vectors.npz

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir "https://mirrors.aliyun.com/pytorch-wheels/cpu/torch-2.14.0%2Bcpu-cp312-cp312-manylinux_2_28_x86_64.whl" \
 && pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt

RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('BAAI/bge-small-zh-v1.5')"

# 代码层
COPY api.py auth.py jir_db.py jir_embed.py ./
COPY schema.sql build_db.py import_seed.py seed_data.py seed_tickets.py ./

COPY jir_v2.db knowledge_vectors.npz /app/seed/
COPY docker-entrypoint.sh /app/
RUN chmod +x /app/docker-entrypoint.sh

EXPOSE 8000
ENTRYPOINT ["/app/docker-entrypoint.sh"]

"""docker-entrypoint.sh"""
set -e
mkdir -p /data
[ -f /data/jir_v2.db ] || cp /app/seed/jir_v2.db /data/jir_v2.db
[ -f /data/knowledge_vectors.npz ] || cp /app/seed/knowledge_vectors.npz /data/knowledge_vectors.npz
exec uvicorn api:app --host 0.0.0.0 --port "${PORT:-8000}"