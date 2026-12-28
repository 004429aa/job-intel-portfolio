"""U6 测试：配置外置（环境变量覆盖路径）+ Docker 配置文件静态检查。

容器行为本身靠 `docker compose up` 冒烟验收（见任务单第三节），pytest 只锁
两件能在宿主机验证的事：
1. JIR_DB_PATH / JIR_VEC_PATH 环境变量能覆盖默认路径——这是 compose 把库
   指到 /data 卷的前提，坏了容器起不来或读到空库；
2. compose/.env.example 的关键接线存在（env_file、卷挂载、密钥变量名）。
"""
from __future__ import annotations

import importlib
import os
import shutil
from pathlib import Path

import pytest

import jir_db

HERE = Path(__file__).resolve().parent
COMPOSE = (HERE / "docker-compose.yml").read_text(encoding="utf-8")
ENV_EXAMPLE = (HERE / ".env.example").read_text(encoding="utf-8")


@pytest.fixture()
def env_path(tmp_path):
    """临时库副本 + 注入 JIR_DB_PATH；测试完恢复环境与模块状态。"""
    copy = tmp_path / "copy.db"
    shutil.copy(jir_db.DB_PATH, copy)
    os.environ["JIR_DB_PATH"] = str(copy)
    importlib.reload(jir_db)
    yield copy
    os.environ.pop("JIR_DB_PATH", None)
    importlib.reload(jir_db)
    jir_db.reset_conn()


def test_env_db_path_override(env_path):
    assert jir_db.DB_PATH == env_path
    rows = jir_db.query("SELECT COUNT(*) AS n FROM tickets")
    assert rows[0]["n"] == 100          # 副本与交付库同源，数据完整
    jir_db.reset_conn()                 # 让下一个查询走新路径的只读连接
    rows = jir_db.query("SELECT COUNT(*) AS n FROM knowledge")
    assert rows[0]["n"] == 30


def test_default_db_path_restored():
    """没设环境变量时必须回到默认位置——保证宿主机原有用法一条不变。"""
    assert "JIR_DB_PATH" not in os.environ
    assert jir_db.DB_PATH == jir_db.HERE / "jir_v2.db"


def test_vec_path_env_override(monkeypatch):
    import jir_embed
    monkeypatch.setenv("JIR_VEC_PATH", "D:/nowhere/vec.npz")
    importlib.reload(jir_embed)
    try:
        assert jir_embed.VEC_PATH == Path("D:/nowhere/vec.npz")
    finally:
        monkeypatch.delenv("JIR_VEC_PATH", raising=False)
        importlib.reload(jir_embed)
    assert jir_embed.VEC_PATH == jir_embed.HERE / "knowledge_vectors.npz"


def test_compose_wiring():
    assert "env_file" in COMPOSE and ".env" in COMPOSE
    assert "jir-data:/data" in COMPOSE              # 库文件落在卷里
    assert "${PORT:-8000}:8000" in COMPOSE          # 宿主机端口可由 .env 改
    assert "DEEPSEEK_API_KEY=" in ENV_EXAMPLE       # 密钥变量名与 api.py 读的一致


def test_dockerignore_blocks_env():
    lines = (HERE / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert ".env" in lines                          # 密钥不进镜像


def test_entrypoint_port_fixed():
    """回归测试：改动测试 a 挖出的 bug。

    entrypoint 原来 --port "${PORT:-8000}"，而 env_file 会把 .env 的所有
    变量注入容器：PORT=9000 时容器内 uvicorn 挪到 9000，端口映射还指向
    8000 → 服务不通。容器内端口必须写死 8000。
    """
    text = (HERE / "docker-entrypoint.sh").read_text(encoding="utf-8")
    assert "--port 8000" in text
    exec_line = [ln for ln in text.splitlines()
                 if ln.startswith("exec uvicorn")][0]
    assert "--port 8000" in exec_line               # 启动行写死端口
    assert "${PORT" not in exec_line                # 启动行不允许引用 PORT


def test_agent_chat_503_without_key(env_path, monkeypatch):
    """回归测试：容器冒烟挖出的 bug。

    .env 里 DEEPSEEK_API_KEY 留空时，/agent/chat 原来没有前置检查，
    OpenAI 客户端构造时抛异常 → 500，用户看不出原因。修复后必须 503。
    （U5 测试全用假模型，这条路径在宿主机上从来没被踩过——容器实测补上了。）
    """
    from fastapi.testclient import TestClient
    import api

    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    with TestClient(api.app) as c:
        tok = c.post("/auth/login",
                     json={"username": "eng_zhang", "password": "Wl@2026zhang"}
                     ).json()["access_token"]
        r = c.post("/agent/chat", json={"message": "查一下SV0430"},
                   headers={"Authorization": f"Bearer {tok}"})
    assert r.status_code == 503
    assert "DEEPSEEK_API_KEY" in r.json()["detail"]
