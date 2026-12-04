# SPEC-04 — Multimodal inputs (image, audio, document, code)

> Label: `ready-for-agent` · Written 4 Dec 2026 · Source: APPROACH-02 §3 [1], [3] (D4, D15)
> Depends on: SPEC-01. Document Q&A depends on SPEC-03 (`doc_read` reuses the RAG pipeline).

## Problem Statement

SpectoV's apps are not text-only: the AR assistant sees photos, the kids' tutor may hear speech, the support bot gets PDFs and code snippets. Raw files are messy (huge images, GPS data in photos, scanned PDFs, odd audio formats). If each later stage handles raw formats, estimates are unfair, tokens are wasted and private data leaks.

## Solution

One cleaner per input type, all producing the same `NormalizedRequest` (text + extracted content + flags), so the estimator, planner and executor never see raw formats. New nodes `vision` and `doc_read`, and `generate(skill=code)`, let the planner route each type. Order of build (REVIEW §5): image → document → audio → code.

## User Stories

1. As an AR-assistant user, I want to send a photo with a question, so that the system understands what I'm looking at.
2. As a user, I want my photo's location data removed before it is sent anywhere, so that my privacy is protected.
3. As a tutor user, I want to send a voice question, so that kids who can't type can still ask.
4. As a user, I want to see the transcript of my audio, so that I know what the system heard.
5. As a support-bot user, I want to upload a PDF/DOCX/TXT/MD and ask about it, so that I get answers from my document.
6. As a user, I want scanned PDFs (no text layer) read with vision, so that they work too.
7. As a developer user, I want to paste code and ask "why does this crash?", so that I get an explanation; the code is never run (D15).
8. As an app developer, I want clear 4xx errors for wrong file types, too-large files, too-long audio or too many pages, so that limits are obvious (D18).
9. As the developer, I want images type-checked (JPG/PNG/WebP), size-capped, resized/compressed to a standard max and EXIF-stripped, with `has_image` and a cheap `image_kind` guess (photo/screenshot/diagram), so that vision calls are small and private.
10. As the developer, I want audio format- and duration-checked, converted to 16 kHz mono, transcribed by Groq Whisper Large V3 Turbo, and the transcript + `audio_lang` put into the request text, so that audio becomes a normal text request.
11. As the developer, I want documents type/size/page-checked, text extracted locally with PyMuPDF, `pages`, `is_scanned`, `doc_tokens` flags set, and long docs chunked into a temporary index, so that doc Q&A uses RAG (SPEC-03).
12. As the developer, I want scanned pages sent to Gemini vision for text, so that OCR needs no extra service.
13. As the developer, I want code size-checked, its language detected, formatting kept, lines counted and `code_task` guessed (explain/debug/write/review), so that the estimator knows the job.
14. As the developer, I want the estimator rules to set `needs_vision`, `needs_audio`, `needs_doc`, `needs_code` and `task` (vision_qa / doc_qa / code) from flags, so that routing follows the input.
15. As the developer, I want a `vision` node (Gemini Flash, fallback OpenRouter vision model) that can run in parallel with `retrieve`, so that "photo + medicine question" stays fast.
16. As the developer, I want `generate(skill=code)` to pick a code-capable model from config, so that code requests get a suitable model.
17. As the developer, I want every normalizer step in the trace (sizes before/after, transcript length, pages), so that the UI can show what was cleaned.
18. As the developer, I want Whisper and vision behind registry roles with fakes, so that tests use no quota (D25).
19. As a judge, I want the demo to show a photo + risky question taking a vision ∥ retrieve → large → verify path, so that multimodal routing is clear.

## Implementation Decisions

- **Normalizer becomes a dispatcher:** one cleaner per type behind a common interface; mixed inputs allowed, at least one content input required (D4).
- **API input encoding:** JSON with base64 fields for `image`, `audio`, `document` (with filename/mime) and plain string `code`; plus a multipart variant for the UI if simpler. Size limits from config (D18) enforced before decoding where possible.
- **Image:** Pillow for type check, resize, re-encode (drops EXIF). `image_kind` from cheap heuristics (aspect ratio, colour count) — no model call.
- **Audio:** decode/convert (ffmpeg-free path preferred, e.g. soundfile/pydub with bundled ffmpeg in Docker); Groq Whisper via the `SpeechToText` role.
- **Document:** PyMuPDF for PDF; python-docx for DOCX; MD/TXT direct. Scanned detection = pages with little or no text. Temporary index via SPEC-03 `Ingestor` with an ephemeral flag.
- **Code:** language detection by heuristics/Pygments lexer guess; `code_task` from rules on the question text. Never executed.
- **Nodes:** `vision` (image or scanned page + question → description/answer), `doc_read` (→ SPEC-03 retriever on the temporary index).

## Testing Decisions

- Unit tests per cleaner with small fixture files: EXIF is removed, oversize image is resized, wrong type → 422, PDF text extracted, scanned PDF detected, DOCX read, code language/task guessed, audio over limit rejected.
- Fake `SpeechToText` and fake vision `ModelClient` in the registry.
- API-level tests (fake registry + Docker DB): image request plans a `vision` node; audio request's trace contains a transcript; document request plans `doc_read` and cites the doc.
- **Prior art:** SPEC-01 normalizer and API tests, SPEC-03 retriever tests.

## Out of Scope

- Video (listed in MODAL_PROVIDERS, not in D4).
- Running code (D15).
- Text-to-speech replies.

## Further Notes

- REVIEW §5 suggests dropping scanned-PDF OCR if time is short; D17 keeps it, so it's a separate, late ticket.

## Glossary

- **Normalizer / cleaner:** code that turns a messy input into one standard shape.
- **EXIF:** hidden photo data such as GPS location.
- **16 kHz mono:** a standard simple audio format speech models expect.
- **OCR:** reading text from an image.
- **Base64:** a way to send binary files as text inside JSON.
