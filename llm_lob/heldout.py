"""여섯 번째 사전등록: 숨긴 통계로 채점 · 다른 회사 모델이 쓴 요청 · 로컬 오픈 모델 제어기.

다섯 번째 등록의 약점: 목표값 어휘(steer.TARGETS)가 기준표 어휘와 같았고, 요청을 쓴 모델이 제어기 모델과 같았다.
여기서는
- 요청·기준표를 Gemma 4 31B (Google, 이 연구에서 처음 쓰는 모델, 로컬 ollama) 가 쓴다.
- 기준표에 목표값에 없는 숨긴 통계 7개(HELD)를 넣게 하고, 1차 채점은 숨긴 통계 항목만으로 한다.
- 제어기에 Qwen 3.8 27B (Alibaba, 로컬 ollama) 를 더한다. 목표값 프롬프트는 steer.TEXT 그대로.
생성기·프롬프트·규칙은 steer.py·control.py 그대로 쓴다 (동결 파일이라 고치지 않는다).

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.heldout requests
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.heldout llm --workers 12
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.heldout score
"""
from __future__ import annotations

import argparse
import hashlib
import json
import time
import urllib.request
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from functools import lru_cache

import numpy as np
import pandas as pd

from . import steer as S
from . import control as K
from . import call
from . import config as C
from . import windows as W
from .grid import load

OLLAMA = "http://127.0.0.1:11436/api/chat"      # GPU 0 의 ollama (GPU 1 은 10-20 에 ECC 오류)
WRITER = "gemma4:31b"
LOCAL = "qwen3.8:27b"
HELD = ("changes", "drawdown", "runup", "tradesec", "imbalance", "lowtime", "hightime")
SPLIT = "test3"
LOG = C.DATA / "control" / "heldout_raw.jsonl"
OUT = C.REPORT / "heldout_test3"
REQUESTS = C.HERE / "requests_test3.json"
SYMS = C.SYMBOLS


@lru_cache(maxsize=None)
def ref(symbol):
    """control.ref 에 더해, 창고에서 가격이 바뀐 초의 비율과 체결이 있었던 초의 비율 (칸 안 모든 초)."""
    ch, tr = [], []
    for date in C.LIBRARY:
        g = load(symbol, date)
        mid = (g["bid_px"][:, 0] + g["ask_px"][:, 0]) / 2
        for lo, hi in C.SLOTS:
            t = np.arange(W.second(lo), W.second(hi))
            ch.append(mid[t + 1] != mid[t])
            tr.append((g["buy"] + g["sell"])[t + 1] > 0)
    return {**K.ref(symbol), "changes": float(np.concatenate(ch).mean()), "tradesec": float(np.concatenate(tr).mean())}


def stat(p, name, a, b, u):
    """control.stat 에 숨긴 통계를 더한다. 구간 (a, b], 시각은 0~60초."""
    if name not in HELD:
        return K.stat(p, name, a, b, u)
    m = p["mid"][a:b + 1]
    if name == "changes":
        return np.mean(np.diff(m) != 0) / u["changes"]
    if name == "drawdown":
        return (np.maximum.accumulate(m) - m).max() / u["move"]
    if name == "runup":
        return (m - np.minimum.accumulate(m)).max() / u["move"]
    if name == "tradesec":
        return np.mean((p["buy"][a:b] + p["sell"][a:b]) > 0) / u["tradesec"]
    if name == "imbalance":
        return p["imb"][a:b].mean()
    return a + int(np.argmin(m) if name == "lowtime" else np.argmax(m))


def satisfied(p, check, u, held_only):
    items = [c for c in check if c[0] in HELD] if held_only else check
    if not items:
        return np.nan
    return np.mean([stat(p, n, a, b, u) <= x if op == "<=" else stat(p, n, a, b, u) >= x for n, a, b, op, x in items])


def frame(s, r):
    """생성 행 → 채점용 경로 (control.path 와 같은 키 + 5단계 잔량 불균형)."""
    g = load(s.symbol, s.date)
    m0 = (g["bid_px"][s.t0, 0] + g["ask_px"][s.t0, 0]) / 2
    bid, ask = r["bid_q"].sum(1), r["ask_q"].sum(1)
    return {"mid": np.concatenate([[m0], (r["bid_px"][:, 0] + r["ask_px"][:, 0]) / 2]),
            "spread": r["ask_px"][:, 0] - r["bid_px"][:, 0], "depth": bid + ask, "imb": (bid - ask) / (bid + ask),
            "buy": r["buy"], "sell": r["sell"]}


def starts(symbol):
    """테스트 날짜, 새 시드 2031, 종목마다 20개."""
    rng = np.random.default_rng([C.SEED, 2031, C.SYMBOLS.index(symbol)])
    out = []
    for _ in range(20):
        date, slot = C.TEST[rng.integers(len(C.TEST))], int(rng.integers(len(C.SLOTS)))
        lo, hi = W.second(C.SLOTS[slot][0]), W.second(C.SLOTS[slot][1]) - C.FUTURE_S
        out.append(W.Start(symbol, date, slot, int(rng.integers(lo + C.PAST_S, hi))))
    return out


def runs(symbol, kind, plan, tag):
    """kind = targets (steer 생성기) 또는 knobs (stitch 생성기). 같은 tag 면 같은 난수."""
    out = []
    for i, s in enumerate(starts(symbol)):
        for j in range(5):
            rng = np.random.default_rng([C.SEED, 41, *tag, i, j])
            r = S.generate(s, plan, rng) if kind == "targets" else K.generate(s, K.ROUNDS, plan, rng)
            out.append(frame(s, r))
    return out


def ollama(key, model, system, prompt, schema, log, seed=0):
    """로컬 ollama 호출. call.generate 와 같은 기록 형식 (전송 오류만 다시 부른다)."""
    record = {"key": key, "model": model, "spec": {"provider": "ollama", "model": model, "url": OLLAMA, "seed": seed},
              "prompt_sha": hashlib.sha256(prompt.encode()).hexdigest()[:16], "started_at": time.time(), "errors": []}
    body = json.dumps({"model": model, "stream": False, "options": {"seed": seed}, "format": schema,
                       "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}).encode()
    for attempt in range(call.RETRIES + 1):
        try:
            req = urllib.request.Request(OLLAMA, body, {"Content-Type": "application/json"})
            r = json.load(urllib.request.urlopen(req, timeout=call.TIMEOUT_S))
            if "error" in r:
                raise RuntimeError(r["error"][:300])
            record["response"] = r["message"]["content"]
            record["meta"] = {k: r.get(k) for k in ("eval_count", "prompt_eval_count", "total_duration")}
            break
        except Exception as error:
            record["errors"].append(repr(error)[:500])
            record["response"], record["meta"] = None, {}
            if attempt < call.RETRIES:
                time.sleep(10 * (attempt + 1))
    record["seconds"] = time.time() - record["started_at"]
    with call._lock, log.open("a") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


WRITE = """We are testing tools that turn a plain-English scenario request into one simulated minute (60 seconds) of a US large-cap stock's limit order book.
Write 12 scenario requests that a trader, market maker or risk manager might ask for, each with a hidden checklist that says what the request means in measurable terms.
The tools will see only the request text. The checklist is used afterwards to score the simulated minute.

Requests:
- Plain English, one to three sentences, no numbers except time references.
- Exactly 6 requests where different parts of the minute behave differently, and 6 where the whole minute has one character.
- Make them varied and realistic. Think about what testers of execution or market-making systems actually need.

Checklist: 3 to 5 items per request, and AT LEAST TWO items must use statistics from group B. Each item is [stat, a, b, op, x]: the statistic measured over the window from second a to second b
(a < b, both multiples of 5 between 0 and 60), compared with op ("<=" or ">=") against x.
Group A:
- move: price change from second a to b, in units of this stock's typical absolute 10-second price move (a 60-second move is typically about 2.4 units in absolute size)
- absmove: absolute value of move
- range: high minus low of the price within the window, same units
- spread: average bid-ask spread in the window, as a ratio to the stock's typical spread (1 = typical)
- depth: median total size in the top 5 book levels in the window, as a ratio to the typical value (1 = typical)
- vol: traded volume in the window, as a ratio to typical volume for a window of that length (1 = typical)
- sellshare: seller-initiated share of traded volume in the window (0.5 = balanced)
Group B:
- changes: share of seconds in the window in which the mid price changed, as a ratio to the stock's typical share (1 = typical, 0 = price frozen)
- drawdown: largest peak-to-trough fall of the price within the window, in typical 10-second move units
- runup: largest trough-to-peak rise of the price within the window, same units
- tradesec: share of seconds in the window with at least one trade, as a ratio to the typical share (1 = typical)
- imbalance: average of (bid size - ask size) / (bid size + ask size) over the top 5 levels in the window (-1 to 1, 0 = balanced, positive = more bids)
- lowtime: the second (a to b) at which the price is lowest within the window
- hightime: the second (a to b) at which the price is highest within the window
Thresholds should express the request clearly but stay achievable in real markets.
"""

STATS = K.STATS + HELD
WRITE_SCHEMA = {"type": "object", "properties": {"requests": {"type": "array", "items": {
    "type": "object", "properties": {
        "text": {"type": "string"},
        "check": {"type": "array", "items": {"type": "object", "properties": {
            "stat": {"type": "string", "enum": list(STATS)}, "a": {"type": "integer"}, "b": {"type": "integer"},
            "op": {"type": "string", "enum": ["<=", ">="]}, "x": {"type": "number"}},
            "required": ["stat", "a", "b", "op", "x"], "additionalProperties": False}}},
    "required": ["text", "check"], "additionalProperties": False}}},
    "required": ["requests"], "additionalProperties": False}


def write_requests():
    """Gemma 가 12개씩 두 번. 두 번째에는 앞 요청과 이전 등록 요청 48개를 보여주고 겹치지 않게. 형식이 틀린 항목은 버리고,
    숨긴 통계 항목이 하나도 안 남은 요청은 버린다."""
    log, out = C.DATA / "control" / "requests3_raw.jsonl", []
    used = [t for _, t, _ in K.requests("test")] + [t for _, t, _ in S.requests("test2")]
    for n in (1, 2):
        prompt = WRITE + "\nThese requests were already used. Write new ones that differ from them:\n" + "\n".join(f"- {t}" for t in used) + "\n"
        r = ollama(f"requests3|{n}", WRITER, K.WRITE_SYSTEM, prompt, WRITE_SCHEMA, log, seed=n)
        for j, q in enumerate(json.loads(r["response"])["requests"]):
            check = [[c["stat"], c["a"], c["b"], c["op"], c["x"]] for c in q["check"]
                     if 0 <= c["a"] < c["b"] <= 60 and c["a"] % 5 == 0 and c["b"] % 5 == 0]
            if any(c[0] in HELD for c in check):
                out.append({"id": f"gemma{n}{j + 1:02d}", "text": q["text"], "check": check})
            used.append(q["text"])
    REQUESTS.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    print(len(out), "requests")


def requests():
    return [(r["id"], r["text"], [tuple(c) for c in r["check"]]) for r in json.loads(REQUESTS.read_text())]


def raw():
    out = {}
    if LOG.exists():
        for line in LOG.read_text().splitlines():
            r = json.loads(line)
            if r["response"] is not None:
                out[r["key"]] = r
    return out


def llm(workers):
    """GPT·Claude: 목표값 1회 + 손잡이 1회 (CLI, 병렬). Qwen: 목표값 1회 (로컬, 하나씩)."""
    call.SYSTEM = K.SYSTEM
    LOG.parent.mkdir(parents=True, exist_ok=True)
    have = raw()

    def one(job):
        m, sym, (sid, text, _), kind = job
        key = f"{m}|{sym}|{sid}|{kind}"
        if kind == "steer":
            prompt, schema, ok = S.TEXT.format(symbol=sym, text=text, **K.ref(sym)), S.SCHEMA, S.parse
        else:
            prompt, schema, ok = K.TEXT.format(symbol=sym, text=text, **K.ref(sym)) + "\n" + K.ASK, K.SCHEMA, K.parse
        if key in have:
            r = have[key]
        elif m == "qwen":
            r = ollama(key, LOCAL, K.SYSTEM, prompt, schema, LOG)
        else:
            r = call.generate(key, m, prompt, LOG, schema)
        print(key, round(r["seconds"], 1), "" if ok(r["response"])[1] else "ERR", flush=True)

    reqs = requests()
    cloud = [(m, sym, sc, k) for sc in reqs for sym in SYMS for m in C.MODELS for k in ("steer", "once")]
    local = [("qwen", sym, sc, "steer") for sc in reqs for sym in SYMS]
    with ThreadPoolExecutor(workers) as pool:
        done = pool.map(one, cloud)
        for job in local:                        # 로컬 서버는 한 번에 하나 (OLLAMA_NUM_PARALLEL=1)
            one(job)
        list(done)


def evaluate(job):
    symbol, i, (sid, _, check), cond, kind, plan = job
    u = ref(symbol)
    ps = runs(symbol, kind, plan, (i, C.SYMBOLS.index(symbol), 41))
    held = [satisfied(p, check, u, True) for p in ps]
    every = [satisfied(p, check, u, False) for p in ps]
    flow = np.concatenate([[p["buy"][a:a + 10].sum() - p["sell"][a:a + 10].sum() for a in range(0, 60, 10)] for p in ps])
    move = np.concatenate([[p["mid"][a + 10] - p["mid"][a] for a in range(0, 60, 10)] for p in ps])
    agree = np.sign(flow[move != 0]) == np.sign(move[move != 0])
    return {"symbol": symbol, "request": sid, "timed": len({(a, b) for _, a, b, _, _ in check}) > 1, "cond": cond,
            "held": np.mean(held), "sat": np.mean(every), "all": np.mean(np.array(every) == 1), "seam": S.seam(ps),
            "agree_n": int(agree.sum()), "move_n": len(agree)}


def confirm(r):
    """H1 목표값 LLM − 목표값 시간 규칙 (GPT·Claude), H2 목표값 LLM − 손잡이 LLM (GPT·Claude), H3 Qwen − 목표값 시간 규칙,
    H4 목표값 GPT·Claude − 목표값 Qwen. 숨긴 통계 만족 비율, 요청 평균, 부호 뒤집기 전수 양측, Holm 7개."""
    w = r.pivot_table(index=["request", "symbol"], columns="cond", values="held")
    pairs = [("H1", m, f"steer_{m}", "steer_rule_time") for m in C.MODELS] + \
            [("H2", m, f"steer_{m}", f"once_{m}") for m in C.MODELS] + [("H3", "qwen", "steer_qwen", "steer_rule_time")] + \
            [("H4", m, f"steer_{m}", "steer_qwen") for m in C.MODELS]
    rows = []
    for name, m, a, b in pairs:
        d = (w[a] - w[b]).rename("d").reset_index()
        est, lo, hi = K.boot(d["d"], d["request"])
        rows.append({"test": name, "model": m, "diff": est, "lo": lo, "hi": hi, "p": K.signflip(d.groupby("request")["d"].mean())})
    t = pd.DataFrame(rows)
    t["p_holm"] = K.holm(t["p"].to_numpy())
    t["verdict"] = np.where(t["p_holm"] < 0.05, np.where(t["diff"] > 0, "검출 (+)", "검출 (-)"), "검출 못 함")
    return t


def score():
    got = raw()
    reqs = requests()
    jobs = []
    for sym in SYMS:
        for i, sc in enumerate(reqs):
            jobs += [(sym, i, sc, "steer_empty", "targets", [dict(S.EMPTY)] * K.ROUNDS),
                     (sym, i, sc, "steer_rule", "targets", S.rule(sc[1])),
                     (sym, i, sc, "steer_rule_time", "targets", S.rule_time(sc[1]))]
            for m in C.MODELS + ("qwen",):
                for kind, cond, gen, parse in (("steer", f"steer_{m}", "targets", S.parse), ("once", f"once_{m}", "knobs", K.parse)):
                    r = got.get(f"{m}|{sym}|{sc[0]}|{kind}")
                    if r is not None:
                        jobs.append((sym, i, sc, cond, gen, parse(r["response"])[0]))
    with ProcessPoolExecutor(48) as pool:
        r = pd.DataFrame(list(pool.map(evaluate, jobs, chunksize=2)))
    OUT.mkdir(parents=True, exist_ok=True)
    r.to_csv(OUT / "heldout_runs.csv", index=False)
    summ = r.groupby("cond").agg(n=("held", "size"), held=("held", "mean"), sat=("sat", "mean"), all=("all", "mean"),
                                 seam=("seam", "mean"), agree_n=("agree_n", "sum"), move_n=("move_n", "sum"))
    summ["flow_agree"] = summ.pop("agree_n") / summ.pop("move_n")
    summ = summ.join(r.pivot_table(index="cond", columns="timed", values="held").rename(columns={True: "held_timed", False: "held_whole"}))
    summ.to_csv(OUT / "heldout_summary.csv")
    print(summ.round(3).to_string())
    t = confirm(r)
    t.to_csv(OUT / "heldout_confirm.csv", index=False)
    print(t.round(4).to_string())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=("requests", "llm", "score"))
    parser.add_argument("--workers", type=int, default=12)
    a = parser.parse_args()
    {"requests": write_requests, "llm": lambda: llm(a.workers), "score": score}[a.what]()


if __name__ == "__main__":
    main()
