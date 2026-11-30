# 활성 프레임워크 정리 — B·C 흡수/삭제 + conditioned_eval OOS 수정 (구현 계획)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 병존하던 3개 평행 루프(A 활성 / B·C 고아)를 활성 파이프라인 A로 수렴 — B·C의 아이디어(①굴림 walk-forward ②PASS 판정 고리 ③시간/스프레드 진단 슬라이스)만 흡수하고 나머지 삭제, 그리고 conditioned_eval을 진짜 5일 OOS 판정으로 교정.

**Architecture:** 결정론 strategy_search 파이프라인. 후보는 선언적 데이터(predicate 조합). 진입=queue maker 근사, 청산=taker. 문턱은 발굴 창에서 동결. 설계 정본: `docs/superpowers/specs/2026-07-23-framework-consolidation-BC-absorb-design.md`.

**Tech Stack:** Python 3.10, numpy/pandas/numba, pytest. venv `.venv/` (`source .venv/bin/activate` 선행).

## Global Constraints

- **인과성 불변**: 어떤 결정도 결정 시점 이후 데이터를 사용하지 않는다. Part 0 문턱은 발굴 창(`scope.train_dates`) 동결 유지·OOS는 판정 전용. Part 1 창은 `dates[i-window:i]`로 test_day를 엄격히 선행. Part 3 진입 불변·절대 문턱만(분위수·배치통계 금지).
- **봉인 금지**: `config.SEALED_DATES`(0421~0427)는 어디서도 소비 금지. 기존 `assert_no_sealed_overlap` 가드 유지.
- **long-only, queue 실행모델**: short 없음. Part 1 굴림 검증은 A와 동일한 `queue_execution=True`(v0 no-queue 아님).
- **다운스트림 호환**: `conditioned_yield.json`의 소비자(`_freeze_entry_stage`→`canonical_pipeline_adapter`, evidence_pack)가 읽는 키 이름은 보존한다 — 의미/독스트링만 갱신.
- **삭제 안전**: 삭제 전 각 파일 import처가 B·C 내부·테스트뿐임을 재확인. 활성 파이프라인·`canonical_pipeline_adapter`가 참조하면 삭제 금지.
- 모든 실험/스크립트는 기존 패턴(폴더 layout, 네이밍) 우선. 테스트는 실제 assert(빈 테스트 금지).

---

### Task 1: Part 0 — conditioned_eval를 5일 순수 OOS 판정으로

**Files:**
- Modify: `analysis/strategy_search/conditioned_eval.py` (`judge_specs` 195-244, `main` 281-400)
- Modify: `experiment_harness/pipelines.py` (`_conditioned_eval_stage` 103-120)
- Test: `tests/test_conditioning_gate_split.py` (재작성)

**Interfaces:**
- Consumes: `A: pd.DataFrame`(columns spec/date/sym/net/regime/minute/spread_bps/net_taker/filled), `oos_dates: list[str]`. `main`은 `results.scope.train_dates`·`results.scope.eval_dates` 존재.
- Produces: `judge_specs(A, oos_dates) -> (rec: list[dict], meta: dict)` — rec의 키 `spec/verdict/sum_queue_net_bps/mean_queue_net_bps_per_attempt/mean/mean_taker/n_confirmation_attempts/n_confirmation_fills/fill_rate_confirmation/n_confirmation_symbols/chosen/taker_penalty/n` **보존**(다운스트림 호환). 판정만 5일 전체로.

**배경**: 현재 하네스가 conditioned_eval에 2일 발굴 창(`:is_dates_expanded`)을 넘겨, miner가 둘째 날 수익으로 승격한 후보를 같은 둘째 날에서 재확인 → 동어반복. 문턱은 `frozen_plan`이 `scope.train_dates`로 동결하므로 평가 날짜를 5일 OOS로 옮겨도 인과 유지.

- [ ] **Step 1: 테스트 재작성 (실패 확인)** — `tests/test_conditioning_gate_split.py` 전체를 아래로 교체.

```python
"""77-primitive 진입의 5일 순수 OOS queue 수익 판정 계약."""
from __future__ import annotations

import pandas as pd
import pytest

from analysis.strategy_search.conditioned_eval import judge_specs

OOS = ["20260326", "20260327", "20260330", "20260331", "20260401"]


def _frame(nets_by_date: dict[str, float]) -> pd.DataFrame:
    rows = []
    for date, net in nets_by_date.items():
        rows.extend(
            {"spec": "s1", "date": date, "sym": "005930", "net": net,
             "filled": True, "net_taker": net - 1.0}
            for _ in range(3)
        )
    return pd.DataFrame(rows)


def test_judges_on_all_oos_days_not_a_half() -> None:
    # 5일 전부가 판정에 들어간다: 15 시도(3×5), 총합 = 3*(1+1+1+1+1)=15
    frame = _frame({d: 1.0 for d in OOS})
    rec, meta = judge_specs(frame, OOS)
    row = rec[0]
    assert row["n_confirmation_attempts"] == 15
    assert row["sum_queue_net_bps"] == pytest.approx(15.0)
    assert row["verdict"] == "PROFITABLE"
    assert sorted(meta["judge_dates"]) == OOS


def test_first_day_is_not_excluded_from_judgment() -> None:
    # 옛 동작(둘째 절반만 판정)이면 첫날 음수가 무시돼 PROFITABLE이 됐다.
    # 새 동작: 5일 전체 합산이므로 첫날 큰 음수가 총합을 음수로 만든다.
    frame = _frame({"20260326": -100.0, "20260327": 1.0, "20260330": 1.0,
                    "20260331": 1.0, "20260401": 1.0})
    rec, _ = judge_specs(frame, OOS)
    assert rec[0]["verdict"] == "UNPROFITABLE"


def test_unfilled_stay_zero_in_population() -> None:
    frame = pd.DataFrame([
        {"spec": "s1", "date": "20260326", "sym": "005930", "net": 3.0,
         "filled": True, "net_taker": 2.0},
        {"spec": "s1", "date": "20260327", "sym": "005930", "net": 0.0,
         "filled": False, "net_taker": None},
    ])
    rec, _ = judge_specs(frame, OOS)
    row = rec[0]
    assert row["n_confirmation_attempts"] == 2
    assert row["n_confirmation_fills"] == 1
```

Run: `.venv/bin/pytest tests/test_conditioning_gate_split.py -q` → FAIL (judge_specs still halves; `judge_dates` missing).

- [ ] **Step 2: `judge_specs` 교체** — 시간순 반분 제거, 전달된 OOS 전체에서 판정. `split_dates_for_conditioning`(188-192) 및 그 유일 사용처 제거.

```python
def judge_specs(A: pd.DataFrame, oos_dates, **_unused) -> tuple[list[dict], dict]:
    """5일 순수 OOS 전체에서 후보별 queue 수익을 판정한다.

    문턱은 발굴 창에서 이미 동결됐고(frozen_plan, scope.train_dates), OOS 날짜는
    이 실행의 후보 선택에 쓰이지 않은 '처음 보는 날'이다 — 여기서 판정에만 쓴다.
    최소 시도·꼬리·종목·통계 견고성 조건은 추가하지 않는다(4중 게이트는 파킹).
    """
    judge_set = {str(d) for d in oos_dates}
    rec: list[dict] = []
    for sid, g in A.groupby("spec"):
        g = g[g["date"].astype(str).isin(judge_set)].reset_index(drop=True)
        attempts = int(len(g))
        fills = int(g["filled"].sum()) if "filled" in g else attempts
        total = float(pd.to_numeric(g["net"], errors="coerce").fillna(0.0).sum())
        mean = float(total / attempts) if attempts else 0.0
        taker_values = (
            pd.to_numeric(g["net_taker"], errors="coerce").dropna()
            if len(g) and "net_taker" in g else pd.Series(dtype=float)
        )
        mean_taker = float(taker_values.mean()) if len(taker_values) else None
        profitable = attempts > 0 and fills > 0 and total > 0.0 and mean > 0.0
        rec.append({
            "spec": sid,
            "n": int(len(g)),
            "n_confirmation_attempts": attempts,
            "n_confirmation_fills": fills,
            "fill_rate_confirmation": float(fills / attempts) if attempts else 0.0,
            "n_confirmation_symbols": int(g["sym"].nunique()) if len(g) else 0,
            "chosen": "none",
            "verdict": "PROFITABLE" if profitable else "UNPROFITABLE",
            "sum_queue_net_bps": total,
            "mean_queue_net_bps_per_attempt": mean,
            "mean": mean,
            "mean_taker": mean_taker,
            "taker_penalty": (mean - mean_taker) if mean_taker is not None else None,
        })
    meta = {
        "judge_dates": sorted(judge_set),
        "selection_policy": {
            "primary": "sum_queue_net_bps",
            "secondary": "mean_queue_net_bps_per_attempt",
            "robustness_used": False,
            "refinement_used": False,
        },
    }
    return rec, meta
```

`main`의 `judge_specs(A, args.oos_dates)` 호출부(380)와 출력의 `"confirmation_split": split_meta`(392)는 `"judge_meta": split_meta`로 키 변경. `"oos_dates": args.oos_dates`(394)는 그대로(이제 진짜 OOS). `split_dates_for_conditioning` 정의 삭제.

- [ ] **Step 3: `main`에 OOS/발굴창 서로소·시간순 가드 추가** — 봉인 가드(285-289) 바로 뒤에 삽입.

```python
    # OOS는 발굴 창(문턱 동결에 쓴 날)과 서로소이고 그보다 뒤여야 한다 — 판정 전용.
    _scope = (json.load(open(args.results)).get("scope") or {}) if Path(args.results).exists() else {}
    _mine_days = {str(d) for d in (_scope.get("train_dates") or [])} | {str(d) for d in (_scope.get("eval_dates") or [])}
    _oos = {str(d) for d in args.oos_dates}
    if _mine_days & _oos:
        raise SystemExit(f"OOS 누수: 발굴 창과 겹침 {sorted(_mine_days & _oos)} — OOS는 발굴에 안 쓴 날이어야 함")
    if _mine_days and _oos and min(_oos) <= max(_mine_days):
        raise SystemExit(f"OOS 순서 위반: OOS 최소 {min(_oos)} ≤ 발굴 최대 {max(_mine_days)} — OOS는 발굴 뒤여야 함")
```

(`json`·`Path`는 이미 import됨. `_load_specs`가 이미 results를 읽지만, 가드는 scope만 필요하므로 위 가벼운 재로드로 충분.)

- [ ] **Step 4: 하네스 스테이지 날짜 교체** — `experiment_harness/pipelines.py:113` `"--oos-dates", ":is_dates_expanded"` → `"--oos-dates", ":oos_dates_expanded"`. 위 주석(108-112)도 "2일 발굴 창" → "5일 순수 OOS 판정"으로 갱신.

- [ ] **Step 5: 전체 관련 테스트 실행** — `.venv/bin/pytest tests/test_conditioning_gate_split.py tests/ -q -k "conditioned or pipeline or harness"` → PASS. 이어 `_freeze_entry_stage` 소비자 회귀 없나 `tests/` 전체 스모크.

- [ ] **Step 6: Commit** — `git add -A && git commit -m "fix(conditioned_eval): 판정을 2일 재확인→5일 순수 OOS로 교정 (동어반복 제거)"`

---

### Task 2: Part 1 — 굴림(rolling) walk-forward 검증 모듈 + 정식 스테이지

**Files:**
- Create: `analysis/strategy_search/walk_forward_validation.py`
- Modify: `experiment_harness/pipelines.py` (신규 `_walk_forward_validation_stage`, 4개 파이프라인 stages, run_output 경로)
- Test: `tests/test_walk_forward_validation.py`

**Interfaces:**
- Consumes: `conditioned_eval._load_specs/_init/_gen_date`, `build_frozen_thresholds.build_frozen/needed_pairs`, `config`.
- Produces: `run(results_json, dates, *, window=3, stride=None) -> pd.DataFrame`(cols spec/date/sym/net/regime/minute/spread_bps/net_taker/filled + test_day). `summarize(wf) -> dict`(종목별 + pooled + 군집 t + 양수날). `main()`이 JSON 출력.

**배경**: C의 `walk_forward.py` 골격 이식 — 단, 조건화(`search_conditions`/refinement) 완전 제거, A의 queue 실행모델 사용(`_init(..., queue_execution=True)`). 질문: "매 며칠 재보정해도 살아남나?"

- [ ] **Step 1: 인과성 테스트 작성 (실패 확인)** — `tests/test_walk_forward_validation.py`.

```python
"""굴림 walk-forward 검증의 인과성·집계 계약."""
from __future__ import annotations

import numpy as np
import pandas as pd

from analysis.strategy_search import walk_forward_validation as wfv


def test_window_strictly_precedes_test_day(monkeypatch) -> None:
    """창은 test_day 직전 W일만 — test_day나 미래일이 창에 들어가면 실패."""
    dates = ["d0", "d1", "d2", "d3", "d4"]
    seen_windows = []

    def fake_build_frozen(syms, win, pairs, stride, pooled):
        seen_windows.append(list(win))
        return {syms[0]: {}}

    def fake_gen_day(specs, syms, stride, frozen, date):
        return pd.DataFrame([{"spec": "s", "date": date, "sym": syms[0], "net": 1.0,
                              "regime": "SIDE", "minute": 600, "spread_bps": 5.0,
                              "net_taker": float("nan"), "filled": True, "test_day": date}])

    monkeypatch.setattr(wfv, "build_frozen", fake_build_frozen)
    monkeypatch.setattr(wfv, "_load_specs", lambda p: ([{"kind": "combo", "setup": []}],
                                                        {"scope": {"symbols": ["005930"]}}))
    monkeypatch.setattr(wfv, "needed_pairs", lambda specs: [])
    monkeypatch.setattr(wfv, "_gen_day", fake_gen_day)

    wf = wfv.run("dummy.json", dates, window=2)
    # test_day는 항상 창 뒤 (i>=window). 각 창은 정확히 직전 2일, test_day/미래 미포함.
    for i, win in zip(range(2, len(dates)), seen_windows):
        assert win == dates[i - 2:i]
        assert dates[i] not in win
        assert all(w < dates[i] for w in win)
    assert set(wf["test_day"]) == {"d2", "d3", "d4"}


def test_summarize_partitions_and_clustered_t() -> None:
    wf = pd.DataFrame({
        "sym": ["005930", "005930", "000660"],
        "test_day": ["d2", "d3", "d2"],
        "net": [2.0, -1.0, 3.0],
        "net_taker": [np.nan, np.nan, np.nan],
    })
    s = wfv.summarize(wf)
    assert s["n_trades"] == 3
    assert {r["sym"] for r in s["per_symbol"]} == {"005930", "000660"}
    assert "pooled_net_mean" in s and "clustered_t" in s
```

Run: `.venv/bin/pytest tests/test_walk_forward_validation.py -q` → FAIL (module 없음).

- [ ] **Step 2: 모듈 구현** — `analysis/strategy_search/walk_forward_validation.py`.

```python
"""굴림(rolling) walk-forward 검증 (정식) — 신호 고정, 매 스텝 문턱 재동결 (2026-07-23).

C의 walk_forward.py v0 골격을 활성 표면으로 승격하며 흡수:
  - 조건화(refinement/conditioning_search) 완전 제거 — 실측 null + 이중사용 함정.
  - A의 활성 queue 실행모델로 실행(_init queue_execution=True) — 검증 대상과 체결 의미론 일치.
  - 매 스텝: win=dates[i-window:i]에서 pooled 문턱 재동결 → test_day=dates[i]에서 판정.
    시간 전진(인과), 봉인 제외. queue net을 종목별·군집 t로 보고.

질문: "이 신호를 매 며칠 recent 창으로 재보정해 굴렸다면 queue net이 양수였나?"
주의: PASS≠실거래 수익(스냅샷 queue 근사). 신뢰도는 종목-일 군집(겹침 반영).
"""
from __future__ import annotations

import argparse
import glob
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd

from analysis.strategy_search import config
from analysis.strategy_search.conditioned_eval import _load_specs, _init, _gen_date
from analysis.strategy_search.build_frozen_thresholds import build_frozen, needed_pairs

COLS = ["spec", "date", "sym", "net", "regime", "minute", "spread_bps", "net_taker", "filled"]


def _gen_day(specs, syms, stride, frozen, date) -> pd.DataFrame:
    # A의 활성 queue 실행모델로 검출 (v0 no-queue 아님)
    _init(specs, syms, stride, frozen, queue_execution=True)
    return pd.DataFrame(_gen_date(date), columns=COLS)


def run(results_json: str, dates: list[str], *, window: int = 3, stride: int | None = None) -> pd.DataFrame:
    stride = stride or config.STRIDE
    specs, results = _load_specs(results_json)
    syms = [str(s).zfill(6) for s in results["scope"]["symbols"]]
    combo_specs = [s for s in specs if s.get("kind", "combo") == "combo"]
    pairs = needed_pairs(combo_specs)
    out = []
    for i in range(window, len(dates)):
        test_day = dates[i]
        win = dates[i - window:i]          # 직전 W일만 — 엄격히 선행(인과)
        built = build_frozen(syms, win, pairs, stride=stride, pooled=True)
        shared = next(iter(built.values()), {})
        frozen = {s: shared for s in syms}
        td = _gen_day(specs, syms, stride, frozen, test_day)
        if not len(td):
            continue
        out.append(td.assign(test_day=test_day))
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame(columns=COLS + ["test_day"])


def _clustered_t(x: np.ndarray) -> tuple[float, float]:
    x = np.asarray(x, float)
    if len(x) < 2 or x.std(ddof=1) == 0:
        return (float(x.mean()) if len(x) else float("nan")), float("nan")
    return float(x.mean()), float(x.mean() / (x.std(ddof=1) / np.sqrt(len(x))))


def summarize(wf: pd.DataFrame) -> dict:
    """종목별 분해(기본) + pooled + 종목-일 군집 t + 양수날. queue net 기준."""
    if not len(wf):
        return {"n_trades": 0, "per_symbol": [], "pooled_net_mean": float("nan"),
                "clustered_t": float("nan"), "pos_days": 0, "n_days": 0}
    w = wf.copy(); w["sym"] = w["sym"].astype(str).str.zfill(6)
    per_symbol = []
    for sym, g in w.groupby("sym"):
        byd = g.groupby("test_day")["net"].mean()
        per_symbol.append({
            "sym": sym, "n": int(len(g)), "days": int(g["test_day"].nunique()),
            "net_mean": float(g["net"].mean()), "net_median": float(g["net"].median()),
            "pos_days": int((byd > 0).sum()), "n_days": int(len(byd)),
        })
    per_symbol.sort(key=lambda r: -r["net_mean"])
    byd = w.groupby("test_day")["net"].mean()
    sd = w.groupby(["sym", "test_day"])["net"].mean().values
    _, t_sd = _clustered_t(sd)
    return {
        "n_trades": int(len(w)),
        "per_symbol": per_symbol,
        "n_pos_symbols": int(sum(1 for r in per_symbol if r["net_mean"] > 0)),
        "n_symbols": len(per_symbol),
        "pooled_net_mean": float(w["net"].mean()),
        "clustered_t": float(t_sd),
        "pos_days": int((byd > 0).sum()),
        "n_days": int(len(byd)),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="굴림 walk-forward 검증 — 매 스텝 문턱 재동결.")
    ap.add_argument("--results", required=True, help="miner results.json (scope.symbols/train_dates)")
    ap.add_argument("--symbols", nargs="*", help="유니버스(생략 시 results.scope)")
    ap.add_argument("--window", type=int, default=3)
    ap.add_argument("--stride", type=int, default=config.STRIDE)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    # 대상 = 발굴+OOS(봉인 제외), 시간순
    dates = sorted(set(list(config.MINING_DATES) + list(config.OOS_DATES)))
    sealed = set(str(d) for d in config.SEALED_DATES)
    dates = [d for d in dates if d not in sealed]
    wf = run(args.results, dates, window=args.window, stride=args.stride)
    summary = summarize(wf)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps({
        "window": args.window, "dates": dates, "sealed_excluded": sorted(sealed),
        "execution_model": config.ENTRY_EXECUTION_MODEL,
        "note": "PASS≠실거래 수익(스냅샷 queue 근사). 굴림 재보정 견고성 진단.",
        **summary,
    }, ensure_ascii=False, indent=2) + "\n")
    print(f"walk-forward 검증: {summary['n_trades']} 거래, pooled net {summary['pooled_net_mean']:+.2f}, "
          f"군집 t={summary['clustered_t']:.2f}, 양수종목 {summary['n_pos_symbols']}/{summary['n_symbols']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 3: 테스트 통과 확인** — `.venv/bin/pytest tests/test_walk_forward_validation.py -q` → PASS.

- [ ] **Step 4: 하네스 스테이지 배선** — `experiment_harness/pipelines.py`.
  (a) `_conditioned_eval_stage` 정의 아래에 추가:

```python
def _walk_forward_validation_stage() -> Stage:
    """굴림 재보정 견고성 — 매 스텝 직전 창 문턱 재동결 → 다음 날 판정 (정식 상시 스테이지)."""
    return Stage(
        id="03_walk_forward_validation", name="rolling walk-forward recalibration robustness",
        cmd=["python", "-m", "analysis.strategy_search.walk_forward_validation"],
        args_template=[
            "--results", ":mine_results_path",
            ":universe_symbols_args",
            "--out", ":walk_forward_path",
        ],
        expected_outputs=["{walk_forward_path}"],
        timeout_sec=7200,
    )
```

  (b) 4개 파이프라인(`STRATEGY_SEARCH`, `STRATEGY_SEARCH_EXIT_RESEARCH`, `STRATEGY_SEARCH_AGENT_EVAL`, `STRATEGY_SEARCH_EXIT_AGENT_EVAL`)의 stages에서 `_conditioned_eval_stage()` **바로 뒤에** `_walk_forward_validation_stage()` 삽입.
  (c) `resolve_pipeline`의 `paths` dict(485 근처)에 추가: `'walk_forward_path': str(run_output / 'walk_forward_validation.json'),`
  (d) `:universe_symbols_args` placeholder가 다른 스테이지처럼 해석되는지 확인(이미 `_mine_stage`/`_conditioned_eval_stage`가 사용 — 동일 처리).

- [ ] **Step 5: 하네스 배선 회귀 테스트** — 파이프라인 정의를 검증하는 기존 테스트(`tests/` 중 pipelines/harness 관련) 실행 + `.venv/bin/python -c "from experiment_harness.pipelines import get_pipeline; print([s.id for s in get_pipeline('strategy_search').stages])"` → `03_walk_forward_validation` 포함 확인.

- [ ] **Step 6: Commit** — `git commit -m "feat(walk_forward): 굴림 재보정 견고성 검증을 정식 스테이지로 흡수 (C→A, 조건화 제거·queue 실행)"`

---

### Task 3: Part 2 — PASS 판정 고리 닫기

**Files:**
- Modify: `analysis/strategy_search/snapshot_queue_package_backtest.py` (OOS 판정 후 패키지 verdict 갱신 + final 출력)
- Modify: `experiment_harness/pipelines.py` (`_package_oos_replay_stage`에 `--package-out`, run_output 경로)
- Test: `tests/test_package_verdict_loop.py`

**Interfaces:**
- Consumes: `algorithm_package.AlgorithmPackage.from_dict/to_dict`, 08의 OOS 판정 결과(PROFITABLE/UNPROFITABLE).
- Produces: `finalize_package_verdict(package_dict: dict, oos_profitable: bool) -> dict` — `evaluator_result.verdict`를 `"PASS"`(oos_profitable) / `"FAIL"`(아니면)로 세팅해 반환. `snapshot_queue_package_backtest`가 `--package-out` 지정 시 final 패키지 기록.

**배경**: 현재 `canonical_pipeline_adapter`가 assembly 시 verdict를 `UNVALIDATED/FAIL`로 고정(204). 08의 OOS 판정이 `oos_evaluation.json`에만 남아 패키지로 안 돌아옴 → "PASS" 도달 불가.

- [ ] **Step 1: 테스트 작성 (실패 확인)** — `tests/test_package_verdict_loop.py`.

```python
"""5일 OOS 판정을 패키지 verdict로 되써넣는 고리 계약."""
from __future__ import annotations

from analysis.strategy_search.snapshot_queue_package_backtest import finalize_package_verdict


def _pkg(verdict="UNVALIDATED"):
    return {"evaluator_result": {"verdict": verdict, "note": "x"}, "id": "MK06-t"}


def test_oos_profitable_becomes_pass() -> None:
    out = finalize_package_verdict(_pkg(), oos_profitable=True)
    assert out["evaluator_result"]["verdict"] == "PASS"


def test_oos_unprofitable_becomes_fail() -> None:
    out = finalize_package_verdict(_pkg(), oos_profitable=False)
    assert out["evaluator_result"]["verdict"] == "FAIL"


def test_does_not_mutate_input() -> None:
    p = _pkg()
    finalize_package_verdict(p, oos_profitable=True)
    assert p["evaluator_result"]["verdict"] == "UNVALIDATED"  # 원본 보존
```

Run: `.venv/bin/pytest tests/test_package_verdict_loop.py -q` → FAIL.

- [ ] **Step 2: `finalize_package_verdict` 구현** — `snapshot_queue_package_backtest.py`에 함수 추가(모듈 상단 헬퍼 구역).

```python
import copy

def finalize_package_verdict(package_dict: dict, oos_profitable: bool) -> dict:
    """5일 OOS 재생 판정을 패키지의 evaluator_result.verdict로 되써넣는다.

    OOS profitable → PASS(완전 검증), 아니면 FAIL. 08 미실행 시 호출 안 됨(UNVALIDATED 유지).
    입력은 변경하지 않는다(deepcopy 반환).
    """
    out = copy.deepcopy(package_dict)
    er = out.setdefault("evaluator_result", {})
    er["verdict"] = "PASS" if oos_profitable else "FAIL"
    er["oos_verdict_source"] = "08_oos_package_replay"
    return out
```

- [ ] **Step 3: `main`/CLI 배선** — `snapshot_queue_package_backtest`의 argparse에 `--package-out`(optional) 추가. OOS 판정(PROFITABLE/UNPROFITABLE, 기존 payload의 verdict 필드) 계산 직후, `--package-out` 지정되면:

```python
    if args.package_out:
        import json as _json
        pkg_in = _json.load(open(args.package))
        final = finalize_package_verdict(pkg_in, oos_profitable=(oos_verdict == "PROFITABLE"))
        Path(args.package_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.package_out).write_text(_json.dumps(final, ensure_ascii=False, indent=2) + "\n")
```

(`oos_verdict`는 이 파일이 이미 계산해 payload에 넣는 PROFITABLE/UNPROFITABLE 값 — 구현자는 정확한 지역 변수명을 파일에서 확인해 연결.)

- [ ] **Step 4: 하네스 배선** — `pipelines.py` `_package_oos_replay_stage` args_template에 `"--package-out", ":algorithm_package_final_path"` 추가, `expected_outputs`에 `"{algorithm_package_final_path}"` 추가. `resolve_pipeline` paths dict에 `'algorithm_package_final_path': str(run_output / 'algorithm_package.final.json'),` 추가.

- [ ] **Step 5: 테스트 실행** — `.venv/bin/pytest tests/test_package_verdict_loop.py tests/test_snapshot_queue* -q` → PASS. `algorithm_package` verdict 필드 계약 회귀 없나 `tests/test_algorithm_package*` 실행.

- [ ] **Step 6: Commit** — `git commit -m "feat(package): 5일 OOS 판정을 패키지 verdict로 되써넣어 PASS 도달 가능 (죽은 상태 해소)"`

---

### Task 4: Part 3 — 시간대·스프레드 진단 슬라이스 (진입 불변)

**Files:**
- Create: `analysis/strategy_search/diagnostic_slices.py`
- Modify: `analysis/strategy_search/conditioned_eval.py` (`main` 출력에 `diagnostic_slices` 절)
- Test: `tests/test_diagnostic_slices.py`

**Interfaces:**
- Produces: `slice_net(rows: pd.DataFrame) -> dict` — `minute`·`spread_bps`·`net` 컬럼 rows를 상호배타·전수 버킷으로 분해. 시간: `open30`(<570)/`core`(570≤m<900)/`last30`(≥900). 스프레드: `le_10`(≤10)/`mid_10_20`(10<x≤20)/`gt_20`(>20). 각 버킷 {n, net_mean, net_sum, pos_frac}.

**배경**: C `refinement_vocabulary`의 절대 상수만 흡수 — **진입 필터 아님, 순수 리포팅**. 진입 거래 수 불변.

- [ ] **Step 1: 테스트 작성 (실패 확인)** — `tests/test_diagnostic_slices.py`.

```python
"""시간대·스프레드 진단 슬라이스 — 상호배타·전수 분할 계약(진입 불변)."""
from __future__ import annotations

import pandas as pd

from analysis.strategy_search.diagnostic_slices import slice_net


def _rows():
    return pd.DataFrame([
        {"minute": 545, "spread_bps": 8.0, "net": 2.0},    # open30, le_10
        {"minute": 600, "spread_bps": 15.0, "net": -1.0},  # core, mid_10_20
        {"minute": 905, "spread_bps": 30.0, "net": 4.0},   # last30, gt_20
    ])


def test_time_buckets_partition_all_trades() -> None:
    s = slice_net(_rows())
    tot = sum(b["n"] for b in s["time"].values())
    assert tot == 3  # 전수 분할 — 거래 하나도 안 새고 안 겹침
    assert s["time"]["open30"]["n"] == 1
    assert s["time"]["core"]["n"] == 1
    assert s["time"]["last30"]["n"] == 1


def test_spread_buckets_partition_and_sum() -> None:
    s = slice_net(_rows())
    assert sum(b["n"] for b in s["spread"].values()) == 3
    assert s["spread"]["le_10"]["net_sum"] == 2.0
    assert s["spread"]["gt_20"]["net_sum"] == 4.0
```

Run → FAIL (module 없음).

- [ ] **Step 2: 모듈 구현** — `analysis/strategy_search/diagnostic_slices.py`.

```python
"""시간대·스프레드 진단 슬라이스 (진입 불변, 순수 리포팅).

refinement_vocabulary(C)의 절대-문턱 상수만 흡수 — 진입을 거르지 않고, 이미 기록된
거래별 minute·spread_bps로 구간별 순손익을 분해해 '어느 시간대/스프레드에서 좋았나'를 보여준다.
버킷은 상호배타·전수(모든 거래가 정확히 한 버킷) — 분위수·배치통계·미래참조 없음(전부 절대·인과).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

# 분 경계: 09:00=540, 09:30=570, 15:00=900, 15:30=930(마감).
_OPEN30 = 570
_LAST30 = 900


def _bucket(g: pd.DataFrame) -> dict:
    net = pd.to_numeric(g["net"], errors="coerce").fillna(0.0)
    return {
        "n": int(len(g)),
        "net_mean": float(net.mean()) if len(g) else 0.0,
        "net_sum": float(net.sum()),
        "pos_frac": float((net > 0).mean()) if len(g) else 0.0,
    }


def slice_net(rows: pd.DataFrame) -> dict:
    """time(open30/core/last30) × spread(le_10/mid_10_20/gt_20) 상호배타 분해."""
    if not len(rows):
        empty = {"n": 0, "net_mean": 0.0, "net_sum": 0.0, "pos_frac": 0.0}
        return {"time": {k: dict(empty) for k in ("open30", "core", "last30")},
                "spread": {k: dict(empty) for k in ("le_10", "mid_10_20", "gt_20")}}
    m = pd.to_numeric(rows["minute"], errors="coerce")
    sp = pd.to_numeric(rows["spread_bps"], errors="coerce")
    time = {
        "open30": _bucket(rows[m < _OPEN30]),
        "core": _bucket(rows[(m >= _OPEN30) & (m < _LAST30)]),
        "last30": _bucket(rows[m >= _LAST30]),
    }
    spread = {
        "le_10": _bucket(rows[sp <= 10.0]),
        "mid_10_20": _bucket(rows[(sp > 10.0) & (sp <= 20.0)]),
        "gt_20": _bucket(rows[sp > 20.0]),
    }
    return {"time": time, "spread": spread}
```

- [ ] **Step 3: 테스트 통과 확인** → PASS.

- [ ] **Step 4: conditioned_eval 출력 배선** — `main`에서 A(거래 DataFrame) 구성 뒤, 출력 dict(385-)에 추가:

```python
    from analysis.strategy_search.diagnostic_slices import slice_net
    ...
    out = {
        ...
        "diagnostic_slices": slice_net(A),   # 진입 불변 — 순수 리포팅
        ...
    }
```

(A는 이미 minute·spread_bps·net 컬럼 보유. 진입 거래 수 불변임을 코드로 보장 — slice_net은 rows를 읽기만.)

- [ ] **Step 5: 회귀 확인** — `.venv/bin/pytest tests/test_diagnostic_slices.py -q` PASS + conditioned_eval 출력 스키마 테스트 회귀 없나 확인. 진입 거래 수 불변(리포팅만) 육안 확인.

- [ ] **Step 6: Commit** — `git commit -m "feat(diagnostics): 시간대·스프레드 진단 슬라이스 흡수 (C→A, 진입 불변 리포팅)"`

---

### Task 5: Part 4 — B·C 삭제 + robustness_gate 파킹

**Files:**
- Delete (B): `analysis/strategy_search/discovery_round.py`, `candidate_space.py`, `policy_evaluator.py`, `policy_selection.py` + 대응 테스트(`tests/test_discovery_round.py` 등)
- Delete (C): `analysis/strategy_search/conditioning_search.py`, `walk_forward.py`, `walk_forward_exit.py`, `refinement_vocabulary.py` + 대응 테스트
- Delete: 시범 `.sh`(`analysis/strategy_search/exp_discovery_round_trial_20260722.sh`, `exp_queue_on_trial_20260722.sh` 등 세션 2026-07-22 스크립트)
- Move: `analysis/strategy_search/robustness_gate.py` → `analysis/strategy_search/roadmap/robustness_gate.py`
- Test: 삭제 후 전체 스위트

**Interfaces:** (없음 — 제거 작업. `roadmap/robustness_gate`는 import 가능해야 함.)

- [ ] **Step 1: import처 재확인 (삭제 안전 게이트)** — 각 삭제 대상이 B·C 내부·자기 테스트 외에서 참조되지 않음을 확인.

```bash
for m in discovery_round candidate_space policy_evaluator policy_selection conditioning_search walk_forward walk_forward_exit refinement_vocabulary; do
  echo "== $m =="
  grep -rln "\b$m\b" analysis/ experiment_harness/ tests/ 2>/dev/null | grep -v "/$m.py" | grep -v "test_$m"
done
```

Expected: 출력이 삭제 예정 파일들끼리의 상호참조뿐(예: discovery_round↔candidate_space)이어야 함. `walk_forward*`는 Task 2 완료로 활성 참조 없음. **활성 파이프라인/`canonical_pipeline_adapter`가 뜨면 중단하고 controller에 보고.**

- [ ] **Step 2: robustness_gate 이동** — `analysis/strategy_search/roadmap/` 존재 확인 후:

```bash
git mv analysis/strategy_search/robustness_gate.py analysis/strategy_search/roadmap/robustness_gate.py
```

`roadmap/robustness_gate.py` 상단에 파킹 사유 주석 추가:

```python
# 로드맵 부품 (구현됨, 활성 미배선) — 4중 견고성 게이트. 2026-07-23 사용자가 프레임워크에서
# "잠시 치워놓기" 결정으로 활성 경로에서 제외. 되살릴 때 conditioned_eval 5일 OOS 판정에
# 배선하는 것이 자연스러운 위치(deflated-t는 발굴 시행수 raw_search_counts 기준).
```

`roadmap/robustness_gate.py`를 참조하던 테스트가 있으면 import 경로 갱신 또는 삭제(Step 3에서 함께).

- [ ] **Step 3: B·C 삭제** — Step 1 확인 통과 후:

```bash
git rm analysis/strategy_search/discovery_round.py analysis/strategy_search/candidate_space.py \
       analysis/strategy_search/policy_evaluator.py analysis/strategy_search/policy_selection.py \
       analysis/strategy_search/conditioning_search.py analysis/strategy_search/walk_forward.py \
       analysis/strategy_search/walk_forward_exit.py analysis/strategy_search/refinement_vocabulary.py
git rm tests/test_discovery_round.py tests/test_candidate_space.py tests/test_policy_evaluator.py \
       tests/test_policy_selection.py tests/test_conditioning_search.py tests/test_walk_forward*.py \
       tests/test_refinement_vocabulary.py 2>/dev/null || true
git rm analysis/strategy_search/exp_discovery_round_trial_20260722.sh \
       analysis/strategy_search/exp_queue_on_trial_20260722.sh 2>/dev/null || true
```

(실제 존재하는 테스트 파일명은 `ls tests/ | grep -E "discovery_round|candidate_space|policy_|conditioning_search|walk_forward|refinement"`로 확인 후 제거. `test_hygiene_p06.py`가 삭제된 non-causal 생성기를 가드하던 것이면 해당 케이스만 정리.)

- [ ] **Step 4: 전체 스위트 green** — `.venv/bin/pytest -q`. 고아 import·잔존 참조로 실패하면 그 지점 정리. `roadmap/robustness_gate` import 가능 확인:

```bash
.venv/bin/python -c "from analysis.strategy_search.roadmap import robustness_gate; print('roadmap ok')"
```

- [ ] **Step 5: Commit** — `git commit -m "chore(cleanup): B·C 평행 루프 삭제 + robustness_gate roadmap 파킹 (활성 A로 수렴)"`

---

## Self-Review 메모 (계획 작성자)

- Part 0의 rec 키는 다운스트림(`_freeze_entry_stage`→adapter, evidence_pack) 호환 위해 **이름 보존**, 의미만 5일 OOS로.
- Task 순서: Part 1·3가 walk_forward/refinement_vocabulary 로직을 이식한 **뒤** Task 5가 원본 삭제 — 의존 순서 지킴.
- 인과 가드: Part 0(서로소·순서), Part 1(창 선행·봉인 제외·queue), Part 3(절대 문턱·진입 불변) 각 테스트로 고정.
- Part 2는 입력 비변형(deepcopy) — 원본 research.json 보존, final.json 신규.
- 삭제는 Step 1 import 재확인을 하드 게이트로 — 활성 참조 발견 시 중단.
