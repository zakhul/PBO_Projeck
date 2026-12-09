"""Guard akses staf: satu pintu login, hak akses dibatasi per role."""
from __future__ import annotations

from functools import wraps

from flask import abort, g, redirect, request, session, url_for

from ..core import Role
from . import services


def current_staff():
    """Baris staff yang sedang login, atau None bila belum/tidak aktif."""
    staff_id = session.get("staff_id")
    if not staff_id:
        return None
    return services().db.execute(
        "SELECT * FROM staff WHERE id=? AND is_active=1", (staff_id,)).fetchone()


def check_staff(*roles: Role | str):
    """Return response redirect/abort bila akses ditolak; None bila boleh lanjut."""
    staff = current_staff()
    if staff is None:
        session.pop("staff_id", None)
        return redirect(url_for("staff.login", next=request.full_path))
    allowed = {Role(r).value for r in roles}
    if allowed and staff["role"] not in allowed:
        abort(403)
    g.staff = staff
    return None


def staff_required(*roles: Role | str):
    """Decorator route: wajib login staf, opsional dibatasi role tertentu."""
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            denied = check_staff(*roles)
            if denied is not None:
                return denied
            return fn(*args, **kwargs)
        return wrapper
    return decorator
