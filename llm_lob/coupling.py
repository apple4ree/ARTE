"""질감이 시장다움을 잃는 곳 (탐색, 원고 진단 표). 실제 1분의 계획을 그대로 두고 초 단위만 바꿔, 국소 판별기 (seqdisc.oof_local) 로 잰다.

계획 = 테스트 날짜 앞 4일, NVDA·MSFT, 정규장 칸, 300초 간격 실제 1분 (432개). 판별기 실제 = 개발 날짜 실제 1분.
- real: 그대로 (실제 대 실제 바닥)
- channel: 채널별로 빌린 질감 (texture3.apply8 exact)
- only_{price, volume, depth, spread, imb}: 그 채널만 channel 질감으로, 나머지는 실제 그대로
- joint: 모든 채널을 한 실제 10초에서 함께 빌림 (texture3.apply_joint, 수준만 맞춤)
- renderer: 학습형 렌더러 (열세 번째 등록 가중치) 가 같은 계획을 다시 그림

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.coupling
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

from . import config as C
from . import heldout as H
from . import renderer as R
from . import seqdisc as Q
from . import texture3 as T3
from . import windows as W

SYMS = ("NVDA", "MSFT")
GROUPS = {"price": ("mid",), "volume": ("buy", "sell"), "depth": ("depth",), "spread": ("spread",), "imb": ("imb",)}
OUT = C.REPORT / "coupling"


def plans():
    out = []
    for sym in SYMS:
        for date in C.TEST[:4]:
            a = R.arrays(sym, date)
            for lo, hi in C.SLOTS:
                for t0 in range(W.second(lo) + 30, W.second(hi) - 61, 300):
                    out.append((W.Start(sym, date, 0, t0), R.frame_at(a, t0)))
    return out


def cpu(item):
    s, p = item
    u = H.ref(s.symbol)
    q = T3.apply8(s, p, np.random.default_rng(s.t0), exact=True)
    row = {"real": Q.seq(p, u), "channel": Q.seq(q, u),
           "joint": Q.seq(T3.apply_joint(s, p, np.random.default_rng(s.t0)), u)}
    for name, keys in GROUPS.items():
        r = {k: v.copy() for k, v in p.items()}
        for k in keys:
            r[k] = q[k]
        row[f"only_{name}"] = Q.seq(r, u)
    return row


def main():
    items = plans()
    rendered = R.render_many(items, C.SEED)
    with ProcessPoolExecutor(16) as pool:
        rows = list(pool.map(cpu, items, chunksize=8))
        reals = list(pool.map(Q.real_seqs, SYMS, [C.DEV] * len(SYMS)))
    for row, (s, _), q in zip(rows, items, rendered):
        row["renderer"] = Q.seq(q, H.ref(s.symbol))
    real = [x for r in reals for x in r]
    rs = [s for s, r in zip(SYMS, reals) for _ in r]
    gs = [s.symbol for s, _ in items]
    out = []
    for kind in ["real", "channel"] + [f"only_{g}" for g in GROUPS] + ["joint", "renderer"]:
        out.append({"kind": kind, "n": len(items), "auc_local": Q.auc(*Q.oof_local([r[kind] for r in rows], gs, real, rs, SYMS))})
        print(out[-1], flush=True)
    OUT.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(out).to_csv(OUT / "coupling_summary.csv", index=False)


if __name__ == "__main__":
    main()
