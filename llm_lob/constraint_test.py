"""열일곱 번째 사전등록: 조건 작성자 비교 (규칙 대 LLM). 렌더러는 열다섯 번째 등록 그대로 (renderer2, 안내 2, 후보 64).

열다섯 번째 등록의 처방 (LLM 은 조건만, 렌더러가 나머지) 에서 LLM 이 정말 필요한지, 어떤 LLM 이 조건을 잘 쓰는지 본다.
요청·기준표·시작점은 모두 새것 (요청 = Gemma 시드 9·10, 앞 등록 요청 모두 제외, 기준표 Gemma·Qwen 3.8 27B·Claude; 시작점 시드 2038).
조건 작성자:
- rule: rule_constraint.py (새 요청을 만들기 전에 커밋한 키워드 규칙)
- gpt: constraint.py VERSION 2, gpt-5.6-luna
- claude: 같은 지시, claude-opus-5-5
- small: 같은 지시, Qwen 3.5 9B (로컬 ollama, 생각 끔, 기준표 작성자가 아닌 작은 열린 모델)

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.constraint_test requests
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.constraint_test history
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.constraint_test llm --model gpt --workers 16    (claude 6, small 2)
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.constraint_test score
"""
from __future__ import annotations

import argparse
import hashlib
import json
import threading
import time
import urllib.request
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

import numpy as np
import pandas as pd

from . import call
from . import config as C
from . import constraint as K2
from . import control as K
from . import heldout as H
from . import panel as PN
from . import steer as S
from . import windows as W
from . import writer_test as WT

LOG = C.DATA / "constraint_test" / "raw.jsonl"
OUT = C.REPORT / "constraint_test"
REQUESTS = C.HERE / "requests_test8.json"
PANEL = WT.PANEL
OLLAMA = "http://127.0.0.1:11436/api/chat"
SMALL = "qwen3.5:9b"
WRITERS = ("rule", "gpt", "claude", "small")
_lock = threading.Lock()


def write_requests():
    from . import final_test as FT
    H.OLLAMA = OLLAMA
    LOG.parent.mkdir(parents=True, exist_ok=True)
    used = [t for _, t, _ in K.requests("test")] + [t for _, t, _ in S.requests("test2")] + [t for _, t, _ in H.requests()] + \
           [t for _, t, _ in PN.requests()] + [t for _, t, _ in WT.requests()] + [t for _, t, _ in FT.requests()]
    reqs = []
    for n in (9, 10):
        prompt = H.WRITE + "\nThese requests were already used. Write new ones that differ from them:\n" + "\n".join(f"- {t}" for t in used) + "\n"
        r = H.ollama(f"requests8|{n}", H.WRITER, K.WRITE_SYSTEM, prompt, H.WRITE_SCHEMA, LOG, seed=n)
        for j, q in enumerate(json.loads(r["response"])["requests"]):
            reqs.append({"id": f"gemma{n}{j + 1:02d}", "text": q["text"], "check": {"gemma": PN.valid(q["check"])}})
            used.append(q["text"])
    prompt = PN.checklist_prompt([q["text"] for q in reqs])
    r = H.ollama("checks8|qwen", H.LOCAL, K.WRITE_SYSTEM, prompt, PN.CHECK_SCHEMA, LOG)
    for q, c in zip(reqs, json.loads(r["response"])["checks"]):
        q["check"]["qwen"] = PN.valid(c["check"])
    call.SYSTEM = K.WRITE_SYSTEM
    r = call.generate("checks8|claude", "claude", prompt, LOG, PN.CHECK_SCHEMA)
    for q, c in zip(reqs, json.loads(r["response"])["checks"]):
        q["check"]["claude"] = PN.valid(c["check"])
    reqs = [q for q in reqs if all(q["check"].get(w) for w in PANEL)]
    REQUESTS.write_text(json.dumps(reqs, indent=1, ensure_ascii=False) + "\n")
    print(len(reqs), "requests")


def requests():
    return [(r["id"], r["text"], {w: [tuple(c) for c in r["check"][w]] for w in PANEL}) for r in json.loads(REQUESTS.read_text())]


def starts(symbol):
    rng = np.random.default_rng([C.SEED, 2038, C.SYMBOLS.index(symbol)])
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


def ollama(key, prompt, schema):
    record = {"key": key, "model": SMALL, "spec": {"provider": "ollama", "model": SMALL, "url": OLLAMA, "seed": 0, "think": False},
              "prompt_sha": hashlib.sha256(prompt.encode()).hexdigest()[:16], "started_at": time.time(), "errors": []}
    body = json.dumps({"model": SMALL, "stream": False, "think": False, "options": {"seed": 0}, "format": schema,
                       "messages": [{"role": "system", "content": K2.SYSTEM}, {"role": "user", "content": prompt}]}).encode()
    for attempt in range(call.RETRIES + 1):
        try:
            r = json.load(urllib.request.urlopen(urllib.request.Request(OLLAMA, body, {"Content-Type": "application/json"}), timeout=900))
            if "error" in r:
                raise RuntimeError(r["error"][:300])
            record["response"], record["meta"] = r["message"]["content"], {k: r.get(k) for k in ("eval_count", "prompt_eval_count")}
            break
        except Exception as error:
            record["errors"].append(repr(error)[:500])
            record["response"], record["meta"] = None, {}
            if attempt < call.RETRIES:
                time.sleep(10 * (attempt + 1))
    record["seconds"] = time.time() - record["started_at"]
    with _lock, LOG.open("a") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def raw():
    out = {}
    if LOG.exists():
        for line in LOG.read_text().splitlines():
            r = json.loads(line)
            if r["response"] is not None:
                out[r["key"]] = r
    return out


def llm(model, workers):
    reqs = requests()
    starts_ = [s for sym in C.SYMBOLS for s in starts(sym)]
    have = raw()
    LOG.parent.mkdir(parents=True, exist_ok=True)
    call.SYSTEM = K2.SYSTEM
    K2.VERSION = 2
    for sym in C.SYMBOLS:
        K2.ranges(sym)

    def one(job):
        s, i, (sid, text, _) = job
        key = f"constraint8|{model}|{s.symbol}|{s.date}|{s.t0}|{i}"
        r = have.get(key) or (ollama(key, K2.prompt(s, text), K2.SCHEMA) if model == "small" else call.generate(key, model, K2.prompt(s, text), LOG, K2.SCHEMA))
        return {"request": sid, "symbol": s.symbol, "date": s.date, "t0": s.t0, "i": i, "response": r["response"]}

    with ThreadPoolExecutor(workers) as pool:
        res = list(pool.map(one, [(s, i, sc) for i, sc in enumerate(reqs) for s in starts_]))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"constraints_{model}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in res))


def signflip_test(w, a, b):
    """칸 (요청, 종목, 기준표) 차이를 요청 평균으로, 부호 뒤집기 양측 + 요청 묶음 재표집 구간."""
    diff = (w[a] - w[b]).rename("d").dropna().reset_index()
    est, lo, hi = K.boot(diff["d"], diff["request"])
    return est, lo, hi, K.signflip(diff.groupby("request")["d"].mean())


def score():
    from . import final_checks as FC
    from . import final_test as FT
    from . import renderer2 as R2
    from . import rule_constraint as RU
    from . import seqdisc as Q
    reqs = requests()
    starts_ = [s for sym in C.SYMBOLS for s in starts(sym)]
    sid_of = {(s.symbol, s.date, s.t0): k for k, s in enumerate(starts_)}
    pairs = [(i, sc, s) for i, sc in enumerate(reqs) for s in starts_]
    counts = pd.read_csv(OUT / "history_counts.csv").set_index(["request", "symbol", "writer"])["real_full"]
    items = {"rule": [(s,) + RU.constraints(sc[1], s.symbol) for i, sc, s in pairs]}
    for m in ("gpt", "claude", "small"):
        cons = {(e["request"], e["symbol"], e["t0"]): e["response"] for e in map(json.loads, (OUT / f"constraints_{m}.jsonl").read_text().splitlines())}
        items[m] = [(s,) + K2.parse(cons.get((sc[0], s.symbol, s.t0)) or "") for i, sc, s in pairs]
    R2.GUIDE = 2.0
    rows, seqs, conts = [], [], []
    for m in WRITERS:
        for (i, sc, s), (_, pl, mk), p in zip(pairs, items[m], R2.render_many(items[m], C.SEED)):
            u = H.ref(s.symbol)
            sat = {w: H.satisfied(p, sc[2][w], u, False) for w in PANEL}
            ab = [w for w in PANEL if counts[(sc[0], s.symbol, w)] == 0]
            rows.append({"kind": m, "request": sc[0], "symbol": s.symbol, "start": sid_of[(s.symbol, s.date, s.t0)], "n_constraints": int(mk.sum()),
                         "panel": np.mean(list(sat.values())), **{f"absent_{w}": float(w in ab) for w in PANEL},
                         **{f"full_{w}": float(sat[w] == 1) for w in PANEL}, "n_absent": len(ab), "met_absent": sum(sat[w] == 1 for w in ab)})
            seqs.append(Q.seq(p, u))
            conts.append(Q.content(p, u))
    d = pd.DataFrame(rows)
    # 실제 (판별기, 보고만): 열다섯 번째 등록과 같은 뽑기 방식
    with ProcessPoolExecutor(6) as pool:
        pools = dict(zip(C.SYMBOLS, pool.map(FT.real_pool, C.SYMBOLS)))
    taken = {}
    for s in starts_:
        taken.setdefault((s.symbol, s.date), []).append(s.t0)
    cand = [(sym, dd, t, sq, ct) for sym in C.SYMBOLS for dd, t, sq, ct in pools[sym] if not any(abs(t - t0) < 61 for t0 in taken.get((sym, dd), []))]
    rest = [c for k, c in enumerate(cand) if k not in set(np.random.default_rng(C.SEED).choice(len(cand), len(pairs), replace=False).tolist())]
    real = {"local": [c[3] for c in rest], "minute": [c[3] for c in rest], "content": [c[4] for c in rest]}
    real_sym = [c[0] for c in rest]
    summ = []
    for m in WRITERS:
        idx = np.flatnonzero(d["kind"].to_numpy() == m)
        g = d.iloc[idx]
        r = {"kind": m, "n": len(idx), "constraints_mean": g["n_constraints"].mean(), "empty_share": (g["n_constraints"] == 0).mean(),
             "panel": g["panel"].mean(), "novel_one": np.mean([g.loc[g[f"absent_{w}"] == 1, f"full_{w}"].mean() for w in PANEL]),
             **{f"novel_{w}": g.loc[g[f"absent_{w}"] == 1, f"full_{w}"].mean() for w in PANEL}}
        for disc in ("local", "minute", "content"):
            src = [seqs[k] for k in idx] if disc != "content" else [conts[k] for k in idx]
            r[f"auc_{disc}"] = Q.auc(*FC.oof_grouped(disc, src, g["start"].tolist(), g["symbol"].tolist(), real[disc], real_sym))
        summ.append(r)
        print(r, flush=True)
    long = d.melt(id_vars=["kind", "request", "symbol"], value_vars=[f"full_{w}" for w in PANEL], var_name="writer", value_name="full")
    long["writer"] = long["writer"].str.replace("full_", "")
    long["absent"] = d.melt(id_vars=["kind"], value_vars=[f"absent_{w}" for w in PANEL])["value"].to_numpy()
    nov = long[long.absent == 1].groupby(["kind", "request", "symbol", "writer"])["full"].mean().reset_index() \
        .pivot_table(index=["request", "symbol", "writer"], columns="kind", values="full")
    pan = d.groupby(["kind", "request", "symbol"])["panel"].mean().reset_index().pivot_table(index=["request", "symbol"], columns="kind", values="panel")
    tests = []
    for k, m in enumerate(("gpt", "claude", "small")):
        est, lo, hi, p = signflip_test(nov, m, "rule")
        tests.append({"test": f"H{k + 1}", "compare": f"{m} - rule", "measure": "novel", "est": est, "lo": lo, "hi": hi, "p": p})
    for k, m in enumerate(("gpt", "claude", "small")):
        est, lo, hi, p = signflip_test(pan, m, "rule")
        tests.append({"test": f"H{k + 4}", "compare": f"{m} - rule", "measure": "panel", "est": est, "lo": lo, "hi": hi, "p": p})
    t = pd.DataFrame(tests)
    order = np.argsort(t["p"].to_numpy())
    holm, run = np.empty(len(t)), 0.0
    for k, idx in enumerate(order):
        run = max(run, min(1.0, (len(t) - k) * t["p"].iloc[idx]))
        holm[idx] = run
    t["holm"] = holm
    t["verdict"] = ["검출 (" + ("+" if e > 0 else "−") + ")" if h < 0.05 else "검출 못 함" for e, h in zip(t["est"], t["holm"])]
    extra = []
    for a, b in (("gpt", "claude"), ("gpt", "small"), ("claude", "small")):
        for name, w in (("novel", nov), ("panel", pan)):
            est, lo, hi, p = signflip_test(w, a, b)
            extra.append({"test": "report", "compare": f"{a} - {b}", "measure": name, "est": est, "lo": lo, "hi": hi, "p": p})
    t = pd.concat([t, pd.DataFrame(extra)], ignore_index=True)
    d.to_csv(OUT / "constraint_runs.csv", index=False)
    pd.DataFrame(summ).to_csv(OUT / "constraint_summary.csv", index=False)
    t.to_csv(OUT / "constraint_confirm.csv", index=False)
    print(pd.DataFrame(summ).round(3).to_string())
    print(t.round(4).to_string())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=("requests", "history", "llm", "score"))
    parser.add_argument("--model", choices=("gpt", "claude", "small"), default="gpt")
    parser.add_argument("--workers", type=int, default=16)
    a = parser.parse_args()
    {"requests": write_requests, "history": history, "llm": lambda: llm(a.model, a.workers), "score": score}[a.what]()
