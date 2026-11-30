"""Table 1 의 무작위 추출·GP 칸. LLM 없이 **같은 탐색 공간**에서 진입식을 찾는다.

LLM 비교군과 다른 점은 생성기 하나뿐이다 — 같은 틱 원본, 같은 날짜, 같은 체결 모델,
같은 청산 탐색, 같은 계좌. 그래야 차이가 온전히 "누가 식을 만들었나" 에서 온다.

    .venv/bin/python -m framework.workflows.table1_search --method random \
        --context <00_research_context.json> --output <dir> --draws 64 --workers 12

절차 (우리 파이프라인과 같은 순서로 맞춘다)
  1. 후보 `--draws` 개를 뽑아 **발굴** 날에 일괄 재생한다. 파라미터도 뽑으므로 Optuna 를 돌리지 않는다
  2. 발굴 순이익 상위 `--finalists` 개를 **검증** 날에 재생해 검증 순이익 최대를 고른다
  3. 고른 하나에 **청산 탐색**을 돌린다 (spec 격자 + 기준)
  4. 그 청산으로 검증·Test 를 다시 재생해 기록한다

예산은 `--draws` 가 전부다. LLM 파이프라인이 발굴에서 평가한 칸 수보다 작으면 그대로 적는다 —
숨기면 비교가 성립하지 않는다.
"""
from __future__ import annotations

import argparse
import json
import random
import time
from pathlib import Path
from typing import Any

from .. import baselines, catalog, exits
from ..config import now_utc, read_json, write_json
from . import free_research as F

COMPARATORS = ("<", ">")
QUANTILES = (0.1, 0.2, 0.3, 0.7, 0.8, 0.85, 0.9, 0.95)
CONDITIONS = (1, 2)          # AND 로 엮는 조건 수. 3 이상은 통과 구간이 너무 좁아 체결이 안 난다


def quantile_features() -> tuple[str, ...]:
    """정책이 종목별 직전 100틱 분위 문턱을 허용하는 feature. 절대 bp 문턱은 미국에서 뜻이 달라진다."""
    out = []
    for name in catalog.FEATURES:
        kinds = getattr(catalog.feature_use_policy(name), "threshold_kinds", ())
        if "rolling_prior_100_ticks_quantile" in kinds:
            out.append(name)
    return tuple(out)


def draw(rng: random.Random, index: int, features: tuple[str, ...]) -> dict[str, Any]:
    """후보 하나. `baselines.py` 의 식과 같은 모양이라 같은 검사를 통과한다."""
    picked = rng.sample(features, rng.choice(CONDITIONS))
    args, parameters = [], []
    for slot, feature in enumerate(picked):
        name = f"rs{index:03d}_q{slot}"
        args.append({"op": "compare", "input": {"op": "primitive", "primitive_id": feature},
                     "comparator": rng.choice(COMPARATORS), "value": f"UNRESOLVED:{name}"})
        parameters.append({"name": name, "kind": "rolling_quantile",
                           "values": [rng.choice(QUANTILES)]})
    return {"strategy_id": f"RS{index:03d}",
            "title": " and ".join(f"{a['input']['primitive_id']} {a['comparator']} q" for a in args),
            "rationale": "무작위 추출. 사람도 LLM 도 이 식을 고르지 않았다.",
            "baseline_source": "random draw over the catalog quantile-threshold space",
            "entry_expression": {"op": "all", "args": args},
            "parameters": parameters, "claims": []}


def prepare(raw, floors, profile, symbols_by_date, rng):
    """식 하나를 재생 가능한 unit 으로. 비용 게이트는 프레임워크가 덧대고 값은 무작위로 고른다."""
    gated = F.with_spread_floor(raw, floors) if floors else raw
    strategy, errors = F.validate_strategy(gated, require_path_prediction=False)
    if errors:
        return None, errors
    values = {}
    for item in strategy["parameters"]:
        choices = list(item["values"])
        values[item["name"]] = rng.choice(choices) if len(choices) > 1 else choices[0]
    return F._frozen_strategy(strategy, values, profile, symbols_by_date), []


def replay_all(units, symbols, dates, output, workers, root):
    return F.replay_variant_batch(units, symbols, dates, Path(output), int(workers), Path(root))


def net(summary):
    return F._objective(summary or {})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--method", choices=("random",), default="random")
    parser.add_argument("--context", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--draws", type=int, default=64)
    parser.add_argument("--finalists", type=int, default=8)
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--seed", type=int, default=20261005)
    args = parser.parse_args()

    context = read_json(args.context)["payload"]
    root = Path(context["market"]["data_root"])
    profile = context["optimizer"]["execution_profile"]
    floors = tuple(context["optimizer"]["spread_floor_bps"])
    symbols = tuple(context["symbols"])
    by_date = context["symbols_by_date"]
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    rng = random.Random(args.seed)
    features = quantile_features()

    units, skipped = {}, []
    while len(units) < args.draws:
        unit, errors = prepare(draw(rng, len(units) + len(skipped), features),
                               floors, profile, by_date, rng)
        if unit is None:
            skipped.append(errors)
            continue
        units[str(unit["strategy"]["strategy_id"])] = unit
    write_json(output / "candidates.json", {
        "created_at": now_utc(), "method": args.method, "seed": args.seed,
        "draws": args.draws, "finalists": args.finalists,
        "feature_space": list(features), "quantiles": list(QUANTILES),
        "conditions": list(CONDITIONS), "rejected_draws": len(skipped),
        "budget_note": "발굴에서 평가한 칸 수는 draws 와 같다. LLM 파이프라인과 다르면 캡션에 적는다",
        "candidates": {k: {"title": v["strategy"]["title"], "parameters": v["parameters"]}
                       for k, v in units.items()}})
    print(f"후보 {len(units)}개 · 거절 {len(skipped)}개 · feature 공간 {len(features)}개", flush=True)

    started = time.monotonic()
    discovery = replay_all(units, symbols, context["discovery_dates"], output / "01_discovery",
                           args.workers, root)
    ranked = sorted(((net(discovery[k]), k) for k in units if net(discovery[k]) is not None),
                    key=lambda item: (-item[0], item[1]))
    write_json(output / "01_discovery/ranking.json",
               {"scored": len(ranked), "ranking": [{"strategy_id": k, "net_pnl_krw": v} for v, k in ranked]})
    print(f"발굴 끝 {(time.monotonic() - started) / 3600:.2f}시간 · 점수 난 후보 {len(ranked)}개", flush=True)
    if not ranked:
        raise SystemExit("발굴에서 점수가 난 후보가 없다")

    finalists = {k: units[k] for _, k in ranked[:args.finalists]}
    validation = replay_all(finalists, symbols, context["validation_dates"],
                            output / "02_validation_selection", args.workers, root)
    picked = sorted(((net(validation[k]), k) for k in finalists if net(validation[k]) is not None),
                    key=lambda item: (-item[0], item[1]))
    write_json(output / "02_validation_selection/selection.json", {
        "selected_before_test": True,
        "selection": "highest complete Validation account net P&L; strategy ID breaks ties",
        "finalists": [{"strategy_id": k, "discovery_net_pnl_krw": v} for v, k in ranked[:args.finalists]],
        "validation": [{"strategy_id": k, "validation_net_pnl_krw": v} for v, k in picked]})
    if not picked:
        raise SystemExit("검증에서 점수가 난 후보가 없다")
    chosen = picked[0][1]
    print(f"검증 선택: {chosen} (검증 ${picked[0][0]:,.0f})", flush=True)

    frozen = units[chosen]
    request = F.FreeResearchRequest(
        symbols=symbols, discovery_dates=tuple(context["discovery_dates"]),
        validation_dates=tuple(context["validation_dates"]),
        final_dates=tuple(context["final_dates"]), symbols_by_date=by_date,
        execution_profile=profile, workers=args.workers, portfolio_mode="fixed")
    unit, searched = F._search_exit(frozen, request, symbols, output / "03_exit", F.replay_variant, root)
    write_json(output / "03_exit/exit_search.json", unit)
    print(f"청산 선택: {unit['selected_exit']} (기준 ${unit['base_net_pnl_krw']:,.0f} "
          f"→ ${unit['selected_net_pnl_krw']:,.0f})", flush=True)

    final_units = {chosen: searched}
    got_val = replay_all(final_units, symbols, context["validation_dates"], output / "04_validation",
                         args.workers, root)
    got_test = replay_all(final_units, symbols, context["final_dates"], output / "05_test",
                          args.workers, root)
    account = (got_test[chosen].get("metrics") or {}).get("portfolio") or {}
    daily = [d["return"] for d in account.get("daily_returns") or []]
    mean = sum(daily) / len(daily) if daily else 0.0
    var = sum((x - mean) ** 2 for x in daily) / (len(daily) - 1) if len(daily) > 1 else 0.0
    write_json(output / "result.json", {
        "method": args.method, "selected_strategy_id": chosen,
        "strategy": frozen["strategy"], "parameters": frozen["parameters"],
        "exit": unit["selected_exit"], "draws": args.draws, "finalists": args.finalists,
        "return_pct": account.get("total_return", 0.0) * 100,
        "mdd_pct": account.get("max_drawdown", 0.0) * 100,
        "daily_sharpe": (mean / var ** 0.5) if var > 0 else None,
        "daily_observations": len(daily),
        "validation_net_pnl": net(got_val[chosen]), "account": account})
    print(f"끝 {(time.monotonic() - started) / 3600:.2f}시간 · Test {account.get('total_return', 0) * 100:+.2f}% "
          f"· MDD {account.get('max_drawdown', 0) * 100:.2f}%", flush=True)


if __name__ == "__main__":
    main()
