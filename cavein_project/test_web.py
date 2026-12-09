import re
import unittest

from cavein.orders import Cart
from cavein.web import create_web_app


def _token_for(db, table_id: int) -> str:
    return db.execute("SELECT qr_code FROM dining_table WHERE id=?", (table_id,)).fetchone()[0]


class WebFlowTest(unittest.TestCase):
    def setUp(self):
        self.app = create_web_app(":memory:", secret_key="test-secret")
        self.app.config.update(TESTING=True, CSRF_ENABLED=False)
        self.client = self.app.test_client()
        self.services = self.app.extensions["cavein"]
        db, menu, auth, tables = (self.services.db, self.services.menu,
                                  self.services.auth, self.services.tables)

        food = menu.add_category("Makanan")
        drink = menu.add_category("Minuman")
        self.nasi = menu.add_item(food, "Nasi Goreng", 30000)
        self.kopi = menu.add_item(drink, "Kopi Susu", 20000)
        option = menu.add_option(self.kopi, "Gula", [("Normal", 0), ("Less", 0)], required=True)
        self.choice = menu.options_of(self.kopi)[0]["choices"][0]["id"]
        self.table1 = tables.add_table(1)
        self.table2 = tables.add_table(2)
        self.token1 = _token_for(db, self.table1)
        self.token2 = _token_for(db, self.table2)
        auth.create_staff("Admin", "admin", "admin123", "ADMIN")
        auth.create_staff("Rina", "kasir", "kasir123", "CASHIER")
        auth.create_staff("Budi", "dapur", "dapur123", "KITCHEN")

    # ---- helper ----
    def tearDown(self):
        self.services.db.close()

    def latest_order(self):
        return self.services.db.execute("SELECT * FROM orders ORDER BY id DESC").fetchone()

    def login(self, username, password):
        return self.client.post("/staff/login",
                                data={"username": username, "password": password},
                                follow_redirects=True)

    # ---- pelanggan ----
    def test_scan_qr_membuka_sesi_dan_menu(self):
        response = self.client.get(f"/t/{self.token1}", follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Nasi Goreng", response.data)
        session = self.services.db.execute(
            "SELECT * FROM table_session WHERE table_id=?", (self.table1,)).fetchone()
        self.assertEqual(session["status"], "OPEN")

    def test_qr_tidak_dikenal_404(self):
        self.assertEqual(self.client.get("/t/token-ngawur/menu").status_code, 404)

    def test_keranjang_dan_checkout(self):
        self.client.get(f"/t/{self.token1}")
        self.client.post(f"/t/{self.token1}/cart/add",
                         data={"item_id": self.kopi, "qty": 2, "choice": self.choice})
        page = self.client.get(f"/t/{self.token1}/cart")
        self.assertIn(b"Kopi Susu", page.data)
        response = self.client.post(
            f"/t/{self.token1}/checkout",
            data={"name": "Wafa", "phone": "0812", "method": "QRIS"},
            follow_redirects=True)
        self.assertEqual(response.status_code, 200)
        order = self.latest_order()
        self.assertEqual(order["subtotal"], 40000)
        self.assertEqual(order["status"], "PENDING")
        payment = self.services.db.execute(
            "SELECT * FROM payment WHERE order_id=?", (order["id"],)).fetchone()
        self.assertEqual(payment["method"], "QRIS")
        self.assertEqual(payment["status"], "UNPAID")

    def test_halaman_pelanggan_lain_dan_pembatalan(self):
        self.client.get(f"/t/{self.token1}")
        item_page = self.client.get(f"/t/{self.token1}/item/{self.kopi}")
        self.assertEqual(item_page.status_code, 200)
        self.assertIn(b"Gula", item_page.data)

        self.client.post(f"/t/{self.token1}/cart/add",
                         data={"item_id": self.nasi, "qty": 1})
        self.client.post(f"/t/{self.token1}/checkout",
                         data={"name": "Batal", "method": "CASH"})
        order = self.latest_order()

        self.assertEqual(self.client.get(f"/t/{self.token1}/orders").status_code, 200)
        self.assertEqual(
            self.client.get(f"/t/{self.token1}/order/{order['id']}/receipt").status_code, 200)

        self.client.post(f"/t/{self.token1}/order/{order['id']}/cancel",
                         data={"reason": "salah pesan"})
        self.assertEqual(self.services.orders.get(order["id"])["status"], "CANCELLED")

        session = self.services.db.execute(
            "SELECT id FROM table_session WHERE table_id=? AND status='OPEN'",
            (self.table1,)).fetchone()
        self.services.tables.close_session(session["id"])
        closed = self.client.get(f"/t/{self.token1}/menu", follow_redirects=True)
        self.assertIn(b"sudah ditutup", closed.data)

    def test_pesanan_meja_lain_tidak_bisa_diakses(self):
        _, session2 = self.services.tables.open_by_token(self.token2)
        cart = Cart(session2)
        cart.add_item(self.nasi, 1)
        order2 = self.services.orders.checkout(cart)
        self.client.get(f"/t/{self.token1}")
        self.assertEqual(
            self.client.get(f"/t/{self.token1}/order/{order2}").status_code, 404)

    # ---- guard staf ----
    def test_pelanggan_tidak_bisa_masuk_tampilan_staf(self):
        self.client.get(f"/t/{self.token1}")
        for path in ("/staff/cashier", "/staff/kitchen", "/staff/admin/menu"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 302)
            self.assertIn("/staff/login", response.headers["Location"])

    def test_role_membatasi_halaman(self):
        self.login("kasir", "kasir123")
        self.assertEqual(self.client.get("/staff/cashier").status_code, 200)
        self.assertEqual(self.client.get("/staff/kitchen").status_code, 403)
        self.assertEqual(self.client.get("/staff/admin/menu").status_code, 403)

        self.client.post("/staff/logout")
        self.login("dapur", "dapur123")
        self.assertEqual(self.client.get("/staff/kitchen").status_code, 200)
        self.assertEqual(self.client.get("/staff/cashier").status_code, 403)

    # ---- alur penuh ----
    def test_alur_lengkap_sampai_ulasan(self):
        customer = self.app.test_client()
        customer.get(f"/t/{self.token1}")
        customer.post(f"/t/{self.token1}/cart/add",
                      data={"item_id": self.nasi, "qty": 1})
        customer.post(f"/t/{self.token1}/checkout",
                      data={"name": "Pelanggan", "method": "CASH"})
        order = self.latest_order()

        # kasir mengonfirmasi
        self.login("kasir", "kasir123")
        self.client.post(f"/staff/orders/{order['id']}/confirm", follow_redirects=True)
        self.assertEqual(self.services.orders.get(order["id"])["status"], "CONFIRMED")

        # dapur memproses item
        self.client.post("/staff/logout")
        self.login("dapur", "dapur123")
        kitchen = self.client.get("/staff/kitchen")
        self.assertEqual(kitchen.status_code, 200)
        self.assertIn(order["order_number"].encode(), kitchen.data)
        item = self.services.db.execute(
            "SELECT id FROM order_item WHERE order_id=?", (order["id"],)).fetchone()
        self.client.post(f"/staff/kitchen/items/{item['id']}/status", data={"status": "PREPARING"})
        self.client.post(f"/staff/kitchen/items/{item['id']}/status", data={"status": "READY"})
        self.assertEqual(self.services.orders.get(order["id"])["status"], "READY")

        # kasir menyajikan lalu membayar
        self.client.post("/staff/logout")
        self.login("kasir", "kasir123")
        self.client.post(f"/staff/orders/{order['id']}/serve")
        self.client.post(f"/staff/orders/{order['id']}/pay", data={"method": "CASH"})
        self.assertEqual(self.services.orders.get(order["id"])["status"], "COMPLETED")

        # pelanggan memberi ulasan
        customer.post(f"/t/{self.token1}/order/{order['id']}/review",
                      data={"rating": 5, "comment": "Mantap"})
        review = self.services.db.execute(
            "SELECT * FROM review WHERE order_id=?", (order["id"],)).fetchone()
        self.assertEqual(review["rating"], 5)
        completed_page = customer.get(f"/t/{self.token1}/order/{order['id']}")
        self.assertEqual(completed_page.status_code, 200)
        self.assertIn("Mantap".encode(), completed_page.data)

        self.login("admin", "admin123")
        reviews_page = self.client.get("/staff/admin/reviews")
        self.assertEqual(reviews_page.status_code, 200)
        self.assertIn("Mantap".encode(), reviews_page.data)

    # ---- admin ----
    def test_admin_bisa_buka_semua_halaman(self):
        self.login("admin", "admin123")
        for path in ("/staff/admin/", "/staff/admin/menu", "/staff/admin/tables",
                     "/staff/admin/staff", "/staff/admin/vouchers", "/staff/admin/reviews",
                     "/staff/admin/reports"):
            self.assertEqual(self.client.get(path).status_code, 200, path)
        qr = self.client.get(f"/staff/admin/tables/{self.table1}/qr")
        self.assertEqual(qr.status_code, 200)
        self.assertIn(b"<svg", qr.data)
        self.assertIn(b"localhost", qr.data)  # peringatan saat QR berisi alamat lokal
        self.app.config["PUBLIC_BASE_URL"] = "http://192.168.1.35:5000"
        qr = self.client.get(f"/staff/admin/tables/{self.table1}/qr")
        self.assertIn(b"http://192.168.1.35:5000/t/", qr.data)


class CsrfTest(unittest.TestCase):
    def setUp(self):
        self.app = create_web_app(":memory:", secret_key="test-secret")
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()
        self.services = self.app.extensions["cavein"]
        self.services.auth.create_staff("Admin", "admin", "admin123", "ADMIN")

    def tearDown(self):
        self.services.db.close()

    def _csrf(self, path="/staff/login"):
        html = self.client.get(path).get_data(as_text=True)
        match = re.search(r'name="_csrf" value="([^"]+)"', html)
        return match.group(1)

    def test_post_tanpa_token_ditolak(self):
        response = self.client.post("/staff/login",
                                    data={"username": "admin", "password": "admin123"})
        self.assertEqual(response.status_code, 400)

    def test_login_dengan_token_berhasil(self):
        token = self._csrf()
        response = self.client.post("/staff/login",
                                    data={"_csrf": token, "username": "admin",
                                          "password": "admin123"})
        self.assertEqual(response.status_code, 302)
        self.assertIn("/staff", response.headers["Location"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
