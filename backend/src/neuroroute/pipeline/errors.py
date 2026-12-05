"""Errors shared by the normalizer and its per-type cleaners."""


class InputError(Exception):
    """Bad input. Carries the HTTP status the API should answer with."""

    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.status_code = status_code
