from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from typing import Any, Mapping, Sequence

from .. import catalog, path_alignment as PA
from .. import memory as agent_memory
from .runtime import (MODEL, REASONING_EFFORT, AgentInvocation, Runner,
                      invoke)


FEEDBACK_READY, PROPOSED, NO_CHANGE = "FEEDBACK_READY", "PROPOSED", "NO_CHANGE"


@dataclass(frozen=True)
class RefinementAgentConfig:
    

    model: str = MODEL
    effort: str = REASONING_EFFORT
    max_proposals: int = 3

    grid_cap: int = 50


def currency() -> str:
    
    from .. import market
    return str(market.active().get("currency") or "KRW")


def _catalog_names(catalog_context: Mapping[str, Any]) -> set[str]:
    return {
        str(item.get("name"))
        for item in catalog_context.get("features") or []
        if isinstance(item, Mapping) and item.get("name")
    }


def _walk(value: Any):
    yield value
    if isinstance(value, Mapping):
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)


def _threshold_targets(expression: Mapping[str, Any]) -> set[str]:
    
    return {
        str(node["input"]["primitive_id"])
        for node in _walk(expression)
        if isinstance(node, Mapping) and node.get("op") in {"compare", "crossover"}
        and isinstance(node.get("input"), Mapping)
        and node["input"].get("op") == "primitive"
    }


def _feature_names(expression: Mapping[str, Any]) -> set[str]:
    return {
        str(node["primitive_id"])
        for node in _walk(expression)
        if isinstance(node, Mapping) and node.get("op") == "primitive"
    }


def _unresolved_names(expression: Mapping[str, Any]) -> set[str]:
    return {
        value.removeprefix(catalog.UNRESOLVED_PREFIX)
        for value in _walk(expression)
        if isinstance(value, str) and value.startswith(catalog.UNRESOLVED_PREFIX)
    }


DIGEST_TOP_K = 8


def contrast_gap(contrast: Mapping[str, Any]) -> float | None:
    
    loss, win = contrast.get("nonpositive_median"), contrast.get("profitable_median")
    if loss is None or win is None:
        return None
    return abs(float(win) - float(loss)) / (abs(float(win)) + abs(float(loss)) + 1e-12)


def bin_spread(bins: Sequence[Mapping[str, Any]]) -> float:
    nets = [float(b["net_pnl_krw"]) for b in bins]
    return (max(nets) - min(nets)) if nets else 0.0


def bin_monotone(bins: Sequence[Mapping[str, Any]]) -> float | None:
    
    nets = [float(b["net_pnl_krw"]) for b in bins]
    n = len(nets)
    if n < 3:
        return None
    order = sorted(range(n), key=lambda i: nets[i])
    rank = [0] * n
    for r, i in enumerate(order):
        rank[i] = r
    d2 = sum((rank[i] - i) ** 2 for i in range(n))
    return 1.0 - 6.0 * d2 / (n * (n * n - 1))


def ranked_features(loss_profile: Mapping[str, Any]) -> list[dict[str, Any]]:
    
    contrasts = {c["feature"]: c for c in loss_profile.get("entry_feature_contrasts") or []
                 if contrast_gap(c) is not None}
    bins = {b["feature"]: b["bins"] for b in loss_profile.get("feature_quantile_bins") or []}
    rows = []
    for feature, contrast in contrasts.items():
        b = bins.get(feature) or []
        rows.append({"feature": feature, "contrast": contrast, "bins": b,
                     "spread": bin_spread(b) if b else None,
                     "monotone": bin_monotone(b) if b else None})
    if any(r["spread"] is not None for r in rows):
        rows.sort(key=lambda r: (r["spread"] or 0.0), reverse=True)
    else:
        rows.sort(key=lambda r: contrast_gap(r["contrast"]), reverse=True)
    return rows


def ledger_digest(loss_profile: Mapping[str, Any]) -> str:
    
    d = loss_profile.get("decision_summary") or {}
    obs = loss_profile.get("path_observation") or {}
    post = (loss_profile.get("post_entry_feature_changes") or {}).get("changes") or []
    rows = ranked_features(loss_profile)
    lines = ["# Loss-ledger digest (read this first; every ranking below is computed from the ledger)", ""]
    if d:
        lines.append(f"Decisions: {d.get('rows')} rows, {d.get('filled')} filled, {d.get('loss_or_flat_filled')} "
                     f"loss-or-flat, {d.get('profitable_filled')} profitable, {d.get('unfilled')} unfilled.")
    if loss_profile.get("diagnostic_cohort_counts"):
        lines.append("Cohorts: " + " · ".join(f"{k} {v}" for k, v in loss_profile["diagnostic_cohort_counts"].items()) + ".")
    if obs:
        lines.append("Path observation: " + ", ".join(
            f"{k}={v if v is not None else 'not measurable'}" for k, v in obs.items()) + ".")
    if post:
        lines.append("Post-entry change of the parent's own features (mean over 30s after fill; not an entry condition): "
                     + ", ".join(f"{c['feature']} {float(c['mean_change']):+.4g}" for c in post) + ".")
    with_bins = [r for r in rows if r["bins"]]
    if with_bins:
        lines += ["", "Entry-time features ranked by how much the net differs across 5 equal bins of the feature's "
                      f"value at entry (bin 1 = lowest values, bin 5 = highest). Each cell: fills / net {currency()} / win share. "
                      "monotone = rank correlation between bin and net (+1 higher is better, −1 lower is better):"]
        for i, r in enumerate(with_bins[:DIGEST_TOP_K], 1):
            cells = " | ".join(f"b{b['bin']} {b['fills']}/{b['net_pnl_krw']:+,.0f}/{(b['win_share'] or 0.0):.0%}"
                               for b in r["bins"])
            lines.append(f" {i}. {r['feature']:<30s} spread {r['spread']:,.0f} {currency()}   monotone {r['monotone']:+.1f}")
            lines.append(f"    {cells}")
        rest = with_bins[DIGEST_TOP_K:]
        if rest:
            lines.append(f"The remaining {len(rest)} features separate the net less than every feature above and should "
                         "not be cited as a difference: " + ", ".join(r["feature"] for r in rest) + ".")
    elif rows:
        lines += ["", "Entry-time features ranked by how differently they sit in losing vs profitable fills",
                  "(gap = |win − loss| / (|win| + |loss|) on medians; 1.00 means opposite sign or one side zero):"]
        for i, r in enumerate(rows[:DIGEST_TOP_K], 1):
            c = r["contrast"]
            lines.append(f" {i}. {c['feature']:<34s} loss {float(c['nonpositive_median']):+.4g}   "
                         f"win {float(c['profitable_median']):+.4g}   gap {contrast_gap(c):.2f}   "
                         f"(n {c.get('nonpositive_observations')} / {c.get('profitable_observations')})")
        rest = rows[DIGEST_TOP_K:]
        if rest:
            lines.append(f"The remaining {len(rest)} features differ less than every feature above and should not "
                         "be cited as a difference: " + ", ".join(r["feature"] for r in rest) + ".")
    else:
        lines.append("Entry-feature contrasts: none available.")
    exits = loss_profile.get("exit_reason_breakdown") or []
    if exits:
        lines += ["", "How the fills exited (the exit is fixed; an entry condition cannot change it, but this says which "
                      "loss an entry condition would have to avoid). Sorted worst first:"]
        for e in exits:
            share = f"{e['loss_share']:.0%} of all loss" if e.get("loss_share") is not None else "no loss"
            lines.append(f" {e['exit_reason']:<24s} {e['fills']} fills   net {e['net_pnl_krw']:+,.0f} {currency()}   "
                         f"{share}   win share {e['win_share']:.0%}")
    overlap = loss_profile.get("parent_overlap")
    if isinstance(overlap, Mapping) and "kept" in overlap:
        k, dr, nw = overlap["kept"], overlap["dropped"], overlap["new"]
        per = lambda part: (part["net_pnl_krw"] / part["fills"]) if part["fills"] else 0.0
        lines += ["", "Previous round check. The current entry expression was itself a refinement; matching its fills "
                      "against its parent's fills by (symbol, date, entry tick):",
                  f" kept   {k['fills']} of the parent's {overlap['parent_fills']} fills   net {k['net_pnl_krw']:+,.0f} {currency()}   "
                  f"({per(k):+,.0f} per fill)",
                  f" dropped {dr['fills']} parent fills   net {dr['net_pnl_krw']:+,.0f} {currency()}   ({per(dr):+,.0f} per fill)",
                  f" new    {nw['fills']} fills the parent did not take   net {nw['net_pnl_krw']:+,.0f} {currency()}",
                  " If dropped fills lost far more per fill than kept ones, the refinement selected losses out. If per-fill "
                  "nets are similar, it only reduced trading, which is the rival explanation."]
    return "\n".join(lines) + "\n"


def feedback_prompt(loss_profile: Mapping[str, Any], current_contract: Mapping[str, Any], *,
                    catalog_context: Mapping[str, Any],
                    parent_alignment: Mapping[str, Any] | None = None) -> str:
    
    schema = {
        "state": "FEEDBACK_READY | NO_CHANGE",
        "observation": "Differences directly observed in the loss ledger",
        "loss_mechanism": "Candidate mechanism explaining the observation",
        "rival_explanation": "Competing explanation, such as simply reducing trade count",
        "prediction": "Expected result in the next evaluation if the candidate mechanism is correct",
        "evidence_features": ["catalog feature name"],
    }
    return f"""# Role

Read a Discovery loss ledger and write natural-language feedback for entry refinement.
Do not write or select an entry formula in this step.

{ledger_digest(loss_profile)}
# Rules

- Separate the observed pattern, candidate mechanism, rival explanation, and prediction.
- Use only entry-time features present in the injected Catalog.
- Do not name a numeric threshold, comparator, formula, or exit change.
- `post_entry_feature_changes` explains a path after entry; it cannot become an entry condition.
- The primary result is {catalog.FEE_BPS:g}bp-inclusive total net. A smaller loss caused only by fewer decisions
  is a rival explanation, not evidence that the mechanism improved.
- `path_observation` reports what the ledger actually showed on the six prediction fields. Name which of
  them your observation rests on.
- Capturing the spread is a legitimate mechanism, not a defect. So is landing on a few symbol-days,
  as long as the same expression was applied identically to every symbol. Neither is evidence
  against the hypothesis.
- The parent's own path prediction and whether each field held is given below. Where it did not
  hold, explain that first. A new direction that ignores a failed prediction is not an observation.
- Return `NO_CHANGE` when the ledger does not support a distinct, testable refinement direction.

# Output JSON schema

{json.dumps(schema, ensure_ascii=False, indent=1)}

# Current entry contract

{json.dumps(dict(current_contract), ensure_ascii=False, indent=1)}

# Parent path prediction and whether it held

{json.dumps(dict(parent_alignment) if parent_alignment else
            {"state": "NO_PREDICTION_ON_PARENT"}, ensure_ascii=False, indent=1)}

# Injected Catalog

{json.dumps(dict(catalog_context), ensure_ascii=False, indent=1)}
"""


def hypothesis_prompt(feedback: Mapping[str, Any], current_contract: Mapping[str, Any], *,
                      catalog_context: Mapping[str, Any],
                      config: RefinementAgentConfig, memory_text: str = "",
                      loss_profile: Mapping[str, Any] | None = None) -> str:
    
    memory_block = agent_memory.prompt_block(memory_text)
    digest_block = (ledger_digest(loss_profile) + "\n") if loss_profile else ""
    schema = {
        "state": "PROPOSED | NO_CHANGE",
        "proposals": [{
            "hypothesis": "feedback testable entry hypothesis derived from",
            "mechanism": "Why this entry-time state could reduce losses",
            "rival_explanation": "Competing explanation, such as fewer trades",
            "path_prediction": {name: " | ".join(values) for name, values in PA.FIELDS.items()},
            "evidence_features": ["Catalog feature"],
            "entry_expression": {"op": "any valid injected Catalog expression tree"},
            "parameters": [{"name": "new_unresolved_name", "kind": "rolling_quantile or literal",
                            "values": [0.6, 0.75, 0.9]}],
        }],
    }
    grids = dict(current_contract.get("parameter_grids") or {})
    inherited = ", ".join(f"{name} ({len(values)} values)" for name, values in grids.items()) or "none"
    floor_cells = len(grids.get("activity_floor") or [1])
    own_cap = max(1, int(config.grid_cap) // floor_cells)
    return f"""# Role

Turn the frozen natural-language feedback into complete executable LONG entry hypotheses.
Each proposal replaces the complete current entry expression.

# Rules

- Create at most {config.max_proposals} materially different proposals.
- You may freely compose any injected operator, causal Catalog feature, raw causal input,
  comparator, fixed numeric value, rolling window, persistence, sequence, z-score, AND, or OR.
- `entry_expression` must be a complete boolean/event expression, not a patch or guard list.
- Thresholds are searched, not guessed. Write a threshold as `UNRESOLVED:<name>` and declare `<name>`
  in `parameters` with a small grid of `values`. `kind: rolling_quantile` (values in [0, 1)) is bound
  from the preceding 100 observations of the same symbol within each daily input, excluding the
  current observation; `kind: literal` is used as-is. Existing names may be copied from the current
  expression and then keep their inherited grid: {inherited}. Redeclaring an existing name replaces
  its grid. Every `UNRESOLVED` in the expression must be inherited or declared, and every declared
  name must be used.
- The search runs the whole grid. The product of candidate value counts for the parameters you
  use (copied or declared) must stay ≤ {own_cap}. The framework does not attach a spread threshold.
  Use spread features only when your proposed entry expression calls for them.
- A plain number is accepted only when the compared value is a raw Catalog feature or is wrapped in
  `rolling_zscore`; prefer a declared grid even there. A value you derive otherwise (ratio,
  difference, rolling_mean, ...) cannot take a plain number: use a `rolling_quantile` parameter.
- The ledger digest's 5-bin table says where the net sits along each feature. Put the grid where the
  net turned positive, not at round numbers.
- Do not change LONG side, exit, fee, queue model, dates, symbols, or decision accounting.
- A separate exact canonical replay evaluates every proposal. It does not require a decision floor
  or improvement over the current parent.
- A raw threshold on a feature means the same must be numeric right for every symbol, and symbols
  differ by orders of magnitude. The injected operator list is the whole vocabulary.
  Check `observed` for the range before writing any number.
- Every proposal must carry `path_prediction`: what the ledger will show if this proposal is
  right. Same six prediction fields and same allowed values as the parent prediction above. It is checked
  mechanically after the replay.
  Three fields describe the trade (bid_move_bps, fill_slippage_bps, loss_kind); three compare
  the decisions that filled against the ones that did not (fill_rate, fill_spread_selection,
  fill_opportunity_selection). Waiting-time movement and median-group comparisons use a
  {PA.MOVE_DEAD_ZONE_BPS:g} bps tie band. Mean post-fill bid movement instead uses zero and the
  {PA.ledger.FEE_BPS:g} bps reference cost: negative is NEGATIVE, zero is NEUTRAL, positive up to
  that cost is POSITIVE_UNDER_COST, and above it is POSITIVE_OVER_COST.
  No answer is preferred or penalised. On fill_spread_selection say what you actually expect;
  fills usually land in narrower books than misses. NEUTRAL and SAME describe the specified
  numerical ranges, not missing expectations.
- Return `NO_CHANGE` with an empty proposal list if the feedback does not support a formula.
- If a memory of earlier runs is given below, it is evidence about what moved the price after the
  fill on other dates. Use it; do not copy an expression from it.

# Output JSON schema

{json.dumps(schema, ensure_ascii=False, indent=1)}

# Frozen natural-language feedback

{json.dumps(dict(feedback), ensure_ascii=False, indent=1)}

{digest_block}# Current entry contract

{json.dumps(dict(current_contract), ensure_ascii=False, indent=1)}

{memory_block}# Injected Catalog and expression DSL

{json.dumps(dict(catalog_context), ensure_ascii=False, indent=1)}
"""


def _text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def validate_feedback(output: Mapping[str, Any], *,
                      catalog_context: Mapping[str, Any]) -> dict[str, Any]:
    problems: list[str] = []
    state = output.get("state")
    if state not in (FEEDBACK_READY, NO_CHANGE):
        problems.append("feedback state must be FEEDBACK_READY or NO_CHANGE")
    for key in ("observation", "loss_mechanism", "rival_explanation", "prediction"):
        if not _text(output.get(key)):
            problems.append(f"{key} is empty")
    features = output.get("evidence_features")
    allowed = _catalog_names(catalog_context)
    if state == FEEDBACK_READY and (not isinstance(features, list) or not features):
        problems.append("evidence_features is empty")
    elif isinstance(features, list) and any(str(feature) not in allowed for feature in features):
        problems.append("evidence_features contains features outside the Catalog")
    return {"ok": not problems, "problems": problems}


def validate_hypotheses(output: Mapping[str, Any], *, catalog_context: Mapping[str, Any],
                        current_contract: Mapping[str, Any],
                        config: RefinementAgentConfig) -> dict[str, Any]:
    problems: list[str] = []
    state = output.get("state")
    if state not in (PROPOSED, NO_CHANGE):
        problems.append("hypothesis state must be PROPOSED or NO_CHANGE")
    proposals = output.get("proposals")
    if not isinstance(proposals, list):
        problems.append("proposals is not an array")
        proposals = []
    if state == NO_CHANGE and proposals:
        problems.append("NO_CHANGE must have an empty proposals list")
    if state == PROPOSED and not proposals:
        problems.append("PROPOSED requires at least one proposal")
    if len(proposals) > int(config.max_proposals):
        problems.append(f"At most {config.max_proposals} proposals are allowed")

    allowed = _catalog_names(catalog_context)
    current_expression = current_contract.get("entry_expression") or {}

    allowed_unresolved = (_unresolved_names(current_expression)
                          if isinstance(current_expression, Mapping) else set())
    allowed_unresolved |= set(current_contract.get("parameter_grids") or {})
    fingerprints: set[str] = set()
    for index, proposal in enumerate(proposals):
        label = f"proposals[{index}]"
        if not isinstance(proposal, Mapping):
            problems.append(f"{label} is not an object")
            continue
        for key in ("hypothesis", "mechanism", "rival_explanation"):
            if not _text(proposal.get(key)):
                problems.append(f"{label}.{key} is empty")
        prediction = proposal.get("path_prediction")
        if not isinstance(prediction, Mapping):
            problems.append(f"{label}.path_prediction is not an object")
        else:
            for name, values in PA.FIELDS.items():
                actual = prediction.get(name)
                if actual is None:
                    problems.append(f"{label}.path_prediction is missing {name}")
                elif str(actual) not in values:
                    problems.append(f"{label}.path_prediction.{name} is outside the allowed values: {actual!r}")
            for name in sorted(set(prediction) - set(PA.FIELDS)):
                problems.append(f"{label}.path_prediction contains unknown items: {name}")
        evidence = proposal.get("evidence_features")
        if not isinstance(evidence, list) or not evidence:
            problems.append(f"{label}.evidence_features is empty")
        elif any(str(feature) not in allowed for feature in evidence):
            problems.append(f"{label}.evidence_features contains features outside the Catalog")

        expression = proposal.get("entry_expression")
        if not isinstance(expression, Mapping):
            problems.append(f"{label}.entry_expression is not an object")
            continue
        try:
            inferred = catalog.infer_expression_type(expression, allow_unresolved=True)
            if inferred.value_type not in {"boolean", "event"}:
                problems.append(f"{label}.entry_expression must return boolean/event")
        except (KeyError, TypeError, ValueError) as error:
            problems.append(f"{label}.entry_expression DSL error: {error}")
        for feature in sorted(_feature_names(expression)):
            try:
                resolved = catalog.resolve(feature)
            except (KeyError, ValueError):
                problems.append(f"{label}.entry_expression contains a feature outside the Catalog: {feature}")
                continue
            if resolved not in catalog.FEATURES or not catalog.FEATURES[resolved].causal:
                problems.append(f"{label}.entry_expression contains a noncausal feature: {feature}")
        for target in sorted(_threshold_targets(expression)):
            problem = catalog.condition_problem(target)
            if problem:
                problems.append(f"{label}.entry_expression: {problem}")
        declared: dict[str, int] = {}
        for item in proposal.get("parameters") or []:
            if not isinstance(item, Mapping) or not item.get("name"):
                problems.append(f"{label}.parameters contains an item that is not an object or lacks a name")
                continue
            name, kind, values = str(item["name"]), str(item.get("kind") or ""), item.get("values")
            if kind not in ("rolling_quantile", "literal"):
                problems.append(f"{label}.parameters[{name}].kind must be rolling_quantile or literal")
            if not isinstance(values, list) or not values:
                problems.append(f"{label}.parameters[{name}].values is empty")
                continue
            if kind == "rolling_quantile" and not all(
                    isinstance(v, (int, float)) and 0.0 <= float(v) < 1.0 for v in values):
                problems.append(f"{label}.parameters[{name}] rolling_quantile values must be in [0, 1)")
            declared[name] = len(values)
        used = _unresolved_names(expression)
        new_unresolved = used - allowed_unresolved - set(declared)
        if new_unresolved:
            problems.append(f"{label}.entry_expression contains new undeclared UNRESOLVED parameters: "
                            f"{sorted(new_unresolved)}. Declare name/kind/values in parameters")
        unused = set(declared) - used
        if unused:
            problems.append(f"{label}.parameters contains names unused in the expression: {sorted(unused)}")
        grids = dict(current_contract.get("parameter_grids") or {})
        cells = 1
        for name in used | ({"spread_floor", "spread_floor_ticks", "activity_floor"} & set(grids)):
            cells *= declared.get(name) or len(grids.get(name) or [1])
        if cells > int(config.grid_cap):
            problems.append(f"{label} parameter grid has {cells} cells, exceeding the maximum {config.grid_cap} cells. "
                            "Reduce candidate values or the number of conditions")
        fingerprint = json.dumps(expression, ensure_ascii=False, sort_keys=True)
        if fingerprint in fingerprints:
            problems.append(f"{label} duplicates a previous proposal expression")
        fingerprints.add(fingerprint)
    return {"ok": not problems, "problems": problems, "proposal_count": len(proposals)}


def repair_prompt(output: Mapping[str, Any], problems: Sequence[str], *, stage: str,
                  catalog_context: Mapping[str, Any], current_contract: Mapping[str, Any],
                  config: RefinementAgentConfig) -> str:
    
    return f"""# Task

Repair the `{stage}` JSON below. Preserve its economic meaning and return JSON only.

# Problems

{json.dumps(list(problems), ensure_ascii=False, indent=1)}

# Limits

- Maximum proposals: {config.max_proposals}
- Each proposal contains one complete executable `entry_expression`.
- Every `UNRESOLVED:<name>` must be inherited from the current expression or declared in the
  proposal's `parameters` as {{"name", "kind": "rolling_quantile" | "literal", "values": [...]}}.
  Total grid cells (product of value counts of every parameter used, inherited included) ≤ {config.grid_cap}.
- LONG side and the canonical exit/execution contract stay fixed.
- `path_prediction` allowed values:
{json.dumps({name: list(values) for name, values in PA.FIELDS.items()},
            ensure_ascii=False, indent=1)}

# Current entry contract

{json.dumps(dict(current_contract), ensure_ascii=False, indent=1)}

# Injected Catalog

{json.dumps(dict(catalog_context), ensure_ascii=False, indent=1)}

# Output to repair

{json.dumps(dict(output), ensure_ascii=False, indent=1)}
"""


def run(loss_profile: Mapping[str, Any], *, current_contract: Mapping[str, Any],
        catalog_context: Mapping[str, Any], runner: Runner | None = None,
        parent_alignment: Mapping[str, Any] | None = None,
        config: RefinementAgentConfig = RefinementAgentConfig(),
        memory_text: str = "") -> dict[str, Any]:
    
    feedback, invocation = invoke(
        runner, role="entry_refinement_loss_feedback",
        prompt=feedback_prompt(loss_profile, current_contract,
                               catalog_context=catalog_context,
                               parent_alignment=parent_alignment),
        model=config.model, effort=config.effort)
    invocations: list[AgentInvocation] = [invocation]
    feedback_validation = validate_feedback(feedback, catalog_context=catalog_context)
    if feedback_validation["problems"]:
        feedback, repaired = invoke(
            runner, role="entry_refinement_feedback_repair",
            prompt=repair_prompt(feedback, feedback_validation["problems"], stage="feedback",
                                 catalog_context=catalog_context,
                                 current_contract=current_contract, config=config),
            model=config.model, effort=config.effort)
        invocations.append(repaired)
        feedback_validation = validate_feedback(feedback, catalog_context=catalog_context)
    if not feedback_validation["ok"]:
        return {
            "state": "INVALID_OUTPUT", "feedback": feedback, "payload": {"proposals": []},
            "validation": {"feedback": feedback_validation},
            "agent_invocations": [item.as_dict() for item in invocations],
            "config": asdict(config),
        }
    if feedback.get("state") == NO_CHANGE:
        return {
            "state": "READY", "feedback": feedback,
            "payload": {"state": NO_CHANGE, "proposals": []},
            "validation": {"feedback": feedback_validation,
                           "hypotheses": {"ok": True, "problems": [], "proposal_count": 0}},
            "agent_invocations": [item.as_dict() for item in invocations],
            "config": asdict(config),
        }

    hypotheses, generated = invoke(
        runner, role="entry_refinement_feedback_hypothesis",
        prompt=hypothesis_prompt(feedback, current_contract, catalog_context=catalog_context,
                                 config=config, memory_text=memory_text, loss_profile=loss_profile),
        model=config.model, effort=config.effort)
    invocations.append(generated)
    hypothesis_validation = validate_hypotheses(
        hypotheses, catalog_context=catalog_context, current_contract=current_contract,
        config=config)
    if hypothesis_validation["problems"]:
        hypotheses, repaired = invoke(
            runner, role="entry_refinement_hypothesis_repair",
            prompt=repair_prompt(hypotheses, hypothesis_validation["problems"], stage="hypotheses",
                                 catalog_context=catalog_context,
                                 current_contract=current_contract, config=config),
            model=config.model, effort=config.effort)
        invocations.append(repaired)
        hypothesis_validation = validate_hypotheses(
            hypotheses, catalog_context=catalog_context, current_contract=current_contract,
            config=config)
    return {
        "state": "READY" if hypothesis_validation["ok"] else "INVALID_OUTPUT",
        "feedback": feedback,
        "payload": hypotheses,
        "validation": {"feedback": feedback_validation, "hypotheses": hypothesis_validation},
        "agent_invocations": [item.as_dict() for item in invocations],
        "config": asdict(config),
    }
