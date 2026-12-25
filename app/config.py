"""应用配置：优先读取环境变量，未设置时使用默认值。"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"

DB_PATH = os.environ.get("INVENTORY_DB_PATH", str(BASE_DIR / "data" / "inventory.db"))

# 生产环境必须通过环境变量覆盖，否则任何人都能伪造登录令牌
SECRET_KEY = os.environ.get("INVENTORY_SECRET_KEY", "dev-secret-key-change-in-production")
TOKEN_EXPIRE_HOURS = int(os.environ.get("INVENTORY_TOKEN_EXPIRE_HOURS", "8"))

# 首次启动时自动创建的管理员账号，可通过环境变量覆盖
INITIAL_ADMIN_USERNAME = os.environ.get("INVENTORY_ADMIN_USERNAME", "admin")
INITIAL_ADMIN_PASSWORD = os.environ.get("INVENTORY_ADMIN_PASSWORD", "admin123")
