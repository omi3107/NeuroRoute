"""Parent–child chunking (SPEC-03).

Parent = a heading section (split if huge): what the model reads.
Child  = ~300–500 tokens of the parent, with a small overlap: what search hits.
Blocks (paragraph, list, table, code) are kept whole when they fit; a block too
big for one chunk is split by words.
"""

import functools
import logging
import math
import os
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from neuroroute.rag.parsing import ParsedDoc

CHILD_MAX_TOKENS = 500
CHILD_MIN_TOKENS = 300
OVERLAP_TOKENS = 50
PARENT_MAX_TOKENS = 1500

_SEP = "\n\n"


TOKENIZER = "o200k_base"
_CACHE_DIR = Path(__file__).resolve().parents[3] / ".cache" / "tiktoken"
log = logging.getLogger(__name__)


@functools.cache
def _encoder():
    """tiktoken BPE (o200k_base). Gemini's own tokenizer isn't available offline;
    a modern BPE is close enough for chunk sizes. The vocab file (~3.6 MB) is
    downloaded once into backend/.cache/tiktoken (or $TIKTOKEN_CACHE_DIR).
    If that fails (offline), fall back to ~4 characters per token."""
    os.environ.setdefault("TIKTOKEN_CACHE_DIR", str(_CACHE_DIR))
    try:
        import tiktoken

        return tiktoken.get_encoding(TOKENIZER)
    except Exception as e:  # noqa: BLE001 - network / file errors: degrade, don't crash
        log.warning("tokenizer unavailable (%s); estimating 4 chars per token", e)
        return None


def count_tokens(text: str) -> int:
    enc = _encoder()
    if enc is None:
        return math.ceil(len(text) / 4)
    return len(enc.encode(text, disallowed_special=()))


@dataclass
class Parent:
    section: str  # heading trail, "Guide > Battery"
    content: str  # heading line + section text
    children: list[str]


def _size(parts: list[str]) -> int:
    return count_tokens(_SEP.join(parts))


def _take_words(text: str, room: list[str], max_t: int) -> tuple[str, str]:
    """Split `text` so its head fits after `room` within max_t tokens."""
    words = text.split()
    lo, hi = 0, len(words)
    while lo < hi:  # largest n with words[:n] fitting
        mid = (lo + hi + 1) // 2
        if _size([*room, " ".join(words[:mid])]) <= max_t:
            lo = mid
        else:
            hi = mid - 1
    if lo == 0 and not room:  # one "word" longer than a chunk: cut by characters
        cut = max_t * 4
        return text[:cut], text[cut:]
    return " ".join(words[:lo]), " ".join(words[lo:])


def _tail(text: str, tokens: int) -> str:
    words = text.split()
    out: list[str] = []
    for w in reversed(words):
        if count_tokens(" ".join([w, *out])) > tokens:
            break
        out.insert(0, w)
    return " ".join(out)


def _pack(units: list[str], max_t: int, min_t: int, overlap_t: int) -> list[str]:
    """Greedy packing of blocks into chunks of <= max_t tokens. A chunk that is
    still under min_t is topped up with the next block's first words. Each new
    chunk opens with the last ~overlap_t tokens of the previous one."""
    chunks: list[str] = []
    cur: list[str] = []
    fresh = False  # cur holds new text (not only the overlap)
    queue = deque(u for u in units if u.strip())
    while queue:
        unit = queue.popleft()
        if _size([*cur, unit]) <= max_t:
            cur.append(unit)
            fresh = True
            continue
        if not fresh or _size(cur) < min_t:
            head, rest = _take_words(unit, cur, max_t)
            if not head:  # overlap leaves no room at all: drop it
                cur = []
                queue.appendleft(unit)
                continue
            cur.append(head)
            fresh = True
            if rest:
                queue.appendleft(rest)
        else:
            queue.appendleft(unit)
        chunks.append(_SEP.join(cur))
        tail = _tail(chunks[-1], overlap_t) if overlap_t and queue else ""
        cur, fresh = ([tail] if tail else []), False
    if fresh:
        chunks.append(_SEP.join(cur))
    return chunks


def chunk_document(
    doc: ParsedDoc,
    *,
    child_max_tokens: int = CHILD_MAX_TOKENS,
    child_min_tokens: int = CHILD_MIN_TOKENS,
    overlap_tokens: int = OVERLAP_TOKENS,
    parent_max_tokens: int = PARENT_MAX_TOKENS,
) -> list[Parent]:
    parents: list[Parent] = []
    for sec in doc.sections:
        heading = f"{'#' * sec.level} {sec.path[-1]}" if sec.level else ""
        room = parent_max_tokens - count_tokens(heading)
        for body in _pack(sec.blocks, room, 0, 0):
            # Re-split the parent's text into its blocks for the children.
            blocks = body.split(_SEP)
            children = _pack(blocks, child_max_tokens, child_min_tokens, overlap_tokens)
            content = f"{heading}{_SEP}{body}" if heading else body
            parents.append(Parent(" > ".join(sec.path), content, children))
    return parents
