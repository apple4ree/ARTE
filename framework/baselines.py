"""비교군 진입 조건. LLM 이 아닌 방법으로 만든 가설들.

네 줄이고 성격이 둘이다.

  단일 feature (`BL_OFI`·`BL_BOOK`)
      우리 문법에서 만들 수 있는 **가장 단순한 가설** — feature 하나에 문턱 하나.
      LLM 은 여러 조건을 AND 로 엮은 식을 쓴다. 그 복합 수식이 한 줄짜리 규칙을 이기는지
      묻는 표현 복잡도 ablation 이다. 고전 트레이딩 전략을 옮긴 것이 아니다.
      (두 feature 는 미시구조에서 가장 오래 검증된 신호라 단일 feature 대표로 골랐다.)

  무신호 (`BL_GATE`·`BL_ALWAYS`)
      진입 조건이 기여하는 몫 자체를 재는 바닥선.

추세추종·역추세 계열(모멘텀·TSMOM·Z-score 평균회귀·이평교차)은 뺐다. 이 연구의 질문은
"LLM 이 좋은 가설을 만드는가" 지 "어떤 고전 전략이 좋은가" 가 아니다. 탐색 공간 자체와의
비교는 무작위 추출·기호 탐색(GP)이, 학습과의 비교는 `baselines_ml` 이 맡는다.

**왜 필요한가.** "LLM 이 좋은 가설을 만든다"를 보이려면 LLM 없이 만든 가설과 같은 조건에서
비교해야 한다. 같은 틱 데이터, 같은 날짜, 같은 체결 모델, 같은 청산, 같은 계좌 — 진입 조건만
다르게 둔다. 그래야 차이가 온전히 생성기에서 온다.

문헌의 비교표(예: TiMi, ICLR 2026 Table 1)는 방법마다 데이터 종류가 다르다(일봉+뉴스 vs 분봉).
그러면 차이가 방법에서 온 건지 데이터에서 온 건지 알 수 없다. 여기서는 전부 같은 틱 원본을 쓴다.

두 줄이 특히 중요하다.
  · `spread_only`  — 프레임워크가 모든 가설에 강제로 덧대는 비용 게이트 하나뿐이다.
                     이것만으로 같은 성과가 나오면 가설이 기여한 게 없다는 뜻이다
  · `always_enter` — 진입 조건이 없다. 청산과 지정가 체결 모델만으로 얼마가 나오는지 잰다.
                     수익원이 "가설"인지 "청산"인지 가른다

표현할 수 없는 것은 억지로 넣지 않는다. Grid·Pairs·ETF/PCA 차익은 양방향 마켓메이킹 또는
숏·다종목 동시 보유가 필요해 롱 전용 단일종목 진입 모델 밖이다. DQN 같은 RL 은 청산이
고정이라 행동이 "살까 말까" 하나뿐이어서 순차 의사결정 문제가 되지 않는다.

    from framework import baselines
    baselines.write_source(path)      # strategy_source 로 쓸 JSON
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

SCHEMA = "framework_baseline_set.v1"


def _p(name: str) -> dict[str, Any]:
    return {"op": "primitive", "primitive_id": name}


def _gt(feature: str, value: Any) -> dict[str, Any]:
    return {"op": "compare", "input": _p(feature), "comparator": ">", "value": value}


def _lt(feature: str, value: Any) -> dict[str, Any]:
    return {"op": "compare", "input": _p(feature), "comparator": "<", "value": value}


def _strategy(strategy_id: str, title: str, rationale: str, source: str,
              expression: dict[str, Any], parameters: list[dict[str, Any]]) -> dict[str, Any]:
    return {"strategy_id": strategy_id, "title": title, "rationale": rationale,
            "baseline_source": source, "entry_expression": expression,
            "parameters": parameters, "claims": []}


def order_flow_imbalance() -> dict[str, Any]:
    """단일 feature 가설 — 주문흐름 불균형 하나에 문턱 하나.

    우리 문법에서 쓸 수 있는 가장 단순한 형태다. `ofi_depth_10` 은 Cont & De Larrard (2013) 가
    정의한 양과 같아서, 미시구조에서 가장 오래 검증된 단일 신호를 대표로 쓴다.
    """
    return _strategy(
        "BL_OFI", "Order flow imbalance turns buy-side",
        "깊은 호가까지 합친 주문흐름이 매수 우위로 기울면 단기 상승 압력이 남아 있다고 본다.",
        "single-feature hypothesis (Cont & De Larrard 2013 의 OFI)",
        {"op": "all", "args": [_gt("ofi_depth_10", "UNRESOLVED:ofi_q")]},
        [{"name": "ofi_q", "kind": "rolling_quantile", "values": [0.7, 0.85, 0.95]}])


def book_imbalance() -> dict[str, Any]:
    """단일 feature 가설 — 호가 잔량 불균형 하나에 문턱 하나."""
    return _strategy(
        "BL_BOOK", "Best-quote book imbalance favours the bid",
        "매수 잔량이 매도 잔량보다 두터우면 다음 틱의 가격이 위로 갈 확률이 높다고 본다.",
        "single-feature hypothesis",
        {"op": "all", "args": [_gt("book_imbalance", "UNRESOLVED:book_q")]},
        [{"name": "book_q", "kind": "rolling_quantile", "values": [0.7, 0.85, 0.95]}])


def spread_only() -> dict[str, Any]:
    """신호 없음. 프레임워크가 강제로 덧대는 비용 게이트 하나뿐이다.

    이것만으로 같은 성과가 나오면 LLM 가설이 기여한 게 없다. 제일 잔인한 비교군이다.
    실제 게이트는 `free_research` 가 모든 식에 덧대므로 여기서는 항상 참인 껍데기만 둔다.
    """
    return _strategy(
        "BL_GATE", "No signal — only the mandatory cost gate",
        "프레임워크가 모든 가설에 붙이는 스프레드 문턱만 남긴다. 가설의 기여분을 재는 기준선.",
        "framework cost gate only",
        {"op": "all", "args": [_gt("book_imbalance", -1.1)]},
        [])


def always_enter() -> dict[str, Any]:
    """진입 조건 없음. 자리가 비면 무조건 산다.

    청산 규칙과 지정가 체결 모델만으로 얼마가 나오는지 잰다. 수익원이 "가설"인지
    "청산"인지 가르는 줄이다. `book_imbalance` 는 [-1, 1] 이라 -1.1 초과는 항상 참이다.
    """
    return _strategy(
        "BL_ALWAYS", "Enter on every tick a slot is free",
        "진입 조건을 완전히 없앤다. 고정 청산과 체결 모델의 기여분을 재는 바닥선.",
        "no-signal control",
        {"op": "all", "args": [_gt("book_imbalance", -1.1)]},
        [])


FIXED = (order_flow_imbalance, book_imbalance, spread_only, always_enter)


def strategies() -> list[dict[str, Any]]:
    return [make() for make in FIXED]


def write_source(path: str | Path) -> Path:
    """`--strategy-source` 로 넣을 파일. Agent 응답과 같은 모양이라 그대로 읽힌다."""
    path = Path(path)
    path.write_text(json.dumps({
        "schema": SCHEMA,
        "why": "LLM 없이 만든 진입 조건. 같은 틱 데이터·같은 체결·같은 청산으로 돌려 "
               "차이가 생성기에서만 오도록 한다",
        "not_expressible": {
            "grid_trading": "양방향 마켓메이킹. 롱 전용 단일종목 진입 모델 밖",
            "pairs_trading": "두 종목 동시 보유 + 숏 필요",
            "etf_pca_arbitrage": "횡단면 + 숏 필요",
            "dqn_ddpg": "청산이 고정이라 행동이 '살까 말까' 하나뿐 — 순차 의사결정 문제가 아니다",
        },
        "strategies": strategies(),
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    return path
