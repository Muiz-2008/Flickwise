"""Database access layer.

Each repository class owns the SQL for one area of the app (movies, users,
ratings, watchlist). Routes call methods such as ``movies.create(...)`` and
never write SQL themselves. That keeps queries in one place, makes them easy
to test against a temporary database, and means every query uses ``?``
placeholders, which prevents SQL injection.
"""

import sqlite3
from collections.abc import Iterable

from werkzeug.security import check_password_hash, generate_password_hash

from .errors import AuthenticationError, DuplicateError, NotFoundError, ValidationError
from .models import Movie, MovieInput, Page, Rating, User, WatchlistItem


class BaseRepository:
    """Shared connection and helpers for all repositories."""

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def _one(self, sql: str, params: Iterable = ()) -> sqlite3.Row | None:
        return self._conn.execute(sql, tuple(params)).fetchone()

    def _all(self, sql: str, params: Iterable = ()) -> list[sqlite3.Row]:
        return self._conn.execute(sql, tuple(params)).fetchall()

    def _genres_by_movie(self, movie_ids: list[int]) -> dict[int, list[str]]:
        if not movie_ids:
            return {}
        placeholders = ",".join("?" * len(movie_ids))
        rows = self._all(
            f"""SELECT mg.movie_id, g.name FROM movie_genres mg
                JOIN genres g ON g.id = mg.genre_id
                WHERE mg.movie_id IN ({placeholders}) ORDER BY g.name""",
            movie_ids,
        )
        result: dict[int, list[str]] = {mid: [] for mid in movie_ids}
        for row in rows:
            result[row["movie_id"]].append(row["name"])
        return result

    def _movies_from_rows(self, rows: list[sqlite3.Row]) -> list[Movie]:
        """Build Movie objects (with genres) from rows of MOVIE_SELECT."""
        genres = self._genres_by_movie([r["id"] for r in rows])
        return [
            Movie(
                id=r["id"], title=r["title"], year=r["year"], director=r["director"],
                description=r["description"], keywords=r["keywords"],
                runtime_minutes=r["runtime_minutes"], genres=genres.get(r["id"], []),
                average_rating=round(r["avg_rating"], 1) if r["avg_rating"] is not None else None,
                rating_count=r["rating_count"], tmdb_id=r["tmdb_id"], poster_path=r["poster_path"],
                backdrop_path=r["backdrop_path"], trailer_key=r["trailer_key"],
            )
            for r in rows
        ]


# Movie columns plus each movie's average rating and number of ratings.
MOVIE_SELECT = """
    SELECT m.id, m.title, m.year, m.director, m.runtime_minutes, m.description,
           m.keywords, m.tmdb_id, m.poster_path, m.backdrop_path, m.trailer_key,
           r.avg_rating, COALESCE(r.rating_count, 0) AS rating_count
    FROM movies m
    LEFT JOIN (SELECT movie_id, AVG(score) AS avg_rating, COUNT(*) AS rating_count
               FROM ratings GROUP BY movie_id) r ON r.movie_id = m.id
"""

# Only these ORDER BY clauses can ever reach SQL; the user picks a key.
SORT_SQL = {
    "title": "m.title COLLATE NOCASE, m.year",
    "year_desc": "m.year DESC, m.title COLLATE NOCASE",
    "year_asc": "m.year ASC, m.title COLLATE NOCASE",
    "rating": "r.avg_rating IS NULL, r.avg_rating DESC, rating_count DESC, m.title COLLATE NOCASE",
}


def _escape_like(text: str) -> str:
    """Make % and _ in a search term match literally in a LIKE pattern."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class GenreRepository(BaseRepository):
    def list_names(self) -> list[str]:
        return [r["name"] for r in self._all("SELECT name FROM genres ORDER BY name")]

    def counts(self) -> dict[str, int]:
        rows = self._all(
            """SELECT g.name, COUNT(mg.movie_id) AS n FROM genres g
               LEFT JOIN movie_genres mg ON mg.genre_id = g.id
               GROUP BY g.id ORDER BY g.name"""
        )
        return {r["name"]: r["n"] for r in rows}

    def ids_for(self, names: list[str]) -> list[int]:
        if not names:
            return []
        placeholders = ",".join("?" * len(names))
        rows = self._all(f"SELECT id, name FROM genres WHERE name IN ({placeholders})", names)
        found = {r["name"].lower(): r["id"] for r in rows}
        missing = [n for n in names if n.lower() not in found]
        if missing:
            raise ValidationError({"genres": f"Unknown genre(s): {', '.join(missing)}"})
        return [found[n.lower()] for n in names]


class MovieRepository(BaseRepository):
    def get(self, movie_id: int) -> Movie:
        row = self._one(MOVIE_SELECT + " WHERE m.id = ?", (movie_id,))
        if row is None:
            raise NotFoundError(f"Movie {movie_id} was not found.")
        return self._movies_from_rows([row])[0]

    def get_many(self, movie_ids: list[int]) -> dict[int, Movie]:
        if not movie_ids:
            return {}
        placeholders = ",".join("?" * len(movie_ids))
        rows = self._all(MOVIE_SELECT + f" WHERE m.id IN ({placeholders})", movie_ids)
        return {m.id: m for m in self._movies_from_rows(rows)}

    def all(self) -> list[Movie]:
        return self._movies_from_rows(self._all(MOVIE_SELECT + " ORDER BY m.id"))

    def count(self) -> int:
        return self._one("SELECT COUNT(*) AS n FROM movies")["n"]

    def search(
        self, *, query: str = "", genre: str | None = None, sort: str = "title",
        page: int = 1, per_page: int = 12,
    ) -> Page:
        """Search title, director and keywords; optionally filter by genre."""
        where, params = [], []
        if query:
            pattern = f"%{_escape_like(query)}%"
            where.append(
                "(m.title LIKE ? ESCAPE '\\' OR m.director LIKE ? ESCAPE '\\' "
                "OR m.keywords LIKE ? ESCAPE '\\')"
            )
            params += [pattern, pattern, pattern]
        if genre:
            where.append(
                """m.id IN (SELECT mg.movie_id FROM movie_genres mg
                            JOIN genres g ON g.id = mg.genre_id WHERE g.name = ?)"""
            )
            params.append(genre)
        where_sql = (" WHERE " + " AND ".join(where)) if where else ""

        total = self._one(f"SELECT COUNT(*) AS n FROM movies m{where_sql}", params)["n"]
        pages = max(1, -(-total // per_page))
        page = min(max(page, 1), pages)  # an out-of-range page shows the last page
        rows = self._all(
            MOVIE_SELECT + where_sql + f" ORDER BY {SORT_SQL.get(sort, SORT_SQL['title'])} LIMIT ? OFFSET ?",
            params + [per_page, (page - 1) * per_page],
        )
        return Page(items=self._movies_from_rows(rows), page=page, per_page=per_page, total=total)

    def top_rated(self, limit: int = 8, min_ratings: int = 1) -> list[Movie]:
        rows = self._all(
            MOVIE_SELECT + " WHERE COALESCE(r.rating_count, 0) >= ? ORDER BY "
            + SORT_SQL["rating"] + " LIMIT ?",
            (min_ratings, limit),
        )
        return self._movies_from_rows(rows)

    def recent(self, limit: int = 8) -> list[Movie]:
        return self._movies_from_rows(self._all(MOVIE_SELECT + " ORDER BY m.id DESC LIMIT ?", (limit,)))

    def create(self, data: MovieInput) -> int:
        genre_ids = GenreRepository(self._conn).ids_for(data.genres)
        try:
            with self._conn:  # one transaction: movie and its genres succeed or fail together
                cur = self._conn.execute(
                    """INSERT INTO movies (title, year, director, runtime_minutes, description, keywords)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (data.title, data.year, data.director, data.runtime_minutes,
                     data.description, data.keywords),
                )
                movie_id = cur.lastrowid
                self._set_genres(movie_id, genre_ids)
        except sqlite3.IntegrityError as exc:
            if "UNIQUE" in str(exc):
                raise DuplicateError(f"'{data.title}' ({data.year}) is already in the catalogue.") from exc
            raise
        return movie_id

    def update(self, movie_id: int, data: MovieInput) -> None:
        self.get(movie_id)  # raises NotFoundError for an unknown id
        genre_ids = GenreRepository(self._conn).ids_for(data.genres)
        try:
            with self._conn:
                self._conn.execute(
                    """UPDATE movies SET title = ?, year = ?, director = ?, runtime_minutes = ?,
                              description = ?, keywords = ?, updated_at = datetime('now')
                       WHERE id = ?""",
                    (data.title, data.year, data.director, data.runtime_minutes,
                     data.description, data.keywords, movie_id),
                )
                self._conn.execute("DELETE FROM movie_genres WHERE movie_id = ?", (movie_id,))
                self._set_genres(movie_id, genre_ids)
        except sqlite3.IntegrityError as exc:
            if "UNIQUE" in str(exc):
                raise DuplicateError(f"Another movie called '{data.title}' ({data.year}) already exists.") from exc
            raise

    def delete(self, movie_id: int) -> None:
        with self._conn:
            cur = self._conn.execute("DELETE FROM movies WHERE id = ?", (movie_id,))
        if cur.rowcount == 0:
            raise NotFoundError(f"Movie {movie_id} was not found.")

    def exists(self, title: str, year: int) -> bool:
        return self._one(
            "SELECT 1 FROM movies WHERE title = ? COLLATE NOCASE AND year = ?", (title, year)
        ) is not None

    def set_artwork(self, movie_id: int, *, tmdb_id: int | None, poster_path: str | None,
                    backdrop_path: str | None, trailer_key: str | None) -> None:
        with self._conn:
            cur = self._conn.execute(
                """UPDATE movies SET tmdb_id = ?, poster_path = ?, backdrop_path = ?, trailer_key = ?
                   WHERE id = ?""",
                (tmdb_id, poster_path, backdrop_path, trailer_key, movie_id),
            )
        if cur.rowcount == 0:
            raise NotFoundError(f"Movie {movie_id} was not found.")

    def missing_artwork(self) -> list[Movie]:
        return self._movies_from_rows(self._all(MOVIE_SELECT + " WHERE m.tmdb_id IS NULL ORDER BY m.id"))

    def with_backdrops(self, limit: int = 10) -> list[Movie]:
        rows = self._all(MOVIE_SELECT + " WHERE m.backdrop_path IS NOT NULL ORDER BY "
                         + SORT_SQL["rating"] + " LIMIT ?", (limit,))
        return self._movies_from_rows(rows)

    def _set_genres(self, movie_id: int, genre_ids: list[int]) -> None:
        self._conn.executemany(
            "INSERT INTO movie_genres (movie_id, genre_id) VALUES (?, ?)",
            [(movie_id, gid) for gid in genre_ids],
        )


# A real hash of a random string. Checking a password against it when the
# username does not exist makes "unknown user" take as long as "wrong
# password", so response times do not reveal which usernames are registered.
_DUMMY_HASH = generate_password_hash("not-a-real-password-0")


class UserRepository(BaseRepository):
    @staticmethod
    def _to_user(row: sqlite3.Row) -> User:
        return User(id=row["id"], username=row["username"],
                    is_admin=bool(row["is_admin"]), created_at=row["created_at"])

    def create(self, username: str, password: str, *, is_admin: bool = False) -> User:
        try:
            with self._conn:
                cur = self._conn.execute(
                    "INSERT INTO users (username, password_hash, is_admin) VALUES (?, ?, ?)",
                    # Only a salted hash is stored, never the password itself.
                    (username, generate_password_hash(password), int(is_admin)),
                )
        except sqlite3.IntegrityError as exc:
            raise DuplicateError(f"The username '{username}' is already taken.") from exc
        return self.get(cur.lastrowid)

    def get(self, user_id: int) -> User:
        row = self._one("SELECT * FROM users WHERE id = ?", (user_id,))
        if row is None:
            raise NotFoundError("User not found.")
        return self._to_user(row)

    def find_by_username(self, username: str) -> User | None:
        row = self._one("SELECT * FROM users WHERE username = ?", (username,))
        return self._to_user(row) if row else None

    def authenticate(self, username: str, password: str) -> User:
        row = self._one("SELECT * FROM users WHERE username = ?", (str(username).strip(),))
        if row is None:
            check_password_hash(_DUMMY_HASH, password)
            raise AuthenticationError("Incorrect username or password.")
        if not check_password_hash(row["password_hash"], password):
            raise AuthenticationError("Incorrect username or password.")
        return self._to_user(row)

    def change_password(self, user_id: int, current: str, new: str) -> None:
        row = self._one("SELECT password_hash FROM users WHERE id = ?", (user_id,))
        if row is None:
            raise NotFoundError("User not found.")
        if not check_password_hash(row["password_hash"], current):
            raise ValidationError({"current_password": "Current password is incorrect."})
        with self._conn:
            self._conn.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?", (generate_password_hash(new), user_id)
            )

    def set_admin(self, user_id: int, is_admin: bool) -> None:
        with self._conn:
            cur = self._conn.execute("UPDATE users SET is_admin = ? WHERE id = ?", (int(is_admin), user_id))
        if cur.rowcount == 0:
            raise NotFoundError("User not found.")

    def delete(self, user_id: int) -> None:
        with self._conn:  # preferences, ratings and watchlist go too (ON DELETE CASCADE)
            cur = self._conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        if cur.rowcount == 0:
            raise NotFoundError("User not found.")

    def get_preferences(self, user_id: int) -> list[str]:
        rows = self._all(
            """SELECT g.name FROM user_genre_preferences p JOIN genres g ON g.id = p.genre_id
               WHERE p.user_id = ? ORDER BY g.name""",
            (user_id,),
        )
        return [r["name"] for r in rows]

    def set_preferences(self, user_id: int, genres: list[str]) -> None:
        genre_ids = GenreRepository(self._conn).ids_for(genres)
        with self._conn:  # replace the whole set in one transaction
            self._conn.execute("DELETE FROM user_genre_preferences WHERE user_id = ?", (user_id,))
            self._conn.executemany(
                "INSERT INTO user_genre_preferences (user_id, genre_id) VALUES (?, ?)",
                [(user_id, gid) for gid in genre_ids],
            )


class RatingRepository(BaseRepository):
    def upsert(self, user_id: int, movie_id: int, score: int, review: str = "") -> None:
        """Create the user's rating for a movie, or replace it if one exists."""
        MovieRepository(self._conn).get(movie_id)  # clear NotFoundError instead of an FK error
        with self._conn:
            self._conn.execute(
                """INSERT INTO ratings (user_id, movie_id, score, review) VALUES (?, ?, ?, ?)
                   ON CONFLICT (user_id, movie_id)
                   DO UPDATE SET score = excluded.score, review = excluded.review,
                                 updated_at = datetime('now')""",
                (user_id, movie_id, score, review),
            )

    def get(self, user_id: int, movie_id: int) -> Rating | None:
        row = self._one("SELECT * FROM ratings WHERE user_id = ? AND movie_id = ?", (user_id, movie_id))
        if row is None:
            return None
        return Rating(row["user_id"], row["movie_id"], row["score"], row["review"], row["updated_at"])

    def delete(self, user_id: int, movie_id: int) -> None:
        with self._conn:
            cur = self._conn.execute(
                "DELETE FROM ratings WHERE user_id = ? AND movie_id = ?", (user_id, movie_id)
            )
        if cur.rowcount == 0:
            raise NotFoundError("You have not rated this movie.")

    def for_user(self, user_id: int) -> list[Rating]:
        rows = self._all(
            "SELECT * FROM ratings WHERE user_id = ? ORDER BY updated_at DESC, movie_id DESC", (user_id,)
        )
        movies = MovieRepository(self._conn).get_many([r["movie_id"] for r in rows])
        return [
            Rating(r["user_id"], r["movie_id"], r["score"], r["review"], r["updated_at"],
                   movie=movies.get(r["movie_id"]))
            for r in rows
        ]

    def scores_for_user(self, user_id: int) -> dict[int, int]:
        rows = self._all("SELECT movie_id, score FROM ratings WHERE user_id = ?", (user_id,))
        return {r["movie_id"]: r["score"] for r in rows}

    def reviews_for_movie(self, movie_id: int, limit: int = 10) -> list[dict]:
        rows = self._all(
            """SELECT u.username, r.score, r.review, r.updated_at FROM ratings r
               JOIN users u ON u.id = r.user_id
               WHERE r.movie_id = ? AND r.review != '' ORDER BY r.updated_at DESC LIMIT ?""",
            (movie_id, limit),
        )
        return [dict(r) for r in rows]


class WatchlistRepository(BaseRepository):
    def add(self, user_id: int, movie_id: int) -> bool:
        """Add a movie; returns False if it was already on the list."""
        MovieRepository(self._conn).get(movie_id)
        with self._conn:
            cur = self._conn.execute(
                "INSERT OR IGNORE INTO watchlist (user_id, movie_id) VALUES (?, ?)", (user_id, movie_id)
            )
        return cur.rowcount == 1

    def set_watched(self, user_id: int, movie_id: int, watched: bool) -> None:
        with self._conn:
            cur = self._conn.execute(
                "UPDATE watchlist SET watched = ? WHERE user_id = ? AND movie_id = ?",
                (int(watched), user_id, movie_id),
            )
        if cur.rowcount == 0:
            raise NotFoundError("That movie is not on your watchlist.")

    def remove(self, user_id: int, movie_id: int) -> None:
        with self._conn:
            cur = self._conn.execute(
                "DELETE FROM watchlist WHERE user_id = ? AND movie_id = ?", (user_id, movie_id)
            )
        if cur.rowcount == 0:
            raise NotFoundError("That movie is not on your watchlist.")

    def get(self, user_id: int, movie_id: int) -> WatchlistItem | None:
        row = self._one("SELECT * FROM watchlist WHERE user_id = ? AND movie_id = ?", (user_id, movie_id))
        if row is None:
            return None
        return WatchlistItem(row["user_id"], row["movie_id"], bool(row["watched"]), row["added_at"])

    def for_user(self, user_id: int) -> list[WatchlistItem]:
        rows = self._all(
            "SELECT * FROM watchlist WHERE user_id = ? ORDER BY watched, added_at DESC, movie_id DESC",
            (user_id,),
        )
        movies = MovieRepository(self._conn).get_many([r["movie_id"] for r in rows])
        return [
            WatchlistItem(r["user_id"], r["movie_id"], bool(r["watched"]), r["added_at"],
                          movie=movies.get(r["movie_id"]))
            for r in rows
        ]

    def movie_ids(self, user_id: int) -> set[int]:
        return {r["movie_id"] for r in self._all("SELECT movie_id FROM watchlist WHERE user_id = ?", (user_id,))}
