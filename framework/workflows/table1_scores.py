"""Evaluate minute-model scores using the canonical tick account engine."""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from framework import catalog, data, exits, external_signal, ledger
from framework.config import now_utc, read_json, sha256_file, write_json
from framework.portfolio import Replay
from framework.workflows.table1 import select_validation


def decision_times(scores, topk, interval=1, unit="minute"):
    """`interval` 마다 상위 `topk` 를 고른다. `unit` 은 "minute" 또는 "second".

    점수가 갱신될 때마다 판단하는 것이 ARTE 가 틱마다 판단하는 것과 같은 대우다.
    점수 파일의 간격이 초면 `unit="second"` 로 줘야 한다 — 분으로 재면 같은 분의
    60개 행이 모두 통과해 결정이 60배로 불어난다.
    """
    rows = scores.reset_index().sort_values(["datetime", "score", "instrument"],
                                          ascending=[True, False, True])
    rows = rows.loc[np.isfinite(rows["score"])]
    clock = pd.to_datetime(rows["datetime"])
    if unit == "second":
        elapsed = (clock.dt.hour * 3600 + clock.dt.minute * 60 + clock.dt.second
                   - (9 * 3600 + 30 * 60))
    else:
        elapsed = clock.dt.hour * 60 + clock.dt.minute - (9 * 60 + 30)
    rows = rows.loc[(elapsed >= 0) & (elapsed % interval == 0)]
    return rows.groupby("datetime", sort=True).head(topk)


def exit_cells(base):
    """ARTE·규칙·RS·GP 가 받은 것과 같은 청산 격자. BASE 는 지금 프로파일이다."""
    return {"BASE": base,
            **{exits.exit_choice_id(c): exits.apply_exit_choice(base, c)
               for c in exits.exit_grid()}}


def signal_at_next_minute(arrays, times, step=60):
    """결정이 난 칸의 **다음 칸 첫 호가**에 진입 신호를 세운다. 미래를 보지 않는다."""
    seconds = np.asarray(arrays["time_s"])
    clock = pd.DatetimeIndex(times)
    ready = np.asarray(clock.hour * 3600 + clock.minute * 60 + clock.second + step, dtype=float)
    index = np.searchsorted(seconds, ready, side="left")
    signal = np.zeros(len(seconds), dtype=bool)
    signal[index[index < len(seconds)]] = True
    return signal


def _load_scores(scores_path, context):
    scores = pd.read_parquet(scores_path)
    if scores.index.names != ["datetime", "instrument"] or scores.index.has_duplicates:
        raise ValueError("Scores require a unique datetime/instrument index")
    if set(scores.index.get_level_values("instrument")) - set(context["symbols"]):
        raise ValueError("Scores contain instruments outside the Table 1 universe")
    split = "validation" if scores_path.name == "scores_valid.parquet" else "final"
    dates = context[f"{split}_dates"]
    observed = set(pd.DatetimeIndex(scores.index.get_level_values("datetime")).strftime("%Y%m%d"))
    if observed != set(dates):
        raise ValueError(f"Score dates do not match {split}: {sorted(observed)}")
    return scores, split, dates


def evaluate(score_paths, context, output, variants, interval=1, unit="minute"):
    """여러 모델 × 청산 칸 × top-k 를 **데이터 한 번 읽기로** 모두 돌린다.

    `score_paths` 는 {모델: scores_*.parquet}, `variants` 는 (청산 칸 id, top-k) 목록이다.
    비싼 쪽은 날짜마다의 틱 적재와 피처 계산이라, 변형을 늘려도 그 비용은 늘지 않는다.
    """
    base = context["optimizer"]["execution_profile"]
    step = interval if unit == "second" else interval * 60
    cells = exit_cells(base)
    loaded = {m: _load_scores(p, context) for m, p in score_paths.items()}
    split, dates = next(iter(loaded.values()))[1], next(iter(loaded.values()))[2]

    engines, decisions, jobs, settings = {}, {}, {}, {}
    for cell_id, topk in variants:
        profile = cells[cell_id]
        settings[cell_id] = {**profile["portfolio"], "exit": profile["exit"],
                             "entry": profile["entry"], "session": profile["session"]}
        jobs[cell_id] = {**external_signal._job(profile),
                         **ledger.exit_job_fields(profile["exit"])}
        for model in loaded:
            key = (model, cell_id, int(topk))
            engines[key] = Replay(f"{model}__{cell_id}__TOP{topk}", settings[cell_id])
            if (model, int(topk)) not in decisions:
                decisions[(model, int(topk))] = decision_times(
                    loaded[model][0], int(topk), interval, unit)

    done = 0
    for date in dates:
        inputs = {}
        for symbol in context["symbols"]:
            arrays, _ = data.load(symbol, date, root=Path(context["market"]["data_root"]))
            features = catalog.compute_features(catalog.DEFAULT_PRIORITY_FEATURES, catalog.Book(arrays))
            inputs[symbol] = (arrays, features)
        flags_by = {}
        for (model, topk), selected in decisions.items():
            same_day = pd.to_datetime(selected["datetime"]).dt.strftime("%Y%m%d") == date
            for symbol, (arrays, _features) in inputs.items():
                mask = same_day & (selected["instrument"] == symbol)
                flags_by[(model, topk, symbol)] = signal_at_next_minute(
                    arrays, selected.loc[mask, "datetime"], step)
        for (model, cell_id, topk), engine in engines.items():
            prepared = {}
            for symbol, (arrays, features) in inputs.items():
                flags = flags_by[(model, topk, symbol)]
                prepared[symbol] = {"arrays": arrays, "signal": flags, "entry_condition": flags,
                                    "job": dict(jobs[cell_id]), "blocked": 0, "features": features}
            engine.day(date, prepared)
            engine.release_inputs()
            done += 1
            write_json(output / "progress.json", {
                "split": split, "date": date, "finished_engine_days": done,
                "total_engine_days": len(engines) * len(dates), "updated_at": now_utc()})
        del inputs, prepared, flags_by

    summaries = {}
    for (model, cell_id, topk), engine in engines.items():
        folder = output / model / cell_id / f"top{topk}"
        folder.mkdir(parents=True, exist_ok=True)
        account = engine.summary(dates)
        write_json(folder / "account.json", account)
        pd.DataFrame(engine.rows).to_parquet(folder / "trades.parquet", index=False)
        engine.curve.frame().to_parquet(folder / "equity.parquet", index=False)
        summaries[f"{model}|{cell_id}|{topk}"] = {
            "state": "BACKTEST_COMPLETE", "metrics": {"portfolio": account}}
    write_json(output / "summaries.json", summaries)
    return summaries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scores", nargs="+", required=True,
                        help="모델별 점수 디렉터리. 여럿 주면 데이터를 한 번만 읽는다")
    parser.add_argument("--context", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--interval", type=int, default=1, help="판단 주기")
    parser.add_argument("--unit", choices=("minute", "second"), default="minute",
                        help="판단 주기의 단위. 점수 파일이 초 간격이면 second")
    parser.add_argument("--topk", type=int, nargs="+", default=(1, 3, 5))
    parser.add_argument("--cells", nargs="+",
                        help="돌릴 청산 칸만 고른다. 칸별로 프로세스를 쪼개 병렬로 돌릴 때 쓴다. "
                             "생략하면 전부. 고를 때는 --output 을 칸마다 따로 준다")
    parser.add_argument("--validation-only", action="store_true",
                        help="검증만 돌리고 멈춘다. 쪼개 돌린 뒤 선택·Test 는 따로 한 번에 한다")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a fresh output directory")
    context = read_json(args.context)["payload"]
    cells = list(exit_cells(context["optimizer"]["execution_profile"]))
    if args.cells:
        unknown = [c for c in args.cells if c not in cells]
        if unknown:
            parser.error(f"없는 청산 칸: {unknown}")
        cells = list(args.cells)
    # 기본은 경로에서 모델 이름을 집는다(.../runs/<모델>/a10/s0). 그 모양이 아닌 비교군은
    # `이름=경로` 로 직접 준다.
    models = {}
    for item in args.scores:
        text = str(item)
        if "=" in text:
            name, _, where = text.partition("=")
            models[name] = Path(where)
        else:
            models[Path(text).parts[-3]] = Path(text)
    args.output.mkdir(parents=True)
    write_json(args.output / "config.json", {
        "source_context": context,
        "scores": {m: str(p) for m, p in models.items()},
        "validation_scores_sha256": {m: sha256_file(p / "scores_valid.parquet")
                                     for m, p in models.items()},
        "decision_interval": args.interval, "decision_unit": args.unit,
        "entry_time": f"first quote at or after the next {args.interval} {args.unit}(s)",
        "topk_candidates": list(args.topk), "exit_cells": cells,
        "exit": "searched on Validation over the same grid ARTE/rules/RS/GP received",
        "selection": "Validation account net P&L over (exit cell, top-k)",
        "training": "see training artifacts",
    })
    variants = [(cell, k) for cell in cells for k in args.topk]
    validation = evaluate({m: p / "scores_valid.parquet" for m, p in models.items()},
                          context, args.output / "validation", variants, args.interval, args.unit)
    if args.validation_only:
        print(f"검증만 끝 · 칸 {cells} · 조합 {len(variants)}", flush=True)
        return
    picked, results = {}, {}
    for model in models:
        mine = {key: value for key, value in validation.items() if key.startswith(f"{model}|")}
        chosen = select_validation({k: {} for k in mine}, mine)
        _, cell_id, topk = chosen.split("|")
        picked[model] = {"exit": cell_id, "topk": int(topk), "selected_before_test": True}
    write_json(args.output / "selection.json", picked)

    for model, choice in picked.items():
        final = evaluate({model: models[model] / "scores_test.parquet"}, context,
                         args.output / "test" / model,
                         [(choice["exit"], choice["topk"])], args.interval, args.unit)
        account = next(iter(final.values()))["metrics"]["portfolio"]
        if account["state"] != "COMPLETE":
            raise ValueError(f"{model}: Test account has unresolved positions")
        daily = [d["return"] for d in account.get("daily_returns") or []]
        mean = sum(daily) / len(daily) if daily else 0.0
        var = sum((x - mean) ** 2 for x in daily) / (len(daily) - 1) if len(daily) > 1 else 0.0
        results[model] = {
            "return_pct": 100 * account["total_return"],
            "mdd_pct": 100 * account["max_drawdown"],
            "daily_sharpe": (mean / var ** 0.5) if var > 0 else None,
            "sharpe": account["sharpe"],
            "sharpe_unavailable_reason": account.get("sharpe_unavailable_reason"),
            "exit": choice["exit"], "topk": choice["topk"],
            "decision_interval": args.interval, "decision_unit": args.unit, "account": account}
        write_json(args.output / "result.json", results)
        print(f"{model:<11} Test {results[model]['return_pct']:+.3f}% · "
              f"MDD {results[model]['mdd_pct']:.3f}% · 청산 {choice['exit']} · top{choice['topk']}",
              flush=True)


if __name__ == "__main__":
    main()
