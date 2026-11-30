"""실험 실행. API 를 부르고 원본 응답을 남긴다. 채점은 score.py.

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.run --exp a --split dev --workers 8 [--limit 20]

A: 시작점 × 조건(A0·A1·A2·A3) × 모델 × 5회.
S(결과 고르기)·C(상황 고르기): 시작점 × 모델 × 1회. 응답은 후보 확률뿐이고 표본 5개는 score.py 가 시드로 뽑는다. 프롬프트는 (시작점, 조건)마다 하나이고 모델·반복이 같이 쓴다.
B: 실제 과거로 시작해 10초 생성 → 보정·대체 → 생성분을 과거 뒤에 붙이고 최근 30초만 남김 → 6번.
   첫 호출 뒤로는 실제 데이터를 넣지 않는다. 경로마다 결과 행과 초별 상태를 b_paths.jsonl 에 남긴다.
실행 폴더는 `data/runs/{exp}_{split}_{config 해시}` 라 설정이 바뀌면 새 폴더가 된다.
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import config as C
from . import prompt as P
from . import windows as W
from .baselines import candidate_contexts, candidates, shown_order
from .call import generate
from .grid import units
from .repair import repair


def run_dir(exp, split, tag=None):
    d = C.DATA / "runs" / f"{exp}_{split}_{tag or C.config_hash()}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def records(log):
    if not log.exists():
        return {}
    return {tuple(r["key"]): r for r in map(json.loads, log.read_text().splitlines()) if r.get("response") is not None}


def a_prompts(split):
    """(시작점 id, 조건) → 프롬프트. 교체 과거 출처도 같이 돌려준다."""
    unit, out, sources = units(), {}, {}
    for s in W.starts(split):
        ref = int(W.current(s)["bid_px"][0, 0])
        now = P.encode(W.current(s), ref, unit[s.symbol])
        swapped, source, dist = W.swap_past(s)
        sources[s.id] = {"t0": s.t0, "swap_date": source[0], "swap_t": source[1], "swap_dist": dist}
        for cond, past in (("A0", None), ("A1", W.past(s)), ("A2", swapped)):
            out[s.id, cond] = P.build(None if past is None else P.encode(past, ref, unit[s.symbol]), now)
        examples = [P.encode(c, ref, unit[s.symbol]) for c in candidates(s)[:C.N_EXAMPLES]]
        out[s.id, "A3"] = P.build(P.encode(W.past(s), ref, unit[s.symbol]), now, examples)
    return out, sources


def exp_a(split, workers, limit, conds=C.CONDITIONS):
    d = run_dir("a", split)
    log = d / "raw.jsonl"
    prompts, sources = a_prompts(split)
    (d / "starts.json").write_text(json.dumps(sources, indent=1))
    have = records(log)
    jobs = [(("a", split, m, cond, sid, k), m, text) for (sid, cond), text in prompts.items() if cond in conds
            for m in C.MODELS for k in range(C.SAMPLES_A)]
    # 호출 순서를 시작점·조건에 걸쳐 섞는다 (시간대별 API 변화가 한 조건에 몰리지 않게)
    jobs = [jobs[i] for i in np.random.default_rng(C.SEED).permutation(len(jobs))]
    (d / "plan.json").write_text(json.dumps({"calls": len(jobs[:limit]) if limit else len(jobs)}))     # 대시보드가 읽는 목표 호출 수
    jobs = [j for j in jobs if j[0] not in have][:limit]
    print(f"{len(jobs)} calls → {log}", flush=True)
    with ThreadPoolExecutor(workers) as pool:
        for i, r in enumerate(pool.map(lambda j: generate(list(j[0]), j[1], j[2], log), jobs)):
            print(i, r["key"], round(r["seconds"], 1), "ERR" if r["response"] is None else "", flush=True)


def s_prompt(s, exp="s"):
    """고르기 프롬프트: A1 표 + 후보 K 개 (섞은 순서). exp s = 결과 고르기, c = 상황 고르기."""
    unit = units()[s.symbol]
    ref = int(W.current(s)["bid_px"][0, 0])
    cands = candidates(s) if exp == "s" else candidate_contexts(s)
    shown = [P.encode(cands[i], ref, unit) for i in shown_order(s)]
    build = P.build_select if exp == "s" else P.build_context
    return build(P.encode(W.past(s), ref, unit), P.encode(W.current(s), ref, unit), shown)


def exp_s(split, workers, limit, exp="s"):
    d = run_dir(exp, split)
    log = d / "raw.jsonl"
    have = records(log)
    jobs = [((exp, split, m, s.id, 0), m, s) for s in W.starts(split) for m in C.MODELS]
    jobs = [jobs[i] for i in np.random.default_rng(C.SEED).permutation(len(jobs))]
    (d / "plan.json").write_text(json.dumps({"calls": len(jobs[:limit]) if limit else len(jobs)}))
    jobs = [j for j in jobs if j[0] not in have][:limit]
    print(f"{len(jobs)} calls → {log}", flush=True)
    with ThreadPoolExecutor(workers) as pool:
        for i, r in enumerate(pool.map(lambda j: generate(list(j[0]), j[1], s_prompt(j[2], exp), log, P.SELECT_SCHEMA), jobs)):
            print(i, r["key"], round(r["seconds"], 1), "ERR" if r["response"] is None else "", flush=True)


def b_path(s, model, path, split, log, have):
    unit = units()[s.symbol]
    hist = {k: np.concatenate([W.past(s)[k], W.current(s)[k]]) for k in W.KEYS}     # 원래 단위
    statuses, generated = [], {k: [] for k in W.KEYS}
    for rnd in range(C.B_ROUNDS):
        ref = int(hist["bid_px"][-1, 0])
        model_rows = P.encode(hist, ref, unit)
        past = {k: v[:-1] for k, v in model_rows.items()}
        now = {k: v[-1:] for k, v in model_rows.items()}
        key = ("b", split, model, s.id, path, rnd)
        r = have.get(key) or generate(list(key), model, P.build(past, now), log)
        seconds, _ = P.parse(r["response"] or "")
        rows, status = repair(seconds, now)
        statuses += status
        new = P.decode(rows, ref, unit)
        hist = {k: np.concatenate([hist[k], new[k]])[-(C.PAST_S + 1):] for k in W.KEYS}
        for k in W.KEYS:
            generated[k].append(new[k])
    return {"start": s.id, "model": model, "path": path, "status": statuses,
            "rows": {k: np.concatenate(v).tolist() for k, v in generated.items()}}


def exp_b(split, workers, limit):
    d = run_dir("b", split)
    log, out = d / "raw.jsonl", d / "b_paths.jsonl"
    have = records(log)
    chosen = W.b_starts() if split == "test" else W.starts(split)[::3]
    jobs = [(s, m, p) for s in chosen for m in C.MODELS for p in range(C.B_PATHS)][:limit]
    (d / "plan.json").write_text(json.dumps({"calls": len(jobs) * C.B_ROUNDS}))
    print(f"{len(jobs)} paths × {C.B_ROUNDS} rounds → {log}", flush=True)
    with ThreadPoolExecutor(workers) as pool:
        results = list(pool.map(lambda j: b_path(*j, split, log, have), jobs))
    out.write_text("".join(json.dumps(r) + "\n" for r in results))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exp", choices=("a", "b", "s", "c"), required=True)
    parser.add_argument("--split", choices=("dev", "test"), required=True)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--conds", nargs="+", default=C.CONDITIONS, help="실험 A 의 조건 일부만 (개발 확인용)")
    args = parser.parse_args()
    if args.exp == "a":
        exp_a(args.split, args.workers, args.limit, args.conds)
    elif args.exp in ("s", "c"):
        exp_s(args.split, args.workers, args.limit, args.exp)
    else:
        exp_b(args.split, args.workers, args.limit)


if __name__ == "__main__":
    main()
