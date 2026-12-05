# Run #1 notes (T-06.05, 5 Dec 2026)

Real APIs, test split of the eval set as it was before T-06.06 (42 items), systems neuroroute / fixed_a / fixed_b, judge on, no DB.

## Result (honest)
- **NeuroRoute lost this run**: 45.2% accuracy vs Fixed A 59.5% and Fixed B 51.3%, at ~58% *higher* cost than Fixed A and 18 s p50 latency.
- No 429s. 13 errors, all the 30 s fallback time budget running out on Gemma 4 (small tier): 7 neuroroute, 6 fixed_b. Errors count as wrong.
- 3 fixed_b open items unscored: the judge (gpt-oss) replied without valid JSON.
- Escalation rate 0% for neuroroute: no re-plan fired on these items.
- Calibration: 35 items, ECE 0.30 -> **not calibrated**.

## Why (first look, not yet verified)
1. Gemma 4 is slow (p50 ~10 s alone) and often hits the 30 s budget, so neuroroute's small-first routing turns into errors.
2. Small is not cheaper in practice: Fixed A (gpt-oss-120b) costs $0.00028/item, the same as Fixed B (Gemma, which spends tokens on thinking). So routing to small saves nothing, and neuroroute adds helper/check calls on top.
3. `qa` items are weakest (neuroroute 26% vs Fixed A 48%); needs a per-item look (short-answer exact match vs retrieval misses).

## Next
Decide the small tier (e.g. back to flash-lite, or longer budget for Gemma), then tune on the **train** split (T-06.07) and re-run on the 125-item test split (T-09.04).
