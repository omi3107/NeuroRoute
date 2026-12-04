"""Calculator tool tests (T-02.01): exact maths via sympy, dangerous input rejected."""

import pytest

from neuroroute.tools.calculator import Calculator, extract_expression


@pytest.fixture
def calc() -> Calculator:
    return Calculator()


@pytest.mark.parametrize(
    ("expr", "text"),
    [
        ("(17/100)*2340", "397.8"),
        ("2+2", "4"),
        ("2^10", "1024"),
        ("2**10", "1024"),
        ("1/3", "0.333333333333333"),
        ("0.1+0.2", "0.3"),
        ("sqrt(144)", "12"),
        ("2,340 * 3", "7020"),  # thousands separator
        ("log(8, 2)", "3"),
        ("factorial(5)", "120"),
        ("-5 + 3", "-2"),
        ("10^20", "100000000000000000000"),
    ],
)
async def test_correct_results(calc, expr, text):
    r = await calc.run(expr)
    assert r.error is None
    assert r.output["text"] == text
    assert r.output["value"] == pytest.approx(float(text))
    assert r.ms >= 0


@pytest.mark.parametrize(
    "expr",
    [
        "__import__('os').system('echo hi')",
        "(1).__class__",
        "pi.evalf",  # attribute access
        "open('x')",
        "lambda: 1",
        "x + 1",  # unknown name
        "[1, 2]",
        "'a' * 3",
    ],
)
async def test_dangerous_or_unknown_input_rejected(calc, expr):
    r = await calc.run(expr)
    assert r.output is None
    assert r.error and "calculator" in r.error


async def test_too_long_input_rejected(calc):
    r = await calc.run("1+" * 200 + "1")
    assert r.error and "too long" in r.error


async def test_power_tower_rejected_fast(calc):
    r = await calc.run("9^9^9^9")
    assert r.error and "too large" in r.error


async def test_huge_factorial_rejected_fast(calc):
    r = await calc.run("factorial(100000)")
    assert r.error and "too large" in r.error


async def test_slow_evaluation_times_out():
    """Backstop: anything the guards miss still stops at the timeout."""
    r = await Calculator(timeout_s=0).run("factorial(9000)")
    assert r.error and "timed out" in r.error


@pytest.mark.parametrize(
    ("expr", "says"),
    [("1/0", "undefined"), ("sqrt(-1)", "not a real number"), ("2 +", "can't parse")],
)
async def test_bad_maths_is_clear_tool_error(calc, expr, says):
    r = await calc.run(expr)
    assert r.error and says in r.error


# --- expression extraction (rules) ---------------------------------------------


@pytest.mark.parametrize(
    ("question", "expr_value"),
    [
        ("What is 17% of 2,340?", 397.8),
        ("what's 12 + 7?", 19),
        ("Calculate 3 x 4", 12),
        ("15 ÷ 3 = ?", 5),
        ("What is 6 times 7?", 42),
        ("What is the square root of 144?", 12),
        ("2^10 please", 1024),
    ],
)
async def test_rules_extract_plain_arithmetic(calc, question, expr_value):
    expr = extract_expression(question)
    assert expr is not None
    r = await calc.run(expr)
    assert r.output["value"] == pytest.approx(expr_value)


@pytest.mark.parametrize(
    "question",
    ["What is the average of 3, 5 and 10?", "Solve for the area of a circle with radius 2", "hi"],
)
def test_rules_give_up_on_word_problems(question):
    assert extract_expression(question) is None
