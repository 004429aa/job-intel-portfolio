#!/bin/sh
# 首次启动把种子库拷进 /data 卷；卷里已有数据（重启/重建容器）则原样保留，
# 演示期间确认建的工单不会因为容器重建而丢
set -e
mkdir -p /data
[ -f /data/jir_v2.db ] || cp /app/seed/jir_v2.db /data/jir_v2.db
[ -f /data/knowledge_vectors.npz ] || cp /app/seed/knowledge_vectors.npz /data/knowledge_vectors.npz
# 容器内端口写死 8000（镜像契约，compose 的 target 固定 8000）。
# 不能用 ${PORT:-8000}：env_file 会把 .env 的所有变量注入容器，PORT 一旦
# 设置，容器内 uvicorn 就挪到 9000，而端口映射还指向 8000 → 服务不通。
# uu 的改动测试 a（2026-12-27）实测踩中这个坑，日志可见 uvicorn 跑在 9000。
exec uvicorn api:app --host 0.0.0.0 --port 8000
