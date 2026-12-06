"""Password hashing, signed-cookie sessions and FastAPI auth dependencies."""
import bcrypt
from fastapi import Depends, HTTPException, Request
from itsdangerous import BadSignature, URLSafeTimedSerializer

from . import config, db

COOKIE = "session"
MAX_AGE = 60 * 60 * 24 * 14
_signer = URLSafeTimedSerializer(config.SESSION_SECRET, salt="session")


def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt(12)).decode()


def verify_password(pw: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(pw.encode(), hashed.encode())
    except ValueError:
        return False


def make_token(user_id: int) -> str:
    return _signer.dumps({"uid": user_id})


def current_user(request: Request) -> dict:
    token = request.cookies.get(COOKIE)
    if not token:
        raise HTTPException(401, "Not signed in")
    try:
        uid = _signer.loads(token, max_age=MAX_AGE)["uid"]
    except BadSignature:
        raise HTTPException(401, "Session expired")
    user = db.one("SELECT id,email,name,role,active FROM users WHERE id=%s", [uid])
    if not user or not user["active"]:
        raise HTTPException(401, "Account disabled")
    return user


def admin_user(user: dict = Depends(current_user)) -> dict:
    if user["role"] != "admin":
        raise HTTPException(403, "Admin only")
    return user


def ensure_admin():
    """Create the initial admin from ADMIN_EMAIL / ADMIN_PASSWORD on first start."""
    if db.one("SELECT id FROM users WHERE role='admin' LIMIT 1"):
        return
    if not config.ADMIN_PASSWORD:
        print("[auth] WARNING: no admin exists and ADMIN_PASSWORD is empty; set it to create the admin.")
        return
    db.execute("INSERT INTO users(email,name,password_hash,role) VALUES (%s,'Administrator',%s,'admin') ON CONFLICT (email) DO UPDATE SET role='admin'",
               [config.ADMIN_EMAIL.lower(), hash_password(config.ADMIN_PASSWORD)])
    print(f"[auth] created admin {config.ADMIN_EMAIL}")
