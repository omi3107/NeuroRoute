// Fake /v1/infer/stream for dev and tests: no backend, no model quota (D25).
// Turn on in dev with VITE_MOCK=1. The question picks the scenario:
//   contains "error" -> error event, "drop" -> stream cut mid-way,
//   "escalate" / "dose" / "medicine" -> low confidence + escalation, else a normal answer.

type Frame = [event: string, data: unknown];

const plan = (tier: string, verify = false) => ({
  nodes: [
    { id: "generate", type: "generate", tier, skill: "general", deps: [], reason: `${tier} model fits` },
    ...(verify ? [{ id: "verify", type: "verify", tier: "large", deps: ["generate"], reason: "risky: second opinion" }] : []),
    { id: "check", type: "check", deps: [verify ? "verify" : "generate"], reason: "confidence check" },
  ],
  budget: { max_cost_usd: 0.01, max_ms: 20000, max_steps: 6 },
  reasons: [`start with the ${tier} tier`],
});

const step = (plan_index: number, node_id: string, type: string, cost: number, ms: number, model = "fake-model") => ({
  plan_index,
  node_id,
  type,
  tokens_in: 120,
  tokens_out: 80,
  cost_usd_est: cost,
  ms,
  provider: "fake",
  model_id: model,
  error: null,
});

/** Mock escalation costs this much more; a custom budget below it budget-stops instead. */
export const MOCK_ESCALATION_COST = 0.0002;

export function scenario(question: string, appId = "support_bot", budget?: { max_cost_usd?: number }): Frame[] | "http500" {
  const q = question.toLowerCase();
  if (q.includes("http500")) return "http500";
  const head: Frame[] = [
    ["app", { app_id: appId, name: appId, quality_bar: 0.7, cost_cap_usd: 0.01, latency_target_ms: 4000, safety_level: "normal" }],
    ["normalized", { app_id: appId, text: question, input_types: ["text"], length: question.length, lang: "en", has_pii: false }],
    ["profile", { task: "qa", complexity_score: 0.3, difficulty: "easy", risk: "low", needs_verification: false, needs_retrieval: false, needs_tool: "none", estimator_confidence: 0.9, reasons: ["short factual question"] }],
    ["plan", plan("small")],
    ["node_start", { plan_index: 0, id: "generate", type: "generate", tier: "small", deps: [] }],
  ];
  if (q.includes("error")) {
    return [...head, ["error", { request_id: "req_mock_err", detail: ["small: provider timeout", "fallback: rate limited"] }]];
  }
  if (q.includes("drop")) return head; // no final, no error: the connection "dropped"
  const escalate = /escalate|dose|medicine|share my account|breaker/.test(q);
  const budgetStop = escalate && budget?.max_cost_usd !== undefined && budget.max_cost_usd < MOCK_ESCALATION_COST;
  const cites = /refund|policy|attached-document/.test(q);
  const final = (answer: string, conf: number, low: boolean) => ({
    request_id: "req_mock_1",
    answer: cites
      ? "Refunds go back to the original card within 5–7 business days [1]. Duplicate charges are reversed automatically after review [1, 2]. Ref [2024] is not a source."
      : q.includes("attached-image")
        ? "In the photo: a 230 V breaker panel with the main switch ON. Switch it off before opening."
        : answer,
    confidence: conf,
    low_confidence: low,
    sources: cites ? MOCK_SOURCES : [],
    trace: { stop: escalate ? { kind: "stop", reason: "best answer kept after 2 plans (still below pass mark)" } : { kind: "stop", reason: "confidence passed" }, totals: { cost_usd_est: escalate ? 0.00022 : 0.00002, ms: escalate ? 5200 : 1400, tokens: { in: 240, out: 160 } } },
  });
  const first: Frame[] = [
    ...head,
    ["node_end", step(0, "generate", "generate", 0.00002, 900)],
    ["node_start", { plan_index: 0, id: "check", type: "check", deps: ["generate"] }],
    ["node_end", step(0, "check", "check", 0, 5)],
  ];
  if (!escalate) {
    return [
      ...first,
      ["confidence", { score: 0.86, signals: { self_consistency: 0.86 }, failed_signal: null, threshold: 0.7, passed: true }],
      ["final", final("You can reset your password from Settings → Account → Reset password. A link is emailed to you.", 0.86, false)],
    ];
  }
  const lowConf: Frame = ["confidence", { score: 0.41, signals: { disagreement: 0.41 }, failed_signal: "disagreement", threshold: 0.8, passed: false }];
  if (budgetStop) {
    const f = final("Please follow the label or ask a pharmacist. (Best answer within your budget.)", 0.41, true);
    f.trace = { stop: { kind: "budget_stop", reason: `spent $0.000020 of $${budget!.max_cost_usd} budget; escalating would cost more → stop` }, totals: { cost_usd_est: 0.00002, ms: 1400, tokens: { in: 240, out: 160 } } };
    return [...first, lowConf, ["final", f]];
  }
  return [
    ...first,
    ["confidence", { score: 0.41, signals: { disagreement: 0.41 }, failed_signal: "disagreement", threshold: 0.8, passed: false }],
    ["escalate", { from_plan: 0, to_plan: 1, failed_signal: "disagreement", reason: "two answers disagreed: retry on the large tier with a verifier" }],
    ["plan", plan("large", true)],
    ["node_start", { plan_index: 1, id: "generate", type: "generate", tier: "large", deps: [] }],
    ["node_end", step(1, "generate", "generate", 0.0001, 2100, "fake-large")],
    ["node_start", { plan_index: 1, id: "verify", type: "verify", tier: "large", deps: ["generate"] }],
    ["node_end", step(1, "verify", "verify", 0.0001, 1600, "fake-verifier")],
    ["node_start", { plan_index: 1, id: "check", type: "check", deps: ["verify"] }],
    ["node_end", step(1, "check", "check", 0, 5)],
    ["confidence", { score: 0.62, signals: { verifier: 0.62 }, failed_signal: "verifier_low", threshold: 0.8, passed: false }],
    ["final", final("Please follow the dose on the label or ask a pharmacist. I can't give a personal dose.", 0.62, true)],
  ];
}

export const MOCK_SOURCES = [
  { n: 1, kind: "doc", title: "Billing & refunds", section: "Refund timing", source: "support_bot/billing.md", snippet: "Approved refunds are returned to the original payment method within 5-7 business days.", cited: true },
  { n: 2, kind: "web", title: "Card network dispute rules", url: "https://example.com/disputes", snippet: "Duplicate authorisations are usually released by the issuing bank.", cited: true },
];

export function frame(event: string, data: unknown, id: number): string {
  return `id: ${id}\nevent: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
}

/** A fetch() look-alike that streams a scenario, one frame every `stepMs`. */
export function mockFetch(stepMs = 350, firstByteMs = 600): typeof fetch {
  return (async (_url: RequestInfo | URL, init?: RequestInit) => {
    const body = JSON.parse(String(init?.body ?? "{}")) as { text?: string; app_id?: string; budget?: { max_cost_usd?: number }; image?: unknown; audio?: unknown; document?: unknown };
    const tag = body.image ? " attached-image" : body.document ? " attached-document" : body.audio ? " attached-audio" : "";
    const frames = scenario((body.text ?? "") + tag, body.app_id, body.budget);
    if (frames === "http500") {
      return new Response(JSON.stringify({ detail: "mock server error" }), { status: 500 });
    }
    const enc = new TextEncoder();
    const signal = init?.signal;
    const stream = new ReadableStream<Uint8Array>({
      async start(ctrl) {
        const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
        await wait(firstByteMs);
        for (let i = 0; i < frames.length; i++) {
          if (signal?.aborted) return ctrl.error(new DOMException("aborted", "AbortError"));
          ctrl.enqueue(enc.encode(frame(frames[i][0], frames[i][1], i + 1)));
          await wait(stepMs);
        }
        ctrl.close();
      },
    });
    return new Response(stream, { status: 200, headers: { "Content-Type": "text/event-stream" } });
  }) as typeof fetch;
}
