"""Configuration edge cases."""

import importlib


def test_empty_environment_values_fall_back_to_defaults(monkeypatch):
    # Copying .env.example leaves lines like "SECRET_KEY=" which set empty values.
    monkeypatch.setenv("SECRET_KEY", "")
    monkeypatch.setenv("DATABASE_PATH", "")
    monkeypatch.setenv("TMDB_API_KEY", "  ")
    import app.config as config
    reloaded = importlib.reload(config)
    try:
        assert reloaded.Config.SECRET_KEY == "dev-only-change-me"
        assert reloaded.Config.DATABASE.endswith("movies.sqlite3")
        assert reloaded.Config.TMDB_API_KEY == ""
    finally:
        monkeypatch.undo()
        importlib.reload(config)
