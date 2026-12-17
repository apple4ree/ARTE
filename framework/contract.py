"""계약(표현식 트리)을 틱 위에서 실행한다.

구 `contract.py` 는 primitive 이름마다 if/elif 분기 14개를 들고 있었다. 여기서는
`catalog.FEATURES` 조회 한 번이다 — 분기를 지우는 것이 목적이 아니라, 이름이
레지스트리에만 있게 하는 것이 목적이다.

모든 연산자는 인과적이다. 틱 t 의 값이 t 이후를 보지 않는다.
"""

from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
import hashlib
import json
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd
from numba import njit

from . import catalog
from .config import sha256_json


ROLLING_QUANTILE_WINDOW = 100
_COMPARATORS = {"<": np.less, "<=": np.less_equal, ">": np.greater,
                ">=": np.greater_equal, "==": np.equal}


@lru_cache(maxsize=8192)
def _serialized_expression_hash(payload: str) -> str:
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _expression_key(expression) -> str:
    # Validated JSON expressions need no recursive numpy/Path/NaN conversion.
    # Serialize each time so callers that mutate a tree cannot get a stale key.
    try:
        payload = json.dumps(expression, ensure_ascii=False, sort_keys=True,
                             separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError):
        return sha256_json(expression)
    return _serialized_expression_hash(payload)


class ExpressionRuntime:
    """한 종목-일 위에서 표현식을 계산한다. feature 와 부분식을 한 번만 계산한다."""

    def __init__(self, data: Mapping[str, np.ndarray], *,
                 thresholds: Mapping[str, float | np.ndarray] | None = None,
                 precomputed_expressions: Mapping[str, np.ndarray] | None = None,
                 book: catalog.Book | None = None,
                 shared: dict[str, np.ndarray] | None = None) -> None:
        if book is not None and book.data is not data:
            raise ValueError("공유 Book이 다른 입력을 가리킨다")
        self.book = book if book is not None else catalog.Book(data)
        self.n = self.book.n
        # 이 소스에서 무엇이 왜 안 되는지. 조용히 빠지면 계약이 왜 죽었는지 알 수 없다.
        self.availability = {a.feature: a for a in
                             catalog.feature_availability(self.book.capabilities)}
        self._features: dict[str, np.ndarray] = {}
        # q 후보 묶음은 같은 입력식을 공유한다. threshold가 다른 비교 결과까지 공유하면
        # 안 되므로, 여기에는 q와 무관한 입력식 값만 caller가 넣는다.
        self._cache: dict[str, np.ndarray] = {
            str(key): np.asarray(value) for key, value in (precomputed_expressions or {}).items()
        }
        self.thresholds = dict(thresholds or {})
        # 같은 종목-일의 다른 계약과 나눠 쓰는 부분식. 미결정 임계가 없는 식만 넣는다 —
        # 임계가 든 식은 이름이 같아도 계약마다 q 가 달라 값이 다르다
        self.shared = shared

    def feature(self, name: str) -> np.ndarray:
        name = catalog.resolve(str(name))
        if name not in self._features:
            spec = catalog.FEATURES.get(name)
            if spec is None:
                raise KeyError(f"레지스트리에 없는 feature: {name}")
            state = self.availability[name]
            if not state.available:
                raise KeyError(f"{name} 은 이 소스에서 만들 수 없다: {state.reason}")
            self._features[name] = np.asarray(spec.compute(self.book), dtype=float)
        return self._features[name]

    def evaluate(self, expression: Mapping[str, Any]) -> np.ndarray:
        """표현식 트리 하나를 배열로. 불리언 노드면 bool 배열."""
        catalog.validate_expression(expression, allow_unresolved=bool(self.thresholds))
        key = _expression_key(expression)
        if key not in self._cache:
            if self.shared is not None and key in self.shared:
                self._cache[key] = self.shared[key]
                return self._cache[key]
            result = np.asarray(self._evaluate(expression))
            if result.shape != (self.n,):
                raise ValueError(f"표현식 {key[:12]} 가 {result.shape} 를 냈다. ({self.n},) 여야 한다")
            self._cache[key] = result
            if self.shared is not None and catalog.UNRESOLVED_PREFIX not in json.dumps(expression):
                self.shared[key] = result
        return self._cache[key]

    # -- 연산자 --------------------------------------------------------------
    def _evaluate(self, node: Mapping[str, Any]) -> np.ndarray:
        op = str(node["op"])
        method = getattr(self, f"_op_{op}", None)
        if method is None:
            raise ValueError(f"실행기가 모르는 연산자 {op}")
        return method(node)

    def _op_literal(self, node):
        return np.full(self.n, float(node["value"]), dtype=float)

    def _op_primitive(self, node):
        return self.feature(node["primitive_id"])

    def _op_raw(self, node):
        field = str(node["field"])
        if field not in self.book.data:
            raise KeyError(f"raw field가 이 소스에 없다: {field}")
        values = np.asarray(self.book.data[field], dtype=float)
        if field in {"bid_price", "ask_price", "bid_qty", "ask_qty"}:
            return values[:, int(node["level"]) - 1]
        return values

    def _op_compare(self, node):
        values = np.asarray(self.evaluate(node["input"]), dtype=float)
        threshold = self._threshold(node["value"])
        finite = np.isfinite(values)
        # NaN 은 어떤 비교도 통과시키지 않는다. 관측이 없는 것은 조건 충족이 아니다.
        return finite & _COMPARATORS[str(node["comparator"])](values, threshold)

    def _op_compare_values(self, node):
        left = np.asarray(self.evaluate(node["left"]), dtype=float)
        right = np.asarray(self.evaluate(node["right"]), dtype=float)
        finite = np.isfinite(left) & np.isfinite(right)
        return finite & _COMPARATORS[str(node["comparator"])](left, right)

    def _op_all(self, node):
        return np.column_stack([np.asarray(self.evaluate(a), dtype=bool)
                                for a in node["args"]]).all(axis=1)

    def _op_any(self, node):
        return np.column_stack([np.asarray(self.evaluate(a), dtype=bool)
                                for a in node["args"]]).any(axis=1)

    def _op_ratio(self, node):
        numerator = np.asarray(self.evaluate(node["numerator"]), dtype=float)
        denominator = np.asarray(self.evaluate(node["denominator"]), dtype=float)
        policy = str(node["zero_policy"])
        valid = np.isfinite(numerator) & np.isfinite(denominator) & (denominator != 0)
        if policy == "reject" and not valid.all():
            raise ValueError("ratio 분모가 0 이거나 결측인데 zero_policy=reject 다")
        out = np.zeros(self.n) if policy == "zero" else np.full(self.n, np.nan)
        out[valid] = numerator[valid] / denominator[valid]
        return out

    def _binary(self, node, operation):
        left = np.asarray(self.evaluate(node["left"]), dtype=float)
        right = np.asarray(self.evaluate(node["right"]), dtype=float)
        out = np.full(self.n, np.nan)
        valid = np.isfinite(left) & np.isfinite(right)
        out[valid] = operation(left[valid], right[valid])
        return out

    def _op_add(self, node):
        return self._binary(node, np.add)

    def _op_subtract(self, node):
        return self._binary(node, np.subtract)

    def _op_multiply(self, node):
        return self._binary(node, np.multiply)

    def _op_divide(self, node):
        left = np.asarray(self.evaluate(node["left"]), dtype=float)
        right = np.asarray(self.evaluate(node["right"]), dtype=float)
        out = np.full(self.n, np.nan)
        valid = np.isfinite(left) & np.isfinite(right) & (right != 0)
        out[valid] = left[valid] / right[valid]
        return out

    def _op_absolute(self, node):
        return np.abs(np.asarray(self.evaluate(node["input"]), dtype=float))

    def _op_negate(self, node):
        return -np.asarray(self.evaluate(node["input"]), dtype=float)

    def _op_log1p(self, node):
        values = np.asarray(self.evaluate(node["input"]), dtype=float)
        out = np.full(self.n, np.nan)
        valid = np.isfinite(values) & (values > -1.0)
        out[valid] = np.log1p(values[valid])
        return out

    def _op_sqrt(self, node):
        values = np.asarray(self.evaluate(node["input"]), dtype=float)
        return np.sqrt(values, out=np.full(self.n, np.nan), where=np.isfinite(values) & (values >= 0))

    def _op_where(self, node):
        return np.where(self.evaluate(node["condition"]), self.evaluate(node["left"]),
                        self.evaluate(node["right"]))

    def _op_value_when(self, node):
        condition = self.evaluate(node["condition"])
        values = self.evaluate(node["input"])
        last = np.maximum.accumulate(np.where(condition, np.arange(self.n), -1))
        return np.where(last >= 0, values[last], np.nan)

    def _op_rolling_median(self, node):
        # 한 호가 틱에 여러 체결이 있을 수 있다. 개별 체결에서 먼저 집계한다.
        offsets = np.asarray(self.book.data["trade_offsets"])
        trades = np.asarray(self.book.data[node["field"]], dtype=float)
        if (offsets.shape != (self.n + 1,) or offsets.dtype.kind not in "iu"
                or offsets[0] != 0 or offsets[-1] != len(trades) or np.any(offsets[1:] < offsets[:-1])):
            raise ValueError("trade_offsets와 개별 체결 배열이 맞지 않는다")
        window = int(node["window"])
        medians = pd.Series(trades).rolling(window, min_periods=int(node.get("min_observations", window))).median()
        return catalog._at_last_trade(medians.to_numpy(), offsets.astype(np.int64, copy=False))

    def _op_lag(self, node):
        return self._past_values(node, np.asarray(self.evaluate(node["input"]), dtype=float))

    def _past_values(self, node, source):
        out = np.full(self.n, np.nan)
        if node["time_basis"] == "tick":
            lag = int(node["lag"])
            out[lag:] = source[:-lag]
        else:
            time_s = np.asarray(self.book.data["time_s"], dtype=float)
            prior = np.searchsorted(time_s, time_s - float(node["lag"]), side="right") - 1
            # 아주 작은 간격이 반올림돼도 같은 시각의 뒤쪽 틱은 읽지 않는다.
            prior = np.minimum(prior, np.arange(self.n) - 1)
            valid = prior >= 0
            out[valid] = source[prior[valid]]
        return out

    def _op_difference(self, node):
        source = np.asarray(self.evaluate(node["input"]), dtype=float)
        previous = self._past_values(node, source)
        return np.subtract(source, previous, out=np.full(self.n, np.nan),
                           where=np.isfinite(source) & np.isfinite(previous))

    def _window(self, node):
        """(window, 구간 시작 틱, 구간이 꽉 찬 틱). tick 이면 뒤 둘은 None.

        clock 이면 window 는 초이고 구간은 (t − window, t] 다 — 지금 틱을 포함한다.
        장 시작 뒤 window 초가 지나기 전에는 구간이 다 차지 않아 값을 내지 않는다.
        같은 숫자가 거래가 잦은 종목과 드문 종목에서 같은 시간을 뜻하게 하려는 것이다.
        """
        window = int(node["window"])
        if str(node["time_basis"]) == "tick":
            return window, None, None
        if str(node["time_basis"]) == "volume":
            # 거래량 시계: 누적 거래대금(백만원, 중간가 기준)에서 마지막 window 만큼. 체결 배열이 없으면 KeyError → 그 종목-일은 빠진다
            traded = (np.asarray(self.book.data["buy_volume"], dtype=float)
                      + np.asarray(self.book.data["sell_volume"], dtype=float)) * self.book.mid / 1e6
            cumulative = np.cumsum(np.where(np.isfinite(traded), traded, 0.0))
            starts = np.searchsorted(cumulative, cumulative - window, side="right")
            return window, starts, cumulative >= window
        time_s = np.asarray(self.book.data["time_s"], dtype=float)
        starts = np.searchsorted(time_s, time_s - window, side="right")
        full = (time_s - time_s[0]) >= window if self.n else np.zeros(0, dtype=bool)
        return window, starts, full

    @staticmethod
    def _min_observations(node, window, starts):
        # tick 은 예전처럼 창 전체, clock 은 구간 안에 관측 하나 이상
        return int(node.get("min_observations", window if starts is None else 1))

    def _op_rolling_zscore(self, node):
        window, starts, full = self._window(node)
        out = _zscore(np.asarray(self.evaluate(node["input"]), dtype=float),
                      window=window, min_observations=int(node["min_observations"]),
                      ddof=int(node.get("ddof", 1)), starts=starts)
        return out if full is None else np.where(full, out, np.nan)

    def _op_rolling_sum(self, node):
        window, starts, full = self._window(node)
        out = _rolling_sum(np.asarray(self.evaluate(node["input"]), dtype=float),
                           window=window, min_observations=self._min_observations(node, window, starts),
                           starts=starts)
        return out if full is None else np.where(full, out, np.nan)

    def _rolling(self, node, operation: str):
        window, starts, full = self._window(node)
        values = np.asarray(self.evaluate(node["input"]), dtype=float)
        minimum = self._min_observations(node, window, starts)
        if starts is None:
            rolling = pd.Series(values).rolling(window=window, min_periods=minimum)
            return np.asarray(getattr(rolling, operation)(), dtype=float)
        if operation in {"min", "max"}:
            out = _window_extreme(values, starts.astype(np.int64), operation == "max", minimum)
        else:
            out = _window_moment(values, starts, minimum, operation)
        return np.where(full, out, np.nan)

    def _op_ema(self, node):
        """지수 이동평균. tick 은 α = 2/(window+1), clock 은 시간 상수 window 초 (α = 1 − e^(−Δt/window)).

        비유한 값은 건너뛰고 직전 평균을 잇는다. tick 은 관측 window 개, clock 은 장 시작 뒤
        window 초가 지나야 값을 낸다 — 그 전 값은 첫 관측에 끌려간 초기화 잔재다.
        """
        window, starts, full = self._window(node)
        values = np.asarray(self.evaluate(node["input"]), dtype=float)
        time_s = np.asarray(self.book.data["time_s"], dtype=float)
        out = _ema(values, time_s, float(window), starts is not None)
        return out if full is None else np.where(full, out, np.nan)

    def _op_cumulative(self, node):
        """장 시작(이 종목-일 첫 틱)부터 지금까지의 합·최댓값·최솟값. 비유한 값은 건너뛴다."""
        values = np.asarray(self.evaluate(node["input"]), dtype=float)
        finite = np.isfinite(values)
        reducer = str(node["reducer"])
        if reducer == "sum":
            out = np.cumsum(np.where(finite, values, 0.0))
        elif reducer == "max":
            out = np.fmax.accumulate(np.where(finite, values, np.nan))
        else:
            out = np.fmin.accumulate(np.where(finite, values, np.nan))
        # 첫 관측 전은 값이 없다
        return np.where(np.cumsum(finite) > 0, out, np.nan)

    def _op_positive_part(self, node):
        """max(x, 0). 상승분만 남긴다 (RSI 의 상승 합 등). 하락분은 negate 를 먼저 씌운다."""
        values = np.asarray(self.evaluate(node["input"]), dtype=float)
        return np.where(np.isfinite(values), np.maximum(values, 0.0), np.nan)

    def _op_rolling_mean(self, node):
        return self._rolling(node, "mean")

    def _op_rolling_std(self, node):
        return self._rolling(node, "std")

    def _op_rolling_min(self, node):
        return self._rolling(node, "min")

    def _op_rolling_max(self, node):
        return self._rolling(node, "max")

    def _op_crossover(self, node):
        node = catalog.normalize_crossover(node)
        source = np.asarray(self.evaluate(node["input"]), dtype=float)
        threshold = self._threshold(node["threshold"])
        out = np.zeros(self.n, dtype=bool)
        if self.n < 2:
            return out
        strict = str(node["equality"]) == "strict"
        if str(node["direction"]) == "above":
            before = source[:-1] < threshold[:-1] if strict else source[:-1] <= threshold[:-1]
            out[1:] = before & (source[1:] > threshold[1:])
        else:
            before = source[:-1] > threshold[:-1] if strict else source[:-1] >= threshold[:-1]
            out[1:] = before & (source[1:] < threshold[1:])
        return out & np.isfinite(source)

    def _threshold(self, value: Any) -> np.ndarray:
        """고정 숫자 또는 tick별 임계 배열을 같은 모양으로 돌려준다."""
        if isinstance(value, str):
            if value not in self.thresholds:
                raise ValueError(f"실행 시점에도 풀리지 않은 임계: {value}")
            value = self.thresholds[value]
        values = np.asarray(value, dtype=float)
        if values.ndim == 0:
            return np.full(self.n, float(values))
        if values.shape != (self.n,):
            raise ValueError(f"임계 배열 모양이 {values.shape} 이다. ({self.n},) 여야 한다")
        return values

    def _op_persistence(self, node):
        condition = np.asarray(self.evaluate(node["condition"]), dtype=bool)
        window, starts, full = self._window(node)
        counts = _rolling_sum(condition.astype(float), window=window,
                              min_observations=window if starts is None else 1, starts=starts)
        out = np.isfinite(counts) & (counts >= int(node["min_true"]))
        return out if full is None else out & full

    def _op_sequence(self, node):
        """A 가 켜진 뒤 `[min_lag, max_lag]` 안에 B 가 켜지면 참.

        setup 이나 trigger 가 켜진 틱에서만 상태가 바뀌므로 그 틱만 순회한다.
        """
        setup = np.asarray(self.evaluate(node["setup"]), dtype=bool)
        trigger = np.asarray(self.evaluate(node["trigger"]), dtype=bool)
        min_lag, max_lag = float(node["min_lag"]), float(node["max_lag"])
        ticks = str(node["time_basis"]) == "tick"
        time_s = np.asarray(self.book.data["time_s"], dtype=float)
        out = np.zeros(self.n, dtype=bool)
        armed: int | None = None
        for raw in np.flatnonzero(setup | trigger):
            index = int(raw)
            if armed is not None:
                distance = float(index - armed) if ticks else float(time_s[index] - time_s[armed])
                if distance > max_lag:
                    armed = None
                elif min_lag <= distance and trigger[index]:
                    out[index] = True
                    armed = None
                    continue
            if setup[index]:
                armed = index
        return out

    def _op_sequence_once(self, node):
        """한 setup 연속 구간에서는 첫 sequence 사건만 남긴다."""
        setup = np.asarray(self.evaluate(node["setup"]), dtype=bool)
        sequence = self._op_sequence(node)
        out = np.zeros(self.n, dtype=bool)
        consumed = False
        was_setup = False
        for index in range(self.n):
            if setup[index] and not was_setup:
                consumed = False
            if sequence[index] and not consumed:
                out[index] = True
                consumed = True
            was_setup = bool(setup[index])
        return out

    def _op_time_since(self, node):
        condition = np.asarray(self.evaluate(node["condition"]), dtype=bool)
        last = np.maximum.accumulate(np.where(condition, np.arange(self.n), -1)) if self.n else np.zeros(0, int)
        time_s = np.asarray(self.book.data["time_s"], dtype=float)
        return np.where(last >= 0, time_s - time_s[np.maximum(last, 0)], np.nan)

    def _op_hysteresis(self, node):
        return _hysteresis(np.asarray(self.evaluate(node["on"]), dtype=bool),
                           np.asarray(self.evaluate(node["off"]), dtype=bool))

    def _op_level_aggregate(self, node):
        start, end = (int(v) for v in node["levels"])
        field = str(node["field"])
        policy = str(node["missing_policy"])
        reducer = str(node["reducer"])
        sides = ["bid", "ask"] if str(node["side"]) == "both" else [str(node["side"])]
        results = []
        for side in sides:
            key = f"{side}_{'price' if field == 'price' else 'qty'}"
            array = np.asarray(self.book.data[key], dtype=float)[:, start - 1: end]
            valid = np.isfinite(array) & (array > 0 if field == "price" else array >= 0)
            if policy == "reject" and not valid.all():
                raise ValueError("호가 레벨이 비었는데 missing_policy=reject 다")
            filled = np.where(valid, array, 0.0 if policy == "zero" else np.nan)
            results.append({"sum": lambda a: np.nansum(a, axis=1),
                            "mean": lambda a: np.nanmean(a, axis=1),
                            "first": lambda a: a[:, 0],
                            "last": lambda a: a[:, -1]}[reducer](filled))
        return results[0] if len(results) == 1 else np.column_stack(results).sum(axis=1)


def _rolling_sum(values: np.ndarray, *, window: int, min_observations: int,
                 starts: np.ndarray | None = None) -> np.ndarray:
    """구간 합. `starts` 를 주면 틱마다 그 틱부터 지금까지 (clock 구간), 아니면 직전 window 틱."""
    valid = np.isfinite(values)
    filled = np.where(valid, values, 0.0)
    prefix = np.concatenate(([0.0], np.cumsum(filled)))
    counts = np.concatenate(([0], np.cumsum(valid.astype(np.int64))))
    indices = np.arange(len(values))
    if starts is None:
        starts = np.maximum(0, indices - window + 1)
    total = prefix[indices + 1] - prefix[starts]
    count = counts[indices + 1] - counts[starts]
    out = np.full(len(values), np.nan)
    enough = count >= min_observations
    out[enough] = total[enough]
    return out


def _zscore(values: np.ndarray, *, window: int, min_observations: int, ddof: int,
           starts: np.ndarray | None = None) -> np.ndarray:
    valid = np.isfinite(values)
    filled = np.where(valid, values, 0.0)
    prefix = np.concatenate(([0.0], np.cumsum(filled)))
    prefix_sq = np.concatenate(([0.0], np.cumsum(filled * filled)))
    counts = np.concatenate(([0], np.cumsum(valid.astype(np.int64))))
    indices = np.arange(len(values))
    if starts is None:
        starts = np.maximum(0, indices - window + 1)
    count = counts[indices + 1] - counts[starts]
    total = prefix[indices + 1] - prefix[starts]
    total_sq = prefix_sq[indices + 1] - prefix_sq[starts]
    zeros = np.zeros(len(values))
    mean = np.divide(total, count, out=zeros.copy(), where=count > 0)
    centered = total_sq - np.divide(total * total, count, out=zeros.copy(), where=count > 0)
    denominator = count - ddof
    variance = np.maximum(np.divide(centered, denominator, out=zeros.copy(), where=denominator > 0), 0.0)
    usable = valid & (count >= min_observations) & (denominator > 0) & (variance > 1.0e-12)
    out = np.full(len(values), np.nan)
    out[usable] = (values[usable] - mean[usable]) / np.sqrt(variance[usable])
    return out


def _window_moment(values: np.ndarray, starts: np.ndarray, min_observations: int,
                   operation: str) -> np.ndarray:
    """구간 평균(mean) 또는 표본 표준편차(std, ddof 1). 구간은 starts[t]..t.

    첫 관측값을 빼고 누적한다. 가격처럼 큰 값의 제곱을 하루 내내 더하면 자릿수가 깎인다.
    첫 관측값은 과거라 인과성은 그대로다.
    """
    valid = np.isfinite(values)
    shift = float(values[np.argmax(valid)]) if valid.any() else 0.0
    filled = np.where(valid, values - shift, 0.0)
    prefix = np.concatenate(([0.0], np.cumsum(filled)))
    prefix_sq = np.concatenate(([0.0], np.cumsum(filled * filled)))
    counts = np.concatenate(([0], np.cumsum(valid.astype(np.int64))))
    indices = np.arange(len(values))
    count = (counts[indices + 1] - counts[starts]).astype(float)
    total = prefix[indices + 1] - prefix[starts]
    out = np.full(len(values), np.nan)
    if operation == "mean":
        ok = count >= max(1, min_observations)
        out[ok] = shift + total[ok] / count[ok]
        return out
    total_sq = prefix_sq[indices + 1] - prefix_sq[starts]
    ok = (count >= max(2, min_observations))
    variance = np.zeros(len(values))
    variance[ok] = np.maximum((total_sq[ok] - total[ok] * total[ok] / count[ok]) / (count[ok] - 1), 0.0)
    out[ok] = np.sqrt(variance[ok])
    return out


@njit(cache=True)
def _hysteresis(on, off):
    out = np.zeros(len(on), dtype=np.bool_)
    state = False
    for i in range(len(on)):
        if off[i]:
            state = False
        elif on[i]:
            state = True
        out[i] = state
    return out


@njit(cache=True)
def _window_extreme(values, starts, is_max, min_observations):
    """구간 최댓값/최솟값. starts 가 줄지 않으므로 단조 덱 하나로 O(n)."""
    n = len(values)
    out = np.full(n, np.nan)
    deque = np.empty(n, dtype=np.int64)
    head, tail, count, first = 0, 0, 0, 0
    for t in range(n):
        v = values[t]
        if np.isfinite(v):
            while tail > head and ((values[deque[tail - 1]] <= v) if is_max else (values[deque[tail - 1]] >= v)):
                tail -= 1
            deque[tail] = t
            tail += 1
            count += 1
        while first < starts[t]:
            if np.isfinite(values[first]):
                count -= 1
            first += 1
        while tail > head and deque[head] < starts[t]:
            head += 1
        if tail > head and count >= min_observations:
            out[t] = values[deque[head]]
    return out


@njit(cache=True)
def _ema(values, time_s, window, clock):
    n = len(values)
    out = np.full(n, np.nan)
    have, mean, last, seen = False, 0.0, 0.0, 0
    alpha = 2.0 / (window + 1.0)
    for t in range(n):
        v = values[t]
        if np.isfinite(v):
            if not have:
                mean, have = v, True
            else:
                a = (1.0 - np.exp(-(time_s[t] - last) / window)) if clock else alpha
                mean = mean + a * (v - mean)
            last = time_s[t]
            seen += 1
        if have and (clock or seen >= window):
            out[t] = mean
    return out


def prior_tick_quantile(values: np.ndarray, quantile: float, *,
                        method: str = "higher",
                        window: int = ROLLING_QUANTILE_WINDOW) -> np.ndarray:
    """tick t의 cut을 ``t-100``부터 ``t-1``까지만으로 계산한다.

    현재 tick과 이후 tick은 창에 들어가지 않는다. 결측이 하나라도 있으면 그 100-tick
    창은 cut을 만들지 않는다.
    """
    if window < 1:
        raise ValueError("rolling quantile window는 1 이상이어야 한다")
    if not 0.0 <= float(quantile) < 1.0:
        raise ValueError("rolling quantile q는 0 이상 1 미만이어야 한다")
    return pd.Series(np.asarray(values, dtype=float)).shift(1).rolling(
        window=window, min_periods=window).quantile(float(quantile), interpolation=method).to_numpy()


def prior_tick_quantile_grid(values: np.ndarray, quantiles: Sequence[tuple[float, str]], *,
                             window: int = ROLLING_QUANTILE_WINDOW) -> dict[tuple[float, str], np.ndarray]:
    """같은 직전 tick 창에서 여러 q cut을 한 번에 구한다.

    `prior_tick_quantile`과 같은 ``higher``/``lower`` 정의다. q 후보마다 창을 다시
    정렬하지 않고, 필요한 순위만 한 번의 partial sort에서 꺼낸다.
    """
    if window < 1:
        raise ValueError("rolling quantile window는 1 이상이어야 한다")
    requests = tuple((float(q), str(method)) for q, method in quantiles)
    for q, method in requests:
        if not 0.0 <= q < 1.0:
            raise ValueError("rolling quantile q는 0 이상 1 미만이어야 한다")
        if method not in {"higher", "lower"}:
            raise ValueError(f"rolling quantile method가 없다: {method}")

    source = np.asarray(values, dtype=float)
    result = {request: np.full(len(source), np.nan) for request in requests}
    if not requests or len(source) <= window:
        return result

    # tick t의 창은 values[t-window:t]다. 마지막 sliding window는 존재하지 않는
    # tick n의 창이므로 제외한다.
    windows = np.lib.stride_tricks.sliding_window_view(source, window_shape=window)[:-1]
    positions = {
        (q, method): (int(np.ceil((window - 1) * q)) if method == "higher"
                      else int(np.floor((window - 1) * q)))
        for q, method in requests
    }
    partitioned = np.partition(windows, kth=sorted(set(positions.values())), axis=1)
    finite = np.isfinite(source).astype(np.int64)
    prefix = np.concatenate(([0], np.cumsum(finite)))
    complete = (prefix[window:len(source)] - prefix[:len(source) - window]) == window
    for request, position in positions.items():
        tail = result[request][window:]
        tail[complete] = partitioned[complete, position]
    return result


def declared_nodes(program: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """생성 Agent 가 claim_ids 로 선언한 불리언 노드들 (자기 선언). 없으면 빈 목록."""
    return list((program.get("declared") or {}).get("claim_nodes") or [])


def _threshold_targets(program: Mapping[str, Any]) -> list[Any]:
    """미결정 임계를 찾을 곳: 신호식·상태 청산식과 선언 노드. 선언 노드는 부모의 임계 이름을 따로 가질 수 있다."""
    return [program["signal"], *([program["state_exit"]] if program.get("state_exit") else []),
            *declared_nodes(program)]


def quantile_binding_problems(expressions, kinds):
    """같은 이름은 같은 입력과 같은 방향의 분위 컷 하나만 가리킨다."""
    bound = {}
    for placeholder, node in _unresolved_nodes(expressions):
        name = placeholder.removeprefix(catalog.UNRESOLVED_PREFIX)
        if kinds.get(name) != "rolling_quantile" or node.get("op") not in ("compare", "crossover"):
            continue
        lower = (node.get("direction") or node.get("comparator")) in ("<", "<=", "below")
        bound.setdefault(name, set()).add((_expression_key(node.get("input")), lower))
    return [f"rolling_quantile {name}에 서로 다른 입력 또는 상·하위 방향을 함께 썼다. "
            "진입과 청산의 분위수 이름을 나누거나 충돌하는 조건을 제거하라"
            for name, sources in bound.items() if len(sources) > 1]


def _rolling_quantile_bindings(data: Mapping[str, np.ndarray], program: Mapping[str, Any],
                               quantiles: Mapping[str, float]) -> dict[str, np.ndarray]:
    """미결정 자리마다 그 자리의 입력식으로 직전 100 tick cut을 만든다."""
    runtime = ExpressionRuntime(data)
    bindings: dict[str, np.ndarray] = {}
    for placeholder, node in _unresolved_nodes(_threshold_targets(program)):
        name = placeholder.removeprefix(catalog.UNRESOLVED_PREFIX)
        if name not in quantiles:
            raise ValueError(f"rolling q가 없는 파라미터: {name}")
        selector = _selector(node)
        lower = selector in {"<", "<=", "below"}
        q = 1.0 - float(quantiles[name]) if lower else float(quantiles[name])
        method = "lower" if lower else "higher"
        values = np.asarray(runtime.evaluate(node["input"]), dtype=float)
        binding = prior_tick_quantile(values, q, method=method)
        if placeholder in bindings and not np.array_equal(bindings[placeholder], binding, equal_nan=True):
            raise ValueError(f"같은 파라미터 {name}가 서로 다른 tick 기준을 가리킨다")
        bindings[placeholder] = binding
    return bindings


def rolling_quantile_binding_grid(
    data: Mapping[str, np.ndarray], program: Mapping[str, Any],
    quantile_sets: Sequence[Mapping[str, float]],
    *, cache: dict | None = None, book: catalog.Book | None = None,
) -> tuple[list[dict[str, np.ndarray]], dict[str, np.ndarray]]:
    """동일한 진입식의 q 후보들에 필요한 tick cut을 함께 만든다.

    반환값 앞부분은 q 후보 순서와 같은 threshold 묶음이고, 뒷부분은 q와 무관한
    입력식 cache다. 최종 bool signal과 원장은 후보별로 별도 계산한다.
    cache는 호출자가 같은 원본·날짜·입력 형식에만 재사용한다.
    """
    cache = {} if cache is None else cache
    expressions = cache.setdefault("expressions", {})
    saved_cuts = cache.setdefault("cuts", {})
    runtime = ExpressionRuntime(data, precomputed_expressions=expressions, book=book)
    bindings = [{} for _ in quantile_sets]
    expression_cache: dict[str, np.ndarray] = {}
    for placeholder, node in _unresolved_nodes(_threshold_targets(program)):
        name = placeholder.removeprefix(catalog.UNRESOLVED_PREFIX)
        selector = _selector(node)
        lower = selector in {"<", "<=", "below"}
        method = "lower" if lower else "higher"
        values = np.asarray(runtime.evaluate(node["input"]), dtype=float)
        input_key = _expression_key(node["input"])
        expression_cache[input_key] = values
        expressions[input_key] = values
        requests = []
        keys = {}
        for quantiles in quantile_sets:
            if name not in quantiles:
                raise ValueError(f"rolling q가 없는 파라미터: {name}")
            q = 1.0 - float(quantiles[name]) if lower else float(quantiles[name])
            if not 0.0 <= q < 1.0:
                raise ValueError("rolling quantile q는 0 이상 1 미만이어야 한다")
            requests.append((q, method))
            rank = int(np.floor((ROLLING_QUANTILE_WINDOW - 1) * q) if lower
                       else np.ceil((ROLLING_QUANTILE_WINDOW - 1) * q))
            keys[(q, method)] = _expression_key([node["input"], ROLLING_QUANTILE_WINDOW, rank])
        missing = [request for request in dict.fromkeys(requests) if keys[request] not in saved_cuts]
        if missing:
            for request, cut in prior_tick_quantile_grid(values, missing).items():
                saved_cuts[keys[request]] = cut
        cuts = {request: saved_cuts[keys[request]] for request in requests}
        for index, request in enumerate(requests):
            binding = cuts[request]
            if (placeholder in bindings[index]
                    and not np.array_equal(bindings[index][placeholder], binding, equal_nan=True)):
                raise ValueError(f"같은 파라미터 {name}가 서로 다른 tick 기준을 가리킨다")
            bindings[index][placeholder] = binding
    return bindings, expression_cache


def uses_rolling_quantiles(contract: Mapping[str, Any]) -> bool:
    """이 계약의 미결정 임계가 직전 100 tick q인지 확인한다."""
    kinds = {
        str((item.get("threshold_source") or {}).get("kind"))
        for item in (contract.get("parameter_interface") or {}).values()
    }
    return "rolling_prior_100_ticks_quantile" in kinds


def entry_signal(data: Mapping[str, np.ndarray], contract: Mapping[str, Any], *,
                 rolling_quantiles: Mapping[str, float] | None = None,
                 rolling_thresholds: Mapping[str, np.ndarray] | None = None,
                 precomputed_expressions: Mapping[str, np.ndarray] | None = None,
                 book: catalog.Book | None = None, runtime_sink=None,
                 shared: dict[str, np.ndarray] | None = None) -> np.ndarray:
    """계약의 진입 신호. 틱마다 bool.

    "그 틱에 사고 싶다" 는 뜻이지 "샀다" 는 뜻이 아니다. 포지션 상태와 체결 여부는
    `ledger.py` 가 정한다.

    `warmup_ticks` 만큼 앞부분은 끈다. rolling 통계가 자리를 잡기 전의 값은 관측이
    아니라 초기화 잔재다.
    """
    runtime, signal = entry_runtime(data, contract, rolling_quantiles=rolling_quantiles,
                                    rolling_thresholds=rolling_thresholds,
                                    precomputed_expressions=precomputed_expressions, book=book,
                                    shared=shared)
    if runtime_sink is not None:
        runtime_sink(runtime)   # 같은 실행기로 선언 노드·상태식을 평가하려는 쪽에 넘긴다
    return signal


def entry_runtime(data: Mapping[str, np.ndarray], contract: Mapping[str, Any], *,
                  rolling_quantiles: Mapping[str, float] | None = None,
                  rolling_thresholds: Mapping[str, np.ndarray] | None = None,
                  precomputed_expressions: Mapping[str, np.ndarray] | None = None,
                  book: catalog.Book | None = None,
                  shared: dict[str, np.ndarray] | None = None) -> tuple["ExpressionRuntime", np.ndarray]:
    """`entry_signal` 과 같되 실행기도 돌려준다. 선언 노드·상태식을 같은 캐시로 평가하려고."""
    program = contract["entry_program"]
    thresholds = (dict(rolling_thresholds) if rolling_thresholds is not None else
                  _rolling_quantile_bindings(data, program, rolling_quantiles or {})
                  if uses_rolling_quantiles(contract) else None)
    runtime = ExpressionRuntime(
        data, thresholds=thresholds, precomputed_expressions=precomputed_expressions, book=book,
        shared=shared)
    # 복사한다. 아래 warmup 이 캐시(다른 계약과 나눠 쓸 수 있다)를 고치면 안 된다
    signal = np.array(runtime.evaluate(program["signal"]), dtype=bool)
    warmup = int(program.get("warmup_ticks", 0))
    if warmup > 0:
        signal[:min(warmup, len(signal))] = False
    return runtime, signal


# 상태 청산식에서만 쓰는 포지션 비교 (2026-10-26). `{"op": "position", "field": ..., "comparator": ..., "value": ...}`
#   return_pct       체결 평균가 대비 지금 BID1 수익률 (%, gross)
#   holding_seconds  첫 체결 뒤 지난 초
# 진입가·보유 시간은 포지션마다 달라 하루치를 미리 못 만든다. 그래서 `all`/`any` 아래 비교 하나로만 둔다 —
# 시장 부분식은 bool 배열로 미리 만들고, 포지션 비교는 엔진이 보유 중에 그 자리에서 푼다.
POSITION_OP = "position"
POSITION_FIELDS: tuple[str, ...] = ("return_pct", "holding_seconds")
POSITION_COMPARATORS: tuple[str, ...] = (">", ">=", "<", "<=")


def has_position_terms(expression: Any) -> bool:
    if isinstance(expression, Mapping):
        return expression.get("op") == POSITION_OP or any(has_position_terms(v) for v in expression.values())
    if isinstance(expression, list):
        return any(has_position_terms(v) for v in expression)
    return False


def state_exit_program(runtime: "ExpressionRuntime", expression: Mapping[str, Any]) -> dict[str, Any]:
    """상태 청산식을 엔진이 틱마다 풀 모양으로. 시장 부분식은 bool 배열, 포지션 비교는 그대로 둔다."""
    op = expression.get("op")
    if op == POSITION_OP:
        return {"position": str(expression["field"]), "comparator": str(expression["comparator"]),
                "value": float(expression["value"])}
    if op in ("all", "any") and has_position_terms(expression):
        return {"op": op, "args": [state_exit_program(runtime, arg) for arg in expression["args"]]}
    return {"market": np.array(runtime.evaluate(expression), dtype=bool)}


def state_exit_upper(program: Mapping[str, Any], n: int) -> np.ndarray:
    """포지션 비교를 모두 참으로 둔 값. `all`/`any` 만 있어 이것이 거짓이면 실제 값도 거짓이다 (커널이 건너뛰는 근거)."""
    if "market" in program:
        return program["market"]
    if "position" in program:
        return np.ones(n, dtype=bool)
    parts = [state_exit_upper(arg, n) for arg in program["args"]]
    return np.logical_and.reduce(parts) if program["op"] == "all" else np.logical_or.reduce(parts)


def state_exit_at(program: Mapping[str, Any], tick: int, return_pct: float, holding_seconds: float) -> bool:
    """한 틱에서 상태 청산식의 실제 값."""
    if "market" in program:
        return bool(program["market"][tick])
    if "position" in program:
        value = return_pct if program["position"] == "return_pct" else holding_seconds
        cut, comparator = program["value"], program["comparator"]
        return bool(value > cut if comparator == ">" else value >= cut if comparator == ">="
                    else value < cut if comparator == "<" else value <= cut)
    results = (state_exit_at(arg, tick, return_pct, holding_seconds) for arg in program["args"])
    return all(results) if program["op"] == "all" else any(results)


def declared_consistency(runtime: "ExpressionRuntime", program: Mapping[str, Any],
                         signal: np.ndarray) -> dict[str, Any] | None:
    """선언과 실제의 대조, 종목-일 하나.

    matrix: 선언 노드들의 AND(의도) vs 신호(실제) 를 warmup 이후 틱마다 세어 TP/FP/FN/TN.
    states: claim 마다 raw 상태식 값이 신호 참 틱과 거짓 틱에서 어떻게 다른가 (합·제곱합·중앙값).
    체결·손익과 무관하다. 선언이 없으면 None.
    """
    declared = program.get("declared") or {}
    nodes, states = declared.get("claim_nodes") or [], declared.get("states") or {}
    if not nodes and not states:
        return None
    signal = np.asarray(signal, dtype=bool)
    warmup = min(int(program.get("warmup_ticks", 0)), len(signal))
    live = np.zeros(len(signal), dtype=bool)
    live[warmup:] = True
    out: dict[str, Any] = {"warmup_excluded_ticks": int(warmup)}
    if nodes:
        intended = np.ones(len(signal), dtype=bool)
        for node in nodes:
            intended &= np.asarray(runtime.evaluate(node), dtype=bool)
        actual, intended = signal[live], intended[live]
        out["matrix"] = {"TP": int((intended & actual).sum()), "FP": int((~intended & actual).sum()),
                         "FN": int((intended & ~actual).sum()), "TN": int((~intended & ~actual).sum())}
    if states:
        rows = {}
        for claim_id, state in states.items():
            values = np.asarray(runtime.evaluate(state["expression"]), dtype=float)
            ok = live & np.isfinite(values)
            on, off = values[ok & signal], values[ok & ~signal]
            rows[claim_id] = {
                "direction": str(state["direction"]),
                "n_true": int(len(on)), "sum_true": float(on.sum()), "sumsq_true": float((on * on).sum()),
                "median_true": float(np.median(on)) if len(on) else None,
                "n_false": int(len(off)), "sum_false": float(off.sum()), "sumsq_false": float((off * off).sum()),
                "median_false": float(np.median(off)) if len(off) else None,
            }
        out["states"] = rows
    return out


def aggregate_declared(parts: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    """종목-일별 선언 대조를 한 계약으로 합친다. PASS: 평균 차이가 선언 방향이고,
    중앙값이 그 방향으로 움직인 종목-일이 과반. 판정은 표시일 뿐 선택에 쓰지 않는다."""
    items = [p["declared"] for p in parts if p.get("declared")]
    if not items:
        return None
    out: dict[str, Any] = {"symbol_days": len(items)}
    matrices = [x["matrix"] for x in items if x.get("matrix")]
    if matrices:
        out["matrix"] = {k: int(sum(m[k] for m in matrices)) for k in ("TP", "FP", "FN", "TN")}
    claims: dict[str, dict[str, Any]] = {}
    for item in items:
        for claim_id, row in (item.get("states") or {}).items():
            a = claims.setdefault(claim_id, {"direction": row["direction"], "days": 0, "median_agree_days": 0,
                                             "n_true": 0, "sum_true": 0.0, "sumsq_true": 0.0,
                                             "n_false": 0, "sum_false": 0.0, "sumsq_false": 0.0})
            for k in ("n_true", "sum_true", "sumsq_true", "n_false", "sum_false", "sumsq_false"):
                a[k] += row[k]
            if row["median_true"] is not None and row["median_false"] is not None:
                a["days"] += 1
                shift = row["median_true"] - row["median_false"]
                a["median_agree_days"] += int((shift > 0) if row["direction"] == "high" else (shift < 0))
    for claim_id, a in claims.items():
        if a["n_true"] and a["n_false"]:
            mean_true, mean_false = a["sum_true"] / a["n_true"], a["sum_false"] / a["n_false"]
            var_true = max(a["sumsq_true"] / a["n_true"] - mean_true ** 2, 0.0)
            var_false = max(a["sumsq_false"] / a["n_false"] - mean_false ** 2, 0.0)
            pooled = float(np.sqrt((var_true + var_false) / 2))
            shift = mean_true - mean_false
            a["mean_true"], a["mean_false"] = mean_true, mean_false
            a["standardized_mean_diff"] = shift / pooled if pooled > 0 else None
            right = (shift > 0) if a["direction"] == "high" else (shift < 0)
            majority = a["days"] and a["median_agree_days"] * 2 > a["days"]
            a["verdict"] = "PASS" if right and majority else "FAIL"
        else:
            a["verdict"] = "NO_SIGNAL_TICKS"
    if claims:
        out["states"] = claims
    return out


def resolve_thresholds(
    program: Mapping[str, Any],
    cases: Sequence[tuple[str, Mapping[str, np.ndarray]]],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """`"UNRESOLVED:<name>"` 자리를 발굴 구간 분위수로 채운다.

    Agent 가 숫자를 찍게 두면 저마다 다른 값을 쓰고, 값 범위를 모르면 조건이 항상
    참이거나 항상 거짓이 된다. 그래서 임계는 데이터가 정한다.

    방향에 따라 분위수를 고른다 — `<`/`<=` 는 0.25, `>`/`>=` 는 0.75, `==` 는 0.50.
    `crossover` 도 임계 자리다 — `below` 는 0.25, `above` 는 0.75 이고, 행의
    `comparator` 에는 그 방향을 적는다.
    고른 분위수와 표본 수를 행으로 남긴다. 남기지 않으면 그 계약을 설명할 수 없다.
    """
    result = deepcopy(dict(program))
    nodes = _unresolved_nodes(result["signal"])
    if not nodes:
        return result, []

    samples: dict[str, list[np.ndarray]] = {name: [] for name, _ in nodes}
    inputs = {name: node["input"] for name, node in nodes}
    ops = {name: str(node["op"]) for name, node in nodes}
    comparators = {name: _selector(node) for name, node in nodes}
    for case_id, data in cases:
        runtime = ExpressionRuntime(data)
        for name, expression in inputs.items():
            try:
                values = np.asarray(runtime.evaluate(expression), dtype=float)
            except Exception:
                continue   # 그 종목-일에서 못 만드는 feature 는 건너뛴다
            finite = values[np.isfinite(values)]
            if len(finite):
                samples[name].append(finite)

    chosen: dict[str, float] = {}
    rows: list[dict[str, Any]] = []
    for name in sorted(samples):
        usable = [s for s in samples[name] if len(s)]
        if not usable:
            raise ValueError(f"{name} 을 채울 발굴 관측이 없다")
        vector = np.concatenate(usable)
        quantile = QUANTILE_BY_SELECTOR[comparators[name]]
        value = float(np.quantile(vector, quantile))
        chosen[name] = value
        rows.append({"placeholder": name, "op": ops[name], "comparator": comparators[name],
                     "quantile": quantile, "value": value,
                     "observations": int(len(vector)), "cases": len(usable),
                     "uses_future_returns": False, "uses_oos": False})
    return _substitute(result, chosen), rows


# 임계 자리를 가진 연산자와, 그 자리를 담은 인자 이름. 카탈로그가 정본이다.
THRESHOLD_ARGUMENTS = {op.op: op.thresholds for op in catalog.OPERATORS.values() if op.thresholds}

QUANTILE_BY_SELECTOR = {"<": 0.25, "<=": 0.25, ">": 0.75, ">=": 0.75, "==": 0.50,
                        "below": 0.25, "above": 0.75}


def _selector(node: Mapping[str, Any]) -> str:
    """분위수를 고를 근거. `compare` 는 부등호, `crossover` 는 방향이다."""
    return str(node["direction"] if str(node["op"]) == "crossover" else node["comparator"])


def _unresolved_nodes(node: Any, out: list | None = None) -> list[tuple[str, Mapping[str, Any]]]:
    out = [] if out is None else out
    if isinstance(node, Mapping):
        for name in THRESHOLD_ARGUMENTS.get(str(node.get("op")), ()):
            value = node.get(name)
            if isinstance(value, str) and value.startswith(catalog.UNRESOLVED_PREFIX):
                out.append((value, node))
        for child in node.values():
            _unresolved_nodes(child, out)
    elif isinstance(node, list):
        for child in node:
            _unresolved_nodes(child, out)
    return out


def _substitute(node: Any, chosen: Mapping[str, float]) -> Any:
    if isinstance(node, Mapping):
        return {k: _substitute(v, chosen) for k, v in node.items()}
    if isinstance(node, list):
        return [_substitute(v, chosen) for v in node]
    if isinstance(node, str) and node in chosen:
        return chosen[node]
    return node


def contract_hash(contract: Mapping[str, Any]) -> str:
    """계약의 해시. 임계까지 포함하므로 해소 전후가 다른 값이다."""
    # 생성 시각은 계약의 실행 의미가 아니다. 이것까지 해시하면 같은 계약을 다시
    # 컴파일할 때마다 다른 계약으로 보여 shared replay를 다시 쓰거나 거부하게 된다.
    return sha256_json({k: v for k, v in contract.items()
                        if k not in {"contract_sha256", "created_at"}})
