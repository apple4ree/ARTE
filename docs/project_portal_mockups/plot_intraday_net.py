"""창(run) 단위 장중 누적 net 그림을 만든다. 미팅 페이지에 붙이는 용도다.

알고리즘 하나짜리 그림은 포털 상세 페이지가 SVG 로 직접 그린다(performance.js).
여기서는 같은 데이터(performance-intraday/*.json)를 창 단위로 합쳐 그린다.

    python3 plot_intraday_net.py PREREG2-W1A
    python3 plot_intraday_net.py            # 창 목록만 보여준다
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

SITE = Path(__file__).parent / "hybrid_site"
INDEX_PATH = SITE / "performance-index.json"
PAYLOAD_PATH = SITE / "evaluation-trade-replay.json"
INTRADAY_DIR = SITE / "performance-intraday"

BIN_MINUTES = 5
SESSION_MINUTES = 390
STAGES = [
    ("discovery", "발굴", "#8c9aa8", "--"),
    ("validation", "Validation", "#c2711c", "-."),
    ("oos", "OOS", "#123b64", "-"),
    ("exploration", "탐색", "#a83d3d", ":"),
]


def windows() -> dict[str, tuple[str, list[str]]]:
    """창 id -> (라벨, 성과 표에 실린 algorithm_id 목록)"""
    index = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    listed = {a["algorithm_id"] for g in index["hierarchy"] for w in g["windows"] for a in w["algorithms"]}
    payload = json.loads(PAYLOAD_PATH.read_text(encoding="utf-8"))
    found: dict[str, tuple[str, list[str]]] = {}
    for group in payload["hierarchy"]:
        for window in group.get("windows", []):
            ids = [a["algorithm_id"] for a in window.get("algorithms", []) if a["algorithm_id"] in listed]
            if ids:
                found[window.get("id") or group["id"]] = (window.get("label") or group["label"], ids)
    return found


def main() -> None:
    found = windows()
    if len(sys.argv) < 2:
        print("창 목록:")
        for key, (label, ids) in found.items():
            print(f"  {key:36s} {len(ids):4d}행  {label}")
        return

    key = sys.argv[1]
    if key not in found:
        raise SystemExit(f"모르는 창: {key}")
    label, ids = found[key]

    bins = SESSION_MINUTES // BIN_MINUTES
    net: dict[str, np.ndarray] = defaultdict(lambda: np.zeros(bins))
    fills: dict[str, np.ndarray] = defaultdict(lambda: np.zeros(bins, dtype=int))
    used = 0
    for algorithm_id in ids:
        path = INTRADAY_DIR / f"{algorithm_id}.json"
        if not path.exists():
            continue
        used += 1
        for stage, block in json.loads(path.read_text(encoding="utf-8"))["stages"].items():
            cumulative = np.asarray(block["cum_net"], dtype=float)
            net[stage] += np.diff(cumulative, prepend=0.0)
            fills[stage] += np.asarray(block["fills"], dtype=int)

    plt.rcParams.update({"font.family": "Noto Sans CJK JP", "axes.linewidth": 1.2, "pdf.fonttype": 42})
    fig, (ax, hist) = plt.subplots(
        2, 1, figsize=(10.5, 6.2), sharex=True,
        gridspec_kw={"height_ratios": [3.1, 1.0], "hspace": 0.08})
    for panel in (ax, hist):
        panel.axvspan(0, 10, color="#fff2d6", zorder=0)
    ax.axhline(0, color="#8c9aa8", linewidth=1.0, linestyle=":", zorder=2)

    edges = np.arange(0, SESSION_MINUTES, BIN_MINUTES)
    for stage, name, color, style in STAGES:
        if stage not in net:
            continue
        cumulative = np.cumsum(net[stage])
        ax.plot(edges, cumulative, color=color, linestyle=style, linewidth=2.4, zorder=3,
                label=f"{name} {cumulative[-1]:+,.0f} bps · {fills[stage].sum():,}건")
        hist.step(edges, fills[stage], where="post", color=color, linewidth=1.6)

    ax.set_xlim(0, SESSION_MINUTES)
    ticks = np.arange(0, SESSION_MINUTES + 1, 60)
    hist.set_xticks(list(ticks) + [SESSION_MINUTES])
    hist.set_xticklabels([f"{9 + t // 60:02d}:{t % 60:02d}" for t in ticks] + ["15:30"], fontsize=14)
    hist.set_yscale("log")
    hist.set_ylabel("체결 / 5분", fontsize=13)
    hist.set_xlabel("장중 시각", fontsize=17)
    hist.grid(axis="y", color="#e7ecf1", linewidth=0.9)
    hist.tick_params(labelsize=13)
    ax.set_ylabel("누적 net (bps)", fontsize=17)
    ax.set_title(f"{label} · 알고리즘 {used}개 합산", fontsize=15, color="#5f7184")
    ax.tick_params(axis="y", labelsize=14)
    ax.grid(axis="y", color="#e7ecf1", linewidth=0.9)
    ax.legend(fontsize=13, loc="best", framealpha=0.95)

    stem = f"intraday-{key.lower().replace('_', '-')}"
    fig.tight_layout()
    fig.savefig(SITE / f"{stem}.png", dpi=150)
    fig.savefig(SITE / f"{stem}.pdf")
    print(f"{stem}.png · {stem}.pdf 저장 · 알고리즘 {used}/{len(ids)}개 합산")


if __name__ == "__main__":
    main()
