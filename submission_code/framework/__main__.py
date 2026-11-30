from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from .config import TICK_ROOT, REPO, now_utc, write_json
from .workflows.free_research import (REFINEMENT_POPULATIONS, FreeResearchRequest,
                                      run as run_free_research)
from . import memory as agent_memory


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="python -m framework")
    commands = root.add_subparsers(dest="command", required=True)

    research = commands.add_parser(
        "research",
        help=("Search and refine Agent-generated LONG entry conditions on Discovery, then "
              "replay unchanged on Validation/Final."),
    )
    research.add_argument("--output", required=True, type=Path)
    research.add_argument(
        "--memory", type=Path, default=None,
        help="Agent memory file. Supply frozen units and OOS results from preceding runs to generation and refinement, "
             "this run append the results. defaults to --output beside agent_memory.json. is always enabled")
    research.add_argument(
        "--memory-past-only", action="store_true",
        help="Expose only memory entries dated before the first day of the current run. Intended for rolling experiments and registered runs. "
             "By default, exclude only entries overlapping the current run input dates.")
    universe = research.add_mutually_exclusive_group(required=True)
    universe.add_argument("--symbol", action="append")
    universe.add_argument("--all-stocks", action="store_true", help="All ST stocks by date; record missing inputs separately.")
    research.add_argument("--tick-root", type=Path, default=TICK_ROOT)
    research.add_argument("--discovery-date", action="append", required=True)
    research.add_argument("--validation-date", action="append", required=True)
    research.add_argument(
        "--final-date", "--backtest-date", dest="final_date", action="append", required=True
    )
    research.add_argument(
        "--strategy-source", type=Path,
        help="Use saved entry-condition JSON unchanged instead of calling the Agent.",
    )
    research.add_argument("--strategy-count", type=int, default=8)
    research.add_argument("--variants-per-hypothesis", type=int, choices=(2, 3, 4))
    research.add_argument("--oos2-start", help="OOS2 start date YYYYMMDD, NAS additional quote-snapshot evaluation")
    research.add_argument("--oos2-end", help="OOS2 end date YYYYMMDD")
    research.add_argument("--oos2-root", type=Path, default=REPO / "data/nas_orderbook_preprocessed")
    research.add_argument("--model", default="gpt-5.6-luna")
    research.add_argument("--effort", default="medium")
    research.add_argument(
        "--agent-timeout", type=int, default=480,
        help="Time limit in seconds per Agent call. Increase for large prompts or high reasoning effort.",
    )
    research.add_argument(
        "--trials-per-strategy", type=int, default=50,
        help="Maximum parameter-grid size per strategy. The entire grid is evaluated",
    )
    research.add_argument(
        "--optuna-processes", type=int, default=4,
        help="number of concurrent Optuna backtest processes",
    )
    research.add_argument("--portfolio-mode", choices=("fixed", "compound"), default="fixed",
                          help="Initial cash is KRW 10 million. Fixed mode uses up to KRW 1 million per trade; compound mode uses 10%% of account equity.")
    research.add_argument("--exit-profile", choices=("trailing900", "trailing", "ask1"), default="trailing900",
                          help="trailing900 is the default. highest ASK1 −20bp trailing limit order without a stop loss 900 seconds ASK1 following "
                               "repost and, use a market order at expiry. trailing uses the canonical(highest ASK1 −30bp trailing, stop loss −120bp, limit order 60 seconds). "
                               "ask1 immediately after the buy fill ASK1 post a fixed limit sell at that price for spread capture")
    research.add_argument("--exit-search", action=argparse.BooleanOptionalAction, default=True,
                          help="For each parent frozen on Discovery, evaluate the exit catalog 224 cells and --exit-profile exits on Discovery dates "
                               "and select the exit with maximum account net profit. Refined children inherit that exit. "
                               "To disable --no-exit-search")
    research.add_argument(
        "--activity-floor-per-minute", type=str, default="",
        help="Activity-threshold grid in trade ticks per minute, comma-separated, e.g. 50,65,80. For each variant and refined child, "
             "attach trade_rate_session > threshold and search the threshold with Optuna. Disabled by default.",
    )
    research.add_argument("--max-open-orders", type=int, default=10,
                          help="concurrent orders(positions+pending buys) maximum. default 10. Post simultaneous signals by strength and "
                               "replace a weaker pending order when all slots are occupied. 0 disables this(first come, first served)")
    research.add_argument("--close-guard", action=argparse.BooleanOptionalAction, default=True,
                          help="Session closing rules. 15:15 stop new entries after 15:17 begin liquidation at(when following the quote 15:19 until), "
                               "15:19 sell remaining quantity at market from. To disable --no-close-guard")
    research.add_argument("--optuna-seed", type=int, default=1729)
    research.add_argument(
        "--refinement-rounds", type=int, default=1,
        help="Number of Discovery loss-ledger refinement rounds. Zero skips refinement; maximum 10.",
    )
    research.add_argument(
        "--refinement-trials-per-strategy", type=int, default=200,
        help="Maximum parameter-grid size per refined child. Children declare and search new thresholds, allowing a wider grid than initial generation",
    )
    research.add_argument(
        "--refinement-max-proposals", type=int, default=3,
        help="Maximum entry expressions generated by the Refinement Agent per branch.",
    )
    research.add_argument(
        "--refinement-population", action="append", choices=REFINEMENT_POPULATIONS,
        help="Loss-ledger population. If omitted, use both ALL_DECISIONS and FILLED_ONLY.",
    )
    research.add_argument(
        "--workers", type=int, default=8,
        help="Number of backtest workers shared by the Optuna processes.",
    )

    memory = commands.add_parser(
        "memory", help="Collect frozen units and OOS results from preceding runs into an Agent memory file.")
    memory.add_argument("--experiment", action="append", required=True, type=Path,
                        help="run output directory (repeated)")
    memory.add_argument("--out", required=True, type=Path)

    cache = commands.add_parser(
        "common-stock-cache",
        help="Prepare only the raw tick-array cache for all stocks required by the research.",
    )
    source = cache.add_mutually_exclusive_group(required=True)
    source.add_argument("--listing", type=Path)
    source.add_argument("--stock-batch", action="store_true")
    cache.add_argument("--date", action="append", required=True)
    cache.add_argument("--output", required=True, type=Path)
    cache.add_argument("--tick-root", type=Path, default=TICK_ROOT)
    cache.add_argument("--workers", type=int, default=1)
    return root


def main() -> int:
    args = parser().parse_args()
    if args.command == "research":
        import fcntl
        args.output.mkdir(parents=True, exist_ok=True)
        lock = (args.output / "run.lock").open("a")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if (args.output / "research_run.json").exists():
            raise ValueError("Cannot overwrite a completed experiment directory")
        if bool(args.oos2_start) != bool(args.oos2_end):
            raise ValueError("oos2-start and oos2-end must be specified together")
        if args.oos2_start and (args.oos2_start > args.oos2_end or args.oos2_start <= max(args.final_date)):
            raise ValueError("OOS2 dates must follow Final dates.")
        write_json(args.output / "status.json", {"state": "PREPARING_UNIVERSE", "pid": os.getpid(), "updated_at": now_utc()})
        by_date = None
        if args.all_stocks:
            from .modules.common_stock_cache import research_universe
            by_date = research_universe([*args.discovery_date, *args.validation_date, *args.final_date],
                args.tick_root, args.output / "universe.json", workers=args.workers)
            symbols = tuple(sorted(set().union(*map(set, by_date.values()))))
        else:
            symbols = tuple(args.symbol)
        request = FreeResearchRequest(
                symbols=symbols,
                symbols_by_date=by_date,
                discovery_dates=tuple(args.discovery_date),
                validation_dates=tuple(args.validation_date),
                final_dates=tuple(args.final_date),
                strategy_source=args.strategy_source,
                strategy_count=int(args.strategy_count),
                variants_per_hypothesis=args.variants_per_hypothesis,
                model=str(args.model),
                effort=str(args.effort),
                agent_timeout_seconds=int(args.agent_timeout),
                workers=int(args.workers),
                trials_per_strategy=int(args.trials_per_strategy),
                activity_floor_per_minute=tuple(float(x) for x in args.activity_floor_per_minute.split(",") if x.strip()),
                memory_path=str(args.memory) if args.memory else None,
                memory_past_only=bool(args.memory_past_only),
                optuna_processes=int(args.optuna_processes),
                optuna_seed=int(args.optuna_seed),
                portfolio_mode=args.portfolio_mode,
                exit_profile=args.exit_profile,
                exit_search=bool(args.exit_search),
                max_open_orders=(int(args.max_open_orders) or None),
                close_guard=bool(args.close_guard),
                refinement_rounds=int(args.refinement_rounds),
                refinement_max_proposals=int(args.refinement_max_proposals),
                refinement_trials_per_strategy=int(args.refinement_trials_per_strategy),
                refinement_populations=tuple(
                    args.refinement_population or REFINEMENT_POPULATIONS),
        )
        try:
            result = run_free_research(request, args.output, root=args.tick_root)
            if args.oos2_start:
                from .workflows import oos2
                dates = sorted(p.name for p in args.oos2_root.iterdir() if p.is_dir()
                               and len(p.name) == 8 and p.name.isdigit()
                               and args.oos2_start <= p.name <= args.oos2_end)
                write_json(args.output / "status.json", {"state": "OOS2_RUNNING", "pid": os.getpid(), "updated_at": now_utc()})
                extra = oos2.run(args.output, dates, args.oos2_root, args.tick_root, workers=args.workers)
                result = {**result, "state": extra["payload"]["state"],
                          "artifacts": {**result["artifacts"], "oos2_replay_set": extra["artifact_id"]}}
            write_json(args.output / "status.json", {"state": result["state"], "pid": os.getpid(), "updated_at": now_utc(), "artifacts": result["artifacts"]})
        except BaseException as error:
            write_json(args.output / "status.json", {"state": "ERROR", "error": repr(error), "pid": os.getpid(), "updated_at": now_utc()})
            raise
        print(json.dumps({
            "state": result["state"], "artifacts": result["artifacts"],
            "output": str(args.output),
        }, ensure_ascii=False, indent=2))
        return 0

    if args.command == "memory":
        entries = agent_memory.load(args.out)
        for experiment in args.experiment:
            entries = agent_memory.merge(entries, agent_memory.build_entries(experiment))
        agent_memory.save(args.out, entries)
        print(json.dumps({"out": str(args.out), "entries": len(entries)}, ensure_ascii=False))
        return 0
    if args.command == "common-stock-cache":
        from .modules import common_stock_cache

        result = common_stock_cache.materialize(
            args.listing,
            args.date,
            profile_store=args.output,
            root=args.tick_root,
            stock_batch=bool(args.stock_batch),
            raw_only=True,
            workers=int(args.workers),
        )
        print(json.dumps({
            "state": result["state"], "scope": result["scope"],
            "manifest": result["manifest"],
        }, ensure_ascii=False, indent=2))
        return 0

    raise ValueError(f"Unknown command: {args.command}")


if __name__ == "__main__":
    raise SystemExit(main())
