// Shapes of the `/v1/infer/stream` SSE payloads (backend `pipeline/types.py`, T-01.08).
// Only the fields the UI reads are typed; the rest pass through as unknown.

export type AppUsed = {
  app_id: string;
  name: string;
  quality_bar: number;
  cost_cap_usd: number;
  latency_target_ms: number;
  safety_level: string;
};

export type Normalized = {
  app_id: string;
  text: string;
  input_types: string[];
  length: number;
  lang: string;
  has_pii: boolean;
};

export type Profile = {
  task: string;
  complexity_score: number;
  difficulty: string;
  risk: string;
  needs_verification: boolean;
  needs_retrieval: boolean;
  needs_tool: string;
  estimator_confidence: number;
  reasons: string[];
};

export type PlanNode = {
  id: string;
  type: string;
  tier?: string | null;
  skill?: string;
  tool?: string | null;
  deps: string[];
  optional?: boolean;
  reason?: string;
};

export type Plan = {
  nodes: PlanNode[];
  budget: { max_cost_usd: number; max_ms: number; max_steps: number };
  reasons: string[];
};

export type NodeStart = PlanNode & { plan_index: number };

export type Step = {
  plan_index: number;
  node_id: string;
  type: string;
  output?: unknown;
  tokens_in: number;
  tokens_out: number;
  cost_usd_est: number;
  ms: number;
  provider?: string | null;
  model_id?: string | null;
  error?: string | null;
};

export type Confidence = {
  score: number;
  signals: Record<string, number>;
  failed_signal: string | null;
  threshold: number;
  passed: boolean;
};

export type Escalation = {
  from_plan: number;
  to_plan: number;
  failed_signal: string | null;
  reason: string;
};

export type Source = {
  n: number;
  kind: "doc" | "web";
  title: string;
  url?: string;
  snippet?: string;
  cited?: boolean;
  section?: string;
  source?: string;
};

export type FinalResponse = {
  request_id: string;
  answer: string;
  confidence: number;
  low_confidence: boolean;
  confidence_note?: string;
  sources: Source[];
  trace: {
    stop?: { kind?: string; reason?: string };
    totals: { cost_usd_est: number; ms: number; tokens: { in: number; out: number } };
    [k: string]: unknown;
  };
};

export type ErrorPayload = { detail: unknown; request_id?: string };
