"""Application settings.

Values can be overridden with environment variables, so the same code runs on
a laptop, in the tests and on the live server without edits.
"""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


class Config:
    # Product name shown across the site. Change it here (or with APP_NAME) to rebrand.
    APP_NAME = os.environ.get("APP_NAME") or "Flickwise"
    APP_TAGLINE = "Movie recommendations that explain themselves."

    # A fixed fallback key is fine for local development only. On the live
    # server SECRET_KEY must be set, otherwise anyone could forge sessions.
    # `or` (not a get() default) so an empty line such as "SECRET_KEY=" in .env
    # falls back to the default instead of leaving the app with no key at all.
    SECRET_KEY = os.environ.get("SECRET_KEY") or "dev-only-change-me"
    DATABASE = os.environ.get("DATABASE_PATH") or str(BASE_DIR / "instance" / "movies.sqlite3")
    SAMPLE_DATA = str(BASE_DIR / "data" / "movies.csv")
    ARTWORK_DATA = str(BASE_DIR / "data" / "artwork.csv")

    # The Movie Database (TMDB) supplies posters, backdrops and trailer links.
    # Without a key the app still works and shows generated placeholder art.
    TMDB_API_KEY = (os.environ.get("TMDB_API_KEY") or "").strip()
    TMDB_TIMEOUT = 8  # seconds per request

    MOVIES_PER_PAGE = 18
    RECOMMENDATION_COUNT = 12
    MAX_CONTENT_LENGTH = 1 * 1024 * 1024  # largest accepted upload (CSV import): 1 MB

    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "0") == "1"

    TESTING = False
