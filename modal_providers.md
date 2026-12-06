## Table 1: Models We Use Now

| Provider | Exact model id (as on the page) | Exists? | Free tier? | RPM | RPD | TPM | Takes images? | Paid price in / out per 1M | Source URL |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| OpenRouter | nvidia/nemotron-3.5-lightning:free | Yes | Yes | 20 (account-shared) | 50 (1,000 w/ $10+ balance) | Not published | No (text only) | $0.05 / $0.16 (paid variant nvidia/nemotron-3.5-lightning) | OpenRouter Model Page |
| OpenRouter | nvidia/nemotron-3-ultra-550b-a55b:free | Yes | Yes | 20 (account-shared) | 50 (1,000 w/ $10+ balance) | Not published | No (text only) | $0.50 / $2.15 (paid variant nvidia/nemotron-3-ultra-550b-a55b) | OpenRouter Model Page |
| OpenRouter | nvidia/nemotron-3.5-super-vl:free | Yes | Yes | 20 (account-shared) | 50 (1,000 w/ $10+ balance) | Not published | Yes (text, image, PDF, video) | ~$0.03–$0.07 / ~$0.35–$0.50 (varies by upstream on nvidia/nemotron-3.5-super-vl) | OpenRouter Model Page |
| OpenRouter | google/gemma-4-31b-it:free | Yes | Yes | 20 (account-shared) | 50 (1,000 w/ $10+ balance) | Not published | Yes (text, image) | ~$0.10–$0.20 / ~$0.34–$0.40 (varies by upstream on google/gemma-4-31b-it) | OpenRouter Model Page |
| Groq | openai/gpt-oss-20b | Yes | Yes | 30 | 1,000 (200K TPD) | 8,000 | No (text only) | $0.17 / $0.36 | Groq Rate Limits / Models |
| Groq | openai/gpt-oss-120b | Yes | Yes | 30 | 1,000 (200K TPD) | 8,000 | No (text only) | $0.33 / $0.71 | Groq Rate Limits / Models |
| Groq | whisper-large-v3-turbo | Yes | Yes | 20 | 2,000 (28.8K audio sec/day) | – (7.2K audio sec/hr) | audio | $0.04 per hour | Groq Rate Limits / Models |
| Gemini | gemini-3.5-flash-lite | Yes | Yes | Project-specific (typically 15) | Project-specific (typically 500) | Project-specific (typically 250K) | Yes (text, image, video, audio, PDF) | $0.30 / $2.50 | Gemini 3.5 Flash-Lite Docs |
| Gemini | gemini-3.6-flash | Yes | Yes | Project-specific (typically 5) | Project-specific (typically 20) | Project-specific (typically 250K) | Yes (text, image, video, audio, PDF) | $0.75 / $3.75 (thru Dec 31, 2026) | Gemini 3.6 Flash Docs |
| Gemini | gemma-4-26b-a4b (exact API ID is gemma-4-26b-a4b-it; "D60 small tier" is not a Gemini API tier) | Partial (gemma-4-26b-a4b-it exists; "D60" not found) | Yes | Project-specific (typically 30) | Project-specific (typically 14.4K) | Project-specific (typically 16K) | Yes (text, image) | $0 (Free tier only on Gemini API) | Gemini Interactions Models / Gemma 4 Overview |
| Gemini | gemini-embedding-2 | Yes | Yes | Project-specific (typically 100) | Project-specific | Project-specific | Yes (text, image, video, audio, PDF) | $0.20 text / $0.45 image (input only) | Gemini Embedding 2 Docs |
| Cohere | rerank-v5.0-fast (trial key) | Yes | Yes (Trial key) | 10 | No daily cap (capped at 1,000 calls/month) | – | – (text / JSON) | $0.02 per 1M input tokens (Cohere switched v5 rerank to per-token pricing; v4 was $2.00 / 1K searches) | Cohere Rerank Docs / Rate Limits |
| Tavily | search (free/dev key — endpoint /search, no model ID) | Yes | Yes (Researcher plan) | 100 | No daily cap (capped at 1,000 credits/month; 1 credit/basic search) | – | | | |

---

## Table 2: Backup Options

Included because gemini-3.6-flash has a tight free RPD (~20/day), gemma-4-26b-a4b-it suffers from a tight 16K TPM cap, and OpenRouter's free pool shares a strict 50 RPD limit without a $10 top-up.

| Tier | Provider | Exact model id (as on the page) | Exists? | Free tier? | RPM | RPD | TPM | Takes images? | Paid price in / out per 1M | Source URL |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| Small (fast, text) | NVIDIA NIM | nvidia/nemotron-3.5-lightning-30b-a3b | Yes | Yes (Dev Program) | ~40 | No hard daily cap (rolling RPM) | Not published | No (text only) | $0.05–$0.07 / $0.16–$0.20 (via serverless partners) | NVIDIA NIM Model Card |
| Small (fast, text) | Groq | openai/gpt-oss-safeguard-20b | Yes | Yes | 3 | 1,000 (200K TPD) | 2,000 | No (text only) | $0.17 / $0.36 | Groq Rate Limits |
| Medium / Large (reasoning) | NVIDIA NIM | nvidia/nemotron-3-ultra-550b-a55b | Yes | Yes (Dev Program) | ~40 | No hard daily cap (rolling RPM) | Not published | No (text only) | $0.50 / $2.15 (via serverless partners) | NVIDIA NIM Model Card |
| Medium / Large (reasoning) | OpenRouter | openrouter/free (auto-routes across active free models) | Yes | Yes | 20 (account-shared) | 50 (1,000 w/ $10+ balance) | Not published | Yes (auto-filters if image sent) | $0 / $0 | OpenRouter Free Router |
| Vision (takes images) | Groq | qwen/qwen3.8-27b | Yes | Yes | 30 | 1,000 (200K TPD) | 8,000 | Yes (text, image) | $0.80 / $4.00 | Groq Qwen 3.8 27B Docs |
| Vision (takes images) | Gemini | gemini-3.1-flash-lite | Yes | Yes | Project-specific (typically 15) | Project-specific (typically 500) | Project-specific (typically 250K | | | |

---

## Table 3: Account-Wide Limits (The Real Blocker)

| Question | Answer | Source URL |
| :--- | :--- | :--- |
| OpenRouter :free daily cap with no credits bought (we think 50/day) | Confirmed: 50 requests per day across all :free models combined (resets daily). | OpenRouter Lowest-Cost Guide |
| OpenRouter daily cap after buying $10 credits (we think 1000/day) | Confirmed: 1,000 requests per day across all :free models once you have purchased at least $10 in credits (as long as your credit balance remains positive / non-negative; the $10 deposit itself does not expire). | OpenRouter Lowest-Cost Guide |
| Is the OpenRouter :free 20 RPM shared across all :free models? | Yes. It is enforced as a single account-wide openrouter_free_tier_per_minute bucket (20 RPM total across all :free model calls, not 20 RPM per model). Upstream providers may also enforce their own shared capacity limits. | OpenRouter Rate Limits Blog |
| Groq free tier: per-model or per-account limits? | Both / Hybrid: Quota thresholds (RPM, RPD, TPM, TPD) are defined per model (e.g., 1,000 RPD on gpt-oss-120b + separate 1,000 RPD on gpt-oss-20b), and usage is tracked at the organization/account level across all API keys in that org (creating multiple keys does not multiply limits). | Groq Rate Limits Docs |
| Gemini free tier: per-project or per-model limits? | Per-project, per-model: Rate limits are enforced per Google Cloud project (not per API key—multiple keys in one project share the same bucket) and tracked individually per model (GenerateRequestsPerDayPerProjectPerModel-FreeTier). RPD resets at midnight Pacific Time. | Gemini API Rate Limits Docs |

---

## Table 4: Explicitly Suggested Free Model by Google AI search

| Provider | Exact model id (as on the page) | Exists? | Free tier? | RPM | RPD | TPM | Takes images? | Paid price in / out per 1M | Source URL |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| Google AI Studio | gemini-3.5-flash-lite | Yes | Yes | Project-specific (typically 15) | Project-specific (typically 500) | Project-specific (typically 250K) | Yes (text, image, video, audio, PDF) | $0.30 / $2.50 | Gemini API Models Docs |
| Google AI Studio | gemma-4-26b-a4b-it | Yes | Yes | Project-specific (typically 30) | Project-specific (typically 14.4K) | Project-specific (typically 16K) | Yes (text, image) | $0 (Free tier only on Gemini API) | Gemini Interactions Models |
| Groq | openai/gpt-oss-120b | Yes | Yes | 30 | 1,000 (200K TPD) | 8,000 | No (text only) | $0.33 / $0.71 | Groq Rate Limits Docs |
| Groq | openai/gpt-oss-20b | Yes | Yes | 30 | 1,000 (200K TPD) | 8,000 | No (text only) | $0.17 / $0.36 | Groq Rate Limits Docs |
| Groq | qwen/qwen3.8-27b | Yes | Yes | 30 | 1,000 (200K TPD) | 8,000 | Yes (text, image) | $0.80 / $4.00 | Groq Rate Limits Docs |
| Groq | meta-llama/llama-4-scout-17b-16e-instruct | Deprecated / Not found on current free tier | No (Llama removed from free tier Aug 2026) | – | – | – | – | – | Groq Models Docs |
| Groq | moonshotai/kimi-k2-instruct | Deprecated / Not found on current free tier | No (removed from free tier) | – | – | – | – | – | Groq Models Docs |
| NVIDIA NIM | nvidia/nemotron-3-ultra-550b-a55b | Yes | Yes (Dev Program) | ~40 | No hard daily cap (rolling RPM) | Not published (1M context) | No (text only) | $0.50 / $2.15 (via serverless partners) | NVIDIA NIM Catalog |
| NVIDIA NIM | nvidia/nemotron-3.5-super-vl-120b-a12b | Yes | Yes (Dev Program) | ~40 | No hard daily cap (rolling RPM) | Not published | Yes (text, image, video) | ~$0.03–$0.07 / ~$0.35–$0.50 | NVIDIA NIM Catalog |
| Cloudflare Workers AI | @cf/meta/llama-3.3-70b-instruct-fp8-fast | Yes | Yes (10,000 Neurons/day pool) | ~300 (task default) | Neuron-capped (~26.7K in / ~204.8K out Neurons per 1M tokens) | Not published | No (text only) | $0.293 / $2.253 | Cloudflare Workers AI Pricing |
| Cloudflare Workers AI | @cf/mistralai/mistral-small-3.1-24b-instruct | Yes | Yes (10,000 Neurons/day pool) | ~300 (task default) | Neuron-capped (~31.9K in / ~50.5K out Neurons per 1M tokens) | Not published | Yes (text, image) | $0.351 / $0.555 | Cloudflare Workers AI Pricing |
| Cloudflare Workers AI | @cf/deepseek-ai/deepseek-v4.1-flash-1017 | Yes | Yes (10,000 Neurons/day pool) | ~300 (task default) | Neuron-capped (~27.3K in / ~109.1K out Neurons per 1M tokens) | Not published | No (text only) | $0.300 / $1.200 | Cloudflare Workers AI Pricing |
| ModelScope | Qwen/Qwen3.5-27B | Yes | Yes (requires phone / real-name verification) | Not published | 2,000 account-wide (≤500 per model) | Not published | No (text only) | $0 (Free inference endpoint) | ModelScope Qwen3.5-35B-A3B |
| ModelScope | Qwen/Qwen3.5-35B-A3B | Yes | Yes (requires phone / real-name verification) | Not published | 2,000 account-wide (≤500 per model) | Not published | No (text only) | $0 (Free inference endpoint) | ModelScope Qwen3.5-35B-A3B |
| OpenRouter | openrouter/free | Yes | Yes | 20 (account-shared) | 50 (1,000 w/ $10+ balance) | Not published | Yes (auto-routes if image sent) | $0 / $0 | OpenRouter Free Router |
