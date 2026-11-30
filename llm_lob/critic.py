"""렌더러 후보 고르기 심판 (발굴 구간). renderer.py 는 열세 번째 등록 동결 파일이라 고치지 않는다.

렌더러는 후보 16개 중 계획에 가장 가까운 것을 냈다. 여기서는 계획에 가까운 반 (8개) 중 심판이 가장 실제 같다고 본 것을 낸다.
심판 = 10초 조각 (seqdisc.local) CNN, 창고 날짜 실제 1분 (60초 간격) 대 같은 1분의 계획을 렌더러로 그린 것. 개발·테스트 날짜는 쓰지 않는다.

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.critic train
"""
from __future__ import annotations

import sys
from functools import lru_cache

import numpy as np
import torch

from . import config as C
from . import heldout as H
from . import renderer as R
from . import seqdisc as Q
from . import windows as W

PATH = R.DIR / "critic.pt"


def data():
    items = []
    for sym in C.SYMBOLS:
        for date in C.LIBRARY:
            a = R.arrays(sym, date)
            for lo, hi in C.SLOTS:
                for t0 in range(W.second(lo) + C.PAST_S, W.second(hi) - 61, 60):
                    items.append((W.Start(sym, date, 0, t0), R.frame_at(a, t0)))
    fake = R.render_many(items, C.SEED + 1, n=1, chunk=512)
    xs = [w for (s, p) in items for w in Q.local(Q.seq(p, H.ref(s.symbol)))]
    xf = [w for (s, _), q in zip(items, fake) for w in Q.local(Q.seq(q, H.ref(s.symbol)))]
    return np.array(xs + xf, np.float32), np.r_[np.zeros(len(xs)), np.ones(len(xf))]


class Net(torch.nn.Module):
    def __init__(self):
        super().__init__()
        self.conv = torch.nn.Sequential(torch.nn.Conv1d(6, 64, 3, padding=1), torch.nn.ReLU(), torch.nn.Conv1d(64, 64, 3, padding=1), torch.nn.ReLU())
        self.out = torch.nn.Linear(128, 1)

    def forward(self, x):
        h = self.conv(x.transpose(1, 2))
        return self.out(torch.cat([h.mean(2), h.amax(2)], 1)).squeeze(1)


def train(epochs=20):
    torch.manual_seed(C.SEED)
    x, y = data()
    mu, sd = x.reshape(-1, 6).mean(0), x.reshape(-1, 6).std(0) + 1e-6
    xt, yt = torch.tensor((x - mu) / sd).cuda(), torch.tensor(y, dtype=torch.float32).cuda()
    net = Net().cuda()
    opt = torch.optim.Adam(net.parameters(), 1e-3)
    g = torch.Generator(device="cuda").manual_seed(C.SEED)
    for _ in range(epochs):
        for idx in torch.randperm(len(yt), device="cuda", generator=g).split(1024):
            opt.zero_grad()
            torch.nn.functional.binary_cross_entropy_with_logits(net(xt[idx]), yt[idx]).backward()
            opt.step()
    with torch.no_grad():
        acc = np.mean([((net(xt[i]) > 0).float() == yt[i]).float().mean().item() for i in torch.arange(len(yt), device="cuda").split(65536)])
    print(f"critic train accuracy {acc:.3f}", flush=True)
    torch.save({"net": net.state_dict(), "mu": mu, "sd": sd}, PATH)


@lru_cache(maxsize=None)
def load():
    z = torch.load(PATH, map_location="cuda", weights_only=False)
    net = Net().cuda()
    net.load_state_dict(z["net"])
    net.eval()
    return net, z["mu"], z["sd"]


@torch.no_grad()
def score(paths, us):
    """경로마다 심판이 본 '렌더러 같음' 확률 (10초 조각 평균). 낮을수록 실제 같다."""
    net, mu, sd = load()
    x = np.array([w for p, u in zip(paths, us) for w in Q.local(Q.seq(p, u))], np.float32)
    pr = torch.sigmoid(net(torch.tensor((x - mu) / sd).cuda())).cpu().numpy()
    return pr.reshape(len(paths), 11).mean(1)


def render_many(items, seed, n=R.N_CAND, chunk=64):
    """renderer.render_many 와 같이 그리되, 계획에 가까운 반 중 심판이 가장 실제 같다고 본 것."""
    sc = np.load(R.DIR / "plan_scale.npy")
    out = []
    for c0 in range(0, len(items), chunk):
        part = items[c0:c0 + chunk]
        conds = []
        for s, p in part:
            u, a = H.ref(s.symbol), R.arrays(s.symbol, s.date)
            conds.append((C.SYMBOLS.index(s.symbol), R.plan(p, u), R.start_state(a, s.t0, u), a["mid"][s.t0], a["depth"][s.t0], u))
        toks = R.sample([c[0] for c in conds], [c[1] for c in conds], [c[2] for c in conds], n, seed + c0)
        rng = np.random.default_rng(seed + c0)
        for (si, want, _, m0, d0, u), tk in zip(conds, toks):
            qs = [R.decode(tok, si, m0, d0, rng) for tok in tk]
            dist = np.array([np.abs((R.plan(q, u) - want) / sc).sum() for q in qs])
            keep = np.argsort(dist, kind="stable")[:max(1, n // 2)]
            fake = score([qs[k] for k in keep], [u] * len(keep))
            out.append(qs[keep[int(np.argmin(fake))]])
    return out


if __name__ == "__main__":
    {"train": train}[sys.argv[1]]()
