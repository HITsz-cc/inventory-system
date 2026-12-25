"""业务逻辑层：库存事务、操作日志、仪表盘统计。"""
import sqlite3
from datetime import date, timedelta
from typing import List

from .database import now_str, transaction
from .exceptions import ApiError
from .security import hash_password

PRODUCT_SELECT = """
SELECT p.*, c.name AS category_name,
       (p.stock <= p.safety_stock) AS is_low_stock
FROM products p
JOIN categories c ON c.id = p.category_id
"""


def row_to_dict(row: sqlite3.Row) -> dict:
    data = dict(row)
    for key in ("is_active", "is_low_stock"):
        if key in data:
            data[key] = bool(data[key])
    return data


def record_log(conn: sqlite3.Connection, user_id, action: str, detail: str, ip: str = "") -> None:
    conn.execute(
        "INSERT INTO operation_logs (user_id, action, detail, ip, created_at) VALUES (?, ?, ?, ?, ?)",
        (user_id, action, detail, ip, now_str()),
    )


def create_admin_if_missing(conn: sqlite3.Connection, username: str, password: str) -> bool:
    """首次启动时创建默认管理员，返回是否新建。"""
    if conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
        return False
    conn.execute(
        "INSERT INTO users (username, password_hash, display_name, role, created_at) VALUES (?, ?, ?, 'admin', ?)",
        (username, hash_password(password), "系统管理员", now_str()),
    )
    return True


# ---------------- 库存流水 ----------------
def create_movement(
    conn: sqlite3.Connection,
    *,
    product_id: int,
    move_type: str,
    quantity: int,
    unit_price=None,
    operator_id: int,
    remark: str = "",
    ip: str = "",
) -> int:
    """执行一次入库/出库，返回变动后的库存。

    整个过程在一个 IMMEDIATE 事务内完成：读取库存 -> 校验 -> 扣减 -> 写流水 -> 写日志。
    """
    if move_type not in ("IN", "OUT"):
        raise ApiError(422, "VALIDATION_ERROR", "单据类型只能为 IN 或 OUT")
    with transaction(conn):
        row = conn.execute(
            "SELECT sku, name, stock, cost_price, sale_price, is_active FROM products WHERE id = ?", (product_id,)
        ).fetchone()
        if row is None or not row["is_active"]:
            raise ApiError(404, "PRODUCT_NOT_FOUND", "商品不存在或已停用")

        before = row["stock"]
        after = before + quantity if move_type == "IN" else before - quantity
        if after < 0:
            raise ApiError(409, "INSUFFICIENT_STOCK", f"库存不足：当前库存 {before}，本次出库 {quantity}")

        price = unit_price if unit_price is not None else (row["cost_price"] if move_type == "IN" else row["sale_price"])
        now = now_str()
        conn.execute("UPDATE products SET stock = ?, updated_at = ? WHERE id = ?", (after, now, product_id))
        cursor = conn.execute(
            """INSERT INTO movements
               (product_id, type, quantity, unit_price, stock_before, stock_after, operator_id, remark, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (product_id, move_type, quantity, price, before, after, operator_id, remark.strip(), now),
        )
        action = "STOCK_IN" if move_type == "IN" else "STOCK_OUT"
        record_log(conn, operator_id, action, f"{row['name']}（{row['sku']}）{'入库' if move_type == 'IN' else '出库'} {quantity}，库存 {before} → {after}", ip)
        return after


# ---------------- 仪表盘 ----------------
def get_summary(conn: sqlite3.Connection) -> dict:
    today = date.today()
    start = f"{today.isoformat()} 00:00:00"
    end = f"{(today + timedelta(days=1)).isoformat()} 00:00:00"
    row = conn.execute(
        """SELECT COUNT(*) AS sku_count,
                  COALESCE(SUM(stock), 0) AS total_quantity,
                  COALESCE(SUM(stock * cost_price), 0) AS stock_value,
                  COALESCE(SUM(CASE WHEN stock <= safety_stock THEN 1 ELSE 0 END), 0) AS low_stock_count
           FROM products WHERE is_active = 1"""
    ).fetchone()
    flow = conn.execute(
        """SELECT COALESCE(SUM(CASE WHEN type = 'IN' THEN quantity END), 0) AS in_qty,
                  COALESCE(SUM(CASE WHEN type = 'OUT' THEN quantity END), 0) AS out_qty
           FROM movements WHERE created_at >= ? AND created_at < ?""",
        (start, end),
    ).fetchone()
    return {
        "sku_count": row["sku_count"],
        "total_quantity": row["total_quantity"],
        "stock_value": round(row["stock_value"], 2),
        "low_stock_count": row["low_stock_count"],
        "in_today": flow["in_qty"],
        "out_today": flow["out_qty"],
    }


def get_trend(conn: sqlite3.Connection, days: int) -> List[dict]:
    """最近 N 天每日出入库数量，没有流水的日期补 0。"""
    today = date.today()
    start_day = today - timedelta(days=days - 1)
    rows = conn.execute(
        """SELECT strftime('%Y-%m-%d', created_at) AS d,
                  SUM(CASE WHEN type = 'IN' THEN quantity ELSE 0 END) AS in_qty,
                  SUM(CASE WHEN type = 'OUT' THEN quantity ELSE 0 END) AS out_qty
           FROM movements WHERE created_at >= ? GROUP BY d""",
        (f"{start_day.isoformat()} 00:00:00",),
    ).fetchall()
    by_date = {r["d"]: r for r in rows}
    result = []
    for offset in range(days):
        day = (start_day + timedelta(days=offset)).isoformat()
        point = by_date.get(day)
        result.append({"date": day, "in_qty": point["in_qty"] if point else 0, "out_qty": point["out_qty"] if point else 0})
    return result


def get_category_share(conn: sqlite3.Connection) -> List[dict]:
    rows = conn.execute(
        """SELECT c.name AS category, COALESCE(SUM(p.stock), 0) AS quantity,
                  COALESCE(SUM(p.stock * p.cost_price), 0) AS value
           FROM categories c LEFT JOIN products p ON p.category_id = c.id AND p.is_active = 1
           GROUP BY c.id HAVING quantity > 0 ORDER BY quantity DESC"""
    ).fetchall()
    return [{"category": r["category"], "quantity": r["quantity"], "value": round(r["value"], 2)} for r in rows]


def paginate(
    conn: sqlite3.Connection,
    table_sql: str,
    params: list,
    order_sql: str,
    page: int,
    page_size: int,
    select_sql: str = "*",
) -> dict:
    """通用分页：table_sql 为 FROM 之后的部分（表名、JOIN、WHERE），select_sql 为查询的字段列表。"""
    total = conn.execute(f"SELECT COUNT(*) FROM {table_sql}", params).fetchone()[0]
    items = conn.execute(
        f"SELECT {select_sql} FROM {table_sql} {order_sql} LIMIT ? OFFSET ?", params + [page_size, (page - 1) * page_size]
    ).fetchall()
    return {"total": total, "page": page, "page_size": page_size, "items": [dict(i) for i in items]}
