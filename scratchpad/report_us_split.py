"""US 10종목 run 결과 보고서와 CSV 를 만든다. 재실행하면 같은 것이 다시 나온다.

    .venv/bin/python scratchpad/report_us_split.py

보고서 맨 앞 `## 실험 환경` 은 손으로 적지 않는다 — run 의 launch.json·00_research_context.json·
market spec 에서 만든다. 종목이나 날짜가 바뀌면 기술도 따라 바뀐다.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

import pyarrow.parquet as pq
import pandas as pd

REPO = Path(__file__).resolve().parent.parent
EXP = REPO / "framework/Experiments/databento_us_split_20260918"
OUT = REPO / "ChatReport/14_us_market/us_split_20261003"
MAIN = "research_20261003T025620Z"      # 주문 $1만 · 정제 2라운드 · 동결 20개
MATCH = "research_20261002T034143Z"     # 주문 $10만 · 정제 자식 0개 · 동결 4개
TABLE1 = REPO / "framework/Experiments/table1_20261001T090728Z"
SPLIT = Path("/home/dgu/tick/databento_us/split")


def read(path):
    return json.loads(Path(path).read_text())


def payload(path):
    return read(path)["payload"]


def run_cash(run):
    return read(EXP / run / "launch.json")["cash"]


def exit_search(run):
    root = EXP / run / "02_discovery/exit_search"
    return {p.name: read(p / "exit_search.json") for p in sorted(root.iterdir()) if p.is_dir()}


def child_discovery_net(run, sid):
    rd = "01" if "__R01__" in sid else "02"
    root = sid.split("__R")[0]
    o = read(EXP / run / f"03_refinement/rounds/{rd}/FILLED_ONLY/{root}/candidates/{sid}/optimization.json")
    cells = [c for c in o["optimization"]["candidates"] if (c.get("summary") or {}).get("metrics")]
    return max(c["summary"]["metrics"]["portfolio"]["net_pnl_krw"] for c in cells)


def units(run):
    """알고리즘별 세 구간 숫자. 발굴은 청산 탐색이 고른 값(부모) 또는 격자 최대(자손)."""
    es = exit_search(run)
    val = payload(EXP / run / "05_validation/validation_artifact.json")["units"]
    fin = payload(EXP / run / "06_final/final_artifact.json")["units"]
    cash = run_cash(run)
    rows = []
    for sid in sorted(fin):
        d = es[sid]["selected_net_pnl_krw"] if sid in es else child_discovery_net(run, sid)
        v, f = val[sid]["metrics"], fin[sid]["metrics"]
        rows.append({
            "알고리즘": sid,
            "종": "부모" if "__R" not in sid else ("자식" if "__R01__" in sid else "손자"),
            "발굴 순이익(%)": round(d / cash * 100, 2),
            "검증 순이익(%)": round(v["portfolio"]["total_return"] * 100, 2),
            "OOS 순이익(%)": round(f["portfolio"]["total_return"] * 100, 2),
            "OOS 체결": f["fills"],
            "OOS 체결률": round(f["fill_rate"], 3),
            "OOS 체결당 net(bp)": round(f["net_bps_per_fill"], 2),
            "OOS t값": round(f["net_bps_per_fill_t"], 1),
            "OOS 승률(%)": round(f["portfolio"]["win_rate"] * 100, 1),
            "OOS MDD(%)": round(f["portfolio"]["max_drawdown"] * 100, 2),
            "OOS 양수블록(%)": round(f["blocks"]["positive_share"] * 100, 0),
            "OOS 비용 대비 수익(%)": round(f["net_bps_total"] / (f["gross_bps_total"] - f["net_bps_total"]) * 100, 0),
            "OOS 1등 종목": f["blocks"]["top_symbol"],
            "OOS 1등 종목 몫(%)": round(f["blocks"]["top_symbol_abs_share"] * 100, 0),
            "청산 추적 폭": (es[sid]["selected_exit"] if sid in es else "부모에서 물려받음"),
        })
    return rows


def tally(rows):
    n = len(rows)
    d = sum(r["발굴 순이익(%)"] > 0 for r in rows)
    v = sum(r["검증 순이익(%)"] > 0 for r in rows)
    o = sum(r["OOS 순이익(%)"] > 0 for r in rows)
    a = sum(r["발굴 순이익(%)"] > 0 and r["검증 순이익(%)"] > 0 and r["OOS 순이익(%)"] > 0 for r in rows)
    return {"총 알고리즘": n, "발굴 양수": d, "검증 양수": v, "OOS 양수": o, "세 구간 모두 양수": a,
            "발굴 승률(%)": round(d / n * 100, 1), "검증 승률(%)": round(v / n * 100, 1),
            "OOS 승률(%)": round(o / n * 100, 1), "셋다 승률(%)": round(a / n * 100, 1)}


def market_volume(dates, symbols):
    vol = {}
    for date in dates:
        for s in symbols:
            t = pq.read_table(SPLIT / date / f"{s}_XNAS_{date}.parquet",
                              columns=["data_type", "current_price", "trading_volume"]).to_pandas()
            tr = t[t.data_type == 11]
            vol[(s, date)] = float((tr.trading_volume * tr.current_price).sum())
    return vol


def capacity(ledger, vol, prefix=None):
    led = pd.read_parquet(ledger, columns=["contract_id", "symbol", "date", "status",
                                           "entry_value_krw", "holding_seconds", "net_bps"])
    led["date"] = led.date.astype(str)
    f = led[(led.status == "FILLED")]
    if prefix is not None:
        f = f[f.contract_id.str.startswith(prefix)]
    g = f.groupby(["symbol", "date"]).agg(mine=("entry_value_krw", "sum"), n=("entry_value_krw", "size"))
    g["mkt"] = [vol[(s, d)] for s, d in g.index]
    per = g.groupby("symbol").apply(lambda x: x.mine.sum() * 2 / x.mkt.sum() * 100, include_groups=False)
    return {"체결": len(f), "보유 중앙(초)": round(f.holding_seconds.median(), 1),
            "전체 왕복 점유율(%)": round(g.mine.sum() * 2 / g.mkt.sum() * 100, 2),
            "IREN 왕복 점유율(%)": round(float(per.get("IREN", 0)), 2),
            "하루 체결(종목 평균)": round(g.n.mean(), 0)}


def baselines():
    rows = []
    for m in ("ofi", "book"):
        r = read(TABLE1 / m / "result.json")
        a, sel = r["account"], read(TABLE1 / m / "selection.json")
        ex = next(iter(exit_search_dir(TABLE1 / m).values()), {})
        rows.append({"비교군": m, "종류": "규칙(틱)", "OOS 순이익(%)": round(a["total_return"] * 100, 2),
                     "OOS MDD(%)": round(a["max_drawdown"] * 100, 2), "OOS 체결": a["fills"],
                     "OOS 승률(%)": round(a["win_rate"] * 100, 1),
                     "검증 순이익($)": round(sel.get("validation_net_pnl") or 0, 0),
                     "고른 청산": ex.get("selected_exit", "-"),
                     "판단 주기": "틱"})
    q = TABLE1 / "learned_queue"
    for p in sorted(q.iterdir()):
        f = p / "account/result.json"
        if not p.is_dir() or not f.exists():
            continue
        r = read(f)
        a = r.get("account") or r
        cfg = read(p / "account/config.json")
        rows.append({"비교군": p.name, "종류": "학습(분봉)", "OOS 순이익(%)": round((a.get("total_return") or 0) * 100, 2),
                     "OOS MDD(%)": round((a.get("max_drawdown") or 0) * 100, 2), "OOS 체결": a.get("fills"),
                     "OOS 승률(%)": round((a.get("win_rate") or 0) * 100, 1), "검증 순이익($)": "",
                     "고른 청산": cfg.get("exit", "-"),
                     "판단 주기": f"{cfg.get('decision_interval_minutes')}분 · 상위 {cfg.get('topk_candidates')}"})
    return rows


def exit_search_dir(root):
    d = Path(root) / "02_discovery/exit_search"
    if not d.exists():
        return {}
    return {p.name: read(p / "exit_search.json") for p in sorted(d.iterdir()) if (p / "exit_search.json").exists()}


def write_csv(name, rows):
    if not rows:
        return
    path = OUT / name
    with path.open("w", newline="", encoding="utf-8") as handle:
        w = csv.DictWriter(handle, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print("  ", path.relative_to(REPO))


def environment_markdown(run):
    launch = read(EXP / run / "launch.json")
    ctx = payload(EXP / run / "00_research_context.json")
    spec = read(EXP / run / "launch.json")["us_catalog"]
    fees = read(EXP / "us_market.json").get("fee_bps_by_symbol") or {}
    syms = launch["symbols"]
    fee_used = {s: fees[s] for s in syms if s in fees}
    lines = [
        "## 실험 환경", "",
        "| 항목 | 값 |", "|---|---|",
        f"| 시장 | {spec['market_id']} (NASDAQ 호가, Databento) |",
        f"| 종목군 | ETF·ETN 을 뺀 개별 기업 중 호가 행 수 상위 {len(syms)}개 (2026-08-17 기준) |",
        f"| 종목 수 | **{len(syms)}** |",
        f"| 종목 | {', '.join(syms)} |",
        f"| 발굴 (파라미터 맞추기) | {' '.join(launch['discovery'])} ({len(launch['discovery'])}일) |",
        f"| 검증 (고르기) | {' '.join(launch['validation'])} ({len(launch['validation'])}일) |",
        f"| OOS (Final, 판정) | {' '.join(launch['final'])} ({len(launch['final'])}일) |",
        "| 봉인 (열지 않음) | 20260908 20260909 20260910 20260911 20260914 |",
        "| 세션 | 정규장 09:30~16:00 America/New_York |",
        f"| 마감 가드 | 진입 마감 15:55 · 청산 시작 15:57 · 시장가 15:59 |",
        f"| 계좌 | ${launch['cash']:,.0f} · 매매당 ${launch['notional']:,.0f} · 동시 10칸 |",
        f"| 수수료 | 종목별 실측 {min(fee_used.values()):.2f}~{max(fee_used.values()):.2f}bp (표에 없으면 {launch['fee_bps']}bp) |",
        f"| 스프레드 문턱 격자 | 그 종목 왕복비용의 {', '.join(str(m) for m in launch['spread_gate']['cost_multiples'])}배 |",
        f"| 청산 탐색 | {'켬' if launch.get('exit_search') else '끔'} · 추적 폭 격자 {read(EXP / 'us_market.json')['exit_trailing_pct']}% · 대기 900초 · 보유 상한 900초 |",
        f"| 정제 | {launch['refinement_rounds']}라운드 × 부모당 제안 2개 |",
        f"| 관측 프로필 | `{spec['observation_profile_id']}` |",
        f"| market spec 해시 | `{spec['spec_sha256']}` |",
        f"| catalog 해시 | `{spec['catalog_sha256']}` |",
        f"| 프레임워크 코드 해시 | `{ctx['runtime_identity']['framework_code_sha256'][:16]}` |",
        "", "**이 환경의 한계**", "",
        "- 호가가 **NASDAQ 한 거래소**만이다. 전미 통합 호가(NBBO)보다 스프레드가 넓게 나오고, "
        "거래대금도 통합 거래량보다 작게 잡힌다. 그래서 점유율 수치는 상한이다.",
        "- 구간이 각 **5일**이다. Sharpe 는 20일 미만이라 계산하지 않는다.",
        "- 분위 창이 **직전 100틱** 기준이라 시간 길이가 종목마다 다르다 (NVDA 약 2초, 저가주는 수십 초).",
        "- 체결가 기반 거래대금은 `data_type==11` 행의 `trading_volume × current_price` 합이다.",
    ]
    return "\n".join(lines)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    main_rows, match_rows = units(MAIN), units(MATCH)
    main_tally, match_tally = tally(main_rows), tally(match_rows)
    launch = read(EXP / MAIN / "launch.json")
    vol = market_volume(launch["final"], launch["symbols"])

    print("CSV:")
    write_csv("results.csv", main_rows)
    write_csv("results_matched_100k.csv", match_rows)

    summary = []
    for label, run, rows, tal in (("주문 $1만 (본 결과)", MAIN, main_rows, main_tally),
                                  ("주문 $10만 (크기 대조)", MATCH, match_rows, match_tally)):
        best = max(rows, key=lambda r: r["OOS 순이익(%)"])
        summary.append({"run": label, "경로": run, **tal,
                        "OOS 중앙(%)": round(sorted(r["OOS 순이익(%)"] for r in rows)[len(rows) // 2], 2),
                        "OOS 최고(%)": best["OOS 순이익(%)"], "최고 알고리즘": best["알고리즘"]})
    write_csv("summary.csv", summary)

    by_date = []
    for run, label in ((MAIN, "주문 $1만"), (MATCH, "주문 $10만")):
        cash = run_cash(run)
        fin = payload(EXP / run / "06_final/final_artifact.json")["units"]
        for sid, u in sorted(fin.items()):
            for day in u["metrics"]["portfolio"]["daily_returns"]:
                by_date.append({"run": label, "알고리즘": sid, "날짜": day["date"],
                                "그날까지 누적 순이익(%)": round((day["equity_krw"] / cash - 1) * 100, 2),
                                "그날 수익률(%)": round(day["return"] * 100, 2)})
    write_csv("results_by_date.csv", by_date)

    ex_rows = []
    for run, label in ((MAIN, "주문 $1만"), (MATCH, "주문 $10만")):
        for sid, u in exit_search(run).items():
            for cell, score in u["scores"].items():
                pct = ("0.2 (기준과 동일)" if cell == "BASE"
                       else cell.replace("TRAILING", "").split("PCT")[0])
                ex_rows.append({"run": label, "부모": sid, "추적 폭(%)": pct,
                                "순이익($)": None if score["net_pnl_krw"] is None else round(score["net_pnl_krw"], 0),
                                "체결": score["fills"], "고름": "O" if cell == u["selected_exit"] else ""})
    write_csv("exit_search.csv", ex_rows)

    cap = []
    for run, label in ((MAIN, "주문 $1만"), (MATCH, "주문 $10만")):
        rows = main_rows if run == MAIN else match_rows
        for sid in (max(rows, key=lambda r: r["OOS 순이익(%)"])["알고리즘"],
                    min(rows, key=lambda r: r["OOS 체결"])["알고리즘"]):
            cap.append({"run": label, "알고리즘": sid,
                        **capacity(EXP / run / "06_final/batch/ledger.parquet", vol, prefix=sid + "__V")})
    for m in ("ofi", "book"):
        cap.append({"run": "비교군 $10만", "알고리즘": m,
                    **capacity(TABLE1 / m / "06_final/ledger.parquet", vol)})
    write_csv("capacity.csv", cap)
    write_csv("baselines.csv", baselines())

    write_csv("audit.csv", [
        {"지표": "순이익(%)", "뜻": "수수료를 뺀 net 을 계좌 자본으로 나눈 값", "기준": "자본 대비, 구간 5일",
         "주의": "주문·계좌를 같은 배율로 줄였으므로 $1만 run 과 $10만 run 이 비교된다"},
        {"지표": "체결당 net(bp)", "뜻": "체결 한 건당 평균 순손익", "기준": "체결 수로 나눔",
         "주의": "이 값이 1bp 대면 집행 가정 오차가 결과를 전부 설명할 수 있다"},
        {"지표": "t값", "뜻": "체결당 net 을 (종목,날) 군집 표준오차로 나눈 값", "기준": "군집 50개",
         "주의": "구간이 5일이라 독립 관측이 적다. 크기를 신뢰 근거로 쓰지 않는다"},
        {"지표": "승률(%)", "뜻": "순손익이 양수인 체결 비율", "기준": "체결 단위",
         "주의": "추격손절 구조에서는 낮게 나오는 것이 정상. 손익비와 함께 본다"},
        {"지표": "양수블록(%)", "뜻": "(종목,날) 50칸 중 net 이 양수인 칸 비율", "기준": "블록 50개",
         "주의": "쏠림을 보는 값이다. 1등 종목 몫과 함께 본다"},
        {"지표": "비용 대비 수익(%)", "뜻": "net ÷ (gross − net). 넣은 거래비용 대비 수익", "기준": "bp 합계",
         "주의": "100% 면 비용과 같은 금액을 벌었다는 뜻"},
        {"지표": "왕복 왕복 점유율(%)", "뜻": "내 매수대금 × 2 ÷ 그 종목 그날 체결 대금", "기준": "NASDAQ 한 거래소",
         "주의": "통합 거래량으로 보면 더 작다. 이 값은 상한이다"},
        {"지표": "발굴/검증/OOS 양수 수", "뜻": "그 구간 순이익 > 0 인 알고리즘 수", "기준": "net 기준",
         "주의": "발굴은 파라미터를 맞춘 구간, 검증은 고른 구간이다. 판정은 OOS 만"},
    ])

    write_csv("data_ledger.csv", [
        {"데이터": "Databento XNAS 호가 10단", "경로": str(SPLIT), "무엇에 썼나": "재생 입력 전부",
         "기간": "20260817~20260904", "비고": "하루 종목당 약 100~200만 행"},
        {"데이터": f"{MAIN}", "경로": str((EXP / MAIN).relative_to(REPO)), "무엇에 썼나": "본 결과 (주문 $1만)",
         "기간": "2026-10-03 11:56 ~ 10-05 10:12 (46.16시간)", "비고": "동결 20개"},
        {"데이터": f"{MATCH}", "경로": str((EXP / MATCH).relative_to(REPO)), "무엇에 썼나": "주문 크기 대조 (주문 $10만)",
         "기간": "2026-10-02 12:42 ~ 10-03 04:57 (16.26시간)", "비고": "동결 4개, 정제 자식 0개"},
        {"데이터": "table1 비교군", "경로": str(TABLE1.relative_to(REPO)), "무엇에 썼나": "비교군 8개",
         "기간": "2026-10-01 18:07 ~ 10-02 14:37", "비고": "같은 계좌 엔진·같은 OOS 5일"},
        {"데이터": "봉인 구간", "경로": str(SPLIT), "무엇에 썼나": "쓰지 않음",
         "기간": "20260908~20260914", "비고": "확증 주장을 할 때 한 번만 연다"},
    ])
    print("\n표 요약:")
    print(" 주문 $1만 :", main_tally)
    print(" 주문 $10만:", match_tally)
    report = OUT / "us_split_20261003.md"
    if report.exists():
        body = report.read_text(encoding="utf-8")
        start, end = "<!-- 환경 절 시작", "<!-- 환경 절 끝 -->"
        before, _, tail = body.partition(start)
        _, _, after = tail.partition(end)
        report.write_text(
            f"{before}{start}: scratchpad/report_us_split.py 가 생성한다. 손으로 고치지 않는다 -->\n"
            f"{environment_markdown(MAIN)}\n{end}{after}", encoding="utf-8")
        print("환경 절 갱신:", report.relative_to(REPO))


if __name__ == "__main__":
    main()
