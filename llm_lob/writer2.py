"""시장다움 점검을 더한 에이전트 시나리오 작성자 (발굴 구간 탐색). writer.py 는 아홉 번째 등록 동결 파일이라 고치지 않는다.

writer.py 와 같고, check·reference 에 초 단위 시장다움 세 가지를 실제 값과 나란히 더한다:
1초 급변 빈도 (실제 1초 |중간가 변화| 90% 분위 이상인 초의 비율), 1초 변화 lag-1 상관 (반동), 초마다 잔량과 스프레드의 상관.
평가는 보여준 특징 (writer_eval.FEATS) 과 보여주지 않은 특징 (HELD_FEATS) 의 판별기를 따로 낸다.

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.writer2 run --workers 12
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.writer2 score
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from functools import lru_cache

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import StratifiedKFold, cross_val_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from . import call
from . import config as C
from . import heldout as H
from . import steer as S
from . import writer as X
from . import writer_eval as E
from .grid import units

LOG = C.DATA / "writer" / "raw2.jsonl"
OUT = C.REPORT / "writer2"
HELD_FEATS = ("sp_changes", "sp_lag1", "depth_vol", "vol_burst", "zero_vol", "move_vol")

TASK = X.TASK.replace(
    "- check: give your draft path; returns a 10-second summary of what it does and realism checks against the reference.",
    "- check: give your draft path; returns a 10-second summary of what it does and second-by-second realism checks "
    "(how often the price jumps, whether moves bounce back, how depth relates to the spread) next to the real market's values.")


@lru_cache(maxsize=None)
def real_texture(symbol):
    """창고 실제 1분의 초 단위 시장다움: 급변 기준 (1초 |변화| 90% 분위), 급변 빈도, lag-1, 잔량-스프레드 상관 (중앙값과 사분위)."""
    ms = [p for _, p in E.real_minutes(symbol)]
    d1 = np.concatenate([np.abs(np.diff(p["mid"])) for p in ms])
    jump = float(np.quantile(d1, 0.9))
    stats = np.array([texture(p, jump) for p in ms])
    return jump, np.nanquantile(stats, [0.25, 0.5, 0.75], axis=0)


def texture(p, jump):
    d = np.diff(p["mid"])
    c = lambda a, b: float(np.corrcoef(a, b)[0, 1]) if np.std(a) > 0 and np.std(b) > 0 else np.nan
    return [float(np.mean(np.abs(d) >= jump)), c(d[:-1], d[1:]), c(p["depth"], p["spread"])]


def texture_text(symbol, vals=None):
    jump, q = real_texture(symbol)
    names = ("share of seconds with a price jump", "lag-1 correlation of 1-second mid changes (negative = bounce back)",
             "correlation of depth and spread across seconds")
    lines = []
    for k, name in enumerate(names):
        real = f"real typical {q[1][k]:+.2f} (middle half {q[0][k]:+.2f} to {q[2][k]:+.2f})"
        lines.append(f"- {name}: " + (f"yours {vals[k]:+.2f}, " if vals is not None else "") + real)
    return f"A price jump means an absolute 1-second mid change of at least {jump:.1f} ticks.\n" + "\n".join(lines)


def reference(symbol):
    return X.reference(symbol) + "\nSecond-by-second texture of the real market:\n" + texture_text(symbol)


def check(s, path):
    if not path:
        return "No readable path."
    base = X.check(s, path).split("\n\nReference:\n")[0]
    p, _ = X.to_frame(s, path)
    vals = texture(p, real_texture(s.symbol)[0])
    return base + "\nSecond-by-second texture:\n" + texture_text(s.symbol, vals) + "\n\nReference:\n" + X.reference(s.symbol)


def episode(s, i, request, model, have):
    notes, steps = [], []
    for step in range(1, X.MAX_STEPS + 1):
        last = step == X.MAX_STEPS
        prompt = TASK.format(table=X.P.history(*X.now_rows(s)[::-1]), n=X.SECONDS, request=request, steps=X.MAX_STEPS) + "".join(notes) + \
            ("\n\nThis is the last step. You must submit now." if last else f"\n\nStep {step} of {X.MAX_STEPS}.")
        key = f"writer2|{model}|{s.symbol}|{s.date}|{s.t0}|{i}|{step}"
        r = have.get(key) or call.generate(key, model, prompt, LOG, X.SCHEMA)
        try:
            act = json.loads(r["response"])
        except Exception:
            notes.append(f"\n\nStep {step}: your response could not be read.")
            steps.append("bad")
            continue
        a = act.get("action")
        steps.append(a)
        if a == "submit" or last:
            return act.get("path"), steps
        obs = reference(s.symbol) if a == "reference" else check(s, act.get("path"))
        notes.append(f"\n\nStep {step}: you called {a}.\nResult:\n{obs}")
    return None, steps


def raw():
    out = {}
    if LOG.exists():
        for line in LOG.read_text().splitlines():
            r = json.loads(line)
            if r["response"] is not None:
                out[r["key"]] = r
    return out


def run(workers):
    reqs = X.requests()
    call.SYSTEM = X.SYSTEM
    LOG.parent.mkdir(parents=True, exist_ok=True)
    have = raw()

    def one(job):
        s, i, (sid, text, _) = job
        path, steps = episode(s, i, text, "gpt", have)
        print("writer2", sid, s.symbol, s.t0, steps, "rows", len(path or []), flush=True)
        return {"request": sid, "symbol": s.symbol, "t0": s.t0, "steps": steps, "path": path}

    with ThreadPoolExecutor(workers) as pool:
        res = list(pool.map(one, [(s, i, sc) for i, sc in enumerate(reqs) for sym in X.SYMS for s in X.starts(sym)]))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "episodes_writer2.jsonl").write_text("".join(json.dumps(r) + "\n" for r in res))


def held(p):
    """보여주지 않은 시장다움 특징."""
    sp, dep = p["spread"], p["depth"]
    vol = p["buy"] + p["sell"]
    dsp = np.diff(sp)
    c = lambda a, b: float(np.corrcoef(a, b)[0, 1]) if np.std(a) > 0 and np.std(b) > 0 else 0.0
    return {"sp_changes": float(np.mean(dsp != 0)), "sp_lag1": c(dsp[:-1], dsp[1:]),
            "depth_vol": float(np.std(np.diff(np.log(np.maximum(dep, 1e-9))))),
            "vol_burst": float(np.std(vol) / max(np.mean(vol), 1e-9)), "zero_vol": float(np.mean(vol == 0)),
            "move_vol": c(np.abs(np.diff(p["mid"])), vol)}


def score_job(a):
    kind, s, i, (sid, text, checks), plan, n = a
    u = H.ref(s.symbol)
    rows = []
    for j in range(n):
        rng = np.random.default_rng([C.SEED, 91, i, C.SYMBOLS.index(s.symbol), s.t0, j])
        p = X.to_frame(s, plan)[0] if kind.startswith("writer") else H.frame(s, S.generate(s, plan, rng))
        row = {"kind": kind, "request": sid, "symbol": s.symbol, "t0": s.t0}
        for w in checks:
            row[w] = H.satisfied(p, checks[w], u, False)
        row["panel"] = np.mean([row[w] for w in checks])
        row.update(E.facts(p, u))
        row.update(held(p))
        rows.append(row)
    return rows


def auc(d, real, feats):
    out = {}
    for kind, g in d.groupby("kind"):
        x = pd.concat([real.assign(y=0), g.assign(y=1)], ignore_index=True)
        Xf = np.column_stack([x[list(feats)].fillna(0).to_numpy()] + [(x["symbol"] == sym).to_numpy(float) for sym in X.SYMS])
        clf = make_pipeline(StandardScaler(), LogisticRegression(max_iter=3000, class_weight="balanced"))
        out[kind] = cross_val_score(clf, Xf, x["y"].to_numpy(), cv=StratifiedKFold(5, shuffle=True, random_state=0), scoring="roc_auc").mean()
    return pd.Series(out)


def score():
    reqs = X.requests()
    old = H.raw()
    eps = {}
    for f, kind in ((X.OUT / "episodes_gpt.jsonl", "writer"), (OUT / "episodes_writer2.jsonl", "writer2")):
        for line in f.read_text().splitlines():
            e = json.loads(line)
            eps[(kind, e["request"], e["symbol"], e["t0"])] = e["path"]
    jobs = []
    for i, sc in enumerate(reqs):
        for sym in X.SYMS:
            r = old.get(f"gpt|{sym}|{sc[0]}|steer")
            for s in X.starts(sym):
                for kind in ("writer", "writer2"):
                    if eps.get((kind, sc[0], sym, s.t0)):
                        jobs.append((kind, s, i, sc, eps[(kind, sc[0], sym, s.t0)], 1))
                if r is not None:
                    jobs.append(("steer", s, i, sc, S.parse(r["response"])[0], 4))
    with ProcessPoolExecutor(48) as pool:
        d = pd.DataFrame([r for res in pool.map(score_job, jobs, chunksize=2) for r in res])
    real = pd.DataFrame([{"symbol": sym, **E.facts(p, H.ref(sym)), **held(p)} for sym in X.SYMS for _, p in E.real_minutes(sym)])
    rare = pd.read_csv(X.OUT / "rarity.csv")
    d = d.merge(rare, on=["request", "symbol"])
    d["rare"] = d["real_rate"] <= rare["real_rate"].median()
    OUT.mkdir(parents=True, exist_ok=True)
    d.to_csv(OUT / "writer2_runs.csv", index=False)
    summ = d.groupby("kind").agg(paths=("panel", "size"), panel=("panel", "mean"), **{f: (f, "mean") for f in E.FEATS + HELD_FEATS})
    summ = summ.join(d[d.rare].groupby("kind")["panel"].mean().rename("panel_rare"))
    summ["auc_shown"] = auc(d, real, E.FEATS)
    summ["auc_held"] = auc(d, real, HELD_FEATS)
    summ["auc_all"] = auc(d, real, E.FEATS + HELD_FEATS)
    summ = pd.concat([summ, real[list(E.FEATS + HELD_FEATS)].mean().to_frame("real").T])
    summ.to_csv(OUT / "writer2_summary.csv")
    print(summ.round(3).to_string())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=("run", "score"))
    parser.add_argument("--workers", type=int, default=12)
    a = parser.parse_args()
    run(a.workers) if a.what == "run" else score()


if __name__ == "__main__":
    main()
