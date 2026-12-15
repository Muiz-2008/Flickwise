"""Input validation.

Every value that comes from a user (web forms, query strings, CSV files) goes
through these functions before it reaches the database. Each validator either
returns clean, correctly typed data or raises ValidationError with a message
per field, so the form can be shown again with every problem listed.
"""

import re
from collections.abc import Iterable

from .errors import ValidationError
from .models import MovieInput

# The fixed list of genres. Keeping it closed avoids near-duplicates such as
# "Sci-Fi", "SciFi" and "Science Fiction", which would weaken genre matching.
GENRES: tuple[str, ...] = (
    "Action", "Adventure", "Animation", "Biography", "Comedy", "Crime",
    "Drama", "Family", "Fantasy", "History", "Horror", "Music", "Mystery",
    "Romance", "Science Fiction", "Sport", "Thriller", "War",
)
_GENRE_LOOKUP = {g.lower(): g for g in GENRES}

MIN_YEAR, MAX_YEAR = 1888, 2100  # 1888: the oldest surviving film
USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,30}$")
SORT_OPTIONS = ("title", "year_desc", "year_asc", "rating")


def clean_text(value, *, label: str, min_len: int = 0, max_len: int = 200) -> str:
    """Trim whitespace, collapse internal runs of spaces and check the length."""
    text = " ".join(str(value or "").split())
    if min_len and not text:
        raise ValueError(f"{label} is required.")
    if len(text) < min_len:
        raise ValueError(f"{label} must be at least {min_len} characters.")
    if len(text) > max_len:
        raise ValueError(f"{label} must be at most {max_len} characters.")
    return text


def parse_int(value, *, label: str, minimum: int, maximum: int, required: bool = True) -> int | None:
    """Convert text to an int within [minimum, maximum]."""
    text = str(value if value is not None else "").strip()
    if not text:
        if required:
            raise ValueError(f"{label} is required.")
        return None
    try:
        number = int(text)
    except ValueError:
        raise ValueError(f"{label} must be a whole number.") from None
    if not minimum <= number <= maximum:
        raise ValueError(f"{label} must be between {minimum} and {maximum}.")
    return number


def normalise_genres(names: Iterable[str]) -> list[str]:
    """Map genre names to their canonical spelling, rejecting unknown ones."""
    result: list[str] = []
    for raw in names:
        name = str(raw).strip()
        if not name:
            continue
        canonical = _GENRE_LOOKUP.get(name.lower())
        if canonical is None:
            raise ValueError(f"Unknown genre '{name}'. Choose from: {', '.join(GENRES)}.")
        if canonical not in result:
            result.append(canonical)
    return result


def normalise_keywords(value) -> str:
    """Comma-separated keywords → lower-case, de-duplicated, comma-separated."""
    seen: list[str] = []
    for part in str(value or "").split(","):
        word = " ".join(part.lower().split())
        if not word:
            continue
        if len(word) > 40:
            raise ValueError("Each keyword must be at most 40 characters.")
        if word not in seen:
            seen.append(word)
    if len(seen) > 20:
        raise ValueError("Use at most 20 keywords.")
    return ", ".join(seen)


def validate_movie(data, genres: Iterable[str]) -> MovieInput:
    """Validate the fields of a movie (from the admin form or a CSV row)."""
    errors: dict[str, str] = {}
    values: dict = {}

    checks = {
        "title": lambda: clean_text(data.get("title"), label="Title", min_len=1, max_len=200),
        "year": lambda: parse_int(data.get("year"), label="Year", minimum=MIN_YEAR, maximum=MAX_YEAR),
        "director": lambda: clean_text(data.get("director"), label="Director", min_len=1, max_len=200),
        "runtime_minutes": lambda: parse_int(
            data.get("runtime_minutes"), label="Runtime", minimum=1, maximum=600, required=False
        ),
        "description": lambda: clean_text(
            data.get("description"), label="Description", min_len=10, max_len=2000
        ),
        "keywords": lambda: normalise_keywords(data.get("keywords")),
        "genres": lambda: normalise_genres(genres),
    }
    for field_name, check in checks.items():
        try:
            values[field_name] = check()
        except ValueError as exc:
            errors[field_name] = str(exc)

    if "genres" in values and not values["genres"]:
        errors["genres"] = "Choose at least one genre."

    if errors:
        raise ValidationError(errors)
    return MovieInput(**values)


def validate_rating(score, review) -> tuple[int, str]:
    errors: dict[str, str] = {}
    clean_score = clean_review = None
    try:
        clean_score = parse_int(score, label="Rating", minimum=1, maximum=5)
    except ValueError as exc:
        errors["score"] = str(exc)
    try:
        clean_review = clean_text(review, label="Review", max_len=500)
    except ValueError as exc:
        errors["review"] = str(exc)
    if errors:
        raise ValidationError(errors)
    return clean_score, clean_review


def validate_username(username) -> str:
    name = str(username or "").strip()
    if not USERNAME_RE.fullmatch(name):
        raise ValidationError(
            {"username": "Username must be 3–30 characters: letters, numbers or underscores."}
        )
    return name


def validate_password(password, confirm=None, *, field: str = "password") -> str:
    """Passwords: 8–128 characters with at least one letter and one digit.

    Passwords are never trimmed or altered, because spaces may be intentional.
    """
    pw = str(password or "")
    errors: dict[str, str] = {}
    if len(pw) < 8 or len(pw) > 128:
        errors[field] = "Password must be 8–128 characters long."
    elif not (re.search(r"[A-Za-z]", pw) and re.search(r"\d", pw)):
        errors[field] = "Password must contain at least one letter and one number."
    if confirm is not None and pw != str(confirm or ""):
        errors["confirm"] = "Passwords do not match."
    if errors:
        raise ValidationError(errors)
    return pw


def validate_registration(username, password, confirm) -> tuple[str, str]:
    errors: dict[str, str] = {}
    name = pw = None
    try:
        name = validate_username(username)
    except ValidationError as exc:
        errors.update(exc.errors)
    try:
        pw = validate_password(password, confirm)
    except ValidationError as exc:
        errors.update(exc.errors)
    if errors:
        raise ValidationError(errors)
    return name, pw


def validate_genre_selection(names: Iterable[str]) -> list[str]:
    try:
        return normalise_genres(names)
    except ValueError as exc:
        raise ValidationError({"genres": str(exc)}) from None


def parse_page(value) -> int:
    """Page numbers from the query string: anything invalid becomes page 1."""
    try:
        page = int(str(value))
    except (TypeError, ValueError):
        return 1
    return page if page >= 1 else 1


def parse_sort(value) -> str:
    return value if value in SORT_OPTIONS else "title"


def parse_genre_filter(value) -> str | None:
    """A genre from the query string, or None if missing/unknown."""
    return _GENRE_LOOKUP.get(str(value or "").strip().lower())


def clean_search(value) -> str:
    return " ".join(str(value or "").split())[:100]
