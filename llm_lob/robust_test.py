"""열네 번째 사전등록: 모델 일반화·부품 분해·견고성 (테스트 구간). 열세 번째 등록과 같은 요청·시작점 (시드 2036).

- 모델 일반화: writer4 작성자를 Claude (claude-opus-5-5) 와 열린 모델 Qwen 3.8 27B (로컬 ollama) 로 바꿔 돌리고 렌더러로 그린다.
- 부품 분해: 같은 렌더러에 (1) 조종 경로 (MarS 식: LLM 은 1분 목표 숫자만, 과거 조각 이어붙이기) 를 계획으로,
  (2) 같은 종목 창고 실제 1분 무작위 계획 (요청 정보 없음), (3) 후보 1개, (4) 작은 렌더러.
- 견고성: 학습 시드만 바꾼 렌더러 2개, 다른 판별기 (기울기 부스팅, 10초 조각 60값).
GPT 작성자 경로는 열세 번째 등록 것 (ChatReport/15_llm_lob/novel_render/episodes.jsonl) 을 그대로 쓴다.

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.robust_test train_seed 1      (2 도)
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.robust_test llm --model claude --workers 6
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.robust_test llm --model qwen --workers 4
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.robust_test score
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

import numpy as np
import pandas as pd
import torch

from . import call
from . import config as C
from . import control as K
from . import heldout as H
from . import novel_render as NR
from . import novel_test as NT
from . import renderer as R
from . import seqdisc as Q
from . import steer as S
from . import windows as W
from . import writer as X
from . import writer4 as W4
from . import writer_test as WT

LOG = C.DATA / "robust_test" / "raw.jsonl"
OUT = C.REPORT / "robust_test"
QWEN = "qwen3.8:27b"
OLLAMA = "http://127.0.0.1:11436/api/chat"
PANEL = WT.PANEL
SEEDS = (1, 2)
BIG = (R.D, R.LAYERS, R.HEADS)


def train_seed(seed):
    """학습 시드만 바꾼 렌더러 (같은 자료·설정). 가중치는 renderer/seed{N}/."""
    C.SEED = seed
    R.DIR = R.DIR / f"seed{seed}"
    R.train()


def generate(key, model, prompt, log, schema=call.SCHEMA):
    if model == "qwen":
        H.OLLAMA = OLLAMA
        return H.ollama(key, QWEN, call.SYSTEM, prompt, schema, log)
    return CALL(key, model, prompt, log, schema)


CALL = call.generate


def llm(model, workers):
    reqs = WT.requests()
    have = {}
    if LOG.exists():
        for line in LOG.read_text().splitlines():
            r = json.loads(line)
            if r["response"] is not None:
                have[r["key"]] = r
    LOG.parent.mkdir(parents=True, exist_ok=True)
    call.SYSTEM = X.SYSTEM
    call.generate = generate
    W4.LOG = LOG
    for sym in C.SYMBOLS:
        W4.real_uneven(sym)

    def one(job):
        s, i, (sid, text, _) = job
        path, steps = W4.episode(s, i, text, model, have)
        print(model, sid, s.symbol, s.t0, steps, "rows", len(path or []), flush=True)
        return {"model": model, "request": sid, "symbol": s.symbol, "date": s.date, "t0": s.t0, "i": i, "steps": steps, "path": path}

    with ThreadPoolExecutor(workers) as pool:
        res = list(pool.map(one, [(s, i, sc) for i, sc in enumerate(reqs) for sym in C.SYMBOLS for s in NR.starts(sym)]))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"episodes_{model}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in res))


def use_weights(sub=None, small=False):
    """렌더러 가중치 바꾸기: sub = 'seed1' 같은 하위 폴더, small = 작은 모델 (폭 128, 4층, 4헤드, model_small.pt)."""
    if hasattr(R.model, "cache_clear"):
        R.model.cache_clear()
    if small:                                   # forward 가 전역 D 를 읽으므로, 다른 가중치로 바꿀 때까지 작은 크기로 둔다
        R.D, R.LAYERS, R.HEADS = 128, 4, 4
        net = R.Net().cuda()
        net.load_state_dict(torch.load(R.DIR / "model_small.pt", map_location="cuda"))
        net.eval()
        R.model = lambda device="cuda", _n=net: _n
        return
    R.D, R.LAYERS, R.HEADS = BIG
    base = R.DIR
    net = R.Net().cuda()
    net.load_state_dict(torch.load((base / sub if sub else base) / "model.pt", map_location="cuda"))
    net.eval()
    R.model = lambda device="cuda", _n=net: _n


def history_plans(items, seed):
    """같은 종목 창고 실제 1분 (무작위) 을 계획으로 (요청 정보 없음)."""
    rng = np.random.default_rng(seed)
    out = []
    for s, _ in items:
        date = C.LIBRARY[rng.integers(len(C.LIBRARY))]
        lo, hi = C.SLOTS[rng.integers(len(C.SLOTS))]
        t0 = int(rng.integers(W.second(lo) + C.PAST_S, W.second(hi) - 61))
        out.append((s, R.frame_at(R.arrays(s.symbol, date), t0)))
    return out


def row_of(kind, s, sid, checks, p, j):
    u = H.ref(s.symbol)
    row = {"kind": kind, "request": sid, "symbol": s.symbol, "t0": s.t0, "j": j}
    for w in PANEL:
        row[w] = H.satisfied(p, checks[w], u, False)
        row[f"full_{w}"] = float(row[w] == 1)
    row["panel"] = np.mean([row[w] for w in PANEL])
    return row, Q.seq(p, u)


def cpu_job(a):
    kind, s, i, sc, plan, j = a
    if kind == "steer":
        p = H.frame(s, S.generate(s, plan, np.random.default_rng([C.SEED, 99, i, C.SYMBOLS.index(s.symbol), s.t0, j])))
    elif kind == "gpt_channel":
        p = W4.render(s, i, plan)[0]
    else:
        p = X.to_frame(s, plan)[0]
    return row_of(kind, s, sc[0], sc[2], p, j)


def oof_gbm(gen, gen_sym, real, real_sym):
    """다른 판별기: 기울기 부스팅, 10초 조각 (seqdisc.local) 60값 + 종목, 같은 1분 조각은 같은 겹. 1분 점수 = 조각 평균."""
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.model_selection import StratifiedGroupKFold
    items = list(real) + list(gen)
    syms = list(real_sym) + list(gen_sym)
    x = np.stack([w.ravel() for it in items for w in Q.local(it)])
    grp = np.repeat(np.arange(len(items)), 11)
    x = np.column_stack([x] + [np.repeat([float(a == b) for a in syms], 11) for b in C.SYMBOLS])
    y = np.repeat(np.r_[np.zeros(len(real)), np.ones(len(gen))], 11)
    pr = np.zeros(len(y))
    for tr, te in StratifiedGroupKFold(5, shuffle=True, random_state=0).split(x, y, grp):
        clf = HistGradientBoostingClassifier(max_iter=200, random_state=0, class_weight="balanced").fit(x[tr], y[tr])
        pr[te] = clf.predict_proba(x[te])[:, 1]
    per = pr.reshape(-1, 11).mean(1)
    return per[len(real):], per[:len(real)]


def confirm(cell, d, o_cnn, o_gbm):
    """M1·M2·A1: 부재 칸 완전 만족 차이, 요청 평균 부호 뒤집기 양측. R1·R2 (CNN)·R3 (GBM): 국소 AUC 차이, novel_test.auc_diff.
    Holm 6개, α = 0.05."""
    rows = []
    ab = cell[cell["absent"]]
    w = ab.pivot_table(index=["request", "symbol", "writer"], columns="kind", values="full")
    for name, a, b in (("M1", "claude_renderer", "steer"), ("M2", "qwen_renderer", "steer"), ("A1", "gpt_renderer", "steer_renderer")):
        diff = (w[a] - w[b]).rename("d").dropna().reset_index()
        est, lo, hi = K.boot(diff["d"], diff["request"])
        rows.append({"test": name, "est": est, "lo": lo, "hi": hi, "p": K.signflip(diff.groupby("request")["d"].mean())})
    for name, a, b, o in (("R1", "gpt_renderer_seed1", "gpt_channel", o_cnn), ("R2", "gpt_renderer_seed2", "gpt_channel", o_cnn),
                          ("R3", "gpt_renderer", "gpt_channel", o_gbm)):
        est, lo, hi, p = NT.auc_diff(d, o, a, b)
        rows.append({"test": name, "est": est, "lo": lo, "hi": hi, "p": p})
    t = pd.DataFrame(rows)
    order = np.argsort(t["p"].to_numpy())
    holm, run = np.empty(len(t)), 0.0
    for k, idx in enumerate(order):
        run = max(run, min(1.0, (len(t) - k) * t["p"].iloc[idx]))
        holm[idx] = run
    t["holm"] = holm
    t["verdict"] = ["검출 (" + ("+" if e > 0 else "−") + ")" if h < 0.05 else "검출 못 함" for e, h in zip(t["est"], t["holm"])]
    return t


def score():
    reqs = WT.requests()
    old = WT.raw()
    load = lambda f: {(e["request"], e["symbol"], e["t0"]): e["path"] for e in map(json.loads, f.read_text().splitlines())}
    eps = {"gpt": load(NR.OUT / "episodes.jsonl"), "claude": load(OUT / "episodes_claude.jsonl"), "qwen": load(OUT / "episodes_qwen.jsonl")}
    jobs, plans = [], {k: [] for k in ("gpt", "claude", "qwen", "steer")}
    for i, sc in enumerate(reqs):
        for sym in C.SYMBOLS:
            st = old.get(f"steer|gpt|{sym}|{sc[0]}")
            for s in NR.starts(sym):
                for m in ("gpt", "claude", "qwen"):
                    path = eps[m].get((sc[0], sym, s.t0))
                    if path:
                        plans[m].append((s, sc, X.to_frame(s, path)[0]))
                        jobs.append((f"{m}_raw", s, i, sc, path, 0))
                        if m == "gpt":
                            jobs.append(("gpt_channel", s, i, sc, path, 0))
                if st:
                    for j in range(4):
                        jobs.append(("steer", s, i, sc, S.parse(st["response"])[0], j))
                        rng = np.random.default_rng([C.SEED, 99, i, C.SYMBOLS.index(s.symbol), s.t0, j])
                        plans["steer"].append((s, sc, H.frame(s, S.generate(s, S.parse(st["response"])[0], rng))))
    res = []
    render = lambda kind, ps, **kw: [row_of(kind, s, sc[0], sc[2], q, 0) for (s, sc, _), q in zip(ps, R.render_many([(s, p) for s, _, p in ps], C.SEED, **kw))]
    use_weights()
    for m in ("gpt", "claude", "qwen", "steer"):
        res += render(f"{m}_renderer", plans[m])
    res += render("gpt_renderer_n1", plans["gpt"], n=1)
    hist = history_plans([(s, p) for s, _, p in plans["gpt"]], C.SEED)
    res += [row_of("history_renderer", s, sc[0], sc[2], q, 0)
            for (s, sc, _), q in zip(plans["gpt"], R.render_many(hist, C.SEED))]
    for sd in SEEDS:
        use_weights(f"seed{sd}")
        res += render(f"gpt_renderer_seed{sd}", plans["gpt"])
    use_weights(small=True)
    res += render("gpt_renderer_small", plans["gpt"])
    with ProcessPoolExecutor(48) as pool:
        res += list(pool.map(cpu_job, jobs, chunksize=4))
        reals = list(pool.map(NR.real_job, C.SYMBOLS))
    d = pd.DataFrame([r for r, _ in res])
    seqs = [x for _, x in res]
    real = [x for r in reals for x in r]
    real_sym = [sym for sym, r in zip(C.SYMBOLS, reals) for _ in r]
    counts = pd.read_csv(NT.HISTORY)
    long = d.melt(id_vars=["kind", "request", "symbol", "t0", "j"], value_vars=[f"full_{w}" for w in PANEL], var_name="writer", value_name="full")
    long["writer"] = long["writer"].str.replace("full_", "")
    cell = long.groupby(["kind", "request", "symbol", "writer"])["full"].mean().reset_index().merge(counts, on=["request", "symbol", "writer"])
    cell["absent"] = cell["real_full"] == 0
    summ = cell[cell.absent].groupby("kind")["full"].mean().rename("novel_one").to_frame()
    summ["panel"] = d.groupby("kind")["panel"].mean()
    summ["n_paths"] = d.groupby("kind").size()
    o_cnn, o_gbm = {}, {}
    for kind in summ.index:
        idx = np.flatnonzero(d["kind"].to_numpy() == kind)
        g, gs = [seqs[k] for k in idx], d["symbol"].to_numpy()[idx]
        o_cnn[kind] = Q.oof_local(g, gs, real, real_sym, C.SYMBOLS)
        o_gbm[kind] = oof_gbm(g, gs, real, real_sym)
        summ.loc[kind, "auc_local_cnn"] = Q.auc(*o_cnn[kind])
        summ.loc[kind, "auc_local_gbm"] = Q.auc(*o_gbm[kind])
        ab = cell[(cell.kind == kind) & cell.absent]
        est, lo, hi = K.boot(ab["full"], ab["request"])
        summ.loc[kind, "novel_lo"], summ.loc[kind, "novel_hi"] = lo, hi
    OUT.mkdir(parents=True, exist_ok=True)
    d.to_csv(OUT / "robust_runs.csv", index=False)
    cell.to_csv(OUT / "robust_cells.csv", index=False)
    summ.to_csv(OUT / "robust_summary.csv")
    print(summ.round(3).to_string())
    t = confirm(cell, d, o_cnn, o_gbm)
    t.to_csv(OUT / "robust_confirm.csv", index=False)
    print(t.round(4).to_string())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=("llm", "score", "train_seed"))
    parser.add_argument("seed", nargs="?", type=int)
    parser.add_argument("--model", choices=("claude", "qwen"), default="claude")
    parser.add_argument("--workers", type=int, default=6)
    a = parser.parse_args()
    {"llm": lambda: llm(a.model, a.workers), "score": score, "train_seed": lambda: train_seed(a.seed)}[a.what]()
