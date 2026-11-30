"""열여덟 번째 사전등록: 조건 작성 에이전트가 렌더 결과를 보고 조건을 고치면 나아지나 (열일곱 번째 등록의 요청·시작점·0차 조건 위에서).

0차 = 열일곱 번째 등록의 GPT·Claude 조건 (그대로, 같은 렌더러·시드라 열일곱 번째 등록 경로와 같다). 1·2차 = constraint_agent 의 고침 (최대 2번,
LLM 이 done 이면 멈춤). 렌더러 = renderer2 (안내 2, 후보 64, 시드 0). 판정은 0차 대 2차.

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.revise_test run --model gpt --workers 16     (claude 6)
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.revise_test score
"""
from __future__ import annotations

import argparse
import json

import numpy as np
import pandas as pd

from . import config as C
from . import constraint_agent as CA
from . import constraint_test as CT
from . import control as K

LOG = C.DATA / "revise_test" / "raw.jsonl"
OUT = C.REPORT / "revise_test"
TAG = "final8"
WRITERS = ("gemma", "qwen", "claude")


def run(model, workers):
    reqs = CT.requests()
    starts_ = [s for sym in C.SYMBOLS for s in CT.starts(sym)]
    counts = pd.read_csv(CT.OUT / "history_counts.csv").set_index(["request", "symbol", "writer"])["real_full"]
    absent = lambda sid, sym: {w: counts[(sid, sym, w)] == 0 for w in WRITERS}
    initial = {(e["request"], e["symbol"], e["t0"]): e["response"] for e in map(json.loads, (CT.OUT / f"constraints_{model}.jsonl").read_text().splitlines())}
    LOG.parent.mkdir(parents=True, exist_ok=True)
    CA.run(model, workers, reqs, starts_, absent, TAG, initial=initial, log=LOG)


def tests(d):
    """0차 대 2차: 패널 ((요청, 종목) 평균 차이) 과 부재 칸 완전 만족 ((요청, 종목, 기준표) 칸 차이), 요청 평균으로 모아 부호 뒤집기 양측."""
    a, b = d[d["round"] == 0].reset_index(drop=True), d[d["round"] == 2].reset_index(drop=True)
    out = {}
    pan = (b["panel"] - a["panel"]).groupby([a["request"], a["symbol"]]).mean().rename("d").reset_index()
    est, lo, hi = K.boot(pan["d"], pan["request"])
    out["panel"] = (est, lo, hi, K.signflip(pan.groupby("request")["d"].mean()))
    rows = []
    for w in WRITERS:
        m = a[f"absent_{w}"] == 1
        diff = (b.loc[m, f"full_{w}"] - a.loc[m, f"full_{w}"]).groupby([a.loc[m, "request"], a.loc[m, "symbol"]]).mean()
        rows.append(diff.rename("d").reset_index())
    cell = pd.concat(rows)
    est, lo, hi = K.boot(cell["d"], cell["request"])
    out["novel"] = (est, lo, hi, K.signflip(cell.groupby("request")["d"].mean()))
    return out


def score():
    """J1·J2 패널 2차 − 0차 (GPT, Claude), J3·J4 부재 칸 완전 만족 2차 − 0차 (GPT, Claude). Holm 4개, α = 0.05."""
    rows, summ = [], []
    for k, (measure, model) in enumerate([(m, x) for m in ("panel", "novel") for x in ("gpt", "claude")]):
        d = pd.read_csv(CA.OUT / f"agent_{TAG}_{model}.csv")
        est, lo, hi, p = tests(d)[measure]
        rows.append({"test": f"J{k + 1}", "model": model, "measure": measure, "est": est, "lo": lo, "hi": hi, "p": p})
    for model in ("gpt", "claude"):
        d = pd.read_csv(CA.OUT / f"agent_{TAG}_{model}.csv")
        for rnd, g in d.groupby("round"):
            summ.append({"model": model, "round": rnd, "panel": g["panel"].mean(),
                         "novel_one": np.mean([g.loc[g[f"absent_{w}"] == 1, f"full_{w}"].mean() for w in WRITERS]),
                         "constraints": g["n_constraints"].mean(), "done_share": g["done"].mean()})
    t = pd.DataFrame(rows)
    order = np.argsort(t["p"].to_numpy())
    holm, run_ = np.empty(len(t)), 0.0
    for k, idx in enumerate(order):
        run_ = max(run_, min(1.0, (len(t) - k) * t["p"].iloc[idx]))
        holm[idx] = run_
    t["holm"] = holm
    t["verdict"] = ["검출 (" + ("+" if e > 0 else "−") + ")" if h < 0.05 else "검출 못 함" for e, h in zip(t["est"], t["holm"])]
    OUT.mkdir(parents=True, exist_ok=True)
    t.to_csv(OUT / "revise_confirm.csv", index=False)
    pd.DataFrame(summ).to_csv(OUT / "revise_summary.csv", index=False)
    print(pd.DataFrame(summ).round(3).to_string())
    print(t.round(4).to_string())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=("run", "score"))
    parser.add_argument("--model", choices=("gpt", "claude"), default="gpt")
    parser.add_argument("--workers", type=int, default=16)
    a = parser.parse_args()
    run(a.model, a.workers) if a.what == "run" else score()
