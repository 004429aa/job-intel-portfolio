"""Jir-Site v2 · U3 自动化测试：登录 + 两种角色权限。

启动包评测设计三类测试的第二类（权限类）从本单元起攒：
- 未登录访问受保护端点 → 401
- 角色不对 → 403（已登录但没权限，和 401 区分）
- 停用账号 → 已签发的 token 立即失效（按数据库现状拦，不等 token 过期）

复用 U1 的"请求编号防重复建单"是第一类（重复提交），接口失败类 U4 接上。

测试不用 embedding 模型（知识端点只测 /health 和 /knowledge/{alarm}，都不走向量），
所以 fixture 只建临时库，比 U2 快得多。

运行：cd Jir-Site-v2 && python -m pytest -q
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import api
import auth
import import_seed
import jir_db

HERE = Path(__file__).resolve().parent

ADMIN = {"username": "mgr_chen", "password": "Adm@2026chen"}
ENGINEER = {"username": "eng_zhang", "password": "Wl@2026zhang"}


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    """临时库（带哈希口令的 5 个用户）+ TestClient。不需要向量文件。"""
    tmp = tmp_path_factory.mktemp("u3")
    db_path = tmp / "jir_test.db"

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript((HERE / "schema.sql").read_text(encoding="utf-8"))
    import_seed.import_all(conn, "full")
    conn.commit()
    conn.close()

    jir_db.DB_PATH = db_path
    jir_db.reset_conn()

    with TestClient(api.app) as c:
        yield c

    jir_db.reset_conn()


def _login(client, creds: dict) -> dict:
    r = client.post("/auth/login", json=creds)
    assert r.status_code == 200, r.text
    return r.json()


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# 1. 密码哈希：同密码两次哈希不同（随机盐）、对/错口令判定
# ---------------------------------------------------------------------------
def test_password_hash_properties():
    h1 = auth.hash_password("abc123")
    h2 = auth.hash_password("abc123")
    assert h1 != h2, "同一口令两次哈希结果必须不同（盐随机），否则彩虹表一锅端"
    assert auth.verify_password("abc123", h1)
    assert not auth.verify_password("abc124", h1)
    assert not auth.verify_password("abc123", "garbage"), "坏格式的存库串要返回 False 而不是抛异常"


# ---------------------------------------------------------------------------
# 2. JWT：签发→解码往返；篡改签名被拦；过期被拦
# ---------------------------------------------------------------------------
def test_jwt_roundtrip_tamper_expire():
    tok = auth.create_token(1, "eng_zhang", "维修工程师", expires_min=5)
    payload = auth.decode_token(tok)
    assert payload["username"] == "eng_zhang"
    assert payload["role"] == "维修工程师"
    assert payload["exp"] > payload["iat"]

    with pytest.raises(auth.TokenError):
        auth.decode_token(tok[:-4] + "dead")        # 篡改签名段

    expired = auth.create_token(1, "x", "维修工程师", expires_min=-10)
    with pytest.raises(auth.TokenError, match="过期"):
        auth.decode_token(expired)

    with pytest.raises(auth.TokenError):
        auth.decode_token("not.a.jwt")


# ---------------------------------------------------------------------------
# 3. 登录：成功返回 token + 角色；口令错和用户名不存在说同一句话
# ---------------------------------------------------------------------------
def test_login_success(client):
    body = _login(client, ENGINEER)
    assert body["token_type"] == "bearer"
    assert body["username"] == "eng_zhang"
    assert body["role"] == "维修工程师"
    assert body["access_token"].count(".") == 2, "JWT 必须是三段结构"


def test_login_bad_credentials_same_message(client):
    """防用户名枚举：口令错和用户名不存在不能区分。"""
    wrong_pw = client.post("/auth/login",
                           json={"username": "eng_zhang", "password": "nope"})
    no_user = client.post("/auth/login",
                          json={"username": "ghost", "password": "whatever"})
    assert wrong_pw.status_code == no_user.status_code == 401
    assert wrong_pw.json()["detail"] == no_user.json()["detail"]


def test_login_inactive_user(client):
    try:
        jir_db.execute_write(
            "UPDATE users SET is_active = 0 WHERE username = 'eng_wang'")
        r = client.post("/auth/login",
                        json={"username": "eng_wang", "password": "Wl@2026wang"})
        assert r.status_code == 401
        assert "停用" in r.json()["detail"]
    finally:
        jir_db.execute_write("UPDATE users SET is_active = 1 WHERE username = 'eng_wang'")


# ---------------------------------------------------------------------------
# 4. 权限类测试（启动包评测设计第二类，从 U3 起攒）：401 / 403 / 撤销
# ---------------------------------------------------------------------------
def test_users_endpoint_requires_token(client):
    r = client.get("/users")
    assert r.status_code == 401
    r = client.get("/users", headers=_auth("garbage.token.here"))
    assert r.status_code == 401
    assert "token 无效" in r.json()["detail"]


def test_users_endpoint_engineer_403(client):
    """已登录但角色不对 → 403，不是 401。"""
    tok = _login(client, ENGINEER)["access_token"]
    r = client.get("/users", headers=_auth(tok))
    assert r.status_code == 403
    assert "设备科管理员" in r.json()["detail"]


def test_users_endpoint_admin_ok_and_no_hash(client):
    tok = _login(client, ADMIN)["access_token"]
    r = client.get("/users", headers=_auth(tok))
    assert r.status_code == 200
    users = r.json()
    assert len(users) == 5
    assert all("password_hash" not in u for u in users), "口令哈希绝不能出接口"
    assert {u["role"] for u in users} == {"维修工程师", "设备科管理员"}


def test_patch_user_permissions_and_errors(client):
    eng_tok = _login(client, ENGINEER)["access_token"]
    admin_tok = _login(client, ADMIN)["access_token"]

    # 工程师不能改用户
    r = client.patch("/users/2", json={"is_active": False}, headers=_auth(eng_tok))
    assert r.status_code == 403

    # 不存在的用户 → 404
    r = client.patch("/users/999", json={"is_active": False}, headers=_auth(admin_tok))
    assert r.status_code == 404

    # 管理员不能停用自己（自己把自己锁外面）
    admin_id = next(u["user_id"] for u in client.get(
        "/users", headers=_auth(admin_tok)).json() if u["username"] == "mgr_chen")
    r = client.patch(f"/users/{admin_id}", json={"is_active": False},
                     headers=_auth(admin_tok))
    assert r.status_code == 400


def test_deactivation_revokes_existing_token(client):
    """停用账号后，停用前签发的 token 立即失效——鉴权看数据库现状。"""
    eng_tok = _login(client, ENGINEER)["access_token"]
    admin_tok = _login(client, ADMIN)["access_token"]
    eng_id = next(u["user_id"] for u in client.get(
        "/users", headers=_auth(admin_tok)).json()
        if u["username"] == ENGINEER["username"])

    try:
        r = client.patch(f"/users/{eng_id}", json={"is_active": False},
                         headers=_auth(admin_tok))
        assert r.status_code == 200 and r.json()["is_active"] is False

        r = client.get("/users", headers=_auth(eng_tok))
        assert r.status_code == 401, "停用后旧 token 必须立即失效"
        assert "停用" in r.json()["detail"]
    finally:
        # 恢复，免得影响同模块其他测试
        client.patch(f"/users/{eng_id}", json={"is_active": True},
                     headers=_auth(admin_tok))


# ---------------------------------------------------------------------------
# 5. 知识端点保持公开（权限矩阵：查询不要求登录）
# ---------------------------------------------------------------------------
def test_knowledge_endpoints_still_public(client):
    assert client.get("/health").status_code == 200
    r = client.get("/knowledge/SV0410")
    assert r.status_code == 200
    assert r.json()["alarm_code"] == "SV0410"
    r = client.get("/knowledge/SV9999")
    assert r.status_code == 404, "未收录还是 404，不是 401"


# ---------------------------------------------------------------------------
# 6. 交付库锁死：users 有 password_hash 列且无明文（防止忘了重建 jir_v2.db）
# ---------------------------------------------------------------------------
def test_shipped_db_has_password_hash():
    path = HERE / "jir_v2.db"
    if not path.exists():
        pytest.skip("还没有生成 jir_v2.db")
    conn = sqlite3.connect(path)
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(users)")}
        assert "password_hash" in cols, "交付库缺 password_hash 列，请 python build_db.py --rebuild"
        rows = conn.execute("SELECT password_hash FROM users").fetchall()
        assert len(rows) == 5
        assert all(r[0].startswith("pbkdf2_sha256$") for r in rows), "必须是 pbkdf2 格式哈希"
        # 5 个用户盐各不相同（每个都是独立随机盐）
        salts = {r[0].split("$")[2] for r in rows}
        assert len(salts) == 5, "每个用户的盐必须独立随机"
    finally:
        conn.close()
