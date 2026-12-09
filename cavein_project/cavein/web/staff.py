"""Antarmuka staf: login, kasir, dan layar dapur."""
from __future__ import annotations

import secrets

from flask import (Blueprint, flash, g, redirect, render_template, request,
                   session, url_for)

from ..core import OrderStatus, PaymentMethod, Role
from . import services
from .auth import current_staff, staff_required
from .helpers import (active_orders, open_sessions, order_items, payment_of)

bp = Blueprint("staff", __name__, url_prefix="/staff")


def _safe_next(target: str | None) -> str | None:
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return None


@bp.get("/login")
def login():
    if current_staff() is not None:
        return redirect(url_for("staff.index"))
    return render_template("staff/login.html", next=request.args.get("next", ""))


@bp.post("/login")
def login_post():
    username = (request.form.get("username") or "").strip()
    password = request.form.get("password") or ""
    row = services().auth.login(username, password)
    if row is None:
        flash("Username atau password salah, atau akun tidak aktif.", "error")
        return redirect(url_for("staff.login", next=request.form.get("next", "")))
    session["staff_id"] = row["id"]
    session["_csrf"] = secrets.token_urlsafe(32)  # rotasi token setelah login
    flash(f"Selamat datang, {row['name']}.", "success")
    return redirect(_safe_next(request.form.get("next")) or url_for("staff.index"))


@bp.post("/logout")
def logout():
    session.pop("staff_id", None)
    flash("Kamu sudah keluar.", "success")
    return redirect(url_for("staff.login"))


@bp.get("")
@staff_required()
def index():
    role = g.staff["role"]
    if role == Role.ADMIN.value:
        return redirect(url_for("admin.dashboard"))
    if role == Role.KITCHEN.value:
        return redirect(url_for("staff.kitchen"))
    return redirect(url_for("staff.cashier"))


# ---- kasir ----
@bp.get("/cashier")
@staff_required(Role.CASHIER, Role.ADMIN)
def cashier():
    db = services().db
    orders = active_orders(db)
    by_session: dict[int, list] = {}
    for order in orders:
        by_session.setdefault(order["session_id"], []).append(order)
    return render_template(
        "staff/cashier.html", sessions=open_sessions(db), orders_by_session=by_session,
        items_by_order={o["id"]: order_items(db, o["id"]) for o in orders},
        payments={o["id"]: payment_of(db, o["id"]) for o in orders},
        methods=[m.value for m in PaymentMethod])


@bp.post("/orders/<int:order_id>/confirm")
@staff_required(Role.CASHIER, Role.ADMIN)
def order_confirm(order_id):
    services().auth.require(g.staff["role"], "order.confirm")
    services().orders.confirm(order_id, g.staff["id"])
    flash("Pesanan dikonfirmasi dan dikirim ke dapur.", "success")
    return redirect(url_for("staff.cashier"))


@bp.post("/orders/<int:order_id>/cancel")
@staff_required(Role.CASHIER, Role.ADMIN)
def order_cancel(order_id):
    services().auth.require(g.staff["role"], "order.cancel")
    reason = (request.form.get("reason") or "").strip()
    services().orders.cancel(order_id, reason)
    flash("Pesanan dibatalkan.", "success")
    return redirect(url_for("staff.cashier"))


@bp.post("/orders/<int:order_id>/voucher")
@staff_required(Role.CASHIER, Role.ADMIN)
def order_voucher(order_id):
    services().auth.require(g.staff["role"], "voucher.apply")
    code = (request.form.get("code") or "").strip()
    discount = services().vouchers.apply(order_id, code)
    flash(f"Voucher diterapkan: potongan Rp{discount:,}".replace(",", "."), "success")
    return redirect(url_for("staff.cashier"))


@bp.post("/orders/<int:order_id>/pay")
@staff_required(Role.CASHIER, Role.ADMIN)
def order_pay(order_id):
    services().auth.require(g.staff["role"], "payment.process")
    method = request.form.get("method", PaymentMethod.CASH.value)
    ref = (request.form.get("ref") or "").strip() or None
    status = services().payments.pay(order_id, method, ref)
    if status.value == "PAID":
        flash("Pembayaran berhasil.", "success")
    else:
        flash("Pembayaran gagal. Coba lagi.", "error")
    return redirect(url_for("staff.cashier"))


@bp.post("/orders/<int:order_id>/serve")
@staff_required(Role.CASHIER, Role.ADMIN)
def order_serve(order_id):
    services().orders.serve(order_id)
    flash("Pesanan ditandai sudah disajikan.", "success")
    return redirect(url_for("staff.cashier"))


@bp.get("/orders/<int:order_id>/receipt")
@staff_required()
def order_receipt(order_id):
    order = services().orders.get(order_id)
    text = services().payments.receipt(order_id)
    return render_template("staff/receipt.html", order=order, text=text)


@bp.post("/sessions/<int:session_id>/close")
@staff_required(Role.CASHIER, Role.ADMIN)
def session_close(session_id):
    services().auth.require(g.staff["role"], "session.close")
    services().tables.close_session(session_id)
    flash("Sesi meja ditutup dan meja kembali tersedia.", "success")
    return redirect(url_for("staff.cashier"))


# ---- dapur ----
@bp.get("/kitchen")
@staff_required(Role.KITCHEN, Role.ADMIN)
def kitchen():
    db = services().db
    return render_template(
        "staff/kitchen.html", queue=services().kitchen.queue(),
        sold_out=db.execute(
            "SELECT id, name FROM menu_item WHERE is_available=0 ORDER BY name").fetchall(),
        available=db.execute(
            "SELECT id, name FROM menu_item WHERE is_available=1 ORDER BY name").fetchall())


@bp.post("/kitchen/items/<int:item_id>/status")
@staff_required(Role.KITCHEN, Role.ADMIN)
def kitchen_item_status(item_id):
    services().auth.require(g.staff["role"], "kitchen.update")
    status = OrderStatus(request.form.get("status", ""))
    services().kitchen.set_item_status(item_id, status)
    flash(f"Status item diubah menjadi {status.value}.", "success")
    return redirect(url_for("staff.kitchen"))


@bp.post("/kitchen/menu/<int:item_id>/availability")
@staff_required(Role.KITCHEN, Role.ADMIN)
def kitchen_availability(item_id):
    services().auth.require(g.staff["role"], "menu.soldout")
    available = request.form.get("available") == "1"
    services().menu.set_availability(item_id, available)
    flash("Ketersediaan menu diperbarui.", "success")
    return redirect(url_for("staff.kitchen"))
