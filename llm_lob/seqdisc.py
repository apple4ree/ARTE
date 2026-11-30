"""원 시계열 판별기: 손으로 고른 특징 대신 60초 원 시계열 전체를 보는 작은 1차원 CNN.

손 특징 판별기는 특징을 새로 고를 때마다 다른 구멍이 나왔다 (열두 번째 등록 side_flip). 여기서는 초마다
(중간가 변화 틱, 스프레드 − 그 분 중앙값, log 잔량 − 그 분 중앙값, log1p(매수 / 그 분 평균 체결량), log1p(매도 / …),
잔량 불균형 − 그 분 평균) 6채널 × 60초를
그대로 넣고, 합성곱 두 층 + 평균·최대 풀링 + 종목 표시로 실제 대 생성을 가린다. 섞은 5겹 교차검증 밖 점수로 AUC.
CPU, 시드 고정 (같은 입력이면 같은 점수).
"""
from __future__ import annotations

import numpy as np
import torch
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import StratifiedKFold

from . import config as C
from . import heldout as H
from . import windows as W
from .grid import load

EPOCHS = 40
BATCH = 256


def seq(p, u):
    """채점용 경로 → (60, 6). 수준은 그 1분 안에서 뺀다 (판별기는 수준이 아니라 초 단위 질감을 본다; 수준은 요청이 정한다)."""
    vol = p["buy"] + p["sell"]
    unit = vol.mean() + u["vol"] / 100
    ld = np.log(np.maximum(p["depth"], 1e-9))
    return np.stack([np.clip(np.diff(p["mid"]), -10, 10), np.clip(p["spread"] - np.median(p["spread"]), -10, 10), ld - np.median(ld),
                     np.log1p(p["buy"] / unit), np.log1p(p["sell"] / unit), p["imb"] - p["imb"].mean()], 1).astype(np.float32)


def real_seqs(symbol, dates, step=60):
    u = H.ref(symbol)
    out = []
    for date in dates:
        g = load(symbol, date)
        for slot, (lo, hi) in enumerate(C.SLOTS):
            for t in range(W.second(lo) + C.PAST_S, W.second(hi) - 61, step):
                s = W.Start(symbol, date, slot, t)
                out.append(seq(H.frame(s, {k: g[k][t + 1:t + 61] for k in W.KEYS}), u))
    return out


class Net(torch.nn.Module):
    def __init__(self, n_sym):
        super().__init__()
        self.conv = torch.nn.Sequential(torch.nn.Conv1d(6, 32, 5, padding=2), torch.nn.ReLU(),
                                        torch.nn.Conv1d(32, 32, 5, padding=2), torch.nn.ReLU())
        self.out = torch.nn.Linear(64 + n_sym, 1)

    def forward(self, x, s):
        h = self.conv(x.transpose(1, 2))
        return self.out(torch.cat([h.mean(2), h.amax(2), s], 1)).squeeze(1)


def fit_predict(xtr, str_, ytr, xte, ste, seed):
    torch.manual_seed(seed)
    mu, sd = xtr.reshape(-1, 6).mean(0), xtr.reshape(-1, 6).std(0) + 1e-6
    xtr, xte = torch.tensor((xtr - mu) / sd), torch.tensor((xte - mu) / sd)
    str_, ste, y = torch.tensor(str_), torch.tensor(ste), torch.tensor(ytr, dtype=torch.float32)
    net = Net(str_.shape[1])
    opt = torch.optim.Adam(net.parameters(), 1e-3)
    loss = torch.nn.BCEWithLogitsLoss(pos_weight=((y == 0).sum() / (y == 1).sum().clamp(min=1)).float())
    g = torch.Generator().manual_seed(seed)
    for _ in range(EPOCHS):
        for idx in torch.randperm(len(y), generator=g).split(BATCH):
            opt.zero_grad()
            loss(net(xtr[idx], str_[idx]), y[idx]).backward()
            opt.step()
    with torch.no_grad():
        return torch.sigmoid(net(xte, ste)).numpy()


def oof(gen, gen_sym, real, real_sym, symbols):
    """gen·real = (60, 6) 배열 목록, *_sym = 종목. 돌려주는 값: (생성 점수, 실제 점수) — 섞은 5겹 교차검증 밖."""
    torch.set_num_threads(8)
    torch.use_deterministic_algorithms(True)
    x = np.stack(list(real) + list(gen))
    s = np.array([[float(a == b) for b in symbols] for a in list(real_sym) + list(gen_sym)], np.float32)
    y = np.r_[np.zeros(len(real)), np.ones(len(gen))]
    pr = np.zeros(len(y))
    for k, (tr, te) in enumerate(StratifiedKFold(5, shuffle=True, random_state=0).split(x, y)):
        pr[te] = fit_predict(x[tr], s[tr], y[tr], x[te], s[te], C.SEED + k)
    return pr[len(real):], pr[:len(real)]


def auc(sg, sr):
    return roc_auc_score(np.r_[np.zeros(len(sr)), np.ones(len(sg))], np.r_[sr, sg])


def local(x):
    """(60, 6) → 5초 간격 10초 조각 11개, 조각 안에서 수준·기울기를 뺀다 (가격 변화는 조각 평균을, 나머지는 조각 중앙값·평균을 뺌).
    조각이 칸 경계를 걸치므로 이어붙인 자리도 본다. 판별 대상은 그 분이 담은 내용이 아니라 국소 질감."""
    out = []
    for a in range(0, 51, 5):
        w = x[a:a + 10].copy()
        w[:, 0] -= w[:, 0].mean()
        w[:, 1] -= np.median(w[:, 1])
        w[:, 2] -= np.median(w[:, 2])
        v = np.expm1(w[:, 3]) + np.expm1(w[:, 4])
        w[:, 3], w[:, 4] = np.log1p(np.expm1(w[:, 3]) / (v.mean() + 1e-3)), np.log1p(np.expm1(w[:, 4]) / (v.mean() + 1e-3))
        w[:, 5] -= w[:, 5].mean()
        out.append(w)
    return out


def oof_local(gen, gen_sym, real, real_sym, symbols):
    """국소 질감 판별기: 10초 조각 단위로 학습·점수, 같은 1분의 조각은 같은 겹에 (묶음 5겹). 1분 점수 = 조각 점수 평균."""
    from sklearn.model_selection import StratifiedGroupKFold
    torch.set_num_threads(8)
    torch.use_deterministic_algorithms(True)
    items = list(real) + list(gen)
    syms = list(real_sym) + list(gen_sym)
    x = np.stack([w for it in items for w in local(it)])
    grp = np.repeat(np.arange(len(items)), 11)
    s = np.array([[float(syms[g] == b) for b in symbols] for g in grp], np.float32)
    y = np.repeat(np.r_[np.zeros(len(real)), np.ones(len(gen))], 11)
    pr = np.zeros(len(y))
    for k, (tr, te) in enumerate(StratifiedGroupKFold(5, shuffle=True, random_state=0).split(x, y, grp)):
        pr[te] = fit_predict(x[tr], s[tr], y[tr], x[te], s[te], C.SEED + k)
    per = pr.reshape(-1, 11).mean(1)
    return per[len(real):], per[:len(real)]


CONTENT = ("move", "range", "vol", "depth", "spread", "sellshare")


def content(p, u):
    """10초 칸 6개 × (순움직임, 출렁임, 체결량, 잔량, 스프레드, 매도 비율): 그 분이 담은 내용."""
    from . import control as K
    return np.array([K.stat(p, n, a, a + 10, u) for a in range(0, 60, 10) for n in CONTENT], np.float32)
