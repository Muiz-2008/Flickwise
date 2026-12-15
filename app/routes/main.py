"""Home page, free-text discovery and the About page."""

from dataclasses import dataclass, field
from datetime import date

from flask import Blueprint, current_app, g, render_template, request, url_for

from ..db import get_db
from ..models import Movie
from ..recommender import Recommendation
from ..repositories import MovieRepository, RatingRepository, UserRepository, WatchlistRepository
from ..validation import clean_search
from .helpers import build_recommender

bp = Blueprint("main", __name__)

# Genre shelves shown on the home page, in this order (empty ones are skipped).
HOME_GENRES = ("Science Fiction", "Crime", "Animation", "Comedy", "Horror", "Romance", "War")
SHELF_SIZE = 15


@dataclass
class Shelf:
    title: str
    movies: list[Movie] = field(default_factory=list)
    recs: list[Recommendation] = field(default_factory=list)
    link: str | None = None


def _pick_featured(candidates: list[Movie]) -> Movie | None:
    """Prefer a movie with a backdrop image; rotate daily so the banner changes."""
    with_art = [m for m in candidates if m.backdrop_path]
    pool = with_art or candidates
    return pool[date.today().toordinal() % len(pool)] if pool else None


@bp.route("/")
def index():
    conn = get_db()
    movies = MovieRepository(conn)
    shelves: list[Shelf] = []
    featured, featured_label, featured_rec = None, "Featured tonight", None

    if g.user:
        rec = build_recommender()
        ratings = RatingRepository(conn)
        personal = rec.for_user(UserRepository(conn).get_preferences(g.user.id),
                                ratings.scores_for_user(g.user.id), limit=SHELF_SIZE)
        if personal:
            shelves.append(Shelf("Top picks for you", recs=personal, link=url_for("account.recommendations")))
            # Feature the best-scoring pick that has a backdrop.
            featured_rec = next((r for r in personal if r.movie.backdrop_path), personal[0])
            featured, featured_label = featured_rec.movie, "Top pick for you"
        # "Because you liked X": the most recent movie this user rated 4★ or 5★.
        liked = next((r for r in ratings.for_user(g.user.id) if r.score >= 4 and r.movie), None)
        if liked:
            similar = rec.similar_to(liked.movie_id, limit=SHELF_SIZE)
            if similar:
                shelves.append(Shelf(f"Because you liked {liked.movie.title}", recs=similar,
                                     link=url_for("movies.detail", movie_id=liked.movie_id)))

    top = movies.top_rated(limit=SHELF_SIZE)
    if top:
        shelves.append(Shelf(f"Top rated on {current_app.config['APP_NAME']}", movies=top,
                             link=url_for("movies.list_movies", sort="rating")))
    nollywood = movies.search(query="nigeria", per_page=SHELF_SIZE).items
    for genre in HOME_GENRES:
        items = movies.search(genre=genre, sort="rating", per_page=SHELF_SIZE).items
        if items:
            shelves.append(Shelf(genre, movies=items, link=url_for("movies.list_movies", genre=genre)))
        if genre == "Animation" and nollywood:
            shelves.append(Shelf("From Nollywood", movies=nollywood,
                                 link=url_for("movies.list_movies", q="nigeria")))

    if featured is None:
        featured = _pick_featured(movies.with_backdrops(limit=12) or top or movies.recent(limit=12))
    on_watchlist = (featured is not None and g.user is not None
                    and WatchlistRepository(conn).get(g.user.id, featured.id) is not None)
    return render_template(
        "index.html", shelves=shelves, featured=featured, featured_label=featured_label,
        featured_rec=featured_rec, featured_on_watchlist=on_watchlist, movie_count=movies.count(),
    )


@bp.route("/discover")
def discover():
    query = clean_search(request.args.get("q"))
    results, error = [], None
    if query:
        if len(query) < 3:
            error = "Please describe what you'd like to watch in at least 3 characters."
        else:
            results = build_recommender().search_by_description(query, limit=18)
    return render_template("discover.html", query=query, results=results, error=error)


@bp.route("/about")
def about():
    return render_template("about.html", movie_count=MovieRepository(get_db()).count())
