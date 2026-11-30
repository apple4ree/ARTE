"""키워드 규칙 조건 작성자 (열일곱 번째 등록의 비교 기준). LLM 없이 요청 글에서 조건을 만든다.

이 파일은 열일곱 번째 등록의 새 요청 (requests_test8.json) 을 만들기 전에 커밋한다 (규칙이 그 요청에 맞춰지지 않았음을 커밋 순서로 보인다).
- 국면: "first/last/final N seconds" 가 있으면 그 칸, 없으면 "then / followed by / before / after / finally / and then" 으로 글을 나눠
  (그런 낱말이 없고 시점 낱말 (begin·middle·end …) 이 둘 이상이면 쉼표로 나눠)
  국면 수만큼 60초를 고르게 나눈다 (2개 → 0~30·30~60, 3개 → 0~20·20~40·40~60). "middle" 은 가운데 국면, "throughout / entire / whole" 은 전체.
- 국면마다 낱말 → 항목 값. 값은 이 종목 창고 실제 10초 칸의 분위수 (constraint.ranges 와 같은 분포): 보통 높음 90%, 매우 높음 99%, 낮음 10%, 매우 낮음 1%.
"""
from __future__ import annotations

import re
from functools import lru_cache

import numpy as np

from . import config as C
from . import constraint as K2

F = {name: k for k, name in enumerate(K2.FEATURES)}
SPLIT = re.compile(r"\b(?:and then|then|followed by|before|after which|after|finally|eventually|until)\b", re.I)
STRONG = re.compile(r"\b(sharp|sharply|sudden|suddenly|massive|extreme|extremely|very|huge|violent|crash|plunge|explod|frenzy|absolutely|completely|incredibly|exceptionally)", re.I)

# (정규식, [(항목, 분위수 이름)]) : 분위수 이름 = hi (90%) / lo (10%) / zero (0) / mid (50%), STRONG 이면 hi → top (99%), lo → bottom (1%)
RULES = [
    (r"\b(pinned|frozen|freez|stationary|stagnant|unchanged|stuck|motionless|locked|no net change|flat price|price (?:stays|remains) (?:flat|still))",
     [("high-low", "zero"), ("price change share", "zero"), ("mid change", "zero")]),
    (r"\b(stable|steady price|calm price|range-bound|tight range|narrow range)", [("high-low", "lo"), ("price change share", "lo")]),
    (r"\b(erratic|volatil|wild|chaotic|choppy|whipsaw|flicker|fluctuat|noisy|noise|jumpy|swing)", [("high-low", "hi"), ("price change share", "hi")]),
    (r"\b(drop|fall|falls|falling|declin|slide|slid|sell-off|selloff|plunge|slip|lower|down|tumbl|sink|crash|gap(?:s)? down)", [("mid change", "neg")]),
    (r"\b(rise|rising|climb|rally|higher|surge[sd]? (?:up|higher)|jump|gap(?:s)? up|upward|soar|grind up|push(?:es)? the price up)", [("mid change", "pos")]),
    (r"\b(quiet|dormant|inactive|calm|no trad|devoid|lull|few trades|low volume|light volume|thin trading|almost no|virtually no|sparse)",
     [("buy volume", "lo"), ("sell volume", "lo"), ("trade share", "lo")]),
    (r"\b(active|heavy|high volume|high-volume|intense|busy|frenzy|surge in volume|massive volume|large volume|aggressive trading|heavy trading)",
     [("buy volume", "hi"), ("sell volume", "hi"), ("trade share", "hi")]),
    (r"\b(selling pressure|sellers|aggressive sell|seller-initiated|sell-side pressure|heavy selling|dumping)", [("sell volume", "hi"), ("buy volume", "lo")]),
    (r"\b(buying pressure|buyers|aggressive buy|buyer-initiated|heavy buying|bid up)", [("buy volume", "hi"), ("sell volume", "lo")]),
    (r"\b(wide spread|spread widens|widening spread|wide market|wide and)", [("spread", "hi")]),
    (r"\b(tight spread|narrow spread|tight market|tight and)", [("spread", "lo")]),
    (r"\b(thin book|thin order book|thin market|shallow|illiquid|thin liquidity|book (?:is |becomes )?thin|depth (?:dries|vanish))", [("depth", "lo")]),
    (r"\b(deep book|deep order book|thick|liquid market|very liquid|deep liquidity|book (?:is |becomes )?deep|exceptionally deep|incredibly deep)", [("depth", "hi")]),
    (r"\b(buy-side imbalance|lean(?:s|ing)? toward buyers|bid-heavy|bid side dominat|imbalance toward (?:the )?bid)", [("imbalance", "hi")]),
    (r"\b(sell-side imbalance|lean(?:s|ing)? toward sellers|ask-heavy|ask side dominat|imbalance toward (?:the )?ask)", [("imbalance", "lo")]),
    (r"\b(balanced book|balanced imbalance|book is balanced)", [("imbalance", "mid")]),
]


@lru_cache(maxsize=None)
def quantiles(symbol):
    from .renderer2 import build9
    sym, P, _, _, _ = build9()
    x = P[sym == C.SYMBOLS.index(symbol)].reshape(-1, len(K2.FEATURES))
    return {name: np.quantile(x, q, 0) for name, q in (("bottom", 0.01), ("lo", 0.1), ("mid", 0.5), ("hi", 0.9), ("top", 0.99))}


def phases(text):
    """[(시작 칸, 끝 칸 (포함 안 함), 글 조각)]."""
    t = text.lower()
    m = re.search(r"(?:first|opening|initial) (\w+) seconds", t)
    n = re.search(r"(?:last|final|closing) (\w+) seconds", t)
    words = {"ten": 10, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "fifteen": 15}
    num = lambda w: int(w) if w.isdigit() else words.get(w, 30)
    if m or n:
        out = []
        if m:
            a = int(round(num(m.group(1)) / 10))
            out += [(0, a, t[:m.end() + 60]), (a, 6, t[m.end():])]
        if n and not m:
            b = 6 - int(round(num(n.group(1)) / 10))
            out += [(0, b, t[:n.start()]), (b, 6, t[n.start():])]
        return out
    parts = [p for p in SPLIT.split(t) if p and p.strip()]
    markers = len(re.findall(r"\b(begin|start|initial|early|middle|mid-|halfway|end|ending|finally|close|later)", t))
    if len(parts) <= 1 and markers >= 2:                     # 쉼표로 이어진 국면 ("begin calm, wild in the middle, calm at the end")
        parts = [p for p in re.split(r",|;| and (?=\w+ (?:in|at|by) the)", t) if p.strip()]
    if len(parts) <= 1 or re.search(r"\b(throughout|entire|whole minute|all minute|the whole)", t):
        return [(0, 6, t)]
    k = len(parts)
    edges = [round(6 * i / k) for i in range(k + 1)]
    return [(edges[i], edges[i + 1], parts[i]) for i in range(k)]


def constraints(text, symbol):
    """요청 글 → (plan (6, 9), mask (6, 9)), renderer2 가 받는 꼴 (constraint.parse 와 같은 단위)."""
    q = quantiles(symbol)
    pl, mk = np.zeros((6, len(K2.FEATURES)), np.float32), np.zeros((6, len(K2.FEATURES)), bool)
    for a, b, part in phases(text):
        if a >= b:
            continue
        strong = bool(STRONG.search(part))
        for pat, items in RULES:
            if not re.search(pat, part, re.I):
                continue
            for item, level in items:
                k = F[item]
                if level == "zero":
                    v = 0.0
                elif level == "neg":
                    v = q["bottom" if strong else "lo"][k]
                elif level == "pos":
                    v = q["top" if strong else "hi"][k]
                elif level == "hi":
                    v = q["top" if strong else "hi"][k]
                elif level == "lo":
                    v = q["bottom" if strong else "lo"][k]
                else:
                    v = q["mid"][k]
                pl[a:b, k], mk[a:b, k] = v, True
    return pl, mk
