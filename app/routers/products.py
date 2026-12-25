"""商品与分类管理。"""
import sqlite3
from typing import List, Optional

from fastapi import APIRouter, Depends, Query

from ..database import get_db, now_str
from ..deps import CurrentUser, get_current_user, require_admin
from ..exceptions import ApiError
from ..models import CategoryCreate, CategoryOut, Page, ProductBase, ProductOut
from ..services import PRODUCT_SELECT, paginate, record_log, row_to_dict

router = APIRouter()


def _get_category_or_404(db: sqlite3.Connection, category_id: int) -> sqlite3.Row:
    row = db.execute("SELECT * FROM categories WHERE id = ?", (category_id,)).fetchone()
    if row is None:
        raise ApiError(404, "CATEGORY_NOT_FOUND", "商品分类不存在")
    return row


def _get_product_or_404(db: sqlite3.Connection, product_id: int) -> sqlite3.Row:
    row = db.execute(PRODUCT_SELECT + "WHERE p.id = ?", (product_id,)).fetchone()
    if row is None:
        raise ApiError(404, "PRODUCT_NOT_FOUND", "商品不存在")
    return row


# ---------- 分类 ----------
@router.get("/categories", response_model=List[CategoryOut])
def list_categories(db: sqlite3.Connection = Depends(get_db), _: CurrentUser = Depends(get_current_user)):
    rows = db.execute(
        """SELECT c.id, c.name, COUNT(p.id) AS product_count
           FROM categories c LEFT JOIN products p ON p.category_id = c.id AND p.is_active = 1
           GROUP BY c.id ORDER BY c.id"""
    ).fetchall()
    return [CategoryOut(**dict(r)) for r in rows]


@router.post("/categories", response_model=CategoryOut, status_code=201)
def create_category(
    body: CategoryCreate,
    db: sqlite3.Connection = Depends(get_db),
    admin: CurrentUser = Depends(require_admin),
):
    if db.execute("SELECT 1 FROM categories WHERE name = ?", (body.name,)).fetchone():
        raise ApiError(409, "CATEGORY_EXISTS", "该分类已存在")
    cursor = db.execute("INSERT INTO categories (name) VALUES (?)", (body.name,))
    record_log(db, admin.id, "CATEGORY_CREATE", f"新建商品分类「{body.name}」")
    return CategoryOut(id=cursor.lastrowid, name=body.name, product_count=0)


# ---------- 商品 ----------
@router.get("/products", response_model=Page[ProductOut])
def list_products(
    keyword: Optional[str] = Query(default=None, description="按商品名称或 SKU 模糊搜索"),
    category_id: Optional[int] = None,
    low_stock: bool = False,
    include_disabled: bool = False,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=100),
    db: sqlite3.Connection = Depends(get_db),
    _: CurrentUser = Depends(get_current_user),
):
    clauses, params = [], []
    if keyword:
        clauses.append("(p.name LIKE ? OR p.sku LIKE ?)")
        like = f"%{keyword}%"
        params += [like, like]
    if category_id:
        clauses.append("p.category_id = ?")
        params.append(category_id)
    if low_stock:
        clauses.append("p.stock <= p.safety_stock")
    if not include_disabled:
        clauses.append("p.is_active = 1")
    where = "products p JOIN categories c ON c.id = p.category_id" + (" WHERE " + " AND ".join(clauses) if clauses else "")
    result = paginate(db, where, params, "ORDER BY p.id DESC", page, page_size,
                      "p.*, c.name AS category_name, (p.stock <= p.safety_stock) AS is_low_stock")
    result["items"] = [ProductOut(**row_to_dict(item)) for item in result["items"]]
    return result


@router.get("/products/{product_id}", response_model=ProductOut)
def get_product(product_id: int, db: sqlite3.Connection = Depends(get_db), _: CurrentUser = Depends(get_current_user)):
    return ProductOut(**row_to_dict(_get_product_or_404(db, product_id)))


def _validate(db: sqlite3.Connection, body: ProductBase) -> None:
    if db.execute("SELECT 1 FROM categories WHERE id = ?", (body.category_id,)).fetchone() is None:
        raise ApiError(404, "CATEGORY_NOT_FOUND", "商品分类不存在")


@router.post("/products", response_model=ProductOut, status_code=201)
def create_product(
    body: ProductBase,
    db: sqlite3.Connection = Depends(get_db),
    admin: CurrentUser = Depends(require_admin),
):
    _validate(db, body)
    if db.execute("SELECT 1 FROM products WHERE sku = ?", (body.sku,)).fetchone():
        raise ApiError(409, "SKU_EXISTS", f"SKU「{body.sku}」已存在")
    cursor = db.execute(
        """INSERT INTO products (sku, name, category_id, unit, cost_price, sale_price, safety_stock, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (body.sku, body.name, body.category_id, body.unit, body.cost_price, body.sale_price, body.safety_stock, now_str(), now_str()),
    )
    record_log(db, admin.id, "PRODUCT_CREATE", f"新建商品「{body.name}」（{body.sku}）")
    return ProductOut(**row_to_dict(_get_product_or_404(db, cursor.lastrowid)))


@router.put("/products/{product_id}", response_model=ProductOut)
def update_product(
    product_id: int,
    body: ProductBase,
    db: sqlite3.Connection = Depends(get_db),
    admin: CurrentUser = Depends(require_admin),
):
    before = _get_product_or_404(db, product_id)
    _validate(db, body)
    duplicate = db.execute("SELECT id FROM products WHERE sku = ? AND id != ?", (body.sku, product_id)).fetchone()
    if duplicate:
        raise ApiError(409, "SKU_EXISTS", f"SKU「{body.sku}」已被其他商品使用")
    db.execute(
        """UPDATE products SET sku = ?, name = ?, category_id = ?, unit = ?, cost_price = ?, sale_price = ?,
                                safety_stock = ?, updated_at = ? WHERE id = ?""",
        (body.sku, body.name, body.category_id, body.unit, body.cost_price, body.sale_price, body.safety_stock, now_str(), product_id),
    )
    record_log(db, admin.id, "PRODUCT_UPDATE", f"修改商品「{before['name']}」（{before['sku']}）")
    return ProductOut(**row_to_dict(_get_product_or_404(db, product_id)))


@router.delete("/products/{product_id}")
def delete_product(
    product_id: int,
    db: sqlite3.Connection = Depends(get_db),
    admin: CurrentUser = Depends(require_admin),
):
    """商品产生过业务数据后不可物理删除，只能停用；停用前需先将库存清零。"""
    row = _get_product_or_404(db, product_id)
    if not row["is_active"]:
        raise ApiError(400, "ALREADY_DISABLED", "商品已处于停用状态")
    if row["stock"] != 0:
        raise ApiError(409, "STOCK_NOT_EMPTY", f"库存尚有 {row['stock']}，请先完成出库后再停用")
    db.execute("UPDATE products SET is_active = 0, updated_at = ? WHERE id = ?", (now_str(), product_id))
    record_log(db, admin.id, "PRODUCT_DISABLE", f"停用商品「{row['name']}」（{row['sku']}）")
    return {"message": "商品已停用"}


@router.post("/products/{product_id}/enable")
def enable_product(
    product_id: int,
    db: sqlite3.Connection = Depends(get_db),
    admin: CurrentUser = Depends(require_admin),
):
    row = _get_product_or_404(db, product_id)
    if row["is_active"]:
        raise ApiError(400, "ALREADY_ENABLED", "商品已处于启用状态")
    db.execute("UPDATE products SET is_active = 1, updated_at = ? WHERE id = ?", (now_str(), product_id))
    record_log(db, admin.id, "PRODUCT_ENABLE", f"启用商品「{row['name']}」（{row['sku']}）")
    return {"message": "商品已启用"}
