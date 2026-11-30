"""숫자 바꾸기 + 프롬프트 + 응답 읽기.

가격 = 시작 시각 매수 1호가 기준 정수 틱. 수량·체결량 = 종목 수량 단위의 배수, 소수 2자리.
(1자리면 단위 117주인 NVDA 의 5주 단계가 0.0 으로 보여, 모델이 그 0 을 베껴 대체가 났다. 2자리면 1주도 0.01 이상.)
세 조건(A0·A1·A2)은 표에 들어가는 과거 행만 다르고 문장은 같다. 종목명·날짜는 넣지 않는다.
A3 = A1 + 비슷한 과거 순간 뒤에 실제로 이어진 10초 3개를 예시로 (같은 단위, 시작 매수 1호가를 맞춤).
고르기 = A1 표 + 후보 K개 → 후보마다 확률. 숫자는 쓰지 않는다. 표본은 코드가 그 확률로 뽑는다.
  결과 고르기(select)는 후보의 실제 후속 10초를, 상황 고르기(context)는 후보 순간의 직전 10초 + 그 순간을 보여준다.
지시는 "예측 하나"가 아니라 "표본 하나"를 달라고 한다. 첫 개발 실행에서 "실제와 최대한 가깝게"라고
쓰자 두 모델 모두 10초 뒤 중간가를 거의 움직이지 않았다 (평균 0.3~0.8틱, 실제 5.8~9.2틱).
최선의 점 예측은 0 근처라서 그 지시에 맞는 답이었다. 시뮬레이터에는 경로 하나가 필요하다.
`build` 는 시작 시각까지의 행만 받는다. 미래 행이 들어갈 자리가 없다.

응답 스키마는 모양만 정한다 (초 → 매수·매도 단계 목록, 체결량). 가격 순서·교차·수량 양수 같은
시장 규칙은 스키마에 넣지 않는다. 그것을 지켰는지가 원본 유효율이다.
"""
from __future__ import annotations

import json

import numpy as np

from . import config as C

SYSTEM = "You are a limit order book simulator. Respond only with JSON that matches the given schema."

LEVEL = {"type": "object", "properties": {"p": {"type": "integer"}, "q": {"type": "number"}},
         "required": ["p", "q"], "additionalProperties": False}
SCHEMA = {
    "type": "object",
    "properties": {"seconds": {"type": "array", "items": {
        "type": "object",
        "properties": {"t": {"type": "integer"},
                       "bid": {"type": "array", "items": LEVEL},
                       "ask": {"type": "array", "items": LEVEL},
                       "buy": {"type": "number"}, "sell": {"type": "number"}},
        "required": ["t", "bid", "ask", "buy", "sell"], "additionalProperties": False}}},
    "required": ["seconds"], "additionalProperties": False,
}

HEADER = ",".join(["t"] + [f"bid{i}_{k}" for i in range(1, C.LEVELS + 1) for k in "pq"]
                  + [f"ask{i}_{k}" for i in range(1, C.LEVELS + 1) for k in "pq"] + ["buy", "sell"])

TEXT = """Below is the limit order book of one stock, sampled once per second.
Each row is the book at the end of that second. t=0 is now.
Prices (p) are integer ticks relative to the best bid at t=0, so bid1_p at t=0 is 0.
Quantities (q) and traded volumes are in units of this stock's typical best-level size.
buy = buyer-initiated volume during that second, sell = seller-initiated volume.

{table}

{examples}Generate one random sample of the next {n} seconds, t=1 to t={n}, drawn from the distribution of what this market would actually produce. Do not output an average or most-likely path.
Return exactly {n} rows. Each row has {levels} bid levels (best first), {levels} ask levels (best first), and buy and sell volume."""


def encode(w, ref, unit):
    """창고 단위 행 → 모델 단위 행 (상대 틱, 단위 배수)."""
    return {"bid_px": w["bid_px"] - ref, "ask_px": w["ask_px"] - ref,
            "bid_q": np.round(w["bid_q"] / unit, 2), "ask_q": np.round(w["ask_q"] / unit, 2),
            "buy": np.round(w["buy"] / unit, 2), "sell": np.round(w["sell"] / unit, 2)}


def decode(m, ref, unit):
    """모델 단위 행 → 원래 단위 (절대 틱, 주식 수)."""
    return {"bid_px": m["bid_px"] + ref, "ask_px": m["ask_px"] + ref,
            "bid_q": m["bid_q"] * unit, "ask_q": m["ask_q"] * unit,
            "buy": m["buy"] * unit, "sell": m["sell"] * unit}


def num(x):
    return str(int(x)) if float(x).is_integer() else f"{x:.2f}".rstrip("0")


def table(m, t_first):
    lines = [HEADER]
    for i in range(len(m["buy"])):
        cells = [t_first + i]
        for side in ("bid", "ask"):
            for j in range(C.LEVELS):
                cells += [m[f"{side}_px"][i, j], m[f"{side}_q"][i, j]]
        lines.append(",".join(num(c) for c in cells + [m["buy"][i], m["sell"][i]]))
    return "\n".join(lines)


def history(past_model, now_model):
    rows = now_model if past_model is None else {k: np.concatenate([past_model[k], now_model[k]]) for k in now_model}
    return table(rows, 1 - len(rows["buy"]))


def build(past_model, now_model, examples=None):
    """past_model 은 None(A0) 이거나 과거 30행. now_model 은 현재 1행. examples 는 A3 의 후속 10행 목록.
    모두 모델 단위. examples 가 없으면 A0·A1·A2 문장 그대로다."""
    block = ""
    if examples:
        block = (f"For reference, here is what actually followed {len(examples)} similar past moments of this stock "
                 "(same units, each shifted to start from the same best bid as t=0 here):\n\n"
                 + "".join(f"Example {i + 1}\n{table(e, 1)}\n\n" for i, e in enumerate(examples)))
    return TEXT.format(table=history(past_model, now_model), examples=block, n=C.FUTURE_S, levels=C.LEVELS)


SELECT_SCHEMA = {"type": "object", "properties": {"p": {"type": "array", "items": {"type": "number"}}},
                 "required": ["p"], "additionalProperties": False}

SELECT_TEXT = """Below is the limit order book of one stock, sampled once per second.
Each row is the book at the end of that second. t=0 is now.
Prices (p) are integer ticks relative to the best bid at t=0, so bid1_p at t=0 is 0.
Quantities (q) and traded volumes are in units of this stock's typical best-level size.
buy = buyer-initiated volume during that second, sell = seller-initiated volume.

{table}

Below are {k} candidate continuations for t=1 to t={n}. Each is what actually followed a similar past moment of this stock, shifted to start from the same best bid as t=0 here.

{candidates}Assign each candidate the probability that this market's next {n} seconds will look like it.
Return p, a list of exactly {k} probabilities in candidate order (Candidate 1 first) that sum to 1."""


def build_select(past_model, now_model, candidates):
    block = "".join(f"Candidate {i + 1}\n{table(c, 1)}\n\n" for i, c in enumerate(candidates))
    return SELECT_TEXT.format(table=history(past_model, now_model), k=len(candidates), n=C.FUTURE_S, candidates=block)


CONTEXT_TEXT = """Below is the limit order book of one stock, sampled once per second.
Each row is the book at the end of that second. t=0 is now.
Prices (p) are integer ticks relative to the best bid at t=0, so bid1_p at t=0 is 0.
Quantities (q) and traded volumes are in units of this stock's typical best-level size.
buy = buyer-initiated volume during that second, sell = seller-initiated volume.

{table}

Below are {k} past moments of this stock. Each shows the {s} seconds up to that moment's own t=0, shifted to start from the same best bid at t=0 as here.

{candidates}Assign each past moment the probability that it is the same kind of market situation as now, judged by how the book and the recent trading look.
Return p, a list of exactly {k} probabilities in candidate order (Candidate 1 first) that sum to 1."""


def build_context(past_model, now_model, contexts):
    block = "".join(f"Candidate {i + 1}\n{table(c, -C.CONTEXT_S)}\n\n" for i, c in enumerate(contexts))
    return CONTEXT_TEXT.format(table=history(past_model, now_model), k=len(contexts), s=C.CONTEXT_S, candidates=block)


def parse_select(text, k):
    """응답 → 합이 1인 확률 k 개. 읽을 수 없거나 길이가 다르거나 음수·합 0 이면 (None, 이유)."""
    try:
        p = np.asarray(json.loads(text)["p"], float)
    except (ValueError, KeyError, TypeError) as error:
        return None, f"parse: {error!r}"[:200]
    if len(p) != k or (p < 0).any() or not np.isfinite(p).all() or p.sum() <= 0:
        return None, f"bad weights: {p.tolist()}"[:200]
    return p / p.sum(), None


def parse(text):
    """응답 → 초별 목록 (고치지 않음). 읽을 수 없으면 (None, 이유)."""
    try:
        seconds = json.loads(text)["seconds"]
        out = [{"bid": [(int(l["p"]), float(l["q"])) for l in s["bid"]],
                "ask": [(int(l["p"]), float(l["q"])) for l in s["ask"]],
                "buy": float(s["buy"]), "sell": float(s["sell"])} for s in seconds]
    except (ValueError, KeyError, TypeError) as error:
        return None, f"parse: {error!r}"[:200]
    return out, None
