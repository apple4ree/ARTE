"""세 구간 양수 알고리즘 페이지(top10-oos-distribution-20260911.html) 데이터를 만든다.

run: allstocks_2x3_fo3_r2_d2_v2_o2_nas18_trailing900_exitsearch_20260915T124317Z (전종목 · 청산 탐색 · 정제 1라운드)
- 대상: 발굴·검증·Final 계좌 순손익이 모두 > 0 인 동결 알고리즘
- 지표: 순손익, 거래당 순익, 주문(호가에 건 것), 체결, 체결률, MDD, Sharpe, 승률
- 주문은 원장 행에서 자리가 차서(REJECTED_SLOTS_FULL) 또는 1주도 못 사서(REJECTED_BELOW_ONE_SHARE) 못 건 신호를 뺀 수
- 6일 합의 Sharpe 는 여섯 날 일수익률로 정본과 같은 식(평균 ÷ 표본표준편차 × √252)
- 장중 누적 순손익은 중간 결산(research-run-settlement)이 원장에서 만든 5분 곡선을 그대로 쓴다

    .venv/bin/python docs/project_portal_mockups/build_top10_oos_distribution_20260911.py
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
import sys
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from framework import catalog, memory  # noqa: E402
from framework.Experiments.oos2_chunked_20260917 import run as oos2_chunked  # noqa: E402

RUN = REPO / "framework/Experiments/allstocks_2x3_fo3_r2_d2_v2_o2_nas18_trailing900_exitsearch_20260915T124317Z"
SITE = Path(__file__).parent / "hybrid_site"
OUT = SITE / "top10-oos-distribution-20260911"
SETTLEMENT = SITE / "research-run-settlement" / f"{RUN.name}.json"
STAGES = (("discovery", None), ("validation", "05_validation"), ("final", "06_final"))
NOT_POSTED = ("REJECTED_SLOTS_FULL", "REJECTED_BELOW_ONE_SHARE")


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def stage_metrics(summary):
    metrics, portfolio = summary["metrics"], summary["metrics"]["portfolio"]
    table = pq.read_table(summary["ledger"], columns=["contract_id", "entry_order_terminal_status"],
                          filters=[("contract_id", "=", summary["ledger_contract_id"])]).to_pandas()
    assert len(table) == metrics["orders"], summary["ledger_contract_id"]
    counts = table["entry_order_terminal_status"].value_counts()
    not_posted = {name: int(counts.get(name, 0)) for name in NOT_POSTED}
    posted = len(table) - sum(not_posted.values())
    fills = int(portfolio["fills"])
    net = float(portfolio["net_pnl_krw"])
    return {
        "dates": summary["dates"], "net": net, "fills": fills,
        "per_trade": net / fills if fills else None,
        "per_trade_bp": net / fills / portfolio["notional_krw"] * 1e4 if fills else None,
        "signals": int(metrics["orders"]), "not_posted": not_posted, "posted": posted,
        "fill_rate": fills / posted if posted else None,
        "mdd": portfolio["max_drawdown"], "sharpe": portfolio["sharpe"],
        "sharpe_days": portfolio["sharpe_observations"], "win_rate": portfolio["win_rate"],
        "daily": [{"date": d["date"], "return": d["return"]} for d in portfolio["daily_returns"]],
        "account_state": portfolio["state"],
    }


def total_metrics(stages):
    values = list(stages.values())
    fills = sum(s["fills"] for s in values)
    posted = sum(s["posted"] for s in values)
    net = sum(s["net"] for s in values)
    returns = np.asarray([d["return"] for s in values for d in s["daily"]])
    std = float(returns.std(ddof=1))
    return {
        "dates": [d for s in values for d in s["dates"]], "net": net, "fills": fills,
        "per_trade": net / fills, "per_trade_bp": net / fills / 1e6 * 1e4,
        "signals": sum(s["signals"] for s in values), "posted": posted, "fill_rate": fills / posted,
        "mdd": max(s["mdd"] for s in values),
        "sharpe": float(returns.mean() / std * np.sqrt(252)) if std > 0 else None, "sharpe_days": len(returns),
        "win_rate": sum(s["win_rate"] * s["fills"] for s in values) / fills,
    }


def oos2_parts(key):
    """3일 묶음으로 나눠 돌린 OOS2 재생 결과(날짜순). 한 묶음이라도 안 끝났으면 None."""
    status_path = oos2_chunked.STAGE / "chunked_status.json"
    if not status_path.is_file():
        return None
    status = read(status_path)
    group = next(name for name, keys in status["groups"].items() if key in keys)
    dates = sorted(read(oos2_chunked.STAGE / "launch.json")["dates"])
    chunks = [dates[i:i + oos2_chunked.CHUNK_DAYS] for i in range(0, len(dates), oos2_chunked.CHUNK_DAYS)]
    paths = [oos2_chunked.STAGE / "chunks" / f"{group}_{n:02d}_{c[0]}_{c[-1]}" / "units" / key / "summary.json"
             for n, c in enumerate(chunks)]
    if not all(p.is_file() for p in paths):
        return None
    parts = [read(p) for p in paths]
    return parts if all(p["state"] == "BACKTEST_COMPLETE" for p in parts) else None


def oos2_metrics(key, parts):
    merged = oos2_chunked.merge(key, parts)
    pieces = [stage_metrics(part) for part in parts]
    fills, net = merged["fills"], merged["net_pnl_krw"]
    posted = sum(p["posted"] for p in pieces)
    return {
        "dates": merged["dates"], "net": net, "fills": fills,
        "per_trade": net / fills if fills else None, "per_trade_bp": net / fills / 1e6 * 1e4 if fills else None,
        "signals": sum(p["signals"] for p in pieces),
        "not_posted": {name: sum(p["not_posted"][name] for p in pieces) for name in NOT_POSTED},
        "posted": posted, "fill_rate": fills / posted if posted else None,
        "mdd": merged["max_drawdown"], "sharpe": merged["sharpe"], "sharpe_days": merged["sharpe_observations"],
        "win_rate": merged["win_rate"], "positive_days": merged["positive_days"],
        "daily": [{"date": d["date"], "return": d["return"]} for d in merged["daily_returns"]],
        "account_state": merged["state"],
    }


def ledger_curve(parts):
    """원장 체결을 청산 시각 5분 칸에 담아 누적한다. 중간 결산과 같은 방식."""
    bins = 390 // 5
    net, fills = np.zeros(bins), np.zeros(bins, dtype=int)
    columns = ["contract_id", "status", "exit_time", "net_pnl_krw"]
    for part in parts:
        try:
            table = pq.read_table(part["ledger"], columns=columns, filters=[
                ("status", "=", "FILLED"), ("contract_id", "=", part["ledger_contract_id"])]).to_pandas()
        except (TypeError, ValueError):
            table = pq.read_table(part["ledger"], columns=columns).to_pandas()
            table = table[(table["status"] == "FILLED") & (table["contract_id"] == part["ledger_contract_id"])]
        table = table[table["exit_time"].notna()]
        slot = np.clip((table["exit_time"].to_numpy() % 86400 - 32400) // 300, 0, bins - 1).astype(int)
        net += np.bincount(slot, weights=table["net_pnl_krw"].to_numpy(), minlength=bins)
        fills += np.bincount(slot, minlength=bins)
    return {"cum_net": [round(float(v)) for v in np.cumsum(net)], "fills": [int(v) for v in fills]}


def day_paths(equity_path):
    """계좌 평가액 원장(BID1 평가) → 날짜마다 전일 종가 대비 장중 NET 경로.

    minute: 09:00~15:30 391칸, 그 분의 마지막 값(이벤트 없는 분은 앞 값). curve: 매분 첫값·최저·최고·끝값을 시간순으로.
    원장 시각은 한국 시각을 epoch 초로 적었다. 날짜 첫 행(자정)이 전일 종가다.
    """
    frame = pq.read_table(equity_path, columns=["date", "time", "equity_krw"]).to_pandas()
    days = []
    for date, rows in frame.groupby("date", sort=True):
        opening = float(rows["equity_krw"].iloc[0])
        seconds = rows["time"].to_numpy() % 86400
        session = rows[(seconds >= 32400)]
        sec = session["time"].to_numpy() % 86400
        net = session["equity_krw"].to_numpy() - opening
        x = np.clip((sec - 32400) / 60.0, 0, 390)
        minute_index = np.floor(x).astype(int)
        order = np.arange(len(net))
        minute = [None] * 391
        curve = []
        for m in np.unique(minute_index):
            idx = order[minute_index == m]
            picks = sorted({idx[0], idx[np.argmin(net[idx])], idx[np.argmax(net[idx])], idx[-1]})
            curve += [[round(float(x[i]), 3), round(float(net[i]))] for i in picks]
            minute[m] = round(float(net[idx[-1]]))
        last = None
        for m in range(391):  # 이벤트 없는 분은 앞 값을 이어 쓴다
            if minute[m] is None and last is not None:
                minute[m] = last
            last = minute[m] if minute[m] is not None else last
        closing = float(rows["equity_krw"].iloc[-1])
        days.append({"date": str(date), "start": int(sec[0]) if len(sec) else None, "opening": round(opening),
                     "closing": round(closing), "net": round(closing - opening),
                     "min": round(float(net.min())) if len(net) else 0, "max": round(float(net.max())) if len(net) else 0,
                     "curve": curve, "minute": minute})
    return days


def top_level_and(text):
    """expression_text 한 줄을 괄호 밖 AND 에서 줄바꿈한다. 읽기용."""
    body = text[1:-1] if text.startswith("(") and text.endswith(")") else text
    depth, parts, start = 0, [], 0
    for index, char in enumerate(body):
        depth += char == "("
        depth -= char == ")"
        if depth == 0 and body.startswith(" AND ", index):
            parts.append(body[start:index])
            start = index + 5
    parts.append(body[start:])
    return parts


def formula(unit):
    strategy = unit["strategy"]
    grid = {p["name"]: p for p in strategy["parameters"]}
    chosen = unit["parameters"]
    text = memory.expression_text(strategy["entry_expression"])
    used = [name for name in sorted(chosen, key=len, reverse=True) if re.search(rf"\b{re.escape(name)}\b", text)]
    shown = text
    for name in used:
        value = chosen[name]
        shown = re.sub(rf"\b{re.escape(name)}\b",
                       f"Q{value:g}" if grid[name]["kind"] == "rolling_quantile" else f"{value:g}", shown)
    names = sorted(set(re.findall(r"\b[a-z][a-z0-9_]*\b", text)) & set(catalog.FEATURES))
    return {
        "expression": text, "lines": top_level_and(shown),
        "parameters": [{"name": n, "kind": grid[n]["kind"], "value": chosen[n], "grid": grid[n]["values"],
                        "framework_gate": n in ("spread_floor", "spread_floor_ticks")} for n in sorted(used)],
        "features": [{"name": n, "observable": catalog.FEATURES[n].observable_description,
                      "meaning": catalog.FEATURES[n].economic_interpretation} for n in names],
    }


def exit_description(profile_id):
    cell = profile_id.split("__", 1)[1] if "__" in profile_id else "BASE"
    parts = dict(re.findall(r"(TRAILING|R|S|T|F)(\w+?)(?=__|$)", cell))
    words = []
    if cell.startswith("TRAILING"):
        words.append(f"최고 ASK1 에서 {cell[8]}틱 내려오면 ASK1 에 매도 지정가, ASK1 이 바뀌면 다시 건다")
        words.append(f"지정가 대기 {parts.get('R', '?')}초")
    elif cell.startswith("ASK1_FIXED"):
        words.append("매수 체결 직후 그 ASK1 에 매도 지정가를 고정해 건다")
    stop = parts.get("S")
    words.append("가격 손절 없음" if stop == "NONE" else f"손절 진입 스프레드 {stop}")
    words.append(f"최대 보유 {parts.get('T', '?')}초")
    if "F" in parts:
        words.append(f"만료 뒤 ASK1 을 {parts['F']}초 따라가다 시장가")
    return {"cell": cell, "profile_id": profile_id, "words": words}


def main():
    frozen = read(RUN / "04_frozen_strategies.json")["payload"]["units"]
    curves = {a["id"]: a.get("curves") or {} for a in read(SETTLEMENT)["algorithms"]}
    context = read(RUN / "00_research_context.json")["payload"]
    universe = read(RUN / "universe.json")["symbols_by_date"]

    rows = {}
    for unit_id, unit in frozen.items():
        stages = {"discovery": stage_metrics(unit["discovery_summary"])}
        for stage, folder in STAGES[1:]:
            stages[stage] = stage_metrics(read(RUN / folder / "units" / unit_id / "summary.json"))
        rows[unit_id] = (unit, stages)
    positive = {k: all(s["net"] > 0 for s in st.values()) for k, (_, st) in rows.items()}
    counts = {stage: sum(st[stage]["net"] > 0 for _, st in rows.values()) for stage, _ in STAGES}

    algorithms = []
    for unit_id, (unit, stages) in rows.items():
        if not positive[unit_id]:
            continue
        lineage = unit.get("refinement_lineage") or {}
        strategy = unit["strategy"]
        algorithms.append({
            "id": unit_id, "round": lineage.get("round", 0), "parent": lineage.get("parent_strategy_id"),
            "proposal_rank": lineage.get("proposal_rank"),
            "hypothesis": {"title": strategy.get("title"), "rationale": strategy.get("rationale"),
                           "claims": [{"id": c.get("claim_id"), "text": c.get("text"), "feature": c.get("feature")}
                                      for c in strategy.get("claims") or [] if c.get("claim_id") not in ("CS", "CT")]},
            "formula": formula(unit), "exit": exit_description(unit["execution_profile"]["profile_id"]),
            "stages": {**stages, "total": total_metrics(stages)},
            "curves": {stage: {k: curves[unit_id][stage][k] for k in ("cum_net", "fills")}
                       for stage, _ in STAGES if stage in curves.get(unit_id, {})},
        })
    algorithms.sort(key=lambda a: -a["stages"]["total"]["net"])
    oos2 = {a["id"]: parts for a in algorithms if (parts := oos2_parts(a["id"]))}
    for a in algorithms:
        if a["id"] in oos2:
            a["stages"]["oos2"] = oos2_metrics(a["id"], oos2[a["id"]])
            a["curves"]["oos2"] = ledger_curve(oos2[a["id"]])
    (OUT / "stages").mkdir(parents=True, exist_ok=True)
    for a in algorithms:
        unit = rows[a["id"]][0]
        sources = {"discovery": unit["discovery_summary"],
                   **{stage: read(RUN / folder / "units" / a["id"] / "summary.json") for stage, folder in STAGES[1:]}}
        paths = {}
        for stage, summary in sources.items():
            days = day_paths(summary["metrics"]["portfolio"]["artifacts"]["equity"])
            assert abs(sum(d["net"] for d in days) - summary["metrics"]["portfolio"]["net_pnl_krw"]) < len(days), a["id"]
            paths[stage] = {"days": days}
        if a["id"] in oos2:  # 묶음마다 1천만원에서 새로 시작하므로 날짜별 전일 종가 대비 NET 은 묶음 안에서 그대로 맞다
            days = [d for part in oos2[a["id"]] for d in day_paths(part["metrics"]["portfolio"]["artifacts"]["equity"])]
            assert abs(sum(d["net"] for d in days) - a["stages"]["oos2"]["net"]) < len(days), a["id"]
            paths["oos2"] = {"days": days}
        (OUT / "stages" / f"{a['id']}.json").write_text(json.dumps({"id": a["id"], "stages": paths}, ensure_ascii=False),
                                                        encoding="utf-8")
    dates = {stage: context[f"{stage}_dates"] for stage, _ in STAGES}
    doc = {
        "schema": "three_stage_positive_algorithms.v1", "run": RUN.name,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "selection": "발굴·검증·Final 계좌 순손익이 모두 0보다 큰 동결 알고리즘",
        "counts": {"frozen": len(rows), "positive": counts, "three_stage_positive": len(algorithms)},
        "dates": dates, "symbols": {d: len(universe[d]) for ds in dates.values() for d in ds},
        "settings": {"model": context["agent"]["model"], "effort": context["agent"]["effort"],
                     "refinement": "1라운드(주간 Agent 한도로 2라운드 생략)",
                     "exit_search_cells": context["optimizer"]["exit_search"]["cells"],
                     "portfolio": "초기 1천만원 · 거래당 100만원 · 비용 23bp · 동시 주문 자리 10 · 장 마감 15:15/15:17/15:19"},
        "bin_minutes": 5, "algorithms": algorithms,
    }
    launch = read(oos2_chunked.STAGE / "launch.json")
    full = oos2_chunked.STAGE / "chunked_summary.json"
    all_units = read(full)["units"] if full.is_file() else None
    doc["oos2"] = {
        "available": len(oos2) == len(algorithms), "dates": sorted(launch["dates"]),
        "symbols": {d: len(v) for d, v in launch["symbols_by_date"].items()},
        "partial_days": {c["date"]: c["known_market_start"] for c in launch["coverage"] if c["known_market_start"] != "09:00:00"},
        "positive": sum(a["stages"]["oos2"]["net"] > 0 for a in algorithms if "oos2" in a["stages"]),
        "frozen_positive": sum(u["net_pnl_krw"] > 0 for u in all_units.values()) if all_units else None,
        "frozen_count": len(all_units) if all_units else None,
        # 발굴·검증·Final 에서 모두 적자였는데 OOS2 에서 흑자인 unit. 이 구간이 알고리즘을 가려내는지 보는 눈금
        "negative_elsewhere_positive_oos2": (sum(
            all(st[stage]["net"] < 0 for stage, _ in STAGES) and all_units[key]["net_pnl_krw"] > 0
            for key, (_, st) in rows.items() if key in all_units) if all_units else None),
        "method": "7/22–8/14 18거래일을 3일 묶음으로 나눠 재생하고 손익을 한 계좌로 이어 붙였다",
        "input": "NAS 호가 스냅샷 입력 · 체결은 같은 가격 잔량 감소로 대신 추정(원본 틱 체결 검증과 다르다)",
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "data.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    print("frozen", len(rows), "positive by stage", counts, "three-stage", len(algorithms))
    for a in algorithms:
        t = a["stages"]["total"]
        print(f"{a['id']:24s} net {t['net'] / 1e4:+7.1f}만 per {t['per_trade']:+6.0f}원 posted {t['posted']:6d} fills {t['fills']:5d} "
              f"rate {t['fill_rate']:.1%} mdd {t['mdd']:.2%} sharpe {t['sharpe']:.1f} win {t['win_rate']:.1%} | {a['exit']['cell']}")


if __name__ == "__main__":
    main()
