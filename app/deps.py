"""FastAPI 依赖：获取当前登录用户、校验角色。"""
import sqlite3

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from .database import get_db
from .exceptions import ApiError
from .security import parse_token

bearer = HTTPBearer(auto_error=False)


class CurrentUser(BaseModel):
    id: int
    username: str
    display_name: str
    role: str


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
    db: sqlite3.Connection = Depends(get_db),
) -> CurrentUser:
    if credentials is None:
        raise ApiError(401, "UNAUTHORIZED", "请先登录")
    user_id = parse_token(credentials.credentials)
    row = db.execute("SELECT id, username, display_name, role, is_active FROM users WHERE id = ?", (user_id,)).fetchone()
    # 每次请求都回查数据库，保证被禁用的账号立即失效
    if row is None or not row["is_active"]:
        raise ApiError(401, "UNAUTHORIZED", "账号不存在或已被禁用")
    return CurrentUser(**dict(row))


def require_admin(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    if user.role != "admin":
        raise ApiError(403, "FORBIDDEN", "仅管理员可执行该操作")
    return user
