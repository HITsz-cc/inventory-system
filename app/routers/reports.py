"""仪表盘统计与操作日志。"""
import sqlite3
from typing import List, Optional

from fastapi import APIRouter, Depends, Query

from ..database import get_db
from ..deps import CurrentUser, get_current_user, require_admin
from ..models import CategoryShare, DashboardSummary, LogOut, Page, ProductOut, TrendPoint
from ..services import PRODUCT_SELECT, get_category_share, get_summary, get_trend, paginate, row_to_dict

router = APIRouter()


@router.get("/dashboard/summary", response_model=DashboardSummary)
def summary(db: sqlite3.Connection = Depends(get_db), _: CurrentUser = Depends(get_current_user)):
    return get_summary(db)


@router.get("/dashboard/trend", response_model=List[TrendPoint])
def trend(
    days: int = Query(default=7, ge=2, le=90),
    db: sqlite3.Connection = Depends(get_db),
    _: CurrentUser = Depends(get_current_user),
):
    return [TrendPoint(**point) for point in get_trend(db, days)]


@router.get("/dashboard/category-share", response_model=List[CategoryShare])
def category_share(db: sqlite3.Connection = Depends(get_db), _: CurrentUser = Depends(get_current_user)):
    return [CategoryShare(**item) for item in get_category_share(db)]


@router.get("/dashboard/low-stock", response_model=List[ProductOut])
def low_stock(
    limit: int = Query(default=5, ge=1, le=50),
    db: sqlite3.Connection = Depends(get_db),
    _: CurrentUser = Depends(get_current_user),
):
    rows = db.execute(
        PRODUCT_SELECT + "WHERE p.is_active = 1 AND p.stock <= p.safety_stock ORDER BY (p.stock - p.safety_stock) ASC LIMIT ?",
        (limit,),
    ).fetchall()
    return [ProductOut(**row_to_dict(r)) for r in rows]


@router.get("/logs", response_model=Page[LogOut])
def list_logs(
    keyword: Optional[str] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: sqlite3.Connection = Depends(get_db),
    _: CurrentUser = Depends(require_admin),
):
    where, params = "operation_logs l LEFT JOIN users u ON u.id = l.user_id", []
    if keyword:
        where += " WHERE (l.detail LIKE ? OR l.action LIKE ?)"
        params += [f"%{keyword}%", f"%{keyword}%"]
    result = paginate(db, where, params, "ORDER BY l.id DESC", page, page_size)
    result["items"] = [
        LogOut(
            id=item["id"], operator=item["display_name"] or "系统", action=item["action"],
            detail=item["detail"], ip=item["ip"], created_at=item["created_at"],
        )
        for item in result["items"]
    ]
    return result
