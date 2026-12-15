"""Plain data objects passed between the database layer, the recommender and
the templates. They hold data only; SQL lives in repositories.py."""

from dataclasses import dataclass, field

TMDB_IMAGE_BASE = "https://image.tmdb.org/t/p"


@dataclass
class Movie:
    id: int | None
    title: str
    year: int
    director: str
    description: str
    keywords: str = ""
    runtime_minutes: int | None = None
    genres: list[str] = field(default_factory=list)
    # Filled in by queries that join the ratings table.
    average_rating: float | None = None
    rating_count: int = 0
    # Artwork references from TMDB (None until fetched).
    tmdb_id: int | None = None
    poster_path: str | None = None
    backdrop_path: str | None = None
    trailer_key: str | None = None

    def poster_url(self, size: str = "w342") -> str | None:
        return f"{TMDB_IMAGE_BASE}/{size}{self.poster_path}" if self.poster_path else None

    def backdrop_url(self, size: str = "w1280") -> str | None:
        return f"{TMDB_IMAGE_BASE}/{size}{self.backdrop_path}" if self.backdrop_path else None

    @property
    def trailer_embed_url(self) -> str | None:
        # youtube-nocookie.com: YouTube's privacy-enhanced embed (no tracking cookies until play).
        return f"https://www.youtube-nocookie.com/embed/{self.trailer_key}" if self.trailer_key else None

    @property
    def tmdb_url(self) -> str | None:
        return f"https://www.themoviedb.org/movie/{self.tmdb_id}" if self.tmdb_id else None

    @property
    def runtime_text(self) -> str:
        if not self.runtime_minutes:
            return ""
        hours, minutes = divmod(self.runtime_minutes, 60)
        return f"{hours}h {minutes}m" if hours else f"{minutes}m"

    @property
    def display_title(self) -> str:
        return f"{self.title} ({self.year})"

    @property
    def keyword_list(self) -> list[str]:
        return [k.strip() for k in self.keywords.split(",") if k.strip()]

    @property
    def initials(self) -> str:
        """Up to two letters shown on the placeholder poster."""
        words = [w for w in self.title.replace(":", " ").split() if w[:1].isalnum()]
        return "".join(w[0] for w in words[:2]).upper() or "?"


@dataclass
class MovieInput:
    """Validated form/CSV data used to create or update a movie."""

    title: str
    year: int
    director: str
    description: str
    keywords: str
    runtime_minutes: int | None
    genres: list[str]


@dataclass
class User:
    id: int
    username: str
    is_admin: bool
    created_at: str


@dataclass
class Rating:
    user_id: int
    movie_id: int
    score: int
    review: str
    updated_at: str
    movie: Movie | None = None


@dataclass
class WatchlistItem:
    user_id: int
    movie_id: int
    watched: bool
    added_at: str
    movie: Movie | None = None


@dataclass
class Page:
    """One page of results plus the numbers needed to draw pagination links."""

    items: list
    page: int
    per_page: int
    total: int

    @property
    def pages(self) -> int:
        return max(1, -(-self.total // self.per_page))  # ceiling division

    @property
    def has_prev(self) -> bool:
        return self.page > 1

    @property
    def has_next(self) -> bool:
        return self.page < self.pages
