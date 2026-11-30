"""GP 의 **발굴 1위** 후보를 Test 까지 돌린다. 검증으로 고른 GP018 과 같은 대우를 준다.

    .venv/bin/python scratchpad/gp_discovery_pick.py GP007

GP007 은 1세대 멤버다. 1세대는 점수와 무관하게 seed 로만 만들어지므로 발굴을 다시
돌리지 않고 같은 순서로 되살릴 수 있다. 그 뒤는 rs_discovery_pick 과 같은 3~5단계다.
"""
import random, sys, time
from pathlib import Path

from framework.config import now_utc, read_json, write_json
from framework.workflows import free_research as F
from framework.workflows import table1_gp as G
from framework.workflows import table1_search as S

RUN = Path("framework/Experiments/table1_20261001T090728Z/gp")
CTX = Path("framework/Experiments/databento_us_split_20260918/research_20260929T084919Z/00_research_context.json")
SEED = 20261007


def main():
    pick = sys.argv[1]
    context = read_json(CTX)["payload"]
    root = Path(context["market"]["data_root"])
    profile = context["optimizer"]["execution_profile"]
    floors = tuple(context["optimizer"]["spread_floor_bps"])
    symbols, by_date = tuple(context["symbols"]), context["symbols_by_date"]
    history = read_json(RUN / "01_discovery/history.json")
    wanted = {r["strategy_id"]: r["net_pnl_krw"]
              for r in history["history"][0]["ranking"]}[pick]

    rng = random.Random(SEED)
    features = S.quantile_features()
    unit, index, made = None, 0, 0
    while made < history["population"]:
        got, _ = G.build(G.genome_random(rng, features), index, floors, profile, by_date, rng)
        index += 1
        if got is None:
            continue
        made += 1
        if str(got["strategy"]["strategy_id"]) == pick:
            unit = got
            break
    if unit is None:
        raise SystemExit(f"{pick} 를 1세대에서 되살리지 못했다")
    print(f"{pick} 복원 · {unit['strategy']['title']} · {unit['parameters']} "
          f"· 발굴 net 기록 ${wanted:,.0f}", flush=True)

    out = RUN.parent / f"gp_discovery_pick_{pick}"
    out.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    request = F.FreeResearchRequest(
        symbols=symbols, discovery_dates=tuple(context["discovery_dates"]),
        validation_dates=tuple(context["validation_dates"]),
        final_dates=tuple(context["final_dates"]), symbols_by_date=by_date,
        execution_profile=profile, workers=12, portfolio_mode="fixed")
    cell, searched = F._search_exit(unit, request, symbols, out / "03_exit", F.replay_variant, root)
    write_json(out / "03_exit/exit_search.json", cell)
    print(f"청산 {cell['selected_exit']} · 기준 ${cell['base_net_pnl_krw']:,.0f} "
          f"→ ${cell['selected_net_pnl_krw']:,.0f}", flush=True)

    batch = {pick: searched}
    val = S.replay_all(batch, symbols, context["validation_dates"], out / "04_validation", 12, root)
    test = S.replay_all(batch, symbols, context["final_dates"], out / "05_test", 12, root)
    account = (test[pick].get("metrics") or {}).get("portfolio") or {}
    daily = [d["return"] for d in account.get("daily_returns") or []]
    mean = sum(daily) / len(daily) if daily else 0.0
    var = sum((x - mean) ** 2 for x in daily) / (len(daily) - 1) if len(daily) > 1 else 0.0
    write_json(out / "result.json", {
        "method": "gp", "selection": "highest Discovery account net P&L",
        "selected_strategy_id": pick, "strategy": unit["strategy"], "parameters": unit["parameters"],
        "exit": cell["selected_exit"], "evaluations": history["evaluations"], "created_at": now_utc(),
        "return_pct": account.get("total_return", 0.0) * 100,
        "mdd_pct": account.get("max_drawdown", 0.0) * 100,
        "daily_sharpe": (mean / var ** 0.5) if var > 0 else None,
        "validation_net_pnl": S.net(val[pick]), "account": account})
    print(f"끝 {(time.monotonic()-started)/3600:.2f}시간 · Test {account.get('total_return',0)*100:+.2f}% "
          f"· MDD {account.get('max_drawdown',0)*100:.2f}%", flush=True)


if __name__ == "__main__":
    main()
