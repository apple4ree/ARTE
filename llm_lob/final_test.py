"""열다섯 번째 등록: 조건 작성자 + 가린 계획 렌더러 (안내 2) 대 ⑬ 방식 (writer4 → 렌더러) 대 조종 대 실제.

준비: 새 요청·기준표·시작점·과거 부재 지도. 앞 등록 (⑨~⑭) 이 같은 요청 24개와 기준표를 재사용해,
테스트가 사실상 검증 자료가 됐다는 지적에 대한 대응으로, 이 등록은 새 요청·새 기준표·새 시작점을 쓴다 (테스트 날짜는 같다, 데이터가 20일뿐).

- 요청: Gemma 4 31B 가 12개씩 두 번 (시드 7·8), 앞 등록 요청 모두와 겹치지 않게. 기준표 = Gemma (요청과 함께) · Qwen 3.8 27B · Claude.
- 시작점: 6종목 × 테스트 날짜 4개 (시드 [0, 2037, 종목 번호]).
- 과거 부재: 모든 날짜 정규장 5초 간격 1분 창 (novelty.history_counts).

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.final_test requests
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.final_test history
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.final_test llm --workers 16
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.final_test score

조건 (요청 24 × 시작점 24 = 576 경로씩, 모두 1개):
- method: constraint.py (VERSION 2, GPT) → renderer2 (9항목, 후보 64, 안내 GUIDE 2, 시드 0)
- w4_renderer: writer4 (GPT) → renderer (열세 번째 등록 가중치, 후보 16, 시드 0)
- steer: GPT 목표값 (steer.TEXT, 종목·요청마다 1번) → steer.generate, 시작점마다 1개
- real: 테스트 날짜 실제 1분 576개 (판별기 실제 쪽에서 뺀다)
판별기 실제 = 테스트 날짜 실제 1분 6종목, 120초 간격, 시작점과 겹치는 1분 (같은 날 61초 안) 과 real 576개를 뺀 것.
"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

from . import call
from . import config as C
from . import control as K
from . import heldout as H
from . import panel as PN
from . import steer as S
from . import windows as W
from . import writer_test as WT

LOG = C.DATA / "final_test" / "raw.jsonl"
OUT = C.REPORT / "final_test"
REQUESTS = C.HERE / "requests_test7.json"
PANEL = WT.PANEL
OLLAMA = "http://127.0.0.1:11436/api/chat"


def write_requests():
    H.OLLAMA = OLLAMA
    LOG.parent.mkdir(parents=True, exist_ok=True)
    used = [t for _, t, _ in K.requests("test")] + [t for _, t, _ in S.requests("test2")] + [t for _, t, _ in H.requests()] + \
           [t for _, t, _ in PN.requests()] + [t for _, t, _ in WT.requests()]
    reqs = []
    for n in (7, 8):
        prompt = H.WRITE + "\nThese requests were already used. Write new ones that differ from them:\n" + "\n".join(f"- {t}" for t in used) + "\n"
        r = H.ollama(f"requests7|{n}", H.WRITER, K.WRITE_SYSTEM, prompt, H.WRITE_SCHEMA, LOG, seed=n)
        for j, q in enumerate(json.loads(r["response"])["requests"]):
            reqs.append({"id": f"gemma{n}{j + 1:02d}", "text": q["text"], "check": {"gemma": PN.valid(q["check"])}})
            used.append(q["text"])
    prompt = PN.checklist_prompt([q["text"] for q in reqs])
    r = H.ollama("checks7|qwen", H.LOCAL, K.WRITE_SYSTEM, prompt, PN.CHECK_SCHEMA, LOG)
    for q, c in zip(reqs, json.loads(r["response"])["checks"]):
        q["check"]["qwen"] = PN.valid(c["check"])
    call.SYSTEM = K.WRITE_SYSTEM
    r = call.generate("checks7|claude", "claude", prompt, LOG, PN.CHECK_SCHEMA)
    for q, c in zip(reqs, json.loads(r["response"])["checks"]):
        q["check"]["claude"] = PN.valid(c["check"])
    reqs = [q for q in reqs if all(q["check"].get(w) for w in PANEL)]
    REQUESTS.write_text(json.dumps(reqs, indent=1, ensure_ascii=False) + "\n")
    print(len(reqs), "requests")


def requests():
    return [(r["id"], r["text"], {w: [tuple(c) for c in r["check"][w]] for w in PANEL}) for r in json.loads(REQUESTS.read_text())]


def starts(symbol):
    rng = np.random.default_rng([C.SEED, 2037, C.SYMBOLS.index(symbol)])
    out = []
    for _ in range(4):
        date, slot = C.TEST[rng.integers(len(C.TEST))], int(rng.integers(len(C.SLOTS)))
        lo, hi = W.second(C.SLOTS[slot][0]), W.second(C.SLOTS[slot][1]) - 61
        out.append(W.Start(symbol, date, slot, int(rng.integers(lo + C.PAST_S, hi))))
    return out


def history():
    from .novelty import history_counts
    reqs = requests()
    with ProcessPoolExecutor(6) as pool:
        hist = list(pool.map(history_counts, [(sym, reqs) for sym in C.SYMBOLS]))
    counts = pd.DataFrame([{"symbol": sym, "request": sid, "writer": w, "real_full": c, "windows": n}
                           for sym, n, out in hist for (sid, w), c in out.items()])
    OUT.mkdir(parents=True, exist_ok=True)
    counts.to_csv(OUT / "history_counts.csv", index=False)
    print("absent cells", int((counts.real_full == 0).sum()), "of", len(counts),
          "| strict pairs", int(counts.groupby(["request", "symbol"])["real_full"].max().eq(0).sum()))


def raw():
    out = {}
    if LOG.exists():
        for line in LOG.read_text().splitlines():
            r = json.loads(line)
            if r["response"] is not None:
                out[r["key"]] = r
    return out


def llm(workers):
    """GPT: 조종 목표값 (종목·요청마다) → 조건 작성자 (요청·시작점마다) → writer4 에피소드 (요청·시작점마다). call.SYSTEM 이 모듈 전역이라 차례로."""
    from concurrent.futures import ThreadPoolExecutor
    from . import constraint as K2
    from . import writer as X
    from . import writer4 as W4
    reqs = requests()
    starts_ = [s for sym in C.SYMBOLS for s in starts(sym)]
    have = raw()
    LOG.parent.mkdir(parents=True, exist_ok=True)
    call.SYSTEM = K.SYSTEM

    def steer_plan(job):
        sym, (sid, text, _) = job
        key = f"steer|gpt|{sym}|{sid}"
        if key not in have:
            call.generate(key, "gpt", S.TEXT.format(symbol=sym, text=text, **K.ref(sym)), LOG, S.SCHEMA)

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(steer_plan, [(sym, sc) for sc in reqs for sym in C.SYMBOLS]))
    K2.VERSION = 2
    K2.run("gpt", workers, reqs, starts_, log=LOG, tag="final")
    call.SYSTEM = X.SYSTEM
    W4.LOG = LOG
    have = raw()
    for sym in C.SYMBOLS:
        W4.real_uneven(sym)

    def one(job):
        s, i, (sid, text, _) = job
        path, steps = W4.episode(s, i, text, "gpt", have)
        print("writer4", sid, s.symbol, s.t0, steps, "rows", len(path or []), flush=True)
        return {"request": sid, "symbol": s.symbol, "date": s.date, "t0": s.t0, "i": i, "steps": steps, "path": path}

    with ThreadPoolExecutor(workers) as pool:
        res = list(pool.map(one, [(s, i, sc) for i, sc in enumerate(reqs) for s in starts_]))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "episodes_writer4.jsonl").write_text("".join(json.dumps(r) + "\n" for r in res))


def real_pool(symbol):
    """테스트 날짜 실제 1분 (120초 간격): (날짜, t, 원 시계열, 내용)."""
    from . import seqdisc as Q
    from .grid import load
    u = H.ref(symbol)
    out = []
    for date in C.TEST:
        g = load(symbol, date)
        for slot, (lo, hi) in enumerate(C.SLOTS):
            for t in range(W.second(lo) + C.PAST_S, W.second(hi) - 61, 120):
                p = H.frame(W.Start(symbol, date, slot, t), {k: g[k][t + 1:t + 61] for k in W.KEYS})
                out.append((date, t, Q.seq(p, u), Q.content(p, u)))
    return out


def score():
    from . import constraint as K2
    from . import control as KC
    from . import novel_test as NT
    from . import redteam_checks as RC
    from . import renderer as R
    from . import renderer2 as R2
    from . import seqdisc as Q
    from . import writer as X
    reqs = requests()
    starts_ = [s for sym in C.SYMBOLS for s in starts(sym)]
    pairs = [(i, sc, s) for i, sc in enumerate(reqs) for s in starts_]
    have = raw()
    K2.VERSION = 2
    cons = {(e["request"], e["symbol"], e["t0"]): e["response"] for e in map(json.loads, (K2.OUT / "constraints_final_gpt_v2.jsonl").read_text().splitlines())}
    w4 = {(e["request"], e["symbol"], e["t0"]): e["path"] for e in map(json.loads, (OUT / "episodes_writer4.jsonl").read_text().splitlines())}
    counts = pd.read_csv(OUT / "history_counts.csv").set_index(["request", "symbol", "writer"])["real_full"]

    def row(kind, s, sc, p):
        u = H.ref(s.symbol)
        r = {"kind": kind, "request": sc[0], "symbol": s.symbol, "t0": s.t0}
        sat = {w: H.satisfied(p, sc[2][w], u, False) for w in PANEL}
        r["panel"] = np.mean(list(sat.values()))
        ab = [w for w in PANEL if counts[(sc[0], s.symbol, w)] == 0]
        for w in PANEL:
            r[f"absent_{w}"] = float(w in ab)
            r[f"full_{w}"] = float(sat[w] == 1)
        r["n_absent"], r["met_absent"] = len(ab), sum(sat[w] == 1 for w in ab)
        return r, Q.seq(p, u), Q.content(p, u)

    rows = []
    R2.GUIDE = 2.0
    for (i, sc, s), q in zip(pairs, R2.render_many([(s,) + K2.parse(cons[(sc[0], s.symbol, s.t0)]) for i, sc, s in pairs], C.SEED)):
        rows.append(row("method", s, sc, q))
    ok = [(i, sc, s) for i, sc, s in pairs if w4.get((sc[0], s.symbol, s.t0))]
    for (i, sc, s), q in zip(ok, R.render_many([(s, X.to_frame(s, w4[(sc[0], s.symbol, s.t0)])[0]) for i, sc, s in ok], C.SEED)):
        rows.append(row("w4_renderer", s, sc, q))
    for i, sc, s in pairs:
        r = have.get(f"steer|gpt|{s.symbol}|{sc[0]}")
        if r is not None:
            p = H.frame(s, S.generate(s, S.parse(r["response"])[0], np.random.default_rng([C.SEED, 99, i, C.SYMBOLS.index(s.symbol), s.t0, 0])))
            rows.append(row("steer", s, sc, p))
    with ProcessPoolExecutor(6) as pool:
        pools = dict(zip(C.SYMBOLS, pool.map(real_pool, C.SYMBOLS)))
    taken = {(s.symbol, s.date): [] for s in starts_}
    for s in starts_:
        taken[(s.symbol, s.date)].append(s.t0)
    cand = [(sym, d, t, sq, ct) for sym in C.SYMBOLS for d, t, sq, ct in pools[sym]
            if not any(abs(t - t0) < 61 for t0 in taken.get((sym, d), []))]
    pick = set(np.random.default_rng(C.SEED).choice(len(cand), len(pairs), replace=False).tolist())
    held = [c for k, c in enumerate(cand) if k in pick]
    rest = [c for k, c in enumerate(cand) if k not in pick]
    d = pd.DataFrame([r for r, _, _ in rows] + [{"kind": "real", "symbol": c[0]} for c in held])
    seqs = [x for _, x, _ in rows] + [c[3] for c in held]
    conts = [c for _, _, c in rows] + [c[4] for c in held]
    real, real_c, real_sym = [c[3] for c in rest], [c[4] for c in rest], [c[0] for c in rest]
    o = {"local": {}, "minute": {}, "content": {}}
    summ = []
    for kind in ("real", "steer", "w4_renderer", "method"):
        idx = np.flatnonzero(d["kind"].to_numpy() == kind)
        sq, ct, sy = [seqs[k] for k in idx], [conts[k] for k in idx], d["symbol"].to_numpy()[idx]
        o["local"][kind] = Q.oof_local(sq, sy, real, real_sym, C.SYMBOLS)
        o["minute"][kind] = Q.oof(sq, sy, real, real_sym, C.SYMBOLS)
        o["content"][kind] = content_oof(ct, sy, real_c, real_sym)
        r = {"kind": kind, "n": len(idx), **{f"auc_{m}": Q.auc(*o[m][kind]) for m in o}}
        if kind != "real":
            g = d.iloc[idx]
            r["panel"] = g["panel"].mean()
            r["novel_one"] = np.mean([g.loc[g[f"absent_{w}"] == 1, f"full_{w}"].mean() for w in PANEL])
            r["novel_two"] = (g.loc[g["n_absent"] >= 2, "met_absent"] >= 2).mean()
            r["novel_three"] = (g.loc[g["n_absent"] == 3, "met_absent"] == 3).mean()
        summ.append(r)
        print(r, flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    d.to_csv(OUT / "final_runs.csv", index=False)
    pd.DataFrame(summ).to_csv(OUT / "final_summary.csv", index=False)
    t = confirm(d, o)
    t.to_csv(OUT / "final_confirm.csv", index=False)
    print(t.round(4).to_string())


def content_oof(gen, gen_sym, real, real_sym):
    """내용 판별기 (redteam_checks.content_auc 와 같은 설정) 의 교차검증 밖 점수: (생성, 실제)."""
    from sklearn.linear_model import LogisticRegression
    from sklearn.model_selection import StratifiedKFold, cross_val_predict
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    x = np.column_stack([np.nan_to_num(np.stack(list(real) + list(gen)))] +
                        [np.array([float(a == b) for a in list(real_sym) + list(gen_sym)]) for b in C.SYMBOLS])
    y = np.r_[np.zeros(len(real)), np.ones(len(gen))]
    clf = make_pipeline(StandardScaler(), LogisticRegression(max_iter=3000, class_weight="balanced"))
    pr = cross_val_predict(clf, x, y, cv=StratifiedKFold(5, shuffle=True, random_state=0), method="predict_proba")[:, 1]
    return pr[len(real):], pr[:len(real)]


def confirm(d, o):
    """F1 부재 칸 완전 만족 method − steer (칸 차이를 요청 평균으로, 부호 뒤집기 양측).
    F2·F3·F4 국소·1분·내용 AUC method − w4_renderer, F5·F6·F7 같은 셋 method − steer (novel_test.auc_diff, 요청 묶음 재표집, 양측).
    Holm 7개. F8 (Holm 밖, 비열등): 부재 칸 완전 만족 method − w4_renderer, 요청 묶음 95% 하한 > −0.05."""
    from . import control as KC
    from . import novel_test as NT
    long = d[d.kind != "real"].melt(id_vars=["kind", "request", "symbol", "t0"], value_vars=[f"full_{w}" for w in PANEL], var_name="writer", value_name="full")
    long["writer"] = long["writer"].str.replace("full_", "")
    ab = d[d.kind != "real"].melt(id_vars=["kind", "request", "symbol", "t0"], value_vars=[f"absent_{w}" for w in PANEL], var_name="writer", value_name="absent")
    long["absent"] = ab["absent"].to_numpy()
    cell = long[long["absent"] == 1].groupby(["kind", "request", "symbol", "writer"])["full"].mean().reset_index()
    w = cell.pivot_table(index=["request", "symbol", "writer"], columns="kind", values="full")
    rows = []
    diff = (w["method"] - w["steer"]).rename("d").dropna().reset_index()
    est, lo, hi = KC.boot(diff["d"], diff["request"])
    rows.append({"test": "F1", "est": est, "lo": lo, "hi": hi, "p": KC.signflip(diff.groupby("request")["d"].mean())})
    for k, (m, base) in enumerate([(m, b) for b in ("w4_renderer", "steer") for m in ("local", "minute", "content")]):
        dd = d[d.kind != "real"].reset_index(drop=True)
        est, lo, hi, p = NT.auc_diff(dd, o[m], "method", base)
        rows.append({"test": f"F{k + 2}", "est": est, "lo": lo, "hi": hi, "p": p})
    t = pd.DataFrame(rows)
    order = np.argsort(t["p"].to_numpy())
    holm, run = np.empty(len(t)), 0.0
    for k, idx in enumerate(order):
        run = max(run, min(1.0, (len(t) - k) * t["p"].iloc[idx]))
        holm[idx] = run
    t["holm"] = holm
    t["verdict"] = ["검출 (" + ("+" if e > 0 else "−") + ")" if h < 0.05 else "검출 못 함" for e, h in zip(t["est"], t["holm"])]
    diff = (w["method"] - w["w4_renderer"]).rename("d").dropna().reset_index()
    est, lo, hi = KC.boot(diff["d"], diff["request"])
    f8 = pd.DataFrame([{"test": "F8", "est": est, "lo": lo, "hi": hi, "p": np.nan, "holm": np.nan,
                        "verdict": "비열등" if lo > -0.05 else "비열등 못 보임"}])
    return pd.concat([t, f8], ignore_index=True)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=("requests", "history", "llm", "score"))
    parser.add_argument("--workers", type=int, default=16)
    a = parser.parse_args()
    {"requests": write_requests, "history": history, "llm": lambda: llm(a.workers), "score": score}[a.what]()
