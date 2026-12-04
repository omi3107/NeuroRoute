"""Calculator tool (SPEC-02, D15): exact maths with sympy, safely.

Safety, in order (no code execution of any kind):
1. Length cap.
2. Whitelist: only digits, operators, brackets and a few known maths names
   (sqrt, log, pi...) may appear. No `_`, quotes, `[`, `:`, unknown names or
   attribute access, so nothing but arithmetic can reach sympy's parser.
3. Parse with `evaluate=False`, then a size guard: power towers and huge
   factorials (which would hang) are rejected before evaluating.
4. Evaluation runs in a worker thread with a timeout, as a last backstop.

`extract_expression` turns a plain-arithmetic question into an expression by
rules; word problems return None (the tool node then asks the small model).
"""

import asyncio
import re
import time
from decimal import Decimal

from sympy import (
    Abs,
    E,
    Expr,
    Pow,
    cos,
    exp,
    factorial,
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
MAX_MAGNITUDE = Decimal("1e300")  # beyond this the result isn't a useful number
DIGITS = 30  # evaluate with 30 significant digits; show up to 15 for non-integers
EXACT_INT_BELOW = Decimal("1e30")  # integers this small are shown exactly

NAMES = {
    "sqrt": sqrt,
    "log": log,  # log(x) = natural log; log(x, b) = log base b
    "ln": log,
    "exp": exp,
    "sin": sin,
    "cos": cos,
    "tan": tan,
    "abs": Abs,
    "factorial": factorial,
    "pi": pi,
    "e": E,
}
_ALLOWED_CHARS = re.compile(r"^[0-9A-Za-z.,+\-*/^()\s]*$")
_IDENT = re.compile(r"[A-Za-z]+")
_THOUSANDS = re.compile(r"(?<![\d,.])\d{1,3}(?:,\d{3})+(?![\d,])")
_TRANSFORMS = (*standard_transformations, convert_xor)  # ^ means power


class CalcError(Exception):
    """A clear, user-safe reason the expression can't be computed."""


def _strip_thousands(text: str) -> str:
    return _THOUSANDS.sub(lambda m: m.group(0).replace(",", ""), text)


def parse(expression: str) -> Expr:
    """Whitelist-check and parse (no evaluation). Raises CalcError."""
    text = _strip_thousands(expression.strip())
    if not text:
        raise CalcError("empty expression")
    if len(text) > MAX_CHARS:
        raise CalcError(f"expression too long ({len(text)} > {MAX_CHARS} chars)")
    if not _ALLOWED_CHARS.match(text):
        raise CalcError("only numbers, + - * / ^ ( ) and maths functions are allowed")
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
        elif isinstance(node, factorial):
            arg = node.args[0].evalf(15)
            if arg.is_real and arg > MAX_FACTORIAL:
                raise CalcError(f"number too large (factorial above {MAX_FACTORIAL})")


def _format(value: Decimal) -> str:
    if value == value.to_integral_value() and abs(value) < EXACT_INT_BELOW:
        return str(int(value))
    return format(float(value), ".15g")


def evaluate(expression: str) -> dict:
    """Parse, guard, evaluate. Returns {expression, value, text}. Raises CalcError."""
    expr = parse(expression)
    _guard(expr)
    v = expr.evalf(DIGITS)
    if v.has(zoo, nan, oo, -oo):
        raise CalcError("undefined result (division by zero?)")
    if not v.is_number or v.is_real is not True:
        raise CalcError("result is not a real number")
    value = Decimal(str(v))
    if abs(value) > MAX_MAGNITUDE:
        raise CalcError("result too large")
    return {"expression": str(expr), "value": float(value), "text": _format(value)}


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


# --- Expression extraction by rules ----------------------------------------------

_NUM = r"\d+(?:\.\d+)?"
_REWRITES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(rf"({_NUM})\s*(?:%|percent)\s*of\s+"), r"(\1/100)*"),
    (re.compile(rf"(?:the\s+)?square\s+root\s+of\s+({_NUM})"), r"sqrt(\1)"),
    (re.compile(rf"({_NUM})\s*[x×]\s*(?=\d)"), r"\1*"),
    (re.compile(r"÷"), "/"),
    (re.compile(r"\s+(?:multiplied\s+by|times)\s+"), " * "),
    (re.compile(r"\s+(?:divided\s+by)\s+"), " / "),
    (re.compile(r"\s+plus\s+"), " + "),
    (re.compile(r"\s+minus\s+"), " - "),
    (re.compile(r"\s+to\s+the\s+power\s+of\s+"), " ^ "),
    (re.compile(r"\s+squared\b"), "^2"),
    (re.compile(r"\s+cubed\b"), "^3"),
]
_FUNC = r"\b(?:sqrt|log|ln|exp|sin|cos|tan|abs|factorial|pi)\b"
_RUN = re.compile(rf"(?:{_NUM}|\.\d+|{_FUNC}|[-+*/^()]|\s)+")
_HAS_OP = re.compile(rf"\d\s*[-+*/^]|{_FUNC}\s*\(")


def extract_expression(question: str) -> str | None:
    """The longest plain-arithmetic run in the question, or None (word problem)."""
    text = _strip_thousands(question.lower())
    for pattern, repl in _REWRITES:
        text = pattern.sub(repl, text)
    runs = [r.strip() for r in _RUN.findall(text)]
    runs = [r for r in runs if re.search(r"\d", r) and _HAS_OP.search(r)]
    for run in sorted(runs, key=len, reverse=True):
        candidate = run.rstrip("-+*/^ ")
        try:
            parse(candidate)
        except CalcError:
            continue
        return candidate
    return None
