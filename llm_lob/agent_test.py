"""여덟 번째 사전등록: 에이전트 작성자 (agent.py 의 knnq) 를 감사 테스트 시작점 300개에서.

시작점 = 첫 등록 테스트 60개 (NVDA·MSFT, W.starts("test")) + 세 번째 등록 240개 (새 종목, newstock.starts).
비교 = 같은 시작점의 A1 쓰기 응답 (이미 있음, 5개), kNN-5, kNN-50 분위수, 큐 반응형 (20경로, 창고 보정).
1차 지표 = 경로 5개를 정해진 집합으로 본 exact CRPS (10초 중간가 변화, 틱). 큐 반응형은 앞 5경로. fair CRPS 는 보조.
GPT 는 바로, Claude 는 사용량이 풀린 뒤 (10-23 06:00 UTC 이후) 같은 규칙으로 돌린다.

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.agent_test run --model gpt --workers 12
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.agent_test score
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

import numpy as np
import pandas as pd

from . import newstock as N                      # 종목 목록을 6개로 늘린다 (NVDA·MSFT 번호 그대로)
from . import agent as A
from . import call
from . import config as C
from . import prompt as P
from . import qr as Q
from . import windows as W
from .baselines import retrieval
from .grid import load, units
from .repair import repair
from .run import records, run_dir
from .score import boot, boot_ratio, crps, holm, signflip_p

OUT = C.REPORT / "agent_test"
VARIANT = "knnq"


def starts():
    first = [s for s in W.starts("test") if s.symbol in ("NVDA", "MSFT")]
    return first + N.starts()


def a1_sid(s):
    return s.id if s.symbol in ("NVDA", "MSFT") else N.sid(s)


def a1_samples():
    """(모델, 시작점 키) → A1 응답 5개."""
    out = {}
    for exp in ("a", N.EXP_A):
        for k, r in records(run_dir(exp, "test") / "raw.jsonl").items():
            if k[3] == "A1":
                out.setdefault((k[2], k[4]), []).append(r["response"])
    return out


def run(model, workers):
    call.SYSTEM = A.SYSTEM
    have = A.raw()
    ss = starts()

    def one(s):
        paths, steps = A.episode(s, model, VARIANT, have, True)
        print(model, A.sid_of(s, True), steps, "paths", len(paths or []), flush=True)
        return {"model": model, "sid": A.sid_of(s, True), "steps": steps, "paths": paths}

    with ThreadPoolExecutor(workers) as pool:
        res = list(pool.map(one, ss))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"episodes_{model}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in res))


def moves_from_model_rows(rows_list, ref, m0):
    return np.array([(r["bid_px"][-1, 0] + r["ask_px"][-1, 0]) / 2 + ref for r in rows_list]) - m0


def job(a):
    s, agent, a1 = a
    g = load(s.symbol, s.date)
    unit, ref = units()[s.symbol], int(g["bid_px"][s.t0, 0])
    m0 = (g["bid_px"][s.t0, 0] + g["ask_px"][s.t0, 0]) / 2
    y = (g["bid_px"][s.t0 + 10, 0] + g["ask_px"][s.t0 + 10, 0]) / 2 - m0
    now = P.encode(W.current(s), ref, unit)
    sets = {}
    for model in ("gpt", "claude"):
        if agent.get(model):
            got = A.read_paths(agent[model], s)
            if got:
                sets[f"agent_{model}"] = moves_from_model_rows([r for r, _ in got], ref, m0)
        if a1.get(model):
            rows = [repair(P.parse(t)[0], now)[0] for t in a1[model] if t]
            if rows:
                sets[f"A1_{model}"] = moves_from_model_rows(rows, ref, m0)
    k5 = retrieval(s)
    sets["kNN-5"] = np.array([(f["bid_px"][9, 0] + f["ask_px"][9, 0]) / 2 for f in k5]) - m0
    fut = A.knn_futures(s)
    mv = np.array([(f["bid_px"][9, 0] + f["ask_px"][9, 0]) / 2 for f in fut]) - m0
    order = np.argsort(mv, kind="stable")
    sets["kNN-50q"] = mv[order[[int(round(p * (len(fut) - 1))) for p in (0.1, 0.3, 0.5, 0.7, 0.9)]]]
    rng = np.random.default_rng([C.SEED, 81, int(s.date), s.t0])
    m = Q.model(s.symbol)
    qr = []
    for _ in range(20):
        states, _ = Q.simulate(m, Q.start_book(s.symbol, s.date, s.t0), C.FUTURE_S, {}, rng)
        qr.append((states[-1]["bid"][0][0] + states[-1]["ask"][0][0]) / 2)
    sets["qr"] = np.array(qr) - m0
    rows = []
    for name, x in sets.items():
        rows.append({"method": name, "sid": A.sid_of(s, True), "symbol": s.symbol, "day": s.date, "real": y,
                     "gen_abs": np.abs(x).mean(), "exact": crps(x[:5], y, False), "fair": crps(x, y, True) if len(x) > 1 else abs(x[0] - y)})
    return rows


def confirm(d):
    """모델마다: T0 움직임 비율 하한 > 0.5, T1 에이전트 − A1, T2 − kNN-5, T3 − 큐 반응형, T4 − kNN-50q (exact CRPS).
    거래일 평균 10개에 부호 뒤집기 (양측), Holm 은 모델마다 4개."""
    out = []
    for model in ("gpt", "claude"):
        a = d[d.method == f"agent_{model}"].set_index("sid")
        if a.empty:
            continue
        est, lo, hi = boot_ratio(a["gen_abs"].to_numpy(), np.abs(a["real"]).to_numpy(), a["day"].to_numpy())
        out.append({"test": "T0", "model": model, "est": est, "lo": lo, "hi": hi, "p": np.nan,
                    "verdict": "지지" if lo > 0.5 else "지지 못 함"})
        rows = []
        for name, base in (("T1", f"A1_{model}"), ("T2", "kNN-5"), ("T3", "qr"), ("T4", "kNN-50q")):
            b = d[d.method == base].set_index("sid")
            common = a.index.intersection(b.index)
            diff = (a.loc[common, "exact"] - b.loc[common, "exact"]).to_numpy()
            days = a.loc[common, "day"].to_numpy()
            est, lo, hi = boot(diff, days)
            rows.append({"test": name, "model": model, "est": est, "lo": lo, "hi": hi, "p": signflip_p(diff, days), "n": len(common)})
        t = pd.DataFrame(rows)
        t["p_holm"] = holm(t["p"].to_numpy())
        t["verdict"] = np.where(t["p_holm"] < 0.05, np.where(t["est"] < 0, "검출 (에이전트 나음)", "검출 (에이전트 못함)"), "검출 못 함")
        out += t.to_dict("records")
    return pd.DataFrame(out)


def score():
    agent = {}
    for f in OUT.glob("episodes_*.jsonl"):
        for line in f.read_text().splitlines():
            e = json.loads(line)
            agent.setdefault(e["sid"], {})[e["model"]] = e["paths"]
    a1 = a1_samples()
    jobs = [(s, agent.get(A.sid_of(s, True), {}), {m: a1.get((m, a1_sid(s))) for m in ("gpt", "claude")}) for s in starts()]
    with ProcessPoolExecutor(48) as pool:
        d = pd.DataFrame([r for res in pool.map(job, jobs, chunksize=2) for r in res])
    d.to_csv(OUT / "agent_test_runs.csv", index=False)
    summ = d.groupby("method").apply(lambda g: pd.Series({"starts": len(g), "move_ratio": g.gen_abs.sum() / g.real.abs().sum(),
                                                          "exact": g.exact.mean(), "fair": g.fair.mean()}), include_groups=False)
    summ.to_csv(OUT / "agent_test_summary.csv")
    print(summ.round(3).to_string())
    t = confirm(d)
    t.to_csv(OUT / "agent_test_confirm.csv", index=False)
    print(t.round(4).to_string())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=("run", "score", "calibrate"))
    parser.add_argument("--model", choices=("gpt", "claude"), default="gpt")
    parser.add_argument("--workers", type=int, default=12)
    a = parser.parse_args()
    if a.what == "run":
        run(a.model, a.workers)
    elif a.what == "score":
        score()
    else:                                         # 새 종목 큐 반응형 보정 (창고 날짜만)
        for sym in N.NEW:
            Q.model(sym)
            print(sym, "calibrated")


if __name__ == "__main__":
    main()
