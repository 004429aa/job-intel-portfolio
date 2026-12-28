"""Jir-Site v2 · U2 向量库：知识条目语义检索。

职责：
1. build：把 knowledge 表 30 条拼成检索文本 → bge-small-zh 向量化 → 存 knowledge_vectors.npz；
2. search：查询文本 → 向量 → 余弦相似度（归一化后等价点乘）→ top_k 命中。

v1 已知问题的修法（启动包第八节）：
- 模型懒加载：import 本模块不加载模型，第一次 encode 才加载；
- 向量文件缓存：按"路径 + mtime"缓存，只在文件变化时重新读，不是每个请求读一次。

用法：
    python jir_embed.py                 # 重建向量库 + 3 条检索自检
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

import numpy as np

# HF 镜像必须放在导入 sentence_transformers 之前
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")

import jir_db

HERE = Path(__file__).resolve().parent
# U6：同 jir_db.DB_PATH，环境变量可覆盖；不设则维持原位
VEC_PATH = Path(os.environ.get("JIR_VEC_PATH", str(HERE / "knowledge_vectors.npz")))
MODEL_NAME = "BAAI/bge-small-zh-v1.5"

# FastAPI 同步端点跑在线程池里：模型加载、npz 读缓存都要持锁，
# 否则两个并发请求同时首调会重复加载模型（双倍内存）、读缓存有竞态
_lock = threading.Lock()
_model = None
# (路径, mtime, 向量数据)：路径或文件内容变了就重读（测试换 npz 也走这里）
_vec_cache: tuple[Path, float, dict] | None = None


def get_model():
    """懒加载：第一次调用才真正加载模型（v1 是模块加载时就加载）。"""
    global _model
    if _model is None:
        with _lock:
            if _model is None:      # 双重检查：等锁期间可能已被别的线程加载
                from sentence_transformers import SentenceTransformer
                _model = SentenceTransformer(MODEL_NAME)
    return _model


def build_vectors(vec_path: Path = VEC_PATH) -> int:
    """重建向量库，返回条数。"""
    items = jir_db.load_knowledge_for_embedding()
    if not items:
        raise SystemExit("知识表是空的，先运行 build_db.py 和 import_seed.py")
    texts = [it["text"] for it in items]
    vectors = get_model().encode(texts, normalize_embeddings=True)
    np.savez(vec_path,
             ids=np.array([it["id"] for it in items]),
             vectors=np.asarray(vectors, dtype=np.float32))
    print(f"已向量化 {len(items)} 条知识 → {vec_path.name}（维度 {vectors.shape[1]}）")
    return len(items)


def load_vectors(vec_path: Path = VEC_PATH) -> dict:
    """读向量文件，带 mtime 缓存：文件没变就不重读。"""
    global _vec_cache
    path = Path(vec_path)
    if not path.exists():
        raise FileNotFoundError(
            f"向量文件不存在：{path}。先运行 python jir_embed.py 生成向量库")
    with _lock:
        mtime = path.stat().st_mtime
        if _vec_cache is None or _vec_cache[0] != path or _vec_cache[1] != mtime:
            data = np.load(path)
            _vec_cache = (path, mtime, {"ids": data["ids"], "vectors": data["vectors"]})
        return _vec_cache[2]


def semantic_search(query_text: str, top_k: int = 5,
                    score_threshold: float = 0.0,
                    vec_path: Path = VEC_PATH) -> list[dict]:
    """语义检索：返回 [{id, score}]，按相似度降序，低于阈值的丢弃。"""
    data = load_vectors(vec_path)
    q_vec = get_model().encode([query_text], normalize_embeddings=True)[0]
    scores = data["vectors"] @ q_vec
    order = np.argsort(-scores)[:top_k]
    return [{"id": int(data["ids"][i]), "score": round(float(scores[i]), 4)}
            for i in order if float(scores[i]) >= score_threshold]


def _self_check() -> None:
    """自检：两条相关查询 + 一条无关查询，看分数能不能拉开。"""
    for q in ("伺服电机过热是什么原因，怎么处理", "绝对位置检测器的电池没电了",
              "今天食堂中午吃什么"):
        hits = semantic_search(q, top_k=3)
        print(f"\n查询：{q}")
        for h in hits:
            print(f"  knowledge_id={h['id']}  score={h['score']}")


if __name__ == "__main__":
    build_vectors()
    _self_check()
