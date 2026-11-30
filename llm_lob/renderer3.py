"""가린 계획 렌더러 v3: 창고 + 개발 날짜 (10일) 로 학습, 크기 둘 (발굴). renderer2.py 는 열다섯 번째 등록 동결 파일이라 고치지 않는다.

열다섯 번째 등록 보조 분석에서 남은 시장다움 차이는 렌더러 쪽이었다 (같은 렌더러에 조종 경로를 넣어도 국소·분·내용 0.86·0.89·0.73).
렌더러는 창고 5일로만 학습했다. 여기서는 개발 날짜 5일을 더하고 (테스트 날짜는 쓰지 않음), 크기 둘을 학습해 떼어 둔 5% 검증 손실로 고른다.

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.renderer3 train base     (폭 256, 6층, 8헤드)
    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.renderer3 train big      (폭 384, 8층, 8헤드)
"""
from __future__ import annotations

import json
import sys
from functools import lru_cache

import numpy as np
import torch

from . import config as C
from . import heldout as H
from . import renderer as R
from . import renderer2 as R2

SIZES = {"base": (256, 6, 8), "big": (384, 8, 8)}
DATES = C.LIBRARY + C.DEV       # 개발 날짜 격자는 NVDA·MSFT 만 있다 (나머지 종목은 창고 5일)
EPOCHS = 12


def build10():
    from concurrent.futures import ProcessPoolExecutor
    from .grid import load
    jobs = []
    for s_ in C.SYMBOLS:
        for d_ in DATES:
            try:
                load(s_, d_)
                jobs.append((s_, d_))
            except FileNotFoundError:
                pass
    with ProcessPoolExecutor(30) as pool:
        res = list(pool.map(R.day_samples, jobs))
    sym = np.concatenate([np.full(len(r[1]), C.SYMBOLS.index(r[0])) for r in res])
    P, S, T, Rv = (np.concatenate([r[k] for r in res]) for k in (1, 2, 3, 4))
    share = ((T[:, :, 2] > 0) | (T[:, :, 3] > 0)).reshape(len(T), 6, 10).mean(2)[:, :, None].astype(np.float32)
    return sym, np.concatenate([P, share], 2), S, T, Rv


def set_dims(size):
    R.D, R.LAYERS, R.HEADS = SIZES[size]


def train(size, epochs=EPOCHS):
    set_dims(size)
    out = R.DIR / f"masked10_{size}"
    torch.manual_seed(C.SEED)
    sym, P, S, T, Rv = build10()
    rng = np.random.default_rng(C.SEED)
    hold = np.isin(np.arange(len(sym)), rng.choice(len(sym), len(sym) // 20, replace=False))
    dev = "cuda"
    sc = P.reshape(-1, R2.NP).std(0) + 1e-6
    Pn = P / sc
    sym_, S_, T_ = torch.tensor(sym).to(dev), torch.tensor(S).to(dev), torch.tensor(T.reshape(len(T), -1)).to(dev)
    model = R2.net().to(dev)
    opt = torch.optim.AdamW(model.parameters(), 3e-4, weight_decay=0.01)
    tr, va = np.flatnonzero(~hold), np.flatnonzero(hold)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, 1e-3, total_steps=epochs * (len(tr) // 256))
    vmask = R2.random_mask(np.random.default_rng(C.SEED + 7), len(va))
    vl = np.nan
    for ep in range(epochs):
        model.train()
        for b in np.array_split(rng.permutation(tr), len(tr) // 256):
            pl = torch.tensor(R2.masked_input(Pn[b], R2.random_mask(rng, len(b)))).to(dev)
            bt = torch.tensor(b, device=dev)
            opt.zero_grad()
            loss = R.loss_fn(model, sym_[bt], pl, S_[bt], T_[bt])
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            sched.step()
        model.eval()
        with torch.no_grad():
            vl = np.mean([R.loss_fn(model, sym_[torch.tensor(b, device=dev)], torch.tensor(R2.masked_input(Pn[b], vmask[k])).to(dev),
                                    S_[torch.tensor(b, device=dev)], T_[torch.tensor(b, device=dev)]).item()
                          for b, k in zip(np.array_split(va, len(va) // 512), np.array_split(np.arange(len(va)), len(va) // 512))])
        print(f"{size} epoch {ep} train {loss.item():.4f} valid {vl:.4f}", flush=True)
    out.mkdir(parents=True, exist_ok=True)
    torch.save(model.state_dict(), out / "model.pt")
    np.save(out / "plan_scale.npy", sc)
    (out / "config.json").write_text(json.dumps({"size": size, "dims": SIZES[size], "samples": int(len(sym)), "epochs": epochs, "valid": float(vl)}))


@lru_cache(maxsize=None)
def load(size):
    set_dims(size)
    out = R.DIR / f"masked10_{size}"
    m = R2.net().cuda()
    m.load_state_dict(torch.load(out / "model.pt", map_location="cuda"))
    m.eval()
    return m, np.load(out / "plan_scale.npy")


def render_many(items, seed, size, n=64, chunk=16):
    """renderer2.render_many 와 같고 (안내 GUIDE, 후보 n, 조건 항목 거리로 고름), 가중치만 v3.
    renderer.Net.forward 가 전역 D 를 읽으므로 부를 때마다 크기를 맞춘다."""
    set_dims(size)
    model, sc = load(size)
    keep_load = R2.load
    R2.load = lambda: (model, sc)
    try:
        return R2.render_many(items, seed, n=n, chunk=chunk)
    finally:
        R2.load = keep_load


if __name__ == "__main__":
    {"train": lambda: train(sys.argv[2])}[sys.argv[1]]()
