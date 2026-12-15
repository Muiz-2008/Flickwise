"""Recommendation results and their explanations."""

from app.models import Movie
from app.recommender import Recommender
from app.repositories import MovieRepository


def build(conn):
    movies = MovieRepository(conn).all()
    return Recommender(movies), {m.title: m.id for m in movies}


def titles(recs):
    return [r.movie.title for r in recs]


def test_similar_movies_come_from_the_same_cluster(conn, movie_ids):
    rec, ids = build(conn)
    assert titles(rec.similar_to(ids["Space Rescue"], limit=1)) == ["Orbit"]
    assert titles(rec.similar_to(ids["Haunted Manor"], limit=1)) == ["Ghost Family"]
    assert titles(rec.similar_to(ids["Bank Job"], limit=1)) == ["Casino Crew"]


def test_similar_excludes_the_movie_itself_and_is_sorted(conn, movie_ids):
    rec, ids = build(conn)
    results = rec.similar_to(ids["Orbit"], limit=10)
    assert "Orbit" not in titles(results)
    scores = [r.score for r in results]
    assert scores == sorted(scores, reverse=True)
    assert all(0 < r.score <= 1 for r in results)


def test_explanations_show_shared_genres_and_terms(conn, movie_ids):
    rec, ids = build(conn)
    top = rec.similar_to(ids["Space Rescue"], limit=1)[0]
    assert top.shared_genres == ["Science Fiction"]
    assert "astronaut" in top.shared_terms and "survival" in top.shared_terms
    assert any(line.startswith("Matching genres") for line in top.reasons)
    assert any("astronaut" in line for line in top.reasons)


def test_unknown_movie_and_empty_catalogue():
    assert Recommender([]).similar_to(1) == []
    assert Recommender([]).for_user(["Drama"], {}) == []
    assert Recommender([]).search_by_description("anything") == []


def test_for_user_uses_liked_movies_and_excludes_rated(conn, movie_ids):
    rec, ids = build(conn)
    results = rec.for_user([], {ids["Haunted Manor"]: 5}, limit=3)
    assert titles(results)[0] == "Ghost Family"
    assert "Haunted Manor" not in titles(results)  # already rated → never suggested
    assert results[0].because_of.title == "Haunted Manor"
    assert results[0].because_score == 5
    assert results[0].reasons[0] == "Because you rated Haunted Manor (1999) 5★"


def test_low_ratings_do_not_count_as_likes(conn, movie_ids):
    rec, ids = build(conn)
    assert rec.for_user([], {ids["Haunted Manor"]: 2}) == []
    # With a genre preference there are results, but a 2★ movie must never be
    # given as the reason, and it must not change the genre-based scores.
    with_low = rec.for_user(["Horror"], {ids["Haunted Manor"]: 2})
    without = rec.for_user(["Horror"], {}, exclude={ids["Haunted Manor"]})
    assert all(r.because_of is None for r in with_low)
    assert [(r.movie.title, r.score) for r in with_low] == [(r.movie.title, r.score) for r in without]


def test_for_user_genre_preferences_only(conn, movie_ids):
    rec, _ = build(conn)
    results = rec.for_user(["Comedy", "Romance"], {}, limit=3)
    # Wedding Bells matches both favourite genres, so it ranks above Casino Crew (one).
    assert titles(results)[:2] == ["Wedding Bells", "Casino Crew"]
    assert results[0].shared_genres == ["Comedy", "Romance"]
    assert all(r.because_of is None for r in results)


def test_for_user_combines_genres_and_ratings(conn, movie_ids):
    rec, ids = build(conn)
    results = rec.for_user(["Crime"], {ids["Bank Job"]: 5}, limit=2)
    assert titles(results)[0] == "Casino Crew"
    assert results[0].shared_genres == ["Crime"] and "heist" in results[0].shared_terms


def test_for_user_respects_exclude(conn, movie_ids):
    rec, ids = build(conn)
    results = rec.for_user([], {ids["Haunted Manor"]: 5}, exclude={ids["Ghost Family"]})
    assert "Ghost Family" not in titles(results)


def test_cold_start_returns_empty_so_caller_can_fall_back(conn, movie_ids):
    rec, _ = build(conn)
    assert rec.for_user([], {}) == []


def test_search_by_description_text_and_genre_words(conn, movie_ids):
    rec, _ = build(conn)
    assert set(titles(rec.search_by_description("astronaut survival", limit=2))) == {"Space Rescue", "Orbit"}
    scary = rec.search_by_description("something scary", limit=2)
    assert set(titles(scary)) == {"Haunted Manor", "Ghost Family"}  # "scary" → Horror
    assert scary[0].shared_genres == ["Horror"]
    funny_heist = rec.search_by_description("funny heist", limit=1)
    assert titles(funny_heist) == ["Casino Crew"]  # text "heist" + genre "funny" → Comedy


def test_search_with_no_known_words_returns_nothing(conn, movie_ids):
    rec, _ = build(conn)
    assert rec.search_by_description("xyzzy qwerty") == []


def test_stop_words_only_catalogue_falls_back_to_genres():
    movies = [Movie(id=1, title="A", year=2000, director="d", description="the and of", genres=["Drama"]),
              Movie(id=2, title="B", year=2001, director="d", description="it is the", genres=["Drama"])]
    rec = Recommender(movies)
    results = rec.similar_to(1)
    assert titles(results) == ["B"] and results[0].shared_terms == []
