"""손실 장부 feedback에서 완전한 새 진입식을 만드는 Agent 역할."""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TypedDict
from typing import Any, Mapping, Sequence

from .. import catalog, contract, exits, path_alignment as PA
from .. import memory as agent_memory
from .runtime import (MODEL, REASONING_EFFORT, AgentInvocation, Runner,
                      invoke)


FEEDBACK_READY, PROPOSED, NO_CHANGE = "FEEDBACK_READY", "PROPOSED", "NO_CHANGE"


@dataclass(frozen=True)
class RefinementAgentConfig:
    """손실 장부 해석 호출의 모델 설정과 제안 수."""

    model: str = MODEL
    effort: str = REASONING_EFFORT
    max_proposals: int = 3
    # 자식 하나의 파라미터 격자 상한 (물려받은 것 × 새로 선언한 것). 격자는 전수로 돈다.
    grid_cap: int = 50


def currency() -> str:
    """금액 단위. 프롬프트가 Agent 에게 보여 줄 때 쓴다.

    원장 칸 이름이 `*_krw` 라 전에는 프롬프트에도 "KRW" 라고 적었다. 미국 run 에서는 그 숫자가
    달러라, −50,000 을 한국 감각의 푼돈으로 읽을 수 있다. 시장 spec 이 통화를 정하게 한다.
    """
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
    """임계 연산자의 직접 입력이 된 feature. 재료로 쓴 것은 잡지 않는다."""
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


def _unresolved_names(expression: Any) -> set[str]:
    return {
        value.removeprefix(catalog.UNRESOLVED_PREFIX)
        for value in _walk(expression)
        if isinstance(value, str) and value.startswith(catalog.UNRESOLVED_PREFIX)
    }


DIGEST_TOP_K = 8


def contrast_gap(contrast: Mapping[str, Any]) -> float | None:
    """손실군·수익군 중앙값의 상대 차이. 1.0 은 부호가 다르거나 한쪽이 0. 구간표가 없을 때의 대체 순위 키."""
    loss, win = contrast.get("nonpositive_median"), contrast.get("profitable_median")
    if loss is None or win is None:
        return None
    return abs(float(win) - float(loss)) / (abs(float(win)) + abs(float(loss)) + 1e-12)


def bin_spread(bins: Sequence[Mapping[str, Any]]) -> float:
    nets = [float(b["net_pnl_krw"]) for b in bins]
    return (max(nets) - min(nets)) if nets else 0.0


def bin_monotone(bins: Sequence[Mapping[str, Any]]) -> float | None:
    """구간 번호와 구간 net 의 순위 상관. +1 이면 값이 높을수록 좋다, −1 이면 낮을수록 좋다."""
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
    """feature 를 "어디를 자르면 net 이 남는가" 로 줄 세운다.

    키는 5구간 net 의 최대−최소(원화). 표준화 차이·중앙값 차이는 실측에서 순위를 못 갈랐다
    (두 분기 27개 feature 의 d 가 전부 0.1~0.17, `Experiments/refinement_reading_test_20260911`).
    구간표가 없으면(체결 5건 미만) 중앙값 상대 차이로 대신한다.
    """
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
    """손실 프로필을 순위 매긴 문장으로. JSON 표로 주면 Agent 가 순위를 못 읽는다.

    같은 프로필을 JSON 으로 준 11회 중 1위 feature 를 인용한 것이 2회, 이 형식으로는 11회
    (`Experiments/refinement_reading_test_20260911`). 값은 그대로이고 정렬만 여기서 한다.
    """
    d = loss_profile.get("decision_summary") or {}
    obs = loss_profile.get("path_observation") or {}
    post = (loss_profile.get("post_entry_feature_changes") or {}).get("changes") or []
    rows = ranked_features(loss_profile)
    lines = ["# Loss-ledger digest (read this first; every ranking below is computed from the ledger)", ""]
    if d and "pnl" not in d:
        lines.append(f"Decisions: {d.get('rows')} rows, {d.get('filled')} filled, {d.get('loss_or_flat_filled')} "
                     f"loss-or-flat, {d.get('profitable_filled')} profitable, {d.get('unfilled')} unfilled.")
    scope = loss_profile.get("observation_scope") or {}
    declared = loss_profile.get("declared_consistency") or {}
    if declared.get("matrix"):
        lines.append("All eligible Discovery ticks, tagged claims vs strategy signals (not fills): "
                     + json.dumps(declared["matrix"]))
    if loss_profile.get("pattern_alignment"):
        lines.append("Original observed_pattern at decision ticks in this population: "
                     + json.dumps(loss_profile["pattern_alignment"]) +
                     ". Compare matches and deviations before proposing changes. "
                     "Unknown means insufficient observations. A change sign does not imply a level or zero crossing. "
                     "Distinguish intentional variants from reproductions. Never use pattern_match as an input.")
    if scope:
        lines.append("Observation scope: " + json.dumps(scope, ensure_ascii=False) + ".")
        if scope.get("population") == "FILLED_ONLY":
            lines.append("FILLED_ONLY: UNFILLED and CENSORED rows were filtered out; zero selected unfilled rows does not mean none occurred.")
    for label, counts in (("Ledger before population filter", loss_profile.get("ledger_summary")),
                          ("Selected ledger rows", d)):
        if not counts or "pnl" not in counts:
            continue
        if label == "Ledger before population filter" and scope.get("excluded_rows") == 0:
            continue
        lines.append(f"{label}: rows={counts['rows']}, FILLED={counts['filled']} (closed trades), "
                     f"UNFILLED={counts['unfilled']}, CENSORED={counts['censored']}, "
                     f"unknown_status={counts['unknown_status']}, entry_filled_orders={counts['entry_filled_orders']}, "
                     f"partial_entries={counts['partial_entries']}, closed_rows={counts['closed_rows']}, "
                     f"completion_unknown_rows={counts['completion_unknown_rows']}.")
        pnl = counts["pnl"]
        lines.append(f" {pnl['column']} ({pnl['unit']}), only closed rows with finite monetary PnL: "
                     f"rows={pnl['rows']} ({pnl['filled_rows']} FILLED, {pnl['unfilled_rows']} UNFILLED), "
                     f"missing_closed_rows={pnl['missing_closed_rows']}, loss={pnl['loss_rows']}, "
                     f"flat={pnl['flat_rows']}, profit={pnl['profit_rows']}, total={pnl['total']}, "
                     f"mean_per_row={pnl['mean_per_row']}, mean_per_filled_row={pnl['mean_per_filled_row']}, "
                     f"mean_per_unfilled_row={pnl['mean_per_unfilled_row']}, filled_share={pnl['filled_share']}.")
    if scope or "pnl" in d:
        lines.append("Counts refer to ledger rows, not all signals or independent samples. Skipped signals are separate counts, not extra UNFILLED rows. "
                     "Missing values are unknown, not zero. Closed-row PnL excludes unfinished inventory and is not whole-account PnL. "
                     "Contrast groups combine nonpositive FILLED net_bps with UNFILLED rows when present; monetary loss counts above require negative observed PnL. "
                     "Historical summaries describe observations, not future probabilities or prediction intervals.")
    if loss_profile.get("monetary_summary_unavailable"):
        lines.append("Monetary bins and exit breakdown unavailable: " + loss_profile["monetary_summary_unavailable"])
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
                      "monotone = rank correlation between bin and net (+1 higher is better, −1 lower is better). "
                      "Bins contain FILLED rows only; tied values are split by row order. Their min/max are not executable boundaries or all-order fill rates:"]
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
        lines += ["", "How the fills exited (a proposal may replace the exit from the exit catalog; this says which "
                      "loss the entry or the exit would have to avoid). Sorted worst first:"]
        for e in exits:
            share = f"{e['loss_share']:.0%} of all loss" if e.get("loss_share") is not None else "no loss"
            lines.append(f" {e['exit_reason']:<24s} {e['fills']} fills   net {e['net_pnl_krw']:+,.0f} {currency()}   "
                         f"{share}   win share {e['win_share']:.0%}")
    lat = loss_profile.get("order_latency")
    if isinstance(lat, Mapping) and lat.get("order_latency_ms"):
        side = lambda k: f"{lat[k]['fills']} fills net {lat[k]['net_pnl_krw']:+,.0f} {currency()}"
        num = lambda v, f: "not measurable" if v is None else format(v, f)
        lines += ["", f"Order latency. Every order reaches the market {lat['order_latency_ms']:g} ms after the tick that "
                      "triggered it; the book moves in between.",
                  " Unfilled decisions by how the entry order ended: " + (", ".join(
                      f"{k} {v}" for k, v in (lat.get("unfilled_by_reason") or {}).items()) or "none") + ".",
                  f" Fills: median {num(lat.get('signal_to_fill_seconds_median'), '.3g')} s from signal to fill, median best-bid "
                  f"move {num(lat.get('bid_move_signal_to_fill_bps_median'), '+.2f')} bps over that time.",
                  f" By that bid move: up {side('bid_up')} · same {side('bid_same')} · down {side('bid_down')}."]
    overlap = loss_profile.get("parent_overlap")
    if isinstance(overlap, Mapping) and "kept" in overlap:
        k, dr, nw = overlap["kept"], overlap["dropped"], overlap["new"]
        def amount(value):
            return "unknown" if value is None else f"{value:+,.2f}".removesuffix(".00")

        def net(part):
            value = part["net_pnl_krw"]
            mean = value / part["fills"] if part["fills"] and value is not None else None
            return f"net {amount(value)} {currency()} ({amount(mean)} per fill)"

        lines += ["", "Previous round check. The current entry expression was itself a refinement; matching its fills "
                      "against its parent's fills by (symbol, date, entry tick):",
                  f" kept   {k['fills']} of the parent's {overlap['parent_fills']} fills   parent {net(k)}",
                  f" dropped {dr['fills']} parent fills   {net(dr)}",
                  f" new    {nw['fills']} fills the parent did not take   {net(nw)}"]
        if "kept_child" in overlap:
            lines.append(f" kept current {net(overlap['kept_child'])}, change {amount(overlap['kept_delta'])} "
                         f"{currency()}. Matched entry ticks may differ in quantity, fill price or exit.")
    return "\n".join(lines) + "\n"


def feedback_prompt(loss_profile: Mapping[str, Any], current_contract: Mapping[str, Any], *,
                    catalog_context: Mapping[str, Any],
                    parent_alignment: Mapping[str, Any] | None = None) -> str:
    """첫 호출은 관찰과 해석만 쓴다. 아직 수식을 만들지 않는다. 장부 요약이 규칙보다 앞이다."""
    schema = {
        "state": "FEEDBACK_READY | NO_CHANGE",
        "observation": "손실 장부에서 직접 관찰된 차이",
        "loss_mechanism": "관찰을 설명할 수 있는 후보 메커니즘",
        "rival_explanation": "단순 거래 감소 등 경쟁 설명",
        "prediction": "후보 메커니즘이 맞다면 다음 재생에서 보여야 할 결과",
        "evidence_ids": [],
        "evidence_features": ["catalog feature name"],
    }
    return f"""# Role

Read a Discovery loss ledger and write natural-language feedback for entry refinement.
Do not write or select an entry formula in this step.

{ledger_digest(loss_profile)}
# Rules

- Separate the observed pattern, candidate mechanism, rival explanation, and prediction.
- State the population, ledger dates and account state supporting the observation. FILLED_ONLY excludes
  unfilled and unfinished rows from the selected population. Use the explicit ledger-before-filter counts,
  when provided, for statements about those rows; do not infer their frequency from the selected population.
  Dates and rows are not independent sample counts.
- A loss or losing streak alone does not establish a mechanism or require a change. A small sample alone
  does not invalidate a concrete observation. Link a proposed direction to an observation, a rival explanation,
  and a prediction that distinguishes them. If the evidence is insufficient, name what is missing.
- `NO_CHANGE` means no supported refinement direction, not confirmation that the strategy is valid.
  `FEEDBACK_READY` is a proposal, not verified improvement. Historical PnL summaries are not future forecasts.
- An INCOMPLETE account has unfinished inventory; closed-row PnL alone does not explain the whole account result.
- Use only entry-time features present in the injected Catalog.
- Do not name a numeric threshold, comparator, or formula. You may say in words whether the loss
  comes from the exit rather than the entry; the next step can replace the exit.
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
    """두 번째 호출만 feedback을 완전한 실행 진입식으로 바꾼다.

    `loss_profile` 을 주면 같은 digest 를 다시 넣는다. 격자를 둘 자리(5구간 표)는 feedback
    문장에 안 남기 때문이다.
    """
    memory_block = agent_memory.prompt_block(memory_text)
    digest_block = (ledger_digest(loss_profile) + "\n") if loss_profile else ""
    schema = {
        "state": "PROPOSED | NO_CHANGE",
        "proposals": [{
            "hypothesis": "feedback에서 도출한 검증 가능한 진입 가설",
            "evidence_ids": [],
            "mechanism": "왜 이 entry-time 상태가 손실을 줄일 수 있는지",
            "rival_explanation": "거래 감소 등 경쟁 설명",
            "path_prediction": {name: " | ".join(values) for name, values in PA.FIELDS.items()},
            "change_prediction": {"net_pnl_krw": "UP | DOWN | SAME", "fills": "UP | DOWN | SAME",
                                  "fill_rate": "UP | DOWN | SAME"},
            "evidence_features": ["Catalog feature"],
            "entry_expression": {"op": "any valid injected Catalog expression tree"},
            "parameters": [{"name": "new_unresolved_name", "kind": "rolling_quantile or literal",
                            "values": [0.6, 0.75, 0.9]}],
            "entry_price": " | ".join(catalog.ENTRY_PRICES) + " — optional, omit to keep the current one",
            "exit": {"upper": " | ".join(exits.upper_kinds()), "trailing_ticks": 1.0, "trailing_rest_seconds": 900,
                     "target_pct": None, "price_stop_spread": None, "time_stop_seconds": 1800,
                     "lower_execution": "MARKET | ASK1_FOLLOW", "follow_seconds": 300,
                     "note": "optional — omit the whole key to keep the current exit"},
            "state_exit_expression": "optional — a boolean expression like entry_expression; omit the key for none",
        }],
    }
    grids = dict(current_contract.get("parameter_grids") or {})
    inherited = ", ".join(f"{name} ({len(values)} values)" for name, values in grids.items()) or "none"
    # 문턱은 항상 다시 붙으므로 Agent 몫의 상한을 그만큼 나눠서 알려준다. 곱셈을 Agent 에게
    # 맡기면 486칸짜리를 낸다 (실측 11분기 중 3분기).
    floor_cells = (len(grids.get("spread_floor") or [1]) * len(grids.get("spread_floor_ticks") or [1])
                   * len(grids.get("activity_floor") or [1]))
    own_cap = max(1, int(config.grid_cap) // floor_cells)
    gated = bool({"spread_floor", "spread_floor_ticks", "activity_floor"} & set(grids))
    current_exit = current_contract.get("exit_choice") or "the default canonical exit"
    gate_rule = (f"""The framework gates (`spread_floor`, `spread_floor_ticks`, and `activity_floor` when
  present; {floor_cells} cells together) are always attached, so the product of the value counts of every other parameter you use (copied or declared)
  must stay ≤ {own_cap}. Two parameters × 3 values, or three × 2, fit; three × 3 do not. Fewer
  conditions with searched thresholds beat many conditions with fixed numbers.
  Never write these gates into `entry_expression` yourself, not even as the parent's frozen numbers:
  such copies are removed before the search.""" if gated else
                 f"""The product of the value counts of every parameter you use (copied or declared) must
  stay ≤ {own_cap}. No spread or activity gate is attached by the framework; if the idea needs one, write it.""")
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
  per symbol-day from the previous valid day's distribution of that input, so it adapts to each
  symbol's scale; `kind: literal` is used as-is. Existing names may be copied from the current
  expression and then keep their inherited grid: {inherited}. Redeclaring an existing name replaces
  its grid. Every `UNRESOLVED` in the expression must be inherited or declared, and every declared
  name must be used.
- The search runs the whole grid. {gate_rule}
- A plain number is accepted only when the compared value is a raw Catalog feature or is wrapped in
  `rolling_zscore`; prefer a declared grid even there. A value you derive otherwise (ratio,
  difference, rolling_mean, ...) cannot take a plain number: use a `rolling_quantile` parameter.
- The ledger digest's 5-bin table says where the net sits along each feature. Put the grid where the
  net turned positive, not at round numbers.
- Do not change LONG side, fee, queue model, dates, symbols, or decision accounting.
- You may design the exit too: add `exit` with one choice from the exit catalog below, giving the
  fields that choice's `upper` kind uses (TRAILING: trailing_ticks and trailing_rest_seconds;
  TARGET: target_pct; ASK1_FIXED: neither) plus price_stop_spread (null = no price stop),
  time_stop_seconds and lower_execution (ASK1_FOLLOW also takes follow_seconds). Every value must be
  in the catalog. The exit is used as written while the entry grid is searched; omit `exit` to
  keep the current one ({current_exit}). Change it when the digest says the exit is where the loss is.
- Cost: {exits.COST_NOTE.replace(chr(10), " ")}
- What followed big moves: {exits.MOVE_NOTE.replace(chr(10), " ")}
- You may set `entry_price`, where the LONG limit is posted: {", ".join(catalog.ENTRY_PRICES)}. BID1-1 /
  BID1-2 buy one / two ticks cheaper (a tick is about 0.13% at the KRX median) but fill less and lean
  toward falling prices; BID1+1 stands first inside a spread of two ticks or more; ASK1 trades at
  once. Omit it to keep the current one ({current_contract.get("entry_price") or "BID1"}). The digest's
  unfilled and fill-slippage rows say which way to move it.
- You may add `state_exit_expression`: a boolean expression in the entry vocabulary (thresholds as
  declared `UNRESOLVED` parameters, counted in the grid). While a position is held, the first tick on
  which it is true exits through the lower execution. Write "the reason I bought is gone", not a
  price level. The current contract shows the parent's (`state_exit_expression`, null = none); it is
  not inherited, so write it again to keep it. Use it when the digest shows losses from positions held
  after the entry state reversed. Inside it, and only there, `{{"op": "position", "field": "return_pct" |
  "holding_seconds", "comparator": ">|>=|<|<=", "value": number or literal UNRESOLVED}}` compares the open
  position: % gross return of BID1 over the fill price, or seconds since the fill. Put it at the top or
  directly inside `all` / `any`.
- A separate exact canonical replay evaluates every proposal. It does not require a decision floor
  or improvement over the current parent.
- A raw threshold on a feature means the same number must be right for every symbol, and symbols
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
- Before replay, record the expected changes versus the parent in `change_prediction`.
  Use UP, DOWN or SAME (exact equality) for account net, closed fills and posted-order fill rate.
  Omit a field when the hypothesis makes no prediction for it. Compare the same date block.
- Return `NO_CHANGE` with an empty proposal list if the feedback does not support a formula.
- If a memory of earlier runs is given below, it is evidence about what moved the price after the
  fill on other dates. Use it; do not copy an expression from it.

# Output JSON schema

{json.dumps(schema, ensure_ascii=False, indent=1)}

# Frozen natural-language feedback

{json.dumps(dict(feedback), ensure_ascii=False, indent=1)}

{digest_block}# Current entry contract

{json.dumps(dict(current_contract), ensure_ascii=False, indent=1)}

# Exit catalog

{json.dumps(exits.exit_catalog(), ensure_ascii=False, indent=1)}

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
        problems.append("feedback state가 FEEDBACK_READY 또는 NO_CHANGE가 아니다")
    for key in ("observation", "loss_mechanism", "rival_explanation", "prediction"):
        if not _text(output.get(key)):
            problems.append(f"{key}가 비었다")
    features = output.get("evidence_features")
    allowed = _catalog_names(catalog_context)
    if state == FEEDBACK_READY and (not isinstance(features, list) or not features):
        problems.append("evidence_features가 비었다")
    elif isinstance(features, list) and any(str(feature) not in allowed for feature in features):
        problems.append("evidence_features에 Catalog 밖 feature가 있다")
    return {"ok": not problems, "problems": problems}


EXIT_FIELDS = ("upper", "trailing_ticks", "target_pct", "trailing_rest_seconds", "price_stop_spread",
               "time_stop_seconds", "lower_execution", "follow_seconds")


def exit_choice(value: Mapping[str, Any]) -> dict[str, Any]:
    """제안의 `exit` 를 카탈로그 선택으로. 값이 격자 밖이면 `exits.exit_choice` 가 예외를 낸다."""
    fields = {k: value[k] for k in EXIT_FIELDS if k in value and value[k] is not None}
    fields.setdefault("price_stop_spread", value.get("price_stop_spread"))
    return exits.exit_choice(fields.pop("upper"), **fields)


def exit_problem(value: Any) -> str | None:
    if not isinstance(value, Mapping) or "upper" not in value or "time_stop_seconds" not in value:
        return "upper 와 time_stop_seconds 가 있는 객체여야 한다"
    try:
        exit_choice(value)
    except (TypeError, ValueError, KeyError) as error:
        return str(error)
    return None


def validate_hypotheses(output: Mapping[str, Any], *, catalog_context: Mapping[str, Any],
                        current_contract: Mapping[str, Any],
                        config: RefinementAgentConfig) -> dict[str, Any]:
    problems: list[str] = []
    state = output.get("state")
    if state not in (PROPOSED, NO_CHANGE):
        problems.append("hypothesis state가 PROPOSED 또는 NO_CHANGE가 아니다")
    proposals = output.get("proposals")
    if not isinstance(proposals, list):
        problems.append("proposals가 배열이 아니다")
        proposals = []
    if state == NO_CHANGE and proposals:
        problems.append("NO_CHANGE에는 proposals가 없어야 한다")
    if state == PROPOSED and not proposals:
        problems.append("PROPOSED에는 proposal이 하나 이상 있어야 한다")
    if len(proposals) > int(config.max_proposals):
        problems.append(f"proposal은 최대 {config.max_proposals}개다")

    allowed = _catalog_names(catalog_context)
    current_expression = current_contract.get("entry_expression") or {}
    # 물려받을 수 있는 이름: 현재 식에 있는 것과 부모 격자에 있는 것 (문턱은 식 밖에서 붙는다).
    allowed_unresolved = (_unresolved_names(current_expression)
                          if isinstance(current_expression, Mapping) else set())
    allowed_unresolved |= set(current_contract.get("parameter_grids") or {})
    fingerprints: set[str] = set()
    for index, proposal in enumerate(proposals):
        label = f"proposals[{index}]"
        if not isinstance(proposal, Mapping):
            problems.append(f"{label}가 객체가 아니다")
            continue
        for key in ("hypothesis", "mechanism", "rival_explanation"):
            if not _text(proposal.get(key)):
                problems.append(f"{label}.{key}가 비었다")
        prediction = proposal.get("path_prediction")
        if not isinstance(prediction, Mapping):
            problems.append(f"{label}.path_prediction이 객체가 아니다")
        else:
            for name, values in PA.FIELDS.items():
                actual = prediction.get(name)
                if actual is None:
                    problems.append(f"{label}.path_prediction에 {name}이 없다")
                elif str(actual) not in values:
                    problems.append(f"{label}.path_prediction.{name}이 허용값 밖이다: {actual!r}")
            for name in sorted(set(prediction) - set(PA.FIELDS)):
                problems.append(f"{label}.path_prediction에 모르는 항목이 있다: {name}")
        if "exit" in proposal and proposal["exit"] is not None:
            problem = exit_problem(proposal["exit"])
            if problem:
                problems.append(f"{label}.exit: {problem}")
        evidence = proposal.get("evidence_features")
        if not isinstance(evidence, list) or not evidence:
            problems.append(f"{label}.evidence_features가 비었다")
        elif any(str(feature) not in allowed for feature in evidence):
            problems.append(f"{label}.evidence_features에 Catalog 밖 feature가 있다")

        expression = proposal.get("entry_expression")
        if not isinstance(expression, Mapping):
            problems.append(f"{label}.entry_expression이 객체가 아니다")
            continue
        try:
            inferred = catalog.infer_expression_type(expression, allow_unresolved=True)
            if inferred.value_type not in {"boolean", "event"}:
                problems.append(f"{label}.entry_expression 결과가 boolean/event가 아니다")
        except (KeyError, TypeError, ValueError) as error:
            problems.append(f"{label}.entry_expression DSL 오류: {error}")
        for feature in sorted(_feature_names(expression)):
            try:
                resolved = catalog.resolve(feature)
            except (KeyError, ValueError):
                problems.append(f"{label}.entry_expression에 Catalog 밖 feature가 있다: {feature}")
                continue
            if resolved not in catalog.FEATURES or not catalog.FEATURES[resolved].causal:
                problems.append(f"{label}.entry_expression에 미래 feature가 있다: {feature}")
        for target in sorted(_threshold_targets(expression)):
            problem = catalog.condition_problem(target)
            if problem:
                problems.append(f"{label}.entry_expression: {problem}")
        declared: dict[str, int] = {}
        kinds = dict(current_contract.get("parameter_kinds") or {})
        for item in proposal.get("parameters") or []:
            if not isinstance(item, Mapping) or not item.get("name"):
                problems.append(f"{label}.parameters 항목이 객체가 아니거나 name이 없다")
                continue
            name, kind, values = str(item["name"]), str(item.get("kind") or ""), item.get("values")
            if kind not in ("rolling_quantile", "literal"):
                problems.append(f"{label}.parameters[{name}].kind 는 rolling_quantile 또는 literal 이어야 한다")
            if not isinstance(values, list) or not values:
                problems.append(f"{label}.parameters[{name}].values 가 비었다")
                continue
            if kind == "rolling_quantile" and not all(
                    isinstance(v, (int, float)) and 0.0 <= float(v) < 1.0 for v in values):
                problems.append(f"{label}.parameters[{name}] rolling_quantile 값은 0 이상 1 미만이어야 한다")
            declared[name] = len(values)
            kinds[name] = kind
        expressions = [expression, proposal.get("state_exit_expression")]
        problems.extend(contract.quantile_binding_problems(expressions, kinds))
        used = _unresolved_names(expressions)
        new_unresolved = used - allowed_unresolved - set(declared)
        if new_unresolved:
            problems.append(f"{label}.entry_expression에 선언되지 않은 새 UNRESOLVED가 있다: "
                            f"{sorted(new_unresolved)}. parameters 에 name/kind/values 로 선언하라")
        unused = set(declared) - used
        if unused:
            problems.append(f"{label}.parameters 에 식에서 쓰지 않는 이름이 있다: {sorted(unused)}")
        grids = dict(current_contract.get("parameter_grids") or {})
        cells = 1
        for name in used | ({"spread_floor", "spread_floor_ticks", "activity_floor"} & set(grids)):
            cells *= declared.get(name) or len(grids.get(name) or [1])
        if cells > int(config.grid_cap):
            problems.append(f"{label} 파라미터 격자가 {cells}칸이라 상한 {config.grid_cap}칸을 넘는다. "
                            "values 를 줄이거나 조건 수를 줄여라")
        fingerprint = json.dumps(expression, ensure_ascii=False, sort_keys=True)
        if fingerprint in fingerprints:
            problems.append(f"{label}가 앞 proposal과 같은 실행식이다")
        fingerprints.add(fingerprint)
    return {"ok": not problems, "problems": problems, "proposal_count": len(proposals)}


def repair_prompt(output: Mapping[str, Any], problems: Sequence[str], *, stage: str,
                  catalog_context: Mapping[str, Any], current_contract: Mapping[str, Any],
                  config: RefinementAgentConfig) -> str:
    """계약 위반만 한 번 고친다. Catalog는 repair에도 항상 다시 주입한다."""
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


class RefinementState(TypedDict, total=False):
    feedback: dict
    hypotheses: dict
    feedback_validation: dict
    hypothesis_validation: dict
    invocations: list
    memory_text: str
    retrieval: dict


def run(loss_profile: Mapping[str, Any], *, current_contract: Mapping[str, Any],
        catalog_context: Mapping[str, Any], runner: Runner | None = None,
        parent_alignment: Mapping[str, Any] | None = None,
        config: RefinementAgentConfig = RefinementAgentConfig(),
        memory_text: str = "", tool_context: Mapping[str, Any] | None = None,
        checkpoint_path: Path | None = None) -> dict[str, Any]:
    """관련 실험 검색 → feedback → 새 진입식. 완료된 노드부터 재개한다."""
    from langgraph.graph import StateGraph, START, END
    from . import retrieval, journal
    from ..config import sha256_json, sha256_file

    overview = retrieval.compact_catalog(catalog_context) if tool_context else catalog_context
    suffix = retrieval.PROMPT_INSTRUCTIONS if tool_context else ""
    if tool_context and tool_context.get("research", {}).get("ledger_access"):
        suffix += """
Use group_ledger_rows to check cohort sizes and filled monetary PnL in this Discovery branch.
In feedback and each proposal, put only the exact decision:, group: or fill: IDs supporting
that claim in evidence_ids. Use IDs from this call or the supplied feedback. Use [] for
digest-only observations. Do not cite a row simply because it was returned.
Inspect examples with list_ledger_rows and use their id as reference_id in find_similar_decisions
to contrast outcomes under similar entry conditions. Only sampled rows have a book episode_id.
When available, compare_strategy_fills shows previous and current net by matching entry tick.
Distinguish changed outcomes on shared fills from lost or added fills. Similarity and PnL changes
alone do not identify a cause. Keep outcomes and waiting times out of entry features."""
    if tool_context and tool_context.get("research", {}).get("book_access"):
        suffix += "\nAllowed Discovery book episodes in this branch: " + str(len(tool_context["research"]["book_access"].get("episodes", [])))
    index = retrieval.ResearchIndex(tool_context["research"]) if tool_context and "research" in tool_context else None

    def call(state, role, prompt, key):
        # 가설에는 동결된 피드백을, 수리에는 직전 응답을 그대로 제공한다.
        previous = state.get("invocations") or []
        supplied = previous[-1].get("evidence_ids", ()) if previous else ()
        prefetched = []
        if (role == "entry_refinement_loss_feedback" and index is not None
                and index.access.get("ledger_access")
                and (loss_profile.get("pattern_alignment") or {}).get("decisions", {}).get("total")):
            # 모델의 선택적 MCP 호출과 구분해, 발굴 장부 집계를 첫 피드백에 직접 제공한다.
            name = "group_ledger_rows"
            args = {"group_by": "pattern_match"}
            started = time.monotonic()
            value = retrieval.dispatch(index, name, args)
            record = {"server": "framework", "tool": name, "arguments": args, "automatic": True,
                      "document_ids": [row["id"] for row in value["results"]]}
            retrieval.complete_tool(index, None, name, args, value, record, started=started)
            prefetched.append(record)
            prompt += "\nDiscovery groups supplied by the framework. Cite relevant group IDs in evidence_ids.\n"
            prompt += json.dumps(value, ensure_ascii=False)
        try:
            response, invocation = invoke(runner, role=role, prompt=prompt + suffix,
                                         model=config.model, effort=config.effort,
                                         prefetched_tools=prefetched,
                                         tool_context=tool_context, supplied_evidence=supplied)
        except Exception as error:
            if checkpoint_path:
                path = Path(checkpoint_path).with_suffix(".errors.jsonl")
                path.parent.mkdir(parents=True, exist_ok=True)
                record = {"role": role, "time": time.time(), "error": str(error),
                          "details": error.as_dict() if hasattr(error, "as_dict") else {},
                          "tool_calls": list(getattr(error, "tool_calls", ())) }
                with path.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            raise
        return {key: response, "invocations": state.get("invocations", []) + [invocation.as_dict()]}

    def retrieve(state):
        if index is None or not tool_context["research"].get("entries"):
            return {"memory_text": memory_text}
        # 현재 가설과 식을 검색어로 쓴다. 손익은 검색어에 포함하지 않는다.
        query = json.dumps({key: current_contract[key] for key in
                            ("title", "rationale", "claims", "entry_expression") if key in current_contract}, ensure_ascii=False)
        if query == "{}":
            query = " ".join(str(r.get("feature", "")) for r in loss_profile.get("entry_feature_contrasts", [])[:8])
        result = index.search(query[:2000] or "entry hypothesis", kind="memory", limit=5)
        journal.record("retrieval_completed", query=result["query"],
                       document_ids=[row["id"] for row in result["results"]],
                       mode=result["mode"], reranker=result["reranker"], warnings=result["warnings"])
        return {"retrieval": result, "memory_text": memory_text + "\nRelated past experiments (relevance, not proof):\n" + json.dumps(result, ensure_ascii=False)}

    def feedback(state):
        return call(state, "entry_refinement_loss_feedback",
                    feedback_prompt(loss_profile, current_contract, catalog_context=overview,
                                    parent_alignment=parent_alignment), "feedback")

    def check_feedback(state):
        return {"feedback_validation": validate_feedback(state["feedback"], catalog_context=catalog_context)}

    def repair_feedback(state):
        result = call(state, "entry_refinement_feedback_repair",
                      repair_prompt(state["feedback"], state["feedback_validation"]["problems"],
                                    stage="feedback", catalog_context=overview,
                                    current_contract=current_contract, config=config), "feedback")
        result["feedback_validation"] = validate_feedback(result["feedback"], catalog_context=catalog_context)
        return result

    def hypotheses(state):
        return call(state, "entry_refinement_feedback_hypothesis",
                    hypothesis_prompt(state["feedback"], current_contract, catalog_context=overview,
                                      config=config, memory_text=state.get("memory_text", ""),
                                      loss_profile=loss_profile), "hypotheses")

    def check_hypotheses(state):
        return {"hypothesis_validation": validate_hypotheses(
            state["hypotheses"], catalog_context=catalog_context,
            current_contract=current_contract, config=config)}

    def repair_hypotheses(state):
        result = call(state, "entry_refinement_hypothesis_repair",
                      repair_prompt(state["hypotheses"], state["hypothesis_validation"]["problems"],
                                    stage="hypotheses", catalog_context=overview,
                                    current_contract=current_contract, config=config), "hypotheses")
        result["hypothesis_validation"] = validate_hypotheses(
            result["hypotheses"], catalog_context=catalog_context,
            current_contract=current_contract, config=config)
        return result

    def after_feedback(state):
        if not state["feedback_validation"]["ok"] or state["feedback"].get("state") == NO_CHANGE:
            return END
        return "hypotheses"

    builder = StateGraph(RefinementState)
    for name, node in (("retrieve", retrieve), ("feedback", feedback), ("check_feedback", check_feedback),
                       ("repair_feedback", repair_feedback), ("hypotheses", hypotheses),
                       ("check_hypotheses", check_hypotheses), ("repair_hypotheses", repair_hypotheses)):
        builder.add_node(name, node)
    builder.add_edge(START, "retrieve")
    builder.add_edge("retrieve", "feedback")
    builder.add_edge("feedback", "check_feedback")
    builder.add_conditional_edges("check_feedback", lambda state: "repair_feedback" if state["feedback_validation"]["problems"] else after_feedback(state))
    builder.add_conditional_edges("repair_feedback", after_feedback)
    builder.add_edge("hypotheses", "check_hypotheses")
    builder.add_conditional_edges("check_hypotheses", lambda state: "repair_hypotheses" if state["hypothesis_validation"]["problems"] else END)
    builder.add_edge("repair_hypotheses", END)

    identity = sha256_json({"loss": loss_profile, "contract": current_contract,
                           "catalog": catalog_context, "config": asdict(config),
                           "alignment": parent_alignment, "memory": memory_text,
                           "tools": tool_context, "retrieval_config": retrieval.configuration(),
                           "experience_sha256": sha256_file(Path(__file__).resolve().parents[1] / "experience.py"),
                           "runner": (runner.spec.identity() if hasattr(runner, "spec") else type(runner).__qualname__),
                           "sources": {name: sha256_file(Path(__file__).with_name(name))
                                       for name in ("refinement.py", "retrieval.py", "runtime.py", "models.py",
                                                    "ledger_tools.py", "book_episodes.py")}})
    graph_config = {"configurable": {"thread_id": identity}}
    if checkpoint_path:
        from langgraph.checkpoint.sqlite import SqliteSaver
        checkpoint_path = Path(checkpoint_path)
        checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        with SqliteSaver.from_conn_string(str(checkpoint_path)) as saver:
            graph = builder.compile(checkpointer=saver)
            previous = graph.get_state(graph_config)
            if previous.values and not previous.next:
                journal.record("checkpoint_reused", thread_id=identity, checkpoint=str(checkpoint_path))
                state = previous.values
            else:
                state = graph.invoke(None if previous.values else {"invocations": []}, config=graph_config)
    else:
        state = builder.compile().invoke({"invocations": []})

    validation = {"feedback": state["feedback_validation"]}
    if not state["feedback_validation"]["ok"]:
        payload, status = {"proposals": []}, "INVALID_OUTPUT"
    elif state["feedback"].get("state") == NO_CHANGE:
        payload, status = {"state": NO_CHANGE, "proposals": []}, "READY"
        validation["hypotheses"] = {"ok": True, "problems": [], "proposal_count": 0}
    else:
        payload = state["hypotheses"]
        validation["hypotheses"] = state["hypothesis_validation"]
        status = "READY" if validation["hypotheses"]["ok"] else "INVALID_OUTPUT"
    journal.record("refinement_completed", thread_id=identity, state=status, validation=validation,
                   decision_summary=journal.decision_summary(payload))
    return {"state": status, "feedback": state["feedback"], "payload": payload,
            "validation": validation, "agent_invocations": state.get("invocations", []),
            "retrieval": state.get("retrieval"), "config": asdict(config),
            "workflow": {"engine": "langgraph", "thread_id": identity,
                         "checkpoint": str(checkpoint_path) if checkpoint_path else None}}
