"""발굴 구간에서 주문·손익을 보지 않고 두 지표의 반복 변화 경로를 찾는다."""
from itertools import combinations
from pathlib import Path

import numpy as np

from . import catalog, data, market_wide
from .config import BACKTEST_CACHE_ROOT, TICK_ROOT


FEATURES = ("book_imbalance", "spread_ticks", "mid_return_20t_bps", "signed_aggr_flow_20")
STEPS = (20, 100)


def _features(arrays, include_market):
    names = FEATURES + (("market_signed_flow_60s",) if include_market else ())
    values = catalog.compute_features(names, catalog.Book(arrays))
    if "signed_aggr_flow_20" in values:
        volume = np.asarray(arrays["buy_volume"]) + np.asarray(arrays["sell_volume"])
        values["signed_aggr_flow_20"][~(catalog.rolling_sum(volume, 20) > 0)] = np.nan
    return values


def _paths(values, step):
    # t-2k, t-k, t 의 두 변화 부호를 0~8로 부호화한다. 앞 20틱은 준비 구간.
    anchors = np.arange(20 + 2 * step, len(values), 2 * step + 1)
    a, b, c = values[anchors - 2 * step], values[anchors - step], values[anchors]
    valid = np.isfinite(a) & np.isfinite(b) & np.isfinite(c)
    code = np.full(len(anchors), -1, dtype=np.int8)
    code[valid] = (np.sign(b[valid] - a[valid]) + 1) * 3 + np.sign(c[valid] - b[valid]) + 1
    return anchors, code


def _directions(code):
    return [code // 3 - 1, code % 3 - 1]


def discover(members_by_date, root):
    """Read one symbol-day at a time. Keep counts and at most two examples per path."""
    counts, totals, coverage = {}, {}, {}
    loaded = missing = 0
    for date, members in sorted(members_by_date.items()):
        # 다른 데이터 루트의 시장 집계를 섞거나 발굴 중 전 종목 캐시를 새로 만들지 않는다.
        include_market = (Path(root).resolve() == Path(TICK_ROOT).resolve()
                          and market_wide._cache_path(date, BACKTEST_CACHE_ROOT).is_file())
        for symbol in sorted(set(members)):
            try:
                arrays, _ = data.load(symbol, date, root)
            except FileNotFoundError:
                missing += 1
                continue
            values = _features(arrays, include_market)
            loaded += 1
            for name, series in values.items():
                if np.isfinite(series).any():
                    coverage[name] = coverage.get(name, 0) + 1
            for step in STEPS:
                paths = {name: _paths(series, step) for name, series in values.items()}
                for left, right in combinations(paths, 2):
                    anchors, a = paths[left]
                    _, b = paths[right]
                    valid = (a >= 0) & (b >= 0)
                    pair = (left, right, step)
                    totals[pair] = totals.get(pair, 0) + int(valid.sum())
                    codes, first, frequencies = np.unique(
                        a[valid] * 9 + b[valid], return_index=True, return_counts=True)
                    ticks = anchors[valid][first]
                    for code, tick, n in zip(codes.tolist(), ticks.tolist(), frequencies.tolist()):
                        if code == 4 * 9 + 4:  # 두 지표 모두 정지
                            continue
                        key = (pair, code)
                        if key not in counts:
                            counts[key] = {"step_ticks": step,
                                "changes": {left: _directions(code // 9), right: _directions(code % 9)},
                                "occurrences": 0, "symbol_days": 0, "examples": []}
                        row = counts[key]
                        row["occurrences"] += n
                        row["symbol_days"] += 1
                        if len(row["examples"]) < 2:
                            row["examples"].append({"symbol": symbol, "date": date, "anchor_tick": tick})
            del arrays, values
    if not loaded:
        raise ValueError("Market Discovery에서 읽을 수 있는 발굴 구간 종목·날짜가 없다")
    patterns = [{**row, "observed_windows": totals[pair]} for (pair, _), row in counts.items()
                if row["occurrences"] >= 3]
    patterns.sort(key=lambda row: (-row["symbol_days"], -row["occurrences"]))
    return {"schema": "market_discovery.v1", "dates": sorted(members_by_date),
            "loaded_symbol_days": loaded, "missing_symbol_days": missing, "feature_symbol_days": coverage,
            "steps_ticks": list(STEPS), "min_occurrences": 3, "patterns": patterns[:8]}
