"""금융 어휘의 단일 정본. feature 와 연산자가 여기에만 있다.

구 구조에서 feature 이름은 다섯 곳에 흩어져 있었다 — 카탈로그 JSON, `catalog.py` 의
하드코딩 primitive 3개, `contract.py` 의 if/elif 14분기, `data.py` 의 계산식,
`ledger.py` 의 `FEATURE_COLUMNS` 19개. 어느 하나를 빠뜨려도 에러가 나지 않고 조용히
어긋났다 (실측: 계약 어휘 23개와 격자 축 19개 중 15개만 겹쳤다).

여기서는 **이름·타입·계산 함수·원본 의존·시간 의미가 한 행**이다. 행이 없으면 그
feature 는 존재하지 않는다.

## 카탈로그가 정하는 것과 정하지 않는 것

카탈로그는 **관측하고 계산하고 조합할 수 있는 것이 무엇인가** 만 정한다. 어떤 가설에
어떤 feature 가 맞는지, 임계가 얼마인지, 어떤 계약이 수익성 있는지는 정하지 않는다.

    카탈로그   "무엇을 관측하고 표현할 수 있는가"
    Grounding  "이 가설은 그 어휘로 무슨 뜻인가"
    Search     "허용된 구현 중 무엇이 잘 되는가"

## 관측 사실과 경제적 해석을 나눈다

`observable_description` 은 실제로 계산되는 값이고, `economic_interpretation` 은
그럴 수도 있다는 해석이다. 둘을 한 문장에 섞으면 이름부터 해석을 주장하게 된다.
그래서 구 이름 두 개를 바꿨다.

  · `bid_queue_depletion_5s_bps` → `bid_best_price_drop_count_50t`
  · `ask_queue_arrival_count_5s` → `ask_best_price_drop_count_50t`

단위가 bps 가 아니라 개수였고, 100ms 등간격이 보장되지 않으므로 50틱은 5초가 아니며,
큐 소진·주문 도착을 직접 관측하지도 않는다. 구 이름은 과거 계약을 읽기 위한 별칭으로
남기되 Agent 어휘에는 싣지 않는다.

## 정의와 관측은 다른 객체다

`Feature` 는 정의이고 `ObservationProfile` 은 이번 데이터에서 그 값이 어땠는가이다.
데이터가 바뀌면 profile 이 바뀌지 정의는 바뀌지 않는다. 마찬가지로 어느 workflow 가
어느 feature 를 쓸 수 있는가는 `WorkflowPolicy` 로 빼냈다.

## 타입

표현식은 문법뿐 아니라 타입으로도 검사한다. `all(mid_price, ...)` 같은 것은 실행
전에 결정적으로 실패한다. 출력 단위는 Agent 가 적지 않고 입력과 연산자에서 추론한다.

`value_type` 은 `numeric` · `boolean` · `event` 셋뿐이다. price·quantity 는 값의
종류가 아니라 차원이므로 `dimension` 에 둔다 — 한 뜻을 두 곳에 적지 않는다.

## 파일 (2026-10-26 에 한 파일 2,440줄을 묶음별 패키지로 나눴다)

이름은 전부 `framework.catalog.<이름>` 으로 예전처럼 쓴다.

    data.py        원본 데이터 칸과 값의 타입
    book.py        한 종목-일 배열(`Book`)과 공용 계산
    features.py    `Feature` 정의·레지스트리·사용 규칙 (규칙은 등록하는 자리에서 같이 넣는다)
    families/      묶음별 feature 등록 — price_spread · depth · flow · dynamics · day_context · market_wide
    operators.py   연산자·타입 추론·정규화·검사
    profile.py     관측 profile (정의와 다른 객체)
    vocabulary.py  Agent 에게 주는 어휘
    audit.py       해시·출처·감사
"""

from __future__ import annotations

from . import data, book, features
from .families import price_spread, depth, flow, dynamics, day_context, market_wide
from . import operators, profile, vocabulary, audit

_MODULES = (data, book, features, price_spread, depth, flow, dynamics, day_context, market_wide,
            operators, profile, vocabulary, audit)
for _module in _MODULES:
    globals().update({k: v for k, v in vars(_module).items()
                      if not k.startswith("__") and k != "annotations" and not hasattr(v, "__path__")})


def _set_shared(name, value) -> None:
    """시장 spec 이 바꾸는 값(FEE_BPS·DEFAULT_PROFILE 등). 패키지와, 그 이름을 쓰는 모든 하위 모듈에 같이 넣는다.

    나누기 전에는 한 모듈이라 `catalog.FEE_BPS = …` 하나로 됐다. 지금은 하위 모듈마다 제 이름을 갖는다.
    """
    globals()[name] = value
    for module in _MODULES:
        if hasattr(module, name):
            setattr(module, name, value)


from .. import market as _market  # noqa: E402
_market.apply_to_catalog()
