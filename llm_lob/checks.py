"""발굴 구간 점검 (사전등록 밖): 분리 실험과 사실성 검사. 이미 받은 LLM 응답만 다시 쓴다.

ablate: 개선이 목표값·후보 수·상태 벌점 중 어디서 왔나 (dev 요청, 다섯 번째 등록 요청).
realism: 다섯 번째 등록 요청의 일정으로 만든 경로가 실제 1분의 내부 성질을 지키나 (경로 1개씩).
  교차 호가, 가격이 바뀐 초의 비율, 1초 변화 lag-1 상관, 이음매 튐 (조각이 바뀐 뒤 첫 초 |변화| / 나머지 초, 실제는 같은 자리),
  10초 순체결과 가격 방향 일치 (움직임 크기별). 실제는 같은 시작점의 1분 (real) 과 테스트 칸 안 모든 1분 (real_all).

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.checks ablate
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.checks realism
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.checks items
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.checks agreement

agreement: 여섯 번째 등록의 Gemma 요청 24개에 GPT·Claude 도 기준표를 쓰게 하고 (같은 지시, 모델마다 호출 1번),
  같은 경로(공식 채점과 같은 시드)를 세 작성자의 기준표로 채점한다. 기준표 작성자가 바뀌면 점수와 순위가 얼마나 바뀌나.

items: 여섯 번째 등록의 항목별 통과율 (공식 채점과 같은 경로). 항목이 닿는가 = 종목 평균 통과율의 조건 중 최대가 10% 이상.
  목표값 응답이 그 항목 창의 칸들에 준 목표 평균과 기준값의 비 (margin, 한쪽 부등식 방향으로 1 보다 크면 기준 너머).
"""
from __future__ import annotations

import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

from . import config as C
from . import control as K
from . import steer as S
from . import stitch as T
from . import windows as W
from .grid import load

OUT = C.REPORT / "checks"
ABLATE = [("knobs_50", "once", 50, None), ("knobs_200", "once", 200, None),
          ("targets_50", "steer", 50, 1.0), ("targets_200_noalpha", "steer", 200, 0.0), ("targets_200", "steer", 200, 1.0)]
BINS = [0, 0.5, 1, 2, np.inf]


def responses(split):
    raw = dict(S.raw(split))
    if split == "dev":                                # dev 손잡이 응답은 control 의 기록에 있다
        raw.update({k: r for k, r in K.raw("dev").items() if k.endswith("|once")})
    return raw


def frame(s, r):
    g = load(s.symbol, s.date)
    m0 = (g["bid_px"][s.t0, 0] + g["ask_px"][s.t0, 0]) / 2
    return {"mid": np.concatenate([[m0], (r["bid_px"][:, 0] + r["ask_px"][:, 0]) / 2]),
            "spread": r["ask_px"][:, 0] - r["bid_px"][:, 0], "depth": r["bid_q"].sum(1) + r["ask_q"].sum(1),
            "buy": r["buy"], "sell": r["sell"]}


def ablate_job(a):
    split, sym, i, m, name, kind, pool, alpha = a
    sid, _, check = S.requests(split)[i]
    r = responses(split).get(f"{m}|{sym}|{sid}|{kind}")
    if r is None:
        return None
    u, out = K.ref(sym), []
    for k, s in enumerate(S.starts(sym, split)["eval"]):
        for j in range(5):
            rng = np.random.default_rng([C.SEED, 41, i, C.SYMBOLS.index(sym), 41, k, j])     # 공식 채점과 같은 시드
            if kind == "once":
                T.K = pool
                x = T.generate(s, K.ROUNDS, K.parse(r["response"])[0], rng)
            else:
                x = S.generate(s, S.parse(r["response"])[0], rng, pool, alpha)
            out.append(K.satisfied(frame(s, x), check, u))
    return {"split": split, "symbol": sym, "request": sid, "model": m, "cond": name, "sat": np.mean(out)}


def ablate():
    jobs = [(sp, sym, i, m, *c) for sp in ("dev", "test2") for sym in S.SYMS[sp] for i in range(len(S.requests(sp)))
            for m in C.MODELS for c in ABLATE]
    with ProcessPoolExecutor(48) as pool:
        r = pd.DataFrame([x for x in pool.map(ablate_job, jobs, chunksize=4) if x])
    OUT.mkdir(parents=True, exist_ok=True)
    r.to_csv(OUT / "ablate_runs.csv", index=False)
    t = r.pivot_table(index="cond", columns=["split", "model"], values="sat").loc[[c[0] for c in ABLATE]]
    t.to_csv(OUT / "ablate_summary.csv")
    print(t.round(3).to_string())


def facts(x):
    """x = 0~60초 61행."""
    mid = (x["bid_px"][:, 0] + x["ask_px"][:, 0]) / 2
    sp = (x["ask_px"][:, 0] - x["bid_px"][:, 0]).astype(float)
    dep = np.log(x["bid_q"].sum(1) + x["ask_q"].sum(1))
    d = np.diff(mid)
    out = {"crossed": float((sp <= 0).mean()), "changes": float((d != 0).mean()),
           "ac1": float(np.corrcoef(d[:-1], d[1:])[0, 1]) if d[:-1].std() > 0 and d[1:].std() > 0 else np.nan}
    seg = np.arange(0, 60, 10)
    out["flow"] = np.array([x["buy"][a + 1:a + 11].sum() - x["sell"][a + 1:a + 11].sum() for a in seg])
    out["move"] = np.array([mid[a + 10] - mid[a] for a in seg])
    at = np.zeros(60, bool)
    at[10::10] = True
    for name, v in (("mid", mid), ("spread", sp), ("depth", dep)):
        dv = np.abs(np.diff(v))
        out[f"seam_{name}_at"], out[f"seam_{name}_off"] = dv[at].mean(), dv[~at].mean()
    return out


def realism_job(a):
    sym, i, cond = a
    reqs, raw = S.requests("test2"), S.raw("test2")
    sid, out = reqs[i][0], []
    if cond == "real_all":                            # 테스트 칸 안 모든 1분 (60초 간격), 요청과 무관
        if i:
            return []
        for date in C.TEST:
            g = load(sym, date)
            for lo, hi in C.SLOTS:
                for t in range(W.second(lo), W.second(hi) - 61, 60):
                    f = facts({kk: g[kk][t:t + 61] for kk in W.KEYS})
                    f.update(symbol=sym, cond=cond, u=K.ref(sym)["move"])
                    out.append(f)
        return out
    for k, s in enumerate(S.starts(sym, "test2")["eval"]):
        g = load(sym, s.date)
        rng = np.random.default_rng([C.SEED, 41, i, C.SYMBOLS.index(sym), 41, k, 0])
        if cond == "real":
            if i:
                return []
            x = {kk: g[kk][s.t0:s.t0 + 61] for kk in W.KEYS}
        else:
            if cond == "steer_empty":
                r = S.generate(s, [dict(S.EMPTY)] * K.ROUNDS, rng)
            else:
                kind, m = cond.split("_")
                resp = raw[f"{m}|{sym}|{sid}|{'steer' if kind == 'steer' else 'once'}"]["response"]
                r = S.generate(s, S.parse(resp)[0], rng) if kind == "steer" else T.generate(s, K.ROUNDS, K.parse(resp)[0], rng)
            x = {kk: np.concatenate([g[kk][s.t0:s.t0 + 1], r[kk]]) for kk in W.KEYS}
        f = facts(x)
        f.update(symbol=sym, cond=cond, u=K.ref(sym)["move"])
        out.append(f)
    return out


def realism():
    conds = ["real_all", "real", "steer_empty", "steer_claude", "steer_gpt", "knobs_claude", "knobs_gpt"]
    jobs = [(sym, i, c) for sym in S.SYMS["test2"] for i in range(len(S.requests("test2"))) for c in conds]
    with ProcessPoolExecutor(48) as pool:
        d = pd.DataFrame([f for res in pool.map(realism_job, jobs, chunksize=4) for f in res])
    rows = []
    for c in conds:
        g = d[d.cond == c]
        fl, mv = np.concatenate(g["flow"].values), np.concatenate(g["move"].values)
        size = np.abs(mv) / np.repeat(g["u"].values, 6)
        row = {"cond": c, "paths": len(g), "crossed": g.crossed.mean(), "changes": g.changes.mean(), "lag1": g.ac1.mean()}
        row.update({f"seam_{n}": g[f"seam_{n}_at"].mean() / g[f"seam_{n}_off"].mean() for n in ("mid", "spread", "depth")})
        for lo, hi in zip(BINS[:-1], BINS[1:]):
            m = (size > lo) & (size <= hi) & (mv != 0)
            row[f"agree_{lo}_{hi}"] = np.mean(np.sign(fl[m]) == np.sign(mv[m])) if m.sum() else np.nan
        rows.append(row)
    t = pd.DataFrame(rows).set_index("cond")
    OUT.mkdir(parents=True, exist_ok=True)
    t.to_csv(OUT / "realism_summary.csv")
    print(t.round(3).to_string())


ITEM_CONDS = {"steer_empty": None, "steer_rule_time": None, "once_gpt": "gpt|once", "once_claude": "claude|once",
              "steer_gpt": "gpt|steer", "steer_claude": "claude|steer"}


def items_job(a):
    from . import heldout as H
    sym, i, cond = a
    sid, text, check = H.requests()[i]
    key = ITEM_CONDS[cond]
    if cond == "steer_empty":
        plan, kind = [dict(S.EMPTY)] * K.ROUNDS, "targets"
    elif cond == "steer_rule_time":
        plan, kind = S.rule_time(text), "targets"
    else:
        m, k = key.split("|")
        resp = H.raw()[f"{m}|{sym}|{sid}|{k}"]["response"]
        plan, kind = (S.parse(resp)[0], "targets") if k == "steer" else (K.parse(resp)[0], "knobs")
    u = H.ref(sym)
    ps = H.runs(sym, kind, plan, (i, C.SYMBOLS.index(sym), 41))
    out = []
    for j, (n, a0, b0, op, x) in enumerate(check):
        margin = np.nan
        tname = {"depth": "depth", "vol": "vol", "spread": "spread"}.get(n)
        if kind == "targets" and tname and cond.startswith("steer_") and key:
            v = [t[tname] for t in plan[a0 // 10:max(a0 // 10 + 1, -(-b0 // 10))] if t.get(tname) is not None]
            if v:
                margin = np.mean(v) / x if op == ">=" else x / np.mean(v)
        out.append({"symbol": sym, "request": sid, "cond": cond, "item": j, "stat": n, "held": n in H.HELD, "margin": margin,
                    "pass": np.mean([(H.stat(p, n, a0, b0, u) <= x) if op == "<=" else (H.stat(p, n, a0, b0, u) >= x) for p in ps])})
    return out


def items():
    from . import heldout as H
    jobs = [(sym, i, c) for sym in H.SYMS for i in range(len(H.requests())) for c in ITEM_CONDS]
    with ProcessPoolExecutor(48) as pool:
        d = pd.DataFrame([x for res in pool.map(items_job, jobs, chunksize=2) for x in res])
    OUT.mkdir(parents=True, exist_ok=True)
    d.to_csv(OUT / "items_runs.csv", index=False)
    per = d.groupby(["request", "item", "cond", "held", "stat"], as_index=False)["pass"].mean()      # 종목 평균
    best = per.groupby(["request", "item"])["pass"].max()
    held = per.drop_duplicates(["request", "item"]).set_index(["request", "item"])["held"]
    reach = best[best >= 0.1].index
    lines = [f"items {len(best)}, unreachable (best < 10%) {int((best < 0.1).sum())}, of them held-out {int(held[best < 0.1].sum())}",
             f"spread items: best pass max {per[per.stat == 'spread'].groupby(['request', 'item'])['pass'].max().max():.3f}"]
    r = per.set_index(["request", "item"]).loc[reach].reset_index()
    t = r.pivot_table(index="cond", columns="held", values="pass")
    lines.append("reachable items, mean pass (held False / True):\n" + t.round(3).to_string())
    m = d[d.margin.notna() & (d.cond == "steer_claude")]
    lines.append(f"Claude targets on depth/vol/spread items: within 20% of bound pass {m[m.margin <= 1.2]['pass'].mean():.3f} (n {(m.margin <= 1.2).sum()}),"
                 f" beyond 20% {m[m.margin > 1.2]['pass'].mean():.3f} (n {(m.margin > 1.2).sum()})")
    rt = pd.read_csv(C.REPORT / "heldout_test3" / "heldout_runs.csv")
    same = sum(S.rule(t) == S.rule_time(t) for _, t, _ in H.requests())
    lines.append(f"requests where the time rule equals the keyword rule: {same} of {len(H.requests())}")
    (OUT / "items_summary.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


AGREE_LOG = C.DATA / "control" / "agreement_raw.jsonl"
AGREE_CONDS = {"steer_rule_time": None, "once_gpt": "gpt|once", "once_claude": "claude|once", "steer_gpt": "gpt|steer",
               "steer_claude": "claude|steer", "steer_qwen": "qwen|steer"}


def agreement_checklists():
    """GPT·Claude 가 Gemma 요청에 쓴 기준표. heldout.WRITE 의 기준표 규칙을 그대로 쓰고 요청은 주어진다."""
    import json
    from . import call
    from . import heldout as H
    call.SYSTEM = K.WRITE_SYSTEM
    reqs = H.requests()
    head = H.WRITE.split("Checklist:")[1]
    prompt = ("We are testing tools that turn a plain-English scenario request into one simulated minute (60 seconds) of a US "
              "large-cap stock's limit order book. For each request below, write a hidden checklist that says what the request "
              "means in measurable terms.\n\nChecklist:" + head + "\nRequests:\n"
              + "\n".join(f"{i + 1}. {t}" for i, (_, t, _) in enumerate(reqs))
              + "\n\nReturn \"checks\": one checklist per request, in the same order.")
    item = H.WRITE_SCHEMA["properties"]["requests"]["items"]["properties"]["check"]
    schema = {"type": "object", "properties": {"checks": {"type": "array", "items": {
        "type": "object", "properties": {"check": item}, "required": ["check"], "additionalProperties": False}}},
        "required": ["checks"], "additionalProperties": False}
    have = {}
    if AGREE_LOG.exists():
        have = {json.loads(l)["key"]: json.loads(l) for l in AGREE_LOG.read_text().splitlines()}
    out = {"gemma": {sid: check for sid, _, check in reqs}}
    for m in ("gpt", "claude"):
        r = have.get(f"agree|{m}") or call.generate(f"agree|{m}", m, prompt, AGREE_LOG, schema)
        checks = json.loads(r["response"])["checks"]
        out[m] = {sid: [(c["stat"], c["a"], c["b"], c["op"], c["x"]) for c in checks[i]["check"]
                        if 0 <= c["a"] < c["b"] <= 60] for i, (sid, _, _) in enumerate(reqs) if i < len(checks)}
    return out


def agreement_job(a):
    from . import heldout as H
    sym, i, cond, checks = a
    sid, text, _ = H.requests()[i]
    key = AGREE_CONDS[cond]
    if key is None:
        plan, kind = S.rule_time(text), "targets"
    else:
        m, k = key.split("|")
        resp = H.raw()[f"{m}|{sym}|{sid}|{k}"]["response"]
        plan, kind = (S.parse(resp)[0], "targets") if k == "steer" else (K.parse(resp)[0], "knobs")
    u = H.ref(sym)
    ps = H.runs(sym, kind, plan, (i, C.SYMBOLS.index(sym), 41))
    return [{"symbol": sym, "request": sid, "cond": cond, "writer": w,
             "sat": np.mean([H.satisfied(p, c[sid], u, False) for p in ps]) if c.get(sid) else np.nan}
            for w, c in checks.items()]


def agreement():
    from . import heldout as H
    checks = agreement_checklists()
    jobs = [(sym, i, c, checks) for sym in H.SYMS for i in range(len(H.requests())) for c in AGREE_CONDS]
    with ProcessPoolExecutor(48) as pool:
        d = pd.DataFrame([x for res in pool.map(agreement_job, jobs, chunksize=2) for x in res])
    OUT.mkdir(parents=True, exist_ok=True)
    d.to_csv(OUT / "agreement_runs.csv", index=False)
    t = d.pivot_table(index="cond", columns="writer", values="sat").loc[list(AGREE_CONDS)]
    w = d.pivot_table(index=["request", "symbol"], columns=["writer", "cond"], values="sat")
    lines = ["mean satisfaction (all items) by checklist writer:\n" + t.round(3).to_string()]
    for a_, b_ in (("gemma", "gpt"), ("gemma", "claude"), ("gpt", "claude")):
        x = d[d.writer == a_].set_index(["request", "symbol", "cond"])["sat"]
        y = d[d.writer == b_].set_index(["request", "symbol", "cond"])["sat"]
        lines.append(f"cell correlation {a_} vs {b_}: {x.corr(y):.3f}")
    # 기준이 얼마나 극단적인가: 실제 1분(테스트 칸, 60초 간격)이 각 항목을 만족하는 비율
    real = []
    for sym in H.SYMS:
        u = H.ref(sym)
        for date in C.TEST:
            g = load(sym, date)
            for lo, hi in C.SLOTS:
                for t in range(W.second(lo), W.second(hi) - 61, 60):
                    s0 = W.Start(sym, date, 0, t)
                    real.append((u, H.frame(s0, {k: g[k][t + 1:t + 61] for k in W.KEYS})))
    for w, c in checks.items():
        rates = [np.mean([(H.stat(p, n, a0, b0, u) <= x) if op == "<=" else (H.stat(p, n, a0, b0, u) >= x) for u, p in real[::5]])
                 for check in c.values() for n, a0, b0, op, x in check]
        rates = np.array(rates)
        lines.append(f"{w}: items {len(rates)}, real-minute pass rate median {np.median(rates):.3f}, items below 2% {np.mean(rates < 0.02):.2f}")
    (OUT / "agreement_summary.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    {"ablate": ablate, "realism": realism, "items": items, "agreement": agreement}[sys.argv[1]]()
