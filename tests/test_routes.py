"""End-to-end checks of the web pages using Flask's test client."""

import io

from app.db import connect
from app.repositories import MovieRepository, RatingRepository, UserRepository, WatchlistRepository
from tests.conftest import PASSWORD, login, post

MOVIE_FORM = {
    "title": "Brand New Film", "year": "2024", "director": "A. Director", "runtime_minutes": "101",
    "description": "A thrilling story written for the test suite.", "keywords": "test, suite",
    "genres": ["Thriller", "Drama"],
}


def db(app):
    return connect(app.config["DATABASE"])


# ----- public pages -----------------------------------------------------
def test_public_pages_load(client, movie_ids):
    for url in ["/", "/movies/", "/about", "/discover", "/auth/login", "/auth/register"]:
        assert client.get(url).status_code == 200, url


def test_home_page_with_empty_catalogue(client):
    response = client.get("/")
    assert response.status_code == 200
    assert b"No movies yet" in response.data


def test_browse_search_filter_and_bad_query_values(client, movie_ids):
    page = client.get("/movies/?q=heist&genre=Comedy").get_data(as_text=True)
    assert "Casino Crew" in page and "Bank Job" not in page
    # Nonsense values fall back to safe defaults instead of crashing.
    assert client.get("/movies/?page=abc&sort=evil&genre=nope").status_code == 200


def test_movie_detail_shows_explained_similar_movies(client, movie_ids):
    page = client.get(f"/movies/{movie_ids['Space Rescue']}").get_data(as_text=True)
    assert "More like this" in page and "Orbit" in page
    assert "Matching genres: Science Fiction" in page
    assert "Similar themes:" in page


def test_missing_movie_returns_friendly_404(client):
    response = client.get("/movies/12345")
    assert response.status_code == 404
    assert "Movie 12345 was not found" in response.get_data(as_text=True)
    assert client.get("/no-such-page").status_code == 404


def test_discover(client, movie_ids):
    page = client.get("/discover?q=astronaut+survival").get_data(as_text=True)
    assert "Space Rescue" in page and "Orbit" in page
    assert "at least 3 characters" in client.get("/discover?q=ab").get_data(as_text=True)
    assert "No matches" in client.get("/discover?q=xyzzy+qwerty").get_data(as_text=True)


# ----- authentication ---------------------------------------------------
def test_register_logs_in_and_redirects_to_preferences(client, app):
    response = post(client, "/auth/register",
                    {"username": "newbie", "password": "goodpass1", "confirm": "goodpass1"})
    assert response.status_code == 302 and response.headers["Location"].endswith("/preferences")
    assert "newbie" in client.get("/").get_data(as_text=True)


def test_register_invalid_and_duplicate(client, user):
    bad = post(client, "/auth/register", {"username": "x", "password": "short", "confirm": "nope"})
    assert bad.status_code == 400
    text = bad.get_data(as_text=True)
    assert "Username must be" in text and "Passwords do not match" in text
    dup = post(client, "/auth/register", {"username": "alice", "password": "goodpass1", "confirm": "goodpass1"})
    assert dup.status_code == 400 and "already taken" in dup.get_data(as_text=True)


def test_login_wrong_password_and_logout(client, user):
    wrong = login(client, "alice", "wrongpass1")
    assert wrong.status_code == 401 and "Incorrect username or password" in wrong.get_data(as_text=True)
    assert login(client, "alice").status_code == 302
    assert client.get("/recommendations").status_code == 200
    post(client, "/auth/logout")
    assert client.get("/recommendations").status_code == 302


def test_login_redirects_to_next_but_not_to_other_sites(client, user):
    ok = post(client, "/auth/login", {"username": "alice", "password": PASSWORD, "next": "/my/watchlist"})
    assert ok.headers["Location"].endswith("/my/watchlist")
    post(client, "/auth/logout")
    evil = post(client, "/auth/login", {"username": "alice", "password": PASSWORD, "next": "https://evil.example"})
    assert "evil.example" not in evil.headers["Location"]


def test_protected_pages_redirect_to_login(client):
    for url in ["/recommendations", "/preferences", "/my/ratings", "/my/watchlist", "/account"]:
        response = client.get(url)
        assert response.status_code == 302 and "/auth/login" in response.headers["Location"], url


def test_post_without_csrf_token_is_rejected(client, user, movie_ids):
    response = client.post("/auth/login", data={"username": "alice", "password": PASSWORD})
    assert response.status_code == 400
    assert "form expired" in response.get_data(as_text=True)


# ----- admin-only catalogue management ----------------------------------
def test_normal_user_cannot_manage_movies(user_client, movie_ids):
    mid = movie_ids["Orbit"]
    assert user_client.get("/movies/new").status_code == 403
    assert post(user_client, "/movies/new", MOVIE_FORM).status_code == 403
    assert post(user_client, f"/movies/{mid}/delete").status_code == 403
    assert user_client.get("/movies/export.csv").status_code == 403


def test_admin_create_edit_delete_movie(admin_client, app):
    response = post(admin_client, "/movies/new", MOVIE_FORM)
    assert response.status_code == 302
    conn = db(app)
    movie = MovieRepository(conn).search(query="Brand New Film").items[0]
    assert movie.genres == ["Drama", "Thriller"] and movie.runtime_minutes == 101

    post(admin_client, f"/movies/{movie.id}/edit", {**MOVIE_FORM, "title": "Renamed Film", "genres": ["Comedy"]})
    edited = MovieRepository(conn).get(movie.id)
    assert edited.title == "Renamed Film" and edited.genres == ["Comedy"]

    assert post(admin_client, f"/movies/{movie.id}/delete").status_code == 302
    assert MovieRepository(conn).count() == 0
    conn.close()


def test_admin_pages_render_and_edit_form_is_prefilled(admin_client, movie_ids):
    assert admin_client.get("/movies/new").status_code == 200
    assert admin_client.get("/movies/import").status_code == 200
    page = admin_client.get(f"/movies/{movie_ids['Orbit']}/edit").get_data(as_text=True)
    assert 'value="Orbit"' in page and 'value="2013"' in page and 'value="100"' in page
    assert 'value="Thriller" checked' in page and 'value="Horror" checked' not in page
    assert admin_client.get("/movies/999/edit").status_code == 404


def test_security_headers(client):
    headers = client.get("/").headers
    assert headers["X-Frame-Options"] == "DENY"
    assert headers["X-Content-Type-Options"] == "nosniff"


def test_admin_form_shows_validation_errors(admin_client, app):
    response = post(admin_client, "/movies/new", {**MOVIE_FORM, "year": "1700", "genres": [], "title": ""})
    assert response.status_code == 400
    text = response.get_data(as_text=True)
    assert "Year must be between 1888 and 2100" in text
    assert "Choose at least one genre" in text
    assert "Title is required" in text
    assert 'value="A. Director"' in text  # the user's other input is kept


def test_admin_duplicate_movie(admin_client, movie_ids):
    response = post(admin_client, "/movies/new", {**MOVIE_FORM, "title": "Orbit", "year": "2013"})
    assert response.status_code == 400 and "already in the catalogue" in response.get_data(as_text=True)


def test_admin_csv_import_and_export(admin_client, app):
    csv_text = ("title,year,director,genres,description\n"
                "Imported One,2005,Dir,Drama,An imported description.\n"
                "Broken,notayear,Dir,Drama,An imported description.\n")
    response = post(admin_client, "/movies/import",
                    {"file": (io.BytesIO(csv_text.encode()), "movies.csv")},
                    content_type="multipart/form-data")
    text = response.get_data(as_text=True)
    assert "1 movie(s) added" in text and "Line 3" in text
    exported = admin_client.get("/movies/export.csv")
    assert exported.mimetype == "text/csv" and "Imported One" in exported.get_data(as_text=True)


def test_admin_csv_import_rejects_bad_files(admin_client):
    def upload(data: bytes, name: str):
        return post(admin_client, "/movies/import", {"file": (io.BytesIO(data), name)},
                    content_type="multipart/form-data")
    assert "must have a .csv extension" in upload(b"x", "movies.txt").get_data(as_text=True)
    assert "not valid UTF-8" in upload(b"\xff\xfe\x00bad", "m.csv").get_data(as_text=True)
    assert "Missing required column" in upload(b"name\nx\n", "m.csv").get_data(as_text=True)
    assert "Choose a CSV file" in post(admin_client, "/movies/import").get_data(as_text=True)


# ----- ratings, watchlist, preferences, recommendations -----------------
def test_rate_update_and_delete_rating(user_client, app, user, movie_ids):
    mid = movie_ids["Orbit"]
    post(user_client, f"/movies/{mid}/rate", {"score": "4", "review": "Tense!"})
    post(user_client, f"/movies/{mid}/rate", {"score": "5", "review": "Even better"})
    conn = db(app)
    assert RatingRepository(conn).get(user.id, mid).score == 5
    page = user_client.get("/my/ratings").get_data(as_text=True)
    assert "Orbit" in page and "Even better" in page
    post(user_client, f"/movies/{mid}/rating/delete")
    assert RatingRepository(conn).get(user.id, mid) is None
    conn.close()


def test_invalid_rating_shows_message_and_saves_nothing(user_client, app, user, movie_ids):
    mid = movie_ids["Orbit"]
    response = post(user_client, f"/movies/{mid}/rate", {"score": "9"}, follow_redirects=True)
    assert "Rating must be between 1 and 5" in response.get_data(as_text=True)
    conn = db(app)
    assert RatingRepository(conn).get(user.id, mid) is None
    conn.close()


def test_rating_requires_login(client, movie_ids):
    response = post(client, f"/movies/{movie_ids['Orbit']}/rate", {"score": "5"})
    assert response.status_code == 302 and "/auth/login" in response.headers["Location"]


def test_watchlist_flow(user_client, app, user, movie_ids):
    mid = movie_ids["Bank Job"]
    post(user_client, f"/movies/{mid}/watchlist")
    assert "Bank Job" in user_client.get("/my/watchlist").get_data(as_text=True)
    post(user_client, f"/my/watchlist/{mid}/toggle")
    conn = db(app)
    assert WatchlistRepository(conn).get(user.id, mid).watched is True
    csv_text = user_client.get("/my/watchlist.csv").get_data(as_text=True)
    assert "Bank Job" in csv_text and "yes" in csv_text
    post(user_client, f"/my/watchlist/{mid}/remove")
    assert WatchlistRepository(conn).get(user.id, mid) is None
    conn.close()


def test_preferences_drive_recommendations(user_client, movie_ids):
    empty = user_client.get("/recommendations").get_data(as_text=True)
    assert "We don't know your taste yet" in empty
    post(user_client, "/preferences", {"genres": ["Horror"]})
    page = user_client.get("/recommendations").get_data(as_text=True)
    assert "Haunted Manor" in page and "Matching genres: Horror" in page


def test_recommendations_explain_ratings_and_can_hide_watchlist(user_client, movie_ids):
    post(user_client, f"/movies/{movie_ids['Haunted Manor']}/rate", {"score": "5"})
    page = user_client.get("/recommendations").get_data(as_text=True)
    assert "Ghost Family" in page and "Because you rated Haunted Manor (1999) 5★" in page
    post(user_client, f"/movies/{movie_ids['Ghost Family']}/watchlist")
    hidden = user_client.get("/recommendations?hide_watchlist=1").get_data(as_text=True)
    assert "Ghost Family" not in hidden


def test_invalid_preferences(user_client):
    response = post(user_client, "/preferences", {"genres": ["Nonsense"]})
    assert response.status_code == 400 and "Unknown genre" in response.get_data(as_text=True)


# ----- account settings -------------------------------------------------
def test_change_password(user_client, app):
    bad = post(user_client, "/account/password",
               {"current_password": "wrongpass1", "new_password": "newpass123", "confirm": "newpass123"})
    assert bad.status_code == 400 and "Current password is incorrect" in bad.get_data(as_text=True)
    ok = post(user_client, "/account/password",
              {"current_password": PASSWORD, "new_password": "newpass123", "confirm": "newpass123"})
    assert ok.status_code == 302
    conn = db(app)
    assert UserRepository(conn).authenticate("alice", "newpass123")
    conn.close()


def test_delete_account(user_client, app):
    wrong = post(user_client, "/account/delete", {"password": "nope12345"})
    assert wrong.status_code == 400
    assert post(user_client, "/account/delete", {"password": PASSWORD}).status_code == 302
    conn = db(app)
    assert UserRepository(conn).find_by_username("alice") is None
    conn.close()
    assert user_client.get("/recommendations").status_code == 302  # logged out


def test_session_of_deleted_user_is_cleared(user_client, app, user):
    conn = db(app)
    UserRepository(conn).delete(user.id)
    conn.close()
    assert user_client.get("/recommendations").status_code == 302
