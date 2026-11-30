"""학습 기반 비교군. 같은 feature 로 "살지 말지"를 배운 뒤 같은 하네스로 돌린다.

**왜 이게 공정한 비교인가.** LLM 은 카탈로그 feature 를 보고 진입 조건을 쓴다. 여기서는 같은
feature 를 보고 통계 모델이 계수를 학습한다. 정보 집합이 같으므로 차이가 "무엇을 보았나"가
아니라 "그것으로 무엇을 만들었나"에서 온다. 원가격 시계열에 LSTM 을 태우는 것보다 낫다 —
그쪽은 입력이 달라져서 무엇을 비교하는지 흐려진다.

다만 종목 간 비교가 안 되는 여섯(가격 수준)은 뺀다. 넣으면 모델이 신호가 아니라 종목을 외운다
(`EXCLUDED_SCOPE` 주석 참고). LLM 도 그 feature 들에 절대 문턱을 걸지 못하게 카탈로그가 막고
있으므로, 같은 규율을 학습 쪽에도 적용하는 셈이다.

**라벨은 이미 원장에 있다.** 발굴 원장의 한 행이 곧 "그 틱에 BID1 지정가로 샀다면" 의 결과다.
행마다 결정 시점의 feature 값과 결과(`status`, `net_bps`)가 같이 적혀 있다. 따로 만들 게 없다.

**모델은 선형으로 간다.** 우리 하네스는 진입 조건을 문법 식으로 받아 재생한다. 가중합은
`add`·`multiply` 로 그대로 쓸 수 있어서 학습한 모델이 **다른 가설과 완전히 같은 경로로 돈다** —
별도 실행기도, 프레임워크 변경도 없다. 트리 모델(부스팅)은 문법으로 표현할 수 없어서 넣지
않는다. 넣으려면 예측값을 새 feature 로 배열에 주입해야 하고, 그건 다른 종류의 변경이다.

**문턱은 분위로 건다.** 가중합은 가공한 값이라 절대 숫자로 자를 수 없다(카탈로그 규칙). 그리고
종목마다 점수 크기가 달라서 절대 문턱은 어차피 뜻을 잃는다. 자기 직전 100틱 분위로 자른다.

    from framework import baselines_ml
    weights = baselines_ml.fit(ledger_paths)          # 발굴 원장만 준다
    strategy = baselines_ml.linear_strategy(weights)
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

SCHEMA = "framework_ml_baseline.v1"
# 계수를 0 에 붙이는 세기. 종목·날에 따라 feature 규모가 크게 달라 정규화 없이는 한두 개가 식을 먹는다.
RIDGE = 1.0
# 식에 남길 계수 수. 전부 남기면 43항짜리 식이 되어 읽을 수도, 검증 격자에 태울 수도 없다.
TOP_TERMS = 8
# 표준화에 쓸 분위. 극단값 하나가 평균·표준편차를 끌고 가지 않게 분위로 자른다.
ROBUST_QUANTILES = (0.01, 0.99)
# 종목 간 비교가 안 되는 feature 는 쓰지 않는다. 카탈로그가 `normalization_scope` 로 표시해 둔다.
# 실측: 넣고 돌렸더니 상위 항이 전부 가격 수준(bid_1·ask_1·vamp_*·mid_price)이 됐다. 그것은
# 신호가 아니라 "어느 종목이냐" 다 — 그 구간에 마침 오른 종목을 외운 것이다.
EXCLUDED_SCOPE = "not_comparable"


def default_features() -> list[str]:
    """학습에 쓸 feature. 종목 간 비교가 되는 것만."""
    from . import catalog as C

    return sorted(name for name, spec in C.FEATURES.items()
                  if getattr(spec, "normalization_scope", None) != EXCLUDED_SCOPE)


def _label(frame: pd.DataFrame) -> np.ndarray:
    """그 결정이 돈을 벌었나. 미체결은 0 원이라 '벌지 못한 것'으로 센다.

    체결만 보고 배우면 "체결되기 쉬운 상태"를 배우게 된다 — 지정가 전략에서 미체결은 결과의
    일부지 결측이 아니다. 그래서 채점 가능한 결정(체결+미체결) 전부를 쓴다.
    """
    net = pd.to_numeric(frame.get("net_bps"), errors="coerce").fillna(0.0).to_numpy(float)
    return (net > 0.0).astype(float)


def _design(frame: pd.DataFrame, features: Sequence[str]) -> tuple[np.ndarray, dict[str, tuple[float, float]]]:
    """feature 표를 표준화한다. 중심·폭은 학습 구간에서만 재고 그대로 기록해 둔다."""
    columns, scales = [], {}
    for name in features:
        values = pd.to_numeric(frame[name], errors="coerce").to_numpy(float)
        finite = values[np.isfinite(values)]
        if len(finite) < 2:
            columns.append(np.zeros(len(values)))
            scales[name] = (0.0, 1.0)
            continue
        low, high = np.quantile(finite, ROBUST_QUANTILES)
        clipped = np.clip(np.nan_to_num(values, nan=float(np.median(finite))), low, high)
        center = float(np.mean(clipped))
        spread = float(np.std(clipped)) or 1.0
        columns.append((clipped - center) / spread)
        scales[name] = (center, spread)
    return np.column_stack(columns) if columns else np.zeros((len(frame), 0)), scales


def fit(ledger_paths: Sequence[str | Path], *, features: Sequence[str] | None = None,
        ridge: float = RIDGE, top_terms: int = TOP_TERMS) -> dict[str, Any]:
    """발굴 원장으로 선형 점수를 학습한다.

    **발굴 원장만 준다.** 검증·Final 원장을 넣으면 그 구간이 개발에 쓰인 것이 되어 독립 평가가
    아니게 된다. 이 함수는 경로를 검사하지 않는다 — 부르는 쪽이 지켜야 한다.
    """
    names = list(features or default_features())
    frames = [pd.read_parquet(Path(p)) for p in ledger_paths]
    frame = pd.concat(frames, ignore_index=True) if len(frames) > 1 else frames[0]
    names = [n for n in names if n in frame.columns]
    if not names:
        raise ValueError("원장에 카탈로그 feature 가 하나도 없다")
    design, scales = _design(frame, names)
    label = _label(frame)
    centered = label - label.mean()
    # 능형 회귀 정규방정식. 이진 라벨에 선형 확률 모형을 맞춘다 — 순서만 쓰므로 로지스틱과
    # 같은 순위를 낸다. 외부 의존성을 늘리지 않으려고 numpy 로 푼다.
    gram = design.T @ design + ridge * np.eye(design.shape[1])
    weights = np.linalg.solve(gram, design.T @ centered)
    order = np.argsort(-np.abs(weights))[:max(1, int(top_terms))]
    return {
        "schema": SCHEMA,
        "rows": int(len(frame)),
        "positive_rate": float(label.mean()),
        "ridge": float(ridge),
        "terms": [{"feature": names[i], "weight": float(weights[i]),
                   "center": scales[names[i]][0], "spread": scales[names[i]][1]}
                  for i in order],
        "dropped_terms": int(len(names) - len(order)),
    }


def _term(term: Mapping[str, Any]) -> dict[str, Any]:
    """(feature - center) / spread * weight 를 문법 식으로."""
    centred = {"op": "subtract",
               "left": {"op": "primitive", "primitive_id": str(term["feature"])},
               "right": {"op": "literal", "value": float(term["center"])}}
    return {"op": "multiply", "left": centred,
            "right": {"op": "literal", "value": float(term["weight"]) / float(term["spread"] or 1.0)}}


def linear_strategy(model: Mapping[str, Any], *, strategy_id: str = "BL_LINEAR",
                    quantiles: Sequence[float] = (0.7, 0.85, 0.95)) -> dict[str, Any]:
    """학습한 가중합을 진입 조건으로. 문턱은 그 점수의 직전 100틱 분위."""
    terms = list(model["terms"])
    if not terms:
        raise ValueError("학습된 항이 없다")
    score = _term(terms[0])
    for term in terms[1:]:
        score = {"op": "add", "left": score, "right": _term(term)}
    used = ", ".join(t["feature"] for t in terms)
    return {
        "strategy_id": strategy_id,
        "title": "Learned linear score over the same catalog features",
        "rationale": ("발굴 원장에서 '그 틱에 샀으면 벌었나'를 라벨로 능형 회귀한 가중합. "
                      f"LLM 과 같은 feature 를 보고 계수만 데이터로 정했다. 쓴 항: {used}"),
        "baseline_source": "ridge linear probability model on the discovery ledger",
        "entry_expression": {"op": "all", "args": [
            {"op": "compare", "input": score, "comparator": ">",
             "value": "UNRESOLVED:linear_q"}]},
        "parameters": [{"name": "linear_q", "kind": "rolling_quantile", "values": list(quantiles)}],
        "claims": [],
    }


def write_source(model: Mapping[str, Any], path: str | Path, **kwargs) -> Path:
    path = Path(path)
    path.write_text(json.dumps({
        "schema": SCHEMA,
        "why": "같은 feature 로 학습한 선형 점수. LLM 가설과 같은 하네스로 돈다",
        "model": dict(model),
        "strategies": [linear_strategy(model, **kwargs)],
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    return path
