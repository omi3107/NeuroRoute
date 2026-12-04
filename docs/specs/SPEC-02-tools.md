# SPEC-02 — Tools (calculator, web search, clock)

> Label: `ready-for-agent` · Written 4 Dec 2026 · Source: APPROACH-02 §3 [3], [5], [6] (D15)
> Depends on: SPEC-01.

## Problem Statement

LLMs are bad at exact maths, don't know today's date, and don't know recent events. Sending such requests to a bigger model wastes money and still gives wrong answers. The PS asks "is an external tool needed?".

## Solution

Three built-in, safe tools behind the `tool` node: a **sympy calculator**, **Tavily web search**, and a **clock**. All three are required (D15). The estimator flags `needs_tool`; the planner adds a `tool` node; the confidence check compares the tool result with the model's answer ("tool agreement"); the controller can rerun a tool or add web search as a targeted fix. No code execution of any kind.

## User Stories

1. As an end user, I want maths questions computed exactly, so that I get correct numbers.
2. As an end user, I want "what's the date/time" answered correctly for my timezone, so that the answer isn't stale.
3. As an end user, I want questions about recent events answered from a live web search with sources, so that answers are current.
4. As the developer, I want the estimator rules to set `needs_tool` = calculator / web_search / clock from clear signals, so that tools are only used when needed.
5. As the developer, I want the planner to add `tool(name)` before `generate`, so that the model writes its answer from the tool result.
6. As the developer, I want a simple "calc only" plan (tool → small model formats → check) for pure arithmetic, so that easy maths costs almost nothing.
7. As the developer, I want the calculator to take an expression extracted by the model or rules and evaluate it with sympy safely (parse only, no `eval`), so that no arbitrary code runs.
8. As the developer, I want calculator errors (bad expression, too large) returned as a clear tool error, so that the plan can fall back to the model.
9. As the developer, I want web search via Tavily returning title, URL and snippet for the top results, so that the model can cite them.
10. As the developer, I want web search results passed to `generate` as numbered sources, so that the answer cites [1], [2].
11. As the developer, I want the clock tool to return current date/time in the app's timezone (default Asia/Kolkata), so that "today" questions are right.
12. As the developer, I want the confidence check to compare the calculator result with the number in the final answer, so that "tool agreement" is a real signal.
13. As the developer, I want the controller's rule "tool disagrees → rerun tool and recompute" and "verifier flags missing evidence → add web search" to work, so that targeted re-planning is complete (D29).
14. As the developer, I want each tool call recorded in the trace with input, output, ms and cost (Tavily = 0 shadow cost or configured price), so that tools are visible and measured.
15. As the developer, I want the Tavily client behind the registry `WebSearch` interface with a fake for tests, so that tests never spend Tavily quota (D25).
16. As the developer, I want Tavily timeouts/errors to produce a tool error and let the answer continue with a reason, so that search failure doesn't break the request.
17. As a judge, I want a demo question that clearly uses the calculator and another that uses web search, so that tool routing is visible.

## Implementation Decisions

- **Tool interface:** `run(input) → ToolResult(output, sources?, ms, error?)`. Tools registered in a tool registry; the `tool` node handler looks up by name.
- **Calculator:** sympy `sympify` with a restricted namespace / `parse_expr` with safe transformations, input length cap, evaluation timeout. Expression extraction: rules for plain arithmetic; otherwise the small model extracts an expression as strict JSON.
- **Web search:** Tavily API (free tier), top ~5 results, short timeout. Real client lives behind the `WebSearch` role in the provider registry (SPEC-00 seam).
- **Clock:** stdlib datetime + zoneinfo; timezone from the app profile.
- **Tool agreement signal:** numeric compare with tolerance for calculator; not computed for search/clock.
- **No code execution** (D15): no E2B, no Pyodide, no sandbox, no Python tool.

## Testing Decisions

- Calculator unit tests: correct results, rejects dangerous input (`__import__`, attribute access), timeout on huge input.
- Clock tests with a frozen time.
- Web search tested only with the fake `WebSearch` client.
- API-level test (fake registry + Docker DB): a maths request routes to `tool(calculator)`, trace shows tool step, tool agreement raises confidence; a disagreeing scripted answer triggers "rerun tool".
- **Prior art:** SPEC-01 API-level tests and per-stage tests.

## Out of Scope

- Code execution, any sandbox, Python tool (D15).
- Other tools (weather, maps…).

## Further Notes

- Tavily must be disclosed in the README (SPEC-09).

## Glossary

- **sympy:** a Python library for exact maths (symbolic algebra).
- **Tavily:** a web search API built for AI apps.
- **Tool agreement:** the tool's answer and the model's answer match.
