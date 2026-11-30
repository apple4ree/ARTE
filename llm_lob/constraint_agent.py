"""조건 작성 에이전트 (발굴 구간). LLM 이 조건을 쓰면 가린 렌더러가 그리고, LLM 이 그 결과의 칸 요약을 같은 단위로 보고 조건을 고친다 (최대 2번).

열일곱 번째 등록에서 시나리오의 성패는 조건 작성자가 정했다 (규칙 5%, GPT 20%, Claude 27%). 렌더러가 조건을 덜 따른 곳을 LLM 이 보고 값을 더 밀면
나아지는지 본다. 앞서 경로 작성 에이전트에 렌더 결과를 보여 줬을 때는 나빠졌다 (writer5: 자기 해석으로 만족). 여기서는 조건만 고친다.
모든 요청을 차례 (round) 로 맞춰 돈다: 0차 조건 → 한꺼번에 렌더 → 1차 고침 → 렌더 → 2차 고침 → 렌더. 같은 실행에서 0·1·2차를 비교한다.

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.constraint_agent dev --model gpt --workers 16
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

from . import call
from . import config as C
from . import constraint as K2
from . import heldout as H
from . import renderer2 as R2
from . import writer as X

LOG = C.DATA / "constraint_agent" / "raw.jsonl"
OUT = C.REPORT / "constraint_agent"
ROUNDS = 2

SCHEMA = {"type": "object", "properties": {"constraints": K2.SCHEMA["properties"]["constraints"], "done": {"type": "boolean"}},
          "required": ["constraints", "done"], "additionalProperties": False}

REVISE = """

Your constraints were:
{constraints}

A model trained on this stock's real market generated the minute from them. What it produced, per 10-second block:
{table}

Compare this with the request. If the request is clearly visible in it, keep your constraints and set done to true.
If not, revise the constraints so that it becomes clearly visible: change values (for example push them further), add constraints on items or blocks
that went wrong, or remove constraints that the request does not need. Return the full revised list and set done to false."""


def table(p, u):
    pl = R2.plan9(p, u)
    head = "block   " + " | ".join(K2.FEATURES)
    rows = [f"{a * 10}-{a * 10 + 10}s: " + " | ".join(f"{K2.from_plan(pl[a, k], k):.2f}" for k in range(len(K2.FEATURES))) for a in range(6)]
    return head + "\n" + "\n".join(rows)


def as_text(response):
    try:
        return json.dumps(json.loads(response)["constraints"])
    except Exception:
        return "[]"


def raw():
    out = {}
    if LOG.exists():
        for line in LOG.read_text().splitlines():
            r = json.loads(line)
            if r["response"] is not None:
                out[r["key"]] = r
    return out


def run(model, workers, reqs, starts, absent, tag, initial=None, log=None):
    """reqs = [(id, text, checks)], starts = [Start]. 차례마다 (요청, 시작점) 행: 패널·완전 만족·조건.
    initial: {(요청, 종목, t0): 0차 응답} 이면 0차는 부르지 않고 그 응답을 쓴다. log: 기록 파일 (기본 LOG)."""
    global LOG
    LOG = log or LOG
    have = raw()
    LOG.parent.mkdir(parents=True, exist_ok=True)
    call.SYSTEM = K2.SYSTEM
    K2.VERSION = 2
    for s in {s.symbol: s for s in starts}.values():
        K2.ranges(s.symbol)
    pairs = [(i, sc, s) for i, sc in enumerate(reqs) for s in starts]
    resp = [None] * len(pairs)
    done = [False] * len(pairs)
    paths = [None] * len(pairs)
    rows = []
    R2.GUIDE = 2.0
    for rnd in range(ROUNDS + 1):
        def one(k):
            i, sc, s = pairs[k]
            if rnd > 0 and done[k]:
                return resp[k]
            if rnd == 0 and initial is not None:
                return initial[(sc[0], s.symbol, s.t0)]
            key = f"cagent|{model}|{tag}|{s.symbol}|{s.date}|{s.t0}|{i}|{rnd}"
            base = K2.prompt(s, sc[1])
            prompt = base if rnd == 0 else base + REVISE.format(constraints=as_text(resp[k]), table=table(paths[k], H.ref(s.symbol)))
            r = have.get(key) or call.generate(key, model, prompt, LOG, K2.SCHEMA if rnd == 0 else SCHEMA)
            return r["response"]

        with ThreadPoolExecutor(workers) as pool:
            new = list(pool.map(one, range(len(pairs))))
        for k, r in enumerate(new):
            if rnd > 0 and not done[k]:
                try:
                    done[k] = bool(json.loads(r).get("done"))
                except Exception:
                    pass
            resp[k] = r
        items = [(s,) + K2.parse(resp[k]) for k, (i, sc, s) in enumerate(pairs)]
        paths = R2.render_many(items, C.SEED)
        for k, ((i, sc, s), (_, pl, mk), p) in enumerate(zip(pairs, items, paths)):
            u = H.ref(s.symbol)
            sat = {w: H.satisfied(p, sc[2][w], u, False) for w in sc[2]}
            ab = absent(sc[0], s.symbol)
            rows.append({"round": rnd, "request": sc[0], "symbol": s.symbol, "t0": s.t0, "done": done[k], "n_constraints": int(mk.sum()),
                         "panel": np.mean(list(sat.values())), **{f"absent_{w}": float(ab[w]) for w in sc[2]},
                         **{f"full_{w}": float(sat[w] == 1) for w in sc[2]}})
        print(f"round {rnd} done", flush=True)
    d = pd.DataFrame(rows)
    OUT.mkdir(parents=True, exist_ok=True)
    d.to_csv(OUT / f"agent_{tag}_{model}.csv", index=False)
    (OUT / f"responses_{tag}_{model}.json").write_text(json.dumps({"final": resp}))
    ws = list(reqs[0][2])
    summ = d.groupby("round").apply(lambda g: pd.Series({
        "panel": g["panel"].mean(), "novel_one": np.mean([g.loc[g[f"absent_{w}"] == 1, f"full_{w}"].mean() for w in ws]),
        "constraints": g["n_constraints"].mean(), "done_share": g["done"].mean()}), include_groups=False)
    summ.to_csv(OUT / f"agent_{tag}_{model}_summary.csv")
    print(summ.round(3).to_string())
    return d


def dev(model, workers):
    ab = pd.read_csv(C.REPORT / "texture2" / "texture2_dev_runs.csv").query("kind == 'writer'").drop_duplicates(["request", "symbol"]) \
        .set_index(["request", "symbol"])
    absent = lambda sid, sym: {w: bool(ab.loc[(sid, sym), f"absent_{w}"]) for w in ("gemma", "gpt", "claude")}
    run(model, workers, X.requests(), [s for sym in X.SYMS for s in X.starts(sym)], absent, "dev")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=("dev",))
    parser.add_argument("--model", choices=("gpt", "claude"), default="gpt")
    parser.add_argument("--workers", type=int, default=16)
    a = parser.parse_args()
    dev(a.model, a.workers)
