"""가린 계획 렌더러 (발굴 구간). renderer.py 는 열세·열네 번째 등록 동결 파일이라 고치지 않는다.

렌더러는 작성자 경로의 요약 (칸 6개 × 8항목) 전부를 따라 그려, 요청과 상관없는 부분의 이상함까지 옮겼다 (1분 전체 판별 0.97).
여기서는 학습 때 계획 항목을 무작위로 가린다 (가림 비율 r ~ 균등(0, 1), 항목마다 확률 r 로 가림, 10% 는 전부 가림).
계획 = renderer.plan 8항목 + 칸마다 체결 있는 초 비율 (첫 판 8항목에서 "활발한 거래" 요청이 이 항목을 못 정해 실패했다).
입력 = (값, 가림 표시) 18개. 후보 64개. 생성 때 조건 (요청이 요구하는 칸·항목) 만 주고 나머지는 모델이 실제 분포에서 채운다.
후보 N 개 중 주어진 조건에 가장 가까운 것을 고른다 (조건 없는 항목은 거리에 넣지 않음).

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.renderer2 train
"""
from __future__ import annotations

import sys
from functools import lru_cache

import numpy as np
import torch

from . import config as C
from . import heldout as H
from . import renderer as R

DIR = R.DIR / "masked9"        # 첫 판 (8항목) 은 masked8/
EPOCHS = 12
NP = R.N_PLAN + 1              # renderer.plan 8항목 + 체결 있는 초 비율 (칸마다)


def plan9(p, u):
    """renderer.plan + 칸마다 체결 있는 초 비율."""
    v = p["buy"] + p["sell"]
    return np.concatenate([R.plan(p, u), np.array([[np.mean(v[a:a + 10] > 0)] for a in range(0, 60, 10)], np.float32)], 1)


def build9():
    sym, P, S, T, Rv = R.build()
    share = ((T[:, :, 2] > 0) | (T[:, :, 3] > 0)).reshape(len(T), 6, 10).mean(2)[:, :, None].astype(np.float32)
    return sym, np.concatenate([P, share], 2), S, T, Rv


def masked_input(P, mask):
    """P (B, 6, NP), mask (B, 6, NP) 참 = 주어진 조건 → (B, 6, 2 NP)."""
    return np.concatenate([np.where(mask, P, 0.0), mask.astype(np.float32)], -1).astype(np.float32)


def net():
    n = R.Net()
    n.plan = torch.nn.Linear(2 * NP, R.D)
    return n


def random_mask(rng, B):
    r = rng.random((B, 1, 1))
    m = rng.random((B, 6, NP)) < 1 - r                  # 항목마다 확률 1 − r 로 보임
    m[rng.random(B) < 0.1] = False                           # 10% 는 전부 가림 (조건 없음)
    return m


def train(epochs=EPOCHS):
    torch.manual_seed(C.SEED)
    sym, P, S, T, Rv = build9()
    rng = np.random.default_rng(C.SEED)
    hold = np.isin(np.arange(len(sym)), rng.choice(len(sym), len(sym) // 20, replace=False))
    dev = "cuda"
    sc = P.reshape(-1, NP).std(0) + 1e-6
    Pn = P / sc                                              # 항목 크기 맞춤 (가림 0 과 섞이므로)
    sym_, S_, T_ = torch.tensor(sym).to(dev), torch.tensor(S).to(dev), torch.tensor(T.reshape(len(T), -1)).to(dev)
    model = net().to(dev)
    opt = torch.optim.AdamW(model.parameters(), 3e-4, weight_decay=0.01)
    tr, va = np.flatnonzero(~hold), np.flatnonzero(hold)
    steps = epochs * (len(tr) // 256)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, 1e-3, total_steps=steps)
    vmask = random_mask(np.random.default_rng(C.SEED + 7), len(va))
    for ep in range(epochs):
        model.train()
        for b in np.array_split(rng.permutation(tr), len(tr) // 256):
            pl = torch.tensor(masked_input(Pn[b], random_mask(rng, len(b)))).to(dev)
            bt = torch.tensor(b, device=dev)
            opt.zero_grad()
            loss = R.loss_fn(model, sym_[bt], pl, S_[bt], T_[bt])
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            sched.step()
        model.eval()
        with torch.no_grad():
            vl = np.mean([R.loss_fn(model, sym_[torch.tensor(b, device=dev)], torch.tensor(masked_input(Pn[b], vmask[k])).to(dev),
                                    S_[torch.tensor(b, device=dev)], T_[torch.tensor(b, device=dev)]).item()
                          for b, k in zip(np.array_split(va, len(va) // 512), np.array_split(np.arange(len(va)), len(va) // 512))])
        print(f"epoch {ep} train {loss.item():.4f} valid {vl:.4f}", flush=True)
    DIR.mkdir(parents=True, exist_ok=True)
    torch.save(model.state_dict(), DIR / "model.pt")
    np.save(DIR / "plan_scale.npy", sc)


@lru_cache(maxsize=None)
def load():
    m = net().cuda()
    m.load_state_dict(torch.load(DIR / "model.pt", map_location="cuda"))
    m.eval()
    return m, np.load(DIR / "plan_scale.npy")


GUIDE = 1.0   # 안내 세기 γ: 로짓 = 전부 가림 + γ (조건 − 전부 가림). 1 이면 안내 없음


@torch.no_grad()
def sample(syms, plans, starts, n, seed, device="cuda"):
    """renderer.sample 과 같고, GUIDE ≠ 1 이면 '전부 가림' 입력을 무조건 쪽으로 쓴다."""
    model, _ = load()
    g = torch.Generator(device=device).manual_seed(int(seed))
    B = len(syms)
    s = torch.tensor(np.repeat(syms, n), device=device)
    pl = torch.tensor(np.repeat(np.asarray(plans, np.float32), n, 0), device=device)
    st = torch.tensor(np.repeat(np.asarray(starts, np.float32), n, 0), device=device)
    null = torch.zeros_like(pl)
    tok = torch.zeros(B * n, 0, dtype=torch.long, device=device)
    for k in range(360):
        logit = model.head[k % 6](model(s, pl, st, tok)[:, -1]).float()
        if GUIDE != 1.0:
            base = model.head[k % 6](model(s, null, st, tok)[:, -1]).float()
            logit = base + GUIDE * (logit - base)
        tok = torch.cat([tok, torch.multinomial(torch.softmax(logit, -1), 1, generator=g)], 1)
    return tok.view(B, n, 60, 6).cpu().numpy()


def render_many(items, seed, n=64, chunk=16):
    """items = [(Start, plan (6, NP), mask (6, NP))]. 조건만 따라 n 개를 만들고, 조건 항목에서 가장 가까운 것."""
    _, sc = load()
    out = []
    for c0 in range(0, len(items), chunk):
        part = items[c0:c0 + chunk]
        conds = []
        for s, pl, mk in part:
            u, a = H.ref(s.symbol), R.arrays(s.symbol, s.date)
            conds.append((C.SYMBOLS.index(s.symbol), masked_input((pl / sc)[None], mk[None])[0], R.start_state(a, s.t0, u),
                          a["mid"][s.t0], a["depth"][s.t0], u, pl, mk))
        toks = sample([c[0] for c in conds], [c[1] for c in conds], [c[2] for c in conds], n, seed + c0)
        rng = np.random.default_rng(seed + c0)
        for (si, _, _, m0, d0, u, pl, mk), tk in zip(conds, toks):
            qs = [R.decode(tok, si, m0, d0, rng) for tok in tk]
            dist = np.array([(np.abs((plan9(q, u) - pl) / sc) * mk).sum() for q in qs])
            out.append(qs[int(np.argmin(dist))])
    return out


if __name__ == "__main__":
    {"train": train}[sys.argv[1]]()
