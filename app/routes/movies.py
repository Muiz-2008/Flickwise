"""Browsing, movie details, admin catalogue management, rating and saving."""

import io

from flask import Blueprint, current_app, flash, g, redirect, render_template, request, url_for

from ..csv_io import export_movies, import_movies
from ..db import get_db
from ..errors import DuplicateError, ValidationError
from ..repositories import MovieRepository, RatingRepository, WatchlistRepository
from ..security import admin_required, login_required
from ..validation import (
    clean_search, parse_genre_filter, parse_page, parse_sort, validate_movie, validate_rating,
)
from .helpers import back, build_recommender, csv_download, fetch_artwork_for, rec_limit

bp = Blueprint("movies", __name__, url_prefix="/movies")


@bp.route("/")
def list_movies():
    query = clean_search(request.args.get("q"))
    genre = parse_genre_filter(request.args.get("genre"))
    sort = parse_sort(request.args.get("sort"))
    page = MovieRepository(get_db()).search(
        query=query, genre=genre, sort=sort, page=parse_page(request.args.get("page")),
        per_page=current_app.config["MOVIES_PER_PAGE"],
    )
    return render_template("movies/list.html", page=page, query=query, genre=genre, sort=sort)


@bp.route("/<int:movie_id>")
def detail(movie_id: int):
    conn = get_db()
    movie = MovieRepository(conn).get(movie_id)  # NotFoundError → friendly 404 page
    ratings = RatingRepository(conn)
    return render_template(
        "movies/detail.html",
        movie=movie,
        similar=build_recommender().similar_to(movie_id, limit=rec_limit()),
        my_rating=ratings.get(g.user.id, movie_id) if g.user else None,
        watch_item=WatchlistRepository(conn).get(g.user.id, movie_id) if g.user else None,
        reviews=ratings.reviews_for_movie(movie_id),
    )


# ----- admin: create / update / delete ---------------------------------
def _movie_form(movie=None):
    """Shared GET/POST handling for the add and edit forms."""
    repo = MovieRepository(get_db())
    errors = {}
    form = request.form if request.method == "POST" else None
    if request.method == "POST":
        try:
            data = validate_movie(request.form, request.form.getlist("genres"))
            if movie is None:
                movie_id = repo.create(data)
                flash(f"Added {data.title} ({data.year}).", "success")
                ok, message = fetch_artwork_for(movie_id)
                flash(message, "success" if ok else "info")
            else:
                movie_id = movie.id
                repo.update(movie_id, data)
                flash(f"Saved changes to {data.title}.", "success")
            return redirect(url_for("movies.detail", movie_id=movie_id))
        except ValidationError as exc:
            errors = exc.errors
        except DuplicateError as exc:
            errors = {"title": str(exc)}
    status = 400 if errors else 200
    return render_template("movies/form.html", movie=movie, form=form, errors=errors), status


@bp.route("/new", methods=["GET", "POST"])
@admin_required
def create():
    return _movie_form()


@bp.route("/<int:movie_id>/edit", methods=["GET", "POST"])
@admin_required
def edit(movie_id: int):
    return _movie_form(MovieRepository(get_db()).get(movie_id))


@bp.route("/<int:movie_id>/delete", methods=["POST"])
@admin_required
def delete(movie_id: int):
    repo = MovieRepository(get_db())
    movie = repo.get(movie_id)
    repo.delete(movie_id)
    flash(f"Deleted {movie.display_title} and its ratings and watchlist entries.", "success")
    return redirect(url_for("movies.list_movies"))


@bp.route("/<int:movie_id>/artwork", methods=["POST"])
@admin_required
def refresh_artwork(movie_id: int):
    ok, message = fetch_artwork_for(movie_id)
    flash(message, "success" if ok else "warning")
    return redirect(url_for("movies.detail", movie_id=movie_id))


@bp.route("/import", methods=["GET", "POST"])
@admin_required
def import_csv():
    result, error = None, None
    if request.method == "POST":
        upload = request.files.get("file")
        if upload is None or not upload.filename:
            error = "Choose a CSV file to upload."
        elif not upload.filename.lower().endswith(".csv"):
            error = "The file must have a .csv extension."
        else:
            try:
                # utf-8-sig also accepts files saved by Excel, which start with a byte-order mark.
                text = io.StringIO(upload.read().decode("utf-8-sig"), newline="")
                result = import_movies(text, MovieRepository(get_db()))
            except UnicodeDecodeError:
                error = "The file is not valid UTF-8 text. In Excel use 'Save As → CSV UTF-8'."
            except ValidationError as exc:
                error = "; ".join(exc.errors.values())
            else:
                flash(result.summary, "success" if not result.errors else "warning")
    return render_template("movies/import.html", result=result, error=error), (400 if error else 200)


@bp.route("/export.csv")
@admin_required
def export_csv():
    return csv_download(export_movies(MovieRepository(get_db()).all()), "movies.csv")


# ----- signed-in users: rate and save ----------------------------------
@bp.route("/<int:movie_id>/rate", methods=["POST"])
@login_required
def rate(movie_id: int):
    target = url_for("movies.detail", movie_id=movie_id) + "#your-rating"
    try:
        score, review = validate_rating(request.form.get("score"), request.form.get("review"))
        RatingRepository(get_db()).upsert(g.user.id, movie_id, score, review)
    except ValidationError as exc:
        for message in exc.errors.values():
            flash(message, "error")
    else:
        flash(f"Saved your {score}★ rating.", "success")
    return redirect(back(target))


@bp.route("/<int:movie_id>/rating/delete", methods=["POST"])
@login_required
def delete_rating(movie_id: int):
    RatingRepository(get_db()).delete(g.user.id, movie_id)
    flash("Your rating was removed.", "info")
    return redirect(back(url_for("movies.detail", movie_id=movie_id)))


@bp.route("/<int:movie_id>/watchlist", methods=["POST"])
@login_required
def add_to_watchlist(movie_id: int):
    added = WatchlistRepository(get_db()).add(g.user.id, movie_id)
    flash("Added to your watchlist." if added else "Already on your watchlist.", "success" if added else "info")
    return redirect(back(url_for("movies.detail", movie_id=movie_id)))
