"""Jir-Site v2 · U2 自动化测试

覆盖启动包 U2 验收口径：
- 问答返回带来源编号（sources 带 locator，prompt 里带 [编号]）；
- 问知识库里没有的内容会明确拒答（检索不过阈值 → 不调 LLM 直接拒答）；
- U2 硬前置：knowledge_causes 的"手册原文 vs 整理"标注完整且符合 seed_data 的清单。

LLM 不打进测试：ask_llm 被 monkeypatch（命中场景返回预设答案，断言收到的 prompt）。
embedding 模型是真的（session 级加载一次），检索分数断言用的就是真实向量。

运行：cd Jir-Site-v2 && python -m pytest -q
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import api
import import_seed
import jir_db
import jir_embed

HERE = Path(__file__).resolve().parent


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    """临时库 + 临时向量文件 + 真实 embedding 模型，整个模块共用一份。"""
    tmp = tmp_path_factory.mktemp("u2")
    db_path = tmp / "jir_test.db"
    vec_path = tmp / "knowledge_vectors.npz"

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript((HERE / "schema.sql").read_text(encoding="utf-8"))
    import_seed.import_all(conn, "full")
    conn.commit()
    conn.close()

    # 把 jir_db 指到临时库，再按临时库内容建向量
    jir_db.DB_PATH = db_path
    jir_db.reset_conn()
    n = jir_embed.build_vectors(vec_path=vec_path)
    assert n == 30

    # 把 api 用到的两个模块级路径换成临时的（api 调用时取值，这里换才生效）
    jir_embed.VEC_PATH = vec_path

    with TestClient(api.app) as c:
        yield c

    jir_db.reset_conn()


# ---------------------------------------------------------------------------
# 1. 骨架端点：根路径和健康检查（v1 教训：根路径没注册 → Not Found 像挂了）
# ---------------------------------------------------------------------------
def test_root_and_health(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "endpoints" in r.json()

    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["knowledge_count"] == 30


# ---------------------------------------------------------------------------
# 2. 精确查询：报警码 → 知识+原因+来源；没收录的 → 404
# ---------------------------------------------------------------------------
def test_exact_lookup_and_404(client):
    r = client.get("/knowledge/SV0410")
    assert r.status_code == 200
    body = r.json()
    assert body["alarm_title"] == "停止时误差太大"
    assert body["causes"], "SV0410 必须带原因/处理"
    assert body["causes"][0]["cause_basis"] in ("手册原文", "整理")
    assert "第 584 页" in body["source"]["locator"], "来源要能定位到手册页码"

    r = client.get("/knowledge/SV9999")
    assert r.status_code == 404
    assert "未收录" in r.json()["detail"]


# ---------------------------------------------------------------------------
# 3. 语义检索：相关查询命中正确条目；top_k 生效
# ---------------------------------------------------------------------------
def test_semantic_search_relevant(client):
    r = client.get("/knowledge/search",
                   params={"query": "伺服电机过热是什么原因，怎么处理", "top_k": 3})
    assert r.status_code == 200
    body = r.json()
    assert body["count"] >= 1
    top = body["hits"][0]
    assert top["alarm_code"] == "SV0430", f"伺服电机过热应命中 SV0430，实际 {top['alarm_code']}"
    assert top["score"] >= 0.5
    assert "附录A" in top["source"]["locator"]


def test_semantic_search_top_k(client):
    r = client.get("/knowledge/search",
                   params={"query": "伺服电机过热怎么处理", "top_k": 1})
    assert r.json()["count"] == 1


# ---------------------------------------------------------------------------
# 4. 检索拒答：无关内容过不了阈值 → 0 命中
# ---------------------------------------------------------------------------
def test_semantic_search_out_of_scope(client):
    r = client.get("/knowledge/search",
                   params={"query": "如何用Python写爬虫", "score_threshold": 0.5})
    assert r.status_code == 200
    assert r.json()["count"] == 0, "无关查询不应有命中（阈值 0.5）"


# ---------------------------------------------------------------------------
# 5. 问答拒答：不过阈值时不调 LLM（ask_llm 若被调用即失败）
# ---------------------------------------------------------------------------
def test_ask_refusal_without_llm(client, monkeypatch):
    def _boom(messages):
        raise AssertionError("检索没命中时不应该调 LLM")
    monkeypatch.setattr(api, "ask_llm", _boom)

    r = client.post("/knowledge/ask", json={"question": "怎么用Python写爬虫"})
    assert r.status_code == 200
    body = r.json()
    assert body["answer_type"] == "refusal"
    assert body["sources"] == []
    assert "未收录" in body["answer"]


# ---------------------------------------------------------------------------
# 6. 问答命中：返回带来源编号；prompt 里有 [编号]、页码、整理标注
# ---------------------------------------------------------------------------
def test_ask_answered_with_citation(client, monkeypatch):
    captured = {}

    def fake_llm(messages):
        captured["prompt"] = messages
        return "根据[8]，SV0430 伺服电机过热：原因是负载过大或风扇损坏，"
    monkeypatch.setattr(api, "ask_llm", fake_llm)
    canned = "根据[8]，SV0430 伺服电机过热：原因是负载过大或风扇损坏，"

    r = client.post("/knowledge/ask", json={"question": "伺服电机过热怎么处理"})
    assert r.status_code == 200
    body = r.json()
    assert body["answer_type"] == "answered"
    assert body["answer"] == canned
    assert body["sources"], "命中回答必须带 sources"
    assert body["sources"][0]["alarm_code"] == "SV0430"
    assert body["sources"][0]["source"]["locator"], "引用要能追到手册页码"

    material = captured["prompt"][1]["content"]
    assert "[8]" in material, "喂给模型的资料必须带编号，回答才有的引用"
    assert "第 584 页" in material or "584" in material, "资料要带手册页码"
    assert "（整理）" in material, "整理内容必须在资料里标出来，模型才能如实转述"
    assert "手册原文" in captured["prompt"][0]["content"] or "整理" in \
        captured["prompt"][0]["content"], "system 提示词要交代标注规则"


# ---------------------------------------------------------------------------
# 7. 问答有命中但没配 key → 503；key 缺失不能悄悄吞掉
# ---------------------------------------------------------------------------
def test_ask_requires_api_key(client, monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.setattr(api, "ask_llm",
                        lambda m: (_ for _ in ()).throw(AssertionError("没 key 不该调 LLM")))
    r = client.post("/knowledge/ask", json={"question": "伺服电机过热怎么处理"})
    assert r.status_code == 503
    assert "DEEPSEEK_API_KEY" in r.json()["detail"]


# ---------------------------------------------------------------------------
# 8. U2 硬前置：手册原文 vs 整理 的标注在临时库和交付库都成立
# ---------------------------------------------------------------------------
def test_cause_basis_marking(client):
    conn = sqlite3.connect(jir_db.DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """SELECT k.alarm_code, c.cause_no, c.cause_basis, c.action_basis
               FROM knowledge_causes c JOIN knowledge k ON k.knowledge_id = c.knowledge_id"""
        ).fetchall()
        assert len(rows) == 60
        valid = {"手册原文", "整理"}
        assert all(r["cause_basis"] in valid and r["action_basis"] in valid for r in rows)

        manual_causes = {(r["alarm_code"], r["cause_no"]) for r in rows
                         if r["cause_basis"] == "手册原文"}
        manual_actions = {(r["alarm_code"], r["cause_no"]) for r in rows
                          if r["action_basis"] == "手册原文"}
        # 清单以 seed_data 的标注为准：SV0417 的①~④、SV0460 的 1~3 是手册自列原因；
        # DS0300/0306/0307 的处置动作写在手册内容列里
        assert manual_causes == {("SV0417", 1), ("SV0460", 1), ("SV0460", 2)}
        assert manual_actions == {("DS0300", 1), ("DS0306", 1), ("DS0307", 1)}
    finally:
        conn.close()


def test_shipped_db_has_basis_columns():
    """交付库也要带 basis 列（防止忘了重建 jir_v2.db）。"""
    path = HERE / "jir_v2.db"
    if not path.exists():
        pytest.skip("还没有生成 jir_v2.db")
    conn = sqlite3.connect(path)
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(knowledge_causes)")}
        assert {"cause_basis", "action_basis"} <= cols, "交付库缺 basis 列，请 python build_db.py --rebuild 后重新导入"
        n_manual = conn.execute(
            "SELECT COUNT(*) FROM knowledge_causes WHERE cause_basis='手册原文' "
            "OR action_basis='手册原文'").fetchone()[0]
        assert n_manual == 6, f"交付库应有 6 行手册原文标注，实际 {n_manual}"
    finally:
        conn.close()
