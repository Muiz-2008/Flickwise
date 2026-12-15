"""Small helpers shared by the route modules."""

from flask import Response, current_app, g, request

from ..db import get_db
from ..recommender import Recommender
from ..repositories import MovieRepository
from ..tmdb import TMDBClient, TMDBError
from ..security import safe_next_url


def build_recommender() -> Recommender:
    return Recommender(MovieRepository(get_db()).all())


def csv_download(text: str, filename: str) -> Response:
    # A UTF-8 byte-order mark makes Excel open accented titles (e.g. Amélie) correctly.
    return Response(
        "﻿" + text,
        mimetype="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def back(fallback: str) -> str:
    """Where to return after a form post: the form's 'next' field if safe."""
    return safe_next_url(request.form.get("next"), fallback)


def rec_limit() -> int:
    return current_app.config["RECOMMENDATION_COUNT"]


def current_user_id() -> int | None:
    return g.user.id if g.user else None


def fetch_artwork_for(movie_id: int) -> tuple[bool, str]:
    """Look a movie up on TMDB and store its artwork. Returns (success, message).

    Never raises for TMDB problems: a missing poster must not stop an admin
    from saving a movie.
    """
    key = current_app.config["TMDB_API_KEY"]
    if not key:
        return False, "Posters are not configured (no TMDB_API_KEY), so a placeholder is shown."
    repo = MovieRepository(get_db())
    movie = repo.get(movie_id)
    try:
        art = TMDBClient(key, timeout=current_app.config["TMDB_TIMEOUT"]).fetch_artwork(movie.title, movie.year)
    except TMDBError as exc:
        current_app.logger.warning("TMDB lookup failed for %s: %s", movie.display_title, exc)
        return False, f"Couldn't fetch the poster: {exc}"
    if art is None:
        return False, f"TMDB has no match for {movie.display_title}; a placeholder is shown."
    repo.set_artwork(movie_id, tmdb_id=art.tmdb_id, poster_path=art.poster_path,
                     backdrop_path=art.backdrop_path, trailer_key=art.trailer_key)
    return True, "Poster and artwork updated from TMDB."
