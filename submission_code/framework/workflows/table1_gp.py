from __future__ import annotations

import argparse
import copy
import json
import random
import time
from pathlib import Path
from typing import Any

from ..config import now_utc, read_json, write_json
from . import free_research as F
from . import table1_search as S

ELITE_SHARE = 0.25
MUTATION_RATE = 0.5


def genome(unit) -> dict[str, Any]:
    
    out = []
    args = unit["strategy"]["entry_expression"]["args"][0]["args"]
    values = unit["parameters"]
    for node in args:
        name = node["value"].split(":", 1)[1]
        out.append({"feature": node["input"]["primitive_id"],
                    "comparator": node["comparator"], "quantile": values[name]})
    return out


def build(genes, index, floors, profile, by_date, rng):
    
    args, parameters = [], []
    for slot, gene in enumerate(genes):
        name = f"gp{index:03d}_q{slot}"
        args.append({"op": "compare", "input": {"op": "primitive", "primitive_id": gene["feature"]},
                     "comparator": gene["comparator"], "value": f"UNRESOLVED:{name}"})
        parameters.append({"name": name, "kind": "rolling_quantile", "values": [gene["quantile"]]})
    raw = {"strategy_id": f"GP{index:03d}",
           "title": " and ".join(f"{g['feature']} {g['comparator']} q" for g in genes),
           "rationale": "symbolic search(GP). Neither a human nor LLM selected this expression.",
           "baseline_source": "genetic programming over the catalog quantile-threshold space",
           "entry_expression": {"op": "all", "args": args},
           "parameters": parameters, "claims": []}
    return S.prepare(raw, floors, profile, by_date, rng)


def mutate(genes, rng, features):
    
    out = [dict(g) for g in genes]
    gene = out[rng.randrange(len(out))]
    choice = rng.choice(("feature", "comparator", "quantile"))
    if choice == "feature":
        gene["feature"] = rng.choice(features)
    elif choice == "comparator":
        gene["comparator"] = "<" if gene["comparator"] == ">" else ">"
    else:
        gene["quantile"] = rng.choice(S.QUANTILES)
    return out


def crossover(a, b, rng):
    
    pool = [dict(g) for g in a] + [dict(g) for g in b]
    rng.shuffle(pool)
    size = rng.choice(S.CONDITIONS)
    picked, seen = [], set()
    for gene in pool:
        if gene["feature"] in seen:
            continue
        seen.add(gene["feature"])
        picked.append(gene)
        if len(picked) == size:
            break
    return picked or [dict(pool[0])]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--population", type=int, default=16)
    parser.add_argument("--generations", type=int, default=4)
    parser.add_argument("--finalists", type=int, default=8)
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--seed", type=int, default=20261007)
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
    features = S.quantile_features()

    index = 0
    population, scored_all, history = [], {}, []
    while len(population) < args.population:
        unit, errors = build(genome_random(rng, features), index, floors, profile, by_date, rng)
        index += 1
        if unit is not None:
            population.append(unit)
    started = time.monotonic()
    for generation in range(args.generations):
        batch = {str(u["strategy"]["strategy_id"]): u for u in population}
        got = S.replay_all(batch, symbols, context["discovery_dates"],
                           output / f"01_discovery/gen{generation:02d}", args.workers, root)
        ranked = sorted(((S.net(got[k]), k) for k in batch if S.net(got[k]) is not None),
                        key=lambda item: (-item[0], item[1]))
        for value, key in ranked:
            scored_all[key] = (value, batch[key])
        history.append({"generation": generation, "scored": len(ranked),
                        "best": ranked[0][0] if ranked else None,
                        "ranking": [{"strategy_id": k, "net_pnl_krw": v} for v, k in ranked]})
        print(f"generation {generation}: score {len(ranked)}/{len(batch)} · highest "
              f"${ranked[0][0]:,.0f}" if ranked else f"generation {generation}: no score", flush=True)
        if generation == args.generations - 1:
            break
        elites = [scored_all[k][1] for _, k in ranked[:max(1, round(len(ranked) * ELITE_SHARE))]]
        population = [copy.deepcopy(u) for u in elites]
        while len(population) < args.population:
            a, b = rng.choice(elites), rng.choice(elites)
            genes = crossover(genome(a), genome(b), rng)
            if rng.random() < MUTATION_RATE:
                genes = mutate(genes, rng, features)
            unit, errors = build(genes, index, floors, profile, by_date, rng)
            index += 1
            if unit is not None:
                population.append(unit)
    write_json(output / "01_discovery/history.json", {
        "created_at": now_utc(), "seed": args.seed, "population": args.population,
        "generations": args.generations, "evaluations": len(scored_all),
        "elite_share": ELITE_SHARE, "mutation_rate": MUTATION_RATE,
        "feature_space": list(features), "quantiles": list(S.QUANTILES),
        "budget_note": "evaluation count = population × generations. random-search draws match",
        "history": history})
    print(f"Discovery complete {(time.monotonic()-started)/3600:.2f} time · evaluation {len(scored_all)} items", flush=True)

    best = sorted(scored_all.items(), key=lambda item: (-item[1][0], item[0]))[:args.finalists]
    finalists = {k: u for k, (_, u) in best}
    validation = S.replay_all(finalists, symbols, context["validation_dates"],
                              output / "02_validation_selection", args.workers, root)
    picked = sorted(((S.net(validation[k]), k) for k in finalists if S.net(validation[k]) is not None),
                    key=lambda item: (-item[0], item[1]))
    write_json(output / "02_validation_selection/selection.json", {
        "selected_before_test": True,
        "selection": "highest complete Validation account net P&L; strategy ID breaks ties",
        "finalists": [{"strategy_id": k, "discovery_net_pnl_krw": v} for k, (v, _) in best],
        "validation": [{"strategy_id": k, "validation_net_pnl_krw": v} for v, k in picked]})
    if not picked:
        raise SystemExit("No candidates scored on Validation")
    chosen = picked[0][1]
    print(f"Validation selection: {chosen} (evaluation ${picked[0][0]:,.0f})", flush=True)

    frozen = finalists[chosen]
    request = F.FreeResearchRequest(
        symbols=symbols, discovery_dates=tuple(context["discovery_dates"]),
        validation_dates=tuple(context["validation_dates"]),
        final_dates=tuple(context["final_dates"]), symbols_by_date=by_date,
        execution_profile=profile, workers=args.workers, portfolio_mode="fixed")
    cell, searched = F._search_exit(frozen, request, symbols, output / "03_exit", F.replay_variant, root)
    write_json(output / "03_exit/exit_search.json", cell)
    print(f"exit selection: {cell['selected_exit']} (reference ${cell['base_net_pnl_krw']:,.0f} "
          f"→ ${cell['selected_net_pnl_krw']:,.0f})", flush=True)

    final_batch = {chosen: searched}
    got_val = S.replay_all(final_batch, symbols, context["validation_dates"], output / "04_validation",
                           args.workers, root)
    got_test = S.replay_all(final_batch, symbols, context["final_dates"], output / "05_test",
                            args.workers, root)
    account = (got_test[chosen].get("metrics") or {}).get("portfolio") or {}
    daily = [d["return"] for d in account.get("daily_returns") or []]
    mean = sum(daily) / len(daily) if daily else 0.0
    var = sum((x - mean) ** 2 for x in daily) / (len(daily) - 1) if len(daily) > 1 else 0.0
    write_json(output / "result.json", {
        "method": "gp", "selected_strategy_id": chosen, "created_at": now_utc(),
        "strategy": frozen["strategy"], "parameters": frozen["parameters"],
        "exit": cell["selected_exit"], "evaluations": len(scored_all),
        "population": args.population, "generations": args.generations,
        "return_pct": account.get("total_return", 0.0) * 100,
        "mdd_pct": account.get("max_drawdown", 0.0) * 100,
        "daily_sharpe": (mean / var ** 0.5) if var > 0 else None,
        "validation_net_pnl": S.net(got_val[chosen]), "account": account})
    print(f"complete {(time.monotonic()-started)/3600:.2f} time · Test {account.get('total_return',0)*100:+.2f}% "
          f"· MDD {account.get('max_drawdown',0)*100:.2f}%", flush=True)


def genome_random(rng, features):
    picked = rng.sample(features, rng.choice(S.CONDITIONS))
    return [{"feature": f, "comparator": rng.choice(S.COMPARATORS),
             "quantile": rng.choice(S.QUANTILES)} for f in picked]


if __name__ == "__main__":
    main()
