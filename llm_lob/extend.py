"""확장 표본: 첫 사전등록(llm_lob_oos_20261016) 의 F3·F4 검정력을 높이려는 두 번째 사전등록 실험.

첫 등록서에 체크섬이 걸린 파일(config·prompt·windows·... ·score)은 고치지 않고 가져다 쓴다.
같은 테스트 10일, 같은 칸에서 칸마다 새 시작점 5개 (기존 시작점·서로와 60초 이상, 결과는 본 적 없음).
조건: 쓰기 A1 (5회) · 상황 고르기 (1회) · 균등 고르기 (호출 없음), 두 모델.

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.extend run --workers 10
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.extend score
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from . import config as C
from . import prompt as P
from . import windows as W
from .baselines import candidates, shown_order
from .call import generate
from .grid import units
from .repair import repair
from .run import records, run_dir, s_prompt
from .score import boot, crps, crps_mix, feats, holm, past_vol, signflip_p

PER_SLOT = 5
SKIPPED = []          # 교체 과거 거리 상한을 넘어 건너뛴 시각
GAP_S = 60
EXP_A, EXP_C = "ax", "cx"


def swap_dist(s):
    """windows.swap_past 와 같은 매칭의 거리 (상한을 넘어도 예외 없이)."""
    return W.nearest(s.symbol, s.slot, W.features(W.current(s), False), False, 1, 0)[0][1]


def starts():
    """칸마다 새 시작점 PER_SLOT 개. 기존 시작점과 이미 뽑은 것에서 GAP_S 초 이상 떨어진 시각만."""
    old = {(s.symbol, s.date, s.slot): s.t0 for s in W.starts("test")}
    out = []
    for i, symbol in enumerate(C.SYMBOLS):
        for date in C.TEST:
            for slot, (lo, hi) in enumerate(C.SLOTS):
                rng = np.random.default_rng([C.SEED, 2027, i, int(date), slot])
                taken = [old[symbol, date, slot]]
                while len(taken) < PER_SLOT + 1:
                    t = int(rng.integers(W.second(lo), W.second(hi) - C.FUTURE_S))
                    if all(abs(t - u) >= GAP_S for u in taken):
                        if swap_dist(W.Start(symbol, date, slot, t)) > C.SWAP_MAX_DIST:
                            SKIPPED.append((symbol, date, slot, t))       # 입력만 보고 정하는 규칙. 결과는 안 봄
                            continue
                        taken.append(t)
                out += [W.Start(symbol, date, slot, t) for t in taken[1:]]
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
    for exp, log in ((EXP_A, a_log), (EXP_C, c_log)):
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
        seconds, error = P.parse(r["response"])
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
        r = {"sid": key, "day": s.date, "symbol": s.symbol, "abs_real": abs(y),
             "past_vol": past_vol(W.window(W.past(s), W.current(s))),
             "uniform": crps_mix(np.full(C.K_CANDIDATES, 1 / C.K_CANDIDATES), x, y)}
        for m in C.MODELS:
            if (m, key) in write:
                g = np.array(write[m, key]) - now
                r[f"{m}_write"], r[f"{m}_abs"] = crps(g, y), np.abs(g).mean()
            if (m, key) in weights:
                r[f"{m}_context"] = crps_mix(weights[m, key], x, y)
        rows.append(r)
    per = pd.DataFrame(rows)
    per["high_vol"] = per.groupby("symbol")["past_vol"].transform(lambda v: v > v.median())

    tests = []
    for m in C.MODELS:
        for name, diff in ((f"G1 {m}", per[f"{m}_context"] - per[f"{m}_write"]),
                           (f"G2 {m}", per[f"{m}_context"] - per["uniform"])):
            mean, lo, hi = boot(diff, per["day"])
            tests.append({"id": name, "what": "context − write A1" if name[1] == "1" else "context − uniform",
                          "est": mean, "lo": lo, "hi": hi, "p": signflip_p(diff, per["day"]), "n": int(diff.notna().sum())})
        # G3: 쓰기 − 균등 의 차이가 과거 변동성 높은 절반에서 더 큰가 (날짜마다 높은 절반 평균 − 낮은 절반 평균)
        d = per.assign(gap=per[f"{m}_write"] - per["uniform"])
        by_day = d.groupby(["day", "high_vol"])["gap"].mean().unstack()
        inter = (by_day[True] - by_day[False])
        mean, lo, hi = boot(inter.to_numpy(), inter.index.to_numpy())
        tests.append({"id": f"G3 {m}", "what": "(write − uniform) high-vol half − low-vol half",
                      "est": mean, "lo": lo, "hi": hi, "p": signflip_p(inter.to_numpy(), inter.index.to_numpy()), "n": len(per)})
    t = pd.DataFrame(tests)
    t["p_holm"] = holm(t["p"].to_numpy())
    t["verdict"] = np.where(t["p_holm"] < 0.05, np.where(t["est"] > 0, "detected (+)", "detected (−)"), "not detected")
    ratio = [{"method": m, "write_move_ratio": per[f"{m}_abs"].sum() / per["abs_real"].sum()} for m in C.MODELS]
    out = C.REPORT / f"test_{C.config_hash()}"
    t.to_csv(out / "ext_confirm.csv", index=False)
    per.to_csv(out / "ext_per_start.csv", index=False)
    pd.DataFrame(valid).groupby("method").mean().reset_index().to_csv(out / "ext_validity.csv", index=False)
    pd.DataFrame(ratio).to_csv(out / "ext_ratio.csv", index=False)
    print(t.round(3).to_string(index=False))
    print(pd.DataFrame(ratio).round(3).to_string(index=False))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("cmd", choices=("run", "score", "starts"))
    parser.add_argument("--workers", type=int, default=10)
    args = parser.parse_args()
    if args.cmd == "run":
        run(args.workers)
    elif args.cmd == "score":
        score()
    else:
        ss = starts()
        print(len(ss), ss[:3])


if __name__ == "__main__":
    main()
