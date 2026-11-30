"""후속 연구 탐색 (발굴 구간, 사전등록 밖): 조절 가능한 통계 생성기 E — 큐 반응형(queue-reactive) 모델.

상태 = 쪽마다 상위 5단계 (가격 틱, 수량). 사건 = 추가 · 취소 (단계 0~4) · 시장가 (최우선 단계를 먹음) · 개선 (스프레드 안 새 최우선).
사건 강도는 그 단계 수량 구간(종목 단위의 0.5·1·2·4배 경계)에 따라 달라진다. 창고 날짜 메시지에서
(사건 수) / (그 구간에 머문 시간) 으로 잰다. 크기·개선 폭·새 깊은 단계의 간격과 수량은 창고의 실제 값에서 뽑는다.
최우선 단계가 비면 가격이 움직이고, 아래에 새 단계가 붙는다.
손잡이 = 사건 종류별 강도 배수. 예: {"mo_bid": 2} 는 매수 호가를 치는 시장가(매도 압력)를 두 배로.
묶음 손잡이: liquidity k = 추가 ×k · 취소 ×1/k (호가가 두꺼워지거나 얇아짐), activity k = 추가·취소·끼워 넣기·개선 모두 ×k.
취소만 올리면 호가가 비어 스프레드가 폭주한다 (MSFT ×2 → 84틱). 그래서 유동성은 묶음으로만 돌린다.

    OMP_NUM_THREADS=4 taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.qr
"""
from __future__ import annotations

import json
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd

from . import config as C
from . import windows as W
from .baselines import retrieval
from .events import BOOK, SIDES, band_change, messages
from .grid import load
from .score import crps

LV = 5
EDGES = np.array([0.5, 1, 2, 4])           # 수량 구간 경계 (종목 단위 배수)
SP_EDGES = np.array([2, 3, 5, 8, 12, 20])  # 스프레드 구간 (틱): 1, 2, 3~4, 5~7, 8~11, 12~19, 20+
KEEP = 20_000                              # 크기 표본 수
REFILL_S = 0.05                            # 최우선이 빈 뒤 이 시간 안에 같은 가격 이상으로 돌아오면 즉시 채움


def calibrate(symbol):
    unit = json.loads((C.DATA / "units.json").read_text())[symbol]
    cnt, expo, sizes = {}, {}, {}
    spread_expo, imp_cnt = np.zeros(len(SP_EDGES) + 1), np.zeros((2, len(SP_EDGES) + 1))
    gaps, deep = {s: [] for s in SIDES}, {s: [] for s in SIDES}
    refill_n, deplete_n = np.zeros(2), np.zeros(2)
    ins_cnt, gap_expo = np.zeros(2), np.zeros(2)
    rng = np.random.default_rng(C.SEED)
    for date in C.LIBRARY:
        d = messages(symbol, date, ["source_action", "source_side", "source_depth", "trading_volume"] + BOOK)
        t = d["t"].to_numpy()
        lo, hi = W.second(C.SLOTS[0][0]), W.second(C.SLOTS[-1][1])
        inn = (t >= lo) & (t < hi)
        px = {s: d[[f"{s}{i}_price" for i in range(1, 11)]].to_numpy(float) for s in SIDES}
        q = {s: d[[f"{s}{i}_quantity" for i in range(1, 11)]].to_numpy(float) for s in SIDES}
        for s in SIDES:
            q[s][~(px[s] > 0)] = 0
            px[s][~(px[s] > 0)] = np.nan
        dt = np.diff(t, append=t[-1]) * inn                      # 각 메시지 직후 상태에 머문 시간
        act, side = d["source_action"].to_numpy(), d["source_side"].to_numpy()
        depth, vol = d["source_depth"].to_numpy(), d["trading_volume"].to_numpy(float)
        prev = np.r_[0, np.arange(len(d) - 1)]                  # 직전 상태 행
        spread = np.round((px["ask"][:, 0] - px["bid"][:, 0]) / C.TICK)
        sb = np.searchsorted(SP_EDGES, spread, side="right")
        np.add.at(spread_expo, sb[np.isfinite(spread)], dt[np.isfinite(spread)])
        for si, (s, own, hit) in enumerate((("bid", "B", "A"), ("ask", "A", "B"))):
            b = np.searchsorted(EDGES * unit, q[s][:, :LV], side="right")     # (n, 5) 구간
            for i in range(LV):
                np.add.at(expo.setdefault((s, i), np.zeros(len(EDGES) + 1)), b[:, i], dt)
            better = (px[s][:, 0] > px[s][prev, 0]) if s == "bid" else (px[s][:, 0] < px[s][prev, 0])
            # 즉시 채움: 최우선이 나빠진 뒤 REFILL_S 안에 옛 가격(이상)으로 돌아온 첫 행
            bb = px[s][:, 0] * (1 if s == "bid" else -1)
            worse = np.where(inn & (bb < bb[prev]))[0]
            end = np.searchsorted(t, t[worse] + REFILL_S, side="right")
            refill = np.zeros(len(d), bool)
            for k, j in zip(worse, end):
                hit_rows = np.nonzero(bb[k + 1:j] >= bb[prev[k]])[0]
                if len(hit_rows):
                    refill[k + 1 + hit_rows[0]] = True
            refill_n[si] += refill.sum()
            deplete_n[si] += len(worse)
            imp = inn & (act == "A") & (side == own) & (depth == 0) & better & ~refill
            np.add.at(imp_cnt[si], sb[prev][imp], 1)
            off = np.abs(np.round((px[s][imp, 0] - px[s][prev][imp, 0]) / C.TICK))
            sizes.setdefault(("imp", s), []).append(np.c_[off, q[s][imp, 0]])
            ch = np.zeros(len(d))
            ch[1:] = band_change(px[s][:-1], q[s][:-1], px[s][1:], q[s][1:], s)
            bp = b[prev]
            # 끼워 넣기: 1단계 이하 깊이에 전에 없던 가격으로 생긴 단계. 빈칸(1틱 넘게 벌어진 이웃) 하나당 강도로 잰다
            dep = np.clip(depth, 0, 9)
            p_new = px[s][np.arange(len(d)), dep]
            fresh = ~(px[s][prev] == p_new[:, None]).any(1)
            ins = inn & (act == "A") & (side == own) & (depth >= 1) & (depth < LV) & fresh & ~imp
            open_gaps = (np.abs(np.diff(px[s][:, :LV], axis=1)) > 1.5 * C.TICK).sum(1)
            ins_cnt[si] += ins.sum()
            gap_expo[si] += (dt * open_gaps).sum()
            sizes.setdefault(("ins", s), []).append(q[s][ins, np.clip(depth[ins], 0, 9)])
            for kind, a in (("add", "A"), ("cancel", "C")):
                m = inn & (act == a) & (side == own) & (depth < LV) & ~imp & ~ins & (np.abs(ch) > 0)
                for i in range(LV):
                    mi = m & (depth == i)
                    np.add.at(cnt.setdefault((kind, s, i), np.zeros(len(EDGES) + 1)), bp[mi, i], 1)
                    if kind == "add":
                        sizes.setdefault((kind, s, i), []).append(np.abs(ch[mi]))
                    else:                                  # 취소는 그 줄의 몇 할이 빠졌나 (줄 길이 구간별)
                        frac = np.clip(np.abs(ch[mi]) / np.maximum(q[s][prev][mi, i], 1), 0, 1)
                        for k in range(len(EDGES) + 1):
                            sizes.setdefault((kind, s, i, k), []).append(frac[bp[mi, i] == k])
            # 시장가: 같은 시각·같은 공격 방향의 체결 메시지를 주문 하나로 묶는다
            tr = pd.DataFrame({"ts": d["ts_event"].to_numpy(), "v": vol, "row": np.arange(len(d))})[inn & (act == "T") & (side == hit)]
            g = tr.groupby("ts").agg(v=("v", "sum"), row=("row", "first"))
            np.add.at(cnt.setdefault(("mo", s, 0), np.zeros(len(EDGES) + 1)), bp[g["row"].to_numpy(), 0], 1)
            sizes.setdefault(("mo", s, 0), []).append(g["v"].to_numpy())
            sec = np.searchsorted(t, np.arange(lo, hi, 5.0))          # 5초마다 깊은 단계 표본
            gaps[s].append(np.abs(np.round((px[s][sec, 5] - px[s][sec, 4]) / C.TICK)))
            deep[s].append(q[s][sec, 5])
    pick = lambda a: rng.choice(a, min(KEEP, len(a)), replace=False) if len(a) else a
    rate = {k: (v / np.maximum(expo[k[1], k[2]], 1e-9)).tolist() for k, v in cnt.items()}
    imp_rate = (imp_cnt / np.maximum(spread_expo, 1e-9)).tolist()
    theta = (refill_n / np.maximum(deplete_n, 1)).tolist()
    ins_rate = (ins_cnt / np.maximum(gap_expo, 1e-9)).tolist()
    return {"unit": unit, "theta": theta, "ins_rate": ins_rate, "rate": {"|".join(map(str, k)): v for k, v in rate.items()}, "imp_rate": imp_rate,
            "size": {"|".join(map(str, k)): pick(np.concatenate(v)).tolist() for k, v in sizes.items()},
            "gap": {s: pick(np.concatenate(v)[np.isfinite(np.concatenate(v))]).tolist() for s, v in gaps.items()},
            "deep": {s: pick(np.concatenate(v)[np.concatenate(v) > 0]).tolist() for s, v in deep.items()}}


def model(symbol):
    f = C.DATA / "events" / f"qr_{symbol}.json"
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(calibrate(symbol)))
    m = json.loads(f.read_text())
    t = f.with_name(f"qr_{symbol}_scale.json")
    if t.exists():
        m["imp_scale"] = json.loads(t.read_text())["imp_scale"]
    m["size"] = {k: np.array(v) for k, v in m["size"].items()}
    m["gap"] = {k: np.array(v) for k, v in m["gap"].items()}
    m["deep"] = {k: np.array(v) for k, v in m["deep"].items()}
    return m


def expand(knobs):
    out = {k: v for k, v in knobs.items() if k not in ("liquidity", "activity")}
    for s in SIDES:
        k = knobs.get("liquidity", 1)
        out[f"add_{s}"], out[f"cancel_{s}"] = out.get(f"add_{s}", 1) * k, out.get(f"cancel_{s}", 1) / k
        a = knobs.get("activity", 1)
        for kind in ("add", "cancel", "imp"):
            out[f"{kind}_{s}"] = out.get(f"{kind}_{s}", 1) * a
    return out


def simulate(m, book, seconds, knobs, rng):
    """book = {"bid": [[가격틱, 수량]×5], "ask": [...]}. 초마다 상태를 돌려준다."""
    knobs = expand(knobs)
    px = {s: [p for p, _ in book[s]] for s in SIDES}
    qs = {s: [float(v) for _, v in book[s]] for s in SIDES}
    edges = EDGES * m["unit"]
    sgn = {"bid": -1, "ask": 1}                                  # 더 깊은 쪽으로의 가격 방향
    out, t, nxt = [], 0.0, 1.0
    n_events = 0

    def refill(s):
        while len(px[s]) < LV:
            px[s].append(px[s][-1] + sgn[s] * max(1, int(m["gap"][s][rng.integers(len(m["gap"][s]))])))
            qs[s].append(float(m["deep"][s][rng.integers(len(m["deep"][s]))]))

    def drop(s, i):
        old = px[s][0]
        del px[s][i], qs[s][i]
        refill(s)
        if i == 0 and rng.random() < m["theta"][SIDES.index(s)]:     # 같은 가격에 바로 다시 들어옴
            pool = m["size"][f"imp|{s}"]
            px[s].insert(0, old)
            qs[s].insert(0, max(float(pool[rng.integers(len(pool))][1]), 1.0))
            del px[s][LV:], qs[s][LV:]

    while True:
        events, rates = [], []
        spread = px["ask"][0] - px["bid"][0]
        for s in SIDES:
            for i in range(LV):
                b = int(np.searchsorted(edges, qs[s][i], side="right"))
                events.append(("add", s, i)); rates.append(m["rate"][f"add|{s}|{i}"][b] * knobs.get(f"add_{s}", 1))
                events.append(("cancel", s, i)); rates.append(m["rate"][f"cancel|{s}|{i}"][b] * knobs.get(f"cancel_{s}", 1))
            b0 = int(np.searchsorted(edges, qs[s][0], side="right"))
            events.append(("mo", s, 0)); rates.append(m["rate"][f"mo|{s}|0"][b0] * knobs.get(f"mo_{s}", 1))
            gaps_open = [k for k in range(LV - 1) if abs(px[s][k + 1] - px[s][k]) > 1]
            if gaps_open:
                events.append(("ins", s, gaps_open)); rates.append(m["ins_rate"][SIDES.index(s)] * len(gaps_open) * knobs.get(f"add_{s}", 1))
            if spread > 1:
                sb = int(np.searchsorted(SP_EDGES, spread, side="right"))
                events.append(("imp", s, 0)); rates.append(m["imp_rate"][SIDES.index(s)][sb] * m.get("imp_scale", 1) * knobs.get(f"imp_{s}", 1))
        total = sum(rates)
        t += rng.exponential(1 / total)
        while t >= nxt and len(out) < seconds:
            out.append({s: (list(px[s]), list(qs[s])) for s in SIDES})
            nxt += 1
        if len(out) >= seconds:
            return out, n_events
        kind, s, i = events[rng.choice(len(events), p=np.array(rates) / total)]
        n_events += 1
        if kind == "ins":                                       # 빈칸 하나를 골라 그 안 가격에 새 단계
            k = i[rng.integers(len(i))]
            lo_p, hi_p = sorted((px[s][k], px[s][k + 1]))
            pool = m["size"][f"ins|{s}"]
            px[s].insert(k + 1, int(rng.integers(lo_p + 1, hi_p)))
            qs[s].insert(k + 1, max(float(pool[rng.integers(len(pool))]), 1.0))
            del px[s][LV:], qs[s][LV:]
            continue
        if kind == "imp":
            off, size = m["size"][f"imp|{s}"][rng.integers(len(m["size"][f"imp|{s}"]))]
            off = int(min(max(off, 1), spread - 1))
            px[s].insert(0, px[s][0] - sgn[s] * off)
            qs[s].insert(0, max(size, 1.0))
            del px[s][LV:], qs[s][LV:]
            continue
        if kind == "cancel":
            b = int(np.searchsorted(edges, qs[s][i], side="right"))
            pool = m["size"][f"cancel|{s}|{i}|{b}"]
            qs[s][i] -= qs[s][i] * float(pool[rng.integers(len(pool))]) if len(pool) else qs[s][i]
            if qs[s][i] < 0.5:
                drop(s, i)
            continue
        pool = m["size"][f"{kind}|{s}|{i}"]
        size = float(pool[rng.integers(len(pool))])
        if kind == "add":
            qs[s][i] += size
        else:                                                    # 시장가가 최우선부터 먹어 들어간다
            while size > 0:
                take = min(size, qs[s][0])
                qs[s][0] -= take
                size -= take
                if qs[s][0] <= 0:
                    drop(s, 0)


def lib_starts(symbol, n):
    """창고 날짜의 무작위 시각 (조정용. 개발 날짜는 보지 않는다)."""
    rng = np.random.default_rng([C.SEED, 41, C.SYMBOLS.index(symbol)])
    out = []
    for _ in range(n):
        date, slot = C.LIBRARY[rng.integers(len(C.LIBRARY))], int(rng.integers(len(C.SLOTS)))
        lo, hi = W.second(C.SLOTS[slot][0]), W.second(C.SLOTS[slot][1]) - C.FUTURE_S
        out.append(W.Start(symbol, date, slot, int(rng.integers(lo + C.PAST_S, hi))))
    return out


def tune(symbol, scales=(1, 1.5, 2, 3, 4)):
    """개선 강도 배수 하나를 창고에서 고른다: 10초 뒤 스프레드 평균이 실제와 가장 가까운 값."""
    m, ss = model(symbol), lib_starts(symbol, 150)
    g = {s.date: load(symbol, s.date) for s in ss}
    real = np.mean([g[s.date]["ask_px"][s.t0 + 10, 0] - g[s.date]["bid_px"][s.t0 + 10, 0] for s in ss])
    rows = []
    for k in scales:
        m["imp_scale"], rng = k, np.random.default_rng([C.SEED, 43])
        sim = [simulate(m, start_book(symbol, s.date, s.t0), 10, {}, rng)[0][-1] for s in ss for _ in range(3)]
        rows.append((abs(np.mean([o["ask"][0][0] - o["bid"][0][0] for o in sim]) - real), k))
    return min(rows)[1], real, rows


def start_book(symbol, date, t0):
    g = load(symbol, date)
    return {s: [[int(g[f"{s}_px"][t0, i]), float(g[f"{s}_q"][t0, i])] for i in range(LV)] for s in SIDES}


def mid(state):
    return (state["bid"][0][0] + state["ask"][0][0]) / 2


def dev_starts(symbol, n):
    rng = np.random.default_rng([C.SEED, 31, C.SYMBOLS.index(symbol)])
    out = []
    for _ in range(n):
        date, slot = C.DEV[rng.integers(len(C.DEV))], int(rng.integers(len(C.SLOTS)))
        lo, hi = W.second(C.SLOTS[slot][0]), W.second(C.SLOTS[slot][1]) - C.FUTURE_S
        out.append(W.Start(symbol, date, slot, int(rng.integers(lo + C.PAST_S, hi))))
    return out


def run_start(job):
    s, knobs, paths, with_knn = job
    m = model(s.symbol)
    rng = np.random.default_rng([C.SEED, int(s.date), s.t0, len(json.dumps(knobs))])
    g = load(s.symbol, s.date)
    now = (g["bid_px"][s.t0, 0] + g["ask_px"][s.t0, 0]) / 2
    y = (g["bid_px"][s.t0 + 10, 0] + g["ask_px"][s.t0 + 10, 0]) / 2 - now
    moves, spreads, evs, depths = [], [], [], []
    for _ in range(paths):
        out, n = simulate(m, start_book(s.symbol, s.date, s.t0), 10, knobs, rng)
        moves.append(mid(out[-1]) - now)
        spreads.append(out[-1]["ask"][0][0] - out[-1]["bid"][0][0])
        evs.append(n / 10)
        depths.append(sum(out[-1]["bid"][1]) + sum(out[-1]["ask"][1]))
    r = {"symbol": s.symbol, "knobs": json.dumps(knobs), "real": y, "sim_mean": np.mean(moves), "sim_abs": np.mean(np.abs(moves)),
         "crps_qr": crps(np.array(moves), y), "crps_hold": abs(y), "sim_spread": np.mean(spreads),
         "real_spread": g["ask_px"][s.t0 + 10, 0] - g["bid_px"][s.t0 + 10, 0], "sim_events_per_s": np.mean(evs),
         "sim_depth": np.mean(depths), "real_depth": g["bid_q"][s.t0 + 10].sum() + g["ask_q"][s.t0 + 10].sum()}
    if with_knn:
        try:
            k5 = np.array([(f["bid_px"][9, 0] + f["ask_px"][9, 0]) / 2 for f in retrieval(s)]) - now
            r["crps_knn5"] = crps(k5, y, False)
        except ValueError:                                       # 교체 과거 거리 상한을 넘는 시각
            r["crps_knn5"] = np.nan
    return r


def main():
    for sym in C.SYMBOLS:
        model(sym)
        t = C.DATA / "events" / f"qr_{sym}_scale.json"
        if not t.exists():
            k, real, rows = tune(sym)
            t.write_text(json.dumps({"imp_scale": k, "real_spread_10s": real, "grid": rows}))
        print(sym, "calibrated", json.loads(t.read_text()), flush=True)
    jobs = [(s, {}, 20, True) for sym in C.SYMBOLS for s in dev_starts(sym, 200)]
    for k in (0.5, 2.0, 3.0):
        jobs += [(s, {"mo_bid": k}, 20, False) for sym in C.SYMBOLS for s in dev_starts(sym, 100)]
    for knob in ({"liquidity": 0.8}, {"liquidity": 1.25}, {"activity": 0.5}, {"activity": 2.0}):
        jobs += [(s, knob, 20, False) for sym in C.SYMBOLS for s in dev_starts(sym, 100)]
    with ProcessPoolExecutor(32) as pool:
        r = pd.DataFrame(list(pool.map(run_start, jobs, chunksize=4)))
    out = C.REPORT / "events"
    r.to_csv(out / "qr_runs.csv", index=False)
    base = r[r["knobs"] == "{}"]
    real = base.groupby("symbol").agg(real_abs=("real", lambda v: v.abs().mean()), real_spread=("real_spread", "mean"))
    # 잔량은 가끔 수만 주로 튀어 평균이 크게 흔들린다. 중앙값으로 비교한다
    summ = r.groupby(["symbol", "knobs"]).agg(n=("real", "size"), sim_mean_move=("sim_mean", "mean"), sim_abs=("sim_abs", "mean"),
                                              sim_spread=("sim_spread", "mean"), events_per_s=("sim_events_per_s", "mean"),
                                              sim_depth=("sim_depth", "median"), real_depth=("real_depth", "median"),
                                              crps_qr=("crps_qr", "mean"), crps_hold=("crps_hold", "mean"), crps_knn5=("crps_knn5", "mean"))
    summ = summ.join(real, on="symbol")
    summ["move_ratio"] = summ["sim_abs"] / summ["real_abs"]
    summ.to_csv(out / "qr_summary.csv")
    print(summ.round(3).to_string())


if __name__ == "__main__":
    main()
