"""Random search 의 **발굴 1위** 후보를 Test 까지 돌린다. 검증으로 고른 RS059 와 같은 대우를 준다.

    .venv/bin/python scratchpad/rs_discovery_pick.py RS011

table1_search 와 같은 절차의 3~5단계만 쓴다 — 청산 탐색(spec 격자 + 기준) → 검증 → Test.
후보 식과 파라미터는 그 run 의 candidates.json 에 적힌 것을 그대로 재구성한다.
"""
import json, random, sys, time
from pathlib import Path

from framework.config import now_utc, read_json, write_json
from framework.workflows import free_research as F
from framework.workflows import table1_search as S

RUN = Path("framework/Experiments/table1_20261001T090728Z/random_search")
CTX = Path("framework/Experiments/databento_us_split_20260918/research_20260929T084919Z/00_research_context.json")


def main():
    pick = sys.argv[1]
    context = read_json(CTX)["payload"]
    root = Path(context["market"]["data_root"])
    profile = context["optimizer"]["execution_profile"]
    floors = tuple(context["optimizer"]["spread_floor_bps"])
    symbols = tuple(context["symbols"])
    by_date = context["symbols_by_date"]
    saved = read_json(RUN / "candidates.json")
    seed = saved["seed"]
    wanted = saved["candidates"][pick]["parameters"]

    # 같은 seed·같은 순서로 다시 뽑아 그 후보를 되살린다. 파라미터가 기록과 같아야 통과한다.
    rng = random.Random(seed)
    feats = S.quantile_features()
    unit = None
    for index in range(saved["draws"] + 50):
        got, errors = S.prepare(S.draw(rng, index, feats), floors, profile, by_date, rng)
        if got is None:
            continue
        if str(got["strategy"]["strategy_id"]) == pick:
            unit = got
            break
    if unit is None:
        raise SystemExit(f"{pick} 를 같은 seed 로 되살리지 못했다")
    assert unit["parameters"] == wanted, (unit["parameters"], wanted)
    print(f"{pick} 복원 · {unit['strategy']['title']} · {unit['parameters']}", flush=True)

    out = RUN.parent / f"random_search_discovery_pick_{pick}"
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
        "method": "random", "selection": "highest Discovery account net P&L",
        "selected_strategy_id": pick, "strategy": unit["strategy"], "parameters": unit["parameters"],
        "exit": cell["selected_exit"], "draws": saved["draws"], "created_at": now_utc(),
        "return_pct": account.get("total_return", 0.0) * 100,
        "mdd_pct": account.get("max_drawdown", 0.0) * 100,
        "daily_sharpe": (mean / var ** 0.5) if var > 0 else None,
        "validation_net_pnl": S.net(val[pick]), "account": account})
    print(f"끝 {(time.monotonic()-started)/3600:.2f}시간 · Test {account.get('total_return',0)*100:+.2f}% "
          f"· MDD {account.get('max_drawdown',0)*100:.2f}%", flush=True)


if __name__ == "__main__":
    main()
