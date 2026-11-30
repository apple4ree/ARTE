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
CONDITIONS = (1, 2)


def quantile_features() -> tuple[str, ...]:
    
    out = []
    for name in catalog.FEATURES:
        kinds = getattr(catalog.feature_use_policy(name), "threshold_kinds", ())
        if "rolling_prior_100_ticks_quantile" in kinds:
            out.append(name)
    return tuple(out)


def draw(rng: random.Random, index: int, features: tuple[str, ...]) -> dict[str, Any]:
    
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
            "rationale": "random search. Neither a human nor LLM selected this expression.",
            "baseline_source": "random draw over the catalog quantile-threshold space",
            "entry_expression": {"op": "all", "args": args},
            "parameters": parameters, "claims": []}


def prepare(raw, floors, profile, symbols_by_date, rng):
    
    strategy, errors = F.validate_strategy(raw, require_path_prediction=False)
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
    floors = ()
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
        "budget_note": "Number of cells evaluated on Discovery draws matches. LLM Report in the caption if it differs from the pipeline",
        "candidates": {k: {"title": v["strategy"]["title"], "parameters": v["parameters"]}
                       for k, v in units.items()}})
    print(f"candidate {len(units)} items · rejected {len(skipped)} items · feature space {len(features)} items", flush=True)

    started = time.monotonic()
    discovery = replay_all(units, symbols, context["discovery_dates"], output / "01_discovery",
                           args.workers, root)
    ranked = sorted(((net(discovery[k]), k) for k in units if net(discovery[k]) is not None),
                    key=lambda item: (-item[0], item[1]))
    write_json(output / "01_discovery/ranking.json",
               {"scored": len(ranked), "ranking": [{"strategy_id": k, "net_pnl_krw": v} for v, k in ranked]})
    print(f"Discovery complete {(time.monotonic() - started) / 3600:.2f} time · scored candidates {len(ranked)} items", flush=True)
    if not ranked:
        raise SystemExit("No candidates scored on Discovery")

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
        raise SystemExit("No candidates scored on Validation")
    chosen = picked[0][1]
    print(f"Validation selection: {chosen} (evaluation ${picked[0][0]:,.0f})", flush=True)

    frozen = units[chosen]
    request = F.FreeResearchRequest(
        symbols=symbols, discovery_dates=tuple(context["discovery_dates"]),
        validation_dates=tuple(context["validation_dates"]),
        final_dates=tuple(context["final_dates"]), symbols_by_date=by_date,
        execution_profile=profile, workers=args.workers, portfolio_mode="fixed")
    unit, searched = F._search_exit(frozen, request, symbols, output / "03_exit", F.replay_variant, root)
    write_json(output / "03_exit/exit_search.json", unit)
    print(f"exit selection: {unit['selected_exit']} (reference ${unit['base_net_pnl_krw']:,.0f} "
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
    print(f"complete {(time.monotonic() - started) / 3600:.2f} time · Test {account.get('total_return', 0) * 100:+.2f}% "
          f"· MDD {account.get('max_drawdown', 0) * 100:.2f}%", flush=True)


if __name__ == "__main__":
    main()
