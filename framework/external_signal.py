"""봉 단위 외부 모델(LSTM·DQN·FaVOR 등)의 신호를 **우리 계좌 엔진으로** 집행한다.

**왜 따로 있나.** 우리 연구 파이프라인(`workflows/free_research`)은 진입 조건을 카탈로그 문법 식으로
받아 컴파일한다. 외부 모델의 출력은 식이 아니라 틱마다의 점수라 그 통로로 못 들어간다. 그렇다고
프레임워크에 "외부 점수" feature 를 심으면 정본이 비교군 사정에 오염되고, LLM 이 그 feature 를
조건으로 쓸 수도 있게 된다.

그래서 **정본은 한 줄도 건드리지 않고** 계좌 엔진(`portfolio.Replay`)만 재사용한다. 엔진은 원래
미리 계산된 신호 배열을 받도록 돼 있어서 그대로 꽂으면 된다.

    가설(LLM·비교군)  →  free_research  →  식 컴파일 →  signal  ┐
                                                                ├→  Replay  →  계좌·원장
    외부 모델(봉)      →  이 모듈        →  점수 → 문턱 → signal ┘

집행이 완전히 같다는 게 핵심이다 — 같은 BID1 지정가, 같은 큐 모델, 같은 정본 청산, 같은 자리 수,
같은 수수료. 차이는 "언제 사라고 했나" 하나뿐이다. 그래야 비교가 방법의 비교가 된다
(FINSABER 가 FinMem·FinAgent 를 통제 하네스에서 다시 돌렸더니 유의한 알파가 사라졌다).

봉 모델이 지켜야 할 인과성은 `bars.minute_bars` 의 `decision_tick` 이 정한다 — 봉 하나를 보고
살 수 있는 가장 이른 틱은 다음 봉의 첫 틱이다.

    from framework import external_signal as X
    signal = X.signal_from_bars(arrays, table, table["score"] > 0.6)
    result = X.replay(signals_by_symbol_date, profile)
"""
from __future__ import annotations

from typing import Any, Callable, Mapping, Sequence

import numpy as np
import pandas as pd

SCHEMA = "external_signal_replay.v1"


def signal_from_bars(arrays: Mapping[str, Any], table: pd.DataFrame,
                     enter: Sequence[bool] | np.ndarray) -> np.ndarray:
    """봉 단위 판단을 틱 단위 신호로 옮긴다. **그 봉의 다음 틱에서만 켠다.**

    `enter[i]` 는 i 번째 봉을 보고 내린 판단이다. 그것을 같은 봉 안의 틱에 켜면 미래를 보는
    것이므로 `decision_tick`(다음 봉의 첫 틱) 한 자리에만 켠다. 마지막 봉은 뒤에 틱이 없어
    (`decision_tick == -1`) 버린다.

    한 틱만 켜는 이유: 신호를 다음 봉 내내 켜 두면 그 봉 안에서 재진입이 반복되어 "봉 하나에
    한 번 판단한다"는 원래 방법과 달라진다. 진입 기회는 판단 한 번에 한 번이다.
    """
    length = len(np.asarray(arrays["time_s"]))
    signal = np.zeros(length, dtype=bool)
    if table.empty:
        return signal
    enter = np.asarray(enter, dtype=bool)
    if len(enter) != len(table):
        raise ValueError(f"판단 수 {len(enter)} 와 봉 수 {len(table)} 가 다르다")
    ticks = table["decision_tick"].to_numpy()
    usable = (ticks >= 0) & enter
    signal[ticks[usable].astype(int)] = True
    return signal


def _job(profile: Mapping[str, Any]) -> dict[str, Any]:
    """계좌 엔진이 읽는 실행 규칙. 정본 프로필에서 그대로 옮긴다 — 여기서 새로 정하지 않는다."""
    entry, exit_rule = profile.get("entry") or {}, profile.get("exit") or {}
    return {
        "limit_entry": entry.get("model") == "BEST_QUOTE_QUEUE",
        "limit_exit": exit_rule.get("model") == "BEST_QUOTE_QUEUE",
        "entry_max_rest_seconds": entry.get("max_rest_seconds"),
        "entry_max_rest_ticks": entry.get("max_rest_ticks"),
        "cancel_when_entry_signal_false": False,
        "horizon_seconds": exit_rule.get("max_holding_seconds"),
        "stop_gross_bps": exit_rule.get("stop_gross_bps"),
        "trailing_drawdown_gross_bps": exit_rule.get("trailing_drawdown_gross_bps"),
        # 칸 기준 추적. 미국처럼 호가 단위가 고정인 시장에서는 이쪽을 쓴다
        "exit_trailing_ticks": exit_rule.get("trailing_drawdown_ticks"),
        "trailing_limit_rest_seconds": exit_rule.get("limit_rest_seconds"),
        "follow_seconds": exit_rule.get("follow_seconds"),
    }


def replay(signals: Mapping[str, Mapping[str, tuple[Mapping[str, Any], np.ndarray]]],
           profile: Mapping[str, Any], *, contract_id: str = "EXTERNAL") -> dict[str, Any]:
    """날짜별 신호를 정본 계좌 엔진으로 재생한다.

    `signals[date][symbol] = (arrays, signal)`. 날짜는 들어온 순서가 아니라 날짜순으로 돈다 —
    계좌가 하루를 이어받기 때문이다.
    """
    from .portfolio import Replay

    settings = {**(profile.get("portfolio") or {}), "exit": profile.get("exit"),
                "entry": profile.get("entry"), "session": profile.get("session")}
    engine = Replay(contract_id, settings)
    job = _job(profile)
    dates = sorted(signals)
    for date in dates:
        prepared = {}
        for symbol, (arrays, signal) in sorted(signals[date].items()):
            flags = np.asarray(signal, dtype=bool)
            if len(flags) != len(np.asarray(arrays["time_s"])):
                raise ValueError(f"{symbol} {date}: 신호 길이가 틱 수와 다르다")
            prepared[symbol] = {"arrays": arrays, "signal": flags, "entry_condition": flags,
                                "job": dict(job), "blocked": 0, "features": {}}
        engine.day(date, prepared)
    summary = engine.summary(dates)
    return {"schema": SCHEMA, "contract_id": contract_id, "dates": dates,
            "profile_id": profile.get("profile_id"), "portfolio": summary}


def bar_model_signals(load: Callable[[str, str], Mapping[str, Any]],
                      decide: Callable[[Mapping[str, Any], pd.DataFrame], np.ndarray],
                      symbols: Sequence[str], dates: Sequence[str]) -> dict[str, dict[str, tuple]]:
    """봉 모델 하나를 종목-일 전체에 돌려 신호를 모은다.

    `decide(arrays, table)` 가 봉 수만큼의 boolean 을 낸다. 모델이 무엇이든(LSTM·DQN·규칙)
    이 자리만 맞추면 된다 — 학습은 부르는 쪽 몫이고, 여기서는 이미 학습된 것을 돌린다.
    """
    from . import bars

    out: dict[str, dict[str, tuple]] = {}
    for date in dates:
        for symbol in symbols:
            arrays = load(symbol, date)
            table = bars.minute_bars(arrays)
            signal = signal_from_bars(arrays, table, decide(arrays, table))
            out.setdefault(str(date), {})[str(symbol)] = (arrays, signal)
    return out
