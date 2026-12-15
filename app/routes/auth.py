"""Registration, login and logout."""

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from ..db import get_db
from ..errors import AuthenticationError, DuplicateError, ValidationError
from ..repositories import UserRepository
from ..security import login_user, logout_user, safe_next_url
from ..validation import validate_registration

bp = Blueprint("auth", __name__, url_prefix="/auth")


@bp.route("/register", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(url_for("main.index"))
    errors, form = {}, {}
    if request.method == "POST":
        form = {"username": request.form.get("username", "")}
        try:
            username, password = validate_registration(
                request.form.get("username"), request.form.get("password"), request.form.get("confirm")
            )
            user = UserRepository(get_db()).create(username, password)
        except ValidationError as exc:
            errors = exc.errors
        except DuplicateError as exc:
            errors = {"username": str(exc)}
        else:
            login_user(user)
            flash(f"Welcome, {user.username}! Pick a few favourite genres to get recommendations.", "success")
            return redirect(url_for("account.preferences"))
    return render_template("auth/register.html", errors=errors, form=form), (400 if errors else 200)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("main.index"))
    error, username = None, ""
    next_url = request.values.get("next", "")
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        try:
            user = UserRepository(get_db()).authenticate(username, request.form.get("password", ""))
        except AuthenticationError as exc:
            error = str(exc)
        else:
            login_user(user)
            flash(f"Logged in as {user.username}.", "success")
            return redirect(safe_next_url(next_url, url_for("main.index")))
    return render_template("auth/login.html", error=error, username=username,
                           next_url=next_url), (401 if error else 200)


@bp.route("/logout", methods=["POST"])
def logout():
    logout_user()
    flash("You have been logged out.", "info")
    return redirect(url_for("main.index"))
