"""쪼개 돌린 검증 결과를 모아 모델별 (청산칸, top-k) 를 고르고 Test 를 돌린다.

    .venv/bin/python scratchpad/learned_matched_test.py

table1_scores 를 칸별 프로세스로 쪼개 돌렸기 때문에 선택 단계가 비어 있다.
샤드들의 summaries.json 을 합쳐 모델마다 검증 계좌 순손익 1위를 고른 뒤 Test 만 재생한다.
"""
import json
from pathlib import Path

from framework.config import read_json, write_json
from framework.workflows import table1_scores as T
from framework.workflows.table1 import select_validation

RUN = Path("framework/Experiments/table1_20261001T090728Z/learned_matched")
CTX = Path("framework/Experiments/databento_us_split_20260918/research_20260929T084919Z/00_research_context.json")


def main():
    context = read_json(CTX)["payload"]
    models = {m: Path(p) for m, p in read_json(RUN / "shard01/config.json")["scores"].items()}
    merged = {}
    for shard in sorted(RUN.glob("shard*/validation/summaries.json")):
        merged.update(read_json(shard))
    print(f"검증 조합 {len(merged)}개 · 모델 {len(models)}개", flush=True)

    picked = {}
    for model in models:
        mine = {k: v for k, v in merged.items() if k.startswith(f"{model}|")}
        chosen = select_validation({k: {} for k in mine}, mine)
        _, cell, topk = chosen.split("|")
        net = (mine[chosen].get("metrics") or {}).get("portfolio", {}).get("net_pnl_krw")
        picked[model] = {"exit": cell, "topk": int(topk), "selected_before_test": True,
                         "validation_net_pnl_krw": net, "candidates": len(mine)}
        print(f"  {model:<11} {cell} top{topk} · 검증 net ${net:,.0f}", flush=True)
    write_json(RUN / "selection.json", picked)

    results = {}
    for model, choice in picked.items():
        final = T.evaluate({model: models[model] / "scores_test.parquet"}, context,
                           RUN / "test" / model, [(choice["exit"], choice["topk"])], 1)
        account = next(iter(final.values()))["metrics"]["portfolio"]
        if account["state"] != "COMPLETE":
            raise ValueError(f"{model}: Test 계좌에 미청산이 남았다")
        daily = [d["return"] for d in account.get("daily_returns") or []]
        mean = sum(daily) / len(daily) if daily else 0.0
        var = sum((x - mean) ** 2 for x in daily) / (len(daily) - 1) if len(daily) > 1 else 0.0
        results[model] = {
            "return_pct": 100 * account["total_return"],
            "mdd_pct": 100 * account["max_drawdown"],
            "daily_sharpe": (mean / var ** 0.5) if var > 0 else None,
            "exit": choice["exit"], "topk": choice["topk"],
            "decision_interval_minutes": 1, "fills": account.get("fills"),
            "account": account}
        write_json(RUN / "result.json", results)
        r = results[model]
        print(f"  {model:<11} Test {r['return_pct']:+.3f}% · MDD {r['mdd_pct']:.3f}% · "
              f"Sharpe {r['daily_sharpe']:.2f} · 체결 {r['fills']}", flush=True)


if __name__ == "__main__":
    main()
