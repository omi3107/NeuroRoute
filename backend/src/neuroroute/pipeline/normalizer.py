"""[1] Normalizer: raw request -> one clean NormalizedRequest.

A dispatcher (T-04.01): one cleaner per input type, all merged into one
NormalizedRequest. Mixed inputs are fine; at least one content input is required.
- text (T-01.02): trim, Unicode cleanup, length limit, language detect, PII
  masking. Models, logs and saved traces only ever see the masked text.
- image (T-04.01): see image_input.py.
Audio / document / code arrive in T-04.02-04.05.
"""

import re
import unicodedata
from functools import cache

from py3langid.langid import MODEL_FILE, LanguageIdentifier

from neuroroute.config import AppConfig
from neuroroute.pipeline.audio_input import HeardAudio
from neuroroute.pipeline.document_input import clean_document
from neuroroute.pipeline.errors import InputError
from neuroroute.pipeline.image_input import clean_image
from neuroroute.pipeline.types import AudioMeta, InferRequest, NormalizedRequest

NOT_YET = ("code",)  # cleaner arrives in T-04.05

# Questions used when no text is sent, so every later stage has text to work on.
IMAGE_ONLY_QUESTION = "What is in this image? Describe anything important."
DOC_ONLY_QUESTION = "Summarize this document: its main points, in short."

# Below this detector confidence the language is reported as "und" (undetermined):
# very short or mixed text (e.g. "hi", "2+2?", Hinglish) can't be told reliably.
LANG_MIN_CONFIDENCE = 0.5

# Raw text far over the limit is refused before cleanup, so a huge body can't
# make us run Unicode cleanup / regexes on megabytes. Slack allows whitespace
# and invisible characters that cleanup would remove.
RAW_LIMIT_FACTOR = 2

# --- PII patterns. Order matters: card (13-19 digits) before Aadhaar (12) before phone (10).
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# Payment card: 13-19 digits, optional space/hyphen between; masked only if Luhn-valid.
# Not the digits of a decimal ("3.14159265358979").
_CARD = re.compile(r"(?<![\w+.])\d(?:[ -]?\d){12,18}(?![\w]|\.\d)")
# Aadhaar-like: 12 digits, first is 2-9, optional space/hyphen every 4. Not part of a
# longer digit run ("4111 1111 1111 1111" is not an Aadhaar plus a leftover "1111").
_AADHAAR = re.compile(r"(?<![\w+])[2-9]\d{3}([ -]?)\d{4}\1\d{4}(?![\w]|[ -]\d)")
_PHONE = re.compile(
    r"(?<![\w+])(?:"
    r"(?:\+91[ -]?|0)?[6-9]\d{4}[ -]?\d{5}"  # Indian mobile: 98765 43210, +91-9876543210
    r"|\+\d{1,3}[ -]?\d(?:[ -]?\d){6,13}"  # international: +1 415 555 0100
    r")(?!\w)"
)
PII_PATTERNS = (
    ("[EMAIL]", _EMAIL),
    ("[CARD]", _CARD),
    ("[AADHAAR]", _AADHAAR),
    ("[PHONE]", _PHONE),
)
_PLACEHOLDERS = re.compile("|".join(re.escape(p) for p, _ in PII_PATTERNS))

# Zero-width and other invisible format characters (category Cf) are dropped,
# as are control characters other than newline and tab. ZWNJ/ZWJ stay: Indic
# scripts (Hindi...) and emoji need them.
_KEEP_CONTROLS = {"\n", "\t", "‌", "‍"}
_SPACES = re.compile(r"[ \t]+")
_BLANK_LINES = re.compile(r"\n{3,}")


def clean_text(text: str) -> str:
    """NFKC (full-width -> normal chars), drop invisible chars, tidy whitespace, trim."""
    text = unicodedata.normalize("NFKC", text).replace("\r\n", "\n").replace("\r", "\n")
    text = "".join(
        ch for ch in text if ch in _KEEP_CONTROLS or unicodedata.category(ch) not in ("Cc", "Cf")
    )
    text = "\n".join(_SPACES.sub(" ", line).strip() for line in text.split("\n"))
    return _BLANK_LINES.sub("\n\n", text).strip()


def luhn_ok(digits: str) -> bool:
    """Card-number checksum (Luhn). Filters out long ids that only look like cards."""
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch) * (2 if i % 2 else 1)
        total += d - 9 if d > 9 else d
    return total % 10 == 0


def mask_pii(text: str) -> tuple[str, bool]:
    """Replace emails, card numbers, Aadhaar-like numbers and phone numbers with placeholders."""
    found = False

    for placeholder, pattern in PII_PATTERNS:

        def repl(m: re.Match[str], placeholder: str = placeholder) -> str:
            nonlocal found
            if placeholder == "[CARD]" and not luhn_ok(re.sub(r"\D", "", m.group(0))):
                return m.group(0)
            found = True
            return placeholder

        text = pattern.sub(repl, text)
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
        self._limits = config.limits
        self._max_chars = config.limits.text_chars

    def normalize(self, req: InferRequest, heard: HeardAudio | None = None) -> NormalizedRequest:
        """`heard`: the cleaned + transcribed audio, when `req.audio` was given (the
        pipeline transcribes first: that is an async provider call)."""
        given = [f for f in NOT_YET if getattr(req, f) is not None]
        if given:
            raise InputError(f"input type(s) not supported yet: {', '.join(given)}")
        if req.audio is not None and heard is None:
            raise InputError("audio must be transcribed before normalizing")
        if req.image is None and req.document is None and heard is None:
            return self._text(req.app_id, req.text or "")
        # each content input goes to its own cleaner; results merge into one request
        update: dict = {}
        types: list[str] = []
        typed = req.text if req.text is not None and req.text.strip() else None
        if heard is not None:
            said = heard.transcript.text.strip()
            if not said:
                raise InputError("no speech heard in the audio")
            # the transcript is the (rest of the) question; typed text comes first
            out = self._text(req.app_id, f"{typed}\n\n{said}" if typed else said)
            types += ["text", "audio"] if typed else ["audio"]
            masked_said, _ = mask_pii(clean_text(said))
            update |= {
                "has_audio": True,
                "audio": AudioMeta(
                    source_format=heard.clip.source_format,
                    duration_s=heard.clip.duration_s,
                    transcript=masked_said,
                    audio_lang=heard.transcript.language,
                ),
            }
        elif typed is not None:
            out = self._text(req.app_id, typed)
            types.append("text")
        else:
            question = DOC_ONLY_QUESTION if req.document is not None else IMAGE_ONLY_QUESTION
            out = NormalizedRequest(app_id=req.app_id, text=question, length=0, lang="und")
        if req.image is not None:
            image = clean_image(req.image, max_mb=self._limits.image_mb)
            types.append("image")
            update |= {"has_image": True, "image": image.meta, "image_data": image.data}
        if req.document is not None:
            doc = clean_document(req.document, limits=self._limits)
            types.append("document")
            update |= {"has_doc": True, "document": doc.meta, "doc_content": doc}
        return out.model_copy(update={"input_types": types, **update})

    def _text(self, app_id: str, raw: str) -> NormalizedRequest:
        if len(raw) > self._max_chars * RAW_LIMIT_FACTOR:
            raise InputError(
                f"text too long: {len(raw)} characters (max {self._max_chars})",
                status_code=413,
            )
        text = clean_text(raw)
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
            app_id=app_id, text=masked, length=len(text), lang=lang, has_pii=has_pii
        )
