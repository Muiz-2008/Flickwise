"""CSV file handling: import movies, export movies / ratings / watchlist.

Import is used both by the ``flask seed`` command (reading data/movies.csv)
and by the admin upload page. Every row goes through the same validation as
the web form, and one bad row is reported without stopping the others.
"""

import csv
import io
import re
from dataclasses import dataclass, field
from typing import TextIO

from .errors import DuplicateError, ValidationError
from .models import Movie, Rating, WatchlistItem
from .repositories import MovieRepository
from .validation import validate_movie

MOVIE_COLUMNS = ["title", "year", "director", "runtime_minutes", "genres", "keywords", "description"]
REQUIRED_COLUMNS = {"title", "year", "director", "genres", "description"}
MAX_IMPORT_ROWS = 5000


@dataclass
class ImportResult:
    created: int = 0
    skipped_duplicates: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def summary(self) -> str:
        return (f"{self.created} movie(s) added, {self.skipped_duplicates} duplicate(s) skipped, "
                f"{len(self.errors)} row(s) with errors.")


def import_movies(stream: TextIO, repo: MovieRepository) -> ImportResult:
    """Read movies from CSV text. Genres in a cell are separated by '|'."""
    reader = csv.DictReader(stream)
    if reader.fieldnames is None:
        raise ValidationError({"file": "The file is empty."})
    headers = {h.strip().lower() for h in reader.fieldnames if h}
    missing = REQUIRED_COLUMNS - headers
    if missing:
        raise ValidationError({"file": f"Missing required column(s): {', '.join(sorted(missing))}."})

    result = ImportResult()
    # Line 1 is the header, so the first data row is line 2 in a spreadsheet.
    for line_no, raw in enumerate(reader, start=2):
        if line_no - 1 > MAX_IMPORT_ROWS:
            result.errors.append(f"Stopped after {MAX_IMPORT_ROWS} rows; the rest were not imported.")
            break
        row = {(k or "").strip().lower(): (v or "") for k, v in raw.items() if k}
        if not any(str(v).strip() for v in row.values()):
            continue  # ignore blank lines
        try:
            data = validate_movie(row, row.get("genres", "").split("|"))
            if repo.exists(data.title, data.year):
                result.skipped_duplicates += 1
                continue
            repo.create(data)
            result.created += 1
        except ValidationError as exc:
            result.errors.append(f"Line {line_no}: " + "; ".join(exc.errors.values()))
        except DuplicateError:
            result.skipped_duplicates += 1
    return result


ARTWORK_COLUMNS = ["title", "year", "tmdb_id", "poster_path", "backdrop_path", "trailer_key"]


def export_artwork(movies: list[Movie]) -> str:
    """TMDB references for every movie that has them (saved as data/artwork.csv).

    Keeping this file in the repository means a fresh install, or a server
    without access to the TMDB API, gets posters straight from `seed`.
    """
    return _write(ARTWORK_COLUMNS, [
        [m.title, m.year, m.tmdb_id, m.poster_path or "", m.backdrop_path or "", m.trailer_key or ""]
        for m in movies if m.tmdb_id
    ])


def apply_artwork(stream: TextIO, repo: MovieRepository) -> int:
    """Attach artwork from an artwork CSV to matching movies (title + year).
    Returns how many movies were updated; unknown or malformed rows are skipped."""
    by_key = {(m.title.lower(), m.year): m.id for m in repo.all()}
    updated = 0
    for row in csv.DictReader(stream):
        try:
            key = ((row.get("title") or "").strip().lower(), int(row.get("year") or 0))
            tmdb_id = int(row.get("tmdb_id") or 0)
        except ValueError:
            continue
        movie_id = by_key.get(key)
        if movie_id is None or not tmdb_id:
            continue
        clean = {k: (row.get(k) or "").strip() or None for k in ("poster_path", "backdrop_path", "trailer_key")}
        # Image paths from TMDB look like "/abc123.jpg"; anything else is ignored.
        for k in ("poster_path", "backdrop_path"):
            if clean[k] and not (clean[k].startswith("/") and clean[k].count("/") == 1):
                clean[k] = None
        if clean["trailer_key"] and not re.fullmatch(r"[A-Za-z0-9_-]{6,20}", clean["trailer_key"]):
            clean["trailer_key"] = None  # YouTube video ids only; it goes into the player's URL
        repo.set_artwork(movie_id, tmdb_id=tmdb_id, **clean)
        updated += 1
    return updated


def _safe_cell(value) -> str:
    """Stop spreadsheet apps from running user text as a formula
    (so-called CSV injection) by prefixing risky first characters."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@") else text


def _write(header: list[str], rows: list[list]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(header)
    writer.writerows(rows)
    return buffer.getvalue()


def export_movies(movies: list[Movie]) -> str:
    """Same columns as import, so an export can be re-imported elsewhere."""
    return _write(MOVIE_COLUMNS, [
        [m.title, m.year, m.director, m.runtime_minutes or "", "|".join(m.genres), m.keywords, m.description]
        for m in movies
    ])


def export_ratings(ratings: list[Rating]) -> str:
    return _write(["title", "year", "genres", "your_rating", "review", "rated_at"], [
        [_safe_cell(r.movie.title), r.movie.year, "|".join(r.movie.genres), r.score,
         _safe_cell(r.review), r.updated_at]
        for r in ratings if r.movie
    ])


def export_watchlist(items: list[WatchlistItem]) -> str:
    return _write(["title", "year", "genres", "watched", "added_at"], [
        [_safe_cell(i.movie.title), i.movie.year, "|".join(i.movie.genres),
         "yes" if i.watched else "no", i.added_at]
        for i in items if i.movie
    ])
