from __future__ import annotations

import argparse
import json
import os
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--symbol", action="append")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--model", default="gpt-5.6-luna")
    parser.add_argument("--effort", default="medium")
    parser.add_argument("--seed", type=int, default=1729)
    parser.add_argument("--refinement-rounds", type=int, default=2)
    parser.add_argument("--strategy-source", type=Path)
    args = parser.parse_args()
    package = Path(__file__).resolve().parent
    data_root = args.data_root.expanduser().resolve()
    output = args.output.expanduser().resolve()
    if (output / "research_run.json").exists():
        parser.error("Use a new output directory; this run already exists")
    output.mkdir(parents=True, exist_ok=True)
    spec = json.loads((package / "configs/us_market.json").read_text())
    spec["data_root"] = str(data_root)
    spec["observation_profile"] = str(package / "configs/us_observation_profile.json")
    spec_path = output / "us_market.json"
    spec_path.write_text(json.dumps(spec, indent=2) + "\n")

    os.environ["FRAMEWORK_MARKET"] = str(spec_path)
    os.environ["TICK_ROOT"] = str(data_root)
    os.environ.setdefault("FRAMEWORK_DATE_CHUNK", "1")
    os.environ.setdefault("FRAMEWORK_CONTRACT_BATCH", "4")
    from framework import catalog
    from framework.workflows.free_research import FreeResearchRequest, run
    from framework.workflows.us_profile import profile

    symbols = tuple(args.symbol or (
        "AAPL", "AMZN", "GOOGL", "INTC", "IREN", "KLAC", "MSFT", "MU", "NVDA", "PLTR"))
    discovery = ("20260817", "20260818", "20260819", "20260820", "20260821")
    validation = ("20260824", "20260825", "20260826", "20260827", "20260828")
    test = ("20260831", "20260901", "20260902", "20260903", "20260904")
    request = FreeResearchRequest(
        symbols=symbols,
        symbols_by_date={date: symbols for date in (*discovery, *validation, *test)},
        discovery_dates=discovery, validation_dates=validation, final_dates=test,
        strategy_source=args.strategy_source,
        strategy_count=2, variants_per_hypothesis=2,
        execution_profile=profile(fee_bps=catalog.FEE_BPS),
        model=args.model, effort=args.effort, optuna_seed=args.seed,
        workers=args.workers, optuna_processes=4,
        trials_per_strategy=24, refinement_trials_per_strategy=24,
        refinement_rounds=args.refinement_rounds, refinement_max_proposals=2,
        refinement_populations=("FILLED_ONLY",),
        spread_floor_bps=(), spread_floor_quantiles=(), spread_floor_ticks=(),
        exit_search=True,
        memory_path=str(output / "agent_memory.json"),
        select_on_validation=True,
    )
    result = run(request, output, root=data_root)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
