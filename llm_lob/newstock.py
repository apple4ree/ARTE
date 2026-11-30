"""새 종목: 세 번째 사전등록 실험. 같은 테스트 10일, 지금까지 이 연구에서 한 번도 보지 않은 종목 넷.

종목 = 매그니피센트 7 중 NVDA·MSFT 를 뺀 나머지 가운데 우리 피드에 있는 것 (META 는 피드에 없음).
첫 등록서에 체크섬이 걸린 파일은 고치지 않는다. 종목 목록만 이 프로세스 안에서 늘린다
(NVDA·MSFT 의 번호 0·1 은 그대로라 기존 시드·섞은 순서가 바뀌지 않는다).
조건: 쓰기 A1 (5회) · 상황 고르기 (1회) · 균등 고르기 · kNN-5 검색 (호출 없음), 두 모델.

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.newstock grid
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.newstock run --workers 10
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.newstock score
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

import numpy as np
import pandas as pd

from . import config as C

NEW = ("AAPL", "AMZN", "GOOGL", "TSLA")
C.SYMBOLS = ("NVDA", "MSFT") + NEW

from . import grid as G  # noqa: E402  (종목 목록을 늘린 뒤에 가져온다)
from . import prompt as P  # noqa: E402
from . import windows as W  # noqa: E402
from .baselines import candidates, retrieval, shown_order  # noqa: E402
from .call import generate  # noqa: E402
from .repair import repair  # noqa: E402
from .run import records, run_dir, s_prompt  # noqa: E402
from .score import boot, boot_ratio, crps, crps_mix, feats, holm, past_vol, signflip_p  # noqa: E402

PER_SLOT = 2
SKIPPED = []
GAP_S = 60
EXP_A, EXP_C = "an", "cn"


def units():
    """grid.units 와 같은 규칙 (창고 날짜 1호가 수량 중앙값). 새 종목이 캐시에 없으면 더해 넣는다."""
    f = C.DATA / "units.json"
    out = json.loads(f.read_text()) if f.exists() else {}
    for s in C.SYMBOLS:
        if s not in out:
            q = np.concatenate([np.concatenate([G.load(s, d)["bid_q"][:, 0], G.load(s, d)["ask_q"][:, 0]])
                                for d in C.LIBRARY])
            out[s] = float(np.median(q))
    f.write_text(json.dumps(out, indent=1))
    return out


def build_grids():
    jobs = [(s, d) for s in NEW for d in C.LIBRARY + C.TEST if not G.path(s, d).exists()]
    with ProcessPoolExecutor(4) as pool:
        for done in pool.map(G.build, jobs):
            print(*done, flush=True)
    print(units())


def swap_dist(s):
    return W.nearest(s.symbol, s.slot, W.features(W.current(s), False), False, 1, 0)[0][1]


def starts():
    """종목·날짜·칸마다 PER_SLOT 개. 서로 GAP_S 초 이상. 교체 과거 거리 상한을 넘는 시각은 건너뛴다
    (후보 검색이 A2 출처를 빼는 데 그 매칭을 쓰기 때문. 입력만 보는 규칙)."""
    out = []
    for symbol in NEW:
        i = C.SYMBOLS.index(symbol)
        for date in C.TEST:
            for slot, (lo, hi) in enumerate(C.SLOTS):
                rng = np.random.default_rng([C.SEED, 2028, i, int(date), slot])
                taken = []
                while len(taken) < PER_SLOT:
                    t = int(rng.integers(W.second(lo), W.second(hi) - C.FUTURE_S))
                    if all(abs(t - u) >= GAP_S for u in taken):
                        if swap_dist(W.Start(symbol, date, slot, t)) > C.SWAP_MAX_DIST:
                            SKIPPED.append((symbol, date, slot, t))
                            continue
                        taken.append(t)
                out += [W.Start(symbol, date, slot, t) for t in taken]
    return out


def sid(s):
    return f"{s.id}_{s.t0}"


def run(workers):
    unit = units()
    a_log, c_log = run_dir(EXP_A, "test") / "raw.jsonl", run_dir(EXP_C, "test") / "raw.jsonl"
    have_a, have_c = records(a_log), records(c_log)
    jobs = []
    for s in starts():
        ref = int(W.current(s)["bid_px"][0, 0])
        a1 = P.build(P.encode(W.past(s), ref, unit[s.symbol]), P.encode(W.current(s), ref, unit[s.symbol]))
        for m in C.MODELS:
            jobs += [((EXP_A, "test", m, "A1", sid(s), k), m, a1, a_log, P.SCHEMA) for k in range(C.SAMPLES_A)]
            jobs.append(((EXP_C, "test", m, sid(s), 0), m, s_prompt(s, "c"), c_log, P.SELECT_SCHEMA))
    jobs = [jobs[i] for i in np.random.default_rng(C.SEED).permutation(len(jobs))]
    for log in (a_log, c_log):
        (log.parent / "plan.json").write_text(json.dumps({"calls": sum(j[3] == log for j in jobs)}))
    jobs = [j for j in jobs if j[0] not in (have_a if j[3] == a_log else have_c)]
    print(f"{len(jobs)} calls", flush=True)
    with ThreadPoolExecutor(workers) as pool:
        for i, r in enumerate(pool.map(lambda j: generate(list(j[0]), j[1], j[2], j[3], j[4]), jobs)):
            print(i, r["key"], round(r["seconds"], 1), "ERR" if r["response"] is None else "", flush=True)


def score():
    unit, ss = units(), {sid(s): s for s in starts()}
    write, weights, valid = {}, {}, []
    for (_, _, m, _, key, _), r in records(run_dir(EXP_A, "test") / "raw.jsonl").items():
        s = ss[key]
        ref = int(W.current(s)["bid_px"][0, 0])
        seconds, _ = P.parse(r["response"])
        rows, st = repair(seconds, P.encode(W.current(s), ref, unit[s.symbol]))
        write.setdefault((m, key), []).append(feats(P.decode(rows, ref, unit[s.symbol]))["mid"][9])
        valid.append({"method": f"{m}/A1", "ok": st.count("ok") / len(st)})
    for (_, _, m, key, _), r in records(run_dir(EXP_C, "test") / "raw.jsonl").items():
        p, error = P.parse_select(r["response"], C.K_CANDIDATES)
        w = np.full(C.K_CANDIDATES, 1 / C.K_CANDIDATES)
        if p is not None:
            w[shown_order(ss[key])] = p
        weights[m, key] = w
        valid.append({"method": f"{m}/context", "ok": float(error is None)})
    rows = []
    for key, s in ss.items():
        now = feats(W.current(s))["mid"][0]
        y = feats(W.future(s))["mid"][9] - now
        x = np.array([feats(c)["mid"][9] for c in candidates(s)]) - now
        k5 = np.array([feats(c)["mid"][9] for c in retrieval(s)]) - now
        r = {"sid": key, "day": s.date, "symbol": s.symbol, "abs_real": abs(y),
             "past_vol": past_vol(W.window(W.past(s), W.current(s))),
             "uniform": crps_mix(np.full(C.K_CANDIDATES, 1 / C.K_CANDIDATES), x, y), "knn5": crps(k5, y, False)}
        for m in C.MODELS:
            if (m, key) in write:
                g = np.array(write[m, key]) - now
                r[f"{m}_write"], r[f"{m}_abs"] = crps(g, y), np.abs(g).mean()
            if (m, key) in weights:
                r[f"{m}_context"] = crps_mix(weights[m, key], x, y)
        rows.append(r)
    per = pd.DataFrame(rows)
    per["high_vol"] = per.groupby("symbol")["past_vol"].transform(lambda v: v > v.median())

    ratio, tests = [], []
    for m in C.MODELS:
        est, lo, hi = boot_ratio(per[f"{m}_abs"], per["abs_real"], per["day"])
        ratio.append({"id": f"N1 {m}", "what": "write A1 movement ratio", "est": est, "lo": lo, "hi": hi,
                      "verdict": "supported" if hi < 0.5 else "not supported"})
        for name, what, diff in ((f"N2 {m}", "uniform − write A1", per["uniform"] - per[f"{m}_write"]),
                                 (f"N3 {m}", "context − uniform", per[f"{m}_context"] - per["uniform"]),
                                 (f"N4 {m}", "kNN-5 − write A1", per["knn5"] - per[f"{m}_write"])):
            mean, lo, hi = boot(diff, per["day"])
            tests.append({"id": name, "what": what, "est": mean, "lo": lo, "hi": hi,
                          "p": signflip_p(diff, per["day"]), "n": int(diff.notna().sum())})
        d = per.assign(gap=per[f"{m}_write"] - per["uniform"])
        by_day = d.groupby(["day", "high_vol"])["gap"].mean().unstack()
        inter = by_day[True] - by_day[False]
        mean, lo, hi = boot(inter.to_numpy(), inter.index.to_numpy())
        tests.append({"id": f"N5 {m}", "what": "(write − uniform) high-vol half − low-vol half", "est": mean,
                      "lo": lo, "hi": hi, "p": signflip_p(inter.to_numpy(), inter.index.to_numpy()), "n": len(per)})
    t = pd.DataFrame(tests)
    t["p_holm"] = holm(t["p"].to_numpy())
    t["verdict"] = np.where(t["p_holm"] < 0.05, np.where(t["est"] > 0, "detected (+)", "detected (−)"), "not detected")
    out = C.REPORT / f"test_{C.config_hash()}"
    pd.DataFrame(ratio).to_csv(out / "new_ratio.csv", index=False)
    t.to_csv(out / "new_confirm.csv", index=False)
    per.to_csv(out / "new_per_start.csv", index=False)
    pd.DataFrame(valid).groupby("method").mean().reset_index().to_csv(out / "new_validity.csv", index=False)
    print(pd.DataFrame(ratio).round(3).to_string(index=False))
    print(t.round(3).to_string(index=False))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("cmd", choices=("grid", "starts", "run", "score"))
    parser.add_argument("--workers", type=int, default=10)
    args = parser.parse_args()
    if args.cmd == "grid":
        build_grids()
    elif args.cmd == "run":
        run(args.workers)
    elif args.cmd == "score":
        score()
    else:
        ss = starts()
        print(len(ss), "skipped", SKIPPED)
        print(pd.Series([s.symbol for s in ss]).value_counts().to_dict())


if __name__ == "__main__":
    main()
