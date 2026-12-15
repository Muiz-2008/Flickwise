"""TMDB integration, tested with a fake HTTP session (no network access)."""

import sqlite3

import pytest
import requests

from app.db import connect, init_schema
from app.repositories import MovieRepository
from app.tmdb import Artwork, TMDBClient, TMDBError
from tests.conftest import post


class FakeResponse:
    def __init__(self, status=200, payload=None, headers=None):
        self.status_code, self._payload, self.headers = status, payload, headers or {}

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class FakeSession:
    """Returns canned responses keyed by URL path; records every call."""

    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append({"url": url, "params": params, "headers": headers})
        path = url.split("/3", 1)[1]
        handler = self.routes.get(path)
        if handler is None:
            return FakeResponse(404, {})
        return handler(params) if callable(handler) else handler


SEARCH = {"results": [
    {"id": 1, "title": "Interstellar Wars", "release_date": "2014-05-01", "poster_path": "/wrong.jpg"},
    {"id": 157336, "title": "Interstellar", "release_date": "2014-11-05",
     "poster_path": "/poster.jpg", "backdrop_path": "/backdrop.jpg"},
]}
VIDEOS = {"results": [
    {"site": "YouTube", "type": "Featurette", "key": "feat", "official": True},
    {"site": "YouTube", "type": "Trailer", "key": "unofficial", "official": False},
    {"site": "YouTube", "type": "Trailer", "key": "official", "official": True},
    {"site": "Vimeo", "type": "Trailer", "key": "vimeo", "official": True},
]}


def test_fetch_artwork_picks_exact_title_and_official_trailer():
    session = FakeSession({"/search/movie": FakeResponse(200, SEARCH),
                           "/movie/157336/videos": FakeResponse(200, VIDEOS)})
    art = TMDBClient("abc123", session=session).fetch_artwork("Interstellar", 2014)
    assert art == Artwork(tmdb_id=157336, poster_path="/poster.jpg",
                          backdrop_path="/backdrop.jpg", trailer_key="official")
    assert session.calls[0]["params"]["api_key"] == "abc123"
    assert session.calls[0]["params"]["primary_release_year"] == 2014


def test_read_access_token_is_sent_as_bearer_header():
    session = FakeSession({"/search/movie": FakeResponse(200, {"results": []})})
    TMDBClient("eyJhbGciOi.token", session=session).search("X", 2000)
    assert session.calls[0]["headers"]["Authorization"] == "Bearer eyJhbGciOi.token"
    assert "api_key" not in session.calls[0]["params"]


def test_search_falls_back_to_neighbouring_year():
    def search(params):
        if "primary_release_year" in params:
            return FakeResponse(200, {"results": []})
        return FakeResponse(200, {"results": [
            {"id": 9, "title": "Film", "release_date": "1990-01-01"},  # too far away
            {"id": 7, "title": "Film", "release_date": "2017-02-01"},  # one year off: accepted
        ]})
    match = TMDBClient("k", session=FakeSession({"/search/movie": search})).search("Film", 2016)
    assert match["id"] == 7


def test_no_match_returns_none():
    session = FakeSession({"/search/movie": FakeResponse(200, {"results": []})})
    assert TMDBClient("k", session=session).fetch_artwork("Nothing", 2000) is None


def test_no_trailer_when_only_featurettes():
    session = FakeSession({"/movie/5/videos": FakeResponse(200, {"results": [
        {"site": "YouTube", "type": "Featurette", "key": "f"}]})})
    assert TMDBClient("k", session=session).trailer_key(5) is None


@pytest.mark.parametrize("response,message", [
    (FakeResponse(401, {}), "rejected the API key"),
    (FakeResponse(500, {}), "HTTP 500"),
    (FakeResponse(200, None), "invalid response"),
])
def test_http_errors_become_tmdb_errors(response, message):
    session = FakeSession({"/search/movie": response})
    with pytest.raises(TMDBError, match=message):
        TMDBClient("k", session=session).search("X", 2000)


def test_network_failure_becomes_tmdb_error():
    class Broken:
        def get(self, *a, **k):
            raise requests.ConnectionError("down")
    with pytest.raises(TMDBError, match="Could not reach TMDB"):
        TMDBClient("k", session=Broken()).search("X", 2000)


def test_missing_key_is_reported():
    with pytest.raises(TMDBError, match="No TMDB API key"):
        TMDBClient("")


def test_rate_limit_is_retried(monkeypatch):
    monkeypatch.setattr("app.tmdb.time.sleep", lambda s: None)
    # 429 then success; the empty result triggers the year-free fallback search (3rd call).
    replies = iter([FakeResponse(429, {}, {"Retry-After": "0"}), FakeResponse(200, {"results": []}),
                    FakeResponse(200, {"results": []})])
    session = FakeSession({"/search/movie": lambda params: next(replies)})
    assert TMDBClient("k", session=session).search("X", 2000) is None
    assert len(session.calls) == 3


# ----- storage and pages ------------------------------------------------
def test_set_artwork_and_urls(conn, movie_ids):
    repo = MovieRepository(conn)
    repo.set_artwork(movie_ids["Orbit"], tmdb_id=42, poster_path="/p.jpg",
                     backdrop_path="/b.jpg", trailer_key="yt123")
    movie = repo.get(movie_ids["Orbit"])
    assert movie.poster_url() == "https://image.tmdb.org/t/p/w342/p.jpg"
    assert movie.backdrop_url() == "https://image.tmdb.org/t/p/w1280/b.jpg"
    assert movie.trailer_embed_url == "https://www.youtube-nocookie.com/embed/yt123"
    assert movie.id not in [m.id for m in repo.missing_artwork()]
    assert [m.title for m in repo.with_backdrops()] == ["Orbit"]


def test_old_database_is_upgraded_with_new_columns(tmp_path):
    """A database made before artwork existed gains the columns, keeping its data."""
    path = str(tmp_path / "old.sqlite3")
    old = sqlite3.connect(path)
    old.execute("""CREATE TABLE movies (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,
                   year INTEGER NOT NULL, director TEXT NOT NULL, runtime_minutes INTEGER,
                   description TEXT NOT NULL, keywords TEXT NOT NULL DEFAULT '',
                   created_at TEXT NOT NULL DEFAULT (datetime('now')),
                   updated_at TEXT NOT NULL DEFAULT (datetime('now')))""")
    old.execute("INSERT INTO movies (title, year, director, description) VALUES ('Old', 2000, 'D', 'An old movie here.')")
    old.commit()
    old.close()
    conn = connect(path)
    init_schema(conn)
    columns = {r["name"] for r in conn.execute("PRAGMA table_info(movies)")}
    assert {"tmdb_id", "poster_path", "backdrop_path", "trailer_key"} <= columns
    assert MovieRepository(conn).all()[0].title == "Old"
    conn.close()


def test_pages_show_posters_trailer_and_credit(client, conn, movie_ids):
    MovieRepository(conn).set_artwork(movie_ids["Orbit"], tmdb_id=42, poster_path="/p.jpg",
                                      backdrop_path="/b.jpg", trailer_key="yt123")
    detail = client.get(f"/movies/{movie_ids['Orbit']}").get_data(as_text=True)
    assert "https://image.tmdb.org/t/p/w500/p.jpg" in detail
    assert "https://www.youtube-nocookie.com/embed/yt123" in detail
    assert "on TMDB" in detail  # per-movie source link
    home = client.get("/").get_data(as_text=True)
    assert "https://image.tmdb.org/t/p/w1280/b.jpg" in home  # Orbit is the only movie with a backdrop


def test_tmdb_attribution_is_on_about_page(client):
    """TMDB's terms require this notice; it lives in the About page's Credits section."""
    page = client.get("/about").get_data(as_text=True)
    assert 'id="credits"' in page
    assert "This product uses the TMDB API but is not endorsed or certified by TMDB." in page
    assert 'href="/about#credits"' in client.get("/").get_data(as_text=True)  # linked from every footer


def test_movies_without_artwork_show_placeholder(client, movie_ids):
    page = client.get(f"/movies/{movie_ids['Orbit']}").get_data(as_text=True)
    assert "poster-fallback" in page and "image.tmdb.org/t/p/w500" not in page


def test_admin_refresh_artwork(admin_client, app, movie_ids, monkeypatch):
    app.config["TMDB_API_KEY"] = "fake"
    monkeypatch.setattr("app.routes.helpers.TMDBClient.fetch_artwork",
                        lambda self, title, year: Artwork(7, "/p.jpg", "/b.jpg", "yt"))
    response = post(admin_client, f"/movies/{movie_ids['Orbit']}/artwork", follow_redirects=True)
    assert "Poster and artwork updated" in response.get_data(as_text=True)
    conn = connect(app.config["DATABASE"])
    assert MovieRepository(conn).get(movie_ids["Orbit"]).poster_path == "/p.jpg"
    conn.close()


def test_admin_refresh_artwork_handles_tmdb_failure(admin_client, app, movie_ids, monkeypatch):
    app.config["TMDB_API_KEY"] = "fake"

    def boom(self, title, year):
        raise TMDBError("Could not reach TMDB: ConnectionError")
    monkeypatch.setattr("app.routes.helpers.TMDBClient.fetch_artwork", boom)
    response = post(admin_client, f"/movies/{movie_ids['Orbit']}/artwork", follow_redirects=True)
    assert "fetch the poster: Could not reach TMDB" in response.get_data(as_text=True)


def test_creating_movie_without_key_still_works(admin_client):
    response = post(admin_client, "/movies/new", {
        "title": "No Key Film", "year": "2020", "director": "D", "description": "A description long enough.",
        "genres": ["Drama"]}, follow_redirects=True)
    text = response.get_data(as_text=True)
    assert "Added No Key Film" in text and "placeholder" in text


def test_normal_user_cannot_refresh_artwork(user_client, movie_ids):
    assert post(user_client, f"/movies/{movie_ids['Orbit']}/artwork").status_code == 403


def test_artwork_csv_round_trip(conn, movie_ids, tmp_path):
    import io

    from app.csv_io import apply_artwork, export_artwork
    repo = MovieRepository(conn)
    repo.set_artwork(movie_ids["Orbit"], tmdb_id=42, poster_path="/p.jpg", backdrop_path="/b.jpg", trailer_key="yt")
    text = export_artwork(repo.all())
    assert text.count("\n") == 2  # header + the one movie that has artwork

    other = connect(str(tmp_path / "other.sqlite3"))
    init_schema(other)
    other_repo = MovieRepository(other)
    orbit = repo.get(movie_ids["Orbit"])
    from app.models import MovieInput
    other_repo.create(MovieInput(orbit.title, orbit.year, orbit.director, orbit.description,
                                 orbit.keywords, orbit.runtime_minutes, orbit.genres))
    bad_rows = ("Orbit,notayear,1,/x.jpg,,\nUnknown,2000,5,/y.jpg,,\n"
                "Orbit,2013,9,http://evil/x.jpg,/b.jpg,bad\"key<script>\n")
    assert apply_artwork(io.StringIO(text), other_repo) == 1
    assert other_repo.all()[0].poster_path == "/p.jpg"
    header = text.splitlines()[0] + "\n"
    assert apply_artwork(io.StringIO(header + bad_rows), other_repo) == 1  # only the last row matches
    assert other_repo.all()[0].poster_path is None  # an external URL is rejected
    assert other_repo.all()[0].trailer_key is None  # so is a malformed trailer id
    other.close()


def test_fetch_artwork_command_saves_database_and_csv(app, conn, movie_ids, tmp_path, monkeypatch):
    """The CLI command stores artwork and writes the shareable artwork CSV."""
    out = tmp_path / "artwork.csv"
    app.config.update(TMDB_API_KEY="fake", ARTWORK_DATA=str(out))
    monkeypatch.setattr("app.tmdb.TMDBClient.fetch_artwork",
                        lambda self, title, year: None if title == "Orbit" else Artwork(len(title), "/p.jpg", None, None))
    result = app.test_cli_runner().invoke(args=["fetch-artwork"])
    assert result.exit_code == 0, result.output
    assert "Artwork saved for 6 movie(s); 1 without a TMDB match." in result.output
    assert out.exists() and out.read_text().count("\n") == 7  # header + 6 movies
    assert MovieRepository(conn).get(movie_ids["Bank Job"]).poster_path == "/p.jpg"
