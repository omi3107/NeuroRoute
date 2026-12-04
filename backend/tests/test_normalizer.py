"""Per-stage tests for the text normalizer: cleanup, PII masking, limits, lang."""

import pytest

from neuroroute.pipeline.normalizer import InputError, Normalizer, clean_text, mask_pii
from neuroroute.pipeline.types import InferRequest


def _norm(config, text):
    return Normalizer(config).normalize(InferRequest(app_id="support_bot", text=text))


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("  hello  ", "hello"),
        ("a​b﻿", "ab"),  # zero-width space, BOM dropped
        ("ｈｅｌｌｏ　１２３", "hello 123"),  # full-width -> normal (NFKC)
        ("a   b\t\tc", "a b c"),
        ("line1\r\n\r\n\r\n\r\nline2", "line1\n\nline2"),
        ("bell\x07char", "bellchar"),
        ("क्‍ष", "क्‍ष"),  # ZWJ kept for Indic scripts
    ],
)
def test_clean_text(raw, clean):
    assert clean_text(raw) == clean


@pytest.mark.parametrize(
    ("raw", "masked"),
    [
        ("mail me at ravi.k+test@example.co.in", "mail me at [EMAIL]"),
        ("call 9876543210 now", "call [PHONE] now"),
        ("call +91 98765 43210", "call [PHONE]"),
        ("call +91-9876543210.", "call [PHONE]."),
        ("call 09876543210", "call [PHONE]"),
        ("US: +1 415 555 0100", "US: [PHONE]"),
        ("aadhaar 2345 6789 0123", "aadhaar [AADHAAR]"),
        ("aadhaar 2345-6789-0123", "aadhaar [AADHAAR]"),
        ("aadhaar 234567890123", "aadhaar [AADHAAR]"),
        # Card numbers (Luhn-valid): whole number masked, not "[AADHAAR] 1111"
        ("card 4111 1111 1111 1111 ok", "card [CARD] ok"),
        ("card 4111-1111-1111-1111", "card [CARD]"),
        ("card 5500005555555559", "card [CARD]"),
        ("amex 378282246310005", "amex [CARD]"),
    ],
)
def test_pii_is_masked(raw, masked):
    assert mask_pii(raw) == (masked, True)


@pytest.mark.parametrize(
    "text",
    [
        "what is 2+2?",
        "the year 2026 had 365 days",
        "order #12345 is late",
        "1234 5678 9012",  # Aadhaar never starts with 0 or 1
        "12345678",
        "compute 3.14159265358979",
        "tracking id 4111111111111112",  # 16 digits but fails the card checksum
        "2^70 = 1180591620717411303424",  # longer than any card
    ],
)
def test_ordinary_numbers_are_not_masked(text):
    assert mask_pii(text) == (text, False)


def test_normalize_sets_flags_and_masks(config):
    n = _norm(config, "  My number is 9876543210, please call me back about my order.  ")
    assert n.text == "My number is [PHONE], please call me back about my order."
    assert n.has_pii is True
    assert n.length == len("My number is 9876543210, please call me back about my order.")
    assert n.lang == "en"


@pytest.mark.parametrize(
    ("text", "lang"),
    [
        ("What is the capital of France?", "en"),
        ("मुझे बुखार है, क्या दवा लूं?", "hi"),
        ("Bonjour, comment ça va aujourd'hui ?", "fr"),
        ("2+2?", "und"),  # too little to tell
    ],
)
def test_lang_flag(config, text, lang):
    assert _norm(config, text).lang == lang


def test_no_pii_flag_false(config):
    assert _norm(config, "Explain photosynthesis").has_pii is False


def test_text_at_limit_ok_over_limit_413(config):
    limit = config.limits.text_chars
    assert _norm(config, "a" * limit).length == limit
    with pytest.raises(InputError) as e:
        _norm(config, "a" * (limit + 1))
    assert e.value.status_code == 413
    assert "too long" in str(e.value)


def test_huge_raw_text_refused_before_cleanup(config, monkeypatch):
    limit = config.limits.text_chars

    def boom(_):
        raise AssertionError("cleanup must not run on a huge body")

    monkeypatch.setattr("neuroroute.pipeline.normalizer.clean_text", boom)
    with pytest.raises(InputError) as e:
        _norm(config, "a" * (limit * 2 + 1))
    assert e.value.status_code == 413


def test_limit_counts_cleaned_text(config):
    limit = config.limits.text_chars
    assert _norm(config, "  " + "a" * limit + "  ​").length == limit


@pytest.mark.parametrize("text", ["", "   ", "​​", "\x00\x07"])
def test_empty_after_cleanup_rejected(config, text):
    with pytest.raises(InputError, match="empty"):
        _norm(config, text)


@pytest.mark.parametrize(
    ("text", "lang"),
    [
        # Numbers, dates, prices and URLs must not hide the language.
        ("My order 4512-889-001 of Rs 23,999 on 03/12/2026 is late, see https://x.co/a/123", "en"),
        ("I am Ravi, email ravi@example.com, phone +91 98765 43210. Is my refund done?", "en"),
        ("मेरा ऑर्डर 4512889 कब आएगा? कॉल +91 98765 43210", "hi"),
    ],
)
def test_lang_ignores_numbers_urls_and_pii(config, text, lang):
    assert _norm(config, text).lang == lang


def test_lang_view_keeps_indic_marks():
    from neuroroute.pipeline.normalizer import lang_view

    assert lang_view("मेरा ऑर्डर 42, [PHONE]!") == "मेरा ऑर्डर"
