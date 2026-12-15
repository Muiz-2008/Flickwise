"""Pages for the signed-in user: recommendations, preferences, ratings,
watchlist, CSV exports and account settings."""

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from ..csv_io import export_ratings, export_watchlist
from ..db import get_db
from ..errors import AuthenticationError, ValidationError
from ..repositories import MovieRepository, RatingRepository, UserRepository, WatchlistRepository
from ..security import login_required, logout_user
from ..validation import validate_genre_selection, validate_password
from .helpers import back, build_recommender, csv_download

bp = Blueprint("account", __name__)


@bp.route("/recommendations")
@login_required
def recommendations():
    conn = get_db()
    prefs = UserRepository(conn).get_preferences(g.user.id)
    scores = RatingRepository(conn).scores_for_user(g.user.id)
    hide_watchlist = request.args.get("hide_watchlist") == "1"
    exclude = WatchlistRepository(conn).movie_ids(g.user.id) if hide_watchlist else set()
    recs = build_recommender().for_user(prefs, scores, exclude=exclude, limit=12)
    # Cold start: no preferences and no liked movies yet, so show a clearly
    # labelled list of popular movies instead of an empty page.
    fallback = [] if recs else MovieRepository(conn).top_rated(limit=8)
    liked_count = sum(1 for s in scores.values() if s >= 4)
    return render_template(
        "recommendations.html", recs=recs, fallback=fallback, prefs=prefs,
        liked_count=liked_count, rated_count=len(scores), hide_watchlist=hide_watchlist,
    )


@bp.route("/preferences", methods=["GET", "POST"])
@login_required
def preferences():
    users = UserRepository(get_db())
    error = None
    if request.method == "POST":
        try:
            users.set_preferences(g.user.id, validate_genre_selection(request.form.getlist("genres")))
        except ValidationError as exc:
            error = exc.errors.get("genres")
        else:
            flash("Preferences saved. Your recommendations have been updated.", "success")
            return redirect(url_for("account.recommendations"))
    return render_template("account/preferences.html", selected=users.get_preferences(g.user.id),
                           error=error), (400 if error else 200)


@bp.route("/my/ratings")
@login_required
def my_ratings():
    return render_template("account/ratings.html", ratings=RatingRepository(get_db()).for_user(g.user.id))


@bp.route("/my/ratings.csv")
@login_required
def export_my_ratings():
    return csv_download(export_ratings(RatingRepository(get_db()).for_user(g.user.id)), "my-ratings.csv")


@bp.route("/my/watchlist")
@login_required
def watchlist():
    items = WatchlistRepository(get_db()).for_user(g.user.id)
    return render_template("account/watchlist.html", items=items)


@bp.route("/my/watchlist.csv")
@login_required
def export_my_watchlist():
    return csv_download(export_watchlist(WatchlistRepository(get_db()).for_user(g.user.id)), "my-watchlist.csv")


@bp.route("/my/watchlist/<int:movie_id>/toggle", methods=["POST"])
@login_required
def toggle_watched(movie_id: int):
    repo = WatchlistRepository(get_db())
    item = repo.get(g.user.id, movie_id)
    if item is None:
        flash("That movie is not on your watchlist.", "error")
    else:
        repo.set_watched(g.user.id, movie_id, not item.watched)
        flash("Marked as watched." if not item.watched else "Marked as not watched.", "success")
    return redirect(back(url_for("account.watchlist")))


@bp.route("/my/watchlist/<int:movie_id>/remove", methods=["POST"])
@login_required
def remove_from_watchlist(movie_id: int):
    WatchlistRepository(get_db()).remove(g.user.id, movie_id)
    flash("Removed from your watchlist.", "info")
    return redirect(back(url_for("account.watchlist")))


@bp.route("/account")
@login_required
def settings():
    return render_template("account/settings.html", errors={})


@bp.route("/account/password", methods=["POST"])
@login_required
def change_password():
    try:
        new = validate_password(request.form.get("new_password"), request.form.get("confirm"),
                                field="new_password")
        UserRepository(get_db()).change_password(g.user.id, request.form.get("current_password", ""), new)
    except ValidationError as exc:
        return render_template("account/settings.html", errors=exc.errors), 400
    flash("Password changed.", "success")
    return redirect(url_for("account.settings"))


@bp.route("/account/delete", methods=["POST"])
@login_required
def delete_account():
    users = UserRepository(get_db())
    try:
        users.authenticate(g.user.username, request.form.get("password", ""))
    except AuthenticationError:
        return render_template("account/settings.html",
                               errors={"delete_password": "Password is incorrect."}), 400
    users.delete(g.user.id)
    logout_user()
    flash("Your account and all of its data have been deleted.", "info")
    return redirect(url_for("main.index"))
