"""CSV import/export, including bad files and the bundled sample data."""

import csv
import io
from pathlib import Path

import pytest

from app.csv_io import export_movies, export_ratings, import_movies
from app.errors import ValidationError
from app.repositories import MovieRepository, RatingRepository

HEADER = "title,year,director,runtime_minutes,genres,keywords,description\n"
SAMPLE_CSV = Path(__file__).resolve().parent.parent / "data" / "movies.csv"


def test_import_valid_rows(conn):
    text = HEADER + (
        'Film One,2001,Dir A,90,Drama|Comedy,"a, b",A description long enough.\n'
        'Film Two,2002,Dir B,,Horror,,Another description here.\n'
    )
    result = import_movies(io.StringIO(text), MovieRepository(conn))
    assert (result.created, result.skipped_duplicates, result.errors) == (2, 0, [])
    film = MovieRepository(conn).search(query="Film One").items[0]
    assert film.genres == ["Comedy", "Drama"]


def test_import_reports_bad_rows_and_keeps_going(conn):
    text = HEADER + (
        "Good,2001,Dir,,Drama,,A description long enough.\n"
        "Bad Year,abcd,Dir,,Drama,,A description long enough.\n"
        "Bad Genre,2003,Dir,,Cooking,,A description long enough.\n"
        "\n"
        "Good,2001,Dir,,Drama,,Duplicate of the first row.\n"
    )
    result = import_movies(io.StringIO(text), MovieRepository(conn))
    assert result.created == 1
    assert result.skipped_duplicates == 1
    assert len(result.errors) == 2
    assert result.errors[0].startswith("Line 3:") and "whole number" in result.errors[0]
    assert result.errors[1].startswith("Line 4:") and "Unknown genre" in result.errors[1]


def test_import_rejects_missing_columns_and_empty_file(conn):
    with pytest.raises(ValidationError) as exc:
        import_movies(io.StringIO("title,year\nX,2000\n"), MovieRepository(conn))
    assert "director" in exc.value.errors["file"]
    with pytest.raises(ValidationError):
        import_movies(io.StringIO(""), MovieRepository(conn))


def test_export_round_trip(conn, movie_ids, tmp_path):
    exported = export_movies(MovieRepository(conn).all())
    # Import the export into a second, empty database: every movie comes back.
    from app.db import connect, init_schema
    other = connect(str(tmp_path / "other.sqlite3"))
    init_schema(other)
    result = import_movies(io.StringIO(exported), MovieRepository(other))
    assert result.created == len(movie_ids) and result.errors == []
    other.close()


def test_ratings_export_neutralises_formulas(conn, movie_ids, user):
    RatingRepository(conn).upsert(user.id, movie_ids["Orbit"], 4, "=HYPERLINK(\"http://x\")")
    rows = list(csv.reader(io.StringIO(export_ratings(RatingRepository(conn).for_user(user.id)))))
    assert rows[0] == ["title", "year", "genres", "your_rating", "review", "rated_at"]
    assert rows[1][4].startswith("'=")  # spreadsheet will show it as text, not run it


def test_bundled_sample_data_imports_cleanly(conn):
    """data/movies.csv must pass the same validation as the admin form."""
    with SAMPLE_CSV.open(encoding="utf-8", newline="") as f:
        result = import_movies(f, MovieRepository(conn))
    assert result.errors == []
    assert result.created >= 90
    assert result.skipped_duplicates == 0
