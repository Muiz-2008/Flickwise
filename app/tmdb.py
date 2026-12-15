"""Client for The Movie Database (TMDB) API: posters, backdrops and trailers.

TMDB allows non-commercial apps to use its API and display its images,
as long as the app credits TMDB (see the Credits section of the About page). We store
only TMDB's ids and image *paths* in our database; the browser loads the
images from TMDB's image server. Descriptions stay our own.

API docs: https://developer.themoviedb.org/docs
"""

import re
import time
from dataclasses import dataclass

import requests

API_BASE = "https://api.themoviedb.org/3"


class TMDBError(Exception):
    """TMDB could not be reached or refused the request."""


@dataclass
class Artwork:
    tmdb_id: int
    poster_path: str | None
    backdrop_path: str | None
    trailer_key: str | None


def _normalise(title: str) -> str:
    """Lower-case and strip punctuation so 'Se7en' and 'SE7EN!' compare equal."""
    return re.sub(r"[^a-z0-9]+", "", title.lower())


def _year_of(result: dict) -> int | None:
    date = result.get("release_date") or ""
    return int(date[:4]) if date[:4].isdigit() else None


class TMDBClient:
    def __init__(self, api_key: str, *, timeout: float = 8, session: requests.Session | None = None):
        if not api_key:
            raise TMDBError("No TMDB API key configured. Set TMDB_API_KEY (see .env.example).")
        self._session = session or requests.Session()
        self._timeout = timeout
        self._params: dict[str, str] = {}
        self._headers = {"Accept": "application/json"}
        # TMDB gives two kinds of credential: a short v3 "API Key" (sent as a
        # query parameter) and a long "Read Access Token" (sent as a header,
        # always starting with "eyJ"). Accept either.
        if api_key.startswith("eyJ"):
            self._headers["Authorization"] = f"Bearer {api_key}"
        else:
            self._params["api_key"] = api_key

    def _get(self, path: str, params: dict | None = None) -> dict:
        for attempt in range(3):
            try:
                response = self._session.get(
                    API_BASE + path, params={**self._params, **(params or {})},
                    headers=self._headers, timeout=self._timeout,
                )
            except requests.RequestException as exc:
                raise TMDBError(f"Could not reach TMDB: {exc.__class__.__name__}") from exc
            if response.status_code == 429 and attempt < 2:  # rate-limited: wait and retry
                time.sleep(float(response.headers.get("Retry-After", 1)))
                continue
            if response.status_code == 401:
                raise TMDBError("TMDB rejected the API key. Check TMDB_API_KEY.")
            if response.status_code == 404:
                return {}
            if response.status_code != 200:
                raise TMDBError(f"TMDB returned HTTP {response.status_code}.")
            try:
                return response.json()
            except ValueError as exc:
                raise TMDBError("TMDB returned an invalid response.") from exc
        raise TMDBError("TMDB is rate-limiting requests; try again in a minute.")

    def search(self, title: str, year: int) -> dict | None:
        """Find the TMDB entry for a title and year, or None if there's no good match."""
        results = self._get("/search/movie", {"query": title, "primary_release_year": year,
                                              "include_adult": "false"}).get("results", [])
        if not results:
            # Release years sometimes differ by one (festival vs. general release).
            results = [r for r in self._get("/search/movie", {"query": title, "include_adult": "false"})
                       .get("results", []) if _year_of(r) and abs(_year_of(r) - year) <= 1]
        if not results:
            return None
        wanted = _normalise(title)
        exact = [r for r in results if _normalise(r.get("title", "")) == wanted
                 or _normalise(r.get("original_title", "")) == wanted]
        return (exact or results)[0]

    def trailer_key(self, tmdb_id: int) -> str | None:
        """YouTube id of the best trailer: official trailer > trailer > teaser."""
        videos = [v for v in self._get(f"/movie/{tmdb_id}/videos").get("results", [])
                  if v.get("site") == "YouTube" and v.get("key")]

        def rank(v: dict) -> tuple:
            return (v.get("type") != "Trailer", v.get("type") != "Teaser", not v.get("official", False))

        videos.sort(key=rank)
        return videos[0]["key"] if videos and videos[0].get("type") in ("Trailer", "Teaser") else None

    def fetch_artwork(self, title: str, year: int) -> Artwork | None:
        match = self.search(title, year)
        if match is None:
            return None
        return Artwork(
            tmdb_id=int(match["id"]),
            poster_path=match.get("poster_path"),
            backdrop_path=match.get("backdrop_path"),
            trailer_key=self.trailer_key(int(match["id"])),
        )
