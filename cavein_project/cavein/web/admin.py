"""Dashboard admin: menu, meja & QR, staf, voucher, dan laporan."""
from __future__ import annotations

import io
from datetime import date

from flask import (Blueprint, abort, current_app, flash, redirect, render_template,
                   request, url_for)

from ..core import Role
from . import services
from .auth import check_staff
from .helpers import open_sessions

bp = Blueprint("admin", __name__, url_prefix="/staff/admin")


@bp.before_request
def _admin_only():
    # Satu guard untuk seluruh blueprint: hanya ADMIN yang boleh lewat.
    return check_staff(Role.ADMIN)


def _qr_svg(data: str) -> str:
    import qrcode
    import qrcode.image.svg

    img = qrcode.make(data, image_factory=qrcode.image.svg.SvgPathImage,
                      box_size=10, border=2)
    buf = io.BytesIO()
    img.save(buf)
    return buf.getvalue().decode("utf-8")


@bp.get("/")
def dashboard():
    db = services().db
    today = date.today().isoformat()
    stats = db.execute(
        "SELECT (SELECT COUNT(*) FROM menu_item) AS menu_items,"
        " (SELECT COUNT(*) FROM dining_table) AS tables,"
        " (SELECT COUNT(*) FROM table_session WHERE status='OPEN') AS open_sessions,"
        " (SELECT COUNT(*) FROM orders WHERE status NOT IN ('COMPLETED','CANCELLED')) AS active_orders,"
        " (SELECT COALESCE(SUM(amount),0) FROM payment"
        "   WHERE status='PAID' AND substr(paid_at,1,10)=?) AS today_revenue",
        (today,)).fetchone()
    return render_template("admin/dashboard.html", stats=stats, sessions=open_sessions(db))


# ---- menu ----
@bp.get("/menu")
def menu():
    db = services().db
    categories = db.execute(
        "SELECT * FROM category ORDER BY display_order, name").fetchall()
    items = db.execute(
        "SELECT m.*, c.name AS category FROM menu_item m"
        " JOIN category c ON c.id=m.category_id ORDER BY c.display_order, m.name").fetchall()
    options = db.execute(
        "SELECT mo.*, m.name AS item_name,"
        " (SELECT GROUP_CONCAT(oc.label || ':' || oc.extra_price, ', ')"
        "   FROM option_choice oc WHERE oc.menu_option_id=mo.id) AS choices"
        " FROM menu_option mo JOIN menu_item m ON m.id=mo.menu_item_id"
        " ORDER BY m.name, mo.id").fetchall()
    return render_template(
        "admin/menu.html", categories=categories, items=items, options=options)


@bp.post("/menu/categories")
def add_category():
    name = (request.form.get("name") or "").strip()
    order = request.form.get("display_order", 0, type=int)
    if not name:
        flash("Nama kategori wajib diisi.", "error")
        return redirect(url_for("admin.menu"))
    services().menu.add_category(name, order)
    flash(f"Kategori '{name}' ditambahkan.", "success")
    return redirect(url_for("admin.menu"))


@bp.post("/menu/items")
def add_item():
    category_id = request.form.get("category_id", type=int)
    name = (request.form.get("name") or "").strip()
    price = request.form.get("price", type=int)
    description = (request.form.get("description") or "").strip()
    image_url = (request.form.get("image_url") or "").strip()
    vegetarian = request.form.get("vegetarian") == "1"
    if not (category_id and name and price is not None):
        flash("Kategori, nama, dan harga wajib diisi.", "error")
        return redirect(url_for("admin.menu"))
    services().menu.add_item(category_id, name, price, description, image_url,
                             vegetarian=vegetarian)
    flash(f"Menu '{name}' ditambahkan.", "success")
    return redirect(url_for("admin.menu"))


@bp.post("/menu/options")
def add_option():
    item_id = request.form.get("item_id", type=int)
    name = (request.form.get("name") or "").strip()
    required = request.form.get("required") == "1"
    raw = request.form.get("choices") or ""
    choices: list[tuple[str, int]] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        label, _, extra = line.partition(":")
        try:
            choices.append((label.strip(), int(extra.strip() or 0)))
        except ValueError:
            flash(f"Baris pilihan tidak valid: '{line}' (contoh: Pedas: 2000).", "error")
            return redirect(url_for("admin.menu"))
    if not (item_id and name and choices):
        flash("Menu, nama opsi, dan minimal satu pilihan wajib diisi.", "error")
        return redirect(url_for("admin.menu"))
    services().menu.add_option(item_id, name, choices, required)
    flash(f"Opsi '{name}' ditambahkan.", "success")
    return redirect(url_for("admin.menu"))


@bp.post("/menu/items/<int:item_id>/price")
def update_price(item_id):
    price = request.form.get("price", type=int)
    if price is None:
        flash("Harga tidak valid.", "error")
    else:
        services().menu.update_price(item_id, price)
        flash("Harga diperbarui.", "success")
    return redirect(url_for("admin.menu"))


@bp.post("/menu/items/<int:item_id>/availability")
def update_availability(item_id):
    available = request.form.get("available") == "1"
    services().menu.set_availability(item_id, available)
    flash("Ketersediaan menu diperbarui.", "success")
    return redirect(url_for("admin.menu"))


# ---- meja & QR ----
@bp.get("/tables")
def tables():
    db = services().db
    rows = db.execute(
        "SELECT t.*, (SELECT s.id FROM table_session s"
        "  WHERE s.table_id=t.id AND s.status='OPEN') AS open_session"
        " FROM dining_table t ORDER BY t.number").fetchall()
    return render_template("admin/tables.html", tables=rows)


@bp.post("/tables/add")
def add_table():
    number = request.form.get("number", type=int)
    capacity = request.form.get("capacity", 4, type=int)
    if number is None:
        flash("Nomor meja wajib diisi.", "error")
        return redirect(url_for("admin.tables"))
    services().tables.add_table(number, capacity or 4)
    flash(f"Meja {number} ditambahkan.", "success")
    return redirect(url_for("admin.tables"))


@bp.get("/tables/<int:table_id>/qr")
def table_qr(table_id):
    row = services().db.execute(
        "SELECT * FROM dining_table WHERE id=?", (table_id,)).fetchone()
    if row is None:
        abort(404)
    path = url_for("customer.scan", token=row["qr_code"])
    base = current_app.config.get("PUBLIC_BASE_URL") or ""
    url = f"{base}{path}" if base else url_for("customer.scan", token=row["qr_code"], _external=True)
    return render_template("admin/table_qr.html", table=row, url=url, svg=_qr_svg(url))


# ---- staf ----
@bp.get("/staff")
def staff():
    rows = services().db.execute(
        "SELECT * FROM staff ORDER BY role, name").fetchall()
    return render_template("admin/staff.html", staff=rows,
                           roles=[r.value for r in Role])


@bp.post("/staff/add")
def add_staff():
    name = (request.form.get("name") or "").strip()
    username = (request.form.get("username") or "").strip()
    password = request.form.get("password") or ""
    role = request.form.get("role", Role.CASHIER.value)
    if not (name and username and password):
        flash("Nama, username, dan password wajib diisi.", "error")
        return redirect(url_for("admin.staff"))
    services().auth.create_staff(name, username, password, role)
    flash(f"Akun '{username}' dibuat.", "success")
    return redirect(url_for("admin.staff"))


@bp.post("/staff/<int:staff_id>/active")
def staff_active(staff_id):
    active = request.form.get("active") == "1"
    db = services().db
    with db:
        cur = db.execute("UPDATE staff SET is_active=? WHERE id=?", (int(active), staff_id))
    flash("Status akun diperbarui." if cur.rowcount else "Staf tidak ditemukan.",
          "success" if cur.rowcount else "error")
    return redirect(url_for("admin.staff"))


# ---- voucher ----
@bp.get("/vouchers")
def vouchers():
    rows = services().db.execute(
        "SELECT * FROM voucher ORDER BY id DESC").fetchall()
    return render_template("admin/vouchers.html", vouchers=rows)


@bp.post("/vouchers/add")
def add_voucher():
    code = (request.form.get("code") or "").strip()
    discount_type = request.form.get("discount_type", "PERCENT")
    value = request.form.get("value", type=int)
    min_purchase = request.form.get("min_purchase", 0, type=int) or 0
    quota = request.form.get("quota", 1, type=int) or 1
    valid_from = (request.form.get("valid_from") or "").strip() or None
    valid_until = (request.form.get("valid_until") or "").strip() or None
    if not (code and value):
        flash("Kode dan nilai voucher wajib diisi.", "error")
        return redirect(url_for("admin.vouchers"))
    services().vouchers.create(code, discount_type, value, min_purchase,
                               valid_from, valid_until, quota)
    flash(f"Voucher '{code}' dibuat.", "success")
    return redirect(url_for("admin.vouchers"))


# ---- laporan ----
@bp.get("/reports")
def reports():
    service = services().reports
    return render_template(
        "admin/reports.html",
        daily=service.sales("day"), monthly=service.sales("month"),
        top_items=service.top_items(10), by_method=service.revenue_by_method())


# ---- ulasan pelanggan ----
@bp.get("/reviews")
def reviews():
    db = services().db
    rows = db.execute(
        "SELECT r.*, o.order_number, o.total_amount, t.number AS table_number"
        " FROM review r JOIN orders o ON o.id=r.order_id"
        " JOIN table_session s ON s.id=o.session_id"
        " JOIN dining_table t ON t.id=s.table_id"
        " ORDER BY r.created_at DESC, r.id DESC").fetchall()
    summary = db.execute(
        "SELECT COUNT(*) AS total, COALESCE(AVG(rating),0) AS average FROM review").fetchone()
    distribution = {row["rating"]: row["total"] for row in db.execute(
        "SELECT rating, COUNT(*) AS total FROM review"
        " GROUP BY rating ORDER BY rating DESC")}
    return render_template("admin/reviews.html", reviews=rows, summary=summary,
                           distribution=distribution)
