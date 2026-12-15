"""Login sessions, access control and CSRF protection."""

import secrets
from functools import wraps
from urllib.parse import urlparse

from flask import abort, flash, g, redirect, request, session, url_for

from .db import get_db
from .errors import NotFoundError
from .repositories import UserRepository


def load_current_user() -> None:
    """Runs before every request: make the logged-in user available as g.user."""
    g.user = None
    user_id = session.get("user_id")
    if user_id is not None:
        try:
            g.user = UserRepository(get_db()).get(user_id)
        except NotFoundError:
            session.clear()  # the account was deleted since this cookie was issued


def login_user(user) -> None:
    # Start a fresh session on login so a session ID set before login
    # cannot be reused afterwards (protects against "session fixation").
    session.clear()
    session["user_id"] = user.id


def logout_user() -> None:
    session.clear()


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Please log in to continue.", "info")
            return redirect(url_for("auth.login", next=request.full_path))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if not g.user.is_admin:
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def safe_next_url(target: str | None, fallback: str) -> str:
    """Only allow redirects to pages on this site. Otherwise a link such as
    /login?next=https://evil.example could send users to another website
    after they log in (an "open redirect")."""
    if target:
        parts = urlparse(target)
        if not parts.scheme and not parts.netloc and target.startswith("/") and not target.startswith("//"):
            return target
    return fallback


# ----- CSRF protection ------------------------------------------------
# Every form includes a secret token that is also stored in the user's
# session. Another website can make a browser send a POST to this site, but
# it cannot read the token, so forged requests are rejected.

def csrf_token() -> str:
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_urlsafe(32)
    return session["_csrf"]


def check_csrf() -> None:
    if request.method != "POST":
        return
    expected = session.get("_csrf")
    sent = request.form.get("csrf_token", "")
    if not expected or not sent or not secrets.compare_digest(expected, sent):
        abort(400, description="Your form expired or was submitted from another site. Please try again.")
