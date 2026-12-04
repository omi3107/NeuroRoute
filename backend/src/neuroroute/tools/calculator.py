"""Calculator tool (SPEC-02, D15): exact maths with sympy, safely.

Input is first **normalized** (`normalize`): typed symbols (× ÷ − · √ π ², full-width
digits) become plain ASCII, names are lower-cased and [ ] { } become ( ).

Then, in order (no code execution of any kind):
1. Commas: inside a multi-argument function (`log(8,200)`, `mod(17,5)`) a comma
   separates arguments; anywhere else `1,000,000` / `2,34,000` are thousands
   separators. Leading zeros are dropped; `2(3+4)`, `2pi` get their `*`.
2. Length cap, then a whitelist: only digits, operators, brackets and known
   maths names may appear. No `_`, quotes, `=`, unknown names or attribute
   access, so nothing but arithmetic can reach sympy's parser.
3. Parse with `evaluate=False`, then a size guard: power towers and huge
   factorials (which would hang) are rejected before evaluating.
4. Exact evaluation (so `tan(pi/2)` is undefined, not -2e38, and big integers
   stay exact), then numeric value. Runs in a worker thread with a timeout.

`extract_expression` turns a plain-arithmetic question into an expression by
rules. Word problems, non-maths numbers (dates, times, phone numbers, ranges)
and ambiguous text return None: the tool node then asks the small model.
"""

import asyncio
import re
import time
import unicodedata
from decimal import Decimal

from sympy import (
    Abs,
    E,
    Expr,
    Mod,
    Mul,
    Pow,
    Rational,
    cos,
    exp,
    factorial,
    factorial2,
    log,
    nan,
    oo,
    pi,
    postorder_traversal,
    sin,
    sqrt,
    tan,
    zoo,
)
from sympy.parsing.sympy_parser import convert_xor, parse_expr, standard_transformations

from neuroroute.tools.base import ToolResult

MAX_CHARS = 200
TIMEOUT_S = 2.0
MAX_EXPONENT = 1e6  # bigger exponents (power towers) can hang sympy
MAX_FACTORIAL = 10_000
MAX_MAGNITUDE = Decimal("1e300")  # beyond these the result isn't a useful number
MIN_MAGNITUDE = Decimal("1e-300")
DIGITS = 30  # evaluate with 30 significant digits; show up to 15 for non-integers
EXACT_INT_BELOW = 10**50  # exact integers this small are shown in full


def _lazy(fn):
    """Build the call unevaluated, so the size guard sees it before any work is done
    (sympy would otherwise compute factorial(factorial(10)) while parsing)."""
    return lambda *args, **_: fn(*args, evaluate=False)


def _cbrt(x, **_):
    """Real cube root, built unevaluated: cbrt(-8) = -(8^(1/3)) = -2."""
    third = Rational(1, 3)
    if x.is_number and x.evalf(15).is_negative:
        return Mul(-1, Pow(Mul(-1, x, evaluate=False), third, evaluate=False), evaluate=False)
    return Pow(x, third, evaluate=False)


NAMES = {
    "sqrt": _lazy(sqrt),
    "cbrt": _cbrt,
    "log": _lazy(log),  # log(x) = natural log; log(x, b) = log base b
    "ln": _lazy(log),
    "log10": lambda x, **_: log(x, 10, evaluate=False),
    "log2": lambda x, **_: log(x, 2, evaluate=False),
    "exp": _lazy(exp),
    "sin": _lazy(sin),  # radians; "sin 30 degrees" is converted by the rules
    "cos": _lazy(cos),
    "tan": _lazy(tan),
    "abs": _lazy(Abs),
    "factorial": _lazy(factorial),
    "mod": _lazy(Mod),
    "pi": pi,
    "e": E,
}
MULTI_ARG = {"log", "mod"}  # inside these a comma separates arguments
_NAME_ALT = "|".join(sorted(NAMES, key=len, reverse=True))  # longest first

_ALLOWED_CHARS = re.compile(r"^[0-9a-z.,+\-*/^()!\s]*$")
_IDENT = re.compile(r"(?<![0-9.])[a-z][a-z0-9]*")  # the 'e' in 1e5 is not a name
_THOUSANDS = re.compile(
    r"(?<![\d,.])(?:\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})+,\d{3})(?![\d,])"  # 1,000 / 2,34,000
)
_LEADING_ZEROS = re.compile(r"(?<![\d.])0+(?=\d)")
_IMPLICIT_AFTER_NUMBER = re.compile(  # 2(3) 2pi 3sqrt(4); not the 'e' of 1e5 / 1e-400
    rf"(?<![a-z0-9.])(\d+(?:\.\d*)?)\s*(?=\(|(?!e[-+]?\d)(?:{_NAME_ALT})\b)"
)
_IMPLICIT_AFTER_PAREN = re.compile(r"\)\s*(?=[\d(a-z])")  # (1+1)(2+3)
_TRANSFORMS = (*standard_transformations, convert_xor)  # ^ means power, 5! factorial

_SUPERSCRIPT = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁻", "0123456789-")
_SYMBOLS = [
    (re.compile(r"[⁰¹²³⁴⁵⁶⁷⁸⁹⁻]+"), lambda m: f"^({m.group(0).translate(_SUPERSCRIPT)})"),
    (re.compile(r"√\s*(\d+(?:\.\d+)?)"), r"sqrt(\1)"),
    (re.compile(r"∛\s*(-?\d+(?:\.\d+)?)"), r"cbrt(\1)"),
    (re.compile(r"√"), "sqrt"),
    (re.compile(r"∛"), "cbrt"),
    (re.compile(r"π"), "pi"),
    (re.compile(r"[×✕✖∗·⋅]"), "*"),
    (re.compile(r"[÷∶]"), "/"),
    (re.compile(r"[−–—]"), "-"),
]
_BRACKETS = str.maketrans("[]{}", "()()")


class CalcError(Exception):
    """A clear, user-safe reason the expression can't be computed."""


def normalize(text: str) -> str:
    """Typed maths symbols -> ASCII, full-width -> normal, lower case, ( ) brackets."""
    for pattern, repl in _SYMBOLS:
        text = pattern.sub(repl, text)
    return unicodedata.normalize("NFKC", text).lower().translate(_BRACKETS)


def _enclosing_function(text: str, pos: int) -> str | None:
    """Name of the function whose brackets contain `pos` ('' for plain brackets)."""
    stack: list[str] = []
    for i, ch in enumerate(text[:pos]):
        if ch == "(":
            m = re.search(r"([a-z][a-z0-9]*)\s*$", text[:i])
            stack.append(m.group(1) if m else "")
        elif ch == ")" and stack:
            stack.pop()
    return stack[-1] if stack else None


def strip_thousands(text: str) -> str:
    """1,000,000 -> 1000000, except inside log(...)/mod(...) where commas split args."""

    def repl(m: re.Match[str]) -> str:
        if _enclosing_function(text, m.start()) in MULTI_ARG:
            return m.group(0)
        return m.group(0).replace(",", "")

    return _THOUSANDS.sub(repl, text)


def _prepare(expression: str) -> str:
    text = strip_thousands(normalize(expression).strip())
    text = _LEADING_ZEROS.sub("", text)
    text = _IMPLICIT_AFTER_NUMBER.sub(r"\1*", text)
    return _IMPLICIT_AFTER_PAREN.sub(")*", text)


def parse(expression: str) -> Expr:
    """Normalize, whitelist-check and parse (no evaluation). Raises CalcError."""
    text = _prepare(expression)
    if not text:
        raise CalcError("empty expression")
    if len(text) > MAX_CHARS:
        raise CalcError(f"expression too long ({len(text)} > {MAX_CHARS} chars)")
    if not _ALLOWED_CHARS.match(text):
        raise CalcError("only numbers, + - * / ^ ( ) ! and maths functions are allowed")
    unknown = sorted({n for n in _IDENT.findall(text) if n not in NAMES})
    if unknown:
        raise CalcError(f"unknown name(s): {', '.join(unknown)}")
    try:
        # Safe: the whitelist above leaves only numbers, operators and NAMES.
        expr = parse_expr(text, local_dict=dict(NAMES), transformations=_TRANSFORMS, evaluate=False)
    except Exception as e:  # noqa: BLE001 - sympy raises many types for bad syntax
        raise CalcError(f"can't parse '{text}'") from e
    if not isinstance(expr, Expr):
        raise CalcError(f"can't parse '{text}' as a number")
    return expr


def _guard(expr: Expr) -> None:
    """Reject inputs that would take forever (checked inside-out)."""
    for node in postorder_traversal(expr):
        if isinstance(node, Pow):
            ex = node.exp.evalf(15)
            if ex.is_real and abs(ex) > MAX_EXPONENT and abs(node.base.evalf(15)) != 1:
                raise CalcError("number too large (exponent)")
        elif isinstance(node, factorial | factorial2):
            arg = node.args[0].evalf(15)
            if arg.is_real and arg > MAX_FACTORIAL:
                raise CalcError(f"number too large (factorial above {MAX_FACTORIAL})")


def evaluate(expression: str) -> dict:
    """Parse, guard, evaluate. Returns {expression, value, text}. Raises CalcError."""
    expr = parse(expression)
    _guard(expr)
    exact = expr.doit()
    if exact.has(zoo, nan, oo, -oo):
        raise CalcError("undefined result (division by zero?)")
    v = exact.evalf(DIGITS)
    if not v.is_number or v.is_real is not True:
        raise CalcError("result is not a real number")
    value = Decimal(str(v))
    if abs(value) > MAX_MAGNITUDE:
        raise CalcError("result too large")
    if value != 0 and abs(value) < MIN_MAGNITUDE:
        raise CalcError("result too small")
    if exact.is_Integer and abs(exact) < EXACT_INT_BELOW:
        text = str(int(exact))
    elif value == value.to_integral_value() and abs(value) < Decimal(10**15):
        text = str(int(value))
    else:
        text = format(float(value), ".15g")
    return {"expression": str(expr), "value": float(value), "text": text}


class Calculator:
    name = "calculator"

    def __init__(self, timeout_s: float = TIMEOUT_S):
        self._timeout_s = timeout_s

    async def run(self, input: str) -> ToolResult:
        start = time.perf_counter()
        error: str | None = None
        output = None
        try:
            output = await asyncio.wait_for(asyncio.to_thread(evaluate, input), self._timeout_s)
        except CalcError as e:
            error = f"calculator: {e}"
        except TimeoutError:
            error = f"calculator: timed out after {self._timeout_s:g} s"
        ms = round((time.perf_counter() - start) * 1000, 2)
        return ToolResult(output=output, ms=ms, error=error)


# --- Non-maths numbers (shared with the estimator) --------------------------------

_NON_MATH = [
    re.compile(r"\b\d{4}-\d{1,2}-\d{1,2}\b"),  # 2024-12-05
    re.compile(r"\b\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}\b"),  # 12/05/2004
    re.compile(r"\b\d{1,2}:\d{2}(?::\d{2})?\b"),  # 10:30
    re.compile(r"\b\d+\.\d+\.\d+\b"),  # version 3.10.2
    re.compile(r"\+\d{1,3}[\s-]?\d{4,5}[\s-]?\d{4,6}\b"),  # +91 98765 43210
    re.compile(r"\b\d{3}-\d{3}-\d{4}\b"),  # 987-654-3210
    # ranges / scores / years followed by a word: 5-10 minutes, 3-1 win, 2023-24 budget
    re.compile(r"\b\d+(?:\.\d+)?-\d+(?:\.\d+)?(?=\s+(?!and\b|or\b|is\b|equals\b|then\b)[a-z])"),
]


def mask_non_math(text: str) -> str:
    """Hide numbers that aren't maths (dates, times, phones, versions, ranges)."""
    for pattern in _NON_MATH:
        text = pattern.sub(" ; ", text)
    return text


# --- Expression extraction by rules ----------------------------------------------

_NUM = r"\d+(?:\.\d+)?"
_SNUM = rf"-?{_NUM}"
# Text where guessing could give a wrong number: the model decides instead.
_AMBIGUOUS = re.compile(
    rf"\d\s*!"  # "What is 5!" — factorial or an exclamation?
    rf"|[-+]\s*{_NUM}\s*%"  # "200 + 10%" — 220 on a phone calculator, 200.1 in maths
)
_CURRENCY = re.compile(r"[$₹€£¥]|\brs\.?\s*(?=\d)")
_REWRITES: list[tuple[re.Pattern[str], str]] = [
    # trig in degrees: sin(30°), cos 60 degrees
    (
        re.compile(rf"\b(sin|cos|tan)\s*\(?\s*({_SNUM})\s*(?:°|degrees?\b|deg\b)\s*\)?"),
        r"\1((\2)*pi/180)",
    ),
    (re.compile(rf"({_NUM})\s*(?:%|percent)\s*of\s+"), r"(\1/100)*"),
    (re.compile(rf"(?:the\s+)?square\s+root\s+of\s+({_SNUM})"), r"sqrt(\1)"),
    (re.compile(rf"(?:the\s+)?cube\s+root\s+of\s+({_SNUM})"), r"cbrt(\1)"),
    (re.compile(rf"\b(sqrt|cbrt)\s+(?:of\s+)?({_SNUM})"), r"\1(\2)"),
    (re.compile(rf"({_SNUM})\s*(?:\bmod(?:ulo)?\b|%)\s*({_SNUM})"), r"mod(\1,\2)"),
    (re.compile(rf"({_NUM})\s*(?:%|percent\b)"), r"(\1/100)"),
    (re.compile(rf"({_NUM})\s*x\s*(?=\d)"), r"\1*"),
    (re.compile(r"(?<=[\d)])\s+(?:multiplied\s+by|times)\s+(?=[-\d(])"), " * "),
    (re.compile(r"(?<=[\d)])\s+(?:divided\s+by|over)\s+(?=[-\d(])"), " / "),
    (re.compile(r"(?<=[\d)])\s+plus\s+(?=[-\d(])"), " + "),
    (re.compile(r"(?<=[\d)])\s+minus\s+(?=[-\d(])"), " - "),
    (re.compile(r"\s+(?:raised\s+)?to\s+the\s+power\s+(?:of\s+)?|\s+raised\s+to\s+"), " ^ "),
    (re.compile(r"\s+squared\b"), "^2"),
    (re.compile(r"\s+cubed\b"), "^3"),
]
_FUNC = rf"\b(?:{_NAME_ALT})\b"
_RUN = re.compile(rf"(?:\d+(?:\.\d*)?(?:e[-+]?\d+)?|\.\d+|{_FUNC}|[-+*/^(),]|[ \t])+")
_HAS_OP = re.compile(rf"\d\s*[-+*/^]|{_FUNC}\s*\(")


def extract_expression(question: str) -> str | None:
    """The longest plain-arithmetic run in the question, or None (word problem,
    no maths, or ambiguous: the small model decides then)."""
    text = mask_non_math(normalize(question))
    if _AMBIGUOUS.search(text):
        return None
    text = strip_thousands(_CURRENCY.sub("", text))
    for pattern, repl in _REWRITES:
        text = pattern.sub(repl, text)
    runs = {r.strip().rstrip("-+*/^ ,") for r in _RUN.findall(text)}
    candidates = [r for r in runs if re.search(r"\d", r) and _HAS_OP.search(r)]
    for candidate in sorted(candidates, key=len, reverse=True):
        try:
            parse(candidate)
        except CalcError:
            continue
        return candidate
    return None
