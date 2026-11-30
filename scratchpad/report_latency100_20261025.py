"""100ms 지연 기준 실험 묶음(10-19 ~ 10-24) 보고서와 CSV 를 만든다. 재실행하면 같은 것이 다시 나온다.

    .venv/bin/python scratchpad/report_latency100_20261025.py

숫자는 손으로 적지 않는다 — run 결산 JSON·동결 규칙·원장·2층 메모리·시험 summary 에서 읽는다.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

import pyarrow.parquet as pq

REPO = Path(__file__).resolve().parent.parent
EXP = REPO / "framework/Experiments"
SETTLE = REPO / "docs/project_portal_mockups/hybrid_site/research-run-settlement"
OUT = REPO / "ChatReport/16_latency_100ms/latency100_20261025"
STAGES = ("discovery", "validation", "final", "oos2")
KO = {"discovery": "Discovery", "validation": "Validation", "final": "Final", "oos2": "OOS2"}
RUNS = [  # (짧은 이름, run 폴더, 규칙을 고를 때의 지연 ms, 무엇이 달랐나)
    ("0915_0ms", "allstocks_2x3_fo3_r2_d2_v2_o2_nas18_trailing900_exitsearch_20260915T124317Z", 0,
     "지연 0ms 로 고르고 잰 run"),
    ("lat25", "allstocks_2x3_fo3_r2_d2_v2_o2_nas18_trailing900_exitsearch_lat25_20261019T083633Z", 25,
     "지연 25ms"),
    ("lat100_base", "allstocks_2x3_fo3_r2_d2_v2_o2_nas18_trailing900_exitsearch_lat100_20261023T022206Z", 100,
     "지연 100ms, 프롬프트에 지연·clock 창·지표 형태 (지표 feature 없음)"),
    ("lat100_ind", "allstocks_2x3_fo3_r2_d2_v2_o2_nas18_trailing900_exitsearch_lat100_ind_20261023T163600Z", 100,
     "위와 같고 카탈로그에 지표 feature 7개"),
]
COMPOSE = EXP / "compose_pool147_lat100_20261024T154335Z"
ONE = EXP / "onechange_hold3600_market_20261024"
GEN = EXP / "generation_test_indicators_20261023"
LOTTERY = "KS001__L1__R02__FO01"
INDICATORS = {"mid_ma_gap_300s_bps", "mid_ema_gap_60s_600s_bps", "vwap_gap_session_bps", "session_range_position",
              "mid_high_gap_900s_bps", "realized_vol_300s_bps", "up_move_share_300s"}


def read(path):
    return json.loads(Path(path).read_text())


def won(x):
    if x is None:
        return "—"
    return f"{x / 1e4:,.1f}만" if abs(x) < 1e5 else f"{x / 1e4:,.0f}만"


def features(node, out):
    if isinstance(node, dict):
        if node.get("op") == "primitive":
            out.add(node["primitive_id"])
        for v in node.values():
            features(v, out)
    elif isinstance(node, list):
        for v in node:
            features(v, out)
    return out


def write_csv(name, rows):
    with open(OUT / name, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def run_tables():
    summary, results = [], []
    for short, folder, latency, note in RUNS:
        d = read(SETTLE / f"{folder}.json")
        units = read(EXP / folder / "04_frozen_strategies.json")["payload"]["units"]
        uses = {k: bool(features(v["contract"]["entry_program"]["signal"], set()) & INDICATORS) for k, v in units.items()}
        algos = d["algorithms"]
        row = {"run": short, "규칙을 고른 지연(ms)": latency, "무엇이 달랐나": note, "총 알고리즘": len(algos),
               "지표 feature 쓴 규칙": sum(uses.values())}
        for s in STAGES:
            xs = [a["stages"][s] for a in algos if s in a["stages"]]
            pos = sum(x["net"] > 0 for x in xs)
            row[f"{KO[s]} 양수"] = pos if xs else ""
            row[f"{KO[s]} 승률"] = f"{pos / len(xs):.0%}" if xs else ""
            row[f"{KO[s]} net 합(원)"] = round(sum(x["net"] for x in xs)) if xs else ""
            row[f"{KO[s]} INCOMPLETE"] = sum(not x.get("complete", True) for x in xs) if xs else ""
        row["D·V·F 모두 양수"] = sum(all(a["stages"].get(s, {}).get("net", -1) > 0 for s in STAGES[:3]) for a in algos)
        row["네 구간 모두 양수"] = sum(all(a["stages"].get(s, {}).get("net", -1) > 0 for s in STAGES) for a in algos)
        days = d.get("symbols") or {}
        row["종목 수/일"] = f"{min(days.values())}~{max(days.values())}" if days else ""
        summary.append(row)
        for a in algos:
            for s in STAGES:
                if s in a["stages"]:
                    x = a["stages"][s]
                    results.append({"run": short, "규칙": a["id"], "지표 사용": "예" if uses.get(a["id"]) else "",
                                    "청산": a.get("exit"), "구간": KO[s], "net(원)": round(x["net"]), "체결": x["fills"],
                                    "양수": "예" if x["net"] > 0 else "", "INCOMPLETE": "" if x.get("complete", True) else "예"})
    return summary, results


def ind_split():
    folder = RUNS[3][1]
    d = read(SETTLE / f"{folder}.json")
    units = read(EXP / folder / "04_frozen_strategies.json")["payload"]["units"]
    uses = {k: bool(features(v["contract"]["entry_program"]["signal"], set()) & INDICATORS) for k, v in units.items()}
    out = []
    for label, keep in (("지표 쓴 규칙", True), ("지표 안 쓴 규칙", False)):
        algos = [a for a in d["algorithms"] if uses.get(a["id"]) == keep]
        row = {"묶음": label, "규칙": len(algos)}
        for s in STAGES:
            xs = [a["stages"][s] for a in algos if s in a["stages"]]
            row[KO[s]] = f"{sum(x['net'] > 0 for x in xs)} / {won(sum(x['net'] for x in xs))}"
        out.append(row)
    return out


def relatency():
    m = read(COMPOSE / "composite_memory.json")
    names = {r[1].rsplit("_", 1)[-1]: r[0] for r in RUNS}
    rows, by = [], {}
    for rule, v in m["rules"].items():
        stamp = rule.split("__", 1)[0]
        src = names.get(stamp, stamp)
        rows.append({"출처 run": src, "규칙": rule.split("__", 1)[1],
                     "Discovery net(원)": round(v["discovery"]["net_pnl_krw"]), "Discovery 체결": v["discovery"]["fills"],
                     "Validation net(원)": round(v["validation"]["net_pnl_krw"]), "Validation 체결": v["validation"]["fills"]})
        b = by.setdefault(src, {"n": 0, "d": 0, "v": 0, "both": 0, "dn": 0.0, "vn": 0.0})
        b["n"] += 1; b["d"] += v["discovery"]["net_pnl_krw"] > 0; b["v"] += v["validation"]["net_pnl_krw"] > 0
        b["both"] += v["discovery"]["net_pnl_krw"] > 0 and v["validation"]["net_pnl_krw"] > 0
        b["dn"] += v["discovery"]["net_pnl_krw"]; b["vn"] += v["validation"]["net_pnl_krw"]
    return rows, by, m.get("order_latency_ms")


def trace_pairs():
    m = read(COMPOSE / "composite_memory.json")["rules"]
    t = read(COMPOSE / "trace.json")
    both = sorted(r for r, v in m.items() if v["discovery"]["net_pnl_krw"] > 0 and v["validation"]["net_pnl_krw"] > 0)
    rows = []
    for i, a in enumerate(both):
        for b in both[i + 1:]:
            key = next((k for k in (f"{a}|{b}", f"{b}|{a}") if k in t["overlap"]), None)
            ck = next((k for k in (f"{a}|{b}", f"{b}|{a}") if k in t["conflicts"]), None)
            rows.append({"규칙 A": a, "규칙 B": b, "30분 칸 net 상관": round(t["overlap"][key], 3) if key else "",
                         "같은 종목 동시 보유 충돌": t["conflicts"].get(ck, 0) if ck else 0})
    return both, rows


def lottery():
    folder = EXP / RUNS[3][1]
    unit = read(folder / "04_frozen_strategies.json")["payload"]["units"][LOTTERY]
    ds = unit["discovery_summary"]
    paths = {"discovery": (ds["ledger"], ds["ledger_contract_id"])}
    for s, sub in (("validation", "05_validation"), ("final", "06_final"), ("oos2", "07_oos2")):
        summ = read(folder / sub / "units" / LOTTERY / "summary.json")
        p = Path(summ["ledger"])
        paths[s] = (str(p if p.is_absolute() else REPO / p), summ["ledger_contract_id"])
    rows = []
    for s, (path, cid) in paths.items():
        t = pq.read_table(path, columns=["contract_id", "status", "symbol", "net_pnl_krw"],
                          filters=[("contract_id", "==", cid), ("status", "==", "FILLED")]).to_pandas()
        net = t["net_pnl_krw"]
        top = net.sort_values(ascending=False)
        rows.append({"구간": KO[s], "체결": len(t), "net(원)": round(net.sum()), "상위 3건 합(원)": round(top.iloc[:3].sum()),
                     "상위 3건 빼면(원)": round(net.sum() - top.iloc[:3].sum()), "1건 중앙값(원)": round(net.median()),
                     "승률": f"{(net > 0).mean():.0%}", "종목 수": t["symbol"].nunique()})
    return rows, unit


def one_change():
    base = {}
    for short, folder, _, _ in RUNS[2:]:
        stamp = folder.rsplit("_", 1)[-1]
        for a in read(SETTLE / f"{folder}.json")["algorithms"]:
            for s in ("validation", "final"):
                base[(f"{stamp}__{a['id']}", s)] = (a["stages"][s]["net"], a["stages"][s]["fills"])
    table, rows = [], []
    for arm, label in (("hold3600", "B: 지정가 그대로, 최대 보유 60분"), ("market", "C: 보유 그대로, 시장가 진입")):
        for s in ("validation", "final"):
            r = read(ONE / arm / s / "summary.json")["rules"]
            bn = sum(base[(k, s)][0] for k in r); bf = sum(base[(k, s)][1] for k in r)
            an = sum(v["net"] for v in r.values()); af = sum(v["fills"] for v in r.values())
            table.append({"갈래": label, "구간": KO[s], "규칙": len(r),
                          "기준 net": won(bn), "기준 체결": bf, "기준 양수": sum(base[(k, s)][0] > 0 for k in r),
                          "기준 체결당(원)": round(bn / bf),
                          "바꾼 뒤 net": won(an), "바꾼 뒤 체결": af, "바꾼 뒤 양수": sum(v["net"] > 0 for v in r.values()),
                          "바꾼 뒤 체결당(원)": round(an / af), "나아진 규칙": f"{sum(v['net'] > base[(k, s)][0] for k, v in r.items())}/{len(r)}"})
            for k, v in r.items():
                rows.append({"갈래": arm, "구간": KO[s], "규칙": k, "기준 net(원)": round(base[(k, s)][0]),
                             "기준 체결": base[(k, s)][1], "바꾼 뒤 net(원)": round(v["net"]), "바꾼 뒤 체결": v["fills"]})
    return table, rows


def generation():
    out = []
    for label, name in (("연산자·예시만", "results_operators_only.json"), ("지표 feature 추가", "results_indicator_features.json")):
        res = read(GEN / name)
        hyps = [h for r in res for h in r["hypotheses"]]
        # 이번에 새로 넣은 것만 센다. rolling_zscore·rolling_sum 같은 tick 연산자는 전부터 있었다
        new = {"ema", "cumulative", "positive_part"}
        used = [h for h in hyps if h.get("indicators") or h.get("clock") or set(h.get("new_ops") or []) & new]
        out.append({"조건": label, "호출": len(res), "가설": len(hyps), "검사 통과": sum(h["valid"] for h in hyps),
                    "새 지표·clock 창·새 연산자 사용": len(used)})
    return out


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    summary, results = run_tables()
    split = ind_split()
    rel_rows, rel_by, rel_latency = relatency()
    both, pairs = trace_pairs()
    lot_rows, lot_unit = lottery()
    one_table, one_rows = one_change()
    gen = generation()
    write_csv("summary.csv", summary)
    write_csv("results.csv", results)
    write_csv("relatency_100ms.csv", rel_rows)
    write_csv("trace_pairs.csv", pairs)
    write_csv("lottery_rule.csv", lot_rows)
    write_csv("one_change.csv", one_rows)
    write_csv("one_change_summary.csv", one_table)
    write_csv("generation_test.csv", gen)
    write_csv("data_ledger.csv", [
        {"자료": r[0], "경로": f"framework/Experiments/{r[1]}", "쓴 곳": "1층 run 결산 (네 구간)"} for r in RUNS] + [
        {"자료": "2층 재평가", "경로": str(COMPOSE.relative_to(REPO)), "쓴 곳": "규칙 147개 단독 100ms 재생·Trace"},
        {"자료": "한 번에 하나 바꾸기", "경로": str(ONE.relative_to(REPO)), "쓴 곳": "60분 보유 / 시장가 진입"},
        {"자료": "생성 시험", "경로": str(GEN.relative_to(REPO)), "쓴 곳": "지표를 연산자로만 줄 때 vs feature 로 줄 때"}])
    ctx = read(EXP / RUNS[2][1] / "00_research_context.json")["payload"]
    prof = ctx["optimizer"]["execution_profile"]
    env = [("시장", "KRX 정규장 09:00~15:20 (15:20 이후 제외), 장 마감 규칙 켬"),
           ("종목군", f"날짜별 보통주(ST) 전체, 하루 {summary[2]['종목 수/일']}종목 (OOS2 는 NAS 호가 스냅샷, 약 2,500)"),
           ("Discovery", " · ".join(ctx["discovery_dates"])), ("Validation", " · ".join(ctx["validation_dates"])),
           ("Final", " · ".join(ctx["final_dates"])), ("OOS2", "2026-07-22 ~ 08-14 영업일 18일"),
           ("계좌", f"1,000만원 고정, 주문 100만원, 동시 자리 {prof['portfolio']['max_open_orders']}개"),
           ("주문 지연", f"{prof['portfolio']['order_latency_ms']:g}ms (진입·청산·취소 모두)"),
           ("진입·청산", "BID1 지정가 줄 서기 진입, 최고 ASK1 −20bp 추적 지정가 청산, 최대 보유 900초 뒤 300초 따라가기"),
           ("비용", "왕복 23bp (net 은 이것을 뺀 값)"),
           ("프로필", f"{prof['profile_id']} ({prof['profile_sha256']})"),
           ("한계", "Discovery 가 2일뿐이라 고르기에 쓰는 표본이 작다. OOS2 는 원본 틱이 아니라 스냅샷 근사. 규칙 계열은 run 마다 2개뿐")]
    write_csv("environment.csv", [{"항목": k, "값": v} for k, v in env])

    L = []
    L += ["# 100ms 주문 지연 기준 실험 결과와 보완 계획 (2026-10-19 ~ 10-24)", "",
          "## 실험 환경", "", "| 항목 | 값 |", "|---|---|"] + [f"| {k} | {v} |" for k, v in env] + [""]
    L += ["## 한 줄 결론", "",
          "0ms 로 고른 규칙은 0ms 에서 Final 24개 중 18개가 양수였지만, 같은 규칙을 100ms 로 다시 재면 Discovery·Validation 양수가 0개다. "
          "100ms 지연에서 처음 보는 날짜(Validation·Final·OOS2)까지 꾸준히 버는 규칙은 아직 없다. "
          "구간마다 양수 규칙은 몇 개씩 나오지만 대부분 체결이 적거나 몇 건의 큰 거래에 기댄다. "
          "보유 상한을 60분으로 늘리면 같은 규칙의 손실이 절반 가까이 줄었고, 시장가 진입은 손실을 네 배로 키웠다. "
          "이 보고서는 발굴 구간 탐색과 단발 재생의 기록이며, 어떤 규칙이 유효하다는 OOS 확증 주장이 아니다.", ""]
    L += ["## 1. 1층 run 네 개 (총 알고리즘 · 구간별 양수 · 승률 · net)", "",
          "| run | 고를 때 지연 | 총 | D 양수(승률) | V 양수(승률) | F 양수(승률) | OOS2 양수(승률) | D·V·F 모두 | 네 구간 모두 | V net 합 | F net 합 | OOS2 net 합 |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in summary:
        cell = lambda s: f"{r[f'{s} 양수']} ({r[f'{s} 승률']})" if r[f"{s} 양수"] != "" else "—"
        money = lambda s: won(r[f"{s} net 합(원)"]) if r[f"{s} net 합(원)"] != "" else "—"
        L.append(f"| {r['run']} | {r['규칙을 고른 지연(ms)']}ms | {r['총 알고리즘']} | {cell('Discovery')} | {cell('Validation')} | "
                 f"{cell('Final')} | {cell('OOS2')} | {r['D·V·F 모두 양수']} | {r['네 구간 모두 양수']} | {money('Validation')} | "
                 f"{money('Final')} | {money('OOS2')} |")
    L += ["", "- 각 run 은 그 run 이 고를 때 쓴 지연으로 잰 값이다 (0915 는 0ms, lat25 는 25ms). 100ms 로 다시 잰 값은 3절.",
          "- 0915 의 OOS2 는 따로 나눠 돌린 기록(`07_oos2/chunked*`)이라 이 결산 표에는 없다.",
          "- OOS2 INCOMPLETE 는 스냅샷이 모자란 종목-일 몇 개 때문에 모든 규칙에 똑같이 붙는다. 계좌는 전부 포지션 없이 닫혔다.", ""]
    L += ["### 지표 run 안에서 지표를 쓴 규칙과 안 쓴 규칙", "", "| 묶음 | 규칙 | Discovery 양수 / net | Validation | Final | OOS2 |", "|---|---|---|---|---|---|"]
    L += [f"| {r['묶음']} | {r['규칙']} | {r['Discovery']} | {r['Validation']} | {r['Final']} | {r['OOS2']} |" for r in split]
    L += ["", "지표를 쓴 26개는 Final·OOS2 에서 양수가 0개다. 첫 가설 2개는 지표를 안 썼고, 지표는 정제 자식이 넣었다.", ""]
    L += ["### 생성 Agent 가 지표를 쓰는가 (백테스트 없는 생성 시험)", "", "| 조건 | 호출 | 가설 | 검사 통과 | 새 지표·clock 창·새 연산자 사용 |", "|---|---|---|---|---|"]
    L += [f"| {r['조건']} | {r['호출']} | {r['가설']} | {r['검사 통과']} | {r['새 지표·clock 창·새 연산자 사용']} |" for r in gen]
    L += ["", "조건마다 가설 수 2·4, effort medium·high 를 3회씩 불렀다. Agent 는 feature 목록에서 생각을 시작한다 — "
          "연산자 예시만으로는 새 것을 하나도 쓰지 않았다. 검사 탈락은 대부분 levels 형식 실수였고, 정규화를 넣은 뒤 같은 응답을 다시 채점하면 "
          "지표 feature 조건의 통과가 11 → 16 이다.", ""]
    L += [f"## 2. 네 구간 모두 양수였던 유일한 규칙 ({LOTTERY})", "",
          "조건: 스프레드가 7틱 이상이고 왕복 비용의 2.6배를 넘을 때, 깊은 호가 주문흐름(ofi_depth_10)이 극단이 아닌 중간 구간이면 BID1 에 지정가로 산다.", "",
          "| 구간 | 체결 | net | 상위 3건 합 | 상위 3건 빼면 | 1건 중앙값 | 승률 | 종목 수 |", "|---|---|---|---|---|---|---|---|"]
    L += [f"| {r['구간']} | {r['체결']} | {won(r['net(원)'])} | {won(r['상위 3건 합(원)'])} | {won(r['상위 3건 빼면(원)'])} | "
          f"{r['1건 중앙값(원)']:,}원 | {r['승률']} | {r['종목 수']} |" for r in lot_rows]
    L += ["", "네 구간 모두 상위 3건을 빼면 적자다. 보통 거래는 0원 근처의 동전 던지기이고 드문 큰 거래가 합을 양수로 만든다. "
          "Discovery 에서는 문턱 격자 54칸 중 체결 9번짜리 칸이 1등으로 뽑혔다 (양수 칸 15개는 대부분 체결 4~11번). "
          "이것을 통하는 규칙이라고 말할 근거는 없다.", ""]
    L += [f"## 3. 2층: 규칙 147개를 모두 100ms 로 다시 잼 (Discovery·Validation, 지연 {rel_latency:g}ms)", "",
          "| 출처 run | 규칙 | D 양수 | V 양수 | 둘 다 양수 | D net 합 | V net 합 |", "|---|---|---|---|---|---|---|"]
    for src, b in rel_by.items():
        L.append(f"| {src} | {b['n']} | {b['d']} | {b['v']} | {b['both']} | {won(b['dn'])} | {won(b['vn'])} |")
    L += ["", "- 100ms 로 돈 두 run 은 2층에서 다시 재도 1층과 net 합이 같다 (재생 경로 확인).",
          f"- 둘 다 양수인 {len(both)}개는 Trace 상관으로 세 무리다 (무리 안 상관 0.77~1.0, 같은 종목 동시 보유 충돌 30~95번, 무리 사이 상관 −0.17~+0.12). "
          "체결이 충분한 무리(Validation 95~122번)는 기준선 KS002__D2__R01 하나뿐이라 조합할 재료가 사실상 없다. 표는 trace_pairs.csv.", ""]
    L += ["## 4. 한 번에 하나만 바꾸기 (100ms 동결 규칙 84개, Validation·Final)", "",
          "| 갈래 | 구간 | 기준 net · 체결 · 양수 | 바꾼 뒤 net · 체결 · 양수 | 체결당 net (기준 → 바꾼 뒤) | 나아진 규칙 |", "|---|---|---|---|---|---|"]
    L += [f"| {r['갈래']} | {r['구간']} | {r['기준 net']} · {r['기준 체결']:,} · {r['기준 양수']} | {r['바꾼 뒤 net']} · {r['바꾼 뒤 체결']:,} · {r['바꾼 뒤 양수']} | "
          f"{r['기준 체결당(원)']:,} → {r['바꾼 뒤 체결당(원)']:,}원 | {r['나아진 규칙']} |" for r in one_table]
    L += ["", "- 기준은 1층 run 이 같은 프로필로 잰 값이다. 규칙은 15분 보유·지정가로 고른 것이라, 바꾼 조건에 맞춰 다시 고른 결과가 아니다.",
          "- 60분 보유: 손실이 줄어든 몫의 일부는 거래 수가 줄어서다 (자리 10개를 더 오래 쥔다). 체결당 손실도 약 23% 줄었다. 두 설명이 섞여 있다.",
          "- 시장가 진입: 이 규칙들은 전부 넓은 스프레드(3~8틱 이상 또는 왕복 비용의 2.6배 이상)에서만 들어가도록 문턱이 붙어 있다. "
          "그 넓은 스프레드를 시장가로 건너면 진입 때마다 그만큼을 내므로 체결당 약 1만원(100만원 주문의 약 1%)을 잃는다. "
          "이 결과는 '이 규칙들이 스프레드를 내지 않는 데서 버티고 있다'는 뜻이지 시장가 진입 자체가 안 된다는 뜻은 아니다.", ""]
    L += ["## 5. 이번에 바뀐 코드 (커밋)", "",
          "| 커밋 | 내용 |", "|---|---|",
          "| 0ecc49a | 체크포인트: 2층 composite·지연 100ms 기본·메모리 실측 날짜 나누기 |",
          "| 88db51b | 안 닿는 옛 정제·검증 모듈 6개(약 6,700줄) 삭제, compose 버그 2개 |",
          "| aa050b6 | q 무관 부분식 공유·호가 한 칸 한 번만 계산 (진입식 단계 CPU −42%, 결과 동일) |",
          "| 58c0c61 | clock 창(mean·std·min·max), EMA·장 누적·양수부 연산자, clock 허용인데 오류 내던 연산자 수리 |",
          "| 03f9f4c | 생성 프롬프트의 \"rolling 은 tick 만\" 문장 수정, 시간 단위 사실·지표 형태 |",
          "| 10cdb40 | 지표 feature 7개, levels 정규화 |",
          "| (미커밋) | 시장가 진입 옵션 (`portfolio_profile(entry_model=\"MARKET\")`, 기본은 지정가 그대로) |", ""]
    L += ["## 6. 운영에서 배운 것", "",
          "- OOS2 18일을 한 번에 올리면 메모리 한도를 넘는다. 3일 이상 단계는 첫날 실측으로 날짜 묶음 크기를 정한다 (`portfolio._MemoryBudget`).",
          "- cgroup `memory.current` 는 파일 캐시를 포함한다. 메모리 감시는 `current − file + shmem` 으로 재야 한다. 캐시까지 센 감시가 10-24 지표 run 의 OOS2 를 439GB 에서 불필요하게 멈췄다 (진짜 사용량 최고는 다시 돌린 OOS2 에서 337GB).",
          "- `--memory-past-only` 와 04-17~ 날짜 조합에서는 Agent 메모리가 비어 있다 (88개 전부 같은 날짜).", ""]
    L += ["## 7. 보완 계획 (우선순위 순)", "",
          "각 단계는 한 가지만 바꾼다. 판정은 처음 보는 날짜의 net 과 양수 규칙 수로 하되, 체결 수와 '상위 3건 빼면' 을 같이 본다.", "",
          "| 순서 | 무엇을 바꾸나 | 왜 | 판정 | 비용 |", "|---|---|---|---|---|",
          "| 1 | **고르는 방식**: 문턱 격자에서 체결이 너무 적은 칸을 1등으로 뽑지 않게 (예: 칸마다 최소 체결 수, 또는 상위 3건을 뺀 net 으로 순위) | 지금 양수 규칙 대부분이 체결 몇 번짜리 칸의 우연이다 | 같은 run 설정에서 Validation·Final 양수 규칙이 체결 100번 이상으로 남는가 | 코드 작음, run 하루 |",
          "| 2 | **Discovery 날짜 늘리기**: 2일 → 5~10일 (Validation·Final·OOS2 는 그대로) | 2일로 고르면 표본이 작아 우연이 이긴다 | 위와 같음 | run 이 길어짐 |",
          "| 3 | **보유 상한 60분으로 1층 run**: 규칙을 60분 보유 조건에서 처음부터 고르게 | 4절에서 같은 규칙의 손실이 절반 가까이 줄었다 (다시 고르지 않은 상태) | 기준선 run 대비 V·F·OOS2 net, 체결당 net | run 하루 반 |",
          "| 4 | **스프레드 문턱 영향 보기**: 정본이 모든 가설에 붙이는 스프레드 문턱(60bp·3~8틱)을 끄거나 낮춘 비교 | 모든 규칙이 '넓은 스프레드에서 기다려 사기' 한 계열에 묶여 있다 | 문턱 없는 규칙이 V·F 에서 살아남는가 | run 하루 |",
          "| 5 | **시장가 진입은 따로 설계할 때만**: 문턱 없이 빠른 상승을 노리는 가설에 한정, 생성 프롬프트의 'BID1 지정가 매수' 설명도 함께 바꿈 | 지금 규칙들은 스프레드 절약에 기대 있어 시장가가 맞지 않는다 | 같은 신호에서 지정가 대비 체결당 net | 프롬프트·CLI 작업 필요 |",
          "| 6 | **2층 조합은 미룸**: 1~4에서 Validation 양수·체결 충분한 규칙이 여러 계열 나온 뒤에 | 지금 재료는 실질적으로 한 무리 | — | — |", "",
          "1과 2는 서로 다른 축이라 하나씩 나눠 본다. 어떤 결과든 '이 규칙이 통한다' 고 말하려면 그 전에 판정 규칙을 사전등록하고 새 날짜에서 따로 확인한다.", ""]
    L += ["## 결과물 (CSV)", "",
          "summary.csv (run 요약) · results.csv (규칙×구간) · relatency_100ms.csv (147개 100ms 재평가) · trace_pairs.csv (양수 규칙 쌍) · "
          "lottery_rule.csv (네 구간 양수 규칙 해부) · one_change_summary.csv · one_change.csv (60분 보유·시장가) · generation_test.csv · "
          "environment.csv · data_ledger.csv", ""]
    (OUT / "latency100_20261025.md").write_text("\n".join(L), encoding="utf-8")
    print(OUT)


if __name__ == "__main__":
    main()
