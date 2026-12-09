"""Isi database demo Cavein: menu, meja, akun staf, dan voucher.

Jalankan sekali:  python seed.py
Database tersimpan di instance/cavein.db (sama dengan yang dipakai run.py).
"""
from __future__ import annotations

from pathlib import Path

from cavein import create_app

DB_PATH = Path(__file__).resolve().parent / "instance" / "cavein.db"


def main() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    app = create_app(str(DB_PATH))
    if app.db.execute("SELECT COUNT(*) FROM menu_item").fetchone()[0]:
        print(f"Database {DB_PATH} sudah berisi data. Seed dilewati.")
        return

    menu = app.menu
    makanan = menu.add_category("Makanan", 1)
    minuman = menu.add_category("Minuman", 2)
    dessert = menu.add_category("Dessert", 3)

    nasgor = menu.add_item(makanan, "Nasi Goreng Cavein", 30000,
                           "Nasi goreng kampung dengan telur mata sapi dan kerupuk.")
    menu.add_option(nasgor, "Level pedas", [("Sedang", 0), ("Pedas", 0), ("Extra pedas", 2000)],
                    required=True)
    menu.add_option(nasgor, "Topping", [("Telur tambah", 5000), ("Ayam suwir", 7000)])

    mie = menu.add_item(makanan, "Mie Goreng Jawa", 28000, "Mie goreng manis gurih dengan sayur.")
    menu.add_option(mie, "Level pedas", [("Sedang", 0), ("Pedas", 0)], required=True)

    ayam = menu.add_item(makanan, "Ayam Bakar Sambal Ijo", 38000,
                         "Ayam bakar dengan sambal ijo dan lalapan.")
    salad = menu.add_item(makanan, "Salad Buah", 25000, "Potongan buah segar dengan dressing yogurt.",
                          vegetarian=True)

    kopi = menu.add_item(minuman, "Kopi Susu", 22000, "Espresso, susu segar, dan gula aren.")
    menu.add_option(kopi, "Gula", [("Normal", 0), ("Less sugar", 0)], required=True)
    menu.add_option(kopi, "Topping", [("Extra shot", 5000), ("Boba", 4000)])

    menu.add_item(minuman, "Es Teh Manis", 10000)
    menu.add_item(minuman, "Matcha Latte", 26000, "Matcha Jepang dengan susu.")
    menu.add_item(minuman, "Air Mineral", 6000)

    menu.add_item(dessert, "Pisang Goreng Keju", 18000)
    menu.add_item(dessert, "Brownies Cokelat", 20000)

    # Meja 1-8, masing-masing dapat token QR acak.
    for number in range(1, 9):
        app.tables.add_table(number, 4 if number <= 6 else 6)

    app.auth.create_staff("Admin Cavein", "admin", "admin123", "ADMIN")
    app.auth.create_staff("Rina Kasir", "kasir", "kasir123", "CASHIER")
    app.auth.create_staff("Budi Dapur", "dapur", "dapur123", "KITCHEN")

    app.vouchers.create("HEMAT10", "PERCENT", 10, min_purchase=50000, quota=20)
    app.vouchers.create("DISKON5K", "FIXED", 5000, min_purchase=30000, quota=10)

    print(f"Seed selesai: {DB_PATH}")
    print("Akun demo -> admin/admin123, kasir/kasir123, dapur/dapur123")


if __name__ == "__main__":
    main()
