"""Local accounts, expiring server sessions and account-scoped configuration."""

import hashlib
import hmac
import json
import os
import secrets
import shutil
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from app.repositories.db import storage_root
from app.schemas.views import SessionView, UserView, SettingsView

router = APIRouter(prefix="/api/v1")


@contextmanager
def auth_db():
    root = storage_root()
    path = root / "identity.sqlite3"
    db = sqlite3.connect(path, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
    os.chmod(path, 0o600)


def initialize_identity():
    with auth_db() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
          id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE NOCASE,
          display_name TEXT NOT NULL, password_hash TEXT NOT NULL,
          role TEXT NOT NULL CHECK(role IN ('admin','user')),
          enabled INTEGER NOT NULL DEFAULT 1, created_at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS sessions (
          token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id),
          csrf TEXT NOT NULL, expires_at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS login_attempts (
          username TEXT NOT NULL, address TEXT NOT NULL, attempted_at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS settings (
          user_id TEXT PRIMARY KEY REFERENCES users(id), payload TEXT NOT NULL);
        """)
        db.execute("DELETE FROM sessions WHERE expires_at < ?", (time.time(),))


def public_user(row):
    return {
        "id": row["id"],
        "username": row["username"],
        "display_name": row["display_name"],
        "role": row["role"],
        "enabled": bool(row["enabled"]),
    }


def password_hash(password):
    salt = secrets.token_bytes(16)
    value = hashlib.scrypt(
        password.encode(),
        salt=salt,
        n=131072,
        r=8,
        p=1,
        dklen=32,
        maxmem=256 * 1024 * 1024,
    )
    return "scrypt:131072:8:1:" + salt.hex() + ":" + value.hex()


def check_password(password, encoded):
    parts = encoded.split(":")
    if len(parts) == 2:
        salt, expected = parts
        cost = 16384
        block = 8
        parallel = 1
    else:
        algorithm, cost, block, parallel, salt, expected = parts
        if algorithm != "scrypt":
            return False
        cost = int(cost)
        block = int(block)
        parallel = int(parallel)
    actual = hashlib.scrypt(
        password.encode(),
        salt=bytes.fromhex(salt),
        n=cost,
        r=block,
        p=parallel,
        dklen=32,
        maxmem=256 * 1024 * 1024,
    )
    return hmac.compare_digest(actual.hex(), expected)


def lookup_session(request):
    token = request.cookies.get("afi_session")
    if not token:
        return None
    with auth_db() as db:
        row = db.execute(
            """SELECT users.*,sessions.csrf,sessions.expires_at FROM sessions
          JOIN users ON users.id=sessions.user_id
          WHERE token_hash=? AND expires_at>? AND users.enabled=1""",
            (hashlib.sha256(token.encode()).hexdigest(), time.time()),
        ).fetchone()
        return dict(row) if row else None


def require_admin(request):
    if request.state.user["role"] != "admin":
        raise HTTPException(403, "只有管理员可以管理用户")


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Credentials(Input):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    password: str = Field(min_length=12, max_length=128)


class NewUser(Credentials):
    display_name: str = Field(min_length=1, max_length=80)
    role: str = "user"


class UserChange(Input):
    display_name: str | None = Field(default=None, min_length=1, max_length=80)
    role: str | None = None
    enabled: bool | None = None
    password: str | None = Field(default=None, min_length=12, max_length=128)


class PasswordChange(Input):
    current_password: str
    new_password: str = Field(min_length=12, max_length=128)


class Settings(Input):
    llm_model: str = Field(default="", max_length=100)
    openai_api_key: str | None = Field(default=None, max_length=512)
    clear_openai_key: bool = False


@router.get("/auth/status")
def status():
    with auth_db() as db:
        count = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    return {"setup_required": count == 0}


def issue_session(db, user, response, request):
    token = secrets.token_urlsafe(48)
    csrf = secrets.token_urlsafe(32)
    db.execute(
        "INSERT INTO sessions VALUES (?,?,?,?)",
        (
            hashlib.sha256(token.encode()).hexdigest(),
            user["id"],
            csrf,
            time.time() + 8 * 3600,
        ),
    )
    response.set_cookie(
        "afi_session",
        token,
        httponly=True,
        secure=request.url.scheme == "https",
        samesite="strict",
        max_age=8 * 3600,
        path="/",
    )
    return {"user": public_user(user), "csrf_token": csrf}


@router.post("/auth/setup", status_code=201, response_model=SessionView)
def setup(body: NewUser, response: Response, request: Request):
    user_id = str(uuid4())
    with auth_db() as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
            raise HTTPException(409, "管理员已建立，请登录")
        db.execute(
            "INSERT INTO users VALUES (?,?,?,?,?,?,?)",
            (
                user_id,
                body.username,
                body.display_name,
                password_hash(body.password),
                "admin",
                1,
                time.time(),
            ),
        )
        row = db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        # Existing single-user data is copied once; the original remains a recovery copy.
        from app.repositories.db import account_scope, init, storage_root

        root = storage_root()
        with account_scope(user_id):
            from app.repositories.db import data_dir

            target = data_dir()
            original = root / "app.sqlite3"
            if original.exists():
                with sqlite3.connect(original) as source:
                    with sqlite3.connect(target / "app.sqlite3") as destination:
                        source.backup(destination)
                for name in ("profile", "imports", "artifacts", "work"):
                    if (root / name).exists():
                        shutil.copytree(root / name, target / name, dirs_exist_ok=True)
            init()
        return issue_session(db, row, response, request)


@router.post("/auth/login", response_model=SessionView)
def login(body: Credentials, response: Response, request: Request):
    address = request.client.host if request.client else "local"
    with auth_db() as db:
        db.execute(
            "DELETE FROM login_attempts WHERE attempted_at<?", (time.time() - 900,)
        )
        count = db.execute(
            "SELECT COUNT(*) FROM login_attempts WHERE (username=? OR address=?) AND attempted_at>?",
            (body.username, address, time.time() - 900),
        ).fetchone()[0]
        if count >= 10:
            raise HTTPException(429, "登录尝试过多，请在 15 分钟后重试")
        row = db.execute(
            "SELECT * FROM users WHERE username=?", (body.username,)
        ).fetchone()
        expected = (
            row["password_hash"] if row else password_hash("nonexistent-account-dummy")
        )
        valid = check_password(body.password, expected)
        if not row or not row["enabled"] or not valid:
            db.execute(
                "INSERT INTO login_attempts VALUES (?,?,?)",
                (body.username, address, time.time()),
            )
            db.commit()
            raise HTTPException(401, "用户名或密码不正确，或账号已停用")
        db.execute("DELETE FROM login_attempts WHERE username=?", (body.username,))
        return issue_session(db, row, response, request)


@router.get("/auth/me", response_model=SessionView)
def me(request: Request):
    return {
        "user": public_user(request.state.user),
        "csrf_token": request.state.user["csrf"],
    }


@router.post("/auth/logout")
def logout(request: Request, response: Response):
    token = request.cookies.get("afi_session", "")
    with auth_db() as db:
        db.execute(
            "DELETE FROM sessions WHERE token_hash=?",
            (hashlib.sha256(token.encode()).hexdigest(),),
        )
    response.delete_cookie("afi_session", path="/")
    return {"logged_out": True}


@router.post("/auth/password")
def change_password(body: PasswordChange, request: Request, response: Response):
    with auth_db() as db:
        row = db.execute(
            "SELECT * FROM users WHERE id=?", (request.state.user["id"],)
        ).fetchone()
        if not check_password(body.current_password, row["password_hash"]):
            raise HTTPException(401, "当前密码不正确")
        db.execute(
            "UPDATE users SET password_hash=? WHERE id=?",
            (password_hash(body.new_password), row["id"]),
        )
        db.execute("DELETE FROM sessions WHERE user_id=?", (row["id"],))
    response.delete_cookie("afi_session", path="/")
    return {"login_required": True}


@router.get("/users", response_model=list[UserView])
def list_users(request: Request):
    require_admin(request)
    with auth_db() as db:
        rows = db.execute("SELECT * FROM users ORDER BY created_at").fetchall()
    result = []
    for row in rows:
        result.append(public_user(row))
    return result


@router.post("/users", status_code=201)
def add_user(body: NewUser, request: Request):
    require_admin(request)
    if body.role not in ("admin", "user"):
        raise HTTPException(422, "角色只能为 admin 或 user")
    user_id = str(uuid4())
    try:
        with auth_db() as db:
            db.execute(
                "INSERT INTO users VALUES (?,?,?,?,?,?,?)",
                (
                    user_id,
                    body.username,
                    body.display_name,
                    password_hash(body.password),
                    body.role,
                    1,
                    time.time(),
                ),
            )
            row = db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    except sqlite3.IntegrityError:
        raise HTTPException(409, "用户名已存在") from None
    from app.repositories.db import account_scope, init

    with account_scope(user_id):
        init()
    return public_user(row)


@router.patch("/users/{user_id}")
def update_user(user_id: str, body: UserChange, request: Request):
    require_admin(request)
    if body.role is not None and body.role not in ("admin", "user"):
        raise HTTPException(422, "无效角色")
    with auth_db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        if not row:
            raise HTTPException(404, "用户不存在")
        role = body.role or row["role"]
        enabled = row["enabled"] if body.enabled is None else int(body.enabled)
        if (
            row["role"] == "admin"
            and row["enabled"]
            and (role != "admin" or not enabled)
        ):
            count = db.execute(
                "SELECT COUNT(*) FROM users WHERE role='admin' AND enabled=1"
            ).fetchone()[0]
            if count <= 1:
                raise HTTPException(409, "必须保留至少一名启用的管理员")
        db.execute(
            "UPDATE users SET display_name=?,role=?,enabled=?,password_hash=? WHERE id=?",
            (
                body.display_name or row["display_name"],
                role,
                enabled,
                password_hash(body.password) if body.password else row["password_hash"],
                user_id,
            ),
        )
        if not enabled or body.password or body.role:
            db.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
        row = db.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
    if not enabled:
        from app.repositories.db import account_scope, connect

        with account_scope(user_id):
            with connect() as workspace:
                workspace.execute(
                    "UPDATE task_runs SET status=CASE WHEN status='queued' THEN 'cancelled' ELSE 'cancelling' END WHERE status IN ('queued','running')"
                )
    return public_user(row)


def configuration(user_id=None):
    if user_id is None:
        from app.repositories.db import account_id

        user_id = account_id.get()
    payload = {}
    if user_id:
        with auth_db() as db:
            row = db.execute(
                "SELECT payload FROM settings WHERE user_id=?", (user_id,)
            ).fetchone()
        if row:
            payload = json.loads(row["payload"])
    return {
        "llm_model": payload.get("llm_model", os.getenv("LLM_MODEL", "")),
        "openai_api_key": payload.get(
            "openai_api_key", os.getenv("OPENAI_API_KEY", "")
        ),
    }


def settings_view(user_id):
    config = configuration(user_id)
    return {
        "llm_model": config["llm_model"],
        "openai_configured": bool(config["openai_api_key"]),
        "search_configured": bool(config["openai_api_key"] and config["llm_model"]),
        "provider": "OpenAI Responses",
        "search_provider": "OpenAI Web Search",
        "search_model": config["llm_model"],
        "data_usage_notice": "资料导入和简历编写所需内容会发送给配置的模型服务。搜索使用脱敏摘要，招聘页面保持只读。",
    }


@router.get("/settings", response_model=SettingsView)
def get_settings(request: Request):
    return settings_view(request.state.user["id"])


@router.put("/settings", response_model=SettingsView)
def save_settings(body: Settings, request: Request):
    user_id = request.state.user["id"]
    config = configuration(user_id)
    config["llm_model"] = body.llm_model.strip()
    for field, clear in [("openai_api_key", body.clear_openai_key)]:
        value = getattr(body, field)
        if clear:
            config[field] = ""
        elif value is not None and value.strip():
            config[field] = value.strip()
    with auth_db() as db:
        db.execute(
            "INSERT OR REPLACE INTO settings VALUES (?,?)",
            (user_id, json.dumps(config)),
        )
    return settings_view(user_id)


@router.post("/settings/test-model")
async def test_model(request: Request):
    from app.tools.llm import generate_once

    class Probe(Input):
        connected: bool

    value = await generate_once(
        "Return connected=true. This is a connection test.", {}, Probe
    )
    return {"connected": value["connected"], "message": "模型连接与结构化输出校验通过"}


@router.post("/settings/test-search")
async def test_search(request: Request):
    from app.tools.search_v2 import search_batch

    result = await search_batch(
        {
            "preferences": {
                "employment_type": None,
                "rules": [
                    {"field": "role", "mode": "preference", "text": "software testing"}
                ],
                "notes": "Fictional connection-test persona; no real personal data.",
            },
            "profile_summary": {},
            "remaining": 2,
            "seen": [],
            "searched_scope": [],
            "next_scope": "connection test: employer careers and recruiting platforms",
        }
    )
    results = result["items"]
    return {
        "connected": True,
        "results_count": len(results),
        "message": "联网批次工具执行、结果分块与引用解析通过；与大模型共用 API Key 和模型",
    }
