"""아홉 번째 사전등록: 에이전트 시나리오 작성자 (writer.py) 대 이어붙이기 조종·렌더러, 테스트 구간 (GPT).

요청 = Gemma 4 31B 새 24개 (앞 등록 요청 96개와 겹치지 않게). 기준표 패널 = Gemma · Qwen 3.8 27B · Claude (GPT 는 제어기라 뺀다).
시작점 = 6종목 × 테스트 날짜 2개씩 (시드 [0, 2034, 종목 번호]). 조건 (모두 GPT):
- writer  에이전트 작성자 (writer.episode, 시작점마다 경로 1개)
- steer   이어붙이기 목표값 조종 (steer.TEXT 응답, 종목별 일정, 경로 4개)
- render  같은 목표 + 단순 확률 렌더러 (writer_eval.render, 경로 4개)
- qr_llm  큐 반응형 + GPT 매개변수 (writer_eval, 경로 4개, 보조)
희귀도 = 창고 실제 1분의 패널 만족률, (요청, 종목) 칸을 중앙값으로 나눔. 판별기 = writer_eval.FEATS 로그회귀, 창고 실제 1분 대
방법, 5겹 교차검증 밖 점수(out-of-fold)로 AUC.

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.writer_test requests
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.writer_test llm --workers 12
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.writer_test score
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import cross_val_predict
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from . import call
from . import config as C
from . import control as K
from . import heldout as H
from . import steer as S
from . import windows as W
from . import writer as X
from . import writer_eval as E

LOG = C.DATA / "writer" / "test_raw.jsonl"
OUT = C.REPORT / "writer_test"
REQUESTS = C.HERE / "requests_test6.json"
PANEL = ("gemma", "qwen", "claude")
OLLAMA = "http://127.0.0.1:11436/api/chat"


def write_requests():
    """Gemma 요청+기준표 12개씩 두 번 (seed 5·6), 그다음 Qwen (ollama) 과 Claude (CLI 1번) 가 같은 24개에 기준표."""
    from . import panel as PN
    H.OLLAMA = OLLAMA
    LOG.parent.mkdir(parents=True, exist_ok=True)
    used = [t for _, t, _ in K.requests("test")] + [t for _, t, _ in S.requests("test2")] + [t for _, t, _ in H.requests()] + \
           [t for _, t, _ in PN.requests()]
    reqs = []
    for n in (5, 6):
        prompt = H.WRITE + "\nThese requests were already used. Write new ones that differ from them:\n" + "\n".join(f"- {t}" for t in used) + "\n"
        r = H.ollama(f"requests6|{n}", H.WRITER, K.WRITE_SYSTEM, prompt, H.WRITE_SCHEMA, LOG, seed=n)
        for j, q in enumerate(json.loads(r["response"])["requests"]):
            reqs.append({"id": f"gemma{n}{j + 1:02d}", "text": q["text"], "check": {"gemma": PN.valid(q["check"])}})
            used.append(q["text"])
    prompt = PN.checklist_prompt([q["text"] for q in reqs])
    r = H.ollama("checks6|qwen", H.LOCAL, K.WRITE_SYSTEM, prompt, PN.CHECK_SCHEMA, LOG)
    for q, c in zip(reqs, json.loads(r["response"])["checks"]):
        q["check"]["qwen"] = PN.valid(c["check"])
    call.SYSTEM = K.WRITE_SYSTEM
    r = call.generate("checks6|claude", "claude", prompt, LOG, PN.CHECK_SCHEMA)
    for q, c in zip(reqs, json.loads(r["response"])["checks"]):
        q["check"]["claude"] = PN.valid(c["check"])
    reqs = [q for q in reqs if all(q["check"].get(w) for w in PANEL)]
    REQUESTS.write_text(json.dumps(reqs, indent=1, ensure_ascii=False) + "\n")
    print(len(reqs), "requests")


def requests():
    return [(r["id"], r["text"], {w: [tuple(c) for c in r["check"][w]] for w in PANEL}) for r in json.loads(REQUESTS.read_text())]


def starts(symbol):
    rng = np.random.default_rng([C.SEED, 2034, C.SYMBOLS.index(symbol)])
    out = []
    for _ in range(2):
        date, slot = C.TEST[rng.integers(len(C.TEST))], int(rng.integers(len(C.SLOTS)))
        lo, hi = W.second(C.SLOTS[slot][0]), W.second(C.SLOTS[slot][1]) - 61
        out.append(W.Start(symbol, date, slot, int(rng.integers(lo + C.PAST_S, hi))))
    return out


def raw():
    out = {}
    if LOG.exists():
        for line in LOG.read_text().splitlines():
            r = json.loads(line)
            if r["response"] is not None:
                out[r["key"]] = r
    return out


def llm(workers):
    """GPT: 종목별 목표값 (steer.TEXT) · 큐 반응형 매개변수, 그다음 시작점마다 에이전트 작성자."""
    reqs = requests()
    have = raw()
    call.SYSTEM = K.SYSTEM

    def plan(job):
        sym, (sid, text, _), kind = job
        key = f"{kind}|gpt|{sym}|{sid}"
        if key not in have:
            prompt, schema = ((S.TEXT.format(symbol=sym, text=text, **K.ref(sym)), S.SCHEMA) if kind == "steer"
                              else (E.QR_TEXT.format(symbol=sym, text=text), E.QR_SCHEMA))
            call.generate(key, "gpt", prompt, LOG, schema)
        print(key, flush=True)

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(plan, [(sym, sc, k) for sc in reqs for sym in C.SYMBOLS for k in ("steer", "qrllm")]))
    call.SYSTEM = X.SYSTEM
    X.LOG = LOG                                   # 작성자 응답도 이 등록의 기록에

    def one(job):
        s, i, (sid, text, _) = job
        path, steps = X.episode(s, i, text, "gpt", have)
        print("writer", sid, s.symbol, s.t0, steps, "rows", len(path or []), flush=True)
        return {"request": sid, "symbol": s.symbol, "t0": s.t0, "steps": steps, "path": path}

    with ThreadPoolExecutor(workers) as pool:
        res = list(pool.map(one, [(s, i, sc) for i, sc in enumerate(reqs) for sym in C.SYMBOLS for s in starts(sym)]))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "episodes_writer.jsonl").write_text("".join(json.dumps(r) + "\n" for r in res))


def score_job(a):
    kind, s, i, (sid, text, checks), plan, n = a
    u = H.ref(s.symbol)
    rows = []
    for j in range(n):
        rng = np.random.default_rng([C.SEED, 92, i, C.SYMBOLS.index(s.symbol), s.t0, j])
        if kind == "writer":
            p = X.to_frame(s, plan)[0]
        elif kind == "steer":
            p = H.frame(s, S.generate(s, plan, rng))
        elif kind == "render":
            p = H.frame(s, E.render(s, plan, rng))
        else:
            p = H.frame(s, E.qr_llm_path(s, plan, rng))
        row = {"kind": kind, "request": sid, "symbol": s.symbol, "t0": s.t0}
        for w in PANEL:
            row[w] = H.satisfied(p, checks[w], u, False)
        row["panel"] = np.mean([row[w] for w in PANEL])
        row.update(E.facts(p, u))
        rows.append(row)
    return rows


def rarity_job(a):
    sid, checks, sym = a
    u = H.ref(sym)
    return sid, sym, np.mean([np.mean([H.satisfied(p, checks[w], u, False) for w in PANEL]) for _, p in E.real_minutes(sym)])


def oof_scores(d, real):
    """방법마다 판별기 (실제 1분 대 그 방법) 의 교차검증 밖 점수. 돌려주는 값: 방법 경로별 점수와 실제 점수."""
    out = {}
    for kind, g in d.groupby("kind"):
        x = pd.concat([real.assign(y=0), g.assign(y=1)], ignore_index=True)
        Xf = np.column_stack([x[list(E.FEATS)].fillna(0).to_numpy()] + [(x["symbol"] == sym).to_numpy(float) for sym in C.SYMBOLS])
        clf = make_pipeline(StandardScaler(), LogisticRegression(max_iter=3000, class_weight="balanced"))
        pr = cross_val_predict(clf, Xf, x["y"].to_numpy(), cv=5, method="predict_proba")[:, 1]
        out[kind] = (pr[len(real):], pr[:len(real)])
    return out


def confirm(d, real, oof):
    """W1 작성자 − 조종 (희귀 칸), W2 작성자 − 조종 (전체), W4 작성자 − 렌더러 (전체): 요청 평균 부호 뒤집기 양측.
    W3 판별기 AUC 작성자 − 조종: 요청 묶음 재표집 (OOF 점수 고정) 2,000번, 한쪽 p = 재표집 차이 ≥ 0 비율 × 2 (양측).
    Holm 4개."""
    cell = d.groupby(["kind", "request", "symbol"]).agg(panel=("panel", "mean"), rare=("rare", "first")).reset_index()
    w = cell.pivot_table(index=["request", "symbol"], columns="kind", values="panel")
    rare = cell.drop_duplicates(["request", "symbol"]).set_index(["request", "symbol"])["rare"]
    rows = []
    for name, base, mask in (("W1", "steer", rare), ("W2", "steer", None), ("W4", "render", None)):
        diff = (w["writer"] - w[base]).rename("d").reset_index()
        if mask is not None:
            diff = diff[mask.loc[list(zip(diff.request, diff.symbol))].to_numpy()]
        est, lo, hi = K.boot(diff["d"], diff["request"])
        rows.append({"test": name, "est": est, "lo": lo, "hi": hi, "p": K.signflip(diff.groupby("request")["d"].mean())})
    sw, sr = oof[("writer")]
    ss, sr2 = oof["steer"]
    gw, gs = d[d.kind == "writer"].reset_index(drop=True), d[d.kind == "steer"].reset_index(drop=True)
    auc = lambda sg, sre: roc_auc_score(np.r_[np.zeros(len(sre)), np.ones(len(sg))], np.r_[sre, sg])
    obs = auc(sw, sr) - auc(ss, sr2)
    reqs = d["request"].unique()
    rng = np.random.default_rng(C.SEED)
    bs = []
    for _ in range(2000):
        pick = rng.choice(reqs, len(reqs))
        iw = np.concatenate([np.flatnonzero(gw["request"].to_numpy() == r) for r in pick])
        is_ = np.concatenate([np.flatnonzero(gs["request"].to_numpy() == r) for r in pick])
        bs.append(auc(sw[iw], sr) - auc(ss[is_], sr2))
    bs = np.array(bs)
    rows.append({"test": "W3", "est": obs, "lo": np.quantile(bs, 0.025), "hi": np.quantile(bs, 0.975),
                 "p": min(1.0, 2 * min(np.mean(bs >= 0), np.mean(bs <= 0)))})
    t = pd.DataFrame(rows)
    t["p_holm"] = K.holm(t["p"].to_numpy())
    t["verdict"] = np.where(t["p_holm"] < 0.05, np.where(t["est"] > 0, "검출 (+)", "검출 (-)"), "검출 못 함")
    return t


def score():
    reqs = requests()
    have = raw()
    eps = {}
    for line in (OUT / "episodes_writer.jsonl").read_text().splitlines():
        e = json.loads(line)
        eps[(e["request"], e["symbol"], e["t0"])] = e["path"]
    jobs = []
    for i, sc in enumerate(reqs):
        for sym in C.SYMBOLS:
            st = have.get(f"steer|gpt|{sym}|{sc[0]}")
            qp = have.get(f"qrllm|gpt|{sym}|{sc[0]}")
            tg = S.parse(st["response"])[0] if st else None
            qs = None
            if qp:
                seg = json.loads(qp["response"])["segments"][:6]
                qs = seg + [seg[-1]] * (6 - len(seg))
            for s in starts(sym):
                if eps.get((sc[0], sym, s.t0)):
                    jobs.append(("writer", s, i, sc, eps[(sc[0], sym, s.t0)], 1))
                if tg:
                    jobs += [("steer", s, i, sc, tg, 4), ("render", s, i, sc, tg, 4)]
                if qs:
                    jobs.append(("qr_llm", s, i, sc, qs, 4))
    with ProcessPoolExecutor(48) as pool:
        d = pd.DataFrame([r for res in pool.map(score_job, jobs, chunksize=2) for r in res])
        rare = pd.DataFrame(list(pool.map(rarity_job, [(sid, checks, sym) for sid, _, checks in reqs for sym in C.SYMBOLS])),
                            columns=["request", "symbol", "real_rate"])
    real = pd.DataFrame([{"kind": "real", "symbol": sym, **E.facts(p, H.ref(sym))} for sym in C.SYMBOLS for _, p in E.real_minutes(sym)])
    d = d.merge(rare, on=["request", "symbol"])
    d["rare"] = d["real_rate"] <= rare["real_rate"].median()
    OUT.mkdir(parents=True, exist_ok=True)
    d.to_csv(OUT / "writer_test_runs.csv", index=False)
    rare.to_csv(OUT / "rarity.csv", index=False)
    oof = oof_scores(d, real)
    aucs = {k: roc_auc_score(np.r_[np.zeros(len(r)), np.ones(len(g))], np.r_[r, g]) for k, (g, r) in oof.items()}
    summ = d.groupby("kind").agg(paths=("panel", "size"), panel=("panel", "mean"), **{w: (w, "mean") for w in PANEL},
                                 **{f: (f, "mean") for f in E.FEATS})
    summ = summ.join(d[d.rare].groupby("kind")["panel"].mean().rename("panel_rare")).join(d[~d.rare].groupby("kind")["panel"].mean().rename("panel_common"))
    summ["auc"] = pd.Series(aucs)
    summ = pd.concat([summ, real[list(E.FEATS)].mean().to_frame("real").T])
    summ.to_csv(OUT / "writer_test_summary.csv")
    print(summ.round(3).to_string())
    t = confirm(d, real, oof)
    t.to_csv(OUT / "writer_test_confirm.csv", index=False)
    print(t.round(4).to_string())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=("requests", "llm", "score"))
    parser.add_argument("--workers", type=int, default=12)
    a = parser.parse_args()
    {"requests": write_requests, "llm": lambda: llm(a.workers), "score": score}[a.what]()


if __name__ == "__main__":
    main()
