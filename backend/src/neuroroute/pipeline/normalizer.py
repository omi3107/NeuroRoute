"""[1] Normalizer: raw request -> one clean NormalizedRequest.

T-01.01: text only, trim + empty check. T-01.02 adds Unicode cleanup,
language detect, PII masking and the length limit behind this same interface.
SPEC-04 adds image / audio / document / code cleaners.
"""

from neuroroute.config import AppConfig
from neuroroute.pipeline.types import InferRequest, NormalizedRequest

NON_TEXT_FIELDS = ("image", "audio", "document", "code")


class InputError(Exception):
    """Bad input. Carries the HTTP status the API should answer with."""

    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.status_code = status_code


class Normalizer:
    def __init__(self, config: AppConfig):
        self._config = config

    def normalize(self, req: InferRequest) -> NormalizedRequest:
        given = [f for f in NON_TEXT_FIELDS if getattr(req, f) is not None]
        if given:
            raise InputError(f"input type(s) not supported yet: {', '.join(given)}")
        text = (req.text or "").strip()
        if not text:
            raise InputError("text is empty")
        return NormalizedRequest(app_id=req.app_id, text=text, length=len(text))
