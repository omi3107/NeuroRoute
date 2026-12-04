"""[1] Normalizer: raw request -> one clean NormalizedRequest.

Text (T-01.02): trim, Unicode cleanup, length limit, language detect, PII
masking. Models, logs and saved traces only ever see the masked text.
SPEC-04 adds image / audio / document / code cleaners behind this interface.
"""

import re
import unicodedata
from functools import cache

from py3langid.langid import MODEL_FILE, LanguageIdentifier

from neuroroute.config import AppConfig
from neuroroute.pipeline.types import InferRequest, NormalizedRequest

NON_TEXT_FIELDS = ("image", "audio", "document", "code")

# Below this detector confidence the language is reported as "und" (undetermined):
# very short or mixed text (e.g. "hi", "2+2?", Hinglish) can't be told reliably.
LANG_MIN_CONFIDENCE = 0.5

# --- PII patterns. Order matters: Aadhaar (12 digits) before phone (10 digits). ---
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# Aadhaar-like: 12 digits, first is 2-9, optional space/hyphen every 4.
_AADHAAR = re.compile(r"(?<![\w+])[2-9]\d{3}([ -]?)\d{4}\1\d{4}(?!\w)")
_PHONE = re.compile(
    r"(?<![\w+])(?:"
    r"(?:\+91[ -]?|0)?[6-9]\d{4}[ -]?\d{5}"  # Indian mobile: 98765 43210, +91-9876543210
    r"|\+\d{1,3}[ -]?\d(?:[ -]?\d){6,13}"  # international: +1 415 555 0100
    r")(?!\w)"
)
PII_PATTERNS = (("[EMAIL]", _EMAIL), ("[AADHAAR]", _AADHAAR), ("[PHONE]", _PHONE))
_PLACEHOLDERS = re.compile("|".join(re.escape(p) for p, _ in PII_PATTERNS))

# Zero-width and other invisible format characters (category Cf) are dropped,
# as are control characters other than newline and tab. ZWNJ/ZWJ stay: Indic
# scripts (Hindi...) and emoji need them.
_KEEP_CONTROLS = {"\n", "\t", "‌", "‍"}
_SPACES = re.compile(r"[ \t]+")
_BLANK_LINES = re.compile(r"\n{3,}")


class InputError(Exception):
    """Bad input. Carries the HTTP status the API should answer with."""

    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.status_code = status_code


def clean_text(text: str) -> str:
    """NFKC (full-width -> normal chars), drop invisible chars, tidy whitespace, trim."""
    text = unicodedata.normalize("NFKC", text).replace("\r\n", "\n").replace("\r", "\n")
    text = "".join(
        ch for ch in text if ch in _KEEP_CONTROLS or unicodedata.category(ch) not in ("Cc", "Cf")
    )
    text = "\n".join(_SPACES.sub(" ", line).strip() for line in text.split("\n"))
    return _BLANK_LINES.sub("\n\n", text).strip()


def mask_pii(text: str) -> tuple[str, bool]:
    """Replace emails, Aadhaar-like numbers and phone numbers with placeholders."""
    found = False
    for placeholder, pattern in PII_PATTERNS:
        text, n = pattern.subn(placeholder, text)
        found = found or n > 0
    return text, found


@cache
def _lang_identifier() -> LanguageIdentifier:
    return LanguageIdentifier.from_model_file(MODEL_FILE, norm_probs=True)  # ~0.3 s, once


_URL = re.compile(r"https?://\S+|www\.\S+")


def lang_view(masked: str) -> str:
    """Only the words, for language detect. Digits, URLs, punctuation and symbols
    (order ids, prices, dates, maths) confuse the detector, and PII placeholders
    are English. Letters and marks (L*, M*: e.g. Hindi vowel signs) are kept."""
    text = _URL.sub(" ", _PLACEHOLDERS.sub(" ", masked))
    kept = "".join(ch if unicodedata.category(ch)[0] in "LM" else " " for ch in text)
    return " ".join(kept.split())


def detect_lang(text: str) -> str:
    """ISO 639-1 code (e.g. 'en', 'hi'), or 'und' when unsure."""
    lang, prob = _lang_identifier().classify(text)
    return lang if prob >= LANG_MIN_CONFIDENCE else "und"


class Normalizer:
    def __init__(self, config: AppConfig):
        self._max_chars = config.limits.text_chars

    def normalize(self, req: InferRequest) -> NormalizedRequest:
        given = [f for f in NON_TEXT_FIELDS if getattr(req, f) is not None]
        if given:
            raise InputError(f"input type(s) not supported yet: {', '.join(given)}")
        text = clean_text(req.text or "")
        if not text:
            raise InputError("text is empty")
        if len(text) > self._max_chars:
            raise InputError(
                f"text too long: {len(text)} characters (max {self._max_chars})",
                status_code=413,
            )
        masked, has_pii = mask_pii(text)
        lang = detect_lang(lang_view(masked))
        return NormalizedRequest(
            app_id=req.app_id, text=masked, length=len(text), lang=lang, has_pii=has_pii
        )
