"""꼭 맞아야 하는 것 세 개: 단위 왕복, 보정기 규칙, 미래 안 보기.

    .venv/bin/python -m pytest llm_lob/test_llm_lob.py -q
"""
import numpy as np

from llm_lob import baselines as B
from llm_lob import config as C
from llm_lob import grid as G
from llm_lob import prompt as P
from llm_lob import repair as R
from llm_lob import run
from llm_lob import windows as W


def test_encode_decode_roundtrip():
    s = W.starts("dev")[0]
    unit = G.units()[s.symbol]
    w = W.past(s)
    ref = int(W.current(s)["bid_px"][0, 0])
    back = P.decode(P.encode(w, ref, unit), ref, unit)
    assert np.array_equal(back["bid_px"], w["bid_px"]) and np.array_equal(back["ask_px"], w["ask_px"])
    assert np.allclose(back["bid_q"], w["bid_q"], atol=0.005 * unit)      # 소수 2자리 반올림만큼
    m = P.encode(w, ref, unit)
    assert (m["bid_q"] > 0).all() and (m["ask_q"] > 0).all()               # 실제 양수 수량이 0 으로 보이면 안 된다


def level(bid, ask, buy=0.0, sell=0.0):
    return {"bid": bid, "ask": ask, "buy": buy, "sell": sell}


def test_repair_rules():
    good = level([(0, 1), (-1, 1), (-2, 1), (-3, 1), (-4, 1)], [(1, 1), (2, 1), (3, 1), (4, 1), (5, 1)])
    assert R.is_ok(good)
    unsorted = level(good["bid"][::-1], good["ask"], buy=-1)
    fixed = R.fix(unsorted)
    assert fixed["bid"] == good["bid"] and fixed["buy"] == 0
    dup = level(good["bid"] + [(0, 2)], good["ask"])
    assert R.fix(dup)["bid"][0] == (0, 3)
    crossed = level([(2, 1)] + good["bid"], [(1, 1), (2, 1), (3, 1), (4, 1), (5, 1), (6, 1)])
    f = R.fix(crossed)                                   # 2 ≥ 1 이라 양쪽 1호가를 뺀다
    assert f["bid"][0] == (0, 1) and f["ask"][0] == (2, 1)
    short = level(good["bid"][:4], good["ask"])
    assert R.fix(short) is None

    now = R.to_row(good)
    rows, status = R.repair([unsorted, short], now)
    assert status == ["fixed", "fallback"] + ["fallback"] * (C.FUTURE_S - 2)
    assert np.array_equal(rows["bid_px"][1], rows["bid_px"][0])       # 대체 = 직전 상태
    rows, status = R.repair(None, now)
    assert status == ["fallback"] * C.FUTURE_S and np.array_equal(rows["bid_px"][0], now["bid_px"][0])


def test_no_future_used():
    """시작 시각 뒤 격자를 지워도 프롬프트·교체 과거·검색 기준선 선택이 같아야 한다."""
    s = W.starts("test")[5]
    unit = G.units()[s.symbol]

    def snapshot():
        W.swap_past.cache_clear()
        ref = int(W.current(s)["bid_px"][0, 0])
        swapped, source, _ = W.swap_past(s)
        picks = [[(x["bid_px"][0, 0], x["ask_q"][0, 0]) for x in B.retrieval(s, c)] for c in ("A0", "A1", "A2")]
        cands = [(x["bid_px"][0, 0], x["ask_q"][0, 0]) for x in B.candidates(s)]      # A3 예시·고르기 후보
        return (P.build(P.encode(swapped, ref, unit), P.encode(W.current(s), ref, unit)), source, picks, cands,
                run.s_prompt(s))

    before = snapshot()
    g = G.load(s.symbol, s.date)
    saved = {k: v.copy() for k, v in g.items()}
    try:
        for k in g:
            g[k][s.t0 + 1:] = -999
        assert snapshot() == before
    finally:
        for k in g:
            g[k][:] = saved[k]
    assert len(B.retrieval(s)) == C.SAMPLES_A


def test_crps_mix_matches_samples():
    """균등 확률의 정확한 혼합 CRPS 는 표본 공식(1/(2K²))과 같고, 한 점이면 절대오차다."""
    from llm_lob.score import crps_mix
    x, y = np.array([0.0, 2.0, 5.0, -1.0]), 1.0
    k = len(x)
    by_samples = np.abs(x - y).mean() - np.abs(x[:, None] - x[None, :]).sum() / (2 * k * k)
    assert np.isclose(crps_mix(np.full(k, 1 / k), x, y), by_samples)
    assert np.isclose(crps_mix(np.eye(k)[2], x, y), abs(x[2] - y))
    w = np.zeros(k)
    order = np.array([2, 0, 3, 1])                     # 보여준 순서 → 가까운 순 번호
    w[order] = [0.7, 0.1, 0.1, 0.1]                     # 첫 번째로 보여준 후보(가까운 순 2번)가 0.7
    assert w[2] == 0.7


def test_signflip_and_holm():
    from llm_lob.score import holm, signflip_p
    days = np.repeat(np.arange(10), 3).astype(str)
    assert np.isnan(signflip_p(np.full(30, np.nan), days))
    assert np.isclose(signflip_p(np.ones(30), days), 2 / 1024)          # 날짜 10개가 모두 같은 부호면 최소 p
    assert np.allclose(holm([0.01, 0.04, 0.03]), [0.03, 0.06, 0.06])
