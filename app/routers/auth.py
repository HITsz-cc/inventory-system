"""认证与账号管理。"""
import sqlite3
import time
from collections import defaultdict, deque
from typing import Deque, Dict

from fastapi import APIRouter, Depends, Request

from ..database import get_db, now_str
from ..deps import CurrentUser, get_current_user, require_admin
from ..exceptions import ApiError
from ..models import (
    ChangePasswordRequest,
    LoginRequest,
    Page,
    TokenResponse,
    UserCreate,
    UserOut,
    UserUpdate,
)
from ..security import create_token, hash_password, verify_password
from ..services import record_log

router = APIRouter()

MAX_FAILED_ATTEMPTS = 5
LOCK_WINDOW_SECONDS = 300
_failed_attempts: Dict[str, Deque[float]] = defaultdict(deque)


def _locked_remaining(username: str) -> int:
    """5 分钟内连续失败 5 次则锁定，返回剩余锁定秒数（0 表示未锁定）。"""
    attempts = _failed_attempts[username]
    now = time.time()
    while attempts and now - attempts[0] > LOCK_WINDOW_SECONDS:
        attempts.popleft()
    if len(attempts) < MAX_FAILED_ATTEMPTS:
        return 0
    return int(LOCK_WINDOW_SECONDS - (now - attempts[0]))


@router.post("/login", response_model=TokenResponse)
def login(body: LoginRequest, request: Request, db: sqlite3.Connection = Depends(get_db)):
    username = body.username.strip()
    remaining = _locked_remaining(username)
    if remaining:
        raise ApiError(429, "TOO_MANY_ATTEMPTS", f"登录失败次数过多，请 {remaining} 秒后重试")

    row = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    if row is None or not verify_password(body.password, row["password_hash"]):
        _failed_attempts[username].append(time.time())
        raise ApiError(401, "BAD_CREDENTIALS", "用户名或密码错误")
    if not row["is_active"]:
        raise ApiError(403, "USER_DISABLED", "账号已被禁用，请联系管理员")

    _failed_attempts.pop(username, None)
    db.execute(
        "INSERT INTO operation_logs (user_id, action, detail, ip, created_at) VALUES (?, 'LOGIN', ?, ?, ?)",
        (row["id"], f"用户 {username} 登录系统", request.client.host if request.client else "", now_str()),
    )
    token = create_token(row["id"], row["role"])
    return TokenResponse(token=token, user=_to_out(row))


@router.get("/me", response_model=CurrentUser)
def me(user: CurrentUser = Depends(get_current_user)):
    return user


@router.post("/change-password")
def change_password(
    body: ChangePasswordRequest,
    db: sqlite3.Connection = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    row = db.execute("SELECT password_hash FROM users WHERE id = ?", (user.id,)).fetchone()
    if not verify_password(body.old_password, row["password_hash"]):
        raise ApiError(400, "WRONG_PASSWORD", "原密码不正确")
    db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(body.new_password), user.id))
    record_log(db, user.id, "CHANGE_PASSWORD", "修改了登录密码")
    return {"message": "密码已更新，请重新登录"}


@router.get("/users", response_model=Page[UserOut])
def list_users(
    page: int = 1,
    page_size: int = 20,
    db: sqlite3.Connection = Depends(get_db),
    _: CurrentUser = Depends(require_admin),
):
    total = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    rows = db.execute("SELECT * FROM users ORDER BY id LIMIT ? OFFSET ?", (page_size, (page - 1) * page_size)).fetchall()
    return {"total": total, "page": page, "page_size": page_size, "items": [_to_out(r) for r in rows]}


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(
    body: UserCreate,
    db: sqlite3.Connection = Depends(get_db),
    admin: CurrentUser = Depends(require_admin),
):
    if db.execute("SELECT 1 FROM users WHERE username = ?", (body.username,)).fetchone():
        raise ApiError(409, "USERNAME_EXISTS", f"用户名 {body.username} 已存在")
    cursor = db.execute(
        "INSERT INTO users (username, password_hash, display_name, role, created_at) VALUES (?, ?, ?, ?, ?)",
        (body.username, hash_password(body.password), body.display_name.strip(), body.role, now_str()),
    )
    record_log(db, admin.id, "USER_CREATE", f"创建账号 {body.username}（{body.role}）")
    row = db.execute("SELECT * FROM users WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return _to_out(row)


@router.put("/users/{user_id}", response_model=UserOut)
def update_user(
    user_id: int,
    body: UserUpdate,
    db: sqlite3.Connection = Depends(get_db),
    admin: CurrentUser = Depends(require_admin),
):
    row = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None:
        raise ApiError(404, "USER_NOT_FOUND", "账号不存在")
    if user_id == admin.id and (body.is_active is False or body.role == "staff"):
        raise ApiError(400, "SELF_DEMOTION", "不能禁用自己或降低自己的角色")

    fields, params = [], []
    if body.display_name is not None:
        fields.append("display_name = ?")
        params.append(body.display_name.strip())
    if body.password is not None:
        fields.append("password_hash = ?")
        params.append(hash_password(body.password))
    if body.role is not None:
        fields.append("role = ?")
        params.append(body.role)
    if body.is_active is not None:
        fields.append("is_active = ?")
        params.append(int(body.is_active))
    if not fields:
        raise ApiError(400, "EMPTY_UPDATE", "没有需要修改的内容")
    db.execute(f"UPDATE users SET {', '.join(fields)} WHERE id = ?", params + [user_id])
    record_log(db, admin.id, "USER_UPDATE", f"修改账号 {row['username']}")
    return _to_out(db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone())


def _to_out(row) -> UserOut:
    data = dict(row)
    data["is_active"] = bool(data["is_active"])
    return UserOut(**data)
