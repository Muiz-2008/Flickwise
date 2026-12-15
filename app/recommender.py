"""Content-based movie recommender.

Two signals are combined, and both can be explained to the user:

1. Text similarity: TF-IDF + cosine similarity.
   Each movie's description and keywords become a vector with one number
   per word. TF-IDF ("term frequency x inverse document frequency") gives a
   high weight to words that are frequent in this movie but rare across the
   catalogue (e.g. "heist", "submarine") and almost none to words that appear
   everywhere. Cosine similarity measures how closely two vectors point in the
   same direction: 1.0 = same word profile, 0.0 = no meaningful word shared.

2. Genre overlap: Jaccard similarity.
   shared genres / all distinct genres of the two movies.

Because the vectors are L2-normalised, cosine similarity is the sum of
(weight in A x weight in B) over every word. The words with the biggest
products are the ones that contributed most to the score, and those are what
we show as "similar themes". The explanation is the real reason for the
match, not a guess made afterwards.
"""

from dataclasses import dataclass, field

import numpy as np
from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, TfidfVectorizer

from .models import Movie

# Common story-telling words that say nothing about what a film is about.
# Without these, two plots could "match" just because both say "finds" or "new".
EXTRA_STOP_WORDS = {
    "begin", "begins", "called", "decides", "discover", "discovers", "find", "finds",
    "help", "helps", "know", "knows", "lead", "leads", "left", "life", "lives", "make",
    "makes", "man", "men", "new", "old", "set", "sets", "story", "takes", "tries",
    "turn", "turns", "way", "woman", "women", "years", "young",
}
STOP_WORDS = sorted(ENGLISH_STOP_WORDS | EXTRA_STOP_WORDS)

# Words that mean a genre when users type a free-text request.
GENRE_ALIASES = {
    "action": "Action", "adventure": "Adventure", "animation": "Animation", "animated": "Animation",
    "cartoon": "Animation", "biography": "Biography", "biopic": "Biography", "comedy": "Comedy",
    "funny": "Comedy", "crime": "Crime", "drama": "Drama", "family": "Family", "kids": "Family",
    "fantasy": "Fantasy", "history": "History", "historical": "History", "horror": "Horror",
    "scary": "Horror", "music": "Music", "musical": "Music", "mystery": "Mystery",
    "romance": "Romance", "romantic": "Romance", "sci-fi": "Science Fiction", "scifi": "Science Fiction",
    "science fiction": "Science Fiction", "sport": "Sport", "sports": "Sport",
    "thriller": "Thriller", "war": "War",
}


@dataclass
class Recommendation:
    movie: Movie
    score: float                      # 0–1, higher means a closer match
    shared_genres: list[str] = field(default_factory=list)
    shared_terms: list[str] = field(default_factory=list)
    because_of: Movie | None = None   # the liked movie this one most resembles
    because_score: int | None = None  # the user's rating of because_of

    @property
    def percent(self) -> int:
        return round(self.score * 100)

    @property
    def reasons(self) -> list[str]:
        """Human-readable explanation lines shown under each recommendation."""
        lines = []
        if self.because_of is not None:
            lines.append(f"Because you rated {self.because_of.display_title} {self.because_score}★")
        if self.shared_genres:
            lines.append("Matching genres: " + ", ".join(self.shared_genres))
        if self.shared_terms:
            lines.append("Similar themes: " + ", ".join(f"“{t}”" for t in self.shared_terms))
        return lines


class Recommender:
    """Builds the TF-IDF model for a list of movies and answers queries on it.

    It is cheap to build for a catalogue of this size (a few milliseconds for
    a hundred movies), so the app builds a fresh one for each request instead
    of caching. That way it can never serve results from out-of-date data
    after an admin edits a movie. See the README section "Scaling up" for
    what to change with a much larger catalogue.
    """

    TEXT_WEIGHT = 0.7    # "more like this": description similarity matters most...
    GENRE_WEIGHT = 0.3   # ...but sharing genres still counts.
    LIKED_THRESHOLD = 4  # ratings of 4 or 5 stars count as "liked"
    MAX_TERMS = 4        # how many "similar themes" words to show

    def __init__(self, movies: list[Movie]):
        self._movies = list(movies)
        self._index = {m.id: i for i, m in enumerate(self._movies)}
        self._genres = [set(m.genres) for m in self._movies]
        self._vectorizer: TfidfVectorizer | None = None
        self._matrix = None
        self._terms = np.array([])
        if self._movies:
            self._fit()

    @staticmethod
    def _document(movie: Movie) -> str:
        # Keywords are hand-picked summaries of what a movie is about, so they
        # are included twice to weigh them above ordinary description words.
        # The title is left out on purpose: shared title words ("story",
        # "man") would create matches that have nothing to do with content.
        return f"{movie.description} {movie.keywords} {movie.keywords}"

    def _fit(self) -> None:
        self._vectorizer = TfidfVectorizer(
            stop_words=STOP_WORDS,      # ignore "the", "and", "with", "finds", ...
            sublinear_tf=True,          # 1 + log(count): repeating a word has diminishing effect
            token_pattern=r"(?u)\b[a-zA-Z][a-zA-Z]+\b",  # words only; skip numbers and single letters
        )
        try:
            self._matrix = self._vectorizer.fit_transform(self._document(m) for m in self._movies)
            self._terms = self._vectorizer.get_feature_names_out()
        except ValueError:
            # Only stop words in every document: fall back to genre-only matching.
            self._vectorizer, self._matrix = None, None

    # ----- helpers -----------------------------------------------------
    def _text_scores(self, vector) -> np.ndarray:
        """Cosine similarity of one (normalised) vector with every movie."""
        if self._matrix is None or vector is None:
            return np.zeros(len(self._movies))
        return np.asarray((self._matrix @ vector.T).todense()).ravel()

    def _top_terms(self, vec_a, vec_b) -> list[str]:
        """Words contributing most to the cosine similarity of two vectors."""
        if self._matrix is None or vec_a is None or vec_b is None:
            return []
        contrib = vec_a.multiply(vec_b).tocoo()
        order = np.argsort(-contrib.data)[: self.MAX_TERMS]
        return [str(self._terms[contrib.col[i]]) for i in order if contrib.data[i] > 0]

    @staticmethod
    def _jaccard(a: set, b: set) -> float:
        return len(a & b) / len(a | b) if a and b else 0.0

    def _row(self, i: int):
        return self._matrix[i] if self._matrix is not None else None

    @staticmethod
    def _rank(recs: list[Recommendation], limit: int) -> list[Recommendation]:
        # Ties are broken by average rating, then title, so output is stable.
        recs.sort(key=lambda r: (-round(r.score, 6), -(r.movie.average_rating or 0), r.movie.title))
        return recs[:limit]

    # ----- public API ---------------------------------------------------
    def similar_to(self, movie_id: int, limit: int = 8) -> list[Recommendation]:
        """'More like this': movies most similar to one movie."""
        i = self._index.get(movie_id)
        if i is None:
            return []
        text = self._text_scores(self._row(i))
        target_genres = self._genres[i]
        recs = []
        for j, movie in enumerate(self._movies):
            if j == i:
                continue
            genre = self._jaccard(target_genres, self._genres[j])
            score = self.TEXT_WEIGHT * text[j] + self.GENRE_WEIGHT * genre
            if score <= 0:
                continue
            recs.append(Recommendation(
                movie=movie, score=float(score),
                shared_genres=sorted(target_genres & self._genres[j]),
                shared_terms=self._top_terms(self._row(i), self._row(j)),
            ))
        return self._rank(recs, limit)

    def for_user(
        self, preferred_genres: list[str], ratings: dict[int, int],
        exclude: set[int] | None = None, limit: int = 8,
    ) -> list[Recommendation]:
        """Personal recommendations from genre preferences and ratings.

        * Text: a "taste profile" vector is the weighted average of the
          vectors of movies the user liked (5★ counts twice as much as 4★).
        * Genres: the average of (a) the share of the movie's genres that the
          user likes and (b) the share of the user's genres the movie covers,
          so a film matching two favourite genres beats one matching one.
        Movies already rated (and any in ``exclude``) are never suggested.
        Returns [] when the user has no preferences and no liked movies; the
        caller then shows a clearly labelled "popular" fallback instead.
        """
        prefs = set(preferred_genres)
        liked = {mid: s for mid, s in ratings.items() if s >= self.LIKED_THRESHOLD and mid in self._index}
        if not prefs and not liked:
            return []

        profile = None
        if liked and self._matrix is not None:
            weighted = None
            for mid, s in liked.items():
                part = self._matrix[self._index[mid]] * (s - 3)
                weighted = part if weighted is None else weighted + part
            norm = np.sqrt(weighted.multiply(weighted).sum())
            if norm > 0:
                profile = weighted / norm

        if profile is not None and prefs:
            w_text, w_genre = 0.6, 0.4
        elif profile is not None:
            w_text, w_genre = 1.0, 0.0
        else:
            w_text, w_genre = 0.0, 1.0

        text = self._text_scores(profile)
        skip = set(ratings) | (exclude or set())
        liked_rows = [(self._movies[self._index[mid]], s, self._index[mid]) for mid, s in liked.items()]
        recs = []
        for j, movie in enumerate(self._movies):
            if movie.id in skip:
                continue
            genres = self._genres[j]
            common = len(genres & prefs)
            genre_match = (common / len(genres) + common / len(prefs)) / 2 if genres and prefs else 0.0
            score = w_text * text[j] + w_genre * genre_match
            if score <= 0:
                continue
            rec = Recommendation(
                movie=movie, score=float(score),
                shared_genres=sorted(genres & prefs),
                shared_terms=self._top_terms(profile, self._row(j)) if profile is not None else [],
            )
            # Name the single liked movie this candidate is closest to.
            if liked_rows and self._matrix is not None:
                best = max(liked_rows, key=lambda t: self._row(t[2]).multiply(self._row(j)).sum())
                if self._row(best[2]).multiply(self._row(j)).sum() > 0:
                    rec.because_of, rec.because_score = best[0], best[1]
            recs.append(rec)
        return self._rank(recs, limit)

    def search_by_description(self, text: str, limit: int = 8) -> list[Recommendation]:
        """'Describe what you feel like watching': free text → matching movies.

        Genre words in the request (e.g. "funny", "sci-fi") are recognised and
        add a genre bonus; the remaining words are compared with TF-IDF.
        """
        lowered = text.lower()
        wanted = {genre for alias, genre in GENRE_ALIASES.items() if f" {alias} " in f" {lowered} "}
        query_vec = None
        if self._vectorizer is not None:
            query_vec = self._vectorizer.transform([text])
            if query_vec.nnz == 0:
                query_vec = None  # no word from the request appears in the catalogue
        if query_vec is None and not wanted:
            return []

        if query_vec is not None and wanted:
            w_text, w_genre = 0.7, 0.3
        elif query_vec is not None:
            w_text, w_genre = 1.0, 0.0
        else:
            w_text, w_genre = 0.0, 1.0

        scores = self._text_scores(query_vec)
        recs = []
        for j, movie in enumerate(self._movies):
            genre_match = len(self._genres[j] & wanted) / len(wanted) if wanted else 0.0
            score = w_text * scores[j] + w_genre * genre_match
            if score <= 0:
                continue
            recs.append(Recommendation(
                movie=movie, score=float(score),
                shared_genres=sorted(self._genres[j] & wanted),
                shared_terms=self._top_terms(query_vec, self._row(j)) if query_vec is not None else [],
            ))
        return self._rank(recs, limit)
