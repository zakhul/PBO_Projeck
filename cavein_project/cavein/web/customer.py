"""Antarmuka pelanggan: scan QR meja, lihat menu, pesan, pantau status.

Semua route di sini hanya bisa menyentuh sesi meja dari token QR yang dibuka.
Tidak ada satu pun route pelanggan yang memberi akses ke data staf.
"""
from __future__ import annotations

from flask import (Blueprint, abort, flash, g, jsonify, redirect, render_template,
                   request, session, url_for)

from ..core import CaveinError, OrderStatus, PaymentMethod, compute_totals
from ..orders import CUSTOMER_CANCELLABLE, Cart
from . import services
from .helpers import (cart_lines, cart_subtotal, order_items, payment_of,
                      review_of, session_orders, table_by_token)

bp = Blueprint("customer", __name__)


def _cart_key(token: str) -> str:
    return f"cart:{token}"


def _load_cart(token: str, session_id: int) -> Cart:
    cart = Cart(session_id)
    for row in session.get(_cart_key(token), []):
        cart.add_item(row["item"], row["qty"], row.get("choices", []), row.get("note", ""))
    return cart


def _save_cart(token: str, cart: Cart) -> None:
    session[_cart_key(token)] = [
        {"item": it.menu_item_id, "qty": it.quantity,
         "choices": list(it.choice_ids), "note": it.note}
        for it in cart.items
    ]
    session.modified = True


def _own_order(order_id: int):
    """Ambil pesanan dan pastikan ia milik sesi meja yang sedang dibuka."""
    try:
        order = services().orders.get(order_id)
    except CaveinError:
        abort(404)
    if order["session_id"] != g.session_id:
        abort(404)
    return order


def _customer_id(db, name: str, phone: str, email: str) -> int | None:
    if not (name or phone or email):
        return None
    if phone:
        row = db.execute("SELECT id FROM customer WHERE phone=?", (phone,)).fetchone()
        if row:
            with db:
                db.execute(
                    "UPDATE customer SET name=COALESCE(NULLIF(?,''), name),"
                    " email=COALESCE(NULLIF(?,''), email) WHERE id=?",
                    (name, email, row["id"]))
            return row["id"]
    with db:
        cur = db.execute(
            "INSERT INTO customer(name, phone, email) VALUES (?,?,?)",
            (name or None, phone or None, email or None))
    return cur.lastrowid


# ---- konteks meja untuk semua route /t/<token>/... ----
@bp.before_request
def _resolve_table():
    token = (request.view_args or {}).get("token")
    if not token:
        return None
    db = services().db
    table = table_by_token(db, token)
    if table is None:
        abort(404)
    g.table = table
    g.table_token = token
    g.session = db.execute(
        "SELECT * FROM table_session WHERE table_id=? AND status='OPEN'",
        (table["id"],)).fetchone()
    g.session_id = g.session["id"] if g.session else None
    if g.session is None and request.endpoint not in {"customer.scan", "customer.closed"}:
        return redirect(url_for("customer.closed", token=token))
    return None


# ---- halaman umum ----
@bp.get("/")
def home():
    return render_template("home.html")


# ---- alur pelanggan ----
@bp.get("/t/<token>")
def scan(token):
    """Titik masuk QR: buka sesi meja (atau pakai yang aktif) lalu ke menu."""
    services().tables.open_by_token(token)
    return redirect(url_for("customer.menu", token=token))


@bp.get("/t/<token>/closed")
def closed(token):
    return render_template("customer/closed.html", table=g.table)


@bp.get("/t/<token>/menu")
def menu(token):
    db = services().db
    category_id = request.args.get("category", type=int)
    keyword = (request.args.get("q") or "").strip() or None
    max_price = request.args.get("max_price", type=int)
    vegetarian = request.args.get("vegetarian") == "1"
    items = services().menu.list_menu(
        category_id=category_id, keyword=keyword, max_price=max_price,
        vegetarian=vegetarian or None)
    categories = db.execute(
        "SELECT * FROM category ORDER BY display_order, name").fetchall()
    return render_template(
        "customer/menu.html", table=g.table, categories=categories, items=items,
        active_category=category_id, keyword=keyword or "", max_price=max_price,
        vegetarian=vegetarian)


@bp.get("/t/<token>/item/<int:item_id>")
def item(token, item_id):
    db = services().db
    row = db.execute(
        "SELECT m.*, c.name AS category FROM menu_item m"
        " JOIN category c ON c.id=m.category_id WHERE m.id=?", (item_id,)).fetchone()
    if row is None:
        abort(404)
    options = services().menu.options_of(item_id)
    return render_template("customer/item.html", table=g.table, item=row, options=options)


# ---- keranjang ----
@bp.post("/t/<token>/cart/add")
def cart_add(token):
    item_id = request.form.get("item_id", type=int)
    if item_id is None:
        flash("Menu tidak valid.", "error")
        return redirect(url_for("customer.menu", token=token))
    qty = max(1, min(request.form.get("qty", 1, type=int) or 1, 99))
    note = (request.form.get("note") or "").strip()
    choices = tuple(request.form.getlist("choice", type=int))
    cart = _load_cart(token, g.session_id)
    cart.add_item(item_id, qty, choices, note)
    try:
        services().orders.price_cart(cart)  # validasi opsi wajib, menu habis, dll.
    except CaveinError as exc:
        flash(str(exc), "error")
        return redirect(url_for("customer.item", token=token, item_id=item_id))
    _save_cart(token, cart)
    flash("Ditambahkan ke keranjang.", "success")
    return redirect(url_for("customer.menu", token=token))


@bp.get("/t/<token>/cart")
def cart(token):
    cart_obj = _load_cart(token, g.session_id)
    lines = cart_lines(services().db, cart_obj)
    subtotal = cart_subtotal(lines)
    tax, service, total = compute_totals(subtotal)
    return render_template(
        "customer/cart.html", table=g.table, lines=lines, subtotal=subtotal,
        tax=tax, service=service, total=total,
        methods=[m.value for m in PaymentMethod])


@bp.post("/t/<token>/cart/update")
def cart_update(token):
    index = request.form.get("index", type=int)
    qty = request.form.get("qty", type=int)
    cart_obj = _load_cart(token, g.session_id)
    if index is not None and 0 <= index < len(cart_obj.items):
        cart_obj.update_quantity(index, qty or 0)
        _save_cart(token, cart_obj)
    return redirect(url_for("customer.cart", token=token))


@bp.post("/t/<token>/cart/remove")
def cart_remove(token):
    index = request.form.get("index", type=int)
    cart_obj = _load_cart(token, g.session_id)
    if index is not None and 0 <= index < len(cart_obj.items):
        cart_obj.remove_item(index)
        _save_cart(token, cart_obj)
    return redirect(url_for("customer.cart", token=token))


@bp.post("/t/<token>/checkout")
def checkout(token):
    db, orders = services().db, services().orders
    cart_obj = _load_cart(token, g.session_id)
    name = (request.form.get("name") or "").strip()
    phone = (request.form.get("phone") or "").strip()
    email = (request.form.get("email") or "").strip()
    method = request.form.get("method", PaymentMethod.CASH.value)
    try:
        method = PaymentMethod(method).value
    except ValueError:
        method = PaymentMethod.CASH.value

    customer_id = _customer_id(db, name, phone, email)
    try:
        order_id = orders.checkout(cart_obj, customer_id)
    except CaveinError as exc:
        flash(str(exc), "error")
        return redirect(url_for("customer.cart", token=token))
    order = orders.get(order_id)
    # Niat pembayaran pelanggan; kasir yang mengeksekusi pembayaran.
    with db:
        db.execute(
            "INSERT INTO payment(order_id, method, amount, status) VALUES (?,?,?,'UNPAID')",
            (order_id, method, order["total_amount"]))
    _save_cart(token, cart_obj)
    flash(f"Pesanan {order['order_number']} dibuat. Tunjukkan nomor ini ke kasir.", "success")
    return redirect(url_for("customer.order", token=token, order_id=order_id))


# ---- riwayat & status pesanan ----
@bp.get("/t/<token>/orders")
def orders_list(token):
    orders = session_orders(services().db, g.session_id)
    return render_template("customer/orders.html", table=g.table, orders=orders)


@bp.get("/t/<token>/order/<int:order_id>")
def order(token, order_id):
    db = services().db
    row = _own_order(order_id)
    items = order_items(db, order_id)
    payment = payment_of(db, order_id)
    review = review_of(db, order_id)
    cancellable = (OrderStatus(row["status"]) in CUSTOMER_CANCELLABLE
                   and (payment is None or payment["status"] != "PAID"))
    return render_template(
        "customer/order.html", table=g.table, order=row, items=items, payment=payment,
        review=review, cancellable=cancellable)


@bp.post("/t/<token>/order/<int:order_id>/cancel")
def order_cancel(token, order_id):
    _own_order(order_id)
    reason = (request.form.get("reason") or "").strip()
    try:
        services().orders.cancel(order_id, reason, by_customer=True)
        flash("Pesanan dibatalkan.", "success")
    except CaveinError as exc:
        flash(str(exc), "error")
    return redirect(url_for("customer.order", token=token, order_id=order_id))


@bp.post("/t/<token>/order/<int:order_id>/review")
def order_review(token, order_id):
    _own_order(order_id)
    rating = request.form.get("rating", type=int) or 0
    comment = (request.form.get("comment") or "").strip()
    try:
        services().orders.add_review(order_id, rating, comment)
        flash("Terima kasih atas ulasannya.", "success")
    except CaveinError as exc:
        flash(str(exc), "error")
    return redirect(url_for("customer.order", token=token, order_id=order_id))


@bp.get("/t/<token>/order/<int:order_id>/receipt")
def order_receipt(token, order_id):
    _own_order(order_id)
    text = services().payments.receipt(order_id)
    return render_template("customer/receipt.html", table=g.table, text=text, order_id=order_id)


@bp.get("/t/<token>/order/<int:order_id>/status.json")
def order_status(token, order_id):
    row = _own_order(order_id)
    items = order_items(services().db, order_id)
    return jsonify({
        "status": row["status"],
        "items": [{"id": it["id"], "name": it["name"], "status": it["status"]} for it in items],
    })
