# 진입→청산 walk-forward Loop Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** microstructure 클러스터 한 개에 대해 진입 정책을 전수 발굴·동결하고, 그 위에서 청산 정책을 전수 발굴·동결해, 종목별 성과와 provenance를 담은 `AlgorithmPackage`(JSON 카드) 한 장을 산출하는 한-라운드 walk-forward 루프를 만든다.

**Architecture:** 공용 Evaluator(후보 집합을 walk-forward 한 패스로 종목별 채점) 위에서, `run_round`가 ① 진입 후보 열거→평가→deflation 선택→동결 → ② 청산 후보 열거→평가→선택→동결 → 패키지 조립 → 봉인 1회 검증을 체이닝한다. 발굴/평가/게이트 엔진은 기존 모듈을 재사용하고, 신규는 카드 스키마·Evaluator 계약·글루 3개다.

**Tech Stack:** Python 3.10, numpy/pandas/pyarrow, 기존 `analysis/strategy_search/` 모듈 재사용, pytest.

## Global Constraints

- **인과성**: 진입/청산 문턱은 과거 창에서 동결(`build_frozen`/`build_exit_reference`), 미래·순서 뒤섞기 금지. 진입=first-fire, 쿨다운(진입 후 청산까지 재진입 금지).
- **선택편향**: 전수 중 최선 선택은 `candidate_space_size`를 deflation N으로 넘겨 `robustness_gate`의 deflated-t로 판정. 진입·청산 **양쪽** 적용.
- **봉인**: `sealed_split.json`의 날짜는 발굴/선택에 사용 금지. 최종 패키지 1회만 `--allow-sealed` 경로로 측정.
- **정직성**: 성과는 **종목별** 기본(pooled/cluster_t는 참고). no-queue 전제, "PASS ≠ 거래 가능 수익" 병기.
- **손익 규약**: taker = 매수 ASK / 매도 BID, 수수료 `fee_bps_for_path`(주식 23/ETF 3). bid net = `net_bps_at_hold`.
- **재사용 원칙**: 새 .py는 기존 엔진을 import해 조립만. 라벨/문턱/게이트 로직 재구현 금지.

---

## File Structure

- Create `analysis/strategy_search/algorithm_package.py` — 카드 데이터클래스(EntryPolicy/ExitPolicy/Provenance/EvaluatorResult/AlgorithmPackage) + JSON 직렬화 + 내용 해시. 순수 데이터, 도메인 의존 없음.
- Create `analysis/strategy_search/candidate_space.py` — 진입/청산 후보 열거(구조만; 문턱은 정책 규칙). 기존 feature/quantile 관례 재사용.
- Create `analysis/strategy_search/policy_evaluator.py` — 공용 Evaluator. 후보 리스트 + 날짜 → 후보별·종목별 forward 성과. `walk_forward_exit.py`의 재생 로직을 후보-배치로 일반화.
- Create `analysis/strategy_search/policy_selection.py` — EvalResult에서 deflation 반영 최선 선택. `robustness_gate` 재사용.
- Create `analysis/strategy_search/discovery_round.py` — `run_round` 글루(①→②→패키지→봉인).
- Create `analysis/strategy_search/exp_discovery_round_trial_20260722.sh` — 3 클러스터 시범 + 종목별 리포트.
- Test: `tests/test_algorithm_package.py`, `tests/test_candidate_space.py`, `tests/test_policy_evaluator.py`, `tests/test_policy_selection.py`, `tests/test_discovery_round.py`.

---

### Task 1: AlgorithmPackage 스키마

**Files:**
- Create: `analysis/strategy_search/algorithm_package.py`
- Test: `tests/test_algorithm_package.py`

**Interfaces:**
- Consumes: 없음 (순수 데이터).
- Produces:
  - `EntryPolicy(structure: list, threshold_policy: str, refinement: list, entry_semantics: str)`
  - `ExitPolicy(rule: list, threshold_policy: str, fallback: dict)`
  - `Provenance(candidate_space_size: dict, selection: dict, discovery_dates: list, evaluator_version: str, ledger_ref: str, engine_commit: str)`
  - `EvaluatorResult(walk_forward: dict, sealed: dict | None, verdict: str)`
  - `AlgorithmPackage(id, created_at, scope, entry, exit, refit, provenance, evaluator_result)`
  - `AlgorithmPackage.content_hash() -> str` (정책 내용만 해시, created_at 제외)
  - `AlgorithmPackage.to_dict() -> dict` / `from_dict(d) -> AlgorithmPackage`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_algorithm_package.py
from analysis.strategy_search.algorithm_package import (
    EntryPolicy, ExitPolicy, Provenance, EvaluatorResult, AlgorithmPackage)


def _pkg():
    return AlgorithmPackage(
        id="pkg1", created_at="2026-07-22T00:00:00Z",
        scope={"cluster_id": "MK06", "symbols": ["046970", "069540"]},
        entry=EntryPolicy(structure=[["obi_10", ">", 0.80]],
                          threshold_policy="trailing_3day_frozen_quantile",
                          refinement=["regime_side"], entry_semantics="first_fire"),
        exit=ExitPolicy(rule=[["deep_depth_imbalance_6_10", "<", 0.05]],
                        threshold_policy="trailing_3day_frozen",
                        fallback={"target_bps": 120, "stop_bps": 80}),
        refit={"window_days": 3, "step_days": 1, "cooldown": True},
        provenance=Provenance(candidate_space_size={"entry": 200, "exit": 60},
                              selection={"metric": "taker", "deflated_t": 2.1, "chosen_rank": 1},
                              discovery_dates=["20260317"], evaluator_version="1",
                              ledger_ref="x", engine_commit="abc"),
        evaluator_result=EvaluatorResult(walk_forward={"per_symbol": {}}, sealed=None,
                                         verdict="UNVALIDATED"))


def test_roundtrip_preserves_fields():
    p = _pkg()
    p2 = AlgorithmPackage.from_dict(p.to_dict())
    assert p2.entry.structure == [["obi_10", ">", 0.80]]
    assert p2.exit.rule == [["deep_depth_imbalance_6_10", "<", 0.05]]
    assert p2.scope["symbols"] == ["046970", "069540"]


def test_hash_ignores_created_at_but_reflects_policy():
    a = _pkg()
    b = _pkg(); b.created_at = "2099-01-01T00:00:00Z"
    assert a.content_hash() == b.content_hash()  # created_at 무관
    c = _pkg(); c.entry.structure = [["obi_10", ">", 0.90]]
    assert a.content_hash() != c.content_hash()  # 정책 바뀌면 해시 변화
```

- [ ] **Step 2: Run test to verify it fails**

Run: `source .venv/bin/activate && python -m pytest tests/test_algorithm_package.py -q`
Expected: FAIL (ModuleNotFoundError: algorithm_package).

- [ ] **Step 3: Write minimal implementation**

```python
# analysis/strategy_search/algorithm_package.py
"""AlgorithmPackage — 진입+청산 정책 카드 (데이터, 코드 아님). 2026-07-22."""
from __future__ import annotations
import hashlib, json
from dataclasses import dataclass, field, asdict


@dataclass
class EntryPolicy:
    structure: list
    threshold_policy: str
    refinement: list = field(default_factory=list)
    entry_semantics: str = "first_fire"


@dataclass
class ExitPolicy:
    rule: list
    threshold_policy: str
    fallback: dict = field(default_factory=dict)


@dataclass
class Provenance:
    candidate_space_size: dict
    selection: dict
    discovery_dates: list
    evaluator_version: str
    ledger_ref: str = ""
    engine_commit: str = ""


@dataclass
class EvaluatorResult:
    walk_forward: dict
    sealed: dict | None = None
    verdict: str = "UNVALIDATED"


@dataclass
class AlgorithmPackage:
    id: str
    created_at: str
    scope: dict
    entry: EntryPolicy
    exit: ExitPolicy
    refit: dict
    provenance: Provenance
    evaluator_result: EvaluatorResult

    def to_dict(self) -> dict:
        return {
            "id": self.id, "created_at": self.created_at, "scope": self.scope,
            "entry": asdict(self.entry), "exit": asdict(self.exit), "refit": self.refit,
            "provenance": asdict(self.provenance),
            "evaluator_result": asdict(self.evaluator_result),
        }

    @classmethod
    def from_dict(cls, d: dict) -> "AlgorithmPackage":
        return cls(
            id=d["id"], created_at=d["created_at"], scope=d["scope"],
            entry=EntryPolicy(**d["entry"]), exit=ExitPolicy(**d["exit"]),
            refit=d["refit"], provenance=Provenance(**d["provenance"]),
            evaluator_result=EvaluatorResult(**d["evaluator_result"]))

    def content_hash(self) -> str:
        payload = {"scope": self.scope, "entry": asdict(self.entry),
                   "exit": asdict(self.exit), "refit": self.refit}
        blob = json.dumps(payload, sort_keys=True, ensure_ascii=False)
        return hashlib.sha1(blob.encode("utf-8")).hexdigest()[:16]
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_algorithm_package.py -q`
Expected: PASS (2 passed).

- [ ] **Step 5: Commit**

```bash
git add analysis/strategy_search/algorithm_package.py tests/test_algorithm_package.py
git commit -m "feat(strategy_search): AlgorithmPackage 카드 스키마 + 해시/직렬화"
```

---

### Task 2: 후보 공간 열거

**Files:**
- Create: `analysis/strategy_search/candidate_space.py`
- Test: `tests/test_candidate_space.py`

**Interfaces:**
- Consumes: `EntryPolicy`, `ExitPolicy` (Task 1); `config.STRIDE`.
- Produces:
  - `enumerate_entry_candidates(features: list[str], quantiles: list[float], max_arity: int = 2, refinement: list | None = None) -> list[EntryPolicy]` — single/pair predicate 조합. 각 predicate는 `[feature, ">", q]`. threshold_policy 고정 "trailing_frozen_quantile".
  - `enumerate_exit_candidates(features: list[str], quantiles: list[float]) -> list[ExitPolicy]` — single 청산 규칙 `[feature, "<", q]`(q<0.5) 또는 `">"`(q>0.5). fallback = 고정 baseline.
- 기본 feature 목록은 `oracle_tick_anchor_search.DEFAULT_FEATURES`(청산)와 `primitive_combo_memory_miner` 코어 feature(진입) 재사용.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_candidate_space.py
from analysis.strategy_search.candidate_space import (
    enumerate_entry_candidates, enumerate_exit_candidates)


def test_entry_singles_and_pairs_count():
    cands = enumerate_entry_candidates(["obi_10", "microprice_dev_bps"],
                                       [0.80, 0.90], max_arity=2)
    # singles: 2 feat × 2 q = 4 ; pairs: C(2,2)=1 feature-pair × (2×2 q) = 4
    assert len(cands) == 8
    assert all(c.threshold_policy for c in cands)
    assert any(len(c.structure) == 2 for c in cands)  # pair 존재


def test_exit_direction_by_quantile():
    cands = enumerate_exit_candidates(["deep_depth_imbalance_6_10"], [0.05, 0.95])
    ops = {tuple(c.rule[0]) for c in cands}
    assert ("deep_depth_imbalance_6_10", "<", 0.05) in ops
    assert ("deep_depth_imbalance_6_10", ">", 0.95) in ops
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_candidate_space.py -q`
Expected: FAIL (ModuleNotFoundError).

- [ ] **Step 3: Write minimal implementation**

```python
# analysis/strategy_search/candidate_space.py
"""진입/청산 후보 열거 (구조만; 문턱은 정책 규칙으로 forward 재보정). 2026-07-22."""
from __future__ import annotations
from itertools import combinations, product
from analysis.strategy_search.algorithm_package import EntryPolicy, ExitPolicy

_ENTRY_TP = "trailing_frozen_quantile"
_EXIT_TP = "trailing_frozen"
_EXIT_FALLBACK = {"target_bps": 120.0, "stop_bps": 80.0, "trail_start_bps": 60.0,
                  "trail_giveback_bps": 30.0, "max_hold_ticks": 3000, "max_hold_seconds": 1800.0}


def enumerate_entry_candidates(features, quantiles, max_arity=2, refinement=None):
    refinement = refinement or []
    out = []
    for q in quantiles:               # singles
        for f in features:
            out.append(EntryPolicy([[f, ">", float(q)]], _ENTRY_TP, list(refinement)))
    if max_arity >= 2:                 # pairs (서로 다른 feature)
        for fa, fb in combinations(features, 2):
            for qa, qb in product(quantiles, quantiles):
                out.append(EntryPolicy([[fa, ">", float(qa)], [fb, ">", float(qb)]],
                                       _ENTRY_TP, list(refinement)))
    return out


def enumerate_exit_candidates(features, quantiles):
    out = []
    for f in features:
        for q in quantiles:
            op = "<" if q < 0.5 else ">"
            out.append(ExitPolicy([[f, op, float(q)]], _EXIT_TP, dict(_EXIT_FALLBACK)))
    return out
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_candidate_space.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add analysis/strategy_search/candidate_space.py tests/test_candidate_space.py
git commit -m "feat(strategy_search): 진입/청산 후보 공간 열거"
```

---

### Task 3: 공용 Evaluator (walk-forward, 후보 배치)

**Files:**
- Create: `analysis/strategy_search/policy_evaluator.py`
- Test: `tests/test_policy_evaluator.py`
- Reference: `analysis/strategy_search/walk_forward_exit.py` (재생 로직 원형), `causal/thresholds.py:combo_mask`, `build_frozen_thresholds.build_frozen/build_exit_reference/needed_pairs`, `no_queue_discovery_loop._simulate_exit`, `oracle_exit_rule_miner._percentile_series/net_bps_at_hold`.

**Interfaces:**
- Consumes: `EntryPolicy`/`ExitPolicy` (Task 1).
- Produces:
  - `EvalResult` = `{"per_candidate": {cand_key: {"per_symbol": {sym: {"taker","bid","n","days","pos_days"}}, "cluster_t": float, "pooled_taker": float}}, "candidate_space_size": int}`
  - `evaluate_entry(entry_candidates, syms, dates, *, window=3, stride=None) -> EvalResult` — 각 진입 후보에 **고정 baseline 청산**(fallback) 적용, forward 종목별 성과.
  - `evaluate_exit(exit_candidates, entry_policy, syms, dates, *, window=3, stride=None) -> EvalResult` — 진입 고정, 각 청산 후보 적용.
  - `candidate_key(policy) -> str` (구조 문자열).
- 규약: 매 스텝 창에서 `build_frozen`(진입 문턱)/`build_exit_reference`(청산 문턱) 재적합, 다음 날 전 후보 일괄 적용, 쿨다운. 종목별 집계.

- [ ] **Step 1: Write the failing test** (작은 실데이터 1스텝)

```python
# tests/test_policy_evaluator.py
from analysis.strategy_search.candidate_space import enumerate_entry_candidates
from analysis.strategy_search.policy_evaluator import evaluate_entry


def test_evaluate_entry_returns_per_symbol():
    syms = ["017900", "046970"]
    dates = ["20260317", "20260318", "20260319", "20260320"]  # 창3 → test 1일
    cands = enumerate_entry_candidates(["obi_10"], [0.80], max_arity=1)
    res = evaluate_entry(cands, syms, dates, window=3, stride=20)
    assert res["candidate_space_size"] == len(cands)
    k = next(iter(res["per_candidate"]))
    ps = res["per_candidate"][k]["per_symbol"]
    assert set(ps).issubset(set(syms))
    for s, m in ps.items():
        assert {"taker", "bid", "n", "days", "pos_days"} <= set(m)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_policy_evaluator.py -q`
Expected: FAIL (ModuleNotFoundError).

- [ ] **Step 3: Write minimal implementation**

```python
# analysis/strategy_search/policy_evaluator.py
"""공용 Evaluator — 후보 집합을 walk-forward 한 패스로 종목별 채점. 2026-07-22.

walk_forward_exit.py의 재생 로직을 '후보 배치'로 일반화. 매 스텝 창에서 문턱 재적합,
다음 날 전 후보 일괄 적용(진입=first-fire+쿨다운). no-queue taker/bid.
"""
from __future__ import annotations
import glob
import numpy as np, pandas as pd
from analysis.strategy_search import config
from analysis.strategy_search.conditioned_eval import DATA
from analysis.strategy_search.build_frozen_thresholds import build_frozen, build_exit_reference
from analysis.strategy_search.causal.thresholds import combo_mask
from analysis.strategy_search.causal.fees import fee_bps_for_path
from analysis.strategy_search.oracle_exit_rule_miner import _percentile_series, net_bps_at_hold, _idx_at_or_before_time
from analysis.strategy_search.primitive_combo_memory_miner import extended_features
from prepost_queue_algorithm_suite import reconstruct_cached

EVALUATOR_VERSION = "1"


def candidate_key(policy) -> str:
    s = getattr(policy, "structure", None) or getattr(policy, "rule")
    return "__".join(f"{f}{op}{q:g}" for f, op, q in s)


def _preds(structure):
    return [(f, op, float(q)) for f, op, q in structure]


def _load(date, sym, cache):
    key = (date, sym)
    if key in cache:
        return cache[key]
    p = glob.glob(f"{DATA}/{date}/{sym}_*.parquet")
    if not p:
        cache[key] = None; return None
    try:
        arr = reconstruct_cached(p[0], config.MIN_TRADES, config.RECONSTRUCT_CACHE, False)
    except Exception:
        arr = None
    cache[key] = (arr, p[0]) if arr is not None else None
    return cache[key]


def _agg(rows_by_cand, syms):
    out = {}
    for k, rows in rows_by_cand.items():
        df = pd.DataFrame(rows, columns=["sym", "test_day", "bid", "taker"])
        per_sym = {}
        for s, g in df.groupby("sym"):
            byd = g.groupby("test_day")["taker"].mean()
            per_sym[s] = {"taker": float(g["taker"].mean()), "bid": float(g["bid"].mean()),
                          "n": int(len(g)), "days": int(g["test_day"].nunique()),
                          "pos_days": int((byd > 0).sum())}
        sd = df.groupby(["sym", "test_day"])["taker"].mean().values if len(df) else np.array([])
        ct = float(sd.mean() / (sd.std(ddof=1) / np.sqrt(len(sd)))) if len(sd) > 1 and sd.std(ddof=1) > 0 else float("nan")
        out[k] = {"per_symbol": per_sym, "cluster_t": ct,
                  "pooled_taker": float(df["taker"].mean()) if len(df) else float("nan")}
    return out


def _exit_indices(bid, ask, t, si, exit_pol, deep_grid, deep):
    """청산 tick 결정: exit_pol.rule 첫-발동, 미발동 시 fallback timeout."""
    MAXT, MAXS = int(exit_pol.fallback["max_hold_ticks"]), float(exit_pol.fallback["max_hold_seconds"])
    tick_end = min(len(bid) - 1, si + MAXT)
    end_i = _idx_at_or_before_time(t, si + 1, float(t[si]) + MAXS, tick_end)
    if end_i <= si:
        return None
    seg = np.arange(si + 1, end_i + 1)
    f, op, q = exit_pol.rule[0]
    pct = _percentile_series(deep[seg], deep_grid)
    fire = (pct < q) if op == "<" else (pct > q)
    hit = np.flatnonzero(fire & np.isfinite(pct))
    return si + 1 + int(hit[0]) if len(hit) else end_i


def evaluate_entry(entry_candidates, syms, dates, *, window=3, stride=None, exit_policy=None):
    """진입 후보 배치 평가. exit_policy=None → 각 후보에 baseline fallback 청산."""
    from analysis.strategy_search.candidate_space import _EXIT_FALLBACK
    from analysis.strategy_search.algorithm_package import ExitPolicy
    stride = stride or config.STRIDE
    default_exit = exit_policy or ExitPolicy([["deep_depth_imbalance_6_10", "<", 0.0]],
                                             "trailing_frozen", dict(_EXIT_FALLBACK))
    use_rule = exit_policy is not None
    cache = {}
    rows_by_cand = {candidate_key(c): [] for c in entry_candidates}
    # 진입 문턱에 필요한 pair 목록
    from analysis.strategy_search.build_frozen_thresholds import needed_pairs
    needed = needed_pairs([{"setup": _preds(c.structure)} for c in entry_candidates])
    exit_feat = default_exit.rule[0][0]
    for i in range(window, len(dates)):
        test_day = dates[i]; win = dates[i - window:i]
        eb = build_frozen(syms, win, needed, stride=stride, pooled=True)
        entry_frozen = {s: next(iter(eb.values()), {}) for s in syms}
        exit_ref = build_exit_reference(syms, win, [exit_feat], stride=stride) if use_rule else {}
        for sym in syms:
            ld = _load(test_day, sym, cache)
            if ld is None:
                continue
            arr, path = ld
            F = extended_features(arr)
            bid = arr["bid"].astype(float); ask = arr["ask"].astype(float); t = arr["t_sec"].astype(float)
            idx = config.session_sample_idx(t, bid, ask, stride)
            if not len(idx):
                continue
            base = (bid > 0) & (ask > bid); fee = fee_bps_for_path(path)
            deep = np.asarray(F.get(exit_feat), float) if F.get(exit_feat) is not None else None
            grid = (exit_ref.get(sym) or {}).get(exit_feat) if use_rule else None
            for c in entry_candidates:
                sm = combo_mask(F, base, idx, _preds(c.structure), frozen=entry_frozen[sym])
                if sm is None:
                    continue
                last = -1
                for si in idx:
                    si = int(si)
                    if si <= last or not sm[si]:
                        continue
                    if use_rule and deep is not None and grid is not None:
                        ei = _exit_indices(bid, ask, t, si, default_exit, np.asarray(grid, float), deep)
                    else:  # baseline fallback via _simulate_exit
                        from analysis.strategy_search.no_queue_discovery_loop import _simulate_exit
                        fb = default_exit.fallback
                        ei, _, _, _ = _simulate_exit(bid, t, si, fee,
                            max_hold_ticks=int(fb["max_hold_ticks"]), max_hold_seconds=float(fb["max_hold_seconds"]),
                            target_bps=fb["target_bps"], stop_bps=fb["stop_bps"],
                            trail_start_bps=fb["trail_start_bps"], trail_giveback_bps=fb["trail_giveback_bps"])
                    if ei is None or ei <= si:
                        continue
                    ea = float(ask[si])
                    taker = (bid[ei] - ea) / ea * 1e4 - fee
                    bidn = net_bps_at_hold(bid, si, ei - si, fee)
                    rows_by_cand[candidate_key(c)].append((sym, test_day, float(bidn), float(taker)))
                    last = ei
    return {"per_candidate": _agg(rows_by_cand, syms), "candidate_space_size": len(entry_candidates)}


def evaluate_exit(exit_candidates, entry_policy, syms, dates, *, window=3, stride=None):
    """진입 고정, 청산 후보 배치. entry_policy 하나를 각 exit 후보와 조합해 evaluate_entry 재사용."""
    results = {}
    for ex in exit_candidates:
        r = evaluate_entry([entry_policy], syms, dates, window=window, stride=stride, exit_policy=ex)
        k = candidate_key(entry_policy)
        results[candidate_key(ex)] = r["per_candidate"][k]
    return {"per_candidate": results, "candidate_space_size": len(exit_candidates)}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_policy_evaluator.py -q`
Expected: PASS (실데이터 1스텝 종목별 결과).

- [ ] **Step 5: Commit**

```bash
git add analysis/strategy_search/policy_evaluator.py tests/test_policy_evaluator.py
git commit -m "feat(strategy_search): 공용 Evaluator (walk-forward 후보 배치, 종목별)"
```

---

### Task 4: 선택 + deflation

**Files:**
- Create: `analysis/strategy_search/policy_selection.py`
- Test: `tests/test_policy_selection.py`
- Reference: `robustness_gate._deflated_threshold`.

**Interfaces:**
- Consumes: `EvalResult` (Task 3).
- Produces:
  - `select_best(eval_result, *, prior_trials=0) -> dict` = `{"chosen_key", "chosen_rank", "metric", "cluster_t", "deflated_threshold", "n_trials", "passes"}`.
  - 정렬 키 = per-candidate `cluster_t` 내림차순(동률 시 종목별 양수 종목 수). deflation: `n_trials = prior_trials + candidate_space_size`, `_deflated_threshold(n_trials)`. `passes = chosen.cluster_t >= threshold`.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_policy_selection.py
from analysis.strategy_search.policy_selection import select_best


def test_selects_highest_cluster_t_and_deflates():
    er = {"candidate_space_size": 100, "per_candidate": {
        "A": {"per_symbol": {"x": {"taker": 5}}, "cluster_t": 1.5, "pooled_taker": 5},
        "B": {"per_symbol": {"x": {"taker": 9}}, "cluster_t": 3.9, "pooled_taker": 9}}}
    r = select_best(er)
    assert r["chosen_key"] == "B"
    assert r["chosen_rank"] == 1
    # N=100 → 문턱 sqrt(2 ln100)=3.03; B의 t=3.9 통과
    assert r["deflated_threshold"] > 1.96
    assert r["passes"] is True
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_policy_selection.py -q`
Expected: FAIL (ModuleNotFoundError).

- [ ] **Step 3: Write minimal implementation**

```python
# analysis/strategy_search/policy_selection.py
"""EvalResult에서 deflation 반영 최선 선택. 2026-07-22."""
from __future__ import annotations
import math
from analysis.strategy_search.robustness_gate import _deflated_threshold


def _rank_key(entry):
    t = entry["cluster_t"]
    t = t if isinstance(t, (int, float)) and not math.isnan(t) else -1e9
    pos = sum(m.get("pos_days", 0) for m in entry["per_symbol"].values())
    return (t, pos)


def select_best(eval_result, *, prior_trials=0):
    per = eval_result["per_candidate"]
    if not per:
        return {"chosen_key": None, "passes": False, "n_trials": prior_trials}
    chosen_key, chosen = max(per.items(), key=lambda kv: _rank_key(kv[1]))
    ranked = sorted(per.items(), key=lambda kv: _rank_key(kv[1]), reverse=True)
    rank = [k for k, _ in ranked].index(chosen_key) + 1
    n_trials = int(prior_trials) + int(eval_result["candidate_space_size"])
    thr = _deflated_threshold(n_trials)
    ct = chosen["cluster_t"]
    passes = isinstance(ct, (int, float)) and not math.isnan(ct) and ct >= thr
    return {"chosen_key": chosen_key, "chosen_rank": rank, "metric": "cluster_t",
            "cluster_t": ct, "deflated_threshold": float(thr), "n_trials": n_trials,
            "passes": bool(passes)}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_policy_selection.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add analysis/strategy_search/policy_selection.py tests/test_policy_selection.py
git commit -m "feat(strategy_search): 정책 선택 + deflated-t"
```

---

### Task 5: ①→② 글루 (run_round)

**Files:**
- Create: `analysis/strategy_search/discovery_round.py`
- Test: `tests/test_discovery_round.py`
- Reference: Tasks 1-4, `oracle_tick_anchor_search.DEFAULT_FEATURES`.

**Interfaces:**
- Consumes: `enumerate_entry_candidates`/`enumerate_exit_candidates` (T2), `evaluate_entry`/`evaluate_exit`/`candidate_key` (T3), `select_best` (T4), `AlgorithmPackage`/`EntryPolicy`/`ExitPolicy`/`Provenance`/`EvaluatorResult` (T1).
- Produces:
  - `run_round(cluster_id, syms, train_dates, sealed_dates, *, entry_features, exit_features, quantiles=(0.8,0.9), exit_quantiles=(0.05,0.1,0.9,0.95), window=3, stride=None, created_at) -> AlgorithmPackage`
  - 순서: 진입 열거→`evaluate_entry`→`select_best`→동결 진입 → 청산 열거→`evaluate_exit`(동결 진입)→`select_best`→동결 청산 → 패키지 조립 → sealed_dates로 동결 패키지 1회 재평가(있으면).
  - `created_at`은 인자로 주입(스크립트가 `date -u`로 생성 — Date.now 금지 규약).

- [ ] **Step 1: Write the failing test** (tiny 실데이터, 통합)

```python
# tests/test_discovery_round.py
from analysis.strategy_search.discovery_round import run_round


def test_run_round_produces_package():
    syms = ["017900", "046970"]
    train = ["20260317", "20260318", "20260319", "20260320", "20260323"]
    pkg = run_round("MK06", syms, train, sealed_dates=[], entry_features=["obi_10"],
                    exit_features=["deep_depth_imbalance_6_10"], quantiles=(0.8,),
                    exit_quantiles=(0.05,), window=3, stride=20,
                    created_at="2026-07-22T00:00:00Z")
    assert pkg.scope["cluster_id"] == "MK06"
    assert pkg.entry.structure and pkg.exit.rule
    assert pkg.provenance.candidate_space_size["entry"] >= 1
    assert "per_symbol" in pkg.evaluator_result.walk_forward
    assert pkg.content_hash()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_discovery_round.py -q`
Expected: FAIL (ModuleNotFoundError).

- [ ] **Step 3: Write minimal implementation**

```python
# analysis/strategy_search/discovery_round.py
"""①→② 글루: 진입 발굴→동결→청산 발굴→동결→AlgorithmPackage. 2026-07-22."""
from __future__ import annotations
from analysis.strategy_search.candidate_space import enumerate_entry_candidates, enumerate_exit_candidates
from analysis.strategy_search.policy_evaluator import evaluate_entry, evaluate_exit, candidate_key, EVALUATOR_VERSION
from analysis.strategy_search.policy_selection import select_best
from analysis.strategy_search.algorithm_package import (
    AlgorithmPackage, EntryPolicy, ExitPolicy, Provenance, EvaluatorResult)


def _find(cands, key):
    for c in cands:
        if candidate_key(c) == key:
            return c
    return None


def run_round(cluster_id, syms, train_dates, sealed_dates, *, entry_features, exit_features,
              quantiles=(0.8, 0.9), exit_quantiles=(0.05, 0.1, 0.9, 0.95),
              window=3, stride=None, created_at):
    # ① 진입
    entry_cands = enumerate_entry_candidates(list(entry_features), list(quantiles), max_arity=2)
    er1 = evaluate_entry(entry_cands, syms, train_dates, window=window, stride=stride)
    sel1 = select_best(er1)
    entry_policy = _find(entry_cands, sel1["chosen_key"]) or entry_cands[0]
    # ② 청산 (진입 고정)
    exit_cands = enumerate_exit_candidates(list(exit_features), list(exit_quantiles))
    er2 = evaluate_exit(exit_cands, entry_policy, syms, train_dates, window=window, stride=stride)
    sel2 = select_best(er2, prior_trials=sel1["n_trials"])
    exit_policy = _find(exit_cands, sel2["chosen_key"]) or exit_cands[0]
    # 조립
    wf = er2["per_candidate"].get(sel2["chosen_key"], {})
    prov = Provenance(candidate_space_size={"entry": len(entry_cands), "exit": len(exit_cands)},
                      selection={"entry": sel1, "exit": sel2},
                      discovery_dates=list(train_dates), evaluator_version=EVALUATOR_VERSION,
                      ledger_ref="", engine_commit="")
    pkg = AlgorithmPackage(
        id=f"{cluster_id}-{created_at}", created_at=created_at,
        scope={"cluster_id": cluster_id, "symbols": list(syms)},
        entry=entry_policy, exit=exit_policy,
        refit={"window_days": window, "step_days": 1, "cooldown": True},
        provenance=prov,
        evaluator_result=EvaluatorResult(walk_forward=wf, sealed=None,
                                         verdict="PASS" if sel2["passes"] else "FAIL"))
    # 봉인 1회 (있으면)
    if sealed_dates:
        seal = evaluate_exit([exit_policy], entry_policy, syms, list(sealed_dates),
                             window=window, stride=stride)
        pkg.evaluator_result.sealed = seal["per_candidate"].get(candidate_key(exit_policy))
    return pkg
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_discovery_round.py -q`
Expected: PASS (tiny 통합 — 패키지 산출).

- [ ] **Step 5: Commit**

```bash
git add analysis/strategy_search/discovery_round.py tests/test_discovery_round.py
git commit -m "feat(strategy_search): run_round ①→② 글루 + 봉인 검증"
```

---

### Task 6: 3-클러스터 시범 운행 스크립트

**Files:**
- Create: `analysis/strategy_search/exp_discovery_round_trial_20260722.sh`
- Reference: `cache/microstructure_symbol_clusters/` (클러스터 멤버), `config.MINING_DATES`+`config.OOS_DATES`(train), `config.SEALED_DATES`.

**Interfaces:**
- Consumes: `run_round` (T5), 클러스터 멤버 로더.
- Produces: 클러스터별 `AlgorithmPackage` JSON → `iterations/discovery_round_trial_20260722/<cluster>.json` + 종목별 성과 stdout.

- [ ] **Step 1: 클러스터 3개 선택 확인**

Run:
```bash
source .venv/bin/activate
python - <<'PY'
import json, glob
# 클러스터 캐시에서 프로파일(변동성)로 고변동/중간/저변동 대표 3개 후보 출력
files=glob.glob("analysis/strategy_search/cache/microstructure_symbol_clusters*/*.json")
print("cluster cache files:", files[:5])
PY
```
Expected: 캐시 파일 목록 출력(멤버 스키마 확인용).

- [ ] **Step 2: 스크립트 작성**

```bash
# analysis/strategy_search/exp_discovery_round_trial_20260722.sh
#!/usr/bin/env bash
# 시범: microstructure 클러스터 3개 × run_round 1회 → AlgorithmPackage + 종목별 성과.
# created_at은 date -u로 주입(Date.now 금지 규약). train=비봉인, sealed=SEALED_DATES.
set -euo pipefail
cd "$(dirname "$0")/../.."
source .venv/bin/activate
OUT="iterations/discovery_round_trial_20260722"; mkdir -p "$OUT"
NOW=$(date -u +%Y-%m-%dT%H:%M:%SZ)
python - "$OUT" "$NOW" <<'PY'
import sys, json
from analysis.strategy_search import config
from analysis.strategy_search.discovery_round import run_round
out, now = sys.argv[1], sys.argv[2]
train = sorted(set(list(config.MINING_DATES)+list(config.OOS_DATES)))
sealed = list(config.SEALED_DATES)
# 시범 3 클러스터 — 실제 멤버 로더로 교체(구현 시 캐시에서). 예시: MK06 + 2개.
CLUSTERS = {"MK06": list(config.DEFAULT_UNIVERSE)}  # TODO 구현 시 3개로 (캐시 로드)
ENTRY_F = ["obi_10", "microprice_dev_bps", "ask_vacuum_100"]
EXIT_F  = ["deep_depth_imbalance_6_10", "obi_10"]
for cid, syms in CLUSTERS.items():
    pkg = run_round(cid, syms, train, sealed, entry_features=ENTRY_F, exit_features=EXIT_F,
                    window=3, stride=config.STRIDE, created_at=now)
    json.dump(pkg.to_dict(), open(f"{out}/{cid}.json","w",encoding="utf-8"), ensure_ascii=False, indent=2)
    print(f"\n=== {cid} : verdict={pkg.evaluator_result.verdict} hash={pkg.content_hash()} ===")
    print("진입:", pkg.entry.structure, "| 청산:", pkg.exit.rule)
    for s,m in sorted(pkg.evaluator_result.walk_forward.get("per_symbol",{}).items(),
                      key=lambda kv:-kv[1]["taker"]):
        print(f"  {s} taker {m['taker']:+.2f} bid {m['bid']:+.2f} 양수일 {m['pos_days']}/{m['days']}")
PY
```
(구현 시 `CLUSTERS`를 캐시에서 고변동/중간/저변동 대표 3개로 채운다 — Step 1 스키마 기준.)

- [ ] **Step 3: 실행**

Run: `bash analysis/strategy_search/exp_discovery_round_trial_20260722.sh 2>&1 | grep -vE "RuntimeWarning|io.open|self\."`
Expected: 클러스터별 verdict + 종목별 성과 표, `iterations/discovery_round_trial_20260722/<cluster>.json` 생성.

- [ ] **Step 4: Commit**

```bash
git add analysis/strategy_search/exp_discovery_round_trial_20260722.sh
git commit -m "feat(strategy_search): 3-클러스터 discovery_round 시범 스크립트"
```

---

## Self-Review

**1. Spec coverage:**
- §4 AlgorithmPackage → Task 1 ✅
- §3 진입/청산 후보 공간 → Task 2 (기존 miner feature 재사용) ✅
- §5 공용 Evaluator → Task 3 ✅
- §6 ①→② 글루 → Task 5 ✅
- §7 선택편향 deflation(진입+청산) → Task 4 + Task 5(prior_trials 누적) ✅
- §7 봉인 최종검증 → Task 5(sealed_dates) ✅
- §7 종목별 정직성 → Task 3(_agg per_symbol) + Task 6(리포트) ✅
- §8 3-클러스터 시범 → Task 6 ✅
- 스코프 밖(③ ActivationPolicy, feedback ↺, Agent) → 계획에 없음(의도적) ✅

**2. Placeholder scan:** Task 6 스크립트에 `CLUSTERS` TODO 1건 — 이는 "캐시 스키마 확인 후 채운다"는 Step 1에 의존하는 데이터 채움이라, Step 1이 스키마를 확정하면 해소. 코드 로직 placeholder 아님(예시 MK06으로 즉시 실행 가능). 나머지 placeholder 없음.

**3. Type consistency:** `candidate_key`(T3)가 T4/T5에서 chosen_key 매칭에 일관 사용. `EvalResult` 구조(per_candidate/candidate_space_size)가 T3 산출·T4/T5 소비 일치. `select_best` 반환 키(chosen_key/n_trials/passes)가 T5에서 일관 사용. `EntryPolicy.structure`/`ExitPolicy.rule` 필드명 T1 정의·T2/T3/T5 사용 일치.

**참고:** Task 3 Evaluator는 진입 후보 전수(pair 포함)를 forward 적용하므로, 시범에서 후보 수가 크면 느릴 수 있다 — Task 6은 feature 3개×quantile 2개(진입 singles+pairs ≈ 3+ C(3,2)×4 = 15개)로 시작해 규모를 통제한다. 필요 시 quantile/feature를 좁혀 재실행.
