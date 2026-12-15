"""Database CRUD through the repository classes, on a temporary database."""

import pytest

from app.errors import AuthenticationError, DuplicateError, NotFoundError, ValidationError
from app.models import MovieInput
from app.repositories import (
    GenreRepository, MovieRepository, RatingRepository, UserRepository, WatchlistRepository,
)
from tests.conftest import PASSWORD


def make_input(**overrides) -> MovieInput:
    base = dict(title="New Film", year=2024, director="Someone", runtime_minutes=None,
                description="A brand new film about testing.", keywords="testing", genres=["Drama"])
    return MovieInput(**{**base, **overrides})


# ----- movies ------------------------------------------------------------
def test_create_and_read_movie(conn):
    repo = MovieRepository(conn)
    movie_id = repo.create(make_input(genres=["Drama", "Comedy"]))
    movie = repo.get(movie_id)
    assert movie.title == "New Film"
    assert movie.genres == ["Comedy", "Drama"]
    assert movie.average_rating is None and movie.rating_count == 0


def test_duplicate_title_and_year_rejected_case_insensitively(conn):
    repo = MovieRepository(conn)
    repo.create(make_input())
    with pytest.raises(DuplicateError):
        repo.create(make_input(title="NEW FILM"))
    repo.create(make_input(year=1990))  # same title, different year is a different film
    assert repo.count() == 2


def test_failed_create_leaves_no_partial_data(conn):
    repo = MovieRepository(conn)
    with pytest.raises(ValidationError):
        repo.create(make_input(genres=["Not A Genre"]))
    assert repo.count() == 0


def test_update_movie(conn, movie_ids):
    repo = MovieRepository(conn)
    mid = movie_ids["Orbit"]
    repo.update(mid, make_input(title="Orbit (Director's Cut)", year=2013, genres=["Thriller"]))
    movie = repo.get(mid)
    assert movie.title == "Orbit (Director's Cut)"
    assert movie.genres == ["Thriller"]


def test_update_to_existing_title_is_duplicate(conn, movie_ids):
    with pytest.raises(DuplicateError):
        MovieRepository(conn).update(movie_ids["Orbit"], make_input(title="Space Rescue", year=2015))


def test_update_and_delete_missing_movie(conn):
    repo = MovieRepository(conn)
    with pytest.raises(NotFoundError):
        repo.update(999, make_input())
    with pytest.raises(NotFoundError):
        repo.delete(999)
    with pytest.raises(NotFoundError):
        repo.get(999)


def test_delete_movie_cascades_to_ratings_and_watchlist(conn, movie_ids, user):
    mid = movie_ids["Orbit"]
    RatingRepository(conn).upsert(user.id, mid, 5)
    WatchlistRepository(conn).add(user.id, mid)
    MovieRepository(conn).delete(mid)
    assert RatingRepository(conn).get(user.id, mid) is None
    assert WatchlistRepository(conn).get(user.id, mid) is None
    assert conn.execute("SELECT COUNT(*) FROM movie_genres WHERE movie_id = ?", (mid,)).fetchone()[0] == 0


def test_search_by_title_director_keyword_and_genre(conn, movie_ids):
    repo = MovieRepository(conn)
    assert [m.title for m in repo.search(query="orbit").items] == ["Orbit"]
    assert repo.search(query="test director").total == len(movie_ids)
    assert {m.title for m in repo.search(query="heist").items} == {"Bank Job", "Casino Crew"}
    assert {m.title for m in repo.search(genre="Horror").items} == {"Haunted Manor", "Ghost Family"}
    assert [m.title for m in repo.search(query="heist", genre="Comedy").items] == ["Casino Crew"]


def test_search_treats_wildcards_literally(conn, movie_ids):
    assert MovieRepository(conn).search(query="%").total == 0
    assert MovieRepository(conn).search(query="_").total == 0


def test_search_sorting_and_pagination(conn, movie_ids):
    repo = MovieRepository(conn)
    page1 = repo.search(sort="year_asc", per_page=3, page=1)
    assert page1.total == 7 and page1.pages == 3 and page1.has_next and not page1.has_prev
    assert [m.year for m in page1.items] == [1999, 2001, 2008]
    last = repo.search(per_page=3, page=99)  # out-of-range page is clamped to the last page
    assert last.page == 3 and len(last.items) == 1


def test_rating_sort_and_averages(conn, movie_ids, user):
    users = UserRepository(conn)
    bob = users.create("bob", PASSWORD)
    ratings = RatingRepository(conn)
    ratings.upsert(user.id, movie_ids["Orbit"], 4)
    ratings.upsert(bob.id, movie_ids["Orbit"], 5)
    ratings.upsert(user.id, movie_ids["Bank Job"], 2)
    top = MovieRepository(conn).search(sort="rating").items
    assert top[0].title == "Orbit" and top[0].average_rating == 4.5 and top[0].rating_count == 2
    assert [m.title for m in MovieRepository(conn).top_rated(limit=5)] == ["Orbit", "Bank Job"]


def test_genre_counts(conn, movie_ids):
    counts = GenreRepository(conn).counts()
    assert counts["Horror"] == 2 and counts["War"] == 0


# ----- users -------------------------------------------------------------
def test_user_create_and_authenticate(conn):
    users = UserRepository(conn)
    created = users.create("Carol", PASSWORD)
    stored = conn.execute("SELECT password_hash FROM users WHERE id = ?", (created.id,)).fetchone()[0]
    assert stored != PASSWORD and PASSWORD not in stored  # only a hash is stored
    assert users.authenticate("carol", PASSWORD).id == created.id  # usernames are case-insensitive
    with pytest.raises(AuthenticationError):
        users.authenticate("carol", "wrongpass1")
    with pytest.raises(AuthenticationError):
        users.authenticate("nobody", PASSWORD)


def test_duplicate_username(conn, user):
    with pytest.raises(DuplicateError):
        UserRepository(conn).create("ALICE", PASSWORD)


def test_change_password(conn, user):
    users = UserRepository(conn)
    with pytest.raises(ValidationError):
        users.change_password(user.id, "wrong-current1", "newpass123")
    users.change_password(user.id, PASSWORD, "newpass123")
    assert users.authenticate("alice", "newpass123").id == user.id


def test_preferences_replace_previous_set(conn, user):
    users = UserRepository(conn)
    users.set_preferences(user.id, ["Horror", "Comedy"])
    assert users.get_preferences(user.id) == ["Comedy", "Horror"]
    users.set_preferences(user.id, ["Drama"])
    assert users.get_preferences(user.id) == ["Drama"]
    users.set_preferences(user.id, [])
    assert users.get_preferences(user.id) == []


def test_delete_user_removes_their_data(conn, movie_ids, user):
    RatingRepository(conn).upsert(user.id, movie_ids["Orbit"], 5)
    WatchlistRepository(conn).add(user.id, movie_ids["Orbit"])
    UserRepository(conn).set_preferences(user.id, ["Drama"])
    UserRepository(conn).delete(user.id)
    for table in ("ratings", "watchlist", "user_genre_preferences"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_set_admin(conn, user):
    UserRepository(conn).set_admin(user.id, True)
    assert UserRepository(conn).get(user.id).is_admin
    with pytest.raises(NotFoundError):
        UserRepository(conn).set_admin(999, True)


# ----- ratings -----------------------------------------------------------
def test_rating_upsert_read_and_delete(conn, movie_ids, user):
    ratings = RatingRepository(conn)
    mid = movie_ids["Orbit"]
    ratings.upsert(user.id, mid, 3, "ok")
    ratings.upsert(user.id, mid, 5, "better on rewatch")  # second rating replaces the first
    rating = ratings.get(user.id, mid)
    assert (rating.score, rating.review) == (5, "better on rewatch")
    assert ratings.scores_for_user(user.id) == {mid: 5}
    assert ratings.for_user(user.id)[0].movie.title == "Orbit"
    assert ratings.reviews_for_movie(mid)[0]["username"] == "alice"
    ratings.delete(user.id, mid)
    assert ratings.get(user.id, mid) is None
    with pytest.raises(NotFoundError):
        ratings.delete(user.id, mid)


def test_rating_unknown_movie(conn, user):
    with pytest.raises(NotFoundError):
        RatingRepository(conn).upsert(user.id, 999, 4)


def test_database_rejects_out_of_range_score(conn, movie_ids, user):
    """The CHECK constraint is a second line of defence behind validation."""
    import sqlite3
    with pytest.raises(sqlite3.IntegrityError):
        RatingRepository(conn).upsert(user.id, movie_ids["Orbit"], 9)


# ----- watchlist ---------------------------------------------------------
def test_watchlist_add_toggle_remove(conn, movie_ids, user):
    wl = WatchlistRepository(conn)
    mid = movie_ids["Bank Job"]
    assert wl.add(user.id, mid) is True
    assert wl.add(user.id, mid) is False  # adding twice is harmless
    wl.set_watched(user.id, mid, True)
    assert wl.get(user.id, mid).watched is True
    assert wl.movie_ids(user.id) == {mid}
    assert wl.for_user(user.id)[0].movie.title == "Bank Job"
    wl.remove(user.id, mid)
    assert wl.for_user(user.id) == []
    with pytest.raises(NotFoundError):
        wl.remove(user.id, mid)
    with pytest.raises(NotFoundError):
        wl.set_watched(user.id, mid, False)
    with pytest.raises(NotFoundError):
        wl.add(user.id, 999)
