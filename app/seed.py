"""写入演示数据：python -m app.seed

会先清空全部数据，再生成 2 个账号、4 个分类、12 个商品以及最近 14 天的出入库流水。
"""
import random
from datetime import datetime, timedelta

from .database import SCHEMA, connect
from .security import hash_password
from .services import create_admin_if_missing, create_movement

DAYS = 14

# (分类, [(商品名, 单位, 采购价, 销售价, 安全库存, 期初数量, 每日出库概率)])
SEED = [
    ("饮料", [
        ("可乐 330ml 罐装", "件", 36.0, 60.0, 50, 200, 0.9),
        ("矿泉水 550ml", "件", 24.0, 40.0, 80, 300, 0.9),
        ("橙汁 1L 盒装", "件", 45.0, 72.0, 30, 90, 0.5),
    ]),
    ("零食", [
        ("薯片 原味 大袋", "袋", 5.5, 8.8, 100, 260, 0.9),
        ("夹心饼干 800g", "盒", 12.0, 19.9, 60, 150, 0.6),
        ("混合坚果 25g", "袋", 2.2, 3.5, 200, 420, 0.8),
    ]),
    ("日用品", [
        ("抽纸 3 层 20 包", "提", 29.9, 45.0, 40, 120, 0.5),
        ("洗洁精 1.5kg", "瓶", 8.5, 12.9, 50, 140, 0.4),
        ("垃圾袋 45x50", "卷", 1.2, 2.0, 150, 300, 0.3),
    ]),
    ("粮油", [
        ("大米 5kg", "袋", 32.0, 49.9, 30, 80, 0.7),
        ("食用油 5L", "桶", 55.0, 79.9, 20, 60, 0.6),
        ("食用盐 400g", "袋", 1.6, 2.5, 100, 240, 0.2),
    ]),
]


def reset(conn) -> None:
    # PRAGMA foreign_keys=ON 时必须按子表 -> 父表的顺序删除
    for table in ("operation_logs", "movements", "products", "categories", "users"):
        conn.execute(f"DELETE FROM {table}")
    conn.execute("DELETE FROM sqlite_sequence")


def backdate(conn, movement_id: int, when: datetime) -> None:
    conn.execute("UPDATE movements SET created_at = ? WHERE id = ?", (when.strftime("%Y-%m-%d %H:%M:%S"), movement_id))


def run() -> None:
    random.seed(42)
    conn = connect()
    try:
        conn.executescript(SCHEMA)
        reset(conn)
        create_admin_if_missing(conn, "admin", "admin123")
        conn.execute(
            "INSERT INTO users (username, password_hash, display_name, role, created_at) VALUES (?, ?, ?, 'staff', ?)",
            ("staff", hash_password("staff123"), "库存员小王", "2026-01-01 09:00:00"),
        )
        staff_id = conn.execute("SELECT id FROM users WHERE username = 'staff'").fetchone()["id"]

        today = datetime.now().replace(hour=10, minute=0, second=0, microsecond=0)
        for category_name, products in SEED:
            cursor = conn.execute("INSERT INTO categories (name) VALUES (?)", (category_name,))
            category_id = cursor.lastrowid
            for index, (name, unit, cost, sale, safety, initial, out_prob) in enumerate(products):
                sku = f"SKU{category_id:02d}{index + 1:03d}"
                product_id = conn.execute(
                    """INSERT INTO products (sku, name, category_id, unit, cost_price, sale_price, safety_stock, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, '2026-01-01 09:00:00', '2026-01-01 09:00:00')""",
                    (sku, name, category_id, unit, cost, sale, safety),
                ).lastrowid

                # 期初入库记录在 14 天前，之后每天随机产生出库 / 补货
                first = today - timedelta(days=DAYS, hours=1)
                mid = create_movement(conn, product_id=product_id, move_type="IN", quantity=initial,
                                      unit_price=cost, operator_id=staff_id, remark="期初入库")
                backdate(conn, mid, first)
                stock = initial
                for day in range(DAYS - 1, -1, -1):
                    when = today - timedelta(days=day, minutes=index * 5)
                    if random.random() < out_prob:
                        qty = random.randint(5, 25)
                        mid = create_movement(conn, product_id=product_id, move_type="OUT", quantity=qty,
                                              operator_id=staff_id, remark="门店领用")
                        backdate(conn, mid, when)
                        stock -= qty
                    # 低于安全库存的 60% 才补货，让部分商品停留在预警区间，便于演示
                    if stock < safety * 0.6 or stock - 25 < 0:
                        qty = random.randint(30, 80)
                        mid = create_movement(conn, product_id=product_id, move_type="IN", quantity=qty,
                                              operator_id=staff_id, remark="供应商补货")
                        backdate(conn, mid, when + timedelta(minutes=3))
                        stock += qty
        conn.execute("DELETE FROM operation_logs")
        print("演示数据已生成：")
        print("  管理员  admin / admin123")
        print("  库存员  staff / staff123")
    finally:
        conn.close()


if __name__ == "__main__":
    run()
