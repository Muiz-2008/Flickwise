"""Input validation: good input is cleaned, bad input is rejected with clear messages."""

import pytest

from app.errors import ValidationError
from app.validation import (
    normalise_genres, normalise_keywords, parse_genre_filter, parse_page, parse_sort,
    validate_genre_selection, validate_movie, validate_password, validate_rating,
    validate_registration, validate_username,
)

VALID = {
    "title": "  The   Test Movie ", "year": "2020", "director": "Ada Director",
    "runtime_minutes": "", "description": "A perfectly ordinary description.",
    "keywords": "Space, SPACE, survival ,",
}


def test_valid_movie_is_cleaned():
    data = validate_movie(VALID, ["science fiction", "Drama", "drama"])
    assert data.title == "The Test Movie"          # whitespace collapsed
    assert data.year == 2020                        # converted to int
    assert data.runtime_minutes is None             # optional field left blank
    assert data.keywords == "space, survival"       # lower-cased and de-duplicated
    assert data.genres == ["Science Fiction", "Drama"]  # canonical spelling, no duplicates


@pytest.mark.parametrize("field,value,expected", [
    ("title", "   ", "Title is required"),
    ("year", "abc", "whole number"),
    ("year", "1700", "between 1888 and 2100"),
    ("year", "", "Year is required"),
    ("director", "", "Director is required"),
    ("runtime_minutes", "0", "between 1 and 600"),
    ("runtime_minutes", "2.5", "whole number"),
    ("description", "short", "at least 10"),
    ("description", "x" * 2001, "at most 2000"),
    ("title", "x" * 201, "at most 200"),
])
def test_invalid_movie_fields(field, value, expected):
    with pytest.raises(ValidationError) as exc:
        validate_movie({**VALID, field: value}, ["Drama"])
    assert expected in exc.value.errors[field]


def test_movie_requires_a_known_genre():
    with pytest.raises(ValidationError) as exc:
        validate_movie(VALID, [])
    assert "at least one genre" in exc.value.errors["genres"]
    with pytest.raises(ValidationError) as exc:
        validate_movie(VALID, ["Cooking"])
    assert "Unknown genre" in exc.value.errors["genres"]


def test_all_errors_reported_together():
    with pytest.raises(ValidationError) as exc:
        validate_movie({"title": "", "year": "x"}, [])
    assert {"title", "year", "director", "description", "genres"} <= set(exc.value.errors)


def test_keyword_limits():
    with pytest.raises(ValueError):
        normalise_keywords(", ".join(f"word{i}" for i in range(21)))
    with pytest.raises(ValueError):
        normalise_keywords("x" * 41)
    assert normalise_keywords(None) == ""


def test_normalise_genres_skips_blanks():
    assert normalise_genres(["", " action ", "ACTION"]) == ["Action"]


@pytest.mark.parametrize("score", ["0", "6", "", "four", None, "3.5"])
def test_invalid_rating_scores(score):
    with pytest.raises(ValidationError) as exc:
        validate_rating(score, "")
    assert "score" in exc.value.errors


def test_rating_review_length_and_cleaning():
    assert validate_rating("5", "  Great   film ") == (5, "Great film")
    with pytest.raises(ValidationError) as exc:
        validate_rating("4", "x" * 501)
    assert "review" in exc.value.errors


@pytest.mark.parametrize("name", ["ab", "a" * 31, "has space", "semi;colon", "", "dröm"])
def test_invalid_usernames(name):
    with pytest.raises(ValidationError):
        validate_username(name)


def test_valid_username_is_trimmed():
    assert validate_username("  movie_fan_1 ") == "movie_fan_1"


@pytest.mark.parametrize("pw", ["short1", "onlyletters", "12345678", "a1" * 65])
def test_weak_passwords_rejected(pw):
    with pytest.raises(ValidationError):
        validate_password(pw)


def test_registration_collects_all_errors():
    with pytest.raises(ValidationError) as exc:
        validate_registration("x", "abc", "different")
    assert set(exc.value.errors) == {"username", "password", "confirm"}
    assert validate_registration("bob", "goodpass1", "goodpass1") == ("bob", "goodpass1")


def test_genre_selection_allows_empty_but_not_unknown():
    assert validate_genre_selection([]) == []
    with pytest.raises(ValidationError):
        validate_genre_selection(["Nonsense"])


@pytest.mark.parametrize("raw,expected", [("3", 3), ("0", 1), ("-2", 1), ("abc", 1), (None, 1)])
def test_parse_page(raw, expected):
    assert parse_page(raw) == expected


def test_query_string_whitelists():
    assert parse_sort("rating") == "rating"
    assert parse_sort("DROP TABLE movies") == "title"
    assert parse_genre_filter("horror") == "Horror"
    assert parse_genre_filter("not-a-genre") is None
