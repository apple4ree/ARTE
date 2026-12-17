"""Agent knowledge -> Discovery search -> Refinement -> frozen Validation and Final replay.

This is the only research path.  It keeps these explicit boundaries:

* decision-time inputs are causal;
* fills use actual BID/ASK prices and the active market cost profile;
* Discovery, Validation, and Final dates do not overlap;
* Feedback reads Discovery ledgers; Validation selects the next refinement parent;
* all strategies are frozen before Final;
* side is LONG; children inherit the parent's Discovery-selected exit profile unless they design one from the exit catalog.

Feature Profile, Evidence, mechanism stories, Grounding, fidelity gates, novelty
checks, and the old matched-path q selection are not inputs to this workflow.
"""

from __future__ import annotations

import copy
import importlib.metadata
import json
import os
import math
import platform
from dataclasses import dataclass
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor, as_completed
from functools import partial
from typing import Any, Callable, Mapping, Sequence

import optuna
from ..agents import journal, ledger_tools
import pandas as pd
from optuna.storages import JournalStorage
from optuna.storages.journal import JournalFileBackend
from optuna.trial import TrialState

from .. import alpha_schema, catalog, contract, market
from ..evaluation import diagnose, path_alignment as PA, profit_target as PT
from ..evaluation.results import account_counts
from ..execution import canonical as K, exits, ledger
from ..agents import refinement as refinement_agent, runtime as agent_runtime
from .. import memory as agent_memory
from ..agents.runtime import (AGENT_TIMEOUT_SECONDS, MODEL, REASONING_EFFORT,
                              AgentCallError, CodexAgentRunner, Runner, invoke)
from ..config import (REFINEMENT_MIN_FILLS, REPO, TICK_ROOT, git_snapshot, now_utc, read_json,
                      sha256_file, sha256_json, write_json)
from ..contracts.artifacts import create_artifact, write_artifact as _write_artifact
from ..modules import backtest as backtest_module


def write_artifact(path, artifact):
    checked = _write_artifact(path, artifact)
    journal.artifact_saved(path, artifact)
    return checked


# 기존 호출 경로를 유지한다. 구현은 Agent 전략 모듈 한 곳에 둔다.
from ..agents.strategy import (
    PARAMETER_KINDS, UNRESOLVED, MIN_VARIANTS_PER_HYPOTHESIS,
    MAX_VARIANTS_PER_HYPOTHESIS, STATE_DIRECTIONS, _catalog_for_agent,
    generation_prompt, _walk, _placeholder_names,
    _feature_names, _threshold_targets, _scale_free,
    _derived_threshold_problems, _causal_problems, _claim_problems,
    _state_problems, _tagged_nodes, _claim_features,
    _variant_problems, _claim_node_problems, _path_prediction_problems,
    validate_strategy, expand_hypothesis, _priority_problems,
    _replace_literals, _warmup_ticks, _contract,
)

REFINEMENT_POPULATIONS = ("ALL_DECISIONS", "FILLED_ONLY")
MAX_REFINEMENT_ROUNDS = 10

# 연구·추가 평가·raw cache 경로의 실행 의미를 바꿀 수 있는 파일.
# 옛 Workflow와 논문 그림 생성 코드는 포함하지 않는다.
RUNTIME_SOURCE_FILES = (
    "framework/FeatureProfile/ExtractLabel/__init__.py",
    "framework/FeatureProfile/ExtractLabel/extract.py",
    "framework/FeatureProfile/ExtractLabel/quality.py",
    "framework/__init__.py",
    "framework/__main__.py",
    "framework/evaluation/results.py",
    "framework/market.py",
    "framework/market_discovery.py",
    "framework/alpha_schema.py",
    "framework/memory.py",
    "framework/experience.py",
    "framework/agents/retrieval.py",
    "framework/agents/journal.py",
    "framework/research_graph.py",
    "framework/agents/book_episodes.py",
    "framework/agents/ledger_tools.py",
    "framework/agents/models.py",
    "framework/agents/requirements.txt",
    "framework/agents/__init__.py",
    "framework/agents/loss_ledger.py",
    "framework/agents/price_path.py",
    "framework/agents/refinement.py",
    "framework/agents/strategy.py",
    "framework/agents/runtime.py",
    "framework/calibration.py",
    "framework/canonical.py",
    "framework/capability.py",
    "framework/catalog/__init__.py",
    "framework/catalog/audit.py",
    "framework/catalog/book.py",
    "framework/catalog/data.py",
    "framework/catalog/families/__init__.py",
    "framework/catalog/families/day_context.py",
    "framework/catalog/families/depth.py",
    "framework/catalog/families/dynamics.py",
    "framework/catalog/families/flow.py",
    "framework/catalog/families/market_wide.py",
    "framework/catalog/families/price_spread.py",
    "framework/catalog/features.py",
    "framework/catalog/operators.py",
    "framework/catalog/profile.py",
    "framework/catalog/vocabulary.py",
    "framework/config.py",
    "framework/contract.py",
    "framework/contracts/__init__.py",
    "framework/contracts/artifacts.py",
    "framework/data.py",
    "framework/diagnose.py",
    "framework/evidence.py",
    "framework/execution_profile.py",
    "framework/portfolio.py",
    "framework/portfolio_replay.py",
    "framework/exits.py",
    "framework/featureprofile.py",
    "framework/fill.py",
    "framework/ledger.py",
    "framework/market_wide.py",
    "framework/metrics.py",
    "framework/execution/__init__.py",
    "framework/execution/canonical.py",
    "framework/execution/ledger.py",
    "framework/execution/fill.py",
    "framework/execution/exits.py",
    "framework/execution/portfolio.py",
    "framework/execution/portfolio_replay.py",
    "framework/evaluation/__init__.py",
    "framework/evaluation/metrics.py",
    "framework/evaluation/diagnose.py",
    "framework/evaluation/outcome.py",
    "framework/evaluation/path_alignment.py",
    "framework/evaluation/profit_target.py",
    "framework/modules/__init__.py",
    "framework/modules/backtest.py",
    "framework/modules/common_stock_cache.py",
    "framework/modules/discovery_loss.py",
    "framework/outcome.py",
    "framework/path_alignment.py",
    "framework/profit.py",
    "framework/profit_target.py",
    "framework/sample_condition.py",
    "framework/universe.py",
    "framework/workflows/__init__.py",
    "framework/workflows/free_research.py",
    "framework/workflows/free_research_campaign.py",
    "framework/workflows/oos2.py",
)


def runtime_identity() -> dict[str, Any]:
    source_files = {
        relative: sha256_file(REPO / relative)
        for relative in RUNTIME_SOURCE_FILES
    }
    dependencies = {
        name: importlib.metadata.version(name)
        for name in ("numpy", "optuna", "pandas", "pyarrow", "langgraph", "langgraph-checkpoint-sqlite",
                     "qdrant-client", "onnxruntime", "tokenizers", "huggingface-hub")
    }
    return {
        "git": git_snapshot(),
        "python": platform.python_version(),
        "dependencies": dependencies,
        "source_files": source_files,
        "framework_code_sha256": sha256_json(source_files),
        "canonical_profile_id": K.CANONICAL["profile_id"],
        "canonical_profile_sha256": K.CANONICAL["profile_sha256"],
    }


# 스프레드 문턱은 기본으로 끈다 (2026-10-25). 켜 두면 모든 가설이 "넓은 스프레드에서 기다려 사기" 한 계열로
# 묶이고 Agent 몫 격자가 50칸 중 8칸으로 줄었다. 스프레드 조건이 필요하면 Agent 가 식에 직접 쓴다
# (`spread_to_round_trip_cost_ratio`·`spread_ticks` 는 카탈로그 feature). 예전처럼 켜려면 --spread-floor-* 를 준다.
SPREAD_FLOOR_DEFAULT_BPS: tuple[float, ...] = ()
SPREAD_FLOOR_DEFAULT_TICKS: tuple[float, ...] = ()

@dataclass(frozen=True)
class FreeResearchRequest:
    symbols: tuple[str, ...]
    discovery_dates: tuple[str, ...]
    validation_dates: tuple[str, ...]
    final_dates: tuple[str, ...]
    discovery_symbols: tuple[str, ...] | None = None
    validation_symbols: tuple[str, ...] | None = None
    final_symbols: tuple[str, ...] | None = None
    strategy_source: Path | None = None
    # 실행 프로필을 직접 준다. 한국장 기준(수수료 23bp·09:00 세션)이 아닌 시장을 돌릴 때만 쓴다.
    # 주지 않으면 지금까지처럼 exit_profile·max_open_orders·close_guard 로 정본 프로필을 만든다.
    execution_profile: Mapping[str, Any] | None = None
    order_latency_ms: float = 100.0
    strategy_count: int = 8
    variants_per_hypothesis: int | None = None
    symbols_by_date: dict[str, tuple[str, ...]] | None = None
    model: str = MODEL
    effort: str = REASONING_EFFORT
    agent_timeout_seconds: int = AGENT_TIMEOUT_SECONDS
    workers: int = 8
    trials_per_strategy: int = 50
    optuna_processes: int = 4
    # 한 번에 동시에 돌릴 unit(부모·정제 자식) 수. 기본 1 = 지금까지처럼 하나씩.
    # unit 하나는 자기 격자 칸을 `optuna_processes` 만큼 병렬로 돌리므로 코어는
    # `unit_concurrency × optuna_processes` 가 필요하고, **메모리는 unit 수만큼 곱해진다**
    # (준비 입력이 unit 마다 따로 /dev/shm 에 올라간다). 실측: 24종목 8일이 unit 당 166GB.
    # 시도 횟수 N 은 바뀌지 않는다 — 같은 칸을 더 빨리 도는 것뿐이라 통계에 영향이 없다.
    unit_concurrency: int = 1
    optuna_seed: int = 1729
    refinement_rounds: int = 1
    refinement_max_proposals: int = 3
    # 다음 라운드 부모를 고르는 판정 날짜. 비면 예전처럼 Validation 으로 판정한다.
    # 따로 주면 정제가 아무리 깊어도 Validation·Final 은 고르는 데 쓰이지 않는다 (2026-10-25)
    refinement_judgment_dates: tuple[str, ...] = ()
    # 다음 라운드로 올릴 자식 수. 처음 `refinement_beam_rounds` 번의 넘김만 이만큼 올리고 그 뒤는 1개
    refinement_beam: int = 1
    refinement_beam_rounds: int = 1
    # 정제 자식 하나의 파라미터 격자 상한. 자식은 새 임계를 선언해 탐색하므로 생성 단계보다 넓다.
    refinement_trials_per_strategy: int = 200
    refinement_populations: tuple[str, ...] = REFINEMENT_POPULATIONS
    # 스프레드 문턱 격자 (bps). 비어 있으면 안 건다. 걸면 모든 variant 와 정제 자식의 식을
    # all[원식, spread_to_round_trip_cost_ratio > UNRESOLVED:spread_floor] 로 감싸고
    # Optuna 가 unit 마다 문턱을 찾는다. 가설(Agent) · 비용 게이트(프레임워크) · 실행(프로파일) 을
    # 갈라 두기 위해 실행 규칙이 아니라 여기서 덧댄다 — 실측상 최적 문턱이 가설마다
    # 25~60bps 로 달랐다. 칸 수 문턱을 함께 거는 지금은 격자 곱을 줄이려고 기본을 60 하나로 둔다.
    spread_floor_bps: tuple[float, ...] = SPREAD_FLOOR_DEFAULT_BPS
    # 스프레드 문턱을 분위로 걸 때 쓴다(미국처럼 호가 칸이 작아 절대 bp 가 종목마다 다른 뜻이 되는 시장)
    spread_floor_quantiles: tuple[float, ...] = ()
    # 칸 수 문턱 격자. 비면 끈다. 켜면 같은 식에 spread_ticks >= UNRESOLVED:spread_floor_ticks 를 덧붙인다.
    spread_floor_ticks: tuple[float, ...] = SPREAD_FLOOR_DEFAULT_TICKS
    # 활동량 문턱(분당 체결 틱, literal 격자). 비면 끈다. 스프레드 문턱과 같은 설계 조건이다.
    activity_floor_per_minute: tuple[float, ...] = ()
    # 지난 run 의 동결 unit 과 OOS 결과. 생성·정제 Agent 에 넣고, 이 run 의 결과를 덧붙인다.
    # None 이면 출력 디렉터리 옆 agent_memory.json. 항상 켜져 있다.
    memory_path: str | None = None
    # True 면 이번 run 첫날보다 앞선 날짜의 항목만 Agent 에게 보인다 (실거래 시점 정보만).
    # rolling 실험과 등록 run 은 켠다. 기본은 겹침만 뺀다.
    memory_past_only: bool = False
    trajectory_lookup: str = 'voluntary'
    portfolio_mode: str | None = "fixed"
    # 청산 기본은 손절 없는 추적 1% · 30분이다 (2026-10-27). 근거는 canonical.trailing_pct_exit_profile 위 주석.
    exit_profile: str = "trailing1pct"
    # 동시 주문 상한. 1천만원 계좌에 100만원 주문이면 자리 10개다. 같은 틱 신호를 강도순으로 게시하고 자리가 차면
    # 더 약한 대기 주문을 뺀다. 확인 날짜 엔진 재생에서 순서가 무작위여도 교체만으로 선착순보다 덜 잃었다
    # (priority_rationing_20260914, 발굴 구간). None 이면 선착순.
    max_open_orders: int | None = 10
    # 장 마감 규칙(canonical.CLOSE_GUARD): 15:15 뒤 새 진입 금지, 15:17 부터 보유 정리. 끄려면 False.
    close_guard: bool = True
    # 청산 탐색. 발굴이 동결한 부모마다 청산 카탈로그 전 칸과 지금 청산을 발굴 날에 재생해 계좌 순이익 최대를
    # 고른다. 정제 자식은 그 청산을 물려받아 진입을 다시 찾고, 검증·Final 도 그 청산으로 돈다.
    exit_search: bool = True
    save_discovery_equity: bool = False
    market_discovery: bool = False
    observation_rounds: int = 0


Replay = Callable[[Mapping[str, Any], Sequence[str], Sequence[str], Path, int, Path], dict[str, Any]]


def _normalise_symbols(values: Sequence[str]) -> tuple[str, ...]:
    # KRX 종목코드는 6자리 숫자다. 0 채우기는 숫자 코드에만 한다 — US 티커(AMD)까지 채우면
    # 데이터 파일 이름과 어긋나 그 종목이 통째로 빠진다
    symbols = tuple(dict.fromkeys(
        str(value).zfill(6) if str(value).isdigit() else str(value) for value in values))
    if not symbols:
        raise ValueError("research에는 symbol이 하나 이상 필요하다")
    return symbols


def _stage_symbols(request: FreeResearchRequest) -> dict[str, tuple[str, ...]]:
    base = _normalise_symbols(request.symbols)
    return {
        "discovery": _normalise_symbols(request.discovery_symbols or base),
        "validation": _normalise_symbols(request.validation_symbols or base),
        "final": _normalise_symbols(request.final_symbols or base),
        "judgment": _normalise_symbols(request.validation_symbols or base),
    }


def _check_date_data(request: FreeResearchRequest, root: Path) -> None:
    """요청한 날짜의 틱 데이터가 실데이터인지 본다.

    `20260427` 디렉터리는 합성 파일 3개뿐이었는데 등록 때 디렉터리 이름만 보고 골라
    OOS 재생 49 unit 이 전부 실패했다. 디렉터리가 없는 날은 여기서 막지 않는다 — 그 경우는
    재생이 원래대로 실패하고 테스트가 그 경로를 쓴다.
    """
    import glob as _glob
    symbols = [str(s) for s in request.symbols]
    for name, dates in (("discovery", request.discovery_dates),
                        ("validation", request.validation_dates), ("final", request.final_dates),
                        ("judgment", request.refinement_judgment_dates)):
        for date in map(str, dates):
            symbols = list(request.symbols_by_date[date]) if request.symbols_by_date is not None else [str(s) for s in request.symbols]
            folder = Path(root) / date
            if not folder.is_dir():
                continue
            files = [Path(f).name for f in _glob.glob(str(folder / "*.parquet"))]
            fake = [f for f in files if "synthesized" in f]
            if fake:
                raise ValueError(f"{name} 날짜 {date} 는 합성 데이터다: {fake[:3]}")
            found = sum(1 for s in symbols if _glob.glob(str(folder / f"{s}_*.parquet")))
            if symbols and found < 0.9 * len(symbols):
                raise ValueError(f"{name} 날짜 {date} 에 종목 파일이 {found}/{len(symbols)} 뿐이다")


def _validate_dates(request: FreeResearchRequest) -> None:
    blocks = {
        "discovery": set(map(str, request.discovery_dates)),
        "validation": set(map(str, request.validation_dates)),
        "final": set(map(str, request.final_dates)),
    }
    for name, dates in blocks.items():
        if not dates:
            raise ValueError(f"{name} 날짜가 비었다")
        invalid = sorted(value for value in dates if len(value) != 8 or not value.isdigit())
        if invalid:
            raise ValueError(f"{name} 날짜는 YYYYMMDD여야 한다: {invalid}")
    names = tuple(blocks)
    for index, left in enumerate(names):
        for right in names[index + 1:]:
            shared = sorted(blocks[left] & blocks[right])
            if shared:
                raise ValueError(f"{left}와 {right} 날짜가 겹친다: {shared}")
    if max(blocks["discovery"]) >= min(blocks["validation"]):
        raise ValueError("Discovery 날짜는 Validation 날짜보다 앞서야 한다")
    if max(blocks["validation"]) >= min(blocks["final"]):
        raise ValueError("Validation 날짜는 Final 날짜보다 앞서야 한다")
    judgment = set(map(str, request.refinement_judgment_dates))
    from datetime import datetime
    for value in sorted(judgment):
        try:
            if len(value) != 8 or not value.isdigit():
                raise ValueError
            datetime.strptime(value, "%Y%m%d")
        except ValueError:
            raise ValueError(f"정제 판정 날짜는 유효한 YYYYMMDD여야 한다: {value}") from None
    for name, dates in blocks.items():
        if judgment & dates:
            raise ValueError(f"정제 판정 날짜가 {name} 날짜와 겹친다: {sorted(judgment & dates)}")
    if judgment and max(blocks["discovery"]) >= min(judgment):
        raise ValueError("Discovery 날짜는 정제 판정 날짜보다 앞서야 한다")
    if judgment and max(judgment) >= min(blocks["final"]):
        raise ValueError("정제 판정 날짜는 Final 날짜보다 앞서야 한다")


def _validate_refinement(request: FreeResearchRequest) -> None:
    rounds = int(request.refinement_rounds)
    if rounds < 0 or rounds > MAX_REFINEMENT_ROUNDS:
        raise ValueError(f"refinement_rounds는 0..{MAX_REFINEMENT_ROUNDS}이어야 한다")
    if int(request.refinement_max_proposals) < 1:
        raise ValueError("refinement_max_proposals는 1 이상이어야 한다")
    if int(request.refinement_beam) < 1 or int(request.refinement_beam_rounds) < 0:
        raise ValueError("refinement_beam 은 1 이상, refinement_beam_rounds 는 0 이상이어야 한다")
    populations = tuple(dict.fromkeys(map(str, request.refinement_populations)))
    if not populations:
        raise ValueError("refinement_populations가 비었다")
    unknown = sorted(set(populations) - set(REFINEMENT_POPULATIONS))
    if unknown:
        raise ValueError(f"지원하지 않는 refinement population: {unknown}")


def _unit_concurrency(request: "FreeResearchRequest", replay: Replay) -> int:
    """실제로 쓸 unit 동시 실행 수.

    가짜 replay(테스트·특수 실행기)는 프로세스 경계를 못 넘는 경우가 많다. 정본 `replay_variant`
    일 때만 병렬로 내린다 — 조용히 틀리는 것보다 느린 쪽이 낫다.
    """
    requested = max(1, int(getattr(request, "unit_concurrency", 1) or 1))
    if requested == 1 or replay is not replay_variant:
        return 1
    return requested


def _run_units(specs: Sequence[tuple[str, Callable[[], Any]]], *, concurrency: int,
               announce: Callable[[str, int, int], None] | None = None) -> dict[str, Any]:
    """unit 여러 개를 돌린다. `concurrency` 가 1 이면 지금까지처럼 순차로.

    **왜 프로세스인가.** `portfolio._PREPARED` 가 모듈 전역이라 같은 프로세스에서 unit 두 개를
    동시에 돌리면 서로의 준비 입력을 덮어쓴다. 그래서 병렬은 프로세스로만 한다.

    **왜 fork 인가.** 자식은 이미 적용된 시장 spec·카탈로그를 그대로 물려받아야 한다.
    spawn 이면 다시 import 하면서 환경변수를 읽는데, 그 경로는 `market` 이 보장하지만
    fork 가 더 싸고 확실하다.

    호출자가 지켜야 하는 것 — `concurrency × 칸 수` 가 코어 안에 들어가야 하고,
    `concurrency × unit 메모리` 가 여유 메모리 안에 들어가야 한다. 넘으면 OOM 이다.
    """
    results: dict[str, Any] = {}
    if concurrency <= 1 or len(specs) <= 1:
        for index, (name, call) in enumerate(specs):
            if announce is not None:
                announce(name, index, len(specs))
            results[name] = call()
        return results
    import multiprocessing as mp

    if "fork" not in mp.get_all_start_methods():
        raise RuntimeError("unit 병렬 실행에는 fork 를 지원하는 환경이 필요하다")
    context = mp.get_context("fork")
    with ProcessPoolExecutor(max_workers=int(concurrency), mp_context=context) as pool:
        futures = {}
        for index, (name, call) in enumerate(specs):
            if announce is not None:
                announce(name, index, len(specs))
            futures[pool.submit(call)] = name
        for future in as_completed(futures):
            results[futures[future]] = future.result()
    return {name: results[name] for name, _ in specs if name in results}


def _gate_multiplier(request: "FreeResearchRequest") -> int:
    """프레임워크가 가설 뒤에 덧대는 문턱 격자의 칸 수. Agent 격자에 이만큼이 곱해진다."""
    return (max(1, len(request.spread_floor_bps)) * max(1, len(request.spread_floor_ticks))
            * max(1, len(request.spread_floor_quantiles))
            * max(1, len(request.activity_floor_per_minute)))


def _grid_size(strategy: Mapping[str, Any]) -> int:
    sizes = [len(item["values"]) for item in strategy["parameters"]]
    return math.prod(sizes) if sizes else 1


def _suggest_parameters(trial: optuna.Trial,
                        strategy: Mapping[str, Any]) -> dict[str, int | float]:
    return {
        str(item["name"]): trial.suggest_categorical(str(item["name"]), list(item["values"]))
        for item in strategy["parameters"]
    }


def _request_profile(request: FreeResearchRequest) -> dict[str, Any]:
    if request.execution_profile is not None:
        return copy.deepcopy(dict(request.execution_profile))
    if request.portfolio_mode is None:
        return K.portfolio_profile(order_latency_ms=request.order_latency_ms)
    if request.portfolio_mode not in {"fixed", "compound"}:
        raise ValueError("portfolio_mode는 fixed 또는 compound여야 한다")
    if request.exit_profile not in {"trailing1pct", "trailing900", "trailing", "ask1"}:
        raise ValueError("exit_profile은 trailing1pct, trailing900, trailing, ask1 중 하나여야 한다")
    equity_fraction = 0.1 if request.portfolio_mode == "compound" else None
    guard = K.CLOSE_GUARD if request.close_guard else None
    if request.exit_profile == "ask1":
        return K.ask1_exit_profile(equity_fraction=equity_fraction, max_open_orders=request.max_open_orders, close_guard=guard, order_latency_ms=request.order_latency_ms)
    if request.exit_profile == "trailing1pct":
        return K.trailing_pct_exit_profile(equity_fraction=equity_fraction, max_open_orders=request.max_open_orders, close_guard=guard, order_latency_ms=request.order_latency_ms)
    if request.exit_profile == "trailing900":
        return K.trailing900_exit_profile(equity_fraction=equity_fraction, max_open_orders=request.max_open_orders, close_guard=guard, order_latency_ms=request.order_latency_ms)
    return K.portfolio_profile(equity_fraction=equity_fraction, max_open_orders=request.max_open_orders, close_guard=guard, order_latency_ms=request.order_latency_ms)


def _frozen_strategy(strategy: Mapping[str, Any],
                     values: Mapping[str, int | float],
                     execution_profile: Mapping[str, Any] | None = None,
                     symbols_by_date: Mapping[str, Sequence[str]] | None = None) -> dict[str, Any]:
    variant_id = sha256_json({"parameters": values})[:12]
    return {
        "variant_id": variant_id,
        "strategy": strategy,
        "parameters": dict(values),
        "contract": _contract(strategy, values),
        "execution_profile": copy.deepcopy(execution_profile or K.CANONICAL),
        **({"symbols_by_date": {d: list(s) for d, s in symbols_by_date.items()}}
           if symbols_by_date is not None else {}),
    }


def _objective(summary: Mapping[str, Any]) -> float | None:
    if summary.get("state") != "BACKTEST_COMPLETE":
        return None
    metrics = summary.get("metrics") or {}
    if "portfolio" in metrics:
        return K.objective_value(metrics)
    return None


def _selection(summary: Mapping[str, Any]) -> float | None:
    """고르는 자리의 점수 (`canonical.selection_value`). 기록에는 `_objective` 의 net 을 그대로 남긴다."""
    if summary.get("state") != "BACKTEST_COMPLETE":
        return None
    return K.selection_value(summary.get("metrics") or {})


def _trial_tiebreak(variant_id: str, summary: Mapping[str, Any]) -> tuple[int, str]:
    return (-int((summary.get("metrics") or {}).get("scorable") or 0), variant_id)


def _prune_batch_ledgers(summaries: Sequence[Mapping[str, Any]]) -> None:
    """배치마다 선택 점수 1등의 장부만 남긴다. 예전 통합 장부는 그 계약의 행만 추린다.

    청산 탐색 372칸은 배치마다 원장이 21GB 라 부모 하나에 150GB 가 쌓였다 (2026-10-25, 디스크가 찰 뻔해
    run 을 멈췄다). 나중에 읽는 원장은 고른 칸 것뿐이고(정제 손실 장부·부모 겹침·경로 대조), 고른 칸은
    언제나 자기 배치의 1등이라 이렇게 줄여도 남는다.
    """
    import pyarrow.parquet as pq
    groups = {}
    for summary in summaries:
        ledger, cid = summary.get("ledger"), summary.get("ledger_contract_id")
        if ledger and cid:
            path = Path(str(ledger))
            path = path if path.is_absolute() else REPO / path
            separate = (path.parent.parent.name == "portfolio" and path.name == "ledger.parquet"
                        and path.parent.name == sha256_json(str(cid))[:16])
            folder = path.parent.parent.parent if separate else path.parent
            groups.setdefault((folder, None if separate else path), []).append(summary)
    for (folder, path), group in groups.items():
        if path is not None and not path.is_file():
            continue
        scored = [(value, str(item["ledger_contract_id"])) for item in group
                  if (value := _selection(item)) is not None]
        # 호출자는 최종 선택과 같은 동점 순서로 칸을 넘긴다.
        keep = max(scored, key=lambda item: item[0])[1] if scored else None
        # 칸마다 남는 계좌 재생 파일(체결·주문·자산곡선)도 1등 칸 것만 둔다. 요약(summary.json)은 남긴다.
        # 긴 보유 청산에서는 주문 이벤트가 많아 부모 3개에 112GB 가 쌓였다 (2026-10-27)
        for item in group:
            cid = str(item["ledger_contract_id"])
            if cid != keep:
                for stale in (folder / "portfolio" / sha256_json(cid)[:16]).glob("*.parquet"):
                    stale.unlink()
        if path is None:
            continue
        if keep is None:
            path.unlink()
            continue
        table = pq.read_table(path, filters=[("contract_id", "==", keep)])
        tmp = path.with_name(path.stem + ".keep.parquet")
        pq.write_table(table, tmp)
        tmp.replace(path)


def _read_summary(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    value = read_json(path)
    return value if isinstance(value, dict) else None


def _tell(study: optuna.Study, trial_number: int, value: float | None = None,
          state: TrialState | None = None) -> None:
    try:
        study.tell(trial_number, value, state=state)
    except RuntimeError as error:
        # GridSampler calls Study.stop() after its last grid point. Optuna's
        # ask/tell API has already stored that trial before stop() rejects this context.
        stored = study.trials[trial_number]
        if "Study.stop" not in str(error) or not stored.state.is_finished():
            raise


def _recover_running_trials(study: optuna.Study) -> None:
    """Finish interrupted trials from their summary, or mark them failed."""
    for trial in study.get_trials(deepcopy=False, states=(TrialState.RUNNING,)):
        summary_path = trial.user_attrs.get("summary_path")
        summary = _read_summary(Path(summary_path)) if summary_path else None
        value = _selection(summary or {})
        if value is None:
            _tell(study, trial.number, state=TrialState.FAIL)
        else:
            _tell(study, trial.number, value)


def _study_snapshot(study: optuna.Study, *, sampler_name: str, seed: int,
                    requested_trials: int, trial_budget: int, grid_size: int,
                    processes: int) -> dict[str, Any]:
    trials = [{
        "number": trial.number,
        "state": trial.state.name,
        "value": trial.value,
        "parameters": trial.params,
        "variant_id": trial.user_attrs.get("variant_id"),
        "summary_path": trial.user_attrs.get("summary_path"),
    } for trial in study.get_trials(deepcopy=False)]
    complete = [trial for trial in trials if trial["state"] == "COMPLETE"]
    best = max(complete, key=lambda item: float(item["value"])) if complete else None
    return {
        "schema": "optuna_discovery_study.v1",
        "study_name": study.study_name,
        "sampler": sampler_name,
        "seed": int(seed),
        "requested_trials": int(requested_trials),
        "trial_budget": int(trial_budget),
        "total_grid_size": int(grid_size),
        "processes": int(processes),
        "trials": trials,
        "best_trial_number": best["number"] if best else None,
        "best_variant_id": best["variant_id"] if best else None,
    }


def _optimize_strategy(strategy: Mapping[str, Any], request: FreeResearchRequest,
                       symbols: Sequence[str], output: Path, replay: Replay,
                       root: Path, runtime: Mapping[str, Any], *,
                       unit_root: Path | None = None,
                       save_equity: bool = True,
                       execution_profile: Mapping[str, Any] | None = None) -> tuple[dict[str, Any], dict[str, Any] | None]:
    # 정제 자식은 부모의 (청산 탐색으로 고른) 프로필로 찾는다. 없으면 요청의 프로필.
    profile = copy.deepcopy(dict(execution_profile)) if execution_profile is not None else _request_profile(request)
    strategy_id = str(strategy["strategy_id"])
    strategy_dir = (Path(unit_root) if unit_root is not None else
                    Path(output) / "02_discovery" / "units" / strategy_id)
    strategy_dir.mkdir(parents=True, exist_ok=True)
    grid_size = _grid_size(strategy)
    requested_trials = int(request.trials_per_strategy)
    # 격자를 전수로 돈다. TPE는 초반 10회가 무작위라 작은 격자에서 같은 점을 되뽑아
    # 예산만 태웠다 (729칸 격자에 50시도로 서로 다른 점 17~19개, 한 점이 22회까지 반복).
    # 격자가 requested_trials를 넘는 전략은 생성 단계에서 이미 걸러진다.
    trial_budget = grid_size
    search_space = {
        str(item["name"]): list(item["values"])
        for item in strategy["parameters"]
    }
    if search_space:
        sampler: optuna.samplers.BaseSampler = optuna.samplers.GridSampler(
            search_space, seed=int(request.optuna_seed))
        sampler_name = "GridSampler"
    else:
        sampler = optuna.samplers.TPESampler(seed=int(request.optuna_seed))
        sampler_name = "TPESampler"
    journal_path = strategy_dir / "optuna_journal.log"
    storage = JournalStorage(JournalFileBackend(str(journal_path)))
    study_name = f"{strategy_id}-{sha256_json(strategy)[:12]}"
    study = optuna.create_study(
        study_name=study_name,
        storage=storage,
        sampler=sampler,
        direction="maximize",
        load_if_exists=True,
    )
    immutable = {
        "save_equity": save_equity,
        "strategy_sha256": sha256_json(strategy),
        "search_space_sha256": sha256_json(search_space),
        "discovery_scope_sha256": sha256_json({
            "symbols": list(map(str, symbols)),
            "dates": list(map(str, request.discovery_dates)),
            "tick_root": str(Path(root).resolve()),
            "canonical_profile_sha256": profile["profile_sha256"],
            "framework_code_sha256": str(runtime["framework_code_sha256"]),
        }),
        "seed": int(request.optuna_seed),
        "sampler": sampler_name,
    }
    for key, expected in immutable.items():
        actual = study.user_attrs.get(key)
        if actual is not None and actual != expected:
            raise ValueError(f"기존 Optuna study의 {key}가 현재 요청과 다르다")
        study.set_user_attr(key, expected)
    _recover_running_trials(study)

    use_batch = replay is replay_variant and int(request.optuna_processes) > 1
    single_replay = partial(replay_variant, save_equity=save_equity) if replay is replay_variant else replay
    processes = min(int(request.optuna_processes), trial_budget) if use_batch else 1
    inner_workers = int(request.workers) if use_batch else max(1, int(request.workers))
    summary_by_variant: dict[str, dict[str, Any]] = {}
    frozen_by_variant: dict[str, dict[str, Any]] = {}
    for trial in study.get_trials(deepcopy=False, states=(TrialState.COMPLETE,)):
        variant_id = trial.user_attrs.get("variant_id")
        summary_path = trial.user_attrs.get("summary_path")
        summary = _read_summary(Path(summary_path)) if summary_path else None
        if variant_id and summary is not None:
            summary_by_variant[str(variant_id)] = summary
            frozen_by_variant[str(variant_id)] = _frozen_strategy(strategy, trial.params, profile, request.symbols_by_date)

    while len(study.trials) < trial_budget:
        batch_size = min(processes, trial_budget - len(study.trials))
        batch: list[tuple[optuna.Trial, str, dict[str, Any], Path]] = []
        pending: dict[str, tuple[dict[str, Any], Path]] = {}
        for _ in range(batch_size):
            trial = study.ask()
            values = _suggest_parameters(trial, strategy)
            frozen = _frozen_strategy(strategy, values, profile, request.symbols_by_date)
            variant_id = str(frozen["variant_id"])
            variant_dir = strategy_dir / "variants" / variant_id
            summary_path = variant_dir / "summary.json"
            trial.set_user_attr("variant_id", variant_id)
            trial.set_user_attr("summary_path", str(summary_path))
            frozen_by_variant[variant_id] = frozen
            batch.append((trial, variant_id, frozen, summary_path))
            if variant_id in summary_by_variant or variant_id in pending:
                continue
            pending[variant_id] = (frozen, summary_path)

        if use_batch and pending:
            batch_root = strategy_dir / "batches" / (
                f"{min(item[0].number for item in batch):04d}_"
                f"{max(item[0].number for item in batch):04d}")
            try:
                summaries = replay_variant_batch(
                    {variant_id: frozen for variant_id, (frozen, _path) in pending.items()},
                    symbols, request.discovery_dates, batch_root, inner_workers, Path(root),
                    save_equity=save_equity, save_combined_ledger=False)
            except Exception as error:
                summaries = {
                    variant_id: {"state": "BACKTEST_ERROR", "errors": [repr(error)]}
                    for variant_id in pending
                }
            for variant_id, (_frozen, summary_path) in pending.items():
                summary = summaries[variant_id]
                write_json(summary_path, summary)
                summary_by_variant[variant_id] = summary
            ordered = sorted(pending, key=lambda key: _trial_tiebreak(key, summaries[key]))
            _prune_batch_ledgers([summaries[key] for key in ordered])
        else:
            for variant_id, (frozen, summary_path) in pending.items():
                try:
                    summary = single_replay(
                        frozen, symbols, request.discovery_dates,
                        summary_path.parent, inner_workers, Path(root))
                except Exception as error:
                    summary = {"state": "BACKTEST_ERROR", "errors": [repr(error)]}
                write_json(summary_path, summary)
                summary_by_variant[variant_id] = summary

        for trial, variant_id, _frozen, _summary_path in sorted(
                batch, key=lambda item: item[0].number):
            value = _selection(summary_by_variant[variant_id])
            if value is None:
                _tell(study, trial.number, state=TrialState.FAIL)
            else:
                _tell(study, trial.number, value)
        write_json(
            strategy_dir / "optuna_study.json",
            _study_snapshot(
                study, sampler_name=sampler_name, seed=request.optuna_seed,
                requested_trials=requested_trials, trial_budget=trial_budget,
                grid_size=grid_size, processes=processes))
    write_json(
        strategy_dir / "optuna_study.json",
        _study_snapshot(
            study, sampler_name=sampler_name, seed=request.optuna_seed,
            requested_trials=requested_trials, trial_budget=trial_budget,
            grid_size=grid_size, processes=processes))

    candidates = []
    seen_variants: set[str] = set()
    for trial in study.get_trials(deepcopy=False):
        variant_id = str(trial.user_attrs.get("variant_id") or "")
        if not variant_id or variant_id in seen_variants:
            continue
        summary = summary_by_variant.get(variant_id)
        if summary is None:
            summary_path = trial.user_attrs.get("summary_path")
            summary = _read_summary(Path(summary_path)) if summary_path else None
        if summary is None:
            continue
        seen_variants.add(variant_id)
        candidates.append({
            "trial_number": trial.number,
            "variant_id": variant_id,
            "parameters": dict(trial.params),
            "summary": summary,
            "frozen": frozen_by_variant.get(variant_id) or _frozen_strategy(strategy, trial.params, profile, request.symbols_by_date),
        })
    completed = [item for item in candidates if _selection(item["summary"]) is not None]
    ranked = sorted(completed, key=lambda item: (
        -float(_selection(item["summary"]) or 0.0),
        *_trial_tiebreak(str(item["variant_id"]), item["summary"]),
    ))
    selected = ranked[0] if ranked else None
    unit = {
        "state": "DISCOVERY_COMPLETE" if selected else "NO_VARIANT",
        "optimizer": "OPTUNA",
        "sampler": sampler_name,
        "seed": int(request.optuna_seed),
        "requested_trials": requested_trials,
        "trial_budget": trial_budget,
        "completed_trials": sum(
            trial.state == TrialState.COMPLETE for trial in study.get_trials(deepcopy=False)),
        "total_grid_size": grid_size,
        "processes": processes,
        "journal": str(journal_path),
        "study_snapshot": str(strategy_dir / "optuna_study.json"),
        "candidates": [{key: value for key, value in item.items() if key != "frozen"}
                       for item in candidates],
        "selected_trial_number": selected["trial_number"] if selected else None,
        "selected_variant_id": selected["variant_id"] if selected else None,
        "selection_metric": ("net_pnl_krw" if "portfolio" in profile else "net_bps_total"),
    }
    frozen = ({**selected["frozen"], "discovery_summary": selected["summary"]}
              if selected else None)
    return unit, frozen


EXIT_SEARCH_BASE = "BASE"   # 청산 탐색 전 청산. 카탈로그 칸과 같은 값이면 이것을 남긴다
# 한 번 원본을 읽어 같이 재생하는 청산 칸 수. 225칸을 발굴처럼 4칸씩 돌면 원본을 57번 다시 읽는다.
# 청산 탐색 한 배치의 칸 수. 계약 하나가 자기 호가 타임라인을 들고 있어서 이 값이 곧 메모리다
# (실측: 미국 10종목 5일에서 계약당 약 11GB). 56 이면 616GB 라 물리 메모리를 넘는다.
# unit 을 겹쳐 돌리면 거기에 unit 수만큼 곱해지므로 부르는 쪽이 낮출 수 있어야 한다.
def _exit_search_batch() -> int:
    try:
        value = int(os.environ.get("FRAMEWORK_EXIT_SEARCH_BATCH", "56"))
    except ValueError:
        value = 56
    return max(1, value)


def _search_exit(frozen: Mapping[str, Any], request: FreeResearchRequest, symbols: Sequence[str],
                 output: Path, replay: Replay, root: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """동결된 부모 하나에 청산 카탈로그 전 칸과 지금 청산을 발굴 날에 재생해 계좌 순이익 최대를 고른다.

    진입식과 파라미터는 그대로다. 정제 자식은 고른 청산을 물려받아 그 위에서 진입을 다시 찾고,
    검증·Final 도 그 청산으로 돈다. 동률이면 지금 청산을 남긴다. 끝난 칸은 다시 돌리지 않는다.
    """
    strategy_id = str(frozen["strategy"]["strategy_id"])
    unit_root = Path(output) / "02_discovery" / "exit_search" / strategy_id
    base = frozen["execution_profile"]
    cells = {EXIT_SEARCH_BASE: base,
             **{exits.exit_choice_id(choice): exits.apply_exit_choice(base, choice) for choice in exits.exit_grid()}}
    summaries: dict[str, dict[str, Any]] = {}
    pending: dict[str, dict[str, Any]] = {}
    for cell_id, profile in cells.items():
        summary = _read_summary(unit_root / "cells" / cell_id / "summary.json")
        if summary is not None:
            summaries[cell_id] = summary
        else:
            pending[cell_id] = {**frozen, "execution_profile": profile}
    keys = list(pending)
    batch_size = _exit_search_batch()
    for start in range(0, len(keys), batch_size):
        part = keys[start:start + batch_size]
        if replay is replay_variant:
            try:
                got = replay_variant_batch({key: pending[key] for key in part}, symbols, request.discovery_dates,
                                           unit_root / "batches" / f"{start // batch_size:03d}",
                                           int(request.workers), Path(root), save_equity=request.save_discovery_equity,
                                           save_combined_ledger=False)
            except Exception as error:
                got = {key: {"state": "BACKTEST_ERROR", "errors": [repr(error)]} for key in part}
        else:
            got = {}
            for key in part:
                try:
                    got[key] = replay(pending[key], symbols, request.discovery_dates,
                                      unit_root / "cells" / key, int(request.workers), Path(root))
                except Exception as error:
                    got[key] = {"state": "BACKTEST_ERROR", "errors": [repr(error)]}
        for key in part:
            write_json(unit_root / "cells" / key / "summary.json", got[key])
            summaries[key] = got[key]
        _prune_batch_ledgers([got[key] for key in part])
    order = list(cells)
    scored = [(value, cell_id) for cell_id in order if (value := _selection(summaries[cell_id])) is not None]
    chosen = min(scored, key=lambda item: (-item[0], item[1] != EXIT_SEARCH_BASE, order.index(item[1])),
                 default=(None, EXIT_SEARCH_BASE))[1]
    unit = {
        "state": "EXIT_SEARCH_COMPLETE" if scored else "NO_EXIT_SCORED",
        "catalog_schema": exits.EXIT_CATALOG_SCHEMA,
        "cells": len(cells),
        "dates": list(map(str, request.discovery_dates)),
        "selection_metric": "net_pnl_krw_without_top3",
        "selected_exit": chosen,
        "selected_profile_id": cells[chosen]["profile_id"],
        "base_net_pnl_krw": _objective(summaries[EXIT_SEARCH_BASE]),
        "selected_net_pnl_krw": _objective(summaries[chosen]),
        "scores": {cell_id: {"net_pnl_krw": _objective(summaries[cell_id]),
                             "selection_score": _selection(summaries[cell_id]),
                             "fills": (summaries[cell_id].get("metrics") or {}).get("fills")} for cell_id in order},
    }
    write_json(unit_root / "exit_search.json", unit)
    searched = {**frozen, "execution_profile": copy.deepcopy(cells[chosen]), "discovery_summary": summaries[chosen],
                "exit_search": {key: unit[key] for key in ("selected_exit", "cells", "base_net_pnl_krw",
                                                           "selected_net_pnl_krw")}}
    return unit, searched


def _replay_members(frozen, symbols, dates):
    by_date = frozen.get("symbols_by_date")
    if by_date is None:
        return list(symbols)
    allowed = set(symbols)
    return {str(date): [s for s in by_date[str(date)] if s in allowed] for date in dates}


def _parameter_table(strategy: Mapping[str, Any], values: Mapping[str, float],
                     symbols: Sequence[str], dates: Sequence[str]) -> dict[str, dict[str, float]]:
    rolling = {
        str(item["name"]): float(values[str(item["name"])])
        for item in strategy["parameters"] if item["kind"] == "rolling_quantile"
    }
    return {f"{symbol}:{date}": dict(rolling) for symbol in symbols for date in dates} if rolling else {}


def replay_variant(frozen: Mapping[str, Any], symbols: Sequence[str], dates: Sequence[str],
                   output: Path, workers: int, root: Path, *, save_equity: bool = True) -> dict[str, Any]:
    """Replay one complete strategy with actual quotes and 23 bps accounting."""
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    strategy = frozen["strategy"]
    values = frozen["parameters"]
    template = frozen.get("contract") or _contract(strategy, values)
    profile = copy.deepcopy(frozen.get("execution_profile") or K.CANONICAL)
    contract_id = str(strategy["strategy_id"])
    ledger_path = output / "ledger.parquet"
    frames = []
    manifest = K.run_backtest(
        {contract_id: template}, {contract_id: _replay_members(frozen, symbols, dates)}, list(dates), ledger_path,
        canonical=profile, save_equity=save_equity,
        parameter_table=_parameter_table(strategy, values, symbols, dates),
        workers=int(workers), root=Path(root), strict_contract=True, frame_sink=frames.append)
    if manifest.get("errors"):
        result = {"state": "BACKTEST_ERROR", "errors": list(manifest["errors"]),
                  "ledger": str(ledger_path)}
        write_json(output / "summary.json", result)
        return result
    frame = frames.pop() if frames else pd.read_parquet(ledger_path)
    ledger.verify_invariants(frame, manifest)
    measured = K.metric_report(frame, manifest, account_output=output, dates=dates, root=root)
    accounting = K.spread_accounting_audit(frame, manifest, profile)
    result = {
        "state": "BACKTEST_COMPLETE",
        "dates": list(map(str, dates)),
        "ledger": str(ledger_path),
        "metrics": measured,
        "accounting": accounting,
        "profit_target_evaluation": PT.evaluate(measured),
        # 가설이 미리 말한 경로와 원장이 보여준 경로의 대조. 기록이며 선택에 쓰지 않는다.
        "path_alignment": PA.evaluate(frame, strategy.get("path_prediction")),
        # 선언(claim 노드·raw 상태) 과 실제 신호의 대조. 역시 기록이며 선택에 쓰지 않는다.
        "declared_consistency": (manifest.get("declared") or {}).get(contract_id),
        "pattern_alignment": alpha_schema.pattern_alignment(frame, strategy),
        "variant_id": str(frozen["variant_id"]),
        "strategy_sha256": sha256_json(strategy),
        "contract_sha256": str(template["contract_sha256"]),
        "frozen_strategy_sha256": sha256_json(frozen),
        "execution_profile_id": profile["profile_id"],
        "execution_profile_sha256": profile["profile_sha256"],
    }
    write_json(output / "summary.json", result)
    return result


def replay_variant_batch(frozen_by_variant: Mapping[str, Mapping[str, Any]],
                         symbols: Sequence[str], dates: Sequence[str], output: Path,
                         workers: int, root: Path, *, save_equity: bool = True,
                         save_combined_ledger: bool = True) -> dict[str, dict[str, Any]]:
    """Optuna 후보들을 한 원본 로드로 재생하고 후보별 지표를 돌려준다."""
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    contract_ids = {
        str(variant_id): (
            f"{frozen['strategy']['strategy_id']}__V{variant_id}")
        for variant_id, frozen in frozen_by_variant.items()
    }
    contracts = {
        contract_ids[str(variant_id)]: frozen["contract"]
        for variant_id, frozen in frozen_by_variant.items()
    }
    members = {contract_ids[str(variant_id)]: _replay_members(frozen, symbols, dates)
               for variant_id, frozen in frozen_by_variant.items()}
    parameter_table: dict[str, dict[str, float]] = {}
    for variant_id, frozen in frozen_by_variant.items():
        contract_id = contract_ids[str(variant_id)]
        rolling = {
            str(item["name"]): float(frozen["parameters"][str(item["name"])])
            for item in frozen["strategy"]["parameters"]
            if str(item["kind"]) == "rolling_quantile"
        }
        for symbol in symbols:
            for date in dates:
                if rolling:
                    parameter_table[f"{contract_id}:{symbol}:{date}"] = dict(rolling)

    profiles = [f.get("execution_profile") or K.CANONICAL for f in frozen_by_variant.values()]
    profile = copy.deepcopy(profiles[0]) if profiles else copy.deepcopy(K.CANONICAL)

    def _without_exit(p):
        stripped = {k: v for k, v in p.items() if k not in ("exit", "profile_id", "profile_sha256")}
        return stripped
    base_execution = _without_exit(profile)
    if any(_without_exit(p) != base_execution for p in profiles):
        raise ValueError("같은 후보 batch에는 같은 자금·실행 프로필을 사용해야 한다 (청산 칸만 달라도 된다)")
    # 청산 칸만 다른 후보는 계약별 덮어쓰기로 한 batch 에 태운다 (청산 탐색).
    exit_overrides = {
        contract_ids[str(variant_id)]: ledger.exit_job_fields((f.get("execution_profile") or K.CANONICAL)["exit"])
        for variant_id, f in frozen_by_variant.items()
        if (f.get("execution_profile") or K.CANONICAL)["exit"] != profile["exit"]
    }
    ledger_path = output / "ledger.parquet"
    frames = []
    manifest = K.run_backtest(
        contracts, members, list(dates), ledger_path,
        canonical=profile, save_equity=save_equity,
        parameter_table=parameter_table,
        workers=int(workers), root=Path(root), strict_contract=True, frame_sink=frames.append,
        exit_overrides=exit_overrides or None, save_combined_ledger=save_combined_ledger)
    frame = frames.pop() if frames else pd.read_parquet(ledger_path)
    ledger.verify_invariants(frame, manifest)
    partitions = frame.groupby("contract_id", sort=False, observed=True).indices
    manifest_index = backtest_module._manifest_index(manifest)

    summaries: dict[str, dict[str, Any]] = {}
    for variant_id, frozen in frozen_by_variant.items():
        contract_id = contract_ids[str(variant_id)]
        unit_frame = frame.iloc[partitions.get(contract_id, [])].copy()
        unit_manifest = backtest_module._contract_manifest(
            manifest, unit_frame, contract_id, index=manifest_index)
        unit_path = ledger_path
        if not save_combined_ledger and "portfolio" in manifest:
            unit_path = output / "portfolio" / sha256_json(contract_id)[:16] / "ledger.parquet"
        if unit_manifest.get("errors"):
            summaries[str(variant_id)] = {
                "state": "BACKTEST_ERROR",
                "errors": list(unit_manifest["errors"]),
                "ledger": str(unit_path),
                "ledger_contract_id": contract_id,
            }
            continue
        measured = K.metric_report(
            unit_frame, unit_manifest, dates=dates, root=root,
            account_output=output / "accounts" / sha256_json(contract_id)[:16])
        summaries[str(variant_id)] = {
            "state": "BACKTEST_COMPLETE",
            "dates": list(map(str, dates)),
            "ledger": str(unit_path),
            "ledger_contract_id": contract_id,
            "metrics": measured,
            "accounting": K.spread_accounting_audit(unit_frame, unit_manifest, profile),
            "profit_target_evaluation": PT.evaluate(measured),
            "path_alignment": PA.evaluate(
                unit_frame, (frozen.get("strategy") or {}).get("path_prediction")),
            "declared_consistency": (unit_manifest.get("declared") or {}).get(contract_id),
            "pattern_alignment": alpha_schema.pattern_alignment(unit_frame, frozen["strategy"]),
            "variant_id": str(frozen["variant_id"]),
            "strategy_sha256": sha256_json(frozen["strategy"]),
            "contract_sha256": str(frozen["contract"]["contract_sha256"]),
            "frozen_strategy_sha256": sha256_json(frozen),
            "execution_profile_id": (frozen.get("execution_profile") or profile)["profile_id"],
            "execution_profile_sha256": (frozen.get("execution_profile") or profile)["profile_sha256"],
        }
    return summaries


def _change_alignment(prediction, previous, current):
    """같은 구간에서 부모와 자식을 모두 평가한 경우만 방향을 비교한다."""
    if not prediction:
        return None
    items = []
    old, new = previous.get("metrics") or {}, current.get("metrics") or {}
    for field, expected in prediction.items():
        before, after = None, None
        if field == "net_pnl_krw":
            before, after = _objective(previous), _objective(current)
        elif (previous.get("state") == current.get("state") == "BACKTEST_COMPLETE"
              and (field != "fill_rate" or old.get("fill_rate_basis") == new.get("fill_rate_basis"))):
            before, after = old.get(field), new.get(field)
        actual = delta = None
        if all(isinstance(v, (int, float)) and math.isfinite(v) for v in (before, after)):
            delta = after - before
            actual = "UP" if delta > 0 else "DOWN" if delta < 0 else "SAME"
        items.append({"field": field, "predicted": expected, "before": before, "after": after,
                      "delta": delta, "actual": actual, "hit": actual == expected if actual else None})
    return {"items": items, "currency": refinement_agent.currency()}


def _record_evaluation(key, frozen, stage, dates, summary, summary_path=None, *, previous=None):
    lineage = frozen.get("refinement_lineage") or {}
    saved = summary_path if summary_path and Path(summary_path).is_file() else None
    change = _change_alignment(lineage.get("change_prediction"), previous, summary) if previous is not None else None
    journal.record("evaluation_recorded", strategy_id=key, stage=stage,
                   change_alignment=change, parent_id=lineage.get("parent_strategy_id"),
                   variant_id=frozen.get("variant_id"), dates=list(map(str, dates)),
                   state=summary.get("state"), metrics=summary.get("metrics"),
                   path_alignment=summary.get("path_alignment"),
                   declared_consistency=summary.get("declared_consistency"),
                   pattern_alignment=summary.get("pattern_alignment"),
                   parent_overlap=lineage.get("parent_overlap") if stage == "03_refinement" else None,
                   summary_path=str(Path(saved).resolve()) if saved else summary.get("ledger"),
                   summary_sha256=sha256_file(saved) if saved else None)


def _validation_key(unit, symbols, dates, root):
    # 같은 실행 안에서만 공유한다. 계약·파라미터·실행 프로필은 동결 단위에 있다.
    return sha256_json([unit, list(symbols), list(dates), str(Path(root).resolve())])


def replay_stage(frozen_units: Mapping[str, Mapping[str, Any]], symbols: Sequence[str],
                 dates: Sequence[str], output: Path, workers: int, root: Path, *,
                 replay: Replay = replay_variant, batch_name: str = "batch",
                 validation_cache=None) -> dict[str, Any]:
    """Evaluate a frozen set and save per-strategy summaries for run and resume."""
    output = Path(output)
    summaries, pending = {}, {}
    for key, unit in frozen_units.items():
        cached = (validation_cache.get(_validation_key(unit, symbols, dates, root))
                  if validation_cache and output.name == "05_validation" else None)
        if cached and all(p.is_file() for p in _replay_detail_files(cached)):
            summaries[key] = cached
        else:
            pending[key] = unit
    if summaries:
        journal.record("validation_reused", strategy_ids=sorted(summaries), dates=list(dates))
    if replay is replay_variant and pending:
        summaries.update(replay_variant_batch(
            pending, symbols, dates, output / batch_name, workers, root))
    else:
        summaries.update({
            key: replay(unit, symbols, dates, output / "units" / key, workers, root)
            for key, unit in pending.items()
        })
    summaries = {key: summaries[key] for key in frozen_units}
    for key, summary in summaries.items():
        summary_path = output / "units" / key / "summary.json"
        write_json(summary_path, summary)
        parent_id = (frozen_units[key].get("refinement_lineage") or {}).get("parent_strategy_id")
        _record_evaluation(key, frozen_units[key], output.name, dates, summary, summary_path,
                           previous=summaries.get(parent_id, {}))
        journal.artifact_saved(summary_path)
    return summaries


def _memory_path(request: FreeResearchRequest, output: Path) -> Path:
    return Path(request.memory_path) if request.memory_path else agent_memory.default_path(output)


def _research_access(request: FreeResearchRequest, output: Path, catalog_context=None):
    from ..agents import retrieval
    own_dates = {str(d) for dates in (request.discovery_dates, request.validation_dates,
                                    request.final_dates, request.refinement_judgment_dates) for d in dates}
    raw_entries = agent_memory.load(_memory_path(request, output))
    access = retrieval.access_manifest(
        _catalog_for_agent() if catalog_context is None else catalog_context,
        raw_entries, exclude_dates=own_dates, current_run=Path(output).name,
        before=min(own_dates) if request.memory_past_only and own_dates else None)
    # 과거 메모리의 날짜 필터를 통과한 run만 읽는다. 현재 실행 기록은 snapshot에 섞지 않는다.
    parent = _memory_path(request, output).parent.resolve()
    # 작업 기록은 run 전체이므로, 그 run의 다른 항목이 날짜 차단 대상이면 읽지 않는다.
    blocked_runs = retrieval.blocked_runs(raw_entries, own_dates,
                                         min(own_dates) if request.memory_past_only and own_dates else None)
    roots = [parent / name for name in sorted({row['run'] for row in access['entries']})
             if name not in blocked_runs and (parent / name).resolve().parent == parent
             and (parent / name).resolve() != Path(output).resolve()]
    access = retrieval.attach_trajectories(access, roots)
    if request.trajectory_lookup not in ('voluntary', 'conditional', 'conditional_without_analysis'):
        raise ValueError('trajectory_lookup는 voluntary/conditional/conditional_without_analysis여야 한다')
    if request.trajectory_lookup != 'voluntary':
        access['conditional_lookup'] = {'enabled': True,
            'include_analysis': request.trajectory_lookup == 'conditional',
            'max_lookups': 2, 'max_cases': 2, 'max_following_steps': 3,
            'max_hint_characters': 2000, 'soft_timeout_seconds': .5}
    return access


def _memory_text(request: FreeResearchRequest, output: Path) -> str:
    own_dates = {str(d) for dates in (request.discovery_dates, request.validation_dates,
                                       request.final_dates, request.refinement_judgment_dates) for d in dates}
    return agent_memory.prompt_section(
        agent_memory.load(_memory_path(request, output)), exclude_dates=own_dates,
        before=min(own_dates) if request.memory_past_only and own_dates else None)


def _memory_identity(request: FreeResearchRequest, output: Path) -> dict[str, Any]:
    path = _memory_path(request, output)
    entries = agent_memory.load(path)
    return {"path": str(path), "entries": len(entries),
            "sha256": agent_memory.fingerprint(entries),
            "past_only": bool(request.memory_past_only)}


def _load_or_generate(request: FreeResearchRequest, output: Path,
                      runner: Runner | None, *, observations=None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if request.strategy_source is not None:
        return read_json(Path(request.strategy_source)), []
    response_path = Path(output) / "strategy_agent_response.json"
    invocation_path = Path(output) / "strategy_agent_invocation.json"
    request_path = Path(output) / "strategy_agent_request.json"
    # 문턱을 켜면 Agent 격자에 문턱 칸 수가 곱해진다. 상한을 그 수로 나눠 알려주지 않으면
    # Agent 가 상한까지 쓴 뒤 곱해져 전부 거절된다.
    grid_cap = int(request.trials_per_strategy) // _gate_multiplier(request)
    from ..agents import retrieval
    access = _research_access(request, Path(output))
    memory_overview = (f"Allowed past experiments: {len(access['entries'])}. "
                       "Use search_research(kind=memory) for cases related to your hypothesis. "
                       "Search relevance is not evidence of profitability." if access["entries"] else "")
    prompt = generation_prompt(request.strategy_count, max(1, grid_cap),
                               memory_overview, request.variants_per_hypothesis,
                               request.order_latency_ms,
                               catalog_context=retrieval.compact_catalog(access["catalog"]))
    prompt += retrieval.PROMPT_INSTRUCTIONS
    if observations is not None:
        prompt += ("\nMarket Discovery observations from discovery dates only. Each pair shows the signs "
                   "of two successive changes ending at anchor_tick, spaced by step_ticks (-1 down, 0 flat, "
                   "1 up). Counts describe sampled windows, including times without orders. Use these as "
                   "hypothesis leads only. No return or execution outcome is inferred. Respect each feature's "
                   "catalog policy.\n" + json.dumps(observations, sort_keys=True))
    if observations and observations.get("schemas"):
        prompt += alpha_schema.instructions(observations["schemas"])
    request_identity = {
        "schema": "knowledge_strategy_agent_request.v1",
        "model": str(request.model),
        "effort": str(request.effort),
        "strategy_count": int(request.strategy_count),
        "prompt_sha256": sha256_json({"prompt": prompt}),
        "research_access_sha256": sha256_json(access),
        "retrieval_config": retrieval.configuration(),
    }
    if response_path.is_file():
        if not request_path.is_file() or read_json(request_path) != request_identity:
            raise ValueError(
                "기존 Knowledge Strategy Agent 응답의 prompt/model identity가 현재 요청과 다르다")
        invocations = read_json(invocation_path) if invocation_path.is_file() else []
        return read_json(response_path), list(invocations)
    write_json(request_path, request_identity)
    write_json(Path(output) / "research_access.json", access)
    try:
        response, invocation = invoke(
            runner, role="knowledge_strategy_generation", prompt=prompt,
            model=request.model, effort=request.effort, tool_context={"research": access})
    except agent_runtime.AgentCallError as error:
        write_json(Path(output) / "strategy_agent_error.json", error.as_dict())
        raise
    write_json(response_path, response)
    journal.artifact_saved(response_path)
    journal.artifact_saved(Path(output) / "research_access.json")
    write_json(invocation_path, [invocation.as_dict()])
    return response, [invocation.as_dict()]


def _refinement_ledger_path(summary: Mapping[str, Any]) -> Path:
    """정제가 읽을 원장. **발굴 원장이어야 한다.**

    이 원장에서 만든 손실 프로필이 정제 Agent 에게 간다. Final·OOS2 원장이 들어오면
    Test 결과가 Agent 에게 흘러가므로 그 자리에서 막는다.
    """
    value = summary.get("ledger")
    if not value:
        raise ValueError("Refinement 부모 Discovery summary에 ledger가 없다")
    agent_runtime.assert_no_test_artifact(str(value), where="Refinement 부모 원장")
    path = Path(str(value))
    if path.is_file():
        return path
    repository_path = REPO / path
    if repository_path.is_file():
        return repository_path
    raise FileNotFoundError(f"Refinement 부모 Discovery ledger를 찾을 수 없다: {value}")


def _refinement_contract(frozen: Mapping[str, Any]) -> dict[str, Any]:
    strategy = frozen["strategy"]
    template = frozen["contract"]
    profile = frozen.get("execution_profile") or K.CANONICAL
    return {
        "hypothesis_id": str(strategy["strategy_id"]),
        "title": str(strategy.get("title") or strategy["strategy_id"]),
        "rationale": str(strategy.get("rationale") or ""),
        "side": str(template["side"]),
        "entry_expression": copy.deepcopy(template["entry_program"]["signal"]),
        "selected_parameters": copy.deepcopy(frozen["parameters"]),
        **({"portfolio": copy.deepcopy(profile["portfolio"]), "objective": copy.deepcopy(profile["objective"])}
           if "portfolio" in profile else {}),
        "fixed_exit_profile": {
            "profile_id": profile["profile_id"],
            "profile_sha256": profile["profile_sha256"],
        },
        # 지금 청산. 정제 자식은 이것을 그대로 쓰거나 카탈로그에서 새로 고른다
        "exit_choice": (profile.get("exit") or {}).get("exit_catalog_choice"),
        # 지금 진입 지정가 자리 (없으면 BID1). 자식이 안 고르면 그대로 물려받는다
        "entry_price": template["entry_program"].get("entry_price"),
        # 지금 상태 청산식 (없으면 None). 자식이 쓰려면 제안에 다시 적는다
        "state_exit_expression": copy.deepcopy(template["entry_program"].get("state_exit")),
        "round_trip_cost_bps": float(catalog.FEE_BPS),
        # 부모 파라미터의 격자. 자식이 이름을 복사하면 이 격자를, 새로 선언하면 자기 격자를 쓴다.
        "parameter_grids": {str(item["name"]): list(item["values"])
                            for item in strategy.get("parameters") or []},
        "parameter_kinds": {item["name"]: item["kind"] for item in strategy.get("parameters") or []},
        "entry_replacement_scope": "COMPLETE_EXPRESSION",
        "observed_pattern": strategy.get("observed_pattern"),
        "path_prediction": copy.deepcopy(strategy.get("path_prediction")),
    }


def _refinement_loss_profile(frozen: Mapping[str, Any], population: str, *,
                             root: Path, cache=None) -> tuple[dict[str, Any], dict[str, Any]]:
    summary = frozen.get("discovery_summary") or {}
    ledger_path = _refinement_ledger_path(summary)
    ledger_contract_id = summary.get("ledger_contract_id")
    latency_ms = ((frozen.get("execution_profile") or {}).get("portfolio") or {}).get("order_latency_ms", 0.0)
    stat = ledger_path.stat()
    identity = (ledger_path, stat.st_ino, stat.st_size, stat.st_mtime_ns, ledger_contract_id, latency_ms)
    if cache is None:
        cache = {}
    reuse = cache.get("identity") == identity
    filters = [("contract_id", "==", str(ledger_contract_id))] if ledger_contract_id is not None else []
    if reuse and population == "FILLED_ONLY":
        filters.append(("status", "==", ledger.FILLED))
    frame = pd.read_parquet(ledger_path, filters=filters or None)
    if not reuse:
        # 한 부모의 공통 통계만 보존한다. 미체결 사유는 체결 행만 추리기 전에 센다.
        cache.clear()
        cache.update(identity=identity, digest=sha256_file(ledger_path),
                     summary=diagnose._decision_summary(frame),
                     latency=diagnose._latency_profile(frame, latency_ms),
                     dates=sorted(frame["date"].dropna().astype(str).unique()) if "date" in frame else [])
    ledger_summary = cache["summary"]
    portfolio = (summary.get("metrics") or {}).get("portfolio") or {}
    execution_profile = frozen.get("execution_profile") or K.CANONICAL
    observation_scope = {
        "population": population, "aggregation_unit": "ledger_row",
        "ledger_dates": cache["dates"],
        "ledger_contract_id": ledger_contract_id,
        "execution_profile_id": execution_profile.get("profile_id"),
        "execution_profile_sha256": execution_profile.get("profile_sha256"),
        "account_state": portfolio.get("state"),
        "accounting_identity_ok": portfolio.get("accounting_identity_ok"),
        "skipped_slots_full": portfolio.get("skipped_slots_full"),
        "skipped_insufficient_cash": portfolio.get("skipped_insufficient_cash"),
    }
    if not reuse and population == "FILLED_ONLY":
        frame = frame.loc[frame["status"].eq(ledger.FILLED)].copy()
    observation_scope["excluded_rows"] = ledger_summary["rows"] - len(frame)
    loss_ledger = diagnose._loss_ledger_frame(frame)
    strategy_id = str(frozen["strategy"]["strategy_id"])
    # 부모 식의 feature 를 넘긴다. 비워 두면 post_entry_feature_changes 가 늘 [] 이었다 —
    # Agent 에게 빈 칸을 주면서 "조건으로 쓰지 마라" 규칙만 남아 있던 자리다.
    parent_features = [{"feature": name} for name in sorted(_feature_names(
        frozen["strategy"]["entry_expression"]))]
    profile = diagnose._loss_ledger_profile(
        loss_ledger,
        parent_features,
        accepted_guards=(),
        primary_override=None,
        spec={"hypothesis_id": strategy_id, "semantic_invariants": {}},
        root=Path(root),
    )
    # Agent 가 경로를 근거로 삼으려면 그 경로가 프로필에 있어야 한다. 규칙에서
    # `path_observation` 을 말하면서 값을 안 주면 프롬프트가 거짓말이 된다.
    # FILLED_ONLY 는 체결만 남긴 프레임이라 미체결과 견주는 세 항목을 잴 수 없다.
    # 재면 필터가 만든 값이 나오는데 그것을 관측인 척하면 안 된다.
    profile = {**profile, "observation_scope": observation_scope, "ledger_summary": ledger_summary,
        "declared_consistency": summary.get("declared_consistency"),
        "pattern_alignment": alpha_schema.pattern_alignment(frame, frozen["strategy"]),
        "path_observation": PA.observe(
        frame, unfilled_available=(population != "FILLED_ONLY")),
        # 이 부모가 정제 자식이면, 자기 부모 체결 대비 남긴/버린/새 체결. 라운드 1 부모는 없다.
        "parent_overlap": (frozen.get("refinement_lineage") or {}).get("parent_overlap"),
        "order_latency": cache["latency"]}
    from ..agents import book_episodes
    book_access = book_episodes.access(
        frame, strategy_id=strategy_id, ledger_path=ledger_path, tick_root=root,
        allowed_dates=frame["date"].astype(str).unique() if "date" in frame else ())
    return profile, {
        "book_access": book_access,
        "population": population,
        "ledger": str(ledger_path),
        "ledger_contract_id": ledger_contract_id,
        "ledger_sha256": cache["digest"],
        "rows": int(len(loss_ledger)),
    }


SPREAD_FLOOR_PARAMETER = "spread_floor"
SPREAD_FLOOR_CLAIM_ID = "CS"
SPREAD_FLOOR_FEATURE = "spread_to_round_trip_cost_ratio"


def spread_floor_grid(bps: Sequence[float]) -> list[float]:
    """bps 문턱을 왕복 비용 대비 비율로. 30bps -> 1.3043."""
    return [round(float(value) / float(catalog.FEE_BPS), 4) for value in bps]


def _spread_state_expression() -> dict[str, Any]:
    """게이트 claim 의 raw 상태: (ask1 - bid1) / mid."""
    bid = {"op": "raw", "field": "bid_price", "level": 1}
    ask = {"op": "raw", "field": "ask_price", "level": 1}
    mid = {"op": "divide", "left": {"op": "add", "left": bid, "right": ask}, "right": {"op": "literal", "value": 2}}
    return {"op": "divide", "left": {"op": "subtract", "left": ask, "right": bid}, "right": mid}


def _spread_floor_gate() -> dict[str, Any]:
    return {"op": "compare",
            "input": {"op": "primitive", "primitive_id": SPREAD_FLOOR_FEATURE},
            "comparator": ">", "value": f"{catalog.UNRESOLVED_PREFIX}{SPREAD_FLOOR_PARAMETER}",
            "claim_ids": [SPREAD_FLOOR_CLAIM_ID]}


def _with_spread_floor_expression(expression: Mapping[str, Any]) -> dict[str, Any]:
    """식에 문턱이 이미 있으면 그대로, 없으면 all 로 감싼다."""
    if SPREAD_FLOOR_PARAMETER in _placeholder_names(expression):
        return copy.deepcopy(dict(expression))
    return {"op": "all", "args": [copy.deepcopy(dict(expression)), _spread_floor_gate()]}


SPREAD_QUANTILE_PARAMETER = "spread_floor_q"
SPREAD_QUANTILE_CLAIM_ID = "CQ"


def _spread_quantile_gate() -> dict[str, Any]:
    return {"op": "compare",
            "input": {"op": "primitive", "primitive_id": SPREAD_FLOOR_FEATURE},
            "comparator": ">", "value": f"{catalog.UNRESOLVED_PREFIX}{SPREAD_QUANTILE_PARAMETER}",
            "claim_ids": [SPREAD_QUANTILE_CLAIM_ID]}


def with_spread_quantile(strategy: Mapping[str, Any], quantiles: Sequence[float]) -> dict[str, Any]:
    """스프레드 문턱을 절대값이 아니라 그 종목의 직전 100틱 분위로 건다.

    호가 한 칸이 가격에 비해 작은 시장(미국: $0.01 고정)에서는 같은 bp 문턱이 종목마다 다른 뜻이 된다.
    실측에서 1틱이 NVDA 0.45bp · BMNR 5.2bp 였다. 절대 문턱을 쓰면 문턱이 곧 종목 선택이 된다.
    `with_spread_floor` 와 같은 자리에서(표현·claim 검사 뒤) 덧댄다.
    """
    out = copy.deepcopy(dict(strategy))
    if SPREAD_QUANTILE_PARAMETER not in _placeholder_names(out["entry_expression"]):
        out["entry_expression"] = {"op": "all", "args": [out["entry_expression"], _spread_quantile_gate()]}
    names = {str(item.get("name")) for item in out.get("parameters") or []}
    if SPREAD_QUANTILE_PARAMETER not in names:
        out["parameters"] = [*(out.get("parameters") or []),
                             {"name": SPREAD_QUANTILE_PARAMETER, "kind": "rolling_quantile",
                              "values": [float(q) for q in quantiles]}]
    claims = list(out.get("claims") or [])
    if claims and not any(str(c.get("claim_id")) == SPREAD_QUANTILE_CLAIM_ID for c in claims):
        claims.append({"claim_id": SPREAD_QUANTILE_CLAIM_ID,
                       "text": "The spread is wide for this symbol right now (framework gate, symbol-local prior-100-tick quantile).",
                       "feature": SPREAD_FLOOR_FEATURE,
                       "state": {"expression": _spread_state_expression(), "direction": "high"}})
        out["claims"] = claims
    if out.get("claim_ids") is not None:
        out["claim_ids"] = [*out["claim_ids"], SPREAD_QUANTILE_CLAIM_ID]
    return out


def with_spread_floor(strategy: Mapping[str, Any], bps: Sequence[float]) -> dict[str, Any]:
    """펼쳐진 전략 하나에 스프레드 문턱을 덧댄다.

    표현(representation)·claims 검사가 끝난 **뒤** 에 붙인다. 앞에 붙이면 COMPOSITE 이
    자름 두 개가 되어 거짓 선언이 되고, Agent 가 인용하지 않은 feature 를 쓴 것이 된다.
    게이트는 Agent 의 가설이 아니라 프레임워크의 비용 조건이므로 그 검사 대상이 아니다.
    """
    out = copy.deepcopy(dict(strategy))
    out["entry_expression"] = _with_spread_floor_expression(out["entry_expression"])
    names = {str(item.get("name")) for item in out.get("parameters") or []}
    if SPREAD_FLOOR_PARAMETER not in names:
        out["parameters"] = [*(out.get("parameters") or []),
                             {"name": SPREAD_FLOOR_PARAMETER, "kind": "literal",
                              "values": spread_floor_grid(bps)}]
    claims = list(out.get("claims") or [])
    if claims and not any(str(c.get("claim_id")) == SPREAD_FLOOR_CLAIM_ID for c in claims):
        claims.append({"claim_id": SPREAD_FLOOR_CLAIM_ID,
                       "text": "The spread is wide relative to the round-trip cost (framework gate).",
                       "feature": SPREAD_FLOOR_FEATURE,
                       "state": {"expression": _spread_state_expression(), "direction": "high"}})
        out["claims"] = claims
        if isinstance(out.get("claim_ids"), list) and SPREAD_FLOOR_CLAIM_ID not in out["claim_ids"]:
            out["claim_ids"] = [*out["claim_ids"], SPREAD_FLOOR_CLAIM_ID]
    return out


SPREAD_TICKS_PARAMETER = "spread_floor_ticks"
SPREAD_TICKS_CLAIM_ID = "CT"
SPREAD_TICKS_FEATURE = "spread_ticks"


def _spread_ticks_gate() -> dict[str, Any]:
    return {"op": "compare",
            "input": {"op": "primitive", "primitive_id": SPREAD_TICKS_FEATURE},
            "comparator": ">=", "value": f"{catalog.UNRESOLVED_PREFIX}{SPREAD_TICKS_PARAMETER}",
            "claim_ids": [SPREAD_TICKS_CLAIM_ID]}


def _with_spread_ticks_expression(expression: Mapping[str, Any]) -> dict[str, Any]:
    """식에 칸 수 문턱이 이미 있으면 그대로, `all` 이면 조건을 덧붙이고, 아니면 `all` 로 감싼다."""
    if SPREAD_TICKS_PARAMETER in _placeholder_names(expression):
        return copy.deepcopy(dict(expression))
    if expression.get("op") == "all":
        return {**copy.deepcopy(dict(expression)),
                "args": [*copy.deepcopy(list(expression.get("args") or [])), _spread_ticks_gate()]}
    return {"op": "all", "args": [copy.deepcopy(dict(expression)), _spread_ticks_gate()]}


def with_spread_floor_ticks(strategy: Mapping[str, Any], ticks: Sequence[float]) -> dict[str, Any]:
    """펼쳐진 전략 하나에 칸 수 문턱을 덧댄다. bps 문턱과 같은 자리·같은 규칙.

    bps 문턱은 스프레드가 왕복비용을 넘는지를, 칸 수 문턱은 호가 1~2칸짜리 저가주를 거른다.
    칸 수만 걸면 한 칸이 5~10bp 인 종목의 23~60bp 스프레드가 들어와 손실이 3~4배가 됐고,
    60bp 문턱 위에 덧대면 손실이 30~37% 줄었다 (tick_feature_replace_20260914).
    """
    out = copy.deepcopy(dict(strategy))
    out["entry_expression"] = _with_spread_ticks_expression(out["entry_expression"])
    names = {str(item.get("name")) for item in out.get("parameters") or []}
    if SPREAD_TICKS_PARAMETER not in names:
        out["parameters"] = [*(out.get("parameters") or []),
                             {"name": SPREAD_TICKS_PARAMETER, "kind": "literal",
                              "values": [float(x) for x in ticks]}]
    claims = list(out.get("claims") or [])
    if claims and not any(str(c.get("claim_id")) == SPREAD_TICKS_CLAIM_ID for c in claims):
        claims.append({"claim_id": SPREAD_TICKS_CLAIM_ID,
                       "text": "The spread is several price ticks wide (framework gate).",
                       "feature": SPREAD_TICKS_FEATURE})
        out["claims"] = claims
        if isinstance(out.get("claim_ids"), list) and SPREAD_TICKS_CLAIM_ID not in out["claim_ids"]:
            out["claim_ids"] = [*out["claim_ids"], SPREAD_TICKS_CLAIM_ID]
    return out


ACTIVITY_FLOOR_PARAMETER = "activity_floor"
ACTIVITY_FLOOR_CLAIM_ID = "CA"
ACTIVITY_FLOOR_FEATURE = "trade_rate_session"


def _activity_floor_gate() -> dict[str, Any]:
    return {"op": "compare",
            "input": {"op": "primitive", "primitive_id": ACTIVITY_FLOOR_FEATURE},
            "comparator": ">", "value": f"{catalog.UNRESOLVED_PREFIX}{ACTIVITY_FLOOR_PARAMETER}",
            "claim_ids": [ACTIVITY_FLOOR_CLAIM_ID]}


def _with_activity_floor_expression(expression: Mapping[str, Any]) -> dict[str, Any]:
    """식에 활동량 문턱이 이미 있으면 그대로, `all` 이면 조건을 덧붙이고, 아니면 `all` 로 감싼다."""
    if ACTIVITY_FLOOR_PARAMETER in _placeholder_names(expression):
        return copy.deepcopy(dict(expression))
    if expression.get("op") == "all":
        return {**copy.deepcopy(dict(expression)),
                "args": [*copy.deepcopy(list(expression.get("args") or [])), _activity_floor_gate()]}
    return {"op": "all", "args": [copy.deepcopy(dict(expression)), _activity_floor_gate()]}


def with_activity_floor(strategy: Mapping[str, Any], per_minute: Sequence[float]) -> dict[str, Any]:
    """펼쳐진 전략 하나에 활동량 문턱을 덧댄다. 스프레드 문턱과 같은 자리·같은 규칙.

    전종목 재생에서 활동량 > 10/20/40/80 이 72 unit 전부에서 단조롭게 손실을 줄였다
    (체결당 −11.5 → −6.5). 그 축을 Agent 가설이 아니라 프레임워크 조건으로 둔다.
    """
    out = copy.deepcopy(dict(strategy))
    out["entry_expression"] = _with_activity_floor_expression(out["entry_expression"])
    names = {str(item.get("name")) for item in out.get("parameters") or []}
    if ACTIVITY_FLOOR_PARAMETER not in names:
        out["parameters"] = [*(out.get("parameters") or []),
                             {"name": ACTIVITY_FLOOR_PARAMETER, "kind": "literal",
                              "values": [float(x) for x in per_minute]}]
    claims = list(out.get("claims") or [])
    if claims and not any(str(c.get("claim_id")) == ACTIVITY_FLOOR_CLAIM_ID for c in claims):
        claims.append({"claim_id": ACTIVITY_FLOOR_CLAIM_ID,
                       "text": "The symbol has traded actively so far today (framework gate).",
                       "feature": ACTIVITY_FLOOR_FEATURE})
        out["claims"] = claims
        if isinstance(out.get("claim_ids"), list) and ACTIVITY_FLOOR_CLAIM_ID not in out["claim_ids"]:
            out["claim_ids"] = [*out["claim_ids"], ACTIVITY_FLOOR_CLAIM_ID]
    return out


# 정제 Agent 는 부모 계약의 신호식에서 프레임워크 문턱을 확정 숫자로 보고 자기 식에 옮겨 적는다. 그 복사본이
# 뒤에 붙는 탐색 문턱보다 엄격하면 탐색이 헛돌고 기록만 다른 문턱을 말한다
# (perf2_ask1 정제 자식 72개 중 56개가 베꼈고, 40개는 복사본이 탐색 문턱보다 엄격했다).
FRAMEWORK_GATES = ((SPREAD_FLOOR_FEATURE, SPREAD_FLOOR_PARAMETER),
                   (SPREAD_TICKS_FEATURE, SPREAD_TICKS_PARAMETER),
                   (ACTIVITY_FLOOR_FEATURE, ACTIVITY_FLOOR_PARAMETER))


def _is_gate_copy(node: Any, parent_values: Mapping[str, Any]) -> bool:
    """부모의 프레임워크 문턱 확정값을 숫자로 옮겨 적은 비교인가. Agent 가 자기 이름·다른 숫자로 건 조건은 아니다."""
    if not isinstance(node, Mapping) or node.get("op") != "compare" or node.get("comparator") not in (">", ">="):
        return False
    source, value = node.get("input"), node.get("value")
    if not (isinstance(source, Mapping) and source.get("op") == "primitive") or isinstance(value, bool) \
            or not isinstance(value, (int, float)):
        return False
    return any(source.get("primitive_id") == feature and parent_values.get(name) is not None
               and math.isclose(float(value), float(parent_values[name]), rel_tol=1e-3, abs_tol=1e-3)
               for feature, name in FRAMEWORK_GATES)


def _without_gate_copies(expression: Any, parent_values: Mapping[str, Any]) -> Any:
    """`all` 안의 문턱 복사본을 어느 깊이에서든 뗀다. 문턱은 뒤에서 탐색 격자로 다시 붙는다."""
    if not isinstance(expression, Mapping) or expression.get("op") != "all":
        return expression
    kept = [_without_gate_copies(arg, parent_values) for arg in expression.get("args") or []
            if not _is_gate_copy(arg, parent_values)]
    return kept[0] if len(kept) == 1 else {**expression, "args": kept}


def _refined_strategy(parent: Mapping[str, Any], proposal: Mapping[str, Any],
                      strategy_id: str, *, grid_cap: int | None = None) -> tuple[dict[str, Any] | None, list[str]]:
    expression = proposal.get("entry_expression")
    if not isinstance(expression, Mapping):
        return None, ["entry_expression이 객체가 아니다"]
    if parent.get("parameters"):
        expression = _without_gate_copies(expression, parent["parameters"])
        if _is_gate_copy(expression, parent["parameters"]) or (
                expression.get("op") == "all" and not expression.get("args")):
            return None, ["entry_expression 이 프레임워크 문턱의 복사본뿐이다. 문턱은 프레임워크가 붙인다"]
    parameters = {
        str(item["name"]): dict(item)
        for item in parent["strategy"].get("parameters") or []
    }
    # 자식이 선언한 파라미터. 새 이름은 추가하고 부모 이름을 다시 선언하면 격자를 바꾼다.
    # 형식 검사는 validate_strategy 가 한다.
    for item in proposal.get("parameters") or []:
        if isinstance(item, Mapping) and item.get("name"):
            parameters[str(item["name"])] = {"name": str(item["name"]), "kind": item.get("kind"),
                                             "values": list(item.get("values") or [])}
    if SPREAD_FLOOR_PARAMETER in parameters:
        # 부모가 문턱을 갖고 있으면 자식도 갖는다. Agent 가 제안에서 빼도 다시 붙는다.
        expression = _with_spread_floor_expression(expression)
    if SPREAD_TICKS_PARAMETER in parameters:
        expression = _with_spread_ticks_expression(expression)
    if ACTIVITY_FLOOR_PARAMETER in parameters:
        expression = _with_activity_floor_expression(expression)
    # 상태 청산식은 자식이 새로 낸 것만 쓴다. 안 내면 없다 (부모 것은 부모 임계 이름이라 물려주지 않는다)
    state_exit = proposal.get("state_exit_expression")
    placeholders = _placeholder_names(expression) | (
        _placeholder_names(state_exit) if isinstance(state_exit, Mapping) else set())
    missing = sorted(placeholders - set(parameters))
    if missing:
        return None, [f"선언되지 않은 새 UNRESOLVED가 있다: {missing}"]
    # 부모의 선언 노드를 부모의 동결값으로 묶어 물려준다. 자식 신호가 부모 주장을 벗어나는지
    # 재생 때 세기 위해서다. 이름을 parent__ 로 바꿔 자식의 탐색 격자와 섞이지 않게 한다.
    parent_values = parent.get("parameters")
    # 동결값이 없는 부모(동결 전 전략) 는 선언을 물려줄 수 없다. 재생이 임계를 못 푼다.
    parent_nodes = _tagged_nodes(parent["strategy"].get("entry_expression")) if parent_values is not None else []
    inherited: list[dict[str, Any]] = []
    for name in sorted(_placeholder_names(parent_nodes)):
        if name not in parameters or name not in parent_values:
            return None, [f"부모 선언 노드의 파라미터 {name} 에 동결값이 없다"]
        inherited.append({"name": f"parent__{name}", "kind": parameters[name]["kind"],
                          "values": [parent_values[name]]})
    parent_nodes = _replace_literals(parent_nodes, {}) if not inherited else json.loads(
        json.dumps(parent_nodes).replace(f'"{UNRESOLVED}', f'"{UNRESOLVED}parent__'))
    raw = {
        "strategy_id": strategy_id,
        "title": str(proposal.get("hypothesis") or strategy_id),
        "rationale": str(proposal.get("mechanism") or ""),
        "entry_expression": copy.deepcopy(dict(expression)),
        "parameters": [parameters[name] for name in sorted(placeholders)] + inherited,
        "path_prediction": copy.deepcopy(proposal.get("path_prediction")),
        "claims": copy.deepcopy(parent["strategy"].get("claims")),
        "priority": copy.deepcopy(parent["strategy"].get("priority")),
        "claim_ids": copy.deepcopy(parent["strategy"].get("claim_ids")),
        "parent_claim_nodes": parent_nodes,
        **({"state_exit_expression": copy.deepcopy(dict(state_exit))} if isinstance(state_exit, Mapping) else {}),
        # 진입 지정가 자리: 자식이 고르면 그것, 아니면 부모 것
        **({"entry_price": str(proposal.get("entry_price") or parent["strategy"].get("entry_price"))}
           if proposal.get("entry_price") or parent["strategy"].get("entry_price") else {}),
    }
    candidate, problems = validate_strategy(raw)
    if candidate is not None and parent["strategy"].get("observed_pattern"):
        for key in ("schema_id", "observed_pattern"):
            candidate[key] = copy.deepcopy(parent["strategy"][key])
    if candidate is not None and grid_cap is not None and _grid_size(candidate) > int(grid_cap):
        return None, [f"파라미터 격자가 {_grid_size(candidate)}칸이라 정제 상한 {grid_cap}칸을 넘는다"]
    return candidate, problems


def _fills_by_key(frozen: Mapping[str, Any]) -> pd.Series:
    summary = frozen.get("discovery_summary") or {}
    frame = pd.read_parquet(_refinement_ledger_path(summary),
                            columns=["contract_id", "symbol", "date", "entry_tick", "status", "net_pnl_krw"])
    ledger_contract_id = summary.get("ledger_contract_id")
    if ledger_contract_id is not None:
        frame = frame.loc[frame["contract_id"].eq(str(ledger_contract_id))]
    return ledger_tools.fills_by_key(frame)


def _parent_overlap(parent: Mapping[str, Any], child: Mapping[str, Any], *, cache=None) -> dict[str, Any]:
    """자식 체결을 부모 체결과 (종목, 날짜, 진입 틱) 으로 맞춘다. 남긴/버린/새 체결의 원화 순손익.

    "거래가 줄어서 손실이 줄었다" 는 경쟁 설명을 숫자로 만든다. 버린 체결의 건당 net 이
    남긴 것보다 훨씬 나쁘면 손실을 골라 뺀 것이고, 비슷하면 그냥 줄인 것이다.
    """
    try:
        if cache is None:
            cache = {}
        if "fills" not in cache:
            cache["fills"] = _fills_by_key(parent)
        parent_fills, child_fills = cache["fills"], _fills_by_key(child)
    except (FileNotFoundError, ValueError, KeyError) as error:
        return {"error": f"{type(error).__name__}: {error}"}
    kept = parent_fills.index.intersection(child_fills.index)
    dropped = parent_fills.index.difference(child_fills.index)
    new = child_fills.index.difference(parent_fills.index)

    def part(series: pd.Series, index) -> dict[str, Any]:
        values = series.loc[index]
        return {"fills": len(index), "net_pnl_krw": None if values.isna().any() else float(values.sum())}

    before, after = part(parent_fills, kept), part(child_fills, kept)
    old_net, new_net = before["net_pnl_krw"], after["net_pnl_krw"]
    return {"parent_fills": int(len(parent_fills)), "child_fills": int(len(child_fills)),
            "kept": before, "kept_child": after,
            "kept_delta": None if old_net is None or new_net is None else new_net - old_net,
            "dropped": part(parent_fills, dropped),
            "new": part(child_fills, new)}


def _refinement_net(frozen: Mapping[str, Any]) -> float | None:
    """판정 구간의 선택 점수. 판정 실패·자료 없음은 선택 불가로 남긴다."""
    judgment = frozen.get("refinement_judgment") or {}
    if judgment and judgment.get("state") != "BACKTEST_COMPLETE":
        return None
    return _selection(frozen.get("refinement_judgment_summary") or {})


def _fills(frozen: Mapping[str, Any]) -> int:
    return int(((frozen.get("discovery_summary") or {}).get("metrics") or {}).get("fills") or 0)


def _next_round_parent(candidate_frozen: Sequence[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    """최소 발굴 체결 수와 유효한 판정 점수를 갖춘 자식 중 판정 점수 최대."""
    eligible = [f for f in candidate_frozen if _fills(f) >= REFINEMENT_MIN_FILLS
                and _refinement_net(f) is not None]
    return max(eligible, key=lambda value: (_refinement_net(value), _fills(value),
                                            str(value["strategy"]["strategy_id"])), default=None)


def _next_round_parents(candidate_frozen: Sequence[Mapping[str, Any]], beam: int) -> list[Mapping[str, Any]]:
    """다음 라운드 부모 `beam` 개. 고르는 기준은 `_next_round_parent` 와 같다 (판정 점수 높은 순)."""
    eligible = [f for f in candidate_frozen if _fills(f) >= REFINEMENT_MIN_FILLS
                and _refinement_net(f) is not None]
    ranked = sorted(eligible, key=lambda value: (_refinement_net(value), _fills(value),
                                                 str(value["strategy"]["strategy_id"])), reverse=True)
    return ranked[:max(1, int(beam))]


def _judge_candidates(candidate_frozen: Sequence[Mapping[str, Any]], request: FreeResearchRequest,
                      symbols: Sequence[str], replay: Replay, root: Path,
                      output: Path, *, validation_cache=None) -> list[dict[str, Any]]:
    """자식들이 고른 칸을 검증 날에 한 번 재생해 `refinement_judgment_summary` 를 붙인다.

    파라미터 탐색은 발굴에서 끝났다. 여기서는 어느 자식이 다음 라운드로 가느냐만 판정한다.
    판정 날짜가 없거나 재생이 실패하면 오류를 남기고 다음 라운드 선택에서 제외한다.
    """
    judged = [dict(frozen) for frozen in candidate_frozen]
    dates = tuple(request.refinement_judgment_dates) or tuple(request.validation_dates)
    basis = "judgment" if request.refinement_judgment_dates else "validation"
    for frozen in judged:
        frozen.pop("refinement_judgment_summary", None)
        frozen["refinement_judgment"] = {"basis": basis, "dates": list(map(str, dates))}
    if not dates:
        for frozen in judged:
            frozen["refinement_judgment"].update(
                state="JUDGMENT_ERROR", errors=["정제 판정 날짜가 비었다"])
        return judged
    if not judged:
        return judged
    reuse = basis == "validation" and validation_cache is not None
    batch = {str(f["strategy"]["strategy_id"]): f for f in (candidate_frozen if reuse else judged)}
    try:
        if replay is replay_variant:
            got = replay_variant_batch(batch, symbols, dates,
                                       Path(output), int(request.workers), Path(root),
                                       save_equity=reuse, save_combined_ledger=reuse)
        else:
            got = {key: replay(value, symbols, dates, Path(output) / key,
                               int(request.workers), Path(root))
                   for key, value in batch.items()}
    except Exception as error:                     # 판정 재생 실패는 라운드를 죽이지 않는다
        for frozen in judged:
            frozen["refinement_judgment"].update(state="JUDGMENT_ERROR", errors=[repr(error)])
        return judged
    for frozen in judged:
        key = str(frozen["strategy"]["strategy_id"])
        summary = got.get(key) or {}
        if reuse and summary.get("state") == "BACKTEST_COMPLETE":
            validation_cache[_validation_key(batch[key], symbols, dates, root)] = summary
        frozen["refinement_judgment_summary"] = summary
        frozen["refinement_judgment"] = {
            "state": summary.get("state"), "basis": basis,
            "dates": list(map(str, dates)),
            "net_pnl_krw": _objective(summary),
            "discovery_net_pnl_krw": _objective(frozen.get("discovery_summary") or {}),
        }
    return judged


def _replay_detail_files(summary: Mapping[str, Any]) -> set[Path]:
    """이 재생이 기록한 원장·주문·자산곡선 경로만 모은다."""
    files = []
    if summary.get("ledger"):
        files.append(summary["ledger"])
    metrics = summary.get("metrics") or {}
    for report in ("portfolio", "amount", "account", "compound"):
        artifacts = (metrics.get(report) or {}).get("artifacts") or {}
        files.extend(artifacts[key] for key in ("ledger", "orders", "equity", "trades") if artifacts.get(key))
    paths = set()
    for value in files:
        path = Path(value)
        paths.add(path.absolute() if path.is_file() else REPO / path)
    return paths


def _prune_round_ledgers(round_dir: Path, temporary: set[Path], retained: set[Path]) -> dict[str, int]:
    """완료 라운드 안에서 보존 대상과 공유하지 않는 상세 파일만 해제한다."""
    root = round_dir.absolute()
    keep = {path.resolve() for path in retained}
    names = {"ledger.parquet", "orders.parquet", "equity.parquet"}
    names.update(f"{report}_{kind}.parquet" for report in ("amount", "account", "compound")
                 for kind in ("trades", "equity"))
    files = size = 0
    for path in sorted(temporary):
        if path.name not in names or not path.is_relative_to(root) or path in keep:
            continue
        if path.resolve() != path or not path.is_file():
            continue
        try:
            stat = path.stat()
            path.unlink()
        except FileNotFoundError:
            continue
        files += 1
        if stat.st_nlink == 1:
            size += stat.st_size
    return {"removed_files": files, "removed_bytes": size}


def _record_refinement(agent_result, proposals, *, branch_id, round_index, parent_id, ledger_access):
    invocations = agent_result.get("agent_invocations", [])

    def claim(value, roles):
        invocation = next((row for row in reversed(invocations) if row.get("role") in roles), {})
        declared = journal.ledger_ids(value)
        verified = set(invocation.get("evidence_ids", []))
        return {**journal.decision_summary(value), "call_id": invocation.get("call_id"),
                "evidence_ids": sorted(declared & verified),
                "unverified_evidence_ids": sorted(declared - verified)}

    feedback = claim(agent_result.get("feedback") or {},
                     ("entry_refinement_loss_feedback", "entry_refinement_feedback_repair"))
    hypotheses = []
    for proposal in proposals:
        item = claim(proposal, ("entry_refinement_feedback_hypothesis", "entry_refinement_hypothesis_repair"))
        hypotheses.append({**item, "path_prediction": proposal.get("path_prediction"),
                           "change_prediction": proposal.get("change_prediction")})
    return journal.record("refinement_observed", branch_id=branch_id, round=round_index,
                          parent_strategy_id=parent_id, population=ledger_access["population"],
                          retrieved_memory_ids=[item["id"] for item in (agent_result.get("retrieval") or {}).get("results", [])
                                                if item.get("kind") == "memory"],
                          call_ids=[item["call_id"] for item in invocations if item.get("call_id")],
                          ledger_sha256=ledger_access["current"]["ledger_sha256"],
                          ledger_contract_id=ledger_access["current"]["ledger_contract_id"],
                          dates=ledger_access["dates"], state=agent_result.get("state"),
                          feedback=feedback, hypotheses=hypotheses)


def _contract_changes(before, child):
    after = _refinement_contract(child)
    fields = ("entry_expression", "selected_parameters", "entry_price", "exit_choice", "state_exit_expression")
    return {field: {"before": before.get(field), "after": after.get(field)}
            for field in fields if before.get(field) != after.get(field)}


def _run_refinement(request: FreeResearchRequest, output: Path, *,
                    symbols: Sequence[str], parents: Mapping[str, Mapping[str, Any]],
                    context_id: str, strategy_set_id: str, discovery_id: str,
                    runner: Runner | None, replay: Replay, root: Path,
                    runtime: Mapping[str, Any],
                    judgment_symbols: Sequence[str] | None = None, validation_cache=None) -> dict[str, Any]:
    """Discovery 손실 장부만 읽어 새 진입식을 만들고 Optuna로 다시 탐색한다."""
    stage_root = Path(output) / "03_refinement"
    rounds_requested = int(request.refinement_rounds)
    populations = tuple(dict.fromkeys(map(str, request.refinement_populations)))
    if rounds_requested == 0:
        units = {str(key): copy.deepcopy(dict(value)) for key, value in parents.items()}
        artifact = create_artifact("refined_strategy_set", {
            "state": "REFINEMENT_SKIPPED",
            "rounds_requested": 0,
            "rounds_completed": 0,
            "validation_used_during_refinement": False,
            "populations": list(populations),
            "parent_strategy_count": len(parents),
            "refined_candidate_count": 0,
            "parent_retained_count": len(parents),
            "selection_policy": "NO_PARENT_IMPROVEMENT_OR_DECISION_FLOOR",
            "rounds": [],
            "units": units,
        }, parents={
            "research_context": context_id,
            "knowledge_strategy_set": strategy_set_id,
            "direct_net_discovery_set": discovery_id,
        })
        write_artifact(stage_root / "refinement_artifact.json", artifact)
        return artifact

    catalog_context = diagnose._catalog_context()
    config = refinement_agent.RefinementAgentConfig(
        model=request.model,
        effort=request.effort,
        max_proposals=int(request.refinement_max_proposals),
        # 총 격자(물려받은 문턱 × Agent 가 새로 선언한 것) 상한이다. 여기서 문턱으로 나누면
        # 검증기가 총수를 세므로 분모가 두 번 들어가 Agent 몫이 1칸이 된다 — 실측으로
        # 9/29·10/1·10/2 run 의 정제 제안 24개가 전부 그 이유로 거절됐다.
        # 프롬프트가 보여 줄 Agent 몫은 refinement.py 가 이 값을 문턱 칸으로 나눠 만든다.
        grid_cap=max(1, int(request.refinement_trials_per_strategy)),
    )
    active = {
        f"{strategy_id}::{population}": {
            "root_strategy_id": str(strategy_id),
            "population": population,
            "frozen": copy.deepcopy(dict(frozen)),
        }
        for strategy_id, frozen in parents.items()
        for population in populations
    }
    refined_units: dict[str, dict[str, Any]] = {}
    round_records: list[dict[str, Any]] = []
    research_access = _research_access(request, Path(output), catalog_context)

    for round_index in range(1, rounds_requested + 1):
        next_active: dict[str, dict[str, Any]] = {}
        branch_records: list[dict[str, Any]] = []
        temporary: set[Path] = set()
        retained: set[Path] = set()
        parent_cache = {}
        for branch_id, branch in sorted(active.items()):
            parent = branch["frozen"]
            root_strategy_id = str(branch["root_strategy_id"])
            population = str(branch["population"])
            loss_profile, ledger_source = _refinement_loss_profile(
                parent, population, root=Path(root), cache=parent_cache)
            current_contract = _refinement_contract(parent)
            branch_name = root_strategy_id + branch.get("suffix", "")
            branch_root = stage_root / "rounds" / f"{round_index:02d}" / population / branch_name
            book_access = dict(ledger_source.get("book_access") or {"episodes": [], "tick_root": str(root)})
            book_access["episodes"] = [episode for episode in book_access["episodes"]
                                       if episode["date"] in set(map(str, request.discovery_dates))]
            current = {"strategy_id": str(parent["strategy"]["strategy_id"]),
                       "ledger": str(Path(ledger_source["ledger"]).resolve()),
                       "ledger_contract_id": ledger_source.get("ledger_contract_id"),
                       "ledger_sha256": ledger_source["ledger_sha256"]}
            ledger_access = {"current": current, "previous": branch.get("previous"),
                             "population": population, "dates": list(map(str, request.discovery_dates)),
                             "currency": refinement_agent.currency()}
            branch_access = {**research_access, "book_access": book_access, "ledger_access": ledger_access}
            write_json(branch_root / "research_access.json", branch_access)
            journal.artifact_saved(branch_root / "research_access.json")
            agent_result = refinement_agent.run(
                loss_profile,
                current_contract=current_contract,
                catalog_context=catalog_context,
                runner=runner,
                parent_alignment=(parent.get("discovery_summary") or {}).get("path_alignment"),
                config=config,
                tool_context={"research": branch_access},
                checkpoint_path=branch_root / "agent_checkpoints.sqlite",
            )
            write_json(branch_root / "agent_result.json", {
                "parent_strategy_id": str(parent["strategy"]["strategy_id"]),
                "agent": agent_result,
            })
            proposal_values = ((agent_result.get("payload") or {}).get("proposals") or []
                               if agent_result.get("state") == "READY" else [])
            proposals = [dict(value) for value in proposal_values
                         if isinstance(value, Mapping)]
            for proposal in proposals:
                prediction = proposal.get("change_prediction")
                proposal["change_prediction"] = {
                    key: value for key, value in prediction.items()
                    if key in ("net_pnl_krw", "fills", "fill_rate") and value in ("UP", "DOWN", "SAME")
                } if isinstance(prediction, Mapping) else {}
            observation_id = _record_refinement(
                agent_result, proposals, branch_id=branch_id, round_index=round_index,
                parent_id=current["strategy_id"], ledger_access=ledger_access)
            population_code = "AD" if population == "ALL_DECISIONS" else "FO"
            candidates: list[dict[str, Any]] = []
            candidate_frozen: list[dict[str, Any]] = []
            # 후보 검사·기록은 순서대로, 재생만 겹친다. 재생이 시간의 97% 라 그것만 겹쳐도 된다.
            planned: list[tuple[int, dict[str, Any], dict[str, Any], Path]] = []
            for rank, proposal in enumerate(proposals, start=1):
                candidate_id = (
                    f"{branch_name}__R{round_index:02d}__{population_code}{rank:02d}")
                candidate, problems = _refined_strategy(
                    parent, proposal, candidate_id,
                    grid_cap=max(1, int(request.refinement_trials_per_strategy)))
                if candidate is None:
                    candidates.append({
                        "strategy_id": candidate_id,
                        "state": "INVALID_STRATEGY",
                        "problems": problems,
                        "proposal": proposal,
                    })
                    continue
                unit_root = branch_root / "candidates" / candidate_id
                write_json(unit_root / "strategy.json", candidate)
                # 자식이 청산을 직접 고르면 그 청산 위에서 진입을 찾는다. 안 고르면 부모 청산 그대로
                profile = parent.get("execution_profile")
                if proposal.get("exit") is not None:
                    profile = exits.apply_exit_choice(profile or K.CANONICAL,
                                                      refinement_agent.exit_choice(proposal["exit"]))
                planned.append((rank, proposal, candidate, unit_root, profile))
            outcomes = _run_units(
                [(str(candidate["strategy_id"]),
                  partial(_optimize_strategy, candidate, request, symbols, output, replay,
                          Path(root), runtime, unit_root=unit_root, execution_profile=profile,
                          save_equity=request.save_discovery_equity))
                 for _, _, candidate, unit_root, profile in planned],
                concurrency=_unit_concurrency(request, replay))
            for rank, proposal, candidate, unit_root, profile in planned:
                candidate_id = str(candidate["strategy_id"])
                optimization, frozen = outcomes[candidate_id]
                for trial in optimization["candidates"]:
                    temporary.update(_replay_detail_files(trial["summary"]))
                if frozen is not None:
                    retained.update(_replay_detail_files(frozen["discovery_summary"]))
                record = {
                    "strategy_id": candidate_id,
                    "state": optimization["state"],
                    "proposal": proposal,
                    "strategy": candidate,
                    "optimization": optimization,
                }
                candidates.append(record)
                write_json(unit_root / "optimization.json", record)
                if frozen is not None:
                    frozen = {
                        **frozen,
                        "refinement_lineage": {
                            "branch_id": branch_id,
                            "root_strategy_id": root_strategy_id,
                            "parent_strategy_id": str(parent["strategy"]["strategy_id"]),
                            "round": round_index,
                            "population": population,
                            "proposal_rank": rank,
                            "change_prediction": proposal["change_prediction"],
                            "exit_designed_by_child": proposal.get("exit") is not None,
                            "parent_overlap": _parent_overlap(parent, frozen, cache=parent_cache),
                        },
                    }
                    record["parent_overlap"] = frozen["refinement_lineage"]["parent_overlap"]
                    write_json(unit_root / "optimization.json", record)
                    journal.record("strategy_recorded", strategy_id=candidate_id, strategy=candidate,
                                   observation_id=observation_id, proposal_rank=rank,
                                   changes=_contract_changes(current_contract, frozen),
                                   features=sorted(_feature_names(candidate.get("entry_expression") or {})),
                                   parent_strategy_id=str(parent["strategy"]["strategy_id"]),
                                   call_ids=[item["call_id"] for item in agent_result.get("agent_invocations", [])
                                             if item.get("call_id") and item.get("role") in ("entry_refinement_feedback_hypothesis", "entry_refinement_hypothesis_repair")])
                    _record_evaluation(candidate_id, frozen, "03_refinement", request.discovery_dates,
                                       frozen["discovery_summary"],
                                       unit_root / "variants" / frozen["variant_id"] / "summary.json",
                                       previous=parent.get("discovery_summary") or {})
                    refined_units[candidate_id] = frozen
                    write_json(unit_root / "frozen_strategy.json", frozen)
                    candidate_frozen.append(frozen)
            # 마지막 라운드에는 다음 부모가 없다. 검증을 앞당겨 수행한 경우 상세 파일도 그대로 쓴다.
            judgment_dir = branch_root / "judgment"
            if validation_cache is not None and not request.refinement_judgment_dates:
                judgment_dir = Path(output) / "05_validation" / "early" / branch_root.relative_to(stage_root)
            candidate_frozen = (_judge_candidates(
                candidate_frozen, request, judgment_symbols or symbols, replay, Path(root),
                judgment_dir, validation_cache=validation_cache) if round_index < rounds_requested else [])
            for judged in candidate_frozen:
                judgment = judged["refinement_judgment"]
                _record_evaluation(judged["strategy"]["strategy_id"], judged, "03_judgment",
                                   judgment["dates"], judged.get("refinement_judgment_summary") or judgment)
                temporary.update(_replay_detail_files(judged.get("refinement_judgment_summary") or {}))
            beam = int(request.refinement_beam) if round_index <= int(request.refinement_beam_rounds) else 1
            followers = _next_round_parents(candidate_frozen, beam)
            selected = followers[0] if followers else None
            for rank_next, follower in enumerate(followers, start=1):
                # 분기한 뒤 한 후보만 남아도 상위 분기 경로를 유지한다.
                split = f"__B{round_index:02d}_{rank_next:02d}" if len(followers) > 1 else ""
                next_active[branch_id + split] = {
                    "suffix": branch.get("suffix", "") + split,
                    "root_strategy_id": root_strategy_id,
                    "population": population,
                    "frozen": follower,
                    "previous": current,
                }
            journal.record("refinement_selection", branch_id=branch_id, round=round_index,
                           selected_strategy_ids=[str(f["strategy"]["strategy_id"]) for f in followers],
                           judgment={str(f["strategy"]["strategy_id"]): f.get("refinement_judgment") for f in candidate_frozen})
            branch_records.append({
                "branch_id": branch_id,
                "root_strategy_id": root_strategy_id,
                "parent_strategy_id": str(parent["strategy"]["strategy_id"]),
                "population": population,
                "parent_discovery_metrics": copy.deepcopy(
                    (parent.get("discovery_summary") or {}).get("metrics") or {}),
                "ledger_source": ledger_source,
                "loss_profile": loss_profile,
                "current_contract": current_contract,
                "agent": agent_result,
                "candidates": candidates,
                "next_round_strategy_id": (
                    str(selected["strategy"]["strategy_id"]) if selected is not None else None),
                "next_round_strategy_ids": [str(f["strategy"]["strategy_id"]) for f in followers],
                "judgment": {str(f["strategy"]["strategy_id"]): f.get("refinement_judgment")
                             for f in candidate_frozen},
                "parent_improvement_required": False,
                "decision_floor": None,
                "next_round_min_fills": REFINEMENT_MIN_FILLS,
            })
        round_records.append({
            "round": round_index,
            "branch_count": len(branch_records),
            "candidate_count": sum(len(value["candidates"]) for value in branch_records),
            "next_round_branch_count": len(next_active),
            "branches": branch_records,
        })
        cleanup = _prune_round_ledgers(stage_root / "rounds" / f"{round_index:02d}", temporary, retained)
        journal.record("refinement_round_cleanup", round=round_index, **cleanup)
        active = next_active
        if not active:
            break

    parent_units = {
        str(strategy_id): copy.deepcopy(dict(frozen))
        for strategy_id, frozen in parents.items()
    }
    units = {**parent_units, **refined_units}
    artifact = create_artifact("refined_strategy_set", {
        "state": ("REFINEMENT_COMPLETE" if refined_units else "REFINEMENT_NO_CHANGE"),
        "rounds_requested": rounds_requested,
        "rounds_completed": len(round_records),
        "validation_used_during_refinement": (not request.refinement_judgment_dates) and any(
            branch["judgment"] for record in round_records for branch in record["branches"]),
        "refinement_judgment_dates": list(map(str, request.refinement_judgment_dates)),
        "refinement_beam": [int(request.refinement_beam), int(request.refinement_beam_rounds)],
        "populations": list(populations),
        "parent_strategy_count": len(parents),
        "refined_candidate_count": len(refined_units),
        "parent_retained_count": len(parent_units),
        "selection_policy": (
            "KEEP_EVERY_PARENT_AND_EXECUTABLE_PROPOSAL__"
            f"BEST_VALIDATION_NET_WITH_AT_LEAST_{REFINEMENT_MIN_FILLS}_DISCOVERY_FILLS_CONTINUES_NEXT_ROUND__"
            "NO_PARENT_IMPROVEMENT_OR_DECISION_FLOOR"),
        "catalog_identity": {
            "catalog_sha256": catalog_context["catalog_sha256"],
            "catalog_policy_sha256": catalog_context["catalog_policy_sha256"],
        },
        "rounds": round_records,
        "units": units,
    }, parents={
        "research_context": context_id,
        "knowledge_strategy_set": strategy_set_id,
        "direct_net_discovery_set": discovery_id,
    })
    write_artifact(stage_root / "refinement_artifact.json", artifact)
    return artifact


@journal.record_run
def run(request: FreeResearchRequest, output: Path, *, runner: Runner | None = None,
        replay: Replay = replay_variant, root: Path = TICK_ROOT) -> dict[str, Any]:
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    def progress(state, **details):
        import os
        write_json(output / "status.json", {"state": state, "pid": os.getpid(), "updated_at": now_utc(), **details})
        journal.record("stage", state=state, details=details)
        print(now_utc(), state, details, flush=True)
    if type(request.observation_rounds) is not int or request.observation_rounds < 0:
        raise ValueError("observation_rounds는 0 이상의 정수다")
    if (request.market_discovery or request.observation_rounds) and request.strategy_source is not None:
        raise ValueError("--market-discovery는 Agent가 가설을 생성할 때만 사용한다")
    if request.strategy_source is None and int(request.strategy_count) < 1:
        raise ValueError("strategy_count는 1 이상이어야 한다")
    if request.variants_per_hypothesis is not None and request.variants_per_hypothesis not in (2, 3, 4):
        raise ValueError("variants_per_hypothesis는 2, 3, 4 중 하나여야 한다")
    if int(request.trials_per_strategy) < 1:
        raise ValueError("trials_per_strategy는 1 이상이어야 한다")
    if int(request.refinement_trials_per_strategy) < 1:
        raise ValueError("refinement_trials_per_strategy는 1 이상이어야 한다")
    for name in ("spread_floor_bps", "spread_floor_ticks"):
        floors = [float(x) for x in getattr(request, name)]
        if any(x <= 0 for x in floors) or len(set(floors)) != len(floors):
            raise ValueError(f"{name}는 양수이고 중복이 없어야 한다")
    activity = [float(x) for x in request.activity_floor_per_minute]
    if any(x <= 0 for x in activity) or len(set(activity)) != len(activity):
        raise ValueError("activity_floor_per_minute는 양수이고 중복이 없어야 한다")
    if int(request.optuna_processes) < 1:
        raise ValueError("optuna_processes는 1 이상이어야 한다")
    if int(request.workers) < 1:
        raise ValueError("workers는 1 이상이어야 한다")
    if request.exit_search and request.portfolio_mode is None:
        raise ValueError("exit_search 는 계좌 체결 모듈에서만 된다 (portfolio_mode fixed 또는 compound)")
    if runner is None:
        # 기본 Runner 를 여기서 한 번 만든다. invoke 가 호출마다 새로 만들면
        # 타임아웃을 넘길 자리가 없다.
        runner = CodexAgentRunner(timeout_seconds=int(request.agent_timeout_seconds))
    stage_symbols = _stage_symbols(request)
    symbols = tuple(sorted(set().union(*map(set, stage_symbols.values()))))
    _validate_dates(request)
    _check_date_data(request, Path(root))
    _validate_refinement(request)
    runtime = runtime_identity()
    context = create_artifact("research_context", {
        "symbols": list(symbols),
        "symbols_by_date": request.symbols_by_date,
        "variants_per_hypothesis": request.variants_per_hypothesis,
        "stage_symbols": {
            name: {
                "symbols": list(values),
                "count": len(values),
                "sha256": sha256_json(list(values)),
            }
            for name, values in stage_symbols.items()
        },
        "discovery_dates": list(map(str, request.discovery_dates)),
        **({"market_discovery": True} if request.market_discovery or request.observation_rounds else {}),
        **({"observation_rounds": request.observation_rounds} if request.observation_rounds else {}),
        "validation_dates": list(map(str, request.validation_dates)),
        "final_dates": list(map(str, request.final_dates)),
        "memory": _memory_identity(request, output),
        # 어느 시장 설정으로 돌았는지. 이게 없으면 나중에 산출물만 보고 알 수 없다
        "market": {**market.identity(), "currency": refinement_agent.currency()},
        "constraints": [
            "DECISION_TIME_CAUSAL_INPUTS_ONLY",
            f"ACTUAL_BID_ASK_AND_EXPLICIT_{catalog.FEE_BPS:g}BPS",
            "DISJOINT_DISCOVERY_VALIDATION_FINAL_DATES",
            "REFINEMENT_FEEDBACK_USES_DISCOVERY_ONLY",
            "REFINEMENT_PARENT_SELECTION_USES_VALIDATION",
            "FULL_STRATEGY_FROZEN_BEFORE_FINAL",
            "LONG_ONLY",
            "CANONICAL_ENTRY_AND_DISCOVERY_SELECTED_EXIT",
        ],
        "search_space": ("ENTRY_CONDITION_AND_ITS_PARAMETERS_THEN_EXIT_CATALOG" if request.exit_search
                         else "ENTRY_CONDITION_AND_ITS_PARAMETERS_ONLY"),
        "agent": {
            "model": str(request.model), "effort": str(request.effort),
            "timeout_seconds": int(request.agent_timeout_seconds),
        },
        "optimizer": {
            "name": "OPTUNA",
            "save_discovery_equity": request.save_discovery_equity,
            "trials_per_strategy": int(request.trials_per_strategy),
            "spread_floor_bps": [float(x) for x in request.spread_floor_bps],
            "spread_floor_quantiles": [float(x) for x in request.spread_floor_quantiles],
            "spread_floor_ticks": [float(x) for x in request.spread_floor_ticks],
            "activity_floor_per_minute": [float(x) for x in request.activity_floor_per_minute],
            "processes": int(request.optuna_processes),
            "seed": int(request.optuna_seed),
            "objective": "DISCOVERY_NET_PNL_KRW",
            "execution_profile": _request_profile(request),
            "exit_search": ({"enabled": True, "catalog_schema": exits.EXIT_CATALOG_SCHEMA,
                             "cells": len(exits.exit_grid()) + 1, "dates": "DISCOVERY",
                             "objective": "DISCOVERY_NET_PNL_KRW", "children": "INHERIT_PARENT_EXIT"}
                            if request.exit_search else {"enabled": False}),
        },
        "refinement": {
            "rounds": int(request.refinement_rounds),
            "judgment_dates": list(request.refinement_judgment_dates),
            "beam": request.refinement_beam,
            "beam_rounds": request.refinement_beam_rounds,
            "max_rounds": MAX_REFINEMENT_ROUNDS,
            "max_proposals_per_branch": int(request.refinement_max_proposals),
            "trials_per_strategy": int(request.refinement_trials_per_strategy),
            "next_round_min_fills": REFINEMENT_MIN_FILLS,
            "populations": list(map(str, request.refinement_populations)),
            "parent_improvement_required": False,
            "decision_floor": None,
        },
        "runtime_identity": runtime,
    })
    write_artifact(output / "00_research_context.json", context)
    observations = None
    if request.market_discovery or request.observation_rounds:
        from ..market_discovery import discover, explore
        progress("MARKET_DISCOVERY")
        allowed = set(stage_symbols["discovery"])
        members = {str(date): allowed if request.symbols_by_date is None else
                   allowed.intersection(request.symbols_by_date[str(date)]) for date in request.discovery_dates}
        observations = (explore(members, Path(root), request, runner, output)
                        if request.observation_rounds else discover(members, Path(root)))
        write_json(output / "market_discovery.json", observations)
        journal.artifact_saved(output / "market_discovery.json")
    schemas = []
    if request.observation_rounds:
        progress("ALPHA_SCHEMA")
        schemas = alpha_schema.generate(observations, request, runner, output)
        observations = {**observations, "schemas": schemas}
    progress("HYPOTHESIS_GENERATION", hypotheses=request.strategy_count, variants=request.variants_per_hypothesis)

    raw, invocations = _load_or_generate(request, output, runner, observations=observations)
    raw_strategies = raw.get("strategies") if isinstance(raw, Mapping) else None
    if not isinstance(raw_strategies, list) and request.strategy_source is None:
        # 응답 JSON 의 바깥 객체가 깨져 안쪽 전략 하나만 해독된 적이 있다 (2026-10-26, 가설 6개 run 이
        # KS006 하나만 받고 죽었다). 한 번 다시 부른다
        progress("GENERATION_RETRY", reason="strategies 목록이 없다", keys=sorted(raw)[:8] if isinstance(raw, Mapping) else None)
        (Path(output) / "strategy_agent_response.json").unlink(missing_ok=True)
        raw, retried = _load_or_generate(request, output, runner, observations=observations)
        invocations = [*invocations, *retried]
        raw_strategies = raw.get("strategies") if isinstance(raw, Mapping) else None
    if not isinstance(raw_strategies, list):
        raise ValueError("Knowledge Strategy Agent 응답에 strategies 목록이 없다")
    strategies: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    seen: set[str] = set()
    expanded: list[Mapping[str, Any]] = []
    if schemas and len(raw_strategies) != len(schemas):
        raise ValueError("구조화 가설 수와 전략 가설 수가 다르다")

    def expand(item, schema):
        if schema:
            try:
                item = alpha_schema.bind(item, schema, observations)
            except ValueError as error:
                return [], [str(error)]
        return expand_hypothesis(item, expected_count=request.variants_per_hypothesis,
                                 require_state=request.strategy_source is None)

    for hypothesis_index, raw_hypothesis in enumerate(raw_strategies):
        if not isinstance(raw_hypothesis, Mapping):
            rejected.append({"strategy_id": None, "problems": ["strategy가 객체가 아니다"]})
            continue
        # 저장된 가설(--strategy-source)은 state 선언이 생기기 전 것일 수 있다. state 는 재생 진단이라
        # 없으면 그 진단만 빠진다. Agent 가 새로 만든 가설에는 그대로 요구한다.
        schema = schemas[hypothesis_index] if schemas else None
        variants, problems = expand(raw_hypothesis, schema)
        for attempt in range(2 if request.strategy_source is None else 0):
            if not problems:
                break
            progress("HYPOTHESIS_REPAIR", hypothesis_index=hypothesis_index, attempt=attempt + 1)
            repair_path = output / f"strategy_agent_repair_{hypothesis_index:02d}_{attempt + 1}.json"
            from ..agents import retrieval
            repair_access = _research_access(request, Path(output))
            prompt = (generation_prompt(1, max(1, int(request.trials_per_strategy) //
                      (max(1, len(request.spread_floor_bps)) * max(1, len(request.spread_floor_ticks)) * max(1, len(request.activity_floor_per_minute)))),
                      variants_per_hypothesis=request.variants_per_hypothesis,
                      order_latency_ms=request.order_latency_ms,
                      catalog_context=retrieval.compact_catalog(repair_access["catalog"]))
                      + retrieval.PROMPT_INSTRUCTIONS
                      + "\nRepair only this rejected hypothesis. Preserve its strategy_id and intended claims. "
                      "Return one hypothesis in strategies. Fix these execution errors:\n"
                      + json.dumps({"hypothesis": raw_hypothesis, "errors": problems}, ensure_ascii=False))
            if schema:
                prompt += alpha_schema.instructions([schema]) + json.dumps(observations["rounds"], ensure_ascii=False)
            record = {"original": raw_hypothesis, "errors": problems}
            try:
                response, invocation = invoke(runner, role="knowledge_strategy_repair", prompt=prompt,
                                              model=request.model, effort=request.effort,
                                              tool_context={"research": repair_access})
                invocations.append(invocation.as_dict())
                record.update(response=response, invocation=invocation.as_dict())
                repairs = response.get("strategies")
                if (not isinstance(repairs, list) or len(repairs) != 1
                        or not isinstance(repairs[0], Mapping)
                        or repairs[0].get("strategy_id") != raw_hypothesis.get("strategy_id")):
                    problems = ["수정 응답은 같은 strategy_id의 가설 하나여야 한다"]
                else:
                    raw_hypothesis = repairs[0]
                    variants, problems = expand(raw_hypothesis, schema)
            except AgentCallError as error:
                record["call_error"] = error.as_dict()
                problems = [*problems, f"가설 수정 Agent 호출 실패: {error.code}"]
            record["remaining_errors"] = problems
            write_json(repair_path, record)
        if problems:
            rejected.append({"strategy_id": str(raw_hypothesis.get("strategy_id") or "") or None,
                             "problems": problems})
            continue
        if request.spread_floor_bps:
            variants = [with_spread_floor(v, request.spread_floor_bps) for v in variants]
        if request.spread_floor_ticks:
            variants = [with_spread_floor_ticks(v, request.spread_floor_ticks) for v in variants]
        if request.spread_floor_quantiles:
            variants = [with_spread_quantile(v, request.spread_floor_quantiles) for v in variants]
        if request.activity_floor_per_minute:
            variants = [with_activity_floor(v, request.activity_floor_per_minute) for v in variants]
        if schema:
            for variant in variants:
                variant["schema_id"] = schema["schema_id"]
                variant["observed_pattern"] = schema["observed_pattern"]
        expanded.extend(variants)
    for raw_strategy in expanded:
        strategy, problems = validate_strategy(raw_strategy)
        strategy_id = str(raw_strategy.get("strategy_id") or "")
        if strategy is not None and _grid_size(strategy) > int(request.trials_per_strategy):
            problems = [*problems, f"파라미터 격자가 {_grid_size(strategy)}칸이라 전수 탐색 한도 "
                                   f"{request.trials_per_strategy}칸을 넘는다. values를 줄여라"]
            strategy = None
        if strategy_id in seen:
            problems = [*problems, f"strategy_id가 중복됐다: {strategy_id}"]
            strategy = None
        if strategy is None:
            rejected.append({"strategy_id": strategy_id or None, "problems": problems})
            continue
        if schemas:
            strategy["schema_id"] = raw_strategy["schema_id"]
            strategy["observed_pattern"] = raw_strategy["observed_pattern"]
        seen.add(strategy_id)
        strategies.append(strategy)
    combining = [s for s in strategies
                 if catalog.expression_ops(s["entry_expression"]) & (
                     catalog.CLAIM_OPS - {"primitive", "raw", "level_aggregate"})]
    strategy_set = create_artifact("knowledge_strategy_set", {
        "state": "STRATEGIES_READY" if strategies else "NO_EXECUTABLE_STRATEGY",
        # 카탈로그에 없는 관측을 스스로 만든 비율. 26개 연산자 중 실제로 쓰는 것이
        # 몇 개인지를 캠페인마다 재려고 남긴다.
        "combined_observation_count": len(combining),
        "spread_floor": ({"bps": [float(x) for x in request.spread_floor_bps],
                          "ratio": spread_floor_grid(request.spread_floor_bps),
                          "round_trip_cost_bps": float(catalog.FEE_BPS)}
                         if request.spread_floor_bps else None),
        "spread_floor_ticks": ({"ticks": [float(x) for x in request.spread_floor_ticks],
                                "feature": SPREAD_TICKS_FEATURE}
                               if request.spread_floor_ticks else None),
        "activity_floor": ({"per_minute": [float(x) for x in request.activity_floor_per_minute],
                            "feature": ACTIVITY_FLOOR_FEATURE}
                           if request.activity_floor_per_minute else None),
        "hypothesis_count": len({str(s.get("hypothesis_id") or s["strategy_id"])
                                 for s in strategies}),
        "requested_hypothesis_count": int(request.strategy_count),
        "requested_variants_per_hypothesis": request.variants_per_hypothesis,
        "source": "AGENT_OWN_KNOWLEDGE" if request.strategy_source is None else "SAVED_JSON",
        "strategies": strategies,
        "rejected": rejected,
        "agent_invocations": invocations,
    }, parents={"research_context": context["artifact_id"]})
    for strategy in strategies:
        journal.record("strategy_recorded", strategy_id=str(strategy["strategy_id"]), strategy=strategy,
                       features=sorted(_feature_names(strategy.get("entry_expression") or {})),
                       call_ids=[item["call_id"] for item in invocations if item.get("call_id") and any(
                           str(strategy["strategy_id"]) == identity or str(strategy["strategy_id"]).startswith(identity + "__")
                           for identity in item.get("strategy_ids", []))])
    write_artifact(output / "01_knowledge_strategies.json", strategy_set)

    if request.variants_per_hypothesis is not None:
        expected = request.strategy_count * request.variants_per_hypothesis
        if len(raw_strategies) != request.strategy_count or rejected or len(strategies) != expected:
            progress("GENERATION_PARTIAL", requested=expected, valid=len(strategies), rejected=rejected)

    discovery_units: dict[str, Any] = {}
    discovery_frozen_units: dict[str, Any] = {}
    # unit 하나는 자기 칸을 이미 병렬로 돈다. `unit_concurrency` 는 unit 자체를 겹치는 것이고
    # 시도 횟수 N 은 바뀌지 않는다 — 같은 칸을 더 빨리 도는 것뿐이다.
    concurrency = _unit_concurrency(request, replay)
    # 가설이 청산을 고르면 그 청산 위에서 진입을 찾는다. 안 고르면 요청의 프로필 그대로
    outcomes = _run_units(
        [(str(strategy["strategy_id"]),
          partial(_optimize_strategy, strategy, request, stage_symbols["discovery"], output,
                  replay, Path(root), runtime,
                  save_equity=request.save_discovery_equity,
                  execution_profile=(exits.apply_exit_choice(_request_profile(request),
                                                             refinement_agent.exit_choice(strategy["exit"]))
                                     if strategy.get("exit") else None)))
         for strategy in strategies],
        concurrency=concurrency,
        announce=lambda name, index, total: progress(
            "DISCOVERY_RUNNING", strategy_id=name, completed=index, total=total,
            unit_concurrency=concurrency))
    for strategy_id, (discovery_unit, frozen) in outcomes.items():
        discovery_units[strategy_id] = discovery_unit
        if frozen is not None:
            discovery_frozen_units[strategy_id] = frozen
    discovery = create_artifact("direct_net_discovery_set", {
        "state": "DISCOVERY_COMPLETE", "units": discovery_units,
    }, parents={"research_context": context["artifact_id"],
                "knowledge_strategy_set": strategy_set["artifact_id"]})
    for identity, frozen in discovery_frozen_units.items():
        _record_evaluation(identity, frozen, "02_discovery", request.discovery_dates,
                           frozen.get("discovery_summary") or {})
    write_artifact(output / "02_discovery" / "discovery_artifact.json", discovery)

    exit_search_set = None
    if request.exit_search and discovery_frozen_units:
        exit_units: dict[str, Any] = {}
        for strategy_id, frozen in list(discovery_frozen_units.items()):
            progress("EXIT_SEARCH_RUNNING", strategy_id=strategy_id, completed=len(exit_units),
                     total=len(discovery_frozen_units))
            exit_units[strategy_id], discovery_frozen_units[strategy_id] = _search_exit(
                frozen, request, stage_symbols["discovery"], output, replay, Path(root))
            chosen = discovery_frozen_units[strategy_id]
            _record_evaluation(strategy_id, chosen, "02_exit_search", request.discovery_dates,
                               chosen["discovery_summary"])
        exit_search_set = create_artifact("exit_search_set", {
            "state": "EXIT_SEARCH_COMPLETE", "catalog_schema": exits.EXIT_CATALOG_SCHEMA, "units": exit_units,
        }, parents={"research_context": context["artifact_id"],
                    "direct_net_discovery_set": discovery["artifact_id"]})
        write_artifact(output / "02_discovery" / "exit_search_artifact.json", exit_search_set)

    progress("REFINEMENT_RUNNING", parents=len(discovery_frozen_units))
    validation_cache = {}
    refinement = _run_refinement(
        request,
        output,
        symbols=stage_symbols["discovery"],
        parents=discovery_frozen_units,
        context_id=context["artifact_id"],
        strategy_set_id=strategy_set["artifact_id"],
        discovery_id=discovery["artifact_id"],
        runner=runner,
        replay=replay,
        root=Path(root),
        runtime=runtime,
        judgment_symbols=stage_symbols["judgment" if request.refinement_judgment_dates else "validation"],
        validation_cache=validation_cache,
    )
    frozen_units = refinement["payload"]["units"]
    frozen_set = create_artifact("frozen_strategy_set", {
        "state": "STRATEGIES_FROZEN" if frozen_units else "NO_STRATEGY_TO_FREEZE",
        "frozen_before_validation": not refinement["payload"]["validation_used_during_refinement"],
        "frozen_before_final": True,
        "units": frozen_units,
    }, parents={"research_context": context["artifact_id"],
                "knowledge_strategy_set": strategy_set["artifact_id"],
                "direct_net_discovery_set": discovery["artifact_id"],
                **({"exit_search_set": exit_search_set["artifact_id"]} if exit_search_set else {}),
                "refined_strategy_set": refinement["artifact_id"]})
    write_artifact(output / "04_frozen_strategies.json", frozen_set)

    progress("VALIDATION_RUNNING", strategies=len(frozen_units))
    validation_units = replay_stage(
        frozen_units, stage_symbols["validation"], request.validation_dates,
        output / "05_validation", int(request.workers), Path(root), replay=replay,
        validation_cache=validation_cache)
    validation = create_artifact("validation_replay_set", {
        "state": "VALIDATION_COMPLETE", "units": validation_units,
        "strategy_changed": False,
    }, parents={"research_context": context["artifact_id"],
                "frozen_strategy_set": frozen_set["artifact_id"]})
    write_artifact(output / "05_validation" / "validation_artifact.json", validation)

    # Final opens every frozen strategy. Validation results do not select, repair, or mutate it.
    progress("OOS_RUNNING", strategies=len(frozen_units))
    final_units = replay_stage(
        frozen_units, stage_symbols["final"], request.final_dates,
        output / "06_final", int(request.workers), Path(root), replay=replay)
    final = create_artifact("final_replay_set", {
        "state": "FINAL_COMPLETE", "units": final_units,
        "strategy_changed_after_freeze": False,
        "validation_used_for_selection": False,
        "selection_scope": "FINAL_EVALUATION_SET",
        "validation_used_during_refinement": refinement["payload"]["validation_used_during_refinement"],
    }, parents={"research_context": context["artifact_id"],
                "frozen_strategy_set": frozen_set["artifact_id"],
                "validation_replay_set": validation["artifact_id"]})
    write_artifact(output / "06_final" / "final_artifact.json", final)
    # 이 run 의 동결 unit 과 Validation 결과를 메모리에 덧붙인다. 다음 run 의 Agent 가 읽는다. 항상.
    memory_file = _memory_path(request, output)
    agent_memory.update(memory_file, agent_memory.entries_from(
        output.name, frozen_units, validation_units, root=output, currency=refinement_agent.currency()))
    state = "FINAL_COMPLETE" if frozen_units else "NO_EXECUTABLE_STRATEGY"
    final_accounts = account_counts(final_units)
    run_artifact = create_artifact("free_research_run", {
        "final_accounts": final_accounts,
        "state": state,
        "created_at": now_utc(),
        "strategy_count": len(strategies),
        "discovery_frozen_strategy_count": len(discovery_frozen_units),
        "refined_strategy_count": int(refinement["payload"]["refined_candidate_count"]),
        "frozen_strategy_count": len(frozen_units),
        "rejected_strategy_count": len(rejected),
        "artifacts": {
            "research_context": context["artifact_id"],
            "knowledge_strategy_set": strategy_set["artifact_id"],
            "direct_net_discovery_set": discovery["artifact_id"],
            **({"exit_search_set": exit_search_set["artifact_id"]} if exit_search_set else {}),
            "refined_strategy_set": refinement["artifact_id"],
            "frozen_strategy_set": frozen_set["artifact_id"],
            "validation_replay_set": validation["artifact_id"],
            "final_replay_set": final["artifact_id"],
        },
    }, parents={
        "research_context": context["artifact_id"],
        "knowledge_strategy_set": strategy_set["artifact_id"],
        "direct_net_discovery_set": discovery["artifact_id"],
        **({"exit_search_set": exit_search_set["artifact_id"]} if exit_search_set else {}),
        "refined_strategy_set": refinement["artifact_id"],
        "frozen_strategy_set": frozen_set["artifact_id"],
        "validation_replay_set": validation["artifact_id"],
        "final_replay_set": final["artifact_id"],
    })
    write_artifact(output / "research_run.json", run_artifact)
    return {"state": state, "final_accounts": final_accounts, "artifacts": run_artifact["payload"]["artifacts"],
            "run": run_artifact, "refinement": refinement,
            "validation": validation, "final": final}
