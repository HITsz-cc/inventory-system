"""接口自动化测试：pytest -q

每个用例使用独立的临时数据库，覆盖登录鉴权、权限控制、库存事务与统计接口。
"""
import os
import tempfile
import unittest
from datetime import date, timedelta
from concurrent.futures import ThreadPoolExecutor

APP_DIR = os.path.join(tempfile.gettempdir(), "inventory-tests")
os.makedirs(APP_DIR, exist_ok=True)


class ApiTestCase(unittest.TestCase):
    def setUp(self):
        # 数据库路径在导入时读取，所以每个用例创建新的临时库后再加载应用
        db_path = os.path.join(APP_DIR, f"test-{self.id().rsplit('.', 1)[-1]}.db")
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(db_path + suffix):
                os.remove(db_path + suffix)
        os.environ["INVENTORY_DB_PATH"] = db_path
        os.environ["INVENTORY_SECRET_KEY"] = "test-secret-key-at-least-32-bytes-long!!"
        import importlib
        import sys

        for name in [n for n in sys.modules if n == "app" or n.startswith("app.")]:
            del sys.modules[name]
        from fastapi.testclient import TestClient
        from app.main import app

        self.client = TestClient(app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    # ---------- 辅助方法 ----------
    def register(self, username, password, role="staff"):
        token = self.admin_token()
        return self.client.post("/api/auth/users", headers=self.bearer(token),
                                 json={"username": username, "password": password, "display_name": username, "role": role})

    def admin_token(self):
        res = self.client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
        return res.json()["token"]

    def staff_token(self):
        self.register("staff1", "staff123")
        res = self.client.post("/api/auth/login", json={"username": "staff1", "password": "staff123"})
        return res.json()["token"]

    def bearer(self, token):
        return {"Authorization": f"Bearer {token}"}

    def create_category(self, token, name="饮料"):
        return self.client.post("/api/categories", headers=self.bearer(token), json={"name": name}).json()["id"]

    def create_product(self, token, category_id, sku="SKU001", stock=0, safety=10):
        product_id = self.client.post(
            "/api/products", headers=self.bearer(token),
            json={"sku": sku, "name": "测试商品", "category_id": category_id, "unit": "件",
                  "cost_price": 10, "sale_price": 15, "safety_stock": safety},
        ).json()["id"]
        if stock:
            self.movement(token, product_id, "IN", stock)
        return product_id

    def movement(self, token, product_id, move_type, quantity, **extra):
        return self.client.post("/api/movements", headers=self.bearer(token),
                                json={"product_id": product_id, "type": move_type, "quantity": quantity, **extra})


class AuthTests(ApiTestCase):
    def test_login_success_and_me(self):
        res = self.client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["user"]["role"], "admin")
        me = self.client.get("/api/auth/me", headers=self.bearer(res.json()["token"]))
        self.assertEqual(me.json()["username"], "admin")

    def test_wrong_password(self):
        res = self.client.post("/api/auth/login", json={"username": "admin", "password": "bad"})
        self.assertEqual(res.status_code, 401)
        self.assertEqual(res.json()["code"], "BAD_CREDENTIALS")

    def test_missing_token(self):
        self.assertEqual(self.client.get("/api/products").status_code, 401)

    def test_invalid_token(self):
        res = self.client.get("/api/products", headers=self.bearer("fake.token.value"))
        self.assertEqual(res.status_code, 401)

    def test_lock_after_five_failures(self):
        for _ in range(5):
            self.client.post("/api/auth/login", json={"username": "admin", "password": "bad"})
        res = self.client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
        self.assertEqual(res.status_code, 429)
        self.assertEqual(res.json()["code"], "TOO_MANY_ATTEMPTS")

    def test_change_password_requires_old_password(self):
        token = self.admin_token()
        res = self.client.post("/api/auth/change-password", headers=self.bearer(token),
                               json={"old_password": "wrong", "new_password": "newpass123"})
        self.assertEqual(res.status_code, 400)
        res = self.client.post("/api/auth/change-password", headers=self.bearer(token),
                               json={"old_password": "admin123", "new_password": "newpass123"})
        self.assertEqual(res.status_code, 200)
        res = self.client.post("/api/auth/login", json={"username": "admin", "password": "newpass123"})
        self.assertEqual(res.status_code, 200)

    def test_disabled_user_cannot_login_or_use_token(self):
        self.register("staff1", "staff123")
        token = self.admin_token()
        user_id = self.client.post("/api/auth/login", json={"username": "staff1", "password": "staff123"}).json()["user"]["id"]
        staff_token = self.client.post("/api/auth/login", json={"username": "staff1", "password": "staff123"}).json()["token"]
        self.client.put(f"/api/auth/users/{user_id}", headers=self.bearer(token), json={"is_active": False})
        self.assertEqual(self.client.post("/api/auth/login", json={"username": "staff1", "password": "staff123"}).status_code, 403)
        self.assertEqual(self.client.get("/api/products", headers=self.bearer(staff_token)).status_code, 401)


class RolePermissionTests(ApiTestCase):
    def test_staff_cannot_manage_products(self):
        token = self.staff_token()
        category_id = self.create_category(self.admin_token())
        self.assertEqual(self.client.post("/api/products", headers=self.bearer(token), json={
            "sku": "A1", "name": "x", "category_id": category_id, "cost_price": 1, "sale_price": 2}).status_code, 403)
        self.assertEqual(self.client.get("/api/logs", headers=self.bearer(token)).status_code, 403)
        self.assertEqual(self.client.get("/api/auth/users", headers=self.bearer(token)).status_code, 403)

    def test_staff_can_register_movement(self):
        token = self.staff_token()
        product_id = self.create_product(self.admin_token(), self.create_category(self.admin_token()))
        self.assertEqual(self.movement(token, product_id, "IN", 5).status_code, 201)

    def test_duplicate_username(self):
        self.assertEqual(self.register("staff1", "staff123").status_code, 201)
        self.assertEqual(self.register("staff1", "staff123").status_code, 409)


class ProductTests(ApiTestCase):
    def test_create_query_update_disable(self):
        token = self.admin_token()
        category_id = self.create_category(token)
        product_id = self.create_product(token, category_id, sku="A-1", safety=10)

        res = self.client.get("/api/products?keyword=A-1", headers=self.bearer(token)).json()
        self.assertEqual(res["total"], 1)
        # 新建商品库存为 0，低于安全库存 10，应标记为预警
        self.assertTrue(res["items"][0]["is_low_stock"])

        res = self.client.put(f"/api/products/{product_id}", headers=self.bearer(token), json={
            "sku": "A-1", "name": "改名", "category_id": category_id, "unit": "箱", "cost_price": 12, "sale_price": 20, "safety_stock": 0})
        self.assertEqual(res.json()["name"], "改名")

        self.assertEqual(self.client.delete(f"/api/products/{product_id}", headers=self.bearer(token)).status_code, 200)
        self.assertEqual(self.client.get(f"/api/products/{product_id}", headers=self.bearer(token)).json()["is_active"], False)
        self.assertEqual(self.client.post(f"/api/products/{product_id}/enable", headers=self.bearer(token)).status_code, 200)

    def test_duplicate_sku(self):
        token = self.admin_token()
        category_id = self.create_category(token)
        self.create_product(token, category_id, sku="DUP")
        res = self.client.post("/api/products", headers=self.bearer(token), json={
            "sku": "DUP", "name": "x", "category_id": category_id, "cost_price": 1, "sale_price": 2})
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.json()["code"], "SKU_EXISTS")

    def test_unknown_category(self):
        res = self.client.post("/api/products", headers=self.bearer(self.admin_token()), json={
            "sku": "X", "name": "x", "category_id": 999, "cost_price": 1, "sale_price": 2})
        self.assertEqual(res.status_code, 404)

    def test_cannot_disable_product_with_stock(self):
        token = self.admin_token()
        product_id = self.create_product(token, self.create_category(token), stock=3)
        res = self.client.delete(f"/api/products/{product_id}", headers=self.bearer(token))
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.json()["code"], "STOCK_NOT_EMPTY")

    def test_negative_price_rejected(self):
        res = self.client.post("/api/products", headers=self.bearer(self.admin_token()), json={
            "sku": "X", "name": "x", "category_id": 1, "cost_price": -1, "sale_price": 2})
        self.assertEqual(res.status_code, 422)
        self.assertEqual(res.json()["code"], "VALIDATION_ERROR")


class MovementTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.token = self.admin_token()
        self.product_id = self.create_product(self.token, self.create_category(self.token), stock=100, safety=20)

    def test_in_and_out_update_stock(self):
        res = self.movement(self.token, self.product_id, "OUT", 30)
        self.assertEqual(res.json()["stock"], 70)
        self.movement(self.token, self.product_id, "IN", 5, unit_price=8)
        self.assertEqual(self.client.get(f"/api/products/{self.product_id}", headers=self.bearer(self.token)).json()["stock"], 75)

        records = self.client.get(f"/api/movements?product_id={self.product_id}&type=OUT", headers=self.bearer(self.token)).json()
        self.assertEqual(records["total"], 1)
        item = records["items"][0]
        self.assertEqual((item["stock_before"], item["stock_after"], item["amount"]), (100, 70, 450))

    def test_out_more_than_stock_leaves_no_trace(self):
        res = self.movement(self.token, self.product_id, "OUT", 101)
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.json()["code"], "INSUFFICIENT_STOCK")
        self.assertEqual(self.client.get(f"/api/products/{self.product_id}", headers=self.bearer(self.token)).json()["stock"], 100)
        self.assertEqual(self.client.get("/api/movements", headers=self.bearer(self.token)).json()["total"], 1)

    def test_low_stock_flag(self):
        self.movement(self.token, self.product_id, "OUT", 85)
        product = self.client.get(f"/api/products/{self.product_id}", headers=self.bearer(self.token)).json()
        self.assertTrue(product["is_low_stock"])
        self.assertEqual(len(self.client.get("/api/dashboard/low-stock", headers=self.bearer(self.token)).json()), 1)

    def test_invalid_quantity_or_product(self):
        self.assertEqual(self.movement(self.token, self.product_id, "IN", 0).status_code, 422)
        self.assertEqual(self.movement(self.token, 9999, "IN", 1).status_code, 404)

    def test_date_filter_and_csv_export(self):
        self.client.post("/api/movements", headers=self.bearer(self.token), json={
            "product_id": self.product_id, "type": "IN", "quantity": 2, "remark": "=SUM(A1)"})
        today = date.today().isoformat()
        url = f"/api/movements?start={today}&end={today}"
        self.assertEqual(self.client.get(url, headers=self.bearer(self.token)).json()["total"], 2)
        res = self.client.get(f"/api/movements/export?start={today}&end={today}", headers=self.bearer(self.token))
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.content.startswith(b"\xef\xbb\xbf"))
        self.assertIn("'=SUM(A1)".encode(), res.content)  # 公式注入内容被转义
        self.assertIn("入库".encode(), res.content)
        far = (date.today() - timedelta(days=30)).isoformat()
        self.assertEqual(self.client.get(f"/api/movements?start={far}&end={far}", headers=self.bearer(self.token)).json()["total"], 0)
        self.assertEqual(self.client.get("/api/movements?start=2026-13-99", headers=self.bearer(self.token)).status_code, 422)


class DashboardAndLogTests(ApiTestCase):
    def test_summary_trend_share_logs(self):
        token = self.admin_token()
        category_id = self.create_category(token)
        product_id = self.create_product(token, category_id, stock=50, safety=10)

        summary = self.client.get("/api/dashboard/summary", headers=self.bearer(token)).json()
        self.assertEqual((summary["sku_count"], summary["total_quantity"], summary["low_stock_count"], summary["in_today"]), (1, 50, 0, 50))
        self.assertEqual(summary["stock_value"], 500)

        trend = self.client.get("/api/dashboard/trend?days=7", headers=self.bearer(token)).json()
        self.assertEqual(len(trend), 7)
        self.assertEqual(trend[-1]["in_qty"], 50)
        self.assertEqual(sum(p["in_qty"] for p in trend), 50)

        share = self.client.get("/api/dashboard/category-share", headers=self.bearer(token)).json()
        self.assertEqual(share, [{"category": "饮料", "quantity": 50, "value": 500}])

        logs = self.client.get("/api/logs?keyword=入库", headers=self.bearer(token)).json()
        self.assertEqual(logs["total"], 1)
        self.assertEqual(logs["items"][0]["operator"], "系统管理员")
        self.assertEqual(logs["items"][0]["action"], "STOCK_IN")

    def test_parallel_requests(self):
        # 页面会并行发起多个请求；数据库连接的创建与关闭可能落在不同的工作线程
        headers = self.bearer(self.admin_token())
        paths = ["/api/dashboard/summary", "/api/dashboard/category-share", "/api/products?page_size=100", "/api/categories"] * 4
        with ThreadPoolExecutor(max_workers=16) as pool:
            statuses = list(pool.map(lambda p: self.client.get(p, headers=headers).status_code, paths))
        self.assertEqual(statuses, [200] * len(paths))


if __name__ == "__main__":
    unittest.main()
