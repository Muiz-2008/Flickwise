"""Application factory.

``create_app()`` builds a configured Flask app. The tests call it with a
temporary database path, so they never touch the real database.
"""

import logging
import sqlite3
from datetime import date
from pathlib import Path

import click
from flask import Flask, render_template, request

from . import db
from .config import Config
from .errors import NotFoundError
from .security import check_csrf, csrf_token, load_current_user
from .validation import GENRES


def create_app(overrides: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config.from_object(Config)
    if overrides:
        app.config.update(overrides)

    if app.config["SECRET_KEY"] == "dev-only-change-me" and not app.debug and not app.testing:
        app.logger.warning("SECRET_KEY is not set. Set it before deploying (see docs/DEPLOYMENT.md).")

    # Create any missing tables at startup so a fresh clone works immediately.
    conn = db.connect(app.config["DATABASE"])
    try:
        db.init_schema(conn)
    finally:
        conn.close()

    app.teardown_appcontext(db.close_db)
    app.before_request(load_current_user)
    app.before_request(check_csrf)

    @app.after_request
    def security_headers(response):
        # Cheap protections: no MIME-type guessing, no embedding this site in
        # another site's frame (clickjacking), and no full URLs leaked to other sites.
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    @app.context_processor
    def template_globals():
        return {
            "csrf_token": csrf_token, "all_genres": GENRES,
            "app_name": app.config["APP_NAME"], "app_tagline": app.config["APP_TAGLINE"],
            "current_year": date.today().year,
        }

    from .routes import account, auth, main, movies
    app.register_blueprint(main.bp)
    app.register_blueprint(auth.bp)
    app.register_blueprint(movies.bp)
    app.register_blueprint(account.bp)

    _register_error_handlers(app)
    _register_cli(app)
    return app


def _register_error_handlers(app: Flask) -> None:
    def page(code: int, title: str, message: str):
        return render_template("errors/error.html", code=code, title=title, message=message), code

    @app.errorhandler(400)
    def bad_request(err):
        return page(400, "Bad request", getattr(err, "description", "") or "The request could not be understood.")

    @app.errorhandler(403)
    def forbidden(_err):
        return page(403, "Access denied", "Only administrators can do that.")

    @app.errorhandler(404)
    @app.errorhandler(NotFoundError)
    def not_found(err):
        message = str(err) if isinstance(err, NotFoundError) else "We couldn't find that page."
        return page(404, "Not found", message)

    @app.errorhandler(405)
    def method_not_allowed(_err):
        return page(405, "Not allowed", "That action isn't available from this page.")

    @app.errorhandler(413)
    def too_large(_err):
        return page(413, "File too large", "Uploads must be smaller than 1 MB.")

    @app.errorhandler(sqlite3.Error)
    def database_error(err):
        app.logger.exception("Database error on %s: %s", request.path, err)
        return page(500, "Database problem", "Something went wrong while saving or loading data. "
                                             "Nothing was changed. Please try again.")

    @app.errorhandler(500)
    def server_error(_err):
        return page(500, "Something went wrong", "An unexpected error happened. Please try again.")


def _register_cli(app: Flask) -> None:
    from .csv_io import apply_artwork, export_artwork, import_movies
    from .errors import DuplicateError, ValidationError
    from .repositories import MovieRepository, UserRepository
    from .validation import validate_password, validate_username

    @app.cli.command("init-db")
    @click.option("--reset", is_flag=True, help="Delete ALL data and recreate empty tables.")
    def init_db_command(reset: bool):
        """Create the database tables."""
        conn = db.connect(app.config["DATABASE"])
        try:
            if reset:
                click.confirm("This deletes every movie, user, rating and watchlist entry. Continue?", abort=True)
                db.drop_all(conn)
            db.init_schema(conn)
        finally:
            conn.close()
        click.echo(f"Database ready at {app.config['DATABASE']}")

    @app.cli.command("seed")
    @click.option("--file", "path", default=None, help="CSV file to import (default: data/movies.csv).")
    def seed_command(path: str | None):
        """Import movies from a CSV file. Existing movies are skipped."""
        csv_path = Path(path or app.config["SAMPLE_DATA"])
        conn = db.connect(app.config["DATABASE"])
        try:
            with csv_path.open(encoding="utf-8", newline="") as f:
                result = import_movies(f, MovieRepository(conn))
        except FileNotFoundError:
            raise click.ClickException(f"File not found: {csv_path}") from None
        except ValidationError as exc:
            raise click.ClickException(str(exc)) from None
        finally:
            conn.close()
        click.echo(result.summary)
        for line in result.errors:
            click.echo("  " + line)
        artwork = Path(app.config["ARTWORK_DATA"])
        if artwork.exists():
            conn = db.connect(app.config["DATABASE"])
            try:
                with artwork.open(encoding="utf-8", newline="") as f:
                    count = apply_artwork(f, MovieRepository(conn))
            finally:
                conn.close()
            click.echo(f"Artwork attached to {count} movie(s) from {artwork.name}.")

    @app.cli.command("fetch-artwork")
    @click.option("--all", "refetch_all", is_flag=True, help="Refresh every movie, not only those without artwork.")
    def fetch_artwork_command(refetch_all: bool):
        """Download poster/backdrop/trailer references from TMDB."""
        from .tmdb import TMDBClient, TMDBError
        try:
            client = TMDBClient(app.config["TMDB_API_KEY"], timeout=app.config["TMDB_TIMEOUT"])
        except TMDBError as exc:
            raise click.ClickException(str(exc)) from None
        conn = db.connect(app.config["DATABASE"])
        found = not_found = 0
        try:
            repo = MovieRepository(conn)
            movies = repo.all() if refetch_all else repo.missing_artwork()
            with click.progressbar(movies, label=f"Fetching artwork for {len(movies)} movie(s)",
                                   item_show_func=lambda m: m.title if m else "") as bar:
                for movie in bar:
                    art = client.fetch_artwork(movie.title, movie.year)
                    if art is None:
                        not_found += 1
                        click.echo(f"\n  No TMDB match for {movie.display_title}")
                        continue
                    repo.set_artwork(movie.id, tmdb_id=art.tmdb_id, poster_path=art.poster_path,
                                     backdrop_path=art.backdrop_path, trailer_key=art.trailer_key)
                    found += 1
        except TMDBError as exc:
            raise click.ClickException(f"{exc} ({found} movie(s) were updated before the error.)") from None
        else:
            # Save the references so other installs (and the live server) can reuse them via `seed`.
            Path(app.config["ARTWORK_DATA"]).write_text(export_artwork(repo.all()), encoding="utf-8")
        finally:
            conn.close()
        click.echo(f"Artwork saved for {found} movie(s); {not_found} without a TMDB match.")
        click.echo(f"References written to {app.config['ARTWORK_DATA']} (commit this file).")

    @app.cli.command("create-admin")
    def create_admin_command():
        """Create an administrator account (prompts for details)."""
        username = click.prompt("Admin username")
        password = click.prompt("Password", hide_input=True, confirmation_prompt=True)
        conn = db.connect(app.config["DATABASE"])
        try:
            user = UserRepository(conn).create(validate_username(username), validate_password(password),
                                               is_admin=True)
        except (ValidationError, DuplicateError) as exc:
            raise click.ClickException(str(exc)) from None
        finally:
            conn.close()
        click.echo(f"Administrator '{user.username}' created.")

    @app.cli.command("set-admin")
    @click.argument("username")
    @click.option("--revoke", is_flag=True, help="Remove admin rights instead of granting them.")
    def set_admin_command(username: str, revoke: bool):
        """Grant (or revoke) admin rights for an existing user."""
        conn = db.connect(app.config["DATABASE"])
        try:
            repo = UserRepository(conn)
            user = repo.find_by_username(username)
            if user is None:
                raise click.ClickException(f"No user called '{username}'.")
            repo.set_admin(user.id, not revoke)
        finally:
            conn.close()
        click.echo(f"'{user.username}' is {'no longer' if revoke else 'now'} an administrator.")


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
