from __future__ import annotations

from typing import Any, Mapping, Sequence

from . import catalog, data as tickdata
from .config import PRIMARY_HORIZON_SECONDS, now_utc



DIRECT = "DIRECT"
DERIVABLE = "DERIVABLE"
PROXY_ONLY = "PROXY_ONLY"
VALIDATION_ONLY = "VALIDATION_ONLY"
UNAVAILABLE = "UNAVAILABLE"
STATUSES = (DIRECT, DERIVABLE, PROXY_ONLY, VALIDATION_ONLY, UNAVAILABLE)




CAPABILITIES: dict[str, dict[str, str]] = {

    "l1_quote": {"status": DIRECT, "group": "book",
                 "evidence": "bid_price/ask_price best-level columns"},
    "multi_level_depth": {"status": DIRECT, "group": "book",
                          "evidence": f"L1~L{tickdata.N_LEVELS} price·depth"},
    "spread": {"status": DERIVABLE, "group": "book",
               "evidence": "`spread_bps` — ASK1-BID1"},
    "book_imbalance": {"status": DERIVABLE, "group": "book",
                       "evidence": "`book_imbalance` — L1 depth imbalance"},
    "depth_aggregation": {"status": DERIVABLE, "group": "book",
                          "evidence": "`level_aggregate` using operators L1~L10 aggregation"},
    "depth_beyond_l10": {"status": UNAVAILABLE, "group": "book",
                         "evidence": f"Displayed depth is recorded only through L{tickdata.N_LEVELS} levels"},
    "hidden_liquidity": {"status": UNAVAILABLE, "group": "book",
                         "evidence": "Snapshots contain only displayed liquidity. iceberg orders·and hidden liquidity are absent"},

    "trade_prints": {"status": DIRECT, "group": "trade",
                     "evidence": "buy_volume/sell_volume — `askbid_type` direction identified using"},
    "aggressor_direction": {"status": DIRECT, "group": "trade",
                            "evidence": "`askbid_type` buy-initiated trades using·sell-initiated trades identified"},
    "signed_flow": {"status": DERIVABLE, "group": "trade",
                    "evidence": "`signed_aggr_flow_20/100` — ratio of directional traded volumes"},
    "trade_extreme_prices": {"status": DIRECT, "group": "trade",
                             "evidence": "buy_max_price/sell_min_price"},

    "order_submission": {"status": UNAVAILABLE, "group": "order_event",
                         "evidence": "Snapshot data rather than an order-event log"},
    "order_cancellation": {"status": UNAVAILABLE, "group": "order_event",
                           "evidence": "same as above"},
    "order_modification": {"status": UNAVAILABLE, "group": "order_event",
                           "evidence": "same as above"},
    "queue_position": {"status": UNAVAILABLE, "group": "order_event",
                       "evidence": "order ID·Queue position is absent"},
    "participant_identity": {"status": UNAVAILABLE, "group": "order_event",
                             "evidence": "Absent from the data"},
    "order_add_cancel_decomposition": {
        "status": PROXY_ONLY, "group": "order_event",
        "evidence": "Estimated only from depth reductions unexplained by observed trades",
        "limitation": "Additions and cancellations offsetting within a snapshot interval cannot be separated"},
    "quote_repricing": {"status": DERIVABLE, "group": "order_event",
                        "evidence": "best-quote changes — `*_best_price_drop_count_50t`"},
    "displayed_depth_change": {"status": DERIVABLE, "group": "order_event",
                               "evidence": "per-level depth snapshot differences"},

    "information_arrival": {"status": UNAVAILABLE, "group": "external",
                            "evidence": "news·and disclosures are absent from this dataset"},
    "pre_anchor_volatility": {"status": UNAVAILABLE, "group": "external",
                              "evidence": "The catalog lacks a canonical prior-volatility feature value"},

    "pre_anchor_temporal_grid": {"status": DIRECT, "group": "time",
                                 "evidence": "Profiler of  -10s/-5s/-2s/-1s/0s grid"},
    "post_anchor_executable_quotes": {
        "status": VALIDATION_ONLY, "group": "time",
        "evidence": "present in the source. Available only when testing predictions during evaluation",
        "limitation": "Viewing it while writing a hypothesis exposes the answer"},
    "discovery_price_path": {
        "status": DIRECT, "group": "time",
        "evidence": "Feature Profile included in discovery anchor of BID1/ASK1 Query the path through a read-only tool interface",
        "limitation": "future maximum ASK1 containing oracle discovery data. fills·evaluation·OOS Do not interpret as performance"},
}




MEASURED = {
    "measured_at": "2026-08-20",
    "sample": "core 28 symbols first 8 items × 20260317",
    "median_quote_interval_seconds": {"min": 0.315, "max": 4.942, "spread_ratio": 15.7},
    "note": "Quote-observation intervals across stocks differ by up to 15.7 times. Therefore `100 ticks` the same expression "
            "must not be interpreted as the same financial time across stocks",
}




NOT_REAL_DATES = {"20260427": "3 stocks only, all *_synthesized_*. are not real data"}


def dataset_coverage(root=None) -> dict[str, Any]:
    
    dates = tickdata.available_dates() if root is None else tickdata.available_dates(root)
    dates = [d for d in dates if d not in NOT_REAL_DATES]
    return {"trading_days": len(dates),
            "first_date": dates[0] if dates else None,
            "last_date": dates[-1] if dates else None,
            "regime_diversity": "LIMITED",
            "note": "A short sample from one period. \"Across multiple market regimes\" the same generalization "
                    "cannot be established using these data"}


def research_capability_profile(consumed_dates: Sequence[str] = (),
                                root=None) -> dict[str, Any]:
    
    coverage = dataset_coverage(root)
    groups: dict[str, list[dict[str, str]]] = {}
    for name, item in sorted(CAPABILITIES.items()):
        groups.setdefault(item["group"], []).append(
            {"capability": name, **{k: v for k, v in item.items() if k != "group"}})
    return {
        "schema": "research_capability_profile.v1",
        "created_at": now_utc(),
        "catalog_sha256": catalog.catalog_hash(),
        "policy": (
            "This environment definition **specifies what can be claimed as observed**determines. "
            "**which financial mechanisms may be considered**does not determine."),
        "data_type": "quote snapshots + trade records (NOT a full order-event log)",
        "statuses": {
            DIRECT: "raw or canonical feature directly observable from",
            DERIVABLE: "Computable using current data and catalog operators",
            PROXY_ONLY: "The original concept is not directly observed; only restricted proxies are available",
            VALIDATION_ONLY: "Data exist but are hidden during hypothesis generation. "
                             "Used to test predictions",
            UNAVAILABLE: "Absent from the current data"},
        "capabilities": groups,
        "measurement_limits": MEASURED,
        "max_observable_depth": tickdata.N_LEVELS,
        "dataset_coverage": coverage,
        "outcome_horizon_seconds": float(PRIMARY_HORIZON_SECONDS),
        "consumed_dates": list(consumed_dates),
        "consumed_note": "These dates have already been inspected. Revised hypotheses cannot be confirmed again on these dates",
        "catalog_features": sorted(
            catalog.default_policy().grounding_visible
            - catalog.default_policy().execution_only),
    }


def experiment_environment(*, dates: Mapping[str, Sequence[str]],
                           symbols: Sequence[str] | None = None,
                           symbol_group: str | None = None,
                           selection_rule: str | None = None,
                           known_limits: Sequence[str] | None = None) -> dict[str, Any]:
    
    from . import universe

    symbols = list(symbols if symbols is not None else catalog.DEFAULT_PROFILE_SYMBOLS)
    groups = universe.members()
    used = set(symbols)
    rows = []
    for key, cluster in sorted(universe.CLUSTERS.items()):
        core = groups.get(key, [])
        picked = [s for s in core if s in used]
        rows.append({"cluster": key, "label": cluster.label,
                     "universe_size": cluster.universe_size,
                     "core_size": len(core), "used": picked,
                     "spread_bps": cluster.spread_bps})
    unclustered = sorted(used - {s for group in groups.values() for s in group})
    core_total = sum(len(g) for g in groups.values())
    coverage = dataset_coverage()
    core_sizes = sorted({row["core_size"] for row in rows})


    profile = catalog.DEFAULT_PROFILE

    by_cluster = not unclustered
    return {
        "schema": "experiment_environment.v1",
        "market": profile.market,
        "symbol_group": symbol_group or (
            f"microstructure cluster {len(universe.CLUSTERS)} items (MK01~MK07) "
            f"cores {core_total} first stocks per cluster {len(symbols) // len(rows)} items"
            if by_cluster else f"highest tick counts {len(symbols)} stock (universe250)"),
        "selection_rule": selection_rule or (
            "Take the first stocks in each cluster list. Neither random nor representative sampling — "
            "This selection rule is reproducible"
            if by_cluster else
            "stock-Sort by ticks in daily files and take the first stocks. Neither random nor representative sampling — "
            "This selection rule is reproducible"),
        "symbol_count": len(symbols),
        "symbols": symbols,
        "clusters": rows,
        "unclustered_symbols": unclustered,
        "core_universe_size": core_total,
        "coverage_ratio": len(symbols) / core_total if core_total else None,
        "dates": {name: list(group) for name, group in dates.items()},
        "session": session_window(),
        "profile_id": profile.profile_id,
        "profile_dates": list(profile.date_range),
        "catalog_sha256": catalog.catalog_hash(),
        "members_sha256": universe.members_sha256()[:16],
        "known_limits": list(known_limits) if known_limits is not None else [
            f"Feature-profile measurement and hypothesis evaluation **same {len(symbols)} stock**use. "
            "Applicability to other stocks has not been examined",
            (f"Cluster sizes differ, but({core_sizes[0]}~{core_sizes[-1]}) equal counts "
             "were taken from the start of each list. Larger clusters are underrepresented") if by_cluster else
            "Only stocks with the highest tick counts were selected. Less active stocks are unrepresented",
            f"actual trading dates {coverage['trading_days']} Only one period of days "
            "No generalization across market regimes can be claimed",
        ],
    }


def environment_markdown(env: Mapping[str, Any]) -> str:
    
    L = ["## experimental environment", "", "| item | value |", "|---|---|",
         f"| market | {env['market']} |",
         f"| stock universe | {env['symbol_group']} |",
         f"| number of stocks | **{env['symbol_count']} items** "
         f"(cores {env['core_universe_size']} stock {env['coverage_ratio']:.1%}) |"]
    for name, group in env["dates"].items():
        span = f"{group[0]}~{group[-1]}" if len(group) > 1 else (group[0] if group else "—")
        L.append(f"| period · {name} | `{span}` ({len(group)} days) |")
    L += [f"| session | {env['session']} |",
          f"| feature profile | `{env['profile_id']}` "
          f"(measurement {'~'.join(env['profile_dates'])}) |",
          f"| catalog | `{env['catalog_sha256']}` |", "",
          "### stock", "", "| cluster | characteristics | cores | stocks used |", "|---|---|---|---|"]
    for row in env["clusters"]:
        L.append(f"| `{row['cluster']}` | {row['label']} | {row['core_size']} | "
                 f"{', '.join(f'`{s}`' for s in row['used'])} |")
    if env["unclustered_symbols"]:
        L.append(f"| — | no clusters | | "
                 f"{', '.join(f'`{s}`' for s in env['unclustered_symbols'])} |")
    L += ["", f"selection rule: {env['selection_rule']}", "", "### environment limitations", ""]
    L += [f"- {item}" for item in env["known_limits"]] + [""]
    return "\n".join(L)


def session_window() -> str:
    from . import data as td
    def clock(v: int) -> str:
        return f"{v // 10 ** 10:02d}:{v // 10 ** 8 % 100:02d}:{v // 10 ** 6 % 100:02d}"
    return f"{clock(td.SESSION_START)}~{clock(td.SESSION_END)} regular session"


def lookup(name: str) -> str | None:
    item = CAPABILITIES.get(name)
    return item["status"] if item else None


def validate_requirements(requirements: Sequence[Mapping[str, Any]]) -> list[str]:
    
    problems: list[str] = []
    for item in requirements or []:
        if not isinstance(item, Mapping):
            problems.append(f"capability The request is not an object: {item!r}")
            continue
        name = str(item.get("capability", ""))
        claimed = str(item.get("availability", ""))
        actual = lookup(name)
        if actual is None:
            problems.append(f"unknown capability '{name}'")
            continue
        if claimed not in STATUSES:
            problems.append(f"{name}: unknown availability '{claimed}'")
        elif claimed != actual:
            problems.append(f"{name}: '{claimed}' declares this, but actually '{actual}' types")
    return problems
