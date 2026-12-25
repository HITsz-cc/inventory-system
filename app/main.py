"""应用入口：python -m app.main  或  uvicorn app.main:app --reload"""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import config
from .database import SCHEMA, connect
from .exceptions import register_exception_handlers
from .routers import auth, movements, products, reports
from .services import create_admin_if_missing


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


def init_db() -> None:
    conn = connect()
    try:
        conn.executescript(SCHEMA)
        created = create_admin_if_missing(conn, config.INITIAL_ADMIN_USERNAME, config.INITIAL_ADMIN_PASSWORD)
    finally:
        conn.close()
    if created:
        print(f"[init] 已创建默认管理员账号：{config.INITIAL_ADMIN_USERNAME}（请登录后尽快修改密码）")


app = FastAPI(title="轻量进销存系统 API", version="1.0.0", lifespan=lifespan)
register_exception_handlers(app)

app.include_router(auth.router, prefix="/api/auth", tags=["认证与账号"])
app.include_router(products.router, prefix="/api", tags=["商品与分类"])
app.include_router(movements.router, prefix="/api", tags=["出入库"])
app.include_router(reports.router, prefix="/api", tags=["仪表盘与日志"])

app.mount("/static", StaticFiles(directory=str(config.STATIC_DIR)), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(str(config.STATIC_DIR / "index.html"))


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=True)
