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


# --- edge cases: number formats, symbols, functions (T-02.01 follow-up) ---------------


@pytest.mark.parametrize(
    ("expr", "text"),
    [
        # commas: argument separator inside log/mod, thousands separator elsewhere
        ("log(8,2)", "3"),
        ("log(8, 2)", "3"),
        ("log(1000000,10)", "6"),
        ("log(8,200)", "0.392472061943438"),  # base 200, not log(8200)
        ("sqrt(1,000,000)", "1000"),  # one-argument function: thousands separator
        ("1,000,000 / 4", "250000"),
        ("2,34,000 + 1", "234001"),  # Indian grouping
        ("12,34,56,789", "123456789"),
        ("mod(17,5)", "2"),
        # number formats
        ("007 + 1", "8"),  # leading zeros
        ("1e6 * 2", "2000000"),
        ("1E5", "100000"),
        ("2.5e-3 * 1000", "2.5"),
        (".5 + 1", "1.5"),
        ("5. * 2", "10"),
        ("-0", "0"),
        ("--5", "5"),
        ("100000000000000000000000000000001", "100000000000000000000000000000001"),
        # unicode / typed symbols
        ("3 × 4", "12"),
        ("12 ÷ 4", "3"),
        ("10 − 3", "7"),  # unicode minus
        ("10 – 3", "7"),  # en dash
        ("2 · 5", "10"),
        ("5²", "25"),
        ("2³ + 1", "9"),
        ("√16", "4"),
        ("√(9+16)", "5"),
        ("2π", "6.28318530717959"),
        ("１２ + ３", "15"),  # full-width digits
        ("[2 + 3] * {4}", "20"),  # other brackets
        # implicit multiplication
        ("2(3+4)", "14"),
        ("(1+1)(2+3)", "10"),
        ("2pi", "6.28318530717959"),
        ("3sqrt(4)", "6"),
        # functions, case
        ("SQRT(16)", "4"),
        ("Pi", "3.14159265358979"),
        ("5!", "120"),
        ("factorial(0)", "1"),
        ("cbrt(-8)", "-2"),
        ("cbrt(27)", "3"),
        ("log10(1000)", "3"),
        ("log2(1024)", "10"),
        ("ln(e)", "1"),
        ("abs(-3.5)", "3.5"),
        ("sin(pi)", "0"),
        ("cos(pi/3)", "0.5"),
        ("2^-3", "0.125"),
        ("2^0.5", "1.4142135623731"),
        ("0^0", "1"),
        ("1/3 + 1/3 + 1/3", "1"),  # exact fractions
        ("0.1 * 3", "0.3"),
        ("(((((((((((1+1)))))))))))", "2"),
    ],
)
async def test_edge_case_results(calc, expr, text):
    r = await calc.run(expr)
    assert r.error is None, r.error
    assert r.output["text"] == text


@pytest.mark.parametrize(
    ("expr", "says"),
    [
        ("tan(pi/2)", "undefined"),  # not -2e38 from float rounding
        ("0/0", "undefined"),
        ("log(0)", "undefined"),
        ("(-8)^(1/3)", "not a real number"),  # use cbrt for the real cube root
        ("1e-400", "too small"),
        ("10^-400", "too small"),
        ("10^400", "too large"),
        ("2**", "can't parse"),
        ("()", "can't parse"),
        ("((1+2)", "can't parse"),
        ("   ", "empty"),
        ("log(1,2,3)", "can't parse"),
        ("1_000 + 1", "only numbers"),
        ("2 3", "can't parse"),  # two numbers, no operator: never multiplied
        ("e5", "unknown name"),
        ("x = 5", "only numbers"),
        ("5!!!!!!!!!!!", "can't parse"),
        ("factorial(factorial(10))", "too large"),
        ("(" * 120 + "1" + ")" * 120, "too long"),
    ],
)
async def test_edge_case_errors(calc, expr, says):
    r = await calc.run(expr)
    assert r.output is None
    assert r.error and says in r.error, r.error


@pytest.mark.parametrize(
    ("question", "value"),
    [
        # commas and number formats in questions
        ("What is 1,000,000 / 4?", 250000),
        ("what's 2,34,000 + 1?", 234001),
        ("What is log(8,2)?", 3),
        ("What is 1e6 * 2?", 2000000),
        ("Calculate 3 X 4", 12),
        ("What is 10 − 3?", 7),
        ("What is 5² + 1?", 26),
        ("What is √144?", 12),
        ("What is 2(3+4)?", 14),
        # words
        ("What is 10 over 4?", 2.5),
        ("What is 2 raised to the power of 10?", 1024),
        ("What is 7 squared?", 49),
        ("What is the cube root of 27?", 3),
        ("What is the cube root of -8?", -2),
        ("sqrt 16 please", 4),
        ("What is 17 mod 5?", 2),
        ("What is 17 % 5?", 2),  # % between numbers = remainder
        ("What is 15% * 200?", 30),
        ("What is 12.5 percent of 80?", 10),
        ("What is sin(30°)?", 0.5),
        ("What is cos 60 degrees?", 0.5),
        # money: currency symbols dropped
        ("What is $50 + $20?", 70),
        ("What is ₹1,200 * 3?", 3600),
        ("How much is Rs. 500 - Rs. 120?", 380),
        # noise
        ("Compute `2+2`", 4),
        ("What is 2+2 = ?", 4),
        ("2 + 2.", 4),
        ("What is (2 + 3) * 4?\nThanks!", 20),
    ],
)
async def test_rules_extract_edge_cases(calc, question, value):
    expr = extract_expression(question)
    assert expr is not None, question
    r = await calc.run(expr)
    assert r.error is None, r.error
    assert r.output["value"] == pytest.approx(value)


@pytest.mark.parametrize(
    "question",
    [
        # not maths: dates, times, phone numbers, versions, ranges, scores, years
        "What happened on 2024-12-05?",
        "My birthday is 12/05/2004",
        "Is the shop open at 10:30?",
        "Call me on 987-654-3210",
        "Call me on +91 98765 43210",
        "I use Python 3.10.2",
        "It takes 5-10 minutes",
        "India won 3-1 yesterday",
        "What is the 2023-24 budget?",
        # ambiguous: the model decides (or nothing to compute)
        "What is 5!",  # factorial or an exclamation?
        "What is 200 + 10%?",  # phone-calculator meaning (220) or 200.1?
        "What is twelve plus seven?",  # number words
        "What percent is 20 of 80?",
        "Solve 2x + 3 = 7",
        "Is 5 kg + 3 kg more than 7 kg?",  # units
        "",
    ],
)
def test_rules_do_not_guess(question):
    assert extract_expression(question) is None
