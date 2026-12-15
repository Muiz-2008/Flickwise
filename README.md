# Flickwise

**Movie recommendations that explain themselves.**

Flickwise is a web app that recommends films from your favourite genres, the movies you rate, and similarity between films. It works like a streaming catalogue, with posters, trailers and scrolling rows, and every suggestion tells you *why* it was picked: "Because you rated *Interstellar* 5★ · Matching genres: Science Fiction · Similar themes: "space", "survival"".

**Live demo:** _[add URL after deployment]_

## Features

**A streaming-style interface**
- Real **posters, backdrops and trailers** from The Movie Database (TMDB) API, with generated placeholder art when offline or without a key
- Home page with a rotating **featured banner** and horizontally scrolling rows: *Top picks for you*, *Because you liked …*, *Top rated*, genre rows and *From Nollywood*
- Dark, responsive design for desktop and mobile

**Browse and discover**
- Catalogue of 96 real films, split into pages, with **search** (title, director, keyword), **genre filter** and **sorting** (A–Z, newest, oldest, highest rated)
- **Movie detail pages** with backdrop, poster, embedded **YouTube trailer**, description, genres, average rating, reviews and **"More like this"** recommendations
- **Discover**: describe a movie in your own words ("funny heist with a clever team") and get matching films. Genre words such as *funny*, *scary* and *sci-fi* are recognised.

**Personalisation (requires an account)**
- Register and log in (passwords stored as salted hashes)
- Choose **favourite genres**
- **Rate** movies from 1 to 5 stars with an optional review; edit or delete ratings
- **Watchlist**: add, mark as watched, remove
- **"For you"** page combining your genres and highly rated movies, with an explanation on every card and a labelled "popular" fallback for brand-new users
- **Export** your ratings and watchlist as CSV; change your password; delete your account and all its data

**Administration (admin accounts only)**
- **Add, edit and delete** movies through validated forms
- **Import** movies from CSV (row-by-row validation with line-numbered error reports) and **export** the catalogue
- New movies get their poster automatically; a **Refresh poster from TMDB** button re-fetches artwork

## Technology

| Purpose | Tool |
|---|---|
| Language | Python 3.10+ (developed and tested on 3.13) |
| Web framework | Flask 3 (Jinja2 templates, blueprints) |
| Database | SQLite (Python's built-in `sqlite3`) |
| Recommendations | scikit-learn `TfidfVectorizer` + NumPy |
| API integration | `requests` → TMDB API (posters, backdrops, trailers) |
| Frontend | HTML, hand-written responsive CSS, a little vanilla JavaScript |
| Testing | pytest |

---

## Getting started

### 1. Prerequisites
Python **3.10 or newer**. Check with `python3 --version` (on Windows: `py --version`).

### 2. Install

**macOS / Linux**
```bash
cd movie-recommendation-system
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

**Windows (PowerShell)**
```powershell
cd movie-recommendation-system
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 3. Create the database and load the sample movies
```bash
flask --app app init-db       # creates instance/movies.sqlite3 (safe to run again)
flask --app app seed          # imports data/movies.csv, plus data/artwork.csv if present
flask --app app create-admin  # prompts for an admin username and password
```

### 4. Posters and trailers (TMDB API key)
1. Create a free account at [themoviedb.org](https://www.themoviedb.org), then go to **Settings → API** and request a key (choose the *Developer*, non-commercial option).
2. Copy `.env.example` to `.env` and paste either the **API Key** or the **API Read Access Token** after `TMDB_API_KEY=`. (`.env` is git-ignored, so the key never reaches GitHub.)
3. Fetch artwork for all movies:
   ```bash
   flask --app app fetch-artwork
   ```
   This also writes `data/artwork.csv`. Commit that file, so every other install (including the live server) gets the posters through `seed` without needing a key.

Without a key, everything still works and generated placeholder art is shown.

### 5. Run
```bash
python run.py
```
Open **http://127.0.0.1:5001**. (Port 5001 is used because macOS reserves 5000 for AirPlay Receiver.) Sign up for a normal account, or log in with the admin account you just created.

### 6. Run the tests
```bash
python -m pytest
```
Each test uses its own temporary database, so running the tests never changes your real data.

### Other commands
| Command | What it does |
|---|---|
| `flask --app app seed --file other.csv` | Import a different CSV file |
| `flask --app app fetch-artwork` | Fetch posters/backdrops/trailers for movies that don't have them (`--all` refreshes every movie) |
| `flask --app app set-admin USERNAME` | Make an existing user an admin (`--revoke` to undo) |
| `flask --app app init-db --reset` | **Delete all data** and recreate empty tables (asks first) |

### Configuration (environment variables)
| Variable | Default | Purpose |
|---|---|---|
| `TMDB_API_KEY` | empty | TMDB key or read-access token for posters and trailers (optional) |
| `SECRET_KEY` | a development value | Signs session cookies. **Must be set to a long random value in production.** |
| `DATABASE_PATH` | `instance/movies.sqlite3` | Where the SQLite file lives |
| `SESSION_COOKIE_SECURE` | `0` | Set to `1` when the site is served over HTTPS |

---

## Project structure

```
movie-recommendation-system/
├── app/
│   ├── __init__.py        # create_app() factory, error handlers, security headers, CLI commands
│   ├── config.py          # settings (overridable with environment variables)
│   ├── schema.sql         # tables, foreign keys, CHECK constraints, indexes
│   ├── db.py              # SQLite connection per request, schema setup
│   ├── models.py          # dataclasses: Movie, MovieInput, User, Rating, WatchlistItem, Page
│   ├── errors.py          # AppError → ValidationError, NotFoundError, DuplicateError, AuthenticationError
│   ├── validation.py      # every user input is checked here
│   ├── repositories.py    # BaseRepository → Movie/Genre/User/Rating/Watchlist repositories (all SQL)
│   ├── recommender.py     # Recommender class: TF-IDF, cosine similarity, genre overlap, explanations
│   ├── csv_io.py          # CSV import/export (file handling), artwork CSV
│   ├── tmdb.py            # TMDBClient: search, artwork, trailers (API integration)
│   ├── security.py        # login sessions, login_required/admin_required, CSRF protection
│   ├── routes/            # Flask blueprints: main, auth, movies, account
│   ├── templates/         # Jinja2 pages + reusable macros
│   └── static/            # CSS and JavaScript
├── data/movies.csv        # sample catalogue (see "Data sources")
├── data/artwork.csv       # TMDB poster/backdrop/trailer references (created by fetch-artwork)
├── .env.example           # template for local settings (copy to .env)
├── tests/                 # pytest suite (validation, repositories, recommender, CSV, routes)
├── docs/                  # deployment guide, demo script, Q&A, report outline
├── run.py                 # python run.py → development server
├── requirements.txt
└── pytest.ini
```

**Layers.** Routes handle HTTP only. They call `validation.py` to check input, call **repositories** for data and the **Recommender** for suggestions, then render a template. No SQL appears outside `repositories.py`/`db.py`, and no HTML outside `templates/`.

## How the recommendations work

Flickwise is **content-based**: it compares what movies are *about*. That suits a small catalogue with few users, where "people who liked X also liked Y" (collaborative filtering) has too little data.

1. **Description similarity (TF-IDF + cosine similarity).** Each movie's description and keywords (keywords counted twice) become a vector of word weights. TF-IDF weights a word highly when it is frequent in that movie but rare across the catalogue. English stop words and generic story words ("finds", "new") are ignored. Cosine similarity between two vectors gives 0–1.
2. **Genre overlap.** For two movies: Jaccard index = shared genres ÷ all distinct genres. For a user: the average of (share of the movie's genres the user likes) and (share of the user's genres the movie covers).
3. **Scores**
   - *More like this* = 0.7 × text similarity + 0.3 × genre overlap
   - *For you* = 0.6 × similarity to the user's **taste profile** + 0.4 × genre match. The taste profile is the weighted average of vectors of movies rated 4★ (weight 1) or 5★ (weight 2). Rated movies are excluded.
   - *Discover* = 0.7 × similarity to the typed text + 0.3 × match with genre words in the text
4. **Explanations.** Because the vectors are normalised, cosine similarity is a sum of per-word products. The words with the largest products are shown as "Similar themes", so the explanation is the genuine cause of the score. The liked movie closest to each suggestion is shown as "Because you rated …".
5. **Cold start.** With no genres and no 4–5★ ratings, the page says so and shows the top-rated movies instead.

### Scaling up
The model is rebuilt on each request. That takes about 4 ms for this catalogue and guarantees that edits show up immediately. For tens of thousands of movies you would cache the fitted vectoriser and matrix, rebuild them only when the catalogue changes, and use approximate nearest-neighbour search.

## Security measures
- Passwords hashed with Werkzeug (`scrypt` with a random salt); timing is equalised for unknown usernames
- CSRF token on every form; login starts a fresh session; open-redirect protection on `?next=`
- Parameterised SQL everywhere; sort options are whitelisted; `LIKE` wildcards are escaped
- Admin-only routes protected by `@admin_required` (HTTP 403 for others)
- `HttpOnly` + `SameSite=Lax` cookies; `X-Frame-Options`, `nosniff` and `Referrer-Policy` headers
- CSV exports neutralise spreadsheet formulas ("CSV injection")
- Upload size limited to 1 MB
- The TMDB key lives only in `.env` or the server's settings, never in the code or Git; imported artwork paths and trailer ids are validated before use

## Data sources
`data/movies.csv` lists 96 real films. **Titles, release years, directors and genres** are publicly known facts. **Runtimes** are approximate theatrical runtimes and are left blank where we were not confident. **All synopses and keyword lists are original**: they were written for Flickwise and not copied from any website or database. Ratings and reviews come only from users of the app.

**Posters, backdrops and trailer links** are provided by [TMDB](https://www.themoviedb.org) through its official API, whose terms permit non-commercial use with attribution. The required notice ("This product uses the TMDB API but is not endorsed or certified by TMDB.") is shown in the Credits section of the About page, which every page's footer links to. Only TMDB ids and image paths are stored; the images are loaded from TMDB's servers, and trailers play from YouTube.

## Roadmap
- Content-based only: no collaborative filtering (would need many more users and ratings)
- No password-reset e-mail and no login rate limiting
- SQLite suits a small to medium site; a busy multi-server deployment would use PostgreSQL
- English-only text processing

## Contributors
_[Add contributor names and GitHub profiles here.]_
