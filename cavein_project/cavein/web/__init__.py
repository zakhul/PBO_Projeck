"""Aplikasi web Cavein: satu proyek, dua pintu akses (pelanggan & staf).

Pelanggan masuk lewat QR meja (tanpa akun) dan hanya bisa menyentuh data
sesi mejanya. Staf masuk lewat /staff/login dan hak aksesnya dibatasi role.
"""
from __future__ import annotations

import hmac
import os
import secrets
from pathlib import Path

from flask import (Flask, abort, current_app, flash, redirect, render_template,
                   request, session, url_for)

from .. import create_app as create_services
from ..core import CaveinError
from . import helpers


def services():
    """Namespace service Cavein (menu, orders, tables, auth, ...) milik app ini."""
    return current_app.extensions["cavein"]


def csrf_token() -> str:
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_urlsafe(32)
    return session["_csrf"]


def create_web_app(db_path: str | None = None, secret_key: str | None = None) -> Flask:
    app = Flask(__name__)
    root = Path(__file__).resolve().parents[2]
    instance = root / "instance"

    if db_path is None:
        instance.mkdir(parents=True, exist_ok=True)
        db_path = str(instance / "cavein.db")
    if secret_key is None:
        secret_key = os.environ.get("CAVEIN_SECRET")
    if secret_key is None:
        instance.mkdir(parents=True, exist_ok=True)
        key_file = instance / "secret_key"
        if key_file.exists():
            secret_key = key_file.read_text(encoding="utf-8").strip()
        else:
            secret_key = secrets.token_hex(32)
            key_file.write_text(secret_key, encoding="utf-8")

    app.config.update(
        SECRET_KEY=secret_key,
        DATABASE=db_path,
        CSRF_ENABLED=True,
        PUBLIC_BASE_URL=os.environ.get("CAVEIN_BASE_URL", "").rstrip("/"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )
    app.json.ensure_ascii = False
    app.extensions["cavein"] = create_services(db_path)

    # ---- filter & helper template ----
    app.add_template_filter(helpers.rupiah, "rupiah")
    app.add_template_filter(helpers.status_label, "status_label")
    app.add_template_filter(helpers.status_tone, "status_tone")
    app.add_template_filter(helpers.payment_label, "payment_label")
    app.add_template_filter(helpers.payment_tone, "payment_tone")
    app.add_template_filter(helpers.method_label, "method_label")
    app.add_template_filter(helpers.datetime_id, "datetime_id")
    app.jinja_env.globals["csrf_token"] = csrf_token

    # ---- proteksi CSRF untuk semua form POST ----
    @app.before_request
    def _csrf_protect():
        if request.method != "POST" or not app.config["CSRF_ENABLED"]:
            return None
        expected = session.get("_csrf", "")
        token = request.form.get("_csrf") or request.headers.get("X-CSRF-Token", "")
        if not expected or not token or not hmac.compare_digest(expected, token):
            abort(400, description="CSRF token tidak valid. Muat ulang halaman lalu coba lagi.")
        return None

    # ---- error handling ----
    @app.errorhandler(CaveinError)
    def _business_error(exc):
        flash(str(exc), "error")
        return redirect(request.referrer or url_for("customer.home"))

    @app.errorhandler(400)
    def _bad_request(exc):
        return render_template("error.html", code=400,
                               message=getattr(exc, "description", "Permintaan tidak valid.")), 400

    @app.errorhandler(403)
    def _forbidden(exc):
        return render_template("error.html", code=403,
                               message="Halaman ini khusus staf dengan role yang sesuai."), 403

    @app.errorhandler(404)
    def _not_found(exc):
        return render_template("error.html", code=404,
                               message="Halaman, meja, atau pesanan tidak ditemukan."), 404

    # ---- blueprint: pelanggan, staf, admin ----
    from .admin import bp as admin_bp
    from .customer import bp as customer_bp
    from .staff import bp as staff_bp

    app.register_blueprint(customer_bp)
    app.register_blueprint(staff_bp)
    app.register_blueprint(admin_bp)
    return app
