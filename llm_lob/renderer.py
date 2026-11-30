"""학습형 렌더러 (발굴 구간): 거친 계획 → 초 단위 6채널. 과거에서 빌리지 않고 초 단위 채널 사이 결합 규칙을 배운다.

빌리는 질감은 채널을 따로 빌리면 초 단위 결합이 깨지고 (국소 판별 ~1.0), 함께 빌리면 과거에 없는 조합을 못 만든다 (새로움 3~6%).
여기서는 창고 날짜 실제 1분 (5초 간격) 에서 (계획, 초 단위 경로) 쌍을 만들어 조건부 생성 모델을 학습한다.
- 계획 = 10초 칸 6개 × (순움직임, 출렁임, log1p 매수, log1p 매도 (보통 10초 체결량 단위), log 잔량 중앙값 (보통 잔량 단위),
  평균 스프레드, 평균 불균형, 가격 바뀐 초 비율) + 시작 상태 (스프레드, log 잔량, 불균형) + 종목.
- 분류기 없는 안내 (CFG): 학습 때 P_DROP 비율로 계획을 빈 계획으로, 생성 때 GUIDE 배로 계획 쪽으로 민다 (드문 계획을 덜 평범하게).
- 경로 = 초마다 6토큰 (중간가 변화 반 틱, 스프레드 틱, 매수 구간, 매도 구간, 잔량 변화 구간, 불균형 구간), 360토큰을 차례로.
  구간 토큰은 풀 때 같은 종목·같은 구간의 실제 값 하나를 뽑는다 (정수 체결량 같은 결이 실제 그대로).
- 모델 = 인과 트랜스포머 (조건 토큰 7개 + 경로 토큰). 생성 = 후보 N 개 중 계획에 가장 가까운 것 (고치지 않음).

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.renderer train
"""
from __future__ import annotations

import sys
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache

import numpy as np
import torch

from . import config as C
from . import heldout as H
from . import windows as W
from .grid import load

DIR = C.DATA / "renderer"
STEP = 5
N_PLAN = 8
P_DROP = 0.1                              # 학습 때 계획을 빈 계획으로 바꾸는 비율 (분류기 없는 안내, CFG)
GUIDE = 1.0                               # 생성 때 안내 세기 γ: 로짓 = 빈 계획 + γ (계획 − 빈 계획). 1 이면 안내 없음
VOCAB = (61, 20, 17, 17, 31, 20)          # 중간가 변화, 스프레드, 매수, 매도, 잔량 변화, 불균형
D, LAYERS, HEADS = 256, 6, 8
EPOCHS = 12
N_CAND = 16


def arrays(symbol, date):
    g = load(symbol, date)
    bq, aq = g["bid_q"].sum(1).astype(float), g["ask_q"].sum(1).astype(float)
    return {"mid": (g["bid_px"][:, 0] + g["ask_px"][:, 0]) / 2, "spread": (g["ask_px"][:, 0] - g["bid_px"][:, 0]).astype(float),
            "depth": bq + aq, "imb": (bq - aq) / np.maximum(bq + aq, 1e-9), "buy": g["buy"].astype(float), "sell": g["sell"].astype(float)}


def frame_at(a, t0):
    """t0 다음 60초를 채점용 경로로 (heldout.frame 과 같은 키)."""
    sl = slice(t0 + 1, t0 + 61)
    return {"mid": a["mid"][t0:t0 + 61].copy(), "spread": a["spread"][sl], "depth": a["depth"][sl], "imb": a["imb"][sl],
            "buy": a["buy"][sl], "sell": a["sell"][sl]}


def start_state(a, t0, u):
    return np.array([a["spread"][t0], np.log(max(a["depth"][t0], 1) / u["depth"]), a["imb"][t0]], np.float32)


def plan(p, u):
    """채점용 경로 → (6, 7) 계획."""
    out = []
    for a in range(0, 60, 10):
        sl, m = slice(a, a + 10), p["mid"][a:a + 11]
        out.append([m[-1] - m[0], m.max() - m.min(), np.log1p(p["buy"][sl].sum() / u["vol"]), np.log1p(p["sell"][sl].sum() / u["vol"]),
                    np.log(max(np.median(p["depth"][sl]), 1) / u["depth"]), p["spread"][sl].mean(), p["imb"][sl].mean(),
                    np.mean(np.diff(m) != 0)])
    return np.array(out, np.float32)


def vol_bin(v, unit):
    return np.where(v <= 0, 0, 1 + np.clip(np.floor(np.log2(np.maximum(v, 1e-9) / unit) + 8), 0, 15)).astype(np.int64)


def tokens(p, depth0, u):
    """채점용 경로 → (60, 6) 토큰과 (60, 6) 원 값 (구간에서 실제 값을 뽑을 때 쓴다)."""
    unit = u["vol"] / 10
    dm = np.diff(p["mid"])
    dep = np.r_[depth0, p["depth"]]
    r = np.log(np.maximum(dep[1:], 1) / np.maximum(dep[:-1], 1))
    tok = np.stack([np.clip(np.round(dm * 2), -30, 30) + 30, np.clip(p["spread"], 1, 20) - 1, vol_bin(p["buy"], unit), vol_bin(p["sell"], unit),
                    np.where(r == 0, 0, 1 + np.clip(np.floor((r + 0.4) / 0.8 * 30), 0, 29)),
                    np.clip(np.floor((p["imb"] + 1) / 2 * 20), 0, 19)], 1).astype(np.int64)
    raw = np.stack([dm, p["spread"], p["buy"], p["sell"], r, p["imb"]], 1)
    return tok, raw


def day_samples(job):
    symbol, date = job
    u = H.ref(symbol)
    a = arrays(symbol, date)
    P, S, T, R = [], [], [], []
    for lo, hi in C.SLOTS:
        for t0 in range(W.second(lo) + C.PAST_S, W.second(hi) - 61, STEP):
            p = frame_at(a, t0)
            tok, raw = tokens(p, a["depth"][t0], u)
            P.append(plan(p, u))
            S.append(start_state(a, t0, u))
            T.append(tok)
            R.append(raw)
    return symbol, np.array(P), np.array(S), np.array(T), np.array(R, np.float32)


def build(dates=C.LIBRARY):
    with ProcessPoolExecutor(30) as pool:
        res = list(pool.map(day_samples, [(s, d) for s in C.SYMBOLS for d in dates]))
    sym = np.concatenate([np.full(len(P), C.SYMBOLS.index(s)) for s, P, _, _, _ in res])
    return (sym, np.concatenate([r[1] for r in res]), np.concatenate([r[2] for r in res]), np.concatenate([r[3] for r in res]),
            np.concatenate([r[4] for r in res]))


class Net(torch.nn.Module):
    def __init__(self):
        super().__init__()
        self.emb = torch.nn.ModuleList([torch.nn.Embedding(v, D) for v in VOCAB])
        self.chan = torch.nn.Embedding(6, D)
        self.sec = torch.nn.Embedding(60, D)
        self.plan = torch.nn.Linear(N_PLAN, D)
        self.block = torch.nn.Embedding(6, D)
        self.start = torch.nn.Linear(3, D)
        self.sym = torch.nn.Embedding(len(C.SYMBOLS), D)
        self.bos = torch.nn.Parameter(torch.zeros(D))
        self.null = torch.nn.Parameter(torch.zeros(6, D))
        layer = torch.nn.TransformerEncoderLayer(D, HEADS, 4 * D, dropout=0.1, batch_first=True, norm_first=True)
        self.tf = torch.nn.TransformerEncoder(layer, LAYERS)
        self.head = torch.nn.ModuleList([torch.nn.Linear(D, v) for v in VOCAB])
        self.register_buffer("mask", torch.nn.Transformer.generate_square_subsequent_mask(7 + 360))

    def forward(self, sym, plan, start, tok, drop=None):
        """tok: (B, L) 앞쪽 L 개 경로 토큰 (L ≤ 359). 돌려주는 값: 위치 0..L 의 은닉 (다음 토큰 예측용)."""
        B, L = tok.shape
        dev = tok.device
        pe = self.plan(plan) + self.block.weight[None]
        if drop is not None:                                   # drop: (B,) 참이면 빈 계획
            pe = torch.where(drop[:, None, None], self.null[None].expand(B, -1, -1), pe)
        cond = torch.cat([pe, (self.start(start) + self.sym(sym))[:, None]], 1)
        j = torch.arange(L, device=dev)
        e = torch.zeros(B, L, D, device=dev)
        for c in range(6):
            idx = j[j % 6 == c]
            if len(idx):
                e[:, idx] = self.emb[c](tok[:, idx])
        e = e + self.chan(j % 6)[None] + self.sec(j // 6)[None]
        h = torch.cat([cond, self.bos.expand(B, 1, D), e], 1)
        n = h.shape[1]
        return self.tf(h, mask=self.mask[:n, :n], is_causal=True)[:, 6:]   # 위치 6 = BOS 직전 조건 끝 … 출력 k 는 토큰 k 예측


def loss_fn(net, sym, plan, start, tok, drop=None):
    out = net(sym, plan, start, tok[:, :-1], drop)               # (B, 360, D): 출력 k 가 토큰 k 를 예측
    j = torch.arange(360, device=tok.device)
    total = 0.0
    for c in range(6):
        idx = j[j % 6 == c]
        total = total + torch.nn.functional.cross_entropy(net.head[c](out[:, idx + 1]).reshape(-1, VOCAB[c]), tok[:, idx].reshape(-1),
                                                          reduction="sum")
    return total / tok.numel()


def train(epochs=EPOCHS):
    torch.manual_seed(C.SEED)
    sym, P, S, T, R = build()
    rng = np.random.default_rng(C.SEED)
    hold = np.isin(np.arange(len(sym)), rng.choice(len(sym), len(sym) // 20, replace=False))
    dev = "cuda"
    t = lambda x, dt=None: torch.tensor(x, dtype=dt).to(dev)
    sym_, P_, S_, T_ = t(sym, torch.long), t(P), t(S), t(T.reshape(len(T), -1), torch.long)
    net = Net().to(dev)
    opt = torch.optim.AdamW(net.parameters(), 3e-4, weight_decay=0.01)
    tr, va = np.flatnonzero(~hold), np.flatnonzero(hold)
    steps = epochs * (len(tr) // 256)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, 1e-3, total_steps=steps)
    for ep in range(epochs):
        net.train()
        for b in np.array_split(rng.permutation(tr), len(tr) // 256):
            b = torch.tensor(b, device=dev)
            opt.zero_grad()
            loss = loss_fn(net, sym_[b], P_[b], S_[b], T_[b], torch.rand(len(b), device=dev) < P_DROP)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(), 1.0)
            opt.step()
            sched.step()
        net.eval()
        with torch.no_grad():
            vl = np.mean([loss_fn(net, sym_[b], P_[b], S_[b], T_[b]).item() for b in torch.tensor(va, device=dev).split(512)])
        print(f"epoch {ep} train {loss.item():.4f} valid {vl:.4f}", flush=True)
    DIR.mkdir(parents=True, exist_ok=True)
    torch.save(net.state_dict(), DIR / "model.pt")
    np.savez_compressed(DIR / "values.npz", sym=sym, tok=T, raw=R)
    np.save(DIR / "plan_scale.npy", P.reshape(-1, N_PLAN).std(0) + 1e-6)


@lru_cache(maxsize=None)
def model(device="cuda"):
    net = Net().to(device)
    net.load_state_dict(torch.load(DIR / "model.pt", map_location=device))
    net.eval()
    return net


@lru_cache(maxsize=None)
def values():
    """(종목, 채널, 구간) → 그 구간의 실제 원 값들 (풀 때 하나를 뽑는다)."""
    z = np.load(DIR / "values.npz")
    sym, tok, raw = z["sym"], z["tok"], z["raw"]
    out = {}
    for si in range(len(C.SYMBOLS)):
        m = sym == si
        if not m.any():
            continue
        t, r = tok[m].reshape(-1, 6), raw[m].reshape(-1, 6)
        for c in (2, 3, 4, 5):
            order = np.argsort(t[:, c], kind="stable")
            ts, rs = t[order, c], r[order, c]
            for v in np.unique(ts):
                out[(si, c, int(v))] = rs[np.searchsorted(ts, v):np.searchsorted(ts, v, "right")]
    return out


@torch.no_grad()
def sample(syms, plans, starts, n, seed, device="cuda"):
    """조건 B 개 × n 개 경로 토큰 (B, n, 60, 6). 한 번에 묶어 뽑는다."""
    net = model(device)
    g = torch.Generator(device=device).manual_seed(int(seed))
    B = len(syms)
    s = torch.tensor(np.repeat(syms, n), device=device)
    pl = torch.tensor(np.repeat(np.asarray(plans, np.float32), n, 0), device=device)
    st = torch.tensor(np.repeat(np.asarray(starts, np.float32), n, 0), device=device)
    tok = torch.zeros(B * n, 0, dtype=torch.long, device=device)
    null = torch.ones(B * n, dtype=torch.bool, device=device)
    for k in range(360):
        logit = net.head[k % 6](net(s, pl, st, tok)[:, -1]).float()
        if GUIDE != 1.0:
            base = net.head[k % 6](net(s, pl, st, tok, null)[:, -1]).float()
            logit = base + GUIDE * (logit - base)
        prob = torch.softmax(logit, -1)
        tok = torch.cat([tok, torch.multinomial(prob, 1, generator=g)], 1)
    return tok.view(B, n, 60, 6).cpu().numpy()


def decode(tok, sym, m0, depth0, rng):
    """토큰 (60, 6) → 채점용 경로."""
    vals = values()
    pick = lambda c, v: (lambda arr: float(arr[rng.integers(len(arr))]) if arr is not None and len(arr) else 0.0)(vals.get((sym, c, int(v))))
    dm = (tok[:, 0] - 30) / 2
    buy = np.array([pick(2, v) if v else 0.0 for v in tok[:, 2]])
    sell = np.array([pick(3, v) if v else 0.0 for v in tok[:, 3]])
    r = np.array([pick(4, v) if v else 0.0 for v in tok[:, 4]])
    depth = np.maximum(1, np.round(depth0 * np.exp(np.cumsum(r))))
    imb = np.clip(np.array([pick(5, v) for v in tok[:, 5]]), -1, 1)
    return {"mid": m0 + np.r_[0, np.cumsum(dm)], "spread": (tok[:, 1] + 1).astype(float), "depth": depth, "imb": imb, "buy": buy, "sell": sell}


def render_many(items, seed, n=N_CAND, chunk=64):
    """items = [(Start, 작성자 경로 frame)]. 각 계획을 따라 n 개를 만들고 계획에 가장 가까운 것 (고치지 않음)."""
    sc = np.load(DIR / "plan_scale.npy")
    out = []
    for c0 in range(0, len(items), chunk):
        part = items[c0:c0 + chunk]
        conds = []
        for s, p in part:
            u, a = H.ref(s.symbol), arrays(s.symbol, s.date)
            conds.append((C.SYMBOLS.index(s.symbol), plan(p, u), start_state(a, s.t0, u), a["mid"][s.t0], a["depth"][s.t0], u))
        toks = sample([c[0] for c in conds], [c[1] for c in conds], [c[2] for c in conds], n, seed + c0)
        rng = np.random.default_rng(seed + c0)
        for (si, want, _, m0, d0, u), tk in zip(conds, toks):
            best, best_d = None, np.inf
            for tok in tk:
                q = decode(tok, si, m0, d0, rng)
                d = np.abs((plan(q, u) - want) / sc).sum()
                if d < best_d:
                    best, best_d = q, d
            out.append(best)
    return out


def dev():
    """개발 구간: (1) 실제 계획 (테스트 날짜 일부) 을 렌더 → 시장다움 천장, (2) 작성자·writer4 계획을 렌더 → 새로움·시장다움."""
    import json
    import pandas as pd
    from . import seqdisc as Q
    from . import texture3 as T3
    from . import writer as X
    from .novelty import history_counts
    reqs = X.requests()
    items, rows = [], []
    for name, f in (("writer_r", X.OUT / "episodes_gpt.jsonl"), ("writer4_r", C.REPORT / "writer4" / "episodes_gpt.jsonl")):
        eps = {(e["request"], e["symbol"], e["t0"]): e["path"] for e in map(json.loads, f.read_text().splitlines())}
        for i, sc in enumerate(reqs):
            for sym in X.SYMS:
                for s in X.starts(sym):
                    if eps.get((sc[0], sym, s.t0)):
                        items.append((s, X.to_frame(s, eps[(sc[0], sym, s.t0)])[0]))
                        rows.append({"kind": name, "request": sc[0], "symbol": sym, "i": i})
    for sym in X.SYMS:
        for date in C.TEST[:4]:
            a = arrays(sym, date)
            for lo, hi in C.SLOTS:
                for t0 in range(W.second(lo) + C.PAST_S, W.second(hi) - 61, 300):
                    items.append((W.Start(sym, date, 0, t0), frame_at(a, t0)))
                    rows.append({"kind": "real_plan_r", "request": None, "symbol": sym, "i": -1})
    out = render_many(items, C.SEED)
    reqd = {sc[0]: sc for sc in reqs}
    # 렌더 결과를 줄 맞춰 모은다. 실제 계획은 원래 실제 1분도 같이 ("real_plan": 렌더하지 않은 기준)
    d, seqs, conts = [], [], []
    for (s, p), r, q in zip(items, rows, out):
        u = H.ref(s.symbol)
        row = {"kind": r["kind"], "request": r["request"], "symbol": r["symbol"]}
        if r["request"] is not None:
            checks = reqd[r["request"]][2]
            for w in checks:
                row[f"full_{w}"] = float(H.satisfied(q, checks[w], u, False) == 1)
            row["panel"] = np.mean([H.satisfied(q, checks[w], u, False) for w in checks])
        d.append(row), seqs.append(Q.seq(q, u)), conts.append(Q.content(q, u))
        if r["kind"] == "real_plan_r":
            d.append({"kind": "real_plan", "request": None, "symbol": r["symbol"]}), seqs.append(Q.seq(p, u)), conts.append(Q.content(p, u))
    d = pd.DataFrame(d)
    with ProcessPoolExecutor(8) as pool:
        reals = list(pool.map(T3.real_both, X.SYMS, [C.DEV] * len(X.SYMS)))
        hist = list(pool.map(history_counts, [(sym, reqs) for sym in X.SYMS]))
    real = [x for r in reals for x, _ in r]
    real_c = [c for r in reals for _, c in r]
    real_sym = [sym for sym, r in zip(X.SYMS, reals) for _ in r]
    counts = {(sym, sid, w): c for sym, _, o in hist for (sid, w), c in o.items()}
    writers = ("gemma", "gpt", "claude")
    res = d.groupby("kind")[["panel"]].mean()
    for kind in res.index:
        m = (d["kind"] == kind).to_numpy()
        idx = np.flatnonzero(m)
        if kind not in ("real_plan_r", "real_plan"):
            g = d[m]
            ab = {w: np.array([counts[(y, q, w)] == 0 for y, q in zip(g["symbol"], g["request"])]) for w in writers}
            res.loc[kind, "novel_one"] = np.mean([g.loc[ab[w], f"full_{w}"].mean() for w in writers])
            st = ab["gemma"] & ab["gpt"] & ab["claude"]
            res.loc[kind, "novel_strict"] = g.loc[st, [f"full_{w}" for w in writers]].prod(1).mean()
        res.loc[kind, "auc_seq"] = Q.auc(*Q.oof([seqs[k] for k in idx], d["symbol"].to_numpy()[idx], real, real_sym, X.SYMS))
        res.loc[kind, "auc_local"] = Q.auc(*Q.oof_local([seqs[k] for k in idx], d["symbol"].to_numpy()[idx], real, real_sym, X.SYMS))
        res.loc[kind, "auc_content"] = T3.content_auc([conts[k] for k in idx], d["symbol"].to_numpy()[idx], real_c, real_sym)
    (C.REPORT / "renderer").mkdir(parents=True, exist_ok=True)
    res.to_csv(C.REPORT / "renderer" / "renderer_dev_summary.csv")
    print(res.round(3).to_string())


if __name__ == "__main__":
    {"train": train, "dev": dev}[sys.argv[1]]()
