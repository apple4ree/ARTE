"""09/29 미팅 페이지 데이터·그림 생성.

부모 결과는 미국 2/2/2일 run(research_20260919T114447Z), 정제는 4/4/4일 run(20260928T054203Z)에서 읽는다.
두 run 은 기간·수수료가 다르므로 페이지에서 그대로 밝힌다.
"""
from __future__ import annotations
import json, pathlib, glob
import numpy as np, pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

plt.rcParams["font.family"] = "Noto Sans CJK JP"
plt.rcParams["axes.unicode_minus"] = False

REPO = pathlib.Path("/home/dgu/tick/proj_claude_tick_finance")
EXP = REPO / "framework/Experiments/databento_us_split_20260918"
RUN2 = EXP / "research_20260919T114447Z"          # 2/2/2 · 수수료 1.0bp
RUN4 = EXP / "research_20260928T054203Z"          # 4/4/4 · 수수료 2.5bp · 정제 있음
OUT = REPO / "docs/project_portal_mockups/hybrid_site/2026-09-29-meeting"
OUT.mkdir(parents=True, exist_ok=True)

BLUE, BROWN, GREY = "#2563eb", "#b45309", "#94a3b8"
PALETTE = ["#2563eb", "#0891b2", "#7c3aed", "#b45309", "#be123c", "#15803d"]

def stage_rows(run: pathlib.Path, stage: str) -> list[dict]:
    out = []
    for f in sorted(glob.glob(str(run / stage / "units/*/summary.json"))):
        s = json.loads(open(f).read()); m = (s.get("metrics") or {}).get("portfolio") or {}
        out.append({"strategy": f.split("units/")[1].split("/")[0], "net": m.get("net_pnl_krw"),
                    "fills": m.get("fills"), "win_rate": m.get("win_rate"),
                    "mean_net": m.get("mean_net_pnl_krw"), "mdd": m.get("max_drawdown")})
    return out

def discovery_best(run: pathlib.Path) -> dict[str, dict]:
    out = {}
    for f in sorted(glob.glob(str(run / "02_discovery/units/*/optuna_study.json"))):
        s = json.loads(open(f).read()); sid = f.split("units/")[1].split("/")[0]
        done = [t for t in s.get("trials", []) if t["state"] == "COMPLETE"]
        if not done: continue
        b = max(done, key=lambda x: x["value"])
        out[sid] = {"value": b["value"], "params": b["parameters"], "trials": len(s.get("trials", [])),
                    "complete": len(done), "positive": sum(1 for t in done if t["value"] > 0),
                    "grid": s.get("total_grid_size")}
    return out

def curve(run: pathlib.Path, stage: str, contract_hint: str | None = None) -> dict[str, pd.DataFrame]:
    """계약별 자산곡선. 행이 많아 초 단위로 줄인다."""
    out = {}
    for f in sorted(glob.glob(str(run / stage / "**/portfolio/*/equity.parquet"), recursive=True)):
        sm = pathlib.Path(f).parent / "summary.json"
        if not sm.is_file(): continue
        cid = json.loads(sm.read_text()).get("contract_id") or pathlib.Path(f).parent.name
        df = pd.read_parquet(f, columns=["date", "time", "equity_krw"])
        df["sec"] = df["time"].astype(np.int64)
        df = df.groupby(["date", "sec"], as_index=False)["equity_krw"].last()
        out[cid] = df
    return out


def per_day(run: pathlib.Path, stage: str) -> pd.DataFrame:
    """계약-날짜별 net. 원장에서 직접 센다."""
    f = list(glob.glob(str(run / stage / "**/ledger.parquet"), recursive=True))
    f = [x for x in f if "/portfolio/" not in x] or f
    if not f: return pd.DataFrame()
    df = pd.read_parquet(f[0], columns=["contract_id", "date", "status", "net_pnl_krw"])
    df = df[df["status"] == "FILLED"]
    g = df.groupby(["contract_id", "date"], as_index=False).agg(net=("net_pnl_krw", "sum"),
                                                                fills=("net_pnl_krw", "size"))
    g["strategy"] = g["contract_id"].str.split("__V").str[0]
    return g


def trade_stats(run: pathlib.Path, stage: str) -> pd.DataFrame:
    f = [x for x in glob.glob(str(run / stage / "**/ledger.parquet"), recursive=True) if "/portfolio/" not in x]
    if not f: return pd.DataFrame()
    df = pd.read_parquet(f[0])
    df = df[df["status"] == "FILLED"].copy()
    df["strategy"] = df["contract_id"].str.split("__V").str[0]
    df["hold"] = df["exit_time"] - df["fill_time"]
    rows = []
    for sid, g in df.groupby("strategy"):
        reasons = g["exit_reason"].astype(str).value_counts(normalize=True) * 100
        rows.append({"strategy": sid, "fills": len(g), "win": (g["net_pnl_krw"] > 0).mean() * 100,
                     "hold_med": g["hold"].median(),
                     "net_bps_med": g["net_bps"].median() if "net_bps" in g else np.nan,
                     "trailing%": float(reasons[reasons.index.str.startswith("trailing")].sum()),
                     "horizon%": float(reasons[reasons.index.str.startswith("horizon")].sum())})
    return pd.DataFrame(rows).sort_values("strategy")


def fig_intraday(curves: dict[str, pd.DataFrame], title: str, path: pathlib.Path, start: float):
    fig, ax = plt.subplots(figsize=(11, 4.2), dpi=140)
    for i, (cid, df) in enumerate(sorted(curves.items())):
        sid = cid.split("__V")[0]
        d = df.copy()
        d["t"] = d.groupby("date").cumcount()
        # 날짜를 이어 붙여 한 줄로 본다
        offset, xs, ys = 0, [], []
        for date, gg in d.groupby("date", sort=True):
            xs.extend(np.arange(len(gg)) + offset); ys.extend(gg["equity_krw"].to_numpy()); offset += len(gg)
        ax.plot(xs, np.array(ys) - start, lw=1.1, color=PALETTE[i % len(PALETTE)], label=sid)
    ax.axhline(0, color=GREY, lw=0.8, ls="--")
    ax.set_title(title, fontsize=11)
    ax.set_xlabel("장중 경과 (초 단위 표본, 날짜를 이어 붙임)", fontsize=9)
    ax.set_ylabel("누적 net ($)", fontsize=9)
    ax.legend(fontsize=8, ncol=3, frameon=False)
    ax.grid(alpha=.25)
    fig.tight_layout(); fig.savefig(path); plt.close(fig)


def fig_perday(frames: dict[str, pd.DataFrame], path: pathlib.Path):
    stages = list(frames)
    fig, axes = plt.subplots(1, len(stages), figsize=(4.2 * len(stages), 3.8), dpi=140, sharey=True)
    if len(stages) == 1: axes = [axes]
    for ax, stage in zip(axes, stages):
        g = frames[stage]
        if g.empty: continue
        pivot = g.pivot_table(index="date", columns="strategy", values="net", aggfunc="sum").fillna(0)
        pivot.plot(kind="bar", ax=ax, width=.8, color=PALETTE[:pivot.shape[1]], legend=(ax is axes[0]))
        ax.axhline(0, color="#111", lw=.8)
        ax.set_title(stage, fontsize=10); ax.set_xlabel(""); ax.grid(axis="y", alpha=.25)
        if ax is axes[0]:
            ax.set_ylabel("net ($)", fontsize=9); ax.legend(fontsize=7, ncol=2, frameon=False)
        ax.tick_params(axis="x", rotation=45, labelsize=8)
    fig.tight_layout(); fig.savefig(path); plt.close(fig)


def fig_parent_child(run4: pathlib.Path, path: pathlib.Path):
    """부모와 자식의 발굴 성적 대조 (4/4/4 run)."""
    parents = discovery_best(run4)
    kids = {}
    for f in sorted(glob.glob(str(run4 / "03_refinement/rounds/*/*/*/candidates/*/optuna_study.json"))):
        s = json.loads(open(f).read()); sid = f.split("candidates/")[1].split("/")[0]
        done = [t for t in s.get("trials", []) if t["state"] == "COMPLETE"]
        if done:
            kids[sid] = max(t["value"] for t in done)
    names, vals, kind = [], [], []
    for sid in sorted(parents):
        names.append(sid); vals.append(parents[sid]["value"]); kind.append("부모")
        for k in sorted(kids):
            if k.startswith(sid + "__"):
                names.append(k.replace(sid + "__", "└ ")); vals.append(kids[k]); kind.append("자식")
    fig, ax = plt.subplots(figsize=(9, max(3, .45 * len(names))), dpi=140)
    colors = [BLUE if k == "부모" else BROWN for k in kind]
    ax.barh(range(len(names)), vals, color=colors)
    ax.set_yticks(range(len(names))); ax.set_yticklabels(names, fontsize=9)
    ax.invert_yaxis(); ax.axvline(0, color="#111", lw=.8)
    ax.set_xlabel("발굴 구간 최고 net ($)", fontsize=9); ax.grid(axis="x", alpha=.25)
    ax.set_title("부모(파랑) vs 정제 자식(갈색) · 발굴 4일 · 수수료 2.5bp", fontsize=11)
    fig.tight_layout(); fig.savefig(path); plt.close(fig)
    return parents, kids


def fig_stage_bars(rows: dict[str, list[dict]], path: pathlib.Path):
    stages = list(rows)
    strategies = sorted({r["strategy"] for r in rows[stages[0]]})
    fig, ax = plt.subplots(figsize=(10, 4), dpi=140)
    w = .8 / len(stages)
    for i, st in enumerate(stages):
        m = {r["strategy"]: (r["net"] or 0) for r in rows[st]}
        ax.bar([x + i * w for x in range(len(strategies))], [m.get(s, 0) for s in strategies],
               width=w, label=st, color=PALETTE[i])
    ax.set_xticks([x + .4 - w / 2 for x in range(len(strategies))])
    ax.set_xticklabels(strategies, fontsize=9)
    ax.axhline(0, color="#111", lw=.8); ax.grid(axis="y", alpha=.25)
    ax.set_ylabel("net ($)", fontsize=9); ax.legend(fontsize=9, frameon=False)
    ax.set_title("구간별 net · 미국 2/2/2일 · 수수료 1.0bp · 자본 $1M", fontsize=11)
    fig.tight_layout(); fig.savefig(path); plt.close(fig)


def main():
    data = {}
    data["final"] = stage_rows(RUN2, "06_final")
    data["validation"] = stage_rows(RUN2, "05_validation")
    data["discovery_best"] = discovery_best(RUN2)
    data["trade_stats"] = trade_stats(RUN2, "06_final").to_dict("records")
    frames = {"발굴 2일": per_day(RUN2, "02_discovery"), "검증 2일": per_day(RUN2, "05_validation"),
              "Final 2일": per_day(RUN2, "06_final")}
    frames = {k: v for k, v in frames.items() if not v.empty}
    fig_perday(frames, OUT / "perday.png")
    data["perday"] = {k: v.to_dict("records") for k, v in frames.items()}
    rows = {"발굴": [{"strategy": k, "net": v["value"]} for k, v in data["discovery_best"].items()],
            "검증": data["validation"], "Final": data["final"]}
    fig_stage_bars(rows, OUT / "stage-net.png")
    fig_intraday(curve(RUN2, "06_final"), "Final 2일 · 장중 누적 net (전략 6개)", OUT / "intraday-final.png", 1_000_000.0)
    fig_intraday(curve(RUN2, "05_validation"), "검증 2일 · 장중 누적 net", OUT / "intraday-validation.png", 1_000_000.0)
    parents, kids = fig_parent_child(RUN4, OUT / "parent-child.png")
    data["parents4"], data["kids4"] = parents, kids
    (OUT / "data.json").write_text(json.dumps(data, ensure_ascii=False, indent=1, default=float))
    print("그림", sorted(p.name for p in OUT.glob("*.png")))
    print("동결 전략", len(data["final"]), "· 정제 자식", len(kids))


if __name__ == "__main__":
    main()


def fig_trade_profile(run: pathlib.Path, path: pathlib.Path):
    """거래 기록: 보유 시간 분포와 체결당 net 분포."""
    f = [x for x in glob.glob(str(run / "06_final/**/ledger.parquet"), recursive=True) if "/portfolio/" not in x]
    df = pd.read_parquet(f[0]); df = df[df["status"] == "FILLED"].copy()
    df["hold"] = df["exit_time"] - df["fill_time"]
    fig, axes = plt.subplots(1, 3, figsize=(13, 3.6), dpi=140)
    axes[0].hist(df["hold"].clip(0, 900), bins=60, color=BLUE)
    axes[0].set_title("보유 시간 (초)", fontsize=10); axes[0].set_yscale("log")
    axes[1].hist(df["net_bps"].clip(-60, 60), bins=80, color=BLUE)
    axes[1].axvline(0, color="#111", lw=.8)
    axes[1].set_title("체결당 net (bps)", fontsize=10); axes[1].set_yscale("log")
    top = df["exit_reason"].astype(str).value_counts(normalize=True).head(6) * 100
    axes[2].barh(range(len(top)), top.to_numpy(), color=BROWN)
    axes[2].set_yticks(range(len(top))); axes[2].set_yticklabels(top.index, fontsize=8)
    axes[2].invert_yaxis(); axes[2].set_title("청산 사유 (%)", fontsize=10)
    for ax in axes: ax.grid(alpha=.25)
    fig.tight_layout(); fig.savefig(path); plt.close(fig)
    by_symbol = (df.groupby("symbol").agg(fills=("net_pnl_krw", "size"), net=("net_pnl_krw", "sum"),
                                          win=("net_pnl_krw", lambda s: (s > 0).mean() * 100))
                 .sort_values("net", ascending=False))
    return by_symbol
