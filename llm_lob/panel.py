"""일곱 번째 사전등록: 세 작성자 기준표로 채점 (panel).

여섯 번째 등록 뒤 조사: 같은 경로라도 기준표를 누가 썼느냐에 따라 목표값 대 손잡이 순위가 뒤집혔다
(Gemma 기준표 0.47 대 0.46~0.48, GPT·Claude 기준표에서는 목표값이 0.03~0.08 높음). LLM 대 규칙은 세 기준표 모두에서 컸다.
여기서는 새 요청 24개(Gemma 작성)마다 Gemma·GPT·Claude 가 각각 기준표를 쓰고, 경로마다 세 기준표의 만족 비율을 평균한다.
규칙 기준선은 개발 구간에서 강화한 시간 규칙 (bounds.rule_time, 범위 생성기). 생성기·프롬프트는 steer·control·bounds 그대로.

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.panel requests
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.panel llm --workers 12
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.panel score
"""
from __future__ import annotations

import argparse
import json
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

import numpy as np
import pandas as pd

from . import bounds as B
from . import call
from . import config as C
from . import control as K
from . import heldout as H
from . import steer as S
from . import windows as W

OLLAMA = "http://127.0.0.1:11436/api/chat"     # GPU 0, 문맥 65536 (10-20 재부팅 뒤 같은 설정으로 다시 띄움. 11434 는 문맥 8192 라 잘림)
LOG = C.DATA / "control" / "panel_raw.jsonl"
OUT = C.REPORT / "panel_test5"
REQUESTS = C.HERE / "requests_test5.json"
WRITERS = ("gemma", "gpt", "claude")
MODELS = ("gpt", "claude")


def checklist_prompt(texts):
    """checks.agreement_checklists 와 같은 지시: 주어진 요청마다 기준표만 쓴다."""
    head = H.WRITE.split("Checklist:")[1]
    return ("We are testing tools that turn a plain-English scenario request into one simulated minute (60 seconds) of a US "
            "large-cap stock's limit order book. For each request below, write a hidden checklist that says what the request "
            "means in measurable terms.\n\nChecklist:" + head + "\nRequests:\n"
            + "\n".join(f"{i + 1}. {t}" for i, t in enumerate(texts))
            + "\n\nReturn \"checks\": one checklist per request, in the same order.")


CHECK_ITEM = H.WRITE_SCHEMA["properties"]["requests"]["items"]["properties"]["check"]
CHECK_SCHEMA = {"type": "object", "properties": {"checks": {"type": "array", "items": {
    "type": "object", "properties": {"check": CHECK_ITEM}, "required": ["check"], "additionalProperties": False}}},
    "required": ["checks"], "additionalProperties": False}


def valid(items):
    return [[c["stat"], c["a"], c["b"], c["op"], c["x"]] for c in items
            if 0 <= c["a"] < c["b"] <= 60 and c["a"] % 5 == 0 and c["b"] % 5 == 0]


def write_requests():
    """Gemma 가 요청+기준표 12개씩 두 번 (앞 등록 요청 72개와 겹치지 않게), 그다음 GPT·Claude 가 같은 24개에 기준표."""
    H.OLLAMA = OLLAMA
    LOG.parent.mkdir(parents=True, exist_ok=True)
    used = [t for _, t, _ in K.requests("test")] + [t for _, t, _ in S.requests("test2")] + [t for _, t, _ in H.requests()]
    reqs = []
    for n in (3, 4):
        prompt = H.WRITE + "\nThese requests were already used. Write new ones that differ from them:\n" + "\n".join(f"- {t}" for t in used) + "\n"
        r = H.ollama(f"requests5|{n}", H.WRITER, K.WRITE_SYSTEM, prompt, H.WRITE_SCHEMA, LOG, seed=n)
        for j, q in enumerate(json.loads(r["response"])["requests"]):
            reqs.append({"id": f"gemma{n}{j + 1:02d}", "text": q["text"], "check": {"gemma": valid(q["check"])}})
            used.append(q["text"])
    call.SYSTEM = K.WRITE_SYSTEM
    prompt = checklist_prompt([q["text"] for q in reqs])
    for m in MODELS:
        r = call.generate(f"checks5|{m}", m, prompt, LOG, CHECK_SCHEMA)
        checks = json.loads(r["response"])["checks"]
        for q, c in zip(reqs, checks):
            q["check"][m] = valid(c["check"])
    reqs = [q for q in reqs if all(q["check"].get(w) for w in WRITERS)]   # 세 기준표가 모두 있는 요청만
    REQUESTS.write_text(json.dumps(reqs, indent=1, ensure_ascii=False) + "\n")
    print(len(reqs), "requests")


def requests():
    return [(r["id"], r["text"], {w: [tuple(c) for c in r["check"][w]] for w in WRITERS})
            for r in json.loads(REQUESTS.read_text())]


def starts(symbol):
    rng = np.random.default_rng([C.SEED, 2033, C.SYMBOLS.index(symbol)])
    out = []
    for _ in range(20):
        date, slot = C.TEST[rng.integers(len(C.TEST))], int(rng.integers(len(C.SLOTS)))
        lo, hi = W.second(C.SLOTS[slot][0]), W.second(C.SLOTS[slot][1]) - C.FUTURE_S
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
    call.SYSTEM = K.SYSTEM
    have = raw()

    def one(job):
        m, sym, (sid, text, _), kind = job
        key = f"{m}|{sym}|{sid}|{kind}"
        if kind == "steer":
            prompt, schema, ok = S.TEXT.format(symbol=sym, text=text, **K.ref(sym)), S.SCHEMA, S.parse
        else:
            prompt, schema, ok = K.TEXT.format(symbol=sym, text=text, **K.ref(sym)) + "\n" + K.ASK, K.SCHEMA, K.parse
        r = have.get(key) or call.generate(key, m, prompt, LOG, schema)
        print(key, round(r["seconds"], 1), "" if ok(r["response"])[1] else "ERR", flush=True)

    jobs = [(m, sym, sc, k) for sc in requests() for sym in C.SYMBOLS for m in MODELS for k in ("steer", "once")]
    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(one, jobs))


def evaluate(job):
    """경로는 조건마다 한 번 만들고 세 기준표로 채점한다."""
    symbol, i, (sid, _, checks), cond, kind, plan = job
    u = H.ref(symbol)
    ps = []
    for k, s in enumerate(starts(symbol)):
        for j in range(5):
            rng = np.random.default_rng([C.SEED, 41, i, C.SYMBOLS.index(symbol), 41, k, j])
            gen = {"steer": S.generate, "bounds": B.generate}.get(kind)
            r = gen(s, plan, rng) if gen else K.generate(s, K.ROUNDS, plan, rng)
            ps.append(H.frame(s, r))
    row = {"symbol": symbol, "request": sid, "cond": cond, "timed": len({(a, b) for _, a, b, _, _ in checks["gemma"]}) > 1}
    for w in WRITERS:
        row[w] = np.mean([H.satisfied(p, checks[w], u, False) for p in ps])
        held = [H.satisfied(p, checks[w], u, True) for p in ps]
        row[f"{w}_held"] = np.nan if np.all(np.isnan(held)) else np.nanmean(held)
    row["panel"] = np.mean([row[w] for w in WRITERS])
    row["seam"] = S.seam(ps)
    return row


def confirm(r):
    """P1 목표값 LLM − 강화 시간 규칙, P2 목표값 LLM − 손잡이 LLM (같은 모델). 세 기준표 평균, 요청 평균 24개,
    부호 뒤집기 전수 양측, Holm 4개."""
    w = r.pivot_table(index=["request", "symbol"], columns="cond", values="panel")
    rows = []
    for m in MODELS:
        for name, a, b in (("P1", f"steer_{m}", "bounds_rule_time"), ("P2", f"steer_{m}", f"once_{m}")):
            d = (w[a] - w[b]).rename("d").reset_index()
            est, lo, hi = K.boot(d["d"], d["request"])
            rows.append({"test": name, "model": m, "diff": est, "lo": lo, "hi": hi,
                         "p": K.signflip(d.groupby("request")["d"].mean())})
    t = pd.DataFrame(rows)
    t["p_holm"] = K.holm(t["p"].to_numpy())
    t["verdict"] = np.where(t["p_holm"] < 0.05, np.where(t["diff"] > 0, "검출 (+)", "검출 (-)"), "검출 못 함")
    return t


def score():
    got = raw()
    jobs = []
    for sym in C.SYMBOLS:
        for i, sc in enumerate(requests()):
            jobs += [(sym, i, sc, "steer_empty", "steer", [dict(S.EMPTY)] * K.ROUNDS),
                     (sym, i, sc, "bounds_rule_time", "bounds", B.rule_time(sc[1])),
                     (sym, i, sc, "steer_rule_time", "steer", S.rule_time(sc[1]))]
            for m in MODELS:
                for kind, cond, parse in (("steer", f"steer_{m}", S.parse), ("once", f"once_{m}", K.parse)):
                    r = got.get(f"{m}|{sym}|{sc[0]}|{kind}")
                    if r is not None:
                        jobs.append((sym, i, sc, cond, "steer" if kind == "steer" else "knobs", parse(r["response"])[0]))
    with ProcessPoolExecutor(48) as pool:
        r = pd.DataFrame(list(pool.map(evaluate, jobs, chunksize=2)))
    OUT.mkdir(parents=True, exist_ok=True)
    r.to_csv(OUT / "panel_runs.csv", index=False)
    cols = ["panel"] + list(WRITERS) + [f"{w}_held" for w in WRITERS] + ["seam"]
    summ = r.groupby("cond")[cols].mean()
    summ.to_csv(OUT / "panel_summary.csv")
    print(summ.round(3).to_string())
    t = confirm(r)
    t.to_csv(OUT / "panel_confirm.csv", index=False)
    print(t.round(4).to_string())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=("requests", "llm", "score"))
    parser.add_argument("--workers", type=int, default=12)
    a = parser.parse_args()
    {"requests": write_requests, "llm": lambda: llm(a.workers), "score": score}[a.what]()


if __name__ == "__main__":
    main()
