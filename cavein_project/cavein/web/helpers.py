"""Query dan format kecil yang dipakai bersama oleh blueprint web."""
from __future__ import annotations

import sqlite3
from datetime import datetime

from ..core import rupiah

STATUS_LABELS = {
    "PENDING": "Menunggu konfirmasi",
    "CONFIRMED": "Dikonfirmasi",
    "PREPARING": "Diproses",
    "READY": "Siap disajikan",
    "SERVED": "Disajikan",
    "COMPLETED": "Selesai",
    "CANCELLED": "Dibatalkan",
}
STATUS_TONES = {
    "PENDING": "warn",
    "CONFIRMED": "info",
    "PREPARING": "info",
    "READY": "ok",
    "SERVED": "ok",
    "COMPLETED": "ok",
    "CANCELLED": "danger",
}
PAYMENT_LABELS = {
    "UNPAID": "Belum dibayar",
    "PAID": "Lunas",
    "FAILED": "Gagal",
    "REFUNDED": "Refund",
}
PAYMENT_TONES = {"UNPAID": "warn", "PAID": "ok", "FAILED": "danger", "REFUNDED": "muted"}
METHOD_LABELS = {
    "CASH": "Tunai di kasir",
    "QRIS": "QRIS",
    "EWALLET": "E-wallet",
    "CARD": "Kartu",
}
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "Mei", "Jun",
           "Jul", "Agu", "Sep", "Okt", "Nov", "Des")


# ---- format ----
def status_label(value: str) -> str:
    return STATUS_LABELS.get(value, value)


def status_tone(value: str) -> str:
    return STATUS_TONES.get(value, "muted")


def payment_label(value: str | None) -> str:
    return PAYMENT_LABELS.get(value or "", "Belum ada pembayaran")


def payment_tone(value: str | None) -> str:
    return PAYMENT_TONES.get(value or "", "muted")


def method_label(value: str | None) -> str:
    return METHOD_LABELS.get(value or "", value or "-")


def datetime_id(value: str | None) -> str:
    if not value:
        return "-"
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return value
    return f"{dt.day:02d} {_MONTHS[dt.month - 1]} {dt.year} {dt:%H:%M}"


# ---- meja & sesi ----
def table_by_token(db: sqlite3.Connection, token: str) -> sqlite3.Row | None:
    return db.execute(
        "SELECT * FROM dining_table WHERE qr_code=?", (token,)).fetchone()


def open_sessions(db: sqlite3.Connection) -> list[sqlite3.Row]:
    return db.execute(
        "SELECT s.id, s.opened_at, t.number AS table_number, t.capacity,"
        " (SELECT COALESCE(SUM(o.total_amount),0) FROM orders o"
        "   WHERE o.session_id=s.id AND o.status!='CANCELLED') AS bill,"
        " (SELECT COUNT(*) FROM orders o WHERE o.session_id=s.id"
        "   AND o.status NOT IN ('COMPLETED','CANCELLED')) AS active_orders"
        " FROM table_session s JOIN dining_table t ON t.id=s.table_id"
        " WHERE s.status='OPEN' ORDER BY t.number").fetchall()


# ---- pesanan ----
def order_items(db: sqlite3.Connection, order_id: int) -> list[sqlite3.Row]:
    return db.execute(
        "SELECT oi.*, mi.name, mi.image_url,"
        " COALESCE((SELECT GROUP_CONCAT(oc.label, ', ')"
        "   FROM order_item_choice c JOIN option_choice oc ON oc.id=c.option_choice_id"
        "   WHERE c.order_item_id=oi.id), '') AS options,"
        " COALESCE((SELECT SUM(c.extra_price) FROM order_item_choice c"
        "   WHERE c.order_item_id=oi.id), 0) AS extra"
        " FROM order_item oi JOIN menu_item mi ON mi.id=oi.menu_item_id"
        " WHERE oi.order_id=? ORDER BY oi.id", (order_id,)).fetchall()


def payment_of(db: sqlite3.Connection, order_id: int) -> sqlite3.Row | None:
    return db.execute(
        "SELECT * FROM payment WHERE order_id=?", (order_id,)).fetchone()


def review_of(db: sqlite3.Connection, order_id: int) -> sqlite3.Row | None:
    return db.execute(
        "SELECT * FROM review WHERE order_id=?", (order_id,)).fetchone()


def session_orders(db: sqlite3.Connection, session_id: int) -> list[sqlite3.Row]:
    return db.execute(
        "SELECT o.*, p.method AS pay_method, p.status AS pay_status"
        " FROM orders o LEFT JOIN payment p ON p.order_id=o.id"
        " WHERE o.session_id=? ORDER BY o.id DESC", (session_id,)).fetchall()


def active_orders(db: sqlite3.Connection) -> list[sqlite3.Row]:
    return db.execute(
        "SELECT o.*, t.number AS table_number, s.id AS table_session_id,"
        " p.method AS pay_method, p.status AS pay_status"
        " FROM orders o"
        " JOIN table_session s ON s.id=o.session_id"
        " JOIN dining_table t ON t.id=s.table_id"
        " LEFT JOIN payment p ON p.order_id=o.id"
        " WHERE o.status NOT IN ('COMPLETED','CANCELLED')"
        " ORDER BY o.created_at, o.id").fetchall()


# ---- keranjang ----
def cart_lines(db: sqlite3.Connection, cart) -> list[dict]:
    """Tampilkan isi Cart (objects.py) lengkap dengan nama menu dan total per baris."""
    lines: list[dict] = []
    for index, ci in enumerate(cart.items):
        item = db.execute(
            "SELECT id, name, price, is_available FROM menu_item WHERE id=?",
            (ci.menu_item_id,)).fetchone()
        choices: list[sqlite3.Row] = []
        if ci.choice_ids:
            marks = ",".join("?" * len(ci.choice_ids))
            choices = db.execute(
                f"SELECT oc.id, oc.label, oc.extra_price, mo.name AS option_name"
                f" FROM option_choice oc JOIN menu_option mo ON mo.id=oc.menu_option_id"
                f" WHERE oc.id IN ({marks}) ORDER BY mo.id, oc.id",
                tuple(ci.choice_ids)).fetchall()
        extra = sum(c["extra_price"] for c in choices)
        unit = (item["price"] if item else 0) + extra
        lines.append({
            "index": index,
            "item": item,
            "qty": ci.quantity,
            "note": ci.note,
            "choices": choices,
            "unit": unit,
            "total": unit * ci.quantity,
        })
    return lines


def cart_subtotal(lines: list[dict]) -> int:
    return sum(line["total"] for line in lines)


__all__ = [
    "STATUS_LABELS", "PAYMENT_LABELS", "METHOD_LABELS",
    "status_label", "status_tone", "payment_label", "payment_tone", "method_label",
    "datetime_id", "rupiah",
    "table_by_token", "open_sessions",
    "order_items", "payment_of", "review_of", "session_orders", "active_orders",
    "cart_lines", "cart_subtotal",
]
