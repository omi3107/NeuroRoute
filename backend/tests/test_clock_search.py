"""Clock + web search tools (T-02.02). Frozen time; fake WebSearch; Tavily only via
httpx.MockTransport, never the network (D25)."""

from datetime import UTC, datetime

import httpx
import pytest
from pydantic import ValidationError

from neuroroute.config import AppProfile, Secrets
from neuroroute.providers.base import ProviderError, RateLimited, SearchHit, Timeout
from neuroroute.providers.fakes import FakeWebSearch
from neuroroute.providers.registry import build_registry, fake_registry
from neuroroute.tools.clock import Clock
from neuroroute.tools.web_search import WebSearchTool

NOON_UTC = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)  # 14:30 in India


def _frozen(t=NOON_UTC):
    return lambda: t


# --- clock ------------------------------------------------------------------------


async def test_clock_in_app_timezone():
    r = await Clock(_frozen()).run("Asia/Kolkata")
    assert r.error is None
    assert r.output["timezone"] == "Asia/Kolkata"
    assert r.output["date"] == "Saturday, 5 December 2026"
    assert r.output["time"] == "14:30"
    assert r.output["utc_offset"] == "+05:30"
    assert r.output["iso"] == "2026-12-05T14:30:00+05:30"
    assert r.output["utc_iso"] == "2026-12-05T09:00:00+00:00"


async def test_clock_date_rolls_over_by_timezone():
    late = datetime(2026, 12, 5, 20, 0, tzinfo=UTC)  # 01:30 next day in India
    r = await Clock(_frozen(late)).run("Asia/Kolkata")
    assert r.output["date"] == "Sunday, 6 December 2026"
    r = await Clock(_frozen(late)).run("America/New_York")  # winter: UTC-5
    assert (r.output["date"], r.output["time"], r.output["utc_offset"]) == (
        "Saturday, 5 December 2026",
        "15:00",
        "-05:00",
    )


async def test_clock_unknown_timezone_is_tool_error():
    r = await Clock(_frozen()).run("Mars/Olympus")
    assert r.output is None
    assert r.error == "clock: unknown timezone 'Mars/Olympus'"


def test_app_timezone_defaults_to_india_and_is_validated():
    base = dict(
        name="x",
        quality_bar=0.7,
        cost_cap_usd=0.01,
        latency_target_ms=1000,
        safety_level="standard",
        rate_limit_per_min=10,
    )
    assert AppProfile(**base).timezone == "Asia/Kolkata"
    assert AppProfile(**base, timezone="Europe/London").timezone == "Europe/London"
    with pytest.raises(ValidationError, match="unknown timezone"):
        AppProfile(**base, timezone="Nowhere/City")


def test_registry_time_source_is_the_clock_seam(config):
    assert fake_registry(config, now=_frozen()).now() == NOON_UTC
    assert fake_registry(config).now().tzinfo is not None  # real time, timezone-aware


# --- web search tool ------------------------------------------------------------------

HITS = [
    SearchHit("Mars mission update", "https://example.org/mars", "The rover landed on Friday."),
    SearchHit("Space news", "https://example.com/space", "NASA confirmed the landing."),
]


async def test_web_search_returns_numbered_sources():
    fake = FakeWebSearch([HITS])
    r = await WebSearchTool(fake, max_results=5).run("latest Mars mission news")
    assert r.error is None
    assert fake.calls == [("latest Mars mission news", 5)]
    assert r.sources == [
        {"n": 1, "title": "Mars mission update", "url": "https://example.org/mars",
         "snippet": "The rover landed on Friday."},
        {"n": 2, "title": "Space news", "url": "https://example.com/space",
         "snippet": "NASA confirmed the landing."},
    ]  # fmt: skip
    assert r.output == {"results": r.sources}


async def test_web_search_long_snippets_trimmed_and_empty_results_are_an_error():
    long = SearchHit("t", "https://e.org", "word " * 500)
    r = await WebSearchTool(FakeWebSearch([[long]])).run("q")
    assert len(r.sources[0]["snippet"]) <= 600
    r = await WebSearchTool(FakeWebSearch([[]])).run("q")
    assert r.error == "web_search: no results"


@pytest.mark.parametrize(
    ("failure", "says"),
    [(Timeout("slow"), "slow"), (RateLimited("429"), "429"), (ProviderError("boom"), "boom")],
)
async def test_web_search_failure_is_tool_error_not_crash(failure, says):
    r = await WebSearchTool(FakeWebSearch([failure])).run("q")
    assert r.output is None
    assert r.error.startswith("web_search: ") and says in r.error


async def test_web_search_not_configured_is_tool_error():
    r = await WebSearchTool(None).run("q")
    assert r.error == "web_search: not configured"


async def test_fake_web_search_never_touches_network_and_records_calls():
    fake = FakeWebSearch()
    assert await fake.search("anything") == []
    assert fake.calls == [("anything", 5)]


# --- Tavily client (network replaced by MockTransport) ------------------------------


@pytest.fixture(autouse=True)
def _no_retry_wait(monkeypatch):
    monkeypatch.setattr("neuroroute.providers.http_clients.RETRY_DELAY_S", 0)


def _tavily(config, handler, key="tv"):
    secrets = Secrets(_env_file=None, tavily_api_key=key)
    return build_registry(config, secrets, transport=httpx.MockTransport(handler)).web_search


async def test_tavily_parses_results(config):
    def handler(req: httpx.Request):
        assert req.url == "https://api.tavily.com/search"
        assert req.headers["authorization"] == "Bearer tv"
        body = __import__("json").loads(req.content)
        assert body["query"] == "mars news" and body["max_results"] == 3
        return httpx.Response(
            200,
            json={
                "results": [
                    {"title": "A", "url": "https://a.org", "content": "aaa", "score": 0.9},
                    {"title": "B", "url": "https://b.org", "content": "bbb", "score": 0.5},
                ]
            },
        )

    hits = await _tavily(config, handler).search("mars news", max_results=3)
    assert hits == [SearchHit("A", "https://a.org", "aaa"), SearchHit("B", "https://b.org", "bbb")]


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (httpx.Response(429), RateLimited),
        (httpx.Response(401, text="bad key"), ProviderError),
        (httpx.Response(200, json={"oops": 1}), ProviderError),
    ],
)
async def test_tavily_errors_are_typed(config, response, error):
    with pytest.raises(error):
        await _tavily(config, lambda req: response).search("q")


async def test_tavily_without_key_fails_on_call_not_startup(config):
    client = _tavily(config, lambda req: httpx.Response(200), key=None)
    with pytest.raises(ProviderError, match="API key not set"):
        await client.search("q")


# --- edge cases (T-02.02 follow-up) ---------------------------------------------------


@pytest.mark.parametrize(
    ("utc", "tz", "date", "time", "offset"),
    [
        # half-hour and 45-minute offsets
        (NOON_UTC, "Asia/Kathmandu", "Saturday, 5 December 2026", "14:45", "+05:45"),
        (NOON_UTC, "Australia/Adelaide", "Saturday, 5 December 2026", "19:30", "+10:30"),
        # summer time (DST) in New York: UTC-4 in July
        (datetime(2026, 7, 1, 12, 0, tzinfo=UTC), "America/New_York",
         "Wednesday, 1 July 2026", "08:00", "-04:00"),
        # new year arrives in India before UTC
        (datetime(2026, 12, 31, 19, 0, tzinfo=UTC), "Asia/Kolkata",
         "Friday, 1 January 2027", "00:30", "+05:30"),
        # leap day; and the day before in a negative-offset zone
        (datetime(2028, 2, 29, 2, 0, tzinfo=UTC), "UTC", "Tuesday, 29 February 2028", "02:00",
         "+00:00"),
        (datetime(2028, 3, 1, 2, 0, tzinfo=UTC), "America/Los_Angeles",
         "Tuesday, 29 February 2028", "18:00", "-08:00"),
    ],
)  # fmt: skip
async def test_clock_odd_offsets_dst_and_rollovers(utc, tz, date, time, offset):
    r = await Clock(_frozen(utc)).run(tz)
    assert (r.output["date"], r.output["time"], r.output["utc_offset"]) == (date, time, offset)


async def test_clock_naive_time_source_is_treated_as_utc():
    naive = datetime(2026, 12, 5, 9, 0)  # no tzinfo: must not be read as the server's zone
    r = await Clock(_frozen(naive)).run("Asia/Kolkata")
    assert r.output["time"] == "14:30"
    assert r.output["utc_iso"] == "2026-12-05T09:00:00+00:00"


@pytest.mark.parametrize(
    "tz", ["asia/kolkata", "", "   ", "../../etc/passwd", "/etc/localtime", "Asia/", "IST"]
)
async def test_clock_rejects_bad_or_wrong_case_timezones(tz):
    r = await Clock(_frozen()).run(tz)
    assert r.output is None
    assert r.error.startswith("clock: unknown timezone")


@pytest.mark.parametrize("tz", ["asia/kolkata", "../../etc/passwd", "IST"])
def test_app_timezone_must_be_an_exact_iana_name(tz):
    with pytest.raises(ValidationError, match="unknown timezone"):
        AppProfile(
            name="x", quality_bar=0.7, cost_cap_usd=0.01, latency_target_ms=1000,
            safety_level="standard", rate_limit_per_min=10, timezone=tz,
        )  # fmt: skip


async def test_web_search_drops_unsafe_and_duplicate_urls():
    hits = [
        SearchHit("Bad", "javascript:alert(1)", "x"),
        SearchHit("Data", "data:text/html,<script>", "x"),
        SearchHit("Relative", "/local/path", "x"),
        SearchHit("Good", "https://a.org/page", "first"),
        SearchHit("Dup", "https://a.org/page", "same page again"),
        SearchHit("Also good", "http://b.org", "second"),
    ]
    r = await WebSearchTool(FakeWebSearch([hits])).run("q")
    assert [(s["n"], s["url"]) for s in r.sources] == [
        (1, "https://a.org/page"),
        (2, "http://b.org"),
    ]


async def test_web_search_only_unsafe_urls_is_no_results():
    r = await WebSearchTool(FakeWebSearch([[SearchHit("x", "ftp://a.org", "y")]])).run("q")
    assert r.error == "web_search: no results"


async def test_web_search_missing_title_and_long_title():
    hits = [
        SearchHit("", "https://news.example.org/a", "s"),
        SearchHit("T" * 500, "https://b.org", "s"),
    ]
    r = await WebSearchTool(FakeWebSearch([hits])).run("q")
    assert r.sources[0]["title"] == "news.example.org"  # domain when no title
    assert len(r.sources[1]["title"]) <= 200


async def test_web_search_blank_or_huge_query():
    fake = FakeWebSearch([[], HITS])
    r = await WebSearchTool(fake).run("   \n ")
    assert r.error == "web_search: empty query"
    assert fake.calls == []  # no credit spent on nothing
    await WebSearchTool(fake).run("word " * 200)
    assert len(fake.calls[0][0]) <= 400  # Tavily rejects very long queries


async def test_tavily_skips_malformed_results_and_handles_nulls(config):
    def handler(req):
        return httpx.Response(
            200,
            json={
                "results": [
                    {"title": None, "url": "https://a.org", "content": None},
                    {"title": "no url"},
                    "not a dict",
                    {"title": "B", "url": 42, "content": "bad url type"},
                    {"title": "C", "url": "https://c.org", "content": "ccc"},
                ]
            },
        )

    hits = await _tavily(config, handler).search("q")
    assert hits == [SearchHit("", "https://a.org", ""), SearchHit("C", "https://c.org", "ccc")]


@pytest.mark.parametrize("body", [{"results": None}, {"results": "x"}, [], "text"])
async def test_tavily_bad_results_shape_is_provider_error(config, body):
    with pytest.raises(ProviderError, match="unexpected response shape"):
        await _tavily(config, lambda req: httpx.Response(200, json=body)).search("q")


@pytest.mark.parametrize("code", [432, 433])
async def test_tavily_quota_codes_are_rate_limits(config, code):
    # Tavily: 432 = plan credits used up, 433 = pay-as-you-go limit hit
    with pytest.raises(RateLimited, match="quota"):
        await _tavily(config, lambda req: httpx.Response(code)).search("q")
