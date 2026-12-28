"""Jir-Site v2 · U3 认证模块：密码哈希（pbkdf2）+ JWT 签发/校验（标准库手写 HS256）。

U3 定下的两个决策（详见 U3任务单.md）：
1. 密码只存哈希：hashlib.pbkdf2_hmac（标准库），格式 pbkdf2_sha256$迭代次数$盐b64$哈希b64。
   选标准库而不是 bcrypt，是为了把"慢哈希防暴力破解、盐防彩虹表"变成看得见的代码；
   生产项目应换 bcrypt/passlib，接口不变。
2. 登录态用 JWT（HS256）也手写：header.payload.signature 三段全透明，学习目的；
   生产项目应换 PyJWT。签名密钥从环境变量 JWT_SECRET 读，不给它写进代码。

设计要点：
- verify_password 用 hmac.compare_digest（常数时间比较），防时序侧信道；
- token 里带 role 只是为了方便，鉴权时一律以数据库当前角色/状态为准——
  停用账号、改角色立刻生效，不等 token 过期。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time

PBKDF2_ITERATIONS = 120_000     # 迭代次数越大越慢越安全；12 万次约 0.05s/次，登录无感、暴力破解贵
TOKEN_EXPIRE_MIN = 120          # token 有效期 2 小时

# 签名密钥：环境变量优先；开发兜底值只用于本机演示，生产必须设 JWT_SECRET
JWT_SECRET = os.environ.get("JWT_SECRET", "dev-secret-only-for-local-demo")


class TokenError(ValueError):
    """token 无效（格式错 / 签名对不上 / 过期）。统一转成 401。"""


# ---------------------------------------------------------------------------
# 密码：pbkdf2 慢哈希 + 每用户独立随机盐
# ---------------------------------------------------------------------------
def hash_password(plain: str) -> str:
    """明文 → 存库字符串。盐每次随机生成，所以同一密码两次哈希结果不同。"""
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", plain.encode(), salt, PBKDF2_ITERATIONS)
    return "pbkdf2_sha256$%d$%s$%s" % (
        PBKDF2_ITERATIONS,
        base64.b64encode(salt).decode(),
        base64.b64encode(digest).decode(),
    )


def verify_password(plain: str, stored: str) -> bool:
    """按存库字符串里的盐和迭代次数重算一遍，常数时间比较。"""
    try:
        scheme, iterations, salt_b64, hash_b64 = stored.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac("sha256", plain.encode(),
                                     base64.b64decode(salt_b64), int(iterations))
        return hmac.compare_digest(digest, base64.b64decode(hash_b64))
    except (ValueError, TypeError):
        return False


# ---------------------------------------------------------------------------
# JWT（HS256）：三段 = header.payload.signature，各段 base64url
# ---------------------------------------------------------------------------
def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _b64url_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def create_token(user_id: int, username: str, role: str,
                 expires_min: int = TOKEN_EXPIRE_MIN) -> str:
    """签发 token。exp/iat 是 Unix 时间戳（秒）。"""
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {"user_id": user_id, "username": username, "role": role,
               "iat": now, "exp": now + expires_min * 60}
    signing_input = f"{_b64url(json.dumps(header).encode())}." \
                    f"{_b64url(json.dumps(payload).encode())}"
    sig = hmac.new(JWT_SECRET.encode(), signing_input.encode(), hashlib.sha256).digest()
    return f"{signing_input}.{_b64url(sig)}"


def decode_token(token: str) -> dict:
    """验签 + 验过期，返回 payload；任何问题抛 TokenError（端点层转 401）。

    注意：这里只验证 token 本身合法；用户是否还激活要看数据库（api.get_current_user）。
    """
    try:
        head_b64, payload_b64, sig_b64 = token.split(".")
        signing_input = f"{head_b64}.{payload_b64}"
        expect = hmac.new(JWT_SECRET.encode(), signing_input.encode(),
                          hashlib.sha256).digest()
        if not hmac.compare_digest(expect, _b64url_decode(sig_b64)):
            raise TokenError("签名不匹配")
        payload = json.loads(_b64url_decode(payload_b64))
        if int(payload.get("exp", 0)) < time.time():
            raise TokenError("token 已过期")
        return payload
    except TokenError:
        raise
    except (ValueError, TypeError) as e:
        raise TokenError(f"token 格式无效：{e}") from e


if __name__ == "__main__":
    # 自检：哈希两遍结果不同（盐不同）、verify 对/错、token 往返、篡改被拦、过期被拦
    h1, h2 = hash_password("abc123"), hash_password("abc123")
    assert h1 != h2, "同一密码两次哈希不该相同（盐随机）"
    assert verify_password("abc123", h1) and not verify_password("wrong", h1)

    tok = create_token(1, "eng_zhang", "维修工程师", expires_min=1)
    p = decode_token(tok)
    assert p["username"] == "eng_zhang" and p["role"] == "维修工程师"
    try:
        decode_token(tok[:-3] + ("aaa" if not tok.endswith("aaa") else "bbb"))
        raise SystemExit("篡改签名不该通过")
    except TokenError:
        pass
    expired = create_token(1, "x", "维修工程师", expires_min=-1)
    try:
        decode_token(expired)
        raise SystemExit("过期 token 不该通过")
    except TokenError:
        pass
    print("auth.py 自检通过：哈希/验证/token 往返/篡改拦截/过期拦截 全过")
