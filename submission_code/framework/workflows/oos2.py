from __future__ import annotations

import copy
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq

from ..config import now_utc, read_json, sha256_file, sha256_json, write_json
from ..contracts.artifacts import create_artifact, read_artifact, write_artifact
from . import free_research as F


def stock_universe(dates, root, classification_root):
    classification, sources = {}, []
    for path in sorted(Path(classification_root).glob("*/stock_batch_*.parquet")):
        if path.parent.name >= min(dates):
            continue
        table = pq.read_table(path, columns=["issue_code", "asset_type"])
        classification.update(zip(table["issue_code"].to_pylist(), table["asset_type"].to_pylist()))
        sources.append({"path": str(path), "sha256": sha256_file(path)})
    if not classification:
        raise ValueError("OOS2 Stock classification table is missing")
    by_date, coverage = {}, []
    stocks = {s for s, kind in classification.items() if kind == "ST"}
    for date in dates:
        found = {p.name.split("_")[0] for p in (Path(root) / date).glob("*_orderbook.parquet")}
        by_date[date] = sorted(found & stocks)
        coverage.append({"date": date, "included": len(by_date[date]),
                         "unclassified": sorted(found - set(classification)),
                         "classified_stocks_without_file": sorted(stocks - found),
                         "known_market_start": {"20260722": "11:06:55", "20260813": "10:09:05"}.get(date, "09:00:00")})
        if not by_date[date]:
            raise ValueError(f"OOS2 Stock files are missing: {date}")
    return by_date, {"classification_sources": sources, "coverage": coverage,
                     "classification_policy": "latest_available_pre_OOS2_ST; unclassified excluded and reported"}


def run(output, dates, root, classification_root, *, workers=8):
    output, root = Path(output), Path(root)
    dates = sorted(set(dates))
    context = read_json(output / "00_research_context.json")["payload"]
    if not dates or min(dates) <= max(context["final_dates"]):
        raise ValueError("OOS2 Dates must be OOS must be later")
    source_path = output / "04_frozen_strategies.json"
    frozen = read_artifact(source_path)
    units = copy.deepcopy(frozen["payload"]["units"])
    if not units:
        raise ValueError("OOS2 No frozen strategies to replay")
    stage = output / "07_oos2"
    if (stage / "oos2_artifact.json").exists():
        raise ValueError("completed OOS2 Results already exist")
    by_date, coverage = stock_universe(dates, root, classification_root)
    for unit in units.values():
        unit["symbols_by_date"] = by_date
        profile = unit["execution_profile"]
        profile["input_format"] = "nas_snapshot"
        profile["profile_id"] = "CANONICAL_PORTFOLIO_QUOTE_PROXY_V1"
        profile["input_replacement"] = {
            "signals": "same-price L1 depth-decrease proxy",
            "execution": "zero observed-trade credit; native unexplained-depth-decrease queue only",
            "interpretation": "additional quote-snapshot evaluation. Separate from source-tick fill validation"}
        profile.pop("profile_sha256", None)
        profile["profile_sha256"] = sha256_json(profile)[:16]
    write_json(stage / "launch.json", {"created_at": now_utc(), "dates": dates,
        "root": str(root), "source_sha256": sha256_file(source_path),
        "source_artifact_id": frozen["artifact_id"], "runtime_identity": F.runtime_identity(),
        "strategy_parameters_changed": False, "selected_using_this_period": False,
        "symbols_by_date": by_date, **coverage})
    write_json(stage / "frozen_strategies.json", {"source_artifact_id": frozen["artifact_id"], "units": units})
    symbols = sorted(set().union(*map(set, by_date.values())))
    summaries = F.replay_variant_batch(units, symbols, dates, stage / "batch", workers, root)
    for key, summary in summaries.items():
        write_json(stage / "units" / key / "summary.json", summary)
    errors = [key for key, summary in summaries.items() if summary["state"] != "BACKTEST_COMPLETE"]
    artifact = create_artifact("oos2_replay_set", {
        "state": "OOS2_COMPLETE" if not errors else "OOS2_ERROR", "errors": errors,
        "dates": dates, "units": summaries, "input_format": "nas_snapshot",
        "strategy_changed_after_freeze": False, "oos_used_for_selection": False, **coverage,
    }, parents={"frozen_strategy_set": frozen["artifact_id"]})
    write_artifact(stage / "oos2_artifact.json", artifact)
    rows = [{"strategy_id": key, **summary.get("metrics", {}).get("portfolio", {})}
            for key, summary in summaries.items()]
    pd.DataFrame(rows).to_csv(stage / "summary.csv", index=False)
    if errors:
        raise RuntimeError(f"OOS2 Execution error: {errors}")
    return artifact
