"""[3] Planner: TaskProfile + app profile + budget -> Plan (the model/tool graph).

Pure function, no I/O: same input -> same plan. Plans use approved node types
only (§2.7). Every node and the budget carry a plain-English reason.

Graph shape:  [tool / retrieve / vision / doc_read]  (in parallel, if needed)
                  -> generate(tier, skill) -> [verify] -> check

- Tier: from `complexity_score` and the config cut-offs (D14), unless the
  offline routing table (T-06.08) has an entry for this task + score.
- Node types (and tools) the executor can't run yet (e.g. `tool:web_search`
  before T-02.02) are skipped, with a reason, so the plan always runs.
- Budget: the caller's, else Auto mode (difficulty, x risk multiplier).
  Fields the caller leaves out come from Auto. Either way the app's cost cap
  and latency target bound it (T-05.01).
- App safety level "child" (T-05.01, `apply_app_profile`): every answer is
  verified, and a risky question starts on the large model.
"""

from collections.abc import Iterable
from typing import Literal, Protocol

from neuroroute.config import AppConfig, AppProfile, Tier
from neuroroute.pipeline.types import BudgetIn, Plan, PlanBudget, PlanNode, TaskProfile

# Nodes an escalation can add on top of what the profile asks for.
Extra = Literal["retrieve", "verify", "web_search"]


class RoutingTable(Protocol):
    """Learned task x complexity -> cheapest good tier (T-06.08). None = no entry."""

    def lookup(self, task: str, complexity_score: float) -> tuple[Tier, str] | None: ...


KB_LOOKUP_TASKS = {"qa"}


def apply_app_profile(profile: TaskProfile, app: AppProfile) -> TaskProfile:
    """App rules that change the task profile itself (before planning)."""
    update: dict = {}
    reasons = list(profile.reasons)
    if app.safety_level == "child" and not profile.needs_verification:
        update["needs_verification"] = True
        reasons.append(f"{app.name}: safety level child → verify every answer")
    plain = not (profile.needs_doc or profile.needs_vision or profile.needs_audio)
    if (
        app.knowledge_base
        and profile.task in KB_LOOKUP_TASKS
        and plain
        and not profile.needs_retrieval
        and not profile.kb_lookup
        and not profile.self_contained  # D69: maths word problem
    ):
        update["kb_lookup"] = True
        reasons.append(f"{app.name} has a knowledge base → look there first (used if relevant)")
    if not update:
        return profile
    return profile.model_copy(update={**update, "reasons": reasons})


class Planner:
    def __init__(
        self,
        config: AppConfig,
        available: Iterable[str] | None = None,
        routing_table: RoutingTable | None = None,
    ):
        """`available` = node types the executor has handlers for (default: all)."""
        self._config = config
        self._available = set(available) if available is not None else None
        self._table = routing_table

    def plan(self, profile: TaskProfile, app: AppProfile, budget: BudgetIn | None) -> Plan:
        tier, tier_reason = self._tier(profile)
        if app.safety_level == "child" and profile.risk == "high" and tier != "large":
            tier_reason += f"; {app.name}: child safety + risk=high → large model"
            tier = "large"
        plan_budget, budget_reasons = self._budget(profile, app, budget)
        return self._assemble(profile, tier, tier_reason, set(), plan_budget, budget_reasons)

    def escalate(
        self,
        profile: TaskProfile,
        previous: Plan,
        tier: Tier,
        extras: set[Extra],
        reason: str,
    ) -> Plan:
        """A stronger plan for the same request (controller re-plan). Keeps the
        request's budget; `extras` adds nodes the profile alone didn't ask for."""
        return self._assemble(profile, tier, reason, extras, previous.budget, [])

    def can_run(self, node_type: str) -> bool:
        """True if the executor has a handler for this node type
        (tools: "tool:<name>", e.g. "tool:calculator")."""
        return self._available is None or node_type in self._available

    def _missing(self, node: PlanNode) -> str | None:
        """What the executor lacks to run this node, or None if it can run it."""
        if not self.can_run(node.type):
            return node.type
        if node.type == "tool" and not self.can_run(f"tool:{node.tool}"):
            return f"tool:{node.tool}"
        return None

    def _assemble(
        self,
        profile: TaskProfile,
        tier: Tier,
        tier_reason: str,
        extras: set[Extra],
        budget: PlanBudget,
        budget_reasons: list[str],
    ) -> Plan:
        reasons: list[str] = []
        nodes: list[PlanNode] = []

        # -- input nodes that run before generate (in parallel)
        wanted: list[PlanNode] = []
        tool = profile.needs_tool
        if tool != "none":
            why = f"needs_tool={tool} → {tool} tool"
            wanted.append(PlanNode(id="tool", type="tool", tool=tool, reason=why))
        if "web_search" in extras and tool != "web_search":  # added beside the profile's tool
            why = "escalation: verifier wants evidence → web_search tool"
            wanted.append(PlanNode(id="web_search", type="tool", tool="web_search", reason=why))
        if profile.needs_retrieval or "retrieve" in extras:
            why = "needs app content → retrieve"
            if "retrieve" in extras and not profile.needs_retrieval:
                why = "escalation: add retrieval"
            wanted.append(PlanNode(id="retrieve", type="retrieve", reason=why))
        elif profile.kb_lookup:
            why = "app has a knowledge base → look there first (docs used only if relevant)"
            wanted.append(PlanNode(id="retrieve", type="retrieve", optional=True, reason=why))
        if profile.needs_vision:
            wanted.append(PlanNode(id="vision", type="vision", reason="image given → vision"))
        if profile.needs_doc:
            wanted.append(PlanNode(id="doc_read", type="doc_read", reason="document → doc_read"))
        for node in wanted:
            missing = self._missing(node)
            if missing is None:
                nodes.append(node)
            else:
                reasons.append(f"{node.reason}: '{missing}' not built yet → skipped")

        # -- generate
        skill = "general"
        if profile.task == "code" and any(m.skill == "code" for m in self._config.models):
            skill = "code"
            tier_reason += "; code task → skill=code"
        gen = PlanNode(
            id="generate",
            type="generate",
            tier=tier,
            skill=skill,
            deps=[n.id for n in nodes],
            reason=tier_reason,
        )
        nodes.append(gen)

        # -- verify (risky answers get graded by a strong model, D8)
        check_deps = [gen.id]
        if profile.needs_verification or "verify" in extras:
            why = f"risk={profile.risk} → strong model from the other family grades it"
            if not profile.needs_verification:
                why = "escalation: strong model from the other family grades it"
            verify = PlanNode(id="verify", type="verify", tier="large", deps=[gen.id], reason=why)
            if self.can_run("verify"):
                nodes.append(verify)
                check_deps.append(verify.id)
            else:
                reasons.append(f"{verify.reason}: 'verify' not built yet → skipped")

        nodes.append(PlanNode(id="check", type="check", deps=check_deps, reason="score the answer"))

        summary = " → ".join(f"{n.type}({n.tier})" if n.tier else n.type for n in nodes)
        return Plan(
            nodes=nodes,
            budget=budget,
            reasons=[f"plan: {summary}", *reasons, *budget_reasons],
        )

    def _tier(self, profile: TaskProfile) -> tuple[Tier, str]:
        if self._table is not None:
            hit = self._table.lookup(profile.task, profile.complexity_score)
            if hit is not None:
                tier, why = hit
                return tier, f"routing table: {why} → {tier}"
        cut = self._config.complexity_cutoffs
        score = profile.complexity_score
        if score >= cut.large:
            return "large", f"complexity {score:.2f} ≥ {cut.large} → large model"
        if score >= cut.medium:
            return "medium", f"complexity {score:.2f} ≥ {cut.medium} → medium model"
        return "small", f"complexity {score:.2f} < {cut.medium} → small model"

    def _budget(
        self, profile: TaskProfile, app: AppProfile, given: BudgetIn | None
    ) -> tuple[PlanBudget, list[str]]:
        auto = self._config.auto_budget
        base = getattr(auto, profile.difficulty)
        cost, ms = base.max_cost_usd, base.max_ms
        why = f"Auto ({profile.difficulty}"
        if profile.risk == "high":
            cost *= auto.high_risk_multiplier
            ms = round(ms * auto.high_risk_multiplier)
            why += f", risk=high ×{auto.high_risk_multiplier:g}"
        why += ")"
        given = given or BudgetIn()
        cost_why = ms_why = why
        if given.max_cost_usd is not None:
            cost, cost_why = given.max_cost_usd, "from caller"
        if given.max_ms is not None:
            ms, ms_why = given.max_ms, "from caller"
        # App caps are a safety net for Auto and caller budgets alike.
        if cost > app.cost_cap_usd:
            cost = app.cost_cap_usd
            cost_why += f", capped by {app.name} cost cap"
        if ms > app.latency_target_ms:
            ms = app.latency_target_ms
            ms_why += f", capped by {app.name} latency target"
        reasons = [
            f"budget: max ${cost:g} — {cost_why}",
            f"budget: max {ms} ms — {ms_why}",
            f"budget: max {auto.max_steps} steps",
        ]
        return PlanBudget(max_cost_usd=cost, max_ms=ms, max_steps=auto.max_steps), reasons
