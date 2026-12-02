import os
import tempfile
import unittest

_TMP = tempfile.TemporaryDirectory()
os.environ["DB_PATH"] = os.path.join(_TMP.name, "ads-test.sqlite3")
os.environ["ADMIN_IDS"] = "1001,1002"

import ads_app


class AdsBotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with ads_app.db() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS memberships (user_id INTEGER PRIMARY KEY)")
            conn.execute("INSERT OR IGNORE INTO memberships(user_id) VALUES(77)")
        ads_app.init_db()

    def test_database_tables_created_without_vip_table_deletion(self):
        with ads_app.db() as conn:
            names = {r["name"] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )}
        self.assertIn("ads_orders", names)
        self.assertIn("ads_publishers", names)
        self.assertIn("ads_order_events", names)
        self.assertIn("memberships", names)

    def test_policy_flags_betting_and_gambling_terms(self):
        self.assertTrue(ads_app.is_restricted("Yeni bahis kuponu ve oranlar"))
        self.assertTrue(ads_app.is_restricted("sports betting offer"))
        self.assertTrue(ads_app.is_restricted("online casino bonus"))

    def test_policy_allows_ordinary_business_copy(self):
        self.assertFalse(ads_app.is_restricted("Yeni mağazamız açıldı, ürünlerimizi keşfedin."))

    def test_admin_authorization(self):
        self.assertTrue(ads_app.is_admin(1001))
        self.assertFalse(ads_app.is_admin(9999))

    def test_orders_are_scoped_by_customer_id(self):
        with ads_app.db() as conn:
            conn.execute("""INSERT INTO ads_orders
                (customer_id,order_type,channel_url,category,creative,budget,preferred_dates,
                 contact,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (111, "placement", "https://t.me/a", "İşletme", "Tanıtım", 1000,
                 "Aralık", "@a", ads_app.now(), ads_app.now()))
            conn.execute("""INSERT INTO ads_orders
                (customer_id,order_type,channel_url,category,creative,budget,preferred_dates,
                 contact,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (222, "placement", "https://t.me/b", "İşletme", "Tanıtım", 2000,
                 "Aralık", "@b", ads_app.now(), ads_app.now()))
            rows = conn.execute("SELECT order_id FROM ads_orders WHERE customer_id=?", (111,)).fetchall()
        self.assertEqual(len(rows), 1)


if __name__ == "__main__":
    unittest.main()
