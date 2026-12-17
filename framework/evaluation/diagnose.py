"""발굴 장부의 손익·미체결·호가 변화를 정제 Agent에 전달한다."""

from __future__ import annotations

import copy
from pathlib import Path
from collections import Counter, OrderedDict
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

from .. import catalog, data as tickdata
from ..execution import ledger
from . import outcome
from ..config import sha256_json
from ..execution.ledger import FILLED
from .outcome import (COHORTS, COST_INSUFFICIENT, EARLY_RECOVERY_LATE_REVERSAL,
                      FAILURE_COHORTS, NET_RECOVERY, PERSISTENT_ADVERSE)


ROUTE_ENTRY = "ENTRY_GUARD"
ROUTE_FIXED_EXIT = "FIXED_EXIT_DIAGNOSTIC"
ROUTE_COST = "OUT_OF_LOOP_COST_RESEARCH"
ROUTE_REFUTED = "HYPOTHESIS_REFUTED"
ROUTE_NOTHING = "NO_FAILING_DECISIONS"

ROUTE_BY_COHORT = {
    PERSISTENT_ADVERSE: ROUTE_ENTRY,
    EARLY_RECOVERY_LATE_REVERSAL: ROUTE_FIXED_EXIT,
    COST_INSUFFICIENT: ROUTE_COST,
}

# 가설 기각 임계. 발견이 아니라 정책 선택이므로 이름을 붙여 인자로 둔다.
REFUTED_RECOVERY_RATE = 0.01
REFUTED_ADVERSE_RATE = 0.90


def route(frame: pd.DataFrame, *, recovery_rate: float = REFUTED_RECOVERY_RATE,
          adverse_rate: float = REFUTED_ADVERSE_RATE) -> dict[str, Any]:
    """체결 후 가격 경로를 분류한다. 실제 계좌의 손실 집계와 구분한다."""
    filled = frame.loc[frame["status"].eq(FILLED)] if len(frame) else frame
    counts = Counter(str(v) for v in filled["cohort"]) if len(filled) else Counter()
    total = sum(counts[c] for c in COHORTS)

    verdict: dict[str, Any] = {"refuted": False, "fills": total}
    if total:
        recovered = counts[NET_RECOVERY] / total
        adverse = counts[PERSISTENT_ADVERSE] / total
        verdict.update({
            "recovery_rate": recovered, "persistent_adverse_rate": adverse,
            "thresholds": {"recovery_below": recovery_rate, "adverse_above": adverse_rate},
            "refuted": bool(recovered < recovery_rate and adverse > adverse_rate),
        })
        verdict["reason"] = ("예측한 움직임이 없다. 타이밍 문제가 아니다"
                             if verdict["refuted"] else
                             "가드가 고를 만큼 회복하는 체결이 있다")

    failures = {c: counts[c] for c in FAILURE_COHORTS}
    if not total:
        primary = ROUTE_NOTHING
    elif verdict["refuted"]:
        primary = ROUTE_REFUTED
    elif not any(failures.values()):
        primary = ROUTE_NOTHING
    else:
        primary = ROUTE_BY_COHORT[max(failures, key=lambda c: failures[c])]

    return {"route": primary, "cohort_counts": dict(counts), "failures": failures,
            "verdict": verdict,
            "decision_sha256": sha256_json({"counts": dict(counts), "route": primary})[:16]}


def _loss_ledger_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """정제 전 부모 전략의 청산 결과를 기록한 장부를 사용한다."""
    if not len(frame):
        return frame
    if "cohort" not in frame.columns:
        raise RuntimeError("원장에 fixed-exit loss ledger cohort가 없다")
    return frame


# Keep only small path summaries; full-day arrays are released after each group.
_POST_ENTRY_CACHE = OrderedDict()


def _post_entry_feature_changes(frame, features, root):
    filled = frame.loc[frame.get("status", pd.Series(index=frame.index, dtype=object)).eq(ledger.FILLED)]
    rows = filled.to_dict(orient="records")
    key = (str(Path(root).resolve()), tuple(sorted(features)), outcome.PRIMARY_HORIZON_SECONDS,
           id(tickdata.load), id(catalog.compute_features), sha256_json([
               {name: row.get(name) for name in ("symbol", "date", "fill_tick", "entry_tick")}
               for row in rows]))
    cached = _POST_ENTRY_CACHE.get(key)
    if cached is not None:
        try:
            valid = all((Path(path).stat().st_size, Path(path).stat().st_mtime_ns) == identity
                        for path, identity in cached[1].items())
        except OSError:
            valid = False
        if valid:
            _POST_ENTRY_CACHE.move_to_end(key)
            return copy.deepcopy(cached[0])
        del _POST_ENTRY_CACHE[key]

    groups = {}
    for index, row in enumerate(rows):
        try:
            groups.setdefault((str(row["symbol"]), str(row["date"])), []).append((index, row))
        except KeyError:
            continue
    contributions = [None] * len(rows)
    sources = {}
    cacheable = True
    for (symbol, date), group in groups.items():
        try:
            arrays, source = tickdata.load(symbol, date, Path(root))
            values = catalog.compute_features(features, catalog.Book(arrays))
            time_s = np.asarray(arrays["time_s"], dtype=float)
        except (FileNotFoundError, KeyError, ValueError, tickdata.InsufficientQuoteData):
            cacheable = False
            continue
        try:
            stat = Path(source).stat()
            sources[str(Path(source).resolve())] = (stat.st_size, stat.st_mtime_ns)
        except OSError:
            cacheable = False
        for index, row in group:
            try:
                start = int(row.get("fill_tick", row.get("entry_tick", 0)))
                if start < 0 or start >= len(time_s):
                    continue
                end = min(len(time_s) - 1, int(np.searchsorted(
                    time_s, time_s[start] + outcome.PRIMARY_HORIZON_SECONDS, side="left")))
                delta = {}
                for feature, series in values.items():
                    if start < len(series) and end < len(series):
                        before, after = float(series[start]), float(series[end])
                        if np.isfinite(before) and np.isfinite(after):
                            delta[str(feature)] = after - before
                contributions[index] = delta
            except (KeyError, ValueError):
                continue
        del arrays, values, time_s
    # Preserve the original trade order, including floating-point reduction order.
    totals = {feature: [] for feature in sorted(features)}
    paths_used = 0
    for delta in contributions:
        if delta is not None:
            paths_used += 1
            for feature, value in delta.items():
                totals[feature].append(value)
    result = {"paths_used": paths_used, "changes": [
        {"feature": feature, "mean_change": float(np.mean(values)), "observations": len(values)}
        for feature, values in sorted(totals.items()) if values
    ]}
    if cacheable:
        _POST_ENTRY_CACHE[key] = (copy.deepcopy(result), sources)
        while len(_POST_ENTRY_CACHE) > 2:
            _POST_ENTRY_CACHE.popitem(last=False)
    return result


def _standardized_difference(loss_values: pd.Series, profit_values: pd.Series) -> float | None:
    """(수익군 평균 − 손실군 평균) / 합동 표준편차. 표본이 2개 미만이거나 퍼짐이 0이면 None."""
    n1, n2 = len(loss_values), len(profit_values)
    if n1 < 2 or n2 < 2:
        return None
    s1, s2 = float(loss_values.std(ddof=1)), float(profit_values.std(ddof=1))
    pooled = (((n1 - 1) * s1 ** 2 + (n2 - 1) * s2 ** 2) / (n1 + n2 - 2)) ** 0.5
    if not np.isfinite(pooled) or pooled <= 0.0:
        return None
    return float((profit_values.mean() - loss_values.mean()) / pooled)


def _feature_contrasts(frame: pd.DataFrame, features: Sequence[str],
                       nonpositive: pd.Series, profitable: pd.Series) -> list[dict[str, Any]]:
    rows = []
    for feature in features:
        values = pd.to_numeric(frame[feature], errors="coerce")
        loss_values = values.loc[nonpositive & values.notna()]
        profit_values = values.loc[profitable & values.notna()]
        rows.append({
            "feature": feature,
            "nonpositive_observations": int(len(loss_values)),
            "profitable_observations": int(len(profit_values)),
            "nonpositive_median": (float(loss_values.median()) if len(loss_values) else None),
            "profitable_median": (float(profit_values.median()) if len(profit_values) else None),
            "nonpositive_mean": (float(loss_values.mean()) if len(loss_values) else None),
            "profitable_mean": (float(profit_values.mean()) if len(profit_values) else None),
            "nonpositive_std": (float(loss_values.std(ddof=1)) if len(loss_values) > 1 else None),
            "profitable_std": (float(profit_values.std(ddof=1)) if len(profit_values) > 1 else None),
            "standardized_difference": _standardized_difference(loss_values, profit_values),
        })
    return rows


QUANTILE_BIN_COUNT = 5


def _feature_quantile_bins(filled: pd.DataFrame, features: Sequence[str]) -> list[dict[str, Any]]:
    """체결을 feature 값 순으로 5등분해 구간마다 체결수·원화 순손익·승률. 어디를 자르면 남는지 보는 표.

    구간 1 이 가장 낮은 값, 5 가 가장 높은 값. 값이 같은 행은 순서로 갈라 구간 크기를 맞춘다.
    """
    out = []
    if len(filled) < QUANTILE_BIN_COUNT:
        return out
    for feature in features:
        values = pd.to_numeric(filled[feature], errors="coerce")
        ok = values.notna()
        if ok.sum() < QUANTILE_BIN_COUNT:
            continue
        ranks = values.loc[ok].rank(method="first")
        bins = pd.qcut(ranks, QUANTILE_BIN_COUNT, labels=False) + 1
        rows = []
        for label in range(1, QUANTILE_BIN_COUNT + 1):
            mask = bins.eq(label)
            krw = filled.loc[mask.index[mask], "_net_krw"]
            rows.append({"bin": label, "fills": int(mask.sum()),
                         "value_min": float(values.loc[mask.index[mask]].min()),
                         "value_max": float(values.loc[mask.index[mask]].max()),
                         "net_pnl_krw": float(krw.sum()),
                         "win_share": float((krw > 0.0).mean()) if len(krw) else None})
        out.append({"feature": feature, "bins": rows})
    return out


def _exit_reason_breakdown(filled: pd.DataFrame) -> list[dict[str, Any]]:
    """청산 이유별 체결수·원화 순손익·전체 손실 중 비중·승률. 손실이 어느 출구에서 나는지."""
    if "exit_reason" not in filled.columns or not len(filled):
        return []
    reason = filled["exit_reason"].fillna("UNKNOWN").astype(str)
    krw = filled["_net_krw"]
    total_loss = float(krw.loc[krw < 0.0].sum())
    out = []
    for name, group in filled.groupby(reason):
        g_krw = group["_net_krw"]
        out.append({
            "exit_reason": str(name), "fills": int(len(group)),
            "net_pnl_krw": float(g_krw.sum()),
            "loss_share": (float(g_krw.loc[g_krw < 0.0].sum() / total_loss) if total_loss < 0.0 else None),
            "win_share": float((g_krw > 0.0).mean()),
        })
    out.sort(key=lambda r: r["net_pnl_krw"])
    return out


def _latency_profile(frame: pd.DataFrame, latency_ms: float) -> dict[str, Any]:
    """주문 지연의 흔적. 진입 주문이 끝난 사유와, 신호 틱→체결 틱 사이 매수 1호가 이동별 net."""
    status = frame.get("status", pd.Series(index=frame.index, dtype=object)).astype(str)
    reason = frame.get("entry_order_terminal_status", pd.Series(index=frame.index, dtype=object))
    filled = status.eq(ledger.FILLED)
    move = pd.to_numeric(frame.get("fill_slippage_bps", pd.Series(index=frame.index, dtype=float)),
                         errors="coerce").loc[filled]
    net = pd.to_numeric(frame.get("net_pnl_krw", pd.Series(index=frame.index, dtype=float)),
                        errors="coerce").loc[filled]
    wait = (pd.to_numeric(frame.get("fill_time", pd.Series(index=frame.index, dtype=float)), errors="coerce")
            - pd.to_numeric(frame.get("entry_time", pd.Series(index=frame.index, dtype=float)), errors="coerce")).loc[filled]
    part = lambda mask: {"fills": int(mask.sum()), "net_pnl_krw": float(net.loc[mask].sum())}
    return {
        "order_latency_ms": float(latency_ms or 0.0),
        "unfilled_by_reason": reason.loc[status.eq(ledger.UNFILLED)].fillna("UNKNOWN").astype(str)
                                    .value_counts().to_dict(),
        "signal_to_fill_seconds_median": float(wait.median()) if wait.notna().any() else None,
        "bid_move_signal_to_fill_bps_median": float(move.median()) if move.notna().any() else None,
        "bid_up": part(move.gt(0.0)), "bid_same": part(move.eq(0.0)), "bid_down": part(move.lt(0.0)),
    }


def _decision_summary(frame: pd.DataFrame) -> dict[str, Any]:
    """원장 행의 상태와 종료·금액 확인 집합을 구분한다. 누락 신호는 세지 않는다."""
    from .. import market
    from ..execution import fill
    numeric = lambda key: pd.to_numeric(frame.get(key, pd.Series(index=frame.index, dtype=float)), errors="coerce")
    status = frame.get("status", pd.Series(index=frame.index, dtype=object)).astype(str)
    filled, unfilled = status.eq(ledger.FILLED), status.eq(ledger.UNFILLED)
    net_bps = numeric("net_bps")
    executed, ordered = numeric("executed_quantity"), numeric("order_qty")
    terminal = frame.get("entry_order_terminal_status", pd.Series(index=frame.index, dtype=object))
    closed_unfilled = unfilled & executed.eq(0) & terminal.isin((
        fill.PRICE_CHANGED, fill.TIMEOUT, fill.END_OF_DATA, fill.SIGNAL_LOST,
        "REPLACED_BY_STRONGER", "SESSION_FLATTEN", "CANCEL_FOR_EXIT", "MARKET_IOC_END",
        "END_OF_DATA_BEFORE_ARRIVAL", "REJECTED_BELOW_ONE_SHARE", "REJECTED_SLOTS_FULL"))
    closed = filled | closed_unfilled
    net = numeric("net_pnl_krw")
    known = closed & np.isfinite(net).fillna(False)
    values = net.loc[known]
    mean = lambda mask: float(net.loc[mask].mean()) if mask.any() else None
    return {
        "rows": int(len(frame)), "filled": int(filled.sum()),
        "loss_or_flat_filled": int((filled & net_bps.le(0)).sum()),
        "profitable_filled": int((filled & net_bps.gt(0)).sum()),
        "unfilled": int(unfilled.sum()), "censored": int(status.eq(ledger.CENSORED).sum()),
        "unknown_status": int((~status.isin(ledger.STATUSES)).sum()),
        "entry_filled_orders": int(executed.gt(0).sum()) if np.isfinite(executed).fillna(False).all() else None,
        "partial_entries": int((executed.gt(0) & executed.lt(ordered - 1e-8)).sum())
            if np.isfinite(executed).fillna(False).all() and np.isfinite(ordered).fillna(False).all() else None,
        "closed_rows": int(closed.sum()), "completion_unknown_rows": int((~closed).sum()),
        "pnl": {"column": "net_pnl_krw", "unit": str(market.active().get("currency") or "KRW"),
            "rows": int(known.sum()), "missing_closed_rows": int((closed & ~known).sum()),
            "filled_rows": int((known & filled).sum()), "unfilled_rows": int((known & unfilled).sum()),
            "loss_rows": int(values.lt(0).sum()), "flat_rows": int(values.eq(0).sum()),
            "profit_rows": int(values.gt(0).sum()),
            "total": float(values.sum()) if len(values) else None, "mean_per_row": mean(known),
            "mean_per_filled_row": mean(known & filled), "mean_per_unfilled_row": mean(known & unfilled),
            "filled_share": float((known & filled).sum() / known.sum()) if known.any() else None},
    }


def _loss_ledger_profile(frame: pd.DataFrame, candidates: Sequence[Mapping[str, Any]], *,
                         accepted_guards: Sequence[Mapping[str, Any]],
                         primary_override: Mapping[str, Any] | None,
                         spec: Mapping[str, Any], root: Path) -> dict[str, Any]:
    """Agent가 손실 원인과 허용된 구조 후보를 연결할 수 있는 읽기 전용 요약."""
    features = {str((spec.get("semantic_invariants") or {}).get("canonical_feature") or "")}
    for candidate in [*candidates, *accepted_guards]:
        expression = candidate.get("expression", candidate) if isinstance(candidate, Mapping) else {}
        if isinstance(expression, Mapping) and expression.get("feature"):
            features.add(str(expression["feature"]))
    if isinstance(primary_override, Mapping) and primary_override.get("feature"):
        features.add(str(primary_override["feature"]))
    features.discard("")

    path_changes = _post_entry_feature_changes(frame, features, root)
    status = frame.get("status", pd.Series(index=frame.index, dtype=object)).astype(str)
    net = pd.to_numeric(frame.get("net_bps", pd.Series(index=frame.index, dtype=float)), errors="coerce")
    filled = status.eq(ledger.FILLED)
    diagnostic = frame.get("diagnostic_cohort", frame.get(
        "cohort", pd.Series(index=frame.index, dtype=object)))
    cohorts = diagnostic.fillna("UNKNOWN").astype(str).value_counts().to_dict()
    nonpositive = (filled & net.le(0.0)) | status.eq(ledger.UNFILLED)
    profitable = filled & net.gt(0.0)
    # 조건 대상이 못 되는 feature(가격 수준·중복 축·spread_bps 원값)는 대조표에서 뺀다.
    # 가격 수준의 이긴/진 중앙값 차이는 "어느 종목이 이겼나" 를 반영하는 노이즈인데,
    # 실측상 Agent 가 이것을 근거로 22회 지목했고 식에는 못 넣어 관찰만 흐렸다.
    contrast_features = [f for f in catalog.list_features()
                         if f in frame.columns and not catalog.condition_problem(f)]
    entry_feature_contrasts = _feature_contrasts(frame, contrast_features, nonpositive, profitable)
    net_krw = pd.to_numeric(frame.get("net_pnl_krw", pd.Series(index=frame.index, dtype=float)), errors="coerce")
    filled_frame = frame.loc[filled].assign(_net_krw=net_krw.loc[filled], _net_bps=net.loc[filled])
    # 금액 누락을 0이나 bps로 채우지 않는다. 기존 구간은 유효 금액이 모두 있을 때 유지한다.
    monetary_complete = len(filled_frame) > 0 and np.isfinite(filled_frame["_net_krw"]).fillna(False).all()
    return {
        "feature_quantile_bins": _feature_quantile_bins(filled_frame, contrast_features) if monetary_complete else [],
        "exit_reason_breakdown": _exit_reason_breakdown(filled_frame) if monetary_complete else [],
        "monetary_summary_unavailable": None if monetary_complete else "No FILLED rows or missing/nonfinite net_pnl_krw; bps are not monetary PnL.",
        "scope": "fixed canonical exit Discovery loss ledger",
        "decision_summary": _decision_summary(frame),
        "diagnostic_cohort_counts": {str(key): int(value) for key, value in cohorts.items()},
        "entry_feature_contrasts": entry_feature_contrasts,
        "post_entry_feature_changes": path_changes,
    }


def _catalog_context() -> dict[str, Any]:
    """Agent 어휘. 손으로 적지 않는다 — `catalog.agent_vocabulary()` 가 정본이다.

    구 구조에서 손수 적은 목록 때문에 사고가 났고(실행되지 않는 이름, 틀린 허용값),
    이 Workflow 도 같은 실수를 반복하고 있었다. 손수 목록은 `observed` 관측 범위와
    `threshold_policy` 를 통째로 버려서 Agent 가 스케일을 모르고 임계를 박았다.
    """
    vocabulary = catalog.agent_vocabulary(policy=catalog.agent_causal_policy(),
                                          visibility="grounding_visible")
    return {
        **vocabulary,
        "catalog_sha256": catalog.catalog_hash(),
        "catalog_policy_sha256": catalog.policy_hash(),
        "raw_causal_inputs": {
            "book_arrays_level_1_to_10": ["bid_price", "ask_price", "bid_qty", "ask_qty"],
            "current_tick_scalars": [
                "time_s", "local_time", "buy_volume", "sell_volume",
                "buy_max_price", "sell_min_price",
            ],
        },
    }
