import base64
import hashlib
import hmac
import json
import os
import secrets
import time

PBKDF2_ITERATIONS = 120_000
TOKEN_EXPIRE_MIN = 120

JWT_SECRET = os.environ.get("JWT_SECRET","dev-secret-only-for-local-demo")

class TokenError(ValueError):
    """token 无效（格式错/签名对不上/过期）"""

def hash_password(plain:str)-> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256",plain.encode(),salt,PBKDF2_ITERATIONS)
    return "pbkdf2_sha256$%d$%s$%s" %(
        PBKDF2_ITERATIONS,
        base64.b64encode(salt).decode(),
        base64.b64encode(digest).decode(),
    )

def verify_password(plain:str,stored:str)->bool:
    try:
        scheme,iterations,salt_b64,hash_b64 = stored.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac("sha256", plain.encode(),
                                     base64.b64decode(salt_b64), int(iterations))
        return hmac.compare_digest(digest, base64.b64decode(hash_b64))
    except (ValueError, TypeError):
        return False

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