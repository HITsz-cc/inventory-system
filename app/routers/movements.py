"""出入库记录：创建单据、查询、导出。"""
import csv
import io
import sqlite3
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response

from ..database import get_db
from ..deps import CurrentUser, get_current_user
from ..exceptions import ApiError
from ..models import MovementCreate, MovementOut, Page
from ..services import create_movement, paginate

router = APIRouter(prefix="/movements")

# 必须显式列出字段：三张表都有 id 列，SELECT * 会导致主键被覆盖
MOVEMENT_COLUMNS = """m.id, m.product_id, p.sku, p.name AS product_name, m.type, m.quantity, m.unit_price,
                     m.stock_before, m.stock_after, u.display_name AS operator, m.remark, m.created_at"""
MOVEMENT_FROM = "movements m JOIN products p ON p.id = m.product_id JOIN users u ON u.id = m.operator_id"


def _to_date(value: str, name: str) -> None:
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        raise ApiError(422, "VALIDATION_ERROR", f"{name} 格式应为 YYYY-MM-DD")


def _filters(product_id, move_type, start, end) -> tuple:
    clauses, params = [], []
    if product_id:
        clauses.append("m.product_id = ?")
        params.append(product_id)
    if move_type:
        clauses.append("m.type = ?")
        params.append(move_type)
    if start:
        _to_date(start, "开始日期")
        clauses.append("m.created_at >= ?")
        params.append(f"{start} 00:00:00")
    if end:
        _to_date(end, "结束日期")
        clauses.append("m.created_at < date(?, '+1 day') || ' 00:00:00'")
        params.append(end)
    return (" WHERE " + " AND ".join(clauses) if clauses else ""), params


@router.post("", status_code=201)
def create(
    body: MovementCreate,
    request: Request,
    db: sqlite3.Connection = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    """库存员和管理员均可登记出入库；库存不足时返回 409，不会产生任何数据。"""
    stock = create_movement(
        db,
        product_id=body.product_id,
        move_type=body.type,
        quantity=body.quantity,
        unit_price=body.unit_price,
        operator_id=user.id,
        remark=body.remark,
        ip=request.client.host if request.client else "",
    )
    return {"message": "登记成功", "stock": stock}


@router.get("", response_model=Page[MovementOut])
def list_movements(
    product_id: Optional[int] = None,
    type: Optional[str] = Query(default=None, pattern="^(IN|OUT)$"),
    start: Optional[str] = Query(default=None, description="开始日期 YYYY-MM-DD"),
    end: Optional[str] = Query(default=None, description="结束日期 YYYY-MM-DD"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=100),
    db: sqlite3.Connection = Depends(get_db),
    _: CurrentUser = Depends(get_current_user),
):
    where, params = _filters(product_id, type, start, end)
    result = paginate(db, MOVEMENT_FROM + where, params, "ORDER BY m.id DESC", page, page_size, MOVEMENT_COLUMNS)
    result["items"] = [MovementOut(**dict(item, amount=round(item["quantity"] * item["unit_price"], 2))) for item in result["items"]]
    return result


@router.get("/export")
def export_movements(
    product_id: Optional[int] = None,
    type: Optional[str] = Query(default=None, pattern="^(IN|OUT)$"),
    start: Optional[str] = Query(default=None),
    end: Optional[str] = Query(default=None),
    db: sqlite3.Connection = Depends(get_db),
    _: CurrentUser = Depends(get_current_user),
):
    """导出当前筛选条件下的全部记录为 CSV（带 BOM，Excel 可直接打开中文不乱码）。"""
    where, params = _filters(product_id, type, start, end)
    rows = db.execute(f"SELECT {MOVEMENT_COLUMNS} FROM {MOVEMENT_FROM}{where} ORDER BY m.id DESC", params).fetchall()
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    # 以 = + 开头的内容会被 Excel 当公式执行，前面加单引号防止 CSV 公式注入
    safe = lambda text: "'" + text if text.startswith(("=", "+", "-", "@", "\t")) else text  # noqa: E731
    writer.writerow(["单据ID", "时间", "类型", "商品SKU", "商品名称", "数量", "单价", "金额", "变动前库存", "变动后库存", "操作人", "备注"])
    for r in rows:
        writer.writerow([
            r["id"], r["created_at"], "入库" if r["type"] == "IN" else "出库", safe(r["sku"]), safe(r["product_name"]),
            r["quantity"], r["unit_price"], round(r["quantity"] * r["unit_price"], 2),
            r["stock_before"], r["stock_after"], r["operator"], safe(r["remark"] or ""),
        ])
    return Response(
        content=b"\xef\xbb\xbf" + buffer.getvalue().encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="movements.csv"'},
    )
