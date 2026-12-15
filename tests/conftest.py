"""Shared pytest fixtures.

Every test gets a brand-new SQLite file inside pytest's tmp_path folder, so
tests are isolated from each other and never touch instance/movies.sqlite3.
"""

import pytest

from app import create_app
from app.db import connect
from app.models import MovieInput
from app.repositories import MovieRepository, UserRepository

PASSWORD = "secret123"

# A tiny, hand-made catalogue with obvious clusters (space, ghosts, heists),
# so the expected recommendations are clear and easy to assert.
SAMPLE = [
    ("Space Rescue", 2015, ["Science Fiction", "Adventure"], "astronaut, mars, survival",
     "An astronaut stranded on Mars must survive alone until a rescue mission arrives."),
    ("Orbit", 2013, ["Science Fiction", "Thriller"], "astronaut, orbit, survival",
     "An astronaut drifting in orbit fights for survival after her shuttle is destroyed."),
    ("Haunted Manor", 1999, ["Horror"], "ghosts, haunted house, family",
     "A family moves into an old manor and discovers ghosts haunting every room."),
    ("Ghost Family", 2018, ["Horror", "Drama"], "ghosts, grief, family",
     "After a funeral, a grieving family is visited by ghosts who will not leave."),
    ("Bank Job", 2008, ["Crime", "Thriller"], "heist, bank, robbery, team",
     "A team of thieves plans a daring heist on the most secure bank in the city."),
    ("Casino Crew", 2001, ["Crime", "Comedy"], "heist, casino, team, con",
     "A charming crew of con artists plots a heist on three casinos in one night."),
    ("Wedding Bells", 2010, ["Comedy", "Romance"], "wedding, love, family",
     "Two families clash in hilarious ways while planning a big wedding."),
]


@pytest.fixture
def app(tmp_path):
    return create_app({
        "TESTING": True,
        "DATABASE": str(tmp_path / "test.sqlite3"),
        "SECRET_KEY": "test-secret",
        "TMDB_API_KEY": "",  # never call the real TMDB API from tests
    })


@pytest.fixture
def conn(app):
    connection = connect(app.config["DATABASE"])
    yield connection
    connection.close()


@pytest.fixture
def movie_ids(conn) -> dict[str, int]:
    """Insert SAMPLE and return {title: id}."""
    repo = MovieRepository(conn)
    ids = {}
    for title, year, genres, keywords, description in SAMPLE:
        ids[title] = repo.create(MovieInput(
            title=title, year=year, director="Test Director", description=description,
            keywords=keywords, runtime_minutes=100, genres=genres,
        ))
    return ids


@pytest.fixture
def client(app):
    return app.test_client()


def csrf_token(client) -> str:
    """Read (or create) the CSRF token stored in the test client's session."""
    with client.session_transaction() as sess:
        sess.setdefault("_csrf", "test-csrf-token")
        return sess["_csrf"]


def post(client, url, data=None, **kwargs):
    """POST with a valid CSRF token, like a real form would."""
    return client.post(url, data={**(data or {}), "csrf_token": csrf_token(client)}, **kwargs)


def login(client, username, password=PASSWORD):
    return post(client, "/auth/login", {"username": username, "password": password})


@pytest.fixture
def user(conn):
    return UserRepository(conn).create("alice", PASSWORD)


@pytest.fixture
def admin(conn):
    return UserRepository(conn).create("admin", PASSWORD, is_admin=True)


@pytest.fixture
def user_client(client, user):
    login(client, "alice")
    return client


@pytest.fixture
def admin_client(client, admin):
    login(client, "admin")
    return client
