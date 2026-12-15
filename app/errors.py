"""Application-specific exceptions.

Routes catch these and turn them into friendly messages, so users never see a
raw traceback. All of them inherit from AppError, so a caller can catch every
expected problem with one ``except AppError``.
"""


class AppError(Exception):
    """Base class for errors that are expected and safe to show to users."""


class ValidationError(AppError):
    """Input failed validation.

    ``errors`` maps a form field name to a message, so templates can show
    each message next to the field it belongs to.
    """

    def __init__(self, errors: dict[str, str]):
        self.errors = errors
        super().__init__("; ".join(f"{field}: {msg}" for field, msg in errors.items()))


class NotFoundError(AppError):
    """A requested record does not exist."""


class DuplicateError(AppError):
    """A record would break a uniqueness rule (e.g. same title and year)."""


class AuthenticationError(AppError):
    """Username or password is wrong."""
