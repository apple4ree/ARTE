"""후속 연구 탐색 (발굴 구간, 사전등록 밖): 스냅샷 사이의 숨은 이벤트 흐름 복원.

원본은 메시지 단위 (Databento MBP-10): 메시지마다 종류(A 추가 · C 취소 · T 체결), 쪽, 단계, 그 직후 10단계 호가.

과제: 간격 Δ 의 처음·끝 스냅샷(상위 5단계) + 그 사이 공격 방향별 체결량(1초 격자에 이미 있는 정보)이 주어질 때,
쪽(매수·매도)마다 상위 5단계에 들어온 추가 수량과 빠진 취소 수량을 복원한다.

정답 만들기: 메시지마다 직전 상태의 상위 5단계 가격 띠(매수 = 5호가 이상, 매도 = 5호가 이하) 안의 수량 변화를 잰다.
  띠 = 직전 상태 기준이라 더 좋은 가격에 새로 생긴 단계는 들어가고, 아래에서 보이기 시작한 단계는 안 들어간다.
  A → 추가, C → 취소, T → 체결 (체결은 입력으로 준다). 숨은 체결(쪽 N)은 호가를 안 바꾼다.
관측 항등식: 추가 − 취소 = 순 변화 + 그 쪽을 친 체결량 (= r). 맞지 않는 만큼은 띠 경계 효과다 (identity_gap 으로 보고).

방법:
  B0 최소 이벤트: r > 0 이면 추가 = r, 아니면 취소 = −r. 스냅샷이 보여주는 것만.
  E  통계 기준선: 창고 날짜에서 총 흐름 g = 추가 + 취소 를 그래디언트 부스팅으로 배우고,
     항등식으로 추가 = (g + r)/2, 취소 = (g − r)/2 (g ≥ |r| 로 자름). 처음·끝 스냅샷과 항상 맞는다.

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.events            # 간격 수 세기 (첫 측정)
    OMP_NUM_THREADS=16 taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.events baseline   # B0 · E 학습(창고) · 평가(개발)
    (스레드를 안 묶으면 64개 스레드가 63개 코어를 두고 기다려 학습이 한 시간 넘게 멈춘다)
"""
from __future__ import annotations

import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

from . import config as C

LEVELS = 5
QCOLS = [f"{s}{i}_quantity" for s in ("bid", "ask") for i in range(1, LEVELS + 1)]
BOOK = [f"{s}{i}_{k}" for s in ("bid", "ask") for i in range(1, 11) for k in ("price", "quantity")]
STEPS = (0.1, 1.0)
SIDES = ("bid", "ask")


def messages(symbol, date, cols=None):
    cols = cols or ["source_action", "source_depth", "trading_volume"] + QCOLS
    d = pd.read_parquet(C.SOURCE / date / f"{symbol}_XNAS_{date}.parquet", columns=["ts_event"] + cols)
    t = d["ts_event"].to_numpy(np.int64)
    open_ns = pd.Timestamp(f"{date} {C.SESSION[0]}", tz=C.TZ).value
    keep = (t >= open_ns) & (t < open_ns + 23_400 * 10**9)
    d = d[keep].reset_index(drop=True)
    d["t"] = (t[keep] - open_ns) / 1e9
    return d


def summary(d, step):
    """간격 step 초마다: 상위 5단계 이벤트 수, 총 흐름, 순 변화."""
    depth = d[QCOLS].sum(1).to_numpy(float)
    flow = np.abs(np.diff(depth, prepend=depth[0]))
    near = (d["source_action"] == "T") | (d["source_depth"] < LEVELS)
    w = (d["t"] // step).astype(np.int64)
    g = pd.DataFrame({"w": w, "near": near, "flow": flow, "depth": depth}).groupby("w")
    out = pd.DataFrame({"events": g["near"].sum(), "gross": g["flow"].sum(),
                        "net": (g["depth"].last() - g["depth"].first()).abs()})
    return out.reindex(np.arange(int(23_400 / step)), fill_value=0)


def band_change(px0, q0, px1, q1, side):
    """상태 0 의 상위 5단계 가격 띠 안에서 상태 1 수량 합 − 상태 0 수량 합. 가격·수량은 (n, 10)."""
    edge = np.nanmin(px0[:, :LEVELS], 1) if side == "bid" else np.nanmax(px0[:, :LEVELS], 1)
    inside = px1 >= edge[:, None] if side == "bid" else px1 <= edge[:, None]
    return np.where(inside, np.nan_to_num(q1), 0).sum(1) - np.nan_to_num(q0[:, :LEVELS]).sum(1)


def windows(job):
    """한 종목·날짜의 간격별 표: 처음·끝 스냅샷 특징, 체결량, 정답 추가·취소."""
    symbol, date = job
    d = messages(symbol, date, ["source_action", "source_side", "trading_volume"] + BOOK)
    px = {s: d[[f"{s}{i}_price" for i in range(1, 11)]].to_numpy(float) for s in SIDES}
    q = {s: d[[f"{s}{i}_quantity" for i in range(1, 11)]].to_numpy(float) for s in SIDES}
    for s in SIDES:                                  # 빈 단계(가격 0·NaN)는 없는 단계
        q[s][~(px[s] > 0)] = 0
        px[s][~(px[s] > 0)] = np.nan
    act, side, vol = d["source_action"].to_numpy(), d["source_side"].to_numpy(), d["trading_volume"].to_numpy(float)
    flow = {}
    for s, own in (("bid", "B"), ("ask", "A")):
        ch = np.zeros(len(d))
        ch[1:] = band_change(px[s][:-1], q[s][:-1], px[s][1:], q[s][1:], s)
        flow[f"add_{s}"] = np.where((act == "A") & (side == own), np.clip(ch, 0, None), 0)
        flow[f"cancel_{s}"] = np.where((act == "C") & (side == own), np.clip(-ch, 0, None), 0)
    flow["sell_vol"] = np.where((act == "T") & (side == "A"), vol, 0)    # 매도 공격 = 매수 호가를 침
    flow["buy_vol"] = np.where((act == "T") & (side == "B"), vol, 0)
    flow["hidden_vol"] = np.where((act == "T") & (side == "N"), vol, 0)
    out = []
    for step in STEPS:
        n = int(round(23_400 / step))
        w = np.minimum((d["t"].to_numpy() // step).astype(np.int64), n - 1)
        sums = pd.DataFrame(flow).groupby(w).sum().reindex(np.arange(n), fill_value=0)
        last = pd.Series(np.arange(len(d))).groupby(w).last().reindex(np.arange(n)).ffill().fillna(0).astype(int).to_numpy()
        end = last
        start = np.concatenate([[0], last[:-1]])                       # 앞 간격의 끝 = 이 간격의 처음
        f = {"symbol": symbol, "date": date, "step": step, "w": np.arange(n), "tod": np.arange(n) * step}
        for s in SIDES:
            f[f"net_{s}"] = band_change(px[s][start], q[s][start], px[s][end], q[s][end], s)
            for i in range(LEVELS):
                f[f"{s}{i}_q0"], f[f"{s}{i}_q1"] = q[s][start, i], q[s][end, i]
        f["spread0"] = np.round((px["ask"][start, 0] - px["bid"][start, 0]) / C.TICK)
        f["spread1"] = np.round((px["ask"][end, 0] - px["bid"][end, 0]) / C.TICK)
        f["dbid"] = np.round((px["bid"][end, 0] - px["bid"][start, 0]) / C.TICK)
        f["dask"] = np.round((px["ask"][end, 0] - px["ask"][start, 0]) / C.TICK)
        t = pd.DataFrame(f)
        for c in sums:
            t[c] = sums[c].to_numpy()
        t["r_bid"], t["r_ask"] = t["net_bid"] + t["sell_vol"], t["net_ask"] + t["buy_vol"]
        out.append(t[t["tod"] >= 60])                                  # 개장 직후 1분은 뺀다
    return pd.concat(out)


FEATS = (["tod", "spread0", "spread1", "dbid", "dask", "buy_vol", "sell_vol", "hidden_vol", "net_bid", "net_ask", "r_bid", "r_ask"]
         + [f"{s}{i}_q{k}" for s in SIDES for i in range(LEVELS) for k in (0, 1)])


def split_gross(g, r):
    g = np.maximum(g, np.abs(r))
    return (g + r) / 2, (g - r) / 2


def baseline():
    cache = C.DATA / "events" / "windows.parquet"
    if cache.exists():
        tab = pd.read_parquet(cache)
    else:
        jobs = [(s, d) for s in C.SYMBOLS for d in C.LIBRARY + C.DEV]
        with ProcessPoolExecutor(10) as pool:
            tab = pd.concat(pool.map(windows, jobs))
        cache.parent.mkdir(parents=True, exist_ok=True)
        tab.to_parquet(cache)
    print(f"{len(tab):,} windows", flush=True)
    rows = []
    for (symbol, step), t in tab.groupby(["symbol", "step"]):
        lib, dev = t[t["date"].isin(C.LIBRARY)], t[t["date"].isin(C.DEV)]
        for s in SIDES:
            gap = (lib[f"add_{s}"] - lib[f"cancel_{s}"] - lib[f"r_{s}"]).abs().sum() / (lib[f"add_{s}"] + lib[f"cancel_{s}"]).sum()
            model = HistGradientBoostingRegressor(max_iter=300, random_state=C.SEED)
            model.fit(lib[FEATS], np.log1p(lib[f"add_{s}"] + lib[f"cancel_{s}"]))
            print(symbol, step, s, "fitted", flush=True)
            r = dev[f"r_{s}"].to_numpy()
            preds = {"B0 minimal": split_gross(np.abs(r), r),
                     "E boosting": split_gross(np.expm1(model.predict(dev[FEATS])), r)}
            true_add, true_cancel = dev[f"add_{s}"].to_numpy(), dev[f"cancel_{s}"].to_numpy()
            for name, (a, c) in preds.items():
                rows.append({"symbol": symbol, "step": step, "side": s, "method": name,
                             "rel_err_add": np.abs(a - true_add).sum() / true_add.sum(),
                             "rel_err_cancel": np.abs(c - true_cancel).sum() / true_cancel.sum(),
                             "gross_ratio": (a + c).sum() / (true_add + true_cancel).sum(),
                             "corr_gross": np.corrcoef(a + c, true_add + true_cancel)[0, 1],
                             "identity_gap_lib": gap})
    r = pd.DataFrame(rows)
    out = C.REPORT / "events"
    out.mkdir(parents=True, exist_ok=True)
    r.to_csv(out / "baseline.csv", index=False)
    print(r.groupby(["symbol", "step", "method"])[["rel_err_add", "rel_err_cancel", "gross_ratio", "corr_gross", "identity_gap_lib"]]
          .mean().round(3).to_string())


def main():
    if sys.argv[1:2] == ["baseline"]:
        baseline()
        return
    symbol, date = (sys.argv[1], sys.argv[2]) if len(sys.argv) > 2 else ("NVDA", C.DEV[0])
    d = messages(symbol, date)
    rows = []
    for step in (0.1, 1.0, 10.0):
        s = summary(d, step)
        rows.append({"step_s": step, "events_median": s["events"].median(), "events_p90": s["events"].quantile(0.9),
                     "share_0_events": (s["events"] == 0).mean(), "share_le1_event": (s["events"] <= 1).mean(),
                     "gross_over_net": s["gross"].sum() / max(s["net"].sum(), 1)})
    print(symbol, date, f"{len(d):,} messages")
    print(pd.DataFrame(rows).round(3).to_string(index=False))


if __name__ == "__main__":
    main()
