from __future__ import annotations

import copy
import importlib.metadata
import itertools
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
import pandas as pd
from optuna.storages import JournalStorage
from optuna.storages.journal import JournalFileBackend
from optuna.trial import TrialState

from .. import (canonical as K, catalog, contract, ledger, market,
                path_alignment as PA, profit_target as PT)
from ..agents import refinement as refinement_agent, runtime as agent_runtime
from .. import memory as agent_memory
from .. import exits
from ..agents.runtime import (AGENT_TIMEOUT_SECONDS, MODEL, REASONING_EFFORT,
                              AgentCallError, APIAgentRunner, Runner, invoke)
from ..config import (REFINEMENT_MIN_FILLS, REPO, TICK_ROOT, clean, git_snapshot, now_utc, read_json,
                      sha256_file, sha256_json, write_json)
from ..contracts.artifacts import create_artifact, write_artifact
from ..modules import backtest as backtest_module
from ..modules import refinement as refinement_module


PARAMETER_KINDS = ("rolling_quantile", "literal")
UNRESOLVED = catalog.UNRESOLVED_PREFIX
REFINEMENT_POPULATIONS = ("ALL_DECISIONS", "FILLED_ONLY")
MAX_REFINEMENT_ROUNDS = 10



RUNTIME_SOURCE_FILES = (
    "framework/FeatureProfile/ExtractLabel/__init__.py",
    "framework/FeatureProfile/ExtractLabel/extract.py",
    "framework/FeatureProfile/ExtractLabel/quality.py",
    "framework/__init__.py",
    "framework/__main__.py",
    "framework/market.py",
    "framework/memory.py",
    "framework/agents/__init__.py",
    "framework/agents/loss_ledger.py",
    "framework/agents/price_path.py",
    "framework/agents/refinement.py",
    "framework/agents/runtime.py",
    "framework/calibration.py",
    "framework/canonical.py",
    "framework/capability.py",
    "framework/catalog.py",
    "framework/config.py",
    "framework/contract.py",
    "framework/contracts/__init__.py",
    "framework/contracts/artifacts.py",
    "framework/data.py",
    "framework/diagnose.py",
    "framework/evidence.py",
    "framework/executable.py",
    "framework/execution_profile.py",
    "framework/portfolio.py",
    "framework/exits.py",
    "framework/featureprofile.py",
    "framework/fill.py",
    "framework/hypothesis.py",
    "framework/implementation.py",
    "framework/joint.py",
    "framework/ledger.py",
    "framework/mechanism_graph.py",
    "framework/metrics.py",
    "framework/modules/__init__.py",
    "framework/modules/backtest.py",
    "framework/modules/common_stock_cache.py",
    "framework/modules/discovery_loss.py",
    "framework/modules/evidence.py",
    "framework/modules/evidence_cache.py",
    "framework/modules/execution_anchor.py",
    "framework/modules/profile.py",
    "framework/modules/refinement.py",
    "framework/outcome.py",
    "framework/path_alignment.py",
    "framework/profit.py",
    "framework/profit_target.py",
    "framework/sample_condition.py",
    "framework/stages/__init__.py",
    "framework/stages/evidence_stage.py",
    "framework/universe.py",
    "framework/workflows/__init__.py",
    "framework/workflows/free_research.py",
    "framework/workflows/us_profile.py",
    "run_research.py",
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
        for name in ("numpy", "optuna", "pandas", "pyarrow", "openai")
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


    execution_profile: Mapping[str, Any] | None = None
    strategy_count: int = 8
    select_on_validation: bool = False
    variants_per_hypothesis: int | None = None
    symbols_by_date: dict[str, tuple[str, ...]] | None = None
    model: str = MODEL
    effort: str = REASONING_EFFORT
    agent_timeout_seconds: int = AGENT_TIMEOUT_SECONDS
    workers: int = 8
    trials_per_strategy: int = 50
    optuna_processes: int = 4





    unit_concurrency: int = 1
    optuna_seed: int = 1729
    refinement_rounds: int = 1
    refinement_max_proposals: int = 3

    refinement_trials_per_strategy: int = 200
    refinement_populations: tuple[str, ...] = REFINEMENT_POPULATIONS

    spread_floor_bps: tuple[float, ...] = SPREAD_FLOOR_DEFAULT_BPS
    spread_floor_quantiles: tuple[float, ...] = ()
    spread_floor_ticks: tuple[float, ...] = SPREAD_FLOOR_DEFAULT_TICKS
    activity_floor_per_minute: tuple[float, ...] = ()


    memory_path: str | None = None


    memory_past_only: bool = False
    portfolio_mode: str | None = "fixed"

    exit_profile: str = "trailing900"



    max_open_orders: int | None = 10

    close_guard: bool = True


    exit_search: bool = True


Replay = Callable[[Mapping[str, Any], Sequence[str], Sequence[str], Path, int, Path], dict[str, Any]]


def _normalise_symbols(values: Sequence[str]) -> tuple[str, ...]:


    symbols = tuple(dict.fromkeys(
        str(value).zfill(6) if str(value).isdigit() else str(value) for value in values))
    if not symbols:
        raise ValueError("research contains symbol At least one is required")
    return symbols


def _stage_symbols(request: FreeResearchRequest) -> dict[str, tuple[str, ...]]:
    base = _normalise_symbols(request.symbols)
    return {
        "discovery": _normalise_symbols(request.discovery_symbols or base),
        "validation": _normalise_symbols(request.validation_symbols or base),
        "final": _normalise_symbols(request.final_symbols or base),
    }


def _check_date_data(request: FreeResearchRequest, root: Path) -> None:
    
    import glob as _glob
    symbols = [str(s) for s in request.symbols]
    for name, dates in (("discovery", request.discovery_dates),
                        ("validation", request.validation_dates), ("final", request.final_dates)):
        for date in map(str, dates):
            symbols = list(request.symbols_by_date[date]) if request.symbols_by_date is not None else [str(s) for s in request.symbols]
            folder = Path(root) / date
            if not folder.is_dir():
                continue
            files = [Path(f).name for f in _glob.glob(str(folder / "*.parquet"))]
            fake = [f for f in files if "synthesized" in f]
            if fake:
                raise ValueError(f"{name} date {date} is synthetic data: {fake[:3]}")
            found = sum(1 for s in symbols if _glob.glob(str(folder / f"{s}_*.parquet")))
            if symbols and found < 0.9 * len(symbols):
                raise ValueError(f"{name} date {date} stock files {found}/{len(symbols)} only")


def _validate_dates(request: FreeResearchRequest) -> None:
    blocks = {
        "discovery": set(map(str, request.discovery_dates)),
        "validation": set(map(str, request.validation_dates)),
        "final": set(map(str, request.final_dates)),
    }
    for name, dates in blocks.items():
        if not dates:
            raise ValueError(f"{name} Dates are empty")
        invalid = sorted(value for value in dates if len(value) != 8 or not value.isdigit())
        if invalid:
            raise ValueError(f"{name} dates must use YYYYMMDD: {invalid}")
    names = tuple(blocks)
    for index, left in enumerate(names):
        for right in names[index + 1:]:
            shared = sorted(blocks[left] & blocks[right])
            if shared:
                raise ValueError(f"{left} and {right} Dates overlap: {shared}")
    if max(blocks["discovery"]) >= min(blocks["validation"]):
        raise ValueError("Discovery Dates must be Validation Must precede the dates")
    if max(blocks["validation"]) >= min(blocks["final"]):
        raise ValueError("Validation Dates must be Final Must precede the dates")


def _validate_refinement(request: FreeResearchRequest) -> None:
    rounds = int(request.refinement_rounds)
    if rounds < 0 or rounds > MAX_REFINEMENT_ROUNDS:
        raise ValueError(f"refinement_rounds must be in 0..{MAX_REFINEMENT_ROUNDS}")
    if int(request.refinement_max_proposals) < 1:
        raise ValueError("refinement_max_proposals must be at least 1")
    populations = tuple(dict.fromkeys(map(str, request.refinement_populations)))
    if not populations:
        raise ValueError("refinement_populations is empty")
    unknown = sorted(set(populations) - set(REFINEMENT_POPULATIONS))
    if unknown:
        raise ValueError(f"unsupported refinement population: {unknown}")


def _catalog_for_agent() -> dict[str, Any]:
    
    return catalog.agent_vocabulary(policy=catalog.agent_causal_policy(),
                                    visibility="grounding_visible")


def _unit_concurrency(request: "FreeResearchRequest", replay: Replay) -> int:
    
    requested = max(1, int(getattr(request, "unit_concurrency", 1) or 1))
    if requested == 1 or replay is not replay_variant:
        return 1
    return requested


def _run_units(specs: Sequence[tuple[str, Callable[[], Any]]], *, concurrency: int,
               announce: Callable[[str, int, int], None] | None = None) -> dict[str, Any]:
    
    results: dict[str, Any] = {}
    if concurrency <= 1 or len(specs) <= 1:
        for index, (name, call) in enumerate(specs):
            if announce is not None:
                announce(name, index, len(specs))
            results[name] = call()
        return results
    import multiprocessing as mp

    if "fork" not in mp.get_all_start_methods():
        raise RuntimeError("unit Parallel execution requires fork a supported environment")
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
    
    return max(1, len(request.activity_floor_per_minute))


def generation_prompt(strategy_count: int, grid_cap: int = 50, memory_text: str = "",
                      variants_per_hypothesis: int | None = None) -> str:
    variant_count = (str(variants_per_hypothesis) if variants_per_hypothesis is not None
                     else f"{MIN_VARIANTS_PER_HYPOTHESIS} or {MAX_VARIANTS_PER_HYPOTHESIS}")
    outcomes = ("You receive a memory of earlier runs (below) and nothing else about outcomes: no\n"
                "PROFIT/LOSS labels, no Evidence, no successful candidates." if memory_text else
                "You receive no market outcomes, PROFIT/LOSS labels, Evidence, prior\n"
                "results, or successful candidates.")
    memory_block = agent_memory.prompt_block(memory_text)
    cite = ("Do not cite evidence other than the memory of earlier runs below." if memory_text
            else "Do not cite evidence.")
    claim_ops = " ".join(sorted(catalog.CLAIM_OPS - {"primitive", "raw", "level_aggregate"}))
    schema = {
        "strategies": [{
            "strategy_id": "KS001",
            "title": "short title",
            "rationale": "your market knowledge; the memory of earlier runs may be cited as evidence, never as proof",
            "claims": [{
                "claim_id": "C1",
                "text": "one atomic observable claim, no interpretation, no prediction",
                "feature": "catalog_feature",
                "state": {
                    "expression": {"op": "raw", "field": "buy_volume"},
                    "direction": "high | low",
                },
            }],
            "path_prediction": {name: " | ".join(values)
                                for name, values in PA.FIELDS.items()},
            "priority": ["catalog_feature"],
            "variants": [{
                "variant_id": "D1",
                "representation": " | ".join(catalog.REPRESENTATIONS),
                "claim_ids": ["C1"],
                "entry_expression": {
                    "op": "compare",
                    "input": {"op": "primitive", "primitive_id": "catalog_feature"},
                    "comparator": ">",
                    "value": "UNRESOLVED:parameter_name",
                    "claim_ids": ["C1"],
                },
                "parameters": [{
                    "name": "parameter_name",
                    "kind": "rolling_quantile or literal",
                    "values": [0.5, 0.7, 0.9],
                }],
            }],
        }]
    }
    raw_inputs = {
        "book arrays — every use must carry \"level\": 1..10, e.g. {\"op\": \"raw\", \"field\": \"bid_qty\", \"level\": 1}; "
        "a book field without level is rejected": ["bid_price", "ask_price", "bid_qty", "ask_qty"],
        "current tick scalars": [
            "time_s", "local_time", "buy_volume", "sell_volume",
            "buy_max_price", "sell_min_price",
        ],
    }
    return f"""Create {int(strategy_count)} materially different LONG tick-trading entry conditions
from your own market knowledge. {outcomes} Compose any causal expression from raw inputs, convenience
features, and the operators below.

Optuna searches only the entry condition and its parameters on Discovery net PnL. LONG side,
decision timing, order handling, entry execution, stop, trailing exit, holding time, fill model, and
{catalog.FEE_BPS:g} bps cost are fixed by the canonical backtest and cannot appear in your JSON. The selected entry
condition is frozen and replayed unchanged on Validation and Final dates. Do not simplify ideas to
satisfy a mechanism story. {cite} Return JSON only.

A raw threshold on a feature means the same must be numeric right for every symbol, and symbols
differ by orders of magnitude. The operator list below is the whole vocabulary — the schema example
shows the smallest possible expression, not a preferred one.

Each feature carries `observed` (its actual min/max/p1/p99) and `threshold_policy` (which kinds of
threshold it accepts, and what to use instead when it accepts none). Read both before writing any
number. A feature whose `threshold_policy.allowed` contains `execution_only`, `derived_duplicate`
or `derived_input_only` cannot be the direct target of a comparison — use the named alternative,
or use it as material inside a ratio or difference.

{memory_block}# Claims and variants

Split each hypothesis into atomic `claims` before writing any expression. One claim states one
observable thing. A claim is not an interpretation and not a prediction — "aggressive selling is
sustained" is a claim, "sellers are exhausted" is not.

A claim's `feature` is either a catalog name, or an expression that combines catalog features into
one quantity the catalog does not already hold. Combining is how you observe something the 36
features cannot say on their own:

  {{"op": "ratio", "numerator": {{"op": "primitive", "primitive_id": "bid_depth_total_5"}},
    "denominator": {{"op": "primitive", "primitive_id": "ask_depth_total_5"}},
    "zero_policy": "nan"}}
  {{"op": "subtract", "left": {{"op": "primitive", "primitive_id": "book_slope_bid"}},
    "right": {{"op": "primitive", "primitive_id": "book_slope_ask"}}}}

These two are shapes, not recommendations — the operators you combine with and the features you
combine are yours to choose. Only same-instant operators are allowed here ({claim_ops}); time
operators and comparisons belong to variants, and a claim is a quantity, not a condition.

Any value you derive has no `observed` range, so it must be cut with a `rolling_quantile`
parameter, never a literal number. This holds for every derivation, not only for combining — a
`difference`, a `ratio`, a `rolling_mean` all leave the catalog's measured range behind. A raw
catalog feature compared directly may take a literal, and so may anything wrapped in
`rolling_zscore`: that operator reports standard deviations, which mean the same thing on every
symbol, so `z > 0.5` is a real condition. That is also the point of
deriving: a literal has to be right for every symbol at once, and a rolling quantile does not.

Then write `variants`: the same hypothesis expressed in genuinely different observable forms.

  LEVEL              a state right now, no temporal operator. Each claim gets its own cut,
                     joined with `all` — every cut must pass
  PRE_ANCHOR_CHANGE  a change against a fixed lag, uses `difference`
  PERSISTENCE        holds over a window, uses `persistence`
  SEQUENCE           one thing after another, uses `sequence`
  COMPOSITE          the claims merged into ONE quantity, cut once. Not several conditions
                     joined — that is LEVEL. Here a surplus in one claim can pay for a
                     shortfall in another:
                       LEVEL      all[ A > a , B < b ]   both must hold
                       COMPOSITE  A - B > c              they trade off

Each variant declares which claims it rests on. **Its expression may only use features named by
those claims** — that is checked mechanically, and so is the match between the declared
representation and the operators actually used. Two variants must not share a representation:
renaming an expression is not a variant.

Inside `entry_expression`, put `claim_ids` on the boolean node that implements each claim — the
`compare` of a LEVEL cut, the `persistence` or `sequence` node of a temporal form, the single cut
of a COMPOSITE carrying every merged claim. This is your own statement of where each claim lives in
the formula. Every claim the variant cites must be tagged on at least one node, a tag may only name
cited claims, and a tagged node may only use features of the claims it names. Later the
reconstructed signal is compared tick by tick against exactly these nodes.

Each claim also carries a `state`: the raw market quantity that must look a certain way when the
claim holds, and its `direction` (`high` or `low`). Build `state.expression` from `raw` inputs and
the operators only — never a catalog feature, since a feature the formula itself uses would make
the check circular. Book fields (`bid_price`, `ask_price`, `bid_qty`, `ask_qty`) always take
`"level": 1..10`; tick scalars (`buy_volume`, `sell_volume`, ...) take none. Put the claim's own
horizon into the expression (a 20-tick claim uses a 20-tick window). At replay the state is compared between signal-true and signal-false ticks; a claim whose
state moves the wrong way is flagged, not rejected.

Write exactly {variant_count} variants per hypothesis — not one.
A hypothesis with a single form cannot be told apart from its encoding: when it loses you cannot say
whether the idea was wrong or only the way you wrote it.

`path_prediction` sits at the hypothesis level and is shared by every variant of it. It is a claim
about what the market does, not about how you wrote the expression. If two forms of the same
hypothesis would predict different ledgers, they are different hypotheses.

Every threshold that should be searched must be `UNRESOLVED:<name>` and have one matching
parameters entry. `rolling_quantile` values must be in [0,1). `literal` values may also replace
window, lag, level, min_true, or other numeric positions, so entry structure itself can be searched.
All rolling operators use `time_basis: tick`; difference and sequence may also use `clock`.
The whole parameter grid is enumerated, so its size is the number of backtests this variant costs.
Keep the product of all `values` lengths at or below {grid_cap}. A variant above that is rejected.

`priority` names one or two catalog features whose larger value means a stronger signal for this
hypothesis. When the account has no free slot, signals are ranked by these (each scaled to its observed
p1..p99 range and averaged) and the weaker resting order is replaced. Rank by what says a filled order
will win, such as the book or depth imbalance your claims rest on, not by what only says it will fill.
While the average fill loses money, putting active names first (trade_rate_session) fills more losing
orders. Omit it to use the framework default ({catalog.DEFAULT_PRIORITY_FEATURES[0]}). It is not a formula.

Every strategy must also state what the execution ledger will look like if the idea is right.
That is `path_prediction`. It is not a profit forecast — it describes the trade path, and it is
checked mechanically against the ledger after the backtest runs.

The execution is a BID1 limit buy that exits by a fixed canonical rule. Six ledger quantities
describe that path. Three are about the trade itself, three compare filled decisions against the
ones that never filled.

  bid_move_bps        BID1 at exit vs BID1 at fill, averaged over fills. Direction and size:
                        NEGATIVE             the bid fell
                        NEUTRAL              exactly zero mean bid movement
                        POSITIVE_UNDER_COST  rose, but by no more than the {catalog.FEE_BPS:g} bps round trip
                        POSITIVE_OVER_COST   rose by more than the round trip
                      Saying OVER_COST is saying the idea pays on the bid side alone. Say it only
                      when you mean it — it is rare.
  fill_slippage_bps   BID1 at fill vs BID1 at post. NEGATIVE means the market fell while your
                      order rested — you were filled by someone selling into you.
  loss_kind           Among the losing fills, which failure dominates:
                        PERSISTENT_ADVERSE  never rose at all
                        ROSE_THEN_LOST      rose but gave it back or never cleared {catalog.FEE_BPS:g} bps
                        MIXED               neither dominates

  fill_rate                   fills / decisions. HIGH above 20%.
  fill_spread_selection       Spread where you filled vs spread where you did not.
                              MORE = your fills land in wider books than your misses.
  fill_opportunity_selection  How far price rose after your fills vs after your misses.
                              LESS = the ones you caught were the worse opportunities.

Every comparison uses a {PA.MOVE_DEAD_ZONE_BPS:g} bps tie band; inside it the answer is SAME.

There is no preferred answer and no answer is penalised. Capturing the spread is a legitimate
mechanism: a spread-capture idea should say bid_move NEUTRAL. A directional idea should say one of
the POSITIVE bands. On fill_spread_selection say what you actually expect — fills usually land in
narrower books than misses, so MORE is a real claim, not a default. Answer NEUTRAL or SAME only
where your idea genuinely makes no claim on that field — these values are recorded, not scored
against you.

State what your idea actually implies. A prediction the ledger contradicts is a useful result.
A prediction that could not have been wrong is not.

JSON schema example. The `entry_expression` here is the smallest expression the schema accepts,
shown to fix the JSON shape — not a template to follow:
{json.dumps(schema, ensure_ascii=False, indent=2)}

Raw causal inputs:
{json.dumps(raw_inputs, ensure_ascii=False, indent=2)}

Catalog features, operators and their rules:
{json.dumps(_catalog_for_agent(), ensure_ascii=False, indent=1)}
"""


def _walk(value: Any):
    yield value
    if isinstance(value, Mapping):
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)


def _placeholder_names(expression: Mapping[str, Any]) -> set[str]:
    return {
        value.removeprefix(UNRESOLVED)
        for value in _walk(expression)
        if isinstance(value, str) and value.startswith(UNRESOLVED)
    }


def _feature_names(expression: Mapping[str, Any]) -> set[str]:
    return {
        str(value["primitive_id"])
        for value in _walk(expression)
        if isinstance(value, Mapping) and value.get("op") == "primitive"
    }


def _threshold_targets(expression: Mapping[str, Any]) -> set[str]:
    
    out: set[str] = set()
    for node in _walk(expression):
        if not isinstance(node, Mapping) or node.get("op") not in {"compare", "crossover"}:
            continue
        target = node.get("input")
        if isinstance(target, Mapping) and target.get("op") == "primitive":
            out.add(str(target["primitive_id"]))
    return out


def _scale_free(target: Any) -> bool:
    
    if not isinstance(target, Mapping):
        return False
    op = target.get("op")
    if op == "rolling_zscore":
        return True
    if op in {"absolute", "negate"}:
        return _scale_free(target.get("input"))
    if op in {"add", "subtract"}:
        return _scale_free(target.get("left")) and _scale_free(target.get("right"))
    return False


def _derived_threshold_problems(expression: Mapping[str, Any],
                                kinds: Mapping[str, str]) -> list[str]:
    
    problems: list[str] = []
    for node in _walk(expression):
        if not isinstance(node, Mapping) or node.get("op") not in {"compare", "crossover"}:
            continue
        target = node.get("input")
        if not isinstance(target, Mapping):
            continue
        if _scale_free(target):
            continue
        derived = catalog.expression_ops(target) - {"primitive", "raw", "level_aggregate"}
        if not derived:
            continue
        cut = node.get("value") if node.get("op") == "compare" else node.get("threshold")
        name = (str(cut).removeprefix(catalog.UNRESOLVED_PREFIX)
                if isinstance(cut, str) and str(cut).startswith(catalog.UNRESOLVED_PREFIX)
                else None)
        if name is None or kinds.get(name) != "rolling_quantile":
            problems.append(
                f"{sorted(derived)} Applies a literal cutoff to a transformed value: {cut!r}. "
                "rolling_quantile Use a parameterized cutoff — Derived values lack an observed range")
    return problems


def _causal_problems(expression: Mapping[str, Any]) -> list[str]:
    problems: list[str] = []
    try:
        catalog.validate_expression(expression, allow_unresolved=True)
        inferred = catalog.infer_expression_type(expression, allow_unresolved=True)
        if inferred.value_type not in {"boolean", "event"}:
            problems.append("entry_expression result must return boolean/event")
    except (KeyError, TypeError, ValueError) as error:
        problems.append(f"entry_expression DSL error: {error}")
    for feature in sorted(_feature_names(expression)):
        try:
            resolved = catalog.resolve(feature)
        except (KeyError, ValueError):
            problems.append(f"Catalog absent from feature: {feature}")
            continue
        if resolved not in catalog.FEATURES:
            problems.append(f"Catalog absent from feature: {feature}")
            continue
        if not catalog.FEATURES[resolved].causal:
            problems.append(f"future feature cannot be used: {feature}")
    for feature in sorted(_threshold_targets(expression)):
        problem = catalog.condition_problem(feature)
        if problem:
            problems.append(problem)
    for node in _walk(expression):
        if not isinstance(node, Mapping):
            continue
        op = str(node.get("op") or "")
        if op == "difference" and float(node.get("lag", 0)) <= 0:
            problems.append("difference lag must be > 0")
        if op in {"rolling_zscore", "rolling_sum", "rolling_mean", "rolling_std",
                  "rolling_min", "rolling_max", "persistence"}:
            window = int(node.get("window", 0))
            if window < 1:
                problems.append(f"{op} window must be at least 1")
            minimum = int(node.get("min_observations", window))
            if minimum < 1 or minimum > window:
                problems.append(f"{op} min_observations must be in 1..window")
            if op == "persistence" and not 1 <= int(node.get("min_true", 0)) <= window:
                problems.append("persistence min_true must be in 1..window")
        if op == "sequence":
            minimum, maximum = float(node.get("min_lag", -1)), float(node.get("max_lag", -1))
            if minimum < 0 or maximum < minimum:
                problems.append("sequence lags must satisfy 0 <= min_lag <= max_lag")
    return problems






MIN_VARIANTS_PER_HYPOTHESIS = 2
MAX_VARIANTS_PER_HYPOTHESIS = 3


def _claim_problems(raw: Mapping[str, Any], *,
                    require_state: bool = True) -> tuple[dict[str, frozenset[str]], list[str]]:
    
    claims = raw.get("claims")
    if not isinstance(claims, list) or not claims:
        return {}, ["claims is empty. Split the hypothesis into atomic claims"]
    out: dict[str, frozenset[str]] = {}
    problems: list[str] = []
    for item in claims:
        if not isinstance(item, Mapping):
            problems.append("claim is not an object")
            continue
        claim_id = str(item.get("claim_id") or "").strip()
        text = str(item.get("text") or "").strip()
        if not claim_id or claim_id in out:
            problems.append(f"claim_id is missing or duplicated: {claim_id!r}")
            continue
        if not text:
            problems.append(f"{claim_id}.text is empty")
        names, trouble = _claim_features(claim_id, item.get("feature"))
        if trouble:
            problems.extend(trouble)
            continue
        if require_state or item.get("state") is not None:
            problems.extend(_state_problems(claim_id, item.get("state")))
        out[claim_id] = names
    return out, problems


STATE_DIRECTIONS = ("high", "low")


def _state_problems(claim_id: str, state: Any) -> list[str]:
    
    if not isinstance(state, Mapping):
        return [f"{claim_id}.state is missing or not an object"]
    problems: list[str] = []
    if str(state.get("direction")) not in STATE_DIRECTIONS:
        problems.append(f"{claim_id}.state.direction is {list(STATE_DIRECTIONS)} one of")
    expression = state.get("expression")
    if not isinstance(expression, Mapping):
        return [*problems, f"{claim_id}.state.expression is not an object"]
    if _feature_names(expression):
        problems.append(f"{claim_id}.state.expression is raw Use only these inputs. catalog feature is circular")
    try:
        info = catalog.infer_expression_type(expression)
        if info.value_type != "numeric":
            problems.append(f"{claim_id}.state.expression must be numeric: {info.value_type}")
    except catalog.ExpressionError as error:
        problems.append(f"{claim_id}.state.expression error: {error}")
    return problems


def _tagged_nodes(expression: Any) -> list[dict[str, Any]]:
    
    return [copy.deepcopy(node) for node in _walk(expression)
            if isinstance(node, Mapping) and node.get("claim_ids")]


def _claim_features(claim_id: str, feature: Any) -> tuple[frozenset[str], list[str]]:
    
    if isinstance(feature, str):
        name = feature.strip()
        try:
            resolved = catalog.resolve(name)
        except (KeyError, ValueError):
            return frozenset(), [f"{claim_id}.feature is Catalog is absent from: {name!r}"]
        if resolved not in catalog.FEATURES:
            return frozenset(), [f"{claim_id}.feature is Catalog is absent from: {name!r}"]
        return frozenset({resolved}), []
    if not isinstance(feature, Mapping):
        return frozenset(), [f"{claim_id}.feature is Catalog Neither a name nor a composed expression"]
    ops = catalog.expression_ops(feature)
    outside = sorted(ops - catalog.CLAIM_OPS)
    if outside:
        return frozenset(), [
            f"{claim_id}.feature Contains prohibited composition operators: {outside}. "
            f"claim A same-instant quantity. Temporal operators and comparisons belong to variant the other component"]
    try:
        catalog.validate_expression(feature, allow_unresolved=False)
        if catalog.infer_expression_type(feature, allow_unresolved=False).value_type != "numeric":
            return frozenset(), [f"{claim_id}.feature The composition is not a quantity"]
    except (KeyError, TypeError, ValueError) as error:
        return frozenset(), [f"{claim_id}.feature composition DSL error: {error}"]
    names: set[str] = set()
    for name in _feature_names(feature):
        try:
            resolved = catalog.resolve(name)
        except (KeyError, ValueError):
            return frozenset(), [f"{claim_id}.feature in the composition Catalog absent from feature: {name}"]
        if resolved not in catalog.FEATURES:
            return frozenset(), [f"{claim_id}.feature in the composition Catalog absent from feature: {name}"]
        if not catalog.FEATURES[resolved].causal:
            return frozenset(), [f"{claim_id}.feature future information in the composition feature: {resolved}"]
        names.add(resolved)
    if not names:
        return frozenset(), [f"{claim_id}.feature composition feature uses none"]
    return frozenset(names), []


def _variant_problems(raw: Mapping[str, Any], claims: Mapping[str, str],
                      expected_count: int | None = None) -> list[str]:
    
    variants = raw.get("variants")
    if not isinstance(variants, list) or not variants:
        return ["variants is empty"]
    problems: list[str] = []
    if expected_count is not None and len(variants) != expected_count:
        problems.append(f"variant exactly {expected_count} must have this count: {len(variants)} items")
    elif expected_count is None and not MIN_VARIANTS_PER_HYPOTHESIS <= len(variants) <= MAX_VARIANTS_PER_HYPOTHESIS:
        problems.append(f"variant must be {MIN_VARIANTS_PER_HYPOTHESIS} at least this many "
                        f"{MAX_VARIANTS_PER_HYPOTHESIS} at most this many: {len(variants)} items")
    seen_ids: set[str] = set()
    seen_representations: set[str] = set()
    for item in variants:
        if not isinstance(item, Mapping):
            problems.append("variant is not an object")
            continue
        vid = str(item.get("variant_id") or "").strip()
        label = f"variant[{vid or '?'}]"
        if not vid or vid in seen_ids:
            problems.append(f"variant_id is missing or duplicated: {vid!r}")
            continue
        seen_ids.add(vid)
        representation = str(item.get("representation") or "")
        if representation not in catalog.REPRESENTATIONS:
            problems.append(f"{label}.representation is outside the allowed values: {representation!r}")
        elif representation in seen_representations:
            problems.append(
                f"{label}.representation another variant matches: {representation}. "
                "Must be different representations of the same hypothesis")
        else:
            seen_representations.add(representation)
        expression = item.get("entry_expression")
        if not isinstance(expression, Mapping):
            problems.append(f"{label}.entry_expression is not an object")
            continue
        if (representation in catalog.REPRESENTATIONS
                and not catalog.representation_matches(representation, expression)):
            problems.append(
                f"{label} this {representation} Declared representation does not match the expression: "
                f"{sorted(catalog.expression_ops(expression))}")
        cited = [str(c) for c in (item.get("claim_ids") or [])]
        missing = sorted(set(cited) - set(claims))
        if not cited:
            problems.append(f"{label}.claim_ids is empty")
        elif missing:
            problems.append(f"{label}.claim_ids without claim refers to: {missing}")

        allowed = {name for c in cited if c in claims for name in claims[c]}
        used = {catalog.resolve(name) for name in _feature_names(expression)}
        extra = sorted(used - allowed)
        if extra and allowed:
            problems.append(
                f"{label} The expression uses features of uncited claims feature use: {extra}. "
                f"claim_ids Add to the claims or remove from the expression")
        problems.extend(_claim_node_problems(label, expression, cited, claims))
    return problems


def _claim_node_problems(label: str, expression: Mapping[str, Any], cited: Sequence[str],
                         claims: Mapping[str, frozenset[str]]) -> list[str]:
    
    problems: list[str] = []
    tagged: set[str] = set()
    for node in _walk(expression):
        if not isinstance(node, Mapping) or "claim_ids" not in node:
            continue
        ids = node["claim_ids"]
        if not isinstance(ids, list) or not ids or not all(isinstance(c, str) for c in ids):
            problems.append(f"{label} node claim_ids must be a nonempty list of strings")
            continue
        unknown = sorted(set(ids) - set(cited))
        if unknown:
            problems.append(f"{label} node variant uncited by claim tags: {unknown}")
        try:
            boolean = catalog.infer_expression_type(node, allow_unresolved=True).value_type in ("boolean", "event")
        except catalog.ExpressionError as error:
            problems.append(f"{label} of claim_ids {ids} Expression error: {error}")
            continue
        if not boolean:
            problems.append(f"{label} of claim_ids {ids} is attached to a non-Boolean node: {node.get('op')}")
        allowed = {name for c in ids if c in claims for name in claims[c]}
        extra = sorted({catalog.resolve(n) for n in _feature_names(node)} - allowed)
        if extra and allowed:
            problems.append(f"{label} of claim_ids {ids} The node implements that claim absent from feature use: {extra}")
        tagged.update(ids)
    untagged = sorted(set(cited) - tagged)
    if untagged:
        problems.append(f"{label} cited by claim on the node implementing claim_ids was not tagged: {untagged}")
    return problems


def _path_prediction_problems(raw: Mapping[str, Any], *, required: bool) -> list[str]:
    
    value = raw.get("path_prediction")
    if value is None:
        return ["path_prediction is missing"] if required else []
    if not isinstance(value, Mapping):
        return ["path_prediction is not an object"]
    problems: list[str] = []
    for name, allowed in PA.FIELDS.items():
        actual = value.get(name)
        if actual is None:
            problems.append(f"path_prediction is missing {name}")
        elif str(actual) not in allowed:
            problems.append(f"path_prediction.{name} is outside the allowed values: {actual!r}")
    for name in sorted(set(value) - set(PA.FIELDS)):
        problems.append(f"path_prediction contains unknown items: {name}")
    return problems


def validate_strategy(raw: Mapping[str, Any], *,
                      require_path_prediction: bool = True) -> tuple[dict[str, Any] | None,
                                                                     list[str]]:
    problems: list[str] = []
    strategy_id = str(raw.get("strategy_id") or "").strip()
    if not strategy_id:
        problems.append("strategy_id value")
    expression = catalog.normalize_expression(raw.get("entry_expression"))
    if not isinstance(expression, Mapping):
        problems.append("entry_expression is not an object")
        return None, problems
    if "execution_grid" in raw:
        problems.append("execution_grid cannot be used. Canonical execution rules remain fixed")
    if "side" in raw or "exit_expression" in raw:
        problems.append("side and exit formulas are not strategy inputs. LONG and the canonical exit formula remain fixed")

    parameters: dict[str, dict[str, Any]] = {}
    for item in raw.get("parameters") or []:
        if not isinstance(item, Mapping):
            problems.append("parameter is not an object")
            continue
        name, kind = str(item.get("name") or ""), str(item.get("kind") or "")
        values = list(item.get("values") or [])
        if not name or name in parameters:
            problems.append(f"parameter Name is missing or duplicated: {name!r}")
            continue
        if kind not in PARAMETER_KINDS:
            problems.append(f"unsupported parameter kind: {kind!r}")
            continue
        if not values:
            problems.append(f"parameter grid is empty: {name}")
            continue
        try:
            floats = [float(value) for value in values]
        except (TypeError, ValueError):
            problems.append(f"parameter Value is not numeric: {name}")
            continue
        if any(isinstance(value, bool) for value in values) or not all(
                math.isfinite(value) for value in floats):
            problems.append(f"parameter Value is not finite: {name}")
            continue
        numeric = [int(value) if value.is_integer() else value for value in floats]
        if kind == "rolling_quantile" and not all(0.0 <= value < 1.0 for value in floats):
            problems.append(f"rolling_quantile must be in [0, 1): {name}")
        parameters[name] = {"name": name, "kind": kind, "values": numeric}
    problems.extend(_path_prediction_problems(raw, required=require_path_prediction))
    parent_nodes = raw.get("parent_claim_nodes") or []
    placeholders = _placeholder_names(expression) | _placeholder_names(parent_nodes)
    if placeholders != set(parameters):
        problems.append(
            f"UNRESOLVED position and parameter differ: expression={sorted(placeholders)}, "
            f"parameters={sorted(parameters)}")



    bound: dict[str, set[str]] = {}
    for node in _walk(expression):
        if not isinstance(node, Mapping) or node.get("op") not in {"compare", "crossover"}:
            continue
        cut = node.get("value") if node.get("op") == "compare" else node.get("threshold")
        if isinstance(cut, str) and cut.startswith(catalog.UNRESOLVED_PREFIX):
            bound.setdefault(cut.removeprefix(catalog.UNRESOLVED_PREFIX), set()).add(
                json.dumps(node.get("input"), sort_keys=True))
    for name, inputs in sorted(bound.items()):
        if len(inputs) > 1 and parameters.get(name, {}).get("kind") == "rolling_quantile":
            problems.append(
                f"rolling_quantile parameter {name} used for different inputs {len(inputs)} positions. "
                "Quantile cutoffs differ by input; use separate names")
    problems.extend(_derived_threshold_problems(
        expression, {name: str(item["kind"]) for name, item in parameters.items()}))
    literal_parameters = [item for item in parameters.values() if item["kind"] == "literal"]
    names = [str(item["name"]) for item in literal_parameters]
    grids = [list(item["values"]) for item in literal_parameters]
    combinations = itertools.product(*grids) if grids else [()]
    for combination in combinations:
        candidate = _replace_literals(expression, dict(zip(names, combination)))
        problems.extend(_causal_problems(candidate))
    problems = list(dict.fromkeys(problems))
    if problems:
        return None, problems
    return clean({
        "strategy_id": strategy_id,
        "title": str(raw.get("title") or strategy_id),
        "rationale": str(raw.get("rationale") or ""),
        "entry_expression": dict(expression),
        "parameters": [parameters[name] for name in sorted(parameters)],
        "path_prediction": ({name: str(dict(raw["path_prediction"])[name])
                             for name in PA.FIELDS}
                            if isinstance(raw.get("path_prediction"), Mapping) else None),

        "hypothesis_id": (str(raw["hypothesis_id"]) if raw.get("hypothesis_id") else None),
        "representation": (str(raw["representation"]) if raw.get("representation") else None),
        "claims": ([dict(c) for c in raw["claims"]] if isinstance(raw.get("claims"), list)
                   else None),
        "claim_ids": ([str(c) for c in raw["claim_ids"]]
                      if isinstance(raw.get("claim_ids"), list) else None),
        "parent_claim_nodes": (copy.deepcopy(list(parent_nodes)) if parent_nodes else None),
        "priority": ([str(x) for x in raw["priority"]] if isinstance(raw.get("priority"), list) else None),
    }), []


def expand_hypothesis(raw: Mapping[str, Any], *,
                      expected_count: int | None = None,
                      require_state: bool = True) -> tuple[list[dict[str, Any]], list[str]]:
    
    raw = catalog.normalize_expression(raw)
    base = str(raw.get("strategy_id") or "").strip()
    if not base:
        return [], ["strategy_id value"]
    claims, problems = _claim_problems(raw, require_state=require_state)
    problems = list(problems) + _variant_problems(raw, claims, expected_count)
    priority = raw.get("priority")
    if priority is not None:
        problems.extend(_priority_problems(priority))
    if problems:
        return [], problems
    shared = {
        "title": str(raw.get("title") or base),
        "rationale": str(raw.get("rationale") or ""),
        "claims": [dict(item) for item in raw["claims"]],
        "path_prediction": raw.get("path_prediction"),

        "priority": ([catalog.resolve(str(x)) for x in priority] if priority else None),
    }
    out: list[dict[str, Any]] = []
    for item in raw["variants"]:
        vid = str(item["variant_id"])
        out.append({
            **shared,
            "strategy_id": f"{base}__{vid}",
            "hypothesis_id": base,
            "representation": str(item["representation"]),
            "claim_ids": [str(c) for c in item.get("claim_ids") or []],
            "entry_expression": dict(item["entry_expression"]),
            "parameters": list(item.get("parameters") or []),
        })
    return out, []


def _priority_problems(priority: Any) -> list[str]:
    
    if not isinstance(priority, list) or not 1 <= len(priority) <= 2 or not all(isinstance(x, str) for x in priority):
        return ["priority must list one or two catalog feature names"]
    problems = []
    for name in priority:
        if catalog.resolve(name) not in catalog.FEATURES:
            problems.append(f"priority feature is absent from the catalog: {name}")
        elif catalog.condition_problem(name):
            problems.append(f"priority cannot be used as feature types: {name}")
    if len(set(catalog.resolve(x) for x in priority)) != len(priority):
        problems.append("priority feature is duplicated")
    return problems


def _replace_literals(value: Any, literals: Mapping[str, int | float]) -> Any:
    if isinstance(value, str) and value.startswith(UNRESOLVED):
        name = value.removeprefix(UNRESOLVED)
        return literals[name] if name in literals else value
    if isinstance(value, Mapping):
        return {key: _replace_literals(child, literals) for key, child in value.items()}
    if isinstance(value, list):
        return [_replace_literals(child, literals) for child in value]
    return copy.deepcopy(value)


def _warmup_ticks(expression: Mapping[str, Any], rolling: bool) -> int:
    warmup = 100 if rolling else 0
    for node in _walk(expression):
        if not isinstance(node, Mapping):
            continue
        op = str(node.get("op") or "")
        if op == "difference" and str(node.get("time_basis")) == "tick":
            warmup = max(warmup, int(node.get("lag") or 0))
        if op in {"rolling_zscore", "rolling_sum", "rolling_mean", "rolling_std",
                  "rolling_min", "rolling_max", "persistence"} \
                and str(node.get("time_basis")) == "tick":
            warmup = max(warmup, int(node.get("window") or 0))
        if op == "sequence" and str(node.get("time_basis")) == "tick":
            warmup = max(warmup, int(node.get("max_lag") or 0))
    return warmup


def _contract(strategy: Mapping[str, Any], values: Mapping[str, float]) -> dict[str, Any]:
    kinds = {str(item["name"]): str(item["kind"]) for item in strategy["parameters"]}
    literals = {name: value for name, value in values.items() if kinds[name] == "literal"}
    expression = _replace_literals(strategy["entry_expression"], literals)
    interfaces = {}
    for name, kind in kinds.items():
        if kind != "rolling_quantile":
            continue
        interfaces[name] = {
            "status": "SEARCHABLE", "value": None, "role": "signal_threshold",
            "threshold_source": {"kind": catalog.THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE},
        }

    claim_nodes = (strategy.get("parent_claim_nodes")
                   or _tagged_nodes(expression))
    claim_nodes = _replace_literals(claim_nodes, literals)
    cited = strategy.get("claim_ids")
    states = {str(c["claim_id"]): {"expression": copy.deepcopy(c["state"]["expression"]),
                                   "direction": str(c["state"]["direction"])}
              for c in (strategy.get("claims") or [])
              if isinstance(c.get("state"), Mapping) and (cited is None or c["claim_id"] in cited)}
    template = {
        "schema": "free_strategy_contract.v1",
        "hypothesis_id": str(strategy["strategy_id"]),
        "side": "LONG",
        "entry_program": {
            "signal": expression,
            "warmup_ticks": _warmup_ticks(expression, bool(interfaces)),

            "priority_features": list(strategy.get("priority") or catalog.DEFAULT_PRIORITY_FEATURES),
            **({"declared": {"claim_nodes": claim_nodes, "states": states}}
               if claim_nodes or states else {}),
        },
        "entry_lifecycle": {"mode": "HOLD_THROUGH", "pending_observable_ids": []},
        "parameter_interface": interfaces,
        "profit_target": PT.canonical_target(),
        "provenance": {"source": "AGENT_OWN_KNOWLEDGE", "strategy_sha256": sha256_json(strategy)},
    }
    template["contract_sha256"] = contract.contract_hash(template)
    return template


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
        return copy.deepcopy(K.CANONICAL)
    if request.portfolio_mode not in {"fixed", "compound"}:
        raise ValueError("portfolio_mode must be fixed or compound")
    if request.exit_profile not in {"trailing900", "trailing", "ask1"}:
        raise ValueError("exit_profile is trailing900, trailing, ask1 must be one of")
    equity_fraction = 0.1 if request.portfolio_mode == "compound" else None
    guard = K.CLOSE_GUARD if request.close_guard else None
    if request.exit_profile == "ask1":
        return K.ask1_exit_profile(equity_fraction=equity_fraction, max_open_orders=request.max_open_orders, close_guard=guard)
    if request.exit_profile == "trailing900":
        return K.trailing900_exit_profile(equity_fraction=equity_fraction, max_open_orders=request.max_open_orders, close_guard=guard)
    return K.portfolio_profile(equity_fraction=equity_fraction, max_open_orders=request.max_open_orders, close_guard=guard)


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


        stored = study.trials[trial_number]
        if "Study.stop" not in str(error) or not stored.state.is_finished():
            raise


def _recover_running_trials(study: optuna.Study) -> None:
    
    for trial in study.get_trials(deepcopy=False, states=(TrialState.RUNNING,)):
        summary_path = trial.user_attrs.get("summary_path")
        summary = _read_summary(Path(summary_path)) if summary_path else None
        value = _objective(summary or {})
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
                       execution_profile: Mapping[str, Any] | None = None) -> tuple[dict[str, Any], dict[str, Any] | None]:

    profile = copy.deepcopy(dict(execution_profile)) if execution_profile is not None else _request_profile(request)
    strategy_id = str(strategy["strategy_id"])
    strategy_dir = (Path(unit_root) if unit_root is not None else
                    Path(output) / "02_discovery" / "units" / strategy_id)
    strategy_dir.mkdir(parents=True, exist_ok=True)
    grid_size = _grid_size(strategy)
    requested_trials = int(request.trials_per_strategy)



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
            raise ValueError(f"existing Optuna study of {key} differs from the current request")
        study.set_user_attr(key, expected)
    _recover_running_trials(study)

    use_batch = replay is replay_variant and int(request.optuna_processes) > 1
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
                    symbols, request.discovery_dates, batch_root, inner_workers, Path(root))
            except Exception as error:
                summaries = {
                    variant_id: {"state": "BACKTEST_ERROR", "errors": [repr(error)]}
                    for variant_id in pending
                }
            for variant_id, (_frozen, summary_path) in pending.items():
                summary = summaries[variant_id]
                write_json(summary_path, summary)
                summary_by_variant[variant_id] = summary
        else:
            for variant_id, (frozen, summary_path) in pending.items():
                try:
                    summary = replay(
                        frozen, symbols, request.discovery_dates,
                        summary_path.parent, inner_workers, Path(root))
                except Exception as error:
                    summary = {"state": "BACKTEST_ERROR", "errors": [repr(error)]}
                write_json(summary_path, summary)
                summary_by_variant[variant_id] = summary

        for trial, variant_id, _frozen, _summary_path in sorted(
                batch, key=lambda item: item[0].number):
            value = _objective(summary_by_variant[variant_id])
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
    completed = [item for item in candidates if _objective(item["summary"]) is not None]
    ranked = sorted(completed, key=lambda item: (
        -float(_objective(item["summary"]) or 0.0),
        -int((item["summary"].get("metrics") or {}).get("scorable") or 0),
        str(item["variant_id"]),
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


EXIT_SEARCH_BASE = "BASE"




def _exit_search_batch() -> int:
    try:
        value = int(os.environ.get("FRAMEWORK_EXIT_SEARCH_BATCH", "56"))
    except ValueError:
        value = 56
    return max(1, value)


def _search_exit(frozen: Mapping[str, Any], request: FreeResearchRequest, symbols: Sequence[str],
                 output: Path, replay: Replay, root: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    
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
                                           int(request.workers), Path(root))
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
    order = list(cells)
    scored = [(value, cell_id) for cell_id in order if (value := _objective(summaries[cell_id])) is not None]
    chosen = min(scored, key=lambda item: (-item[0], item[1] != EXIT_SEARCH_BASE, order.index(item[1])),
                 default=(None, EXIT_SEARCH_BASE))[1]
    unit = {
        "state": "EXIT_SEARCH_COMPLETE" if scored else "NO_EXIT_SCORED",
        "catalog_schema": exits.EXIT_CATALOG_SCHEMA,
        "cells": len(cells),
        "dates": list(map(str, request.discovery_dates)),
        "selection_metric": "net_pnl_krw",
        "selected_exit": chosen,
        "selected_profile_id": cells[chosen]["profile_id"],
        "base_net_pnl_krw": _objective(summaries[EXIT_SEARCH_BASE]),
        "selected_net_pnl_krw": _objective(summaries[chosen]),
        "scores": {cell_id: {"net_pnl_krw": _objective(summaries[cell_id]),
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
                   output: Path, workers: int, root: Path) -> dict[str, Any]:
    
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
        canonical=profile,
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

        "path_alignment": PA.evaluate(frame, strategy.get("path_prediction")),

        "declared_consistency": (manifest.get("declared") or {}).get(contract_id),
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
                         workers: int, root: Path) -> dict[str, dict[str, Any]]:
    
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
    if any(_without_exit(p) != _without_exit(profile) for p in profiles):
        raise ValueError("the same candidate batch must use the same cash and·execution profile (Only exit cells may differ)")

    exit_overrides = {
        contract_ids[str(variant_id)]: ledger.exit_job_fields((f.get("execution_profile") or K.CANONICAL)["exit"])
        for variant_id, f in frozen_by_variant.items()
        if (f.get("execution_profile") or K.CANONICAL)["exit"] != profile["exit"]
    }
    ledger_path = output / "ledger.parquet"
    frames = []
    manifest = K.run_backtest(
        contracts, members, list(dates), ledger_path,
        canonical=profile,
        parameter_table=parameter_table,
        workers=int(workers), root=Path(root), strict_contract=True, frame_sink=frames.append,
        exit_overrides=exit_overrides or None)
    frame = frames.pop() if frames else pd.read_parquet(ledger_path)
    ledger.verify_invariants(frame, manifest)
    partitions = frame.groupby("contract_id", sort=False, observed=True).indices

    summaries: dict[str, dict[str, Any]] = {}
    for variant_id, frozen in frozen_by_variant.items():
        contract_id = contract_ids[str(variant_id)]
        unit_frame = frame.iloc[partitions.get(contract_id, [])].copy()
        unit_manifest = backtest_module._contract_manifest(manifest, unit_frame, contract_id)
        if unit_manifest.get("errors"):
            summaries[str(variant_id)] = {
                "state": "BACKTEST_ERROR",
                "errors": list(unit_manifest["errors"]),
                "ledger": str(ledger_path),
                "ledger_contract_id": contract_id,
            }
            continue
        measured = K.metric_report(
            unit_frame, unit_manifest, dates=dates, root=root,
            account_output=output / "accounts" / sha256_json(contract_id)[:16])
        summaries[str(variant_id)] = {
            "state": "BACKTEST_COMPLETE",
            "dates": list(map(str, dates)),
            "ledger": str(ledger_path),
            "ledger_contract_id": contract_id,
            "metrics": measured,
            "accounting": K.spread_accounting_audit(unit_frame, unit_manifest, profile),
            "profit_target_evaluation": PT.evaluate(measured),
            "path_alignment": PA.evaluate(
                unit_frame, (frozen.get("strategy") or {}).get("path_prediction")),
            "declared_consistency": (unit_manifest.get("declared") or {}).get(contract_id),
            "variant_id": str(frozen["variant_id"]),
            "strategy_sha256": sha256_json(frozen["strategy"]),
            "contract_sha256": str(frozen["contract"]["contract_sha256"]),
            "frozen_strategy_sha256": sha256_json(frozen),
            "execution_profile_id": (frozen.get("execution_profile") or profile)["profile_id"],
            "execution_profile_sha256": (frozen.get("execution_profile") or profile)["profile_sha256"],
        }
    return summaries


def _memory_path(request: FreeResearchRequest, output: Path) -> Path:
    return Path(request.memory_path) if request.memory_path else agent_memory.default_path(output)


def _memory_text(request: FreeResearchRequest, output: Path) -> str:
    own_dates = {str(d) for dates in (request.discovery_dates, request.validation_dates,
                                       request.final_dates) for d in dates}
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
                      runner: Runner | None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if request.strategy_source is not None:
        return read_json(Path(request.strategy_source)), []
    response_path = Path(output) / "strategy_agent_response.json"
    invocation_path = Path(output) / "strategy_agent_invocation.json"
    request_path = Path(output) / "strategy_agent_request.json"


    grid_cap = int(request.trials_per_strategy) // _gate_multiplier(request)
    prompt = generation_prompt(request.strategy_count, max(1, grid_cap),
                               _memory_text(request, Path(output)), request.variants_per_hypothesis)
    request_identity = {
        "schema": "knowledge_strategy_agent_request.v1",
        "model": str(request.model),
        "effort": str(request.effort),
        "strategy_count": int(request.strategy_count),
        "prompt_sha256": sha256_json({"prompt": prompt}),
    }
    if response_path.is_file():
        if not request_path.is_file() or read_json(request_path) != request_identity:
            raise ValueError(
                "existing Knowledge Strategy Agent response prompt/model identity differs from the current request")
        invocations = read_json(invocation_path) if invocation_path.is_file() else []
        return read_json(response_path), list(invocations)
    write_json(request_path, request_identity)
    response, invocation = invoke(
        runner, role="knowledge_strategy_generation", prompt=prompt,
        model=request.model, effort=request.effort)
    write_json(response_path, response)
    write_json(invocation_path, [invocation.as_dict()])
    return response, [invocation.as_dict()]


def _refinement_ledger_path(summary: Mapping[str, Any]) -> Path:
    
    value = summary.get("ledger")
    if not value:
        raise ValueError("Refinement parent Discovery summary at ledger value")
    agent_runtime.assert_no_test_artifact(str(value), where="Refinement parent ledger")
    path = Path(str(value))
    if path.is_file():
        return path
    repository_path = REPO / path
    if repository_path.is_file():
        return repository_path
    raise FileNotFoundError(f"Refinement parent Discovery ledger cannot be found: {value}")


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
        "round_trip_cost_bps": float(catalog.FEE_BPS),

        "parameter_grids": {str(item["name"]): list(item["values"])
                            for item in strategy.get("parameters") or []},
        "entry_replacement_scope": "COMPLETE_EXPRESSION",
        "path_prediction": copy.deepcopy(strategy.get("path_prediction")),
    }


def _refinement_loss_profile(frozen: Mapping[str, Any], population: str, *,
                             root: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    summary = frozen.get("discovery_summary") or {}
    ledger_path = _refinement_ledger_path(summary)
    frame = pd.read_parquet(ledger_path)
    ledger_contract_id = summary.get("ledger_contract_id")
    if ledger_contract_id is not None:
        frame = frame.loc[frame["contract_id"].eq(str(ledger_contract_id))].copy()
    if population == "FILLED_ONLY":
        frame = frame.loc[frame["status"].eq(ledger.FILLED)].copy()
    loss_ledger = refinement_module._loss_ledger_frame(frame)
    strategy_id = str(frozen["strategy"]["strategy_id"])


    parent_features = [{"feature": name} for name in sorted(_feature_names(
        frozen["strategy"]["entry_expression"]))]
    profile = refinement_module._loss_ledger_profile(
        loss_ledger,
        parent_features,
        accepted_guards=(),
        primary_override=None,
        spec={"hypothesis_id": strategy_id, "semantic_invariants": {}},
        root=Path(root),
    )




    profile = {**profile, "path_observation": PA.observe(
        frame, unfilled_available=(population != "FILLED_ONLY")),

        "parent_overlap": (frozen.get("refinement_lineage") or {}).get("parent_overlap")}
    return profile, {
        "population": population,
        "ledger": str(ledger_path),
        "ledger_contract_id": ledger_contract_id,
        "ledger_sha256": sha256_file(ledger_path),
        "rows": int(len(loss_ledger)),
    }


SPREAD_FLOOR_PARAMETER = "spread_floor"
SPREAD_FLOOR_CLAIM_ID = "CS"
SPREAD_FLOOR_FEATURE = "spread_to_round_trip_cost_ratio"


def spread_floor_grid(bps: Sequence[float]) -> list[float]:
    
    return [round(float(value) / float(catalog.FEE_BPS), 4) for value in bps]


def _spread_state_expression() -> dict[str, Any]:
    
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
    
    if SPREAD_TICKS_PARAMETER in _placeholder_names(expression):
        return copy.deepcopy(dict(expression))
    if expression.get("op") == "all":
        return {**copy.deepcopy(dict(expression)),
                "args": [*copy.deepcopy(list(expression.get("args") or [])), _spread_ticks_gate()]}
    return {"op": "all", "args": [copy.deepcopy(dict(expression)), _spread_ticks_gate()]}


def with_spread_floor_ticks(strategy: Mapping[str, Any], ticks: Sequence[float]) -> dict[str, Any]:
    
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
    
    if ACTIVITY_FLOOR_PARAMETER in _placeholder_names(expression):
        return copy.deepcopy(dict(expression))
    if expression.get("op") == "all":
        return {**copy.deepcopy(dict(expression)),
                "args": [*copy.deepcopy(list(expression.get("args") or [])), _activity_floor_gate()]}
    return {"op": "all", "args": [copy.deepcopy(dict(expression)), _activity_floor_gate()]}


def with_activity_floor(strategy: Mapping[str, Any], per_minute: Sequence[float]) -> dict[str, Any]:
    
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





FRAMEWORK_GATES = ((ACTIVITY_FLOOR_FEATURE, ACTIVITY_FLOOR_PARAMETER),)


def _is_gate_copy(node: Any, parent_values: Mapping[str, Any]) -> bool:
    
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
    
    if not isinstance(expression, Mapping) or expression.get("op") != "all":
        return expression
    kept = [_without_gate_copies(arg, parent_values) for arg in expression.get("args") or []
            if not _is_gate_copy(arg, parent_values)]
    return kept[0] if len(kept) == 1 else {**expression, "args": kept}


def _refined_strategy(parent: Mapping[str, Any], proposal: Mapping[str, Any],
                      strategy_id: str, *, grid_cap: int | None = None) -> tuple[dict[str, Any] | None, list[str]]:
    expression = proposal.get("entry_expression")
    if not isinstance(expression, Mapping):
        return None, ["entry_expression is not an object"]
    if parent.get("parameters"):
        expression = _without_gate_copies(expression, parent["parameters"])
        if _is_gate_copy(expression, parent["parameters"]) or (
                expression.get("op") == "all" and not expression.get("args")):
            return None, ["entry_expression contains only a copy of the framework threshold. The framework attaches that threshold"]
    parameters = {
        str(item["name"]): dict(item)
        for item in parent["strategy"].get("parameters") or []
    }


    for item in proposal.get("parameters") or []:
        if isinstance(item, Mapping) and item.get("name"):
            parameters[str(item["name"])] = {"name": str(item["name"]), "kind": item.get("kind"),
                                             "values": list(item.get("values") or [])}
    if ACTIVITY_FLOOR_PARAMETER in parameters:
        expression = _with_activity_floor_expression(expression)
    placeholders = _placeholder_names(expression)
    missing = sorted(placeholders - set(parameters))
    if missing:
        return None, [f"new undeclared UNRESOLVED is present: {missing}"]


    parent_values = parent.get("parameters")

    parent_nodes = _tagged_nodes(parent["strategy"].get("entry_expression")) if parent_values else []
    inherited: list[dict[str, Any]] = []
    for name in sorted(_placeholder_names(parent_nodes)):
        if name not in parameters or name not in parent_values:
            return None, [f"parameter on a declared parent node {name} No frozen value"]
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
    }
    candidate, problems = validate_strategy(raw)
    if candidate is not None and grid_cap is not None and _grid_size(candidate) > int(grid_cap):
        return None, [f"parameter grid has {_grid_size(candidate)} cells, exceeding the refinement maximum {grid_cap} cells"]
    return candidate, problems


def _fills_by_key(frozen: Mapping[str, Any]) -> pd.Series:
    summary = frozen.get("discovery_summary") or {}
    frame = pd.read_parquet(_refinement_ledger_path(summary),
                            columns=["contract_id", "symbol", "date", "entry_tick", "status", "net_pnl_krw"])
    ledger_contract_id = summary.get("ledger_contract_id")
    if ledger_contract_id is not None:
        frame = frame.loc[frame["contract_id"].eq(str(ledger_contract_id))]
    frame = frame.loc[frame["status"].eq(ledger.FILLED)]
    return frame.groupby(["symbol", "date", "entry_tick"])["net_pnl_krw"].sum()


def _parent_overlap(parent: Mapping[str, Any], child: Mapping[str, Any]) -> dict[str, Any]:
    
    try:
        parent_fills, child_fills = _fills_by_key(parent), _fills_by_key(child)
    except (FileNotFoundError, ValueError, KeyError) as error:
        return {"error": f"{type(error).__name__}: {error}"}
    kept = parent_fills.index.intersection(child_fills.index)
    dropped = parent_fills.index.difference(child_fills.index)
    new = child_fills.index.difference(parent_fills.index)

    def part(series: pd.Series, index) -> dict[str, Any]:
        return {"fills": int(len(index)),
                "net_pnl_krw": float(series.loc[index].sum()) if len(index) else 0.0}
    return {"parent_fills": int(len(parent_fills)), "child_fills": int(len(child_fills)),
            "kept": part(parent_fills, kept), "dropped": part(parent_fills, dropped),
            "new": part(child_fills, new)}


def _refinement_net(frozen: Mapping[str, Any]) -> float:
    
    summary = frozen.get("discovery_summary") or {}
    return float(_objective(summary) or 0.0)


def _fills(frozen: Mapping[str, Any]) -> int:
    return int(((frozen.get("discovery_summary") or {}).get("metrics") or {}).get("fills") or 0)


def _next_round_parent(candidate_frozen: Sequence[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    
    eligible = [f for f in candidate_frozen if _fills(f) >= REFINEMENT_MIN_FILLS]
    return max(eligible, key=lambda value: (_refinement_net(value), _fills(value),
                                            str(value["strategy"]["strategy_id"])), default=None)


def _run_refinement(request: FreeResearchRequest, output: Path, *,
                    symbols: Sequence[str], parents: Mapping[str, Mapping[str, Any]],
                    context_id: str, strategy_set_id: str, discovery_id: str,
                    runner: Runner | None, replay: Replay, root: Path,
                    runtime: Mapping[str, Any]) -> dict[str, Any]:
    
    stage_root = Path(output) / "03_refinement"
    rounds_requested = int(request.refinement_rounds)
    populations = tuple(dict.fromkeys(map(str, request.refinement_populations)))
    if rounds_requested == 0:
        units = {str(key): copy.deepcopy(dict(value)) for key, value in parents.items()}
        artifact = create_artifact("refined_strategy_set", {
            "state": "REFINEMENT_SKIPPED",
            "rounds_requested": 0,
            "rounds_completed": 0,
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

    catalog_context = refinement_module._catalog_context()
    config = refinement_agent.RefinementAgentConfig(
        model=request.model,
        effort=request.effort,
        max_proposals=int(request.refinement_max_proposals),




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
    memory_text = _memory_text(request, Path(output))

    for round_index in range(1, rounds_requested + 1):
        next_active: dict[str, dict[str, Any]] = {}
        branch_records: list[dict[str, Any]] = []
        for branch_id, branch in sorted(active.items()):
            parent = branch["frozen"]
            root_strategy_id = str(branch["root_strategy_id"])
            population = str(branch["population"])
            loss_profile, ledger_source = _refinement_loss_profile(
                parent, population, root=Path(root))
            current_contract = _refinement_contract(parent)
            agent_result = refinement_agent.run(
                loss_profile,
                current_contract=current_contract,
                catalog_context=catalog_context,
                runner=runner,
                parent_alignment=(parent.get("discovery_summary") or {}).get("path_alignment"),
                config=config,
                memory_text=memory_text,
            )
            branch_root = stage_root / "rounds" / f"{round_index:02d}" / population / root_strategy_id
            write_json(branch_root / "agent_result.json", {
                "parent_strategy_id": str(parent["strategy"]["strategy_id"]),
                "agent": agent_result,
            })
            proposal_values = ((agent_result.get("payload") or {}).get("proposals") or []
                               if agent_result.get("state") == "READY" else [])
            proposals = [dict(value) for value in proposal_values
                         if isinstance(value, Mapping)]
            population_code = "AD" if population == "ALL_DECISIONS" else "FO"
            candidates: list[dict[str, Any]] = []
            candidate_frozen: list[dict[str, Any]] = []

            planned: list[tuple[int, dict[str, Any], dict[str, Any], Path]] = []
            for rank, proposal in enumerate(proposals, start=1):
                candidate_id = (
                    f"{root_strategy_id}__R{round_index:02d}__{population_code}{rank:02d}")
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
                unit_root = (stage_root / "rounds" / f"{round_index:02d}" /
                             population / root_strategy_id / "candidates" / candidate_id)
                write_json(unit_root / "strategy.json", candidate)
                planned.append((rank, proposal, candidate, unit_root))
            outcomes = _run_units(
                [(str(candidate["strategy_id"]),
                  partial(_optimize_strategy, candidate, request, symbols, output, replay,
                          Path(root), runtime, unit_root=unit_root,
                          execution_profile=parent.get("execution_profile")))
                 for _, _, candidate, unit_root in planned],
                concurrency=_unit_concurrency(request, replay))
            for rank, proposal, candidate, unit_root in planned:
                candidate_id = str(candidate["strategy_id"])
                optimization, frozen = outcomes[candidate_id]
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
                            "root_strategy_id": root_strategy_id,
                            "parent_strategy_id": str(parent["strategy"]["strategy_id"]),
                            "round": round_index,
                            "population": population,
                            "proposal_rank": rank,
                            "parent_overlap": _parent_overlap(parent, frozen),
                        },
                    }
                    record["parent_overlap"] = frozen["refinement_lineage"]["parent_overlap"]
                    write_json(unit_root / "optimization.json", record)
                    refined_units[candidate_id] = frozen
                    write_json(unit_root / "frozen_strategy.json", frozen)
                    candidate_frozen.append(frozen)
            selected = _next_round_parent(candidate_frozen)
            if selected is not None:
                next_active[branch_id] = {
                    "root_strategy_id": root_strategy_id,
                    "population": population,
                    "frozen": selected,
                }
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
        "populations": list(populations),
        "parent_strategy_count": len(parents),
        "refined_candidate_count": len(refined_units),
        "parent_retained_count": len(parent_units),
        "selection_policy": (
            "KEEP_EVERY_PARENT_AND_EXECUTABLE_PROPOSAL__"
            f"BEST_DISCOVERY_NET_WITH_AT_LEAST_{REFINEMENT_MIN_FILLS}_DISCOVERY_FILLS_CONTINUES_NEXT_ROUND__"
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


def run(request: FreeResearchRequest, output: Path, *, runner: Runner | None = None,
        replay: Replay = replay_variant, root: Path = TICK_ROOT) -> dict[str, Any]:
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    def progress(state, **details):
        import os
        write_json(output / "status.json", {"state": state, "pid": os.getpid(), "updated_at": now_utc(), **details})
        print(now_utc(), state, details, flush=True)
    if request.strategy_source is None and int(request.strategy_count) < 1:
        raise ValueError("strategy_count must be at least 1")
    if request.variants_per_hypothesis is not None and request.variants_per_hypothesis not in (2, 3, 4):
        raise ValueError("variants_per_hypothesis must be one of 2, 3, 4")
    if int(request.trials_per_strategy) < 1:
        raise ValueError("trials_per_strategy must be at least 1")
    if int(request.refinement_trials_per_strategy) < 1:
        raise ValueError("refinement_trials_per_strategy must be at least 1")
    for name in ("spread_floor_bps", "spread_floor_ticks"):
        floors = [float(x) for x in getattr(request, name)]
        if any(x <= 0 for x in floors) or len(set(floors)) != len(floors):
            raise ValueError(f"{name} must be positive and unique")
    activity = [float(x) for x in request.activity_floor_per_minute]
    if any(x <= 0 for x in activity) or len(set(activity)) != len(activity):
        raise ValueError("activity_floor_per_minute must be positive and unique")
    if int(request.optuna_processes) < 1:
        raise ValueError("optuna_processes must be at least 1")
    if int(request.workers) < 1:
        raise ValueError("workers must be at least 1")
    if request.exit_search and request.portfolio_mode is None:
        raise ValueError("exit_search supported only by the account execution module (portfolio_mode fixed or compound)")
    if runner is None:


        runner = APIAgentRunner(timeout_seconds=int(request.agent_timeout_seconds))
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
        "validation_dates": list(map(str, request.validation_dates)),
        "final_dates": list(map(str, request.final_dates)),
        "memory": _memory_identity(request, output),

        "market": market.identity(),
        "constraints": [
            "DECISION_TIME_CAUSAL_INPUTS_ONLY",
            f"ACTUAL_BID_ASK_AND_EXPLICIT_{catalog.FEE_BPS:g}BPS",
            "DISJOINT_DISCOVERY_VALIDATION_FINAL_DATES",
            "REFINEMENT_USES_DISCOVERY_ONLY",
            "FULL_STRATEGY_FROZEN_BEFORE_VALIDATION",
            "LONG_ONLY",
            "CANONICAL_ENTRY_AND_EXIT_EXECUTION_FIXED",
        ],
        "search_space": ("ENTRY_CONDITION_AND_ITS_PARAMETERS_THEN_EXIT_CATALOG" if request.exit_search
                         else "ENTRY_CONDITION_AND_ITS_PARAMETERS_ONLY"),
        "agent": {
            "model": str(request.model), "effort": str(request.effort),
            "timeout_seconds": int(request.agent_timeout_seconds),
        },
        "optimizer": {
            "name": "OPTUNA",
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
    progress("HYPOTHESIS_GENERATION", hypotheses=request.strategy_count, variants=request.variants_per_hypothesis)

    raw, invocations = _load_or_generate(request, output, runner)
    raw_strategies = raw.get("strategies") if isinstance(raw, Mapping) else None
    if not isinstance(raw_strategies, list):
        raise ValueError("Knowledge Strategy Agent response strategies No list")
    strategies: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    seen: set[str] = set()
    expanded: list[Mapping[str, Any]] = []
    for hypothesis_index, raw_hypothesis in enumerate(raw_strategies):
        if not isinstance(raw_hypothesis, Mapping):
            rejected.append({"strategy_id": None, "problems": ["strategy is not an object"]})
            continue


        variants, problems = expand_hypothesis(raw_hypothesis, expected_count=request.variants_per_hypothesis,
                                               require_state=request.strategy_source is None)
        for attempt in range(2 if request.strategy_source is None else 0):
            if not problems:
                break
            progress("HYPOTHESIS_REPAIR", hypothesis_index=hypothesis_index, attempt=attempt + 1)
            repair_path = output / f"strategy_agent_repair_{hypothesis_index:02d}_{attempt + 1}.json"
            prompt = (generation_prompt(1, max(1, int(request.trials_per_strategy) //
                      _gate_multiplier(request)),
                      variants_per_hypothesis=request.variants_per_hypothesis)
                      + "\nRepair only this rejected hypothesis. Preserve its strategy_id and intended claims. "
                      "Return one hypothesis in strategies. Fix these execution errors:\n"
                      + json.dumps({"hypothesis": raw_hypothesis, "errors": problems}, ensure_ascii=False))
            record = {"original": raw_hypothesis, "errors": problems}
            try:
                response, invocation = invoke(runner, role="knowledge_strategy_repair", prompt=prompt,
                                              model=request.model, effort=request.effort)
                invocations.append(invocation.as_dict())
                record.update(response=response, invocation=invocation.as_dict())
                repairs = response.get("strategies")
                if (not isinstance(repairs, list) or len(repairs) != 1
                        or not isinstance(repairs[0], Mapping)
                        or repairs[0].get("strategy_id") != raw_hypothesis.get("strategy_id")):
                    problems = ["A repair response must use the same strategy_id single hypothesis"]
                else:
                    raw_hypothesis = repairs[0]
                    variants, problems = expand_hypothesis(
                        raw_hypothesis, expected_count=request.variants_per_hypothesis)
            except AgentCallError as error:
                record["call_error"] = error.as_dict()
                problems = [*problems, f"hypothesis repair Agent Call failed: {error.code}"]
            record["remaining_errors"] = problems
            write_json(repair_path, record)
        if problems:
            rejected.append({"strategy_id": str(raw_hypothesis.get("strategy_id") or "") or None,
                             "problems": problems})
            continue
        if request.activity_floor_per_minute:
            variants = [with_activity_floor(v, request.activity_floor_per_minute) for v in variants]
        expanded.extend(variants)
    for raw_strategy in expanded:
        strategy, problems = validate_strategy(raw_strategy)
        strategy_id = str(raw_strategy.get("strategy_id") or "")
        if strategy is not None and _grid_size(strategy) > int(request.trials_per_strategy):
            problems = [*problems, f"parameter grid has {_grid_size(strategy)} cells, exceeding the exhaustive-search limit "
                                   f"{request.trials_per_strategy} cells. values Reduce candidate values"]
            strategy = None
        if strategy_id in seen:
            problems = [*problems, f"strategy_id is duplicated: {strategy_id}"]
            strategy = None
        if strategy is None:
            rejected.append({"strategy_id": strategy_id or None, "problems": problems})
            continue
        seen.add(strategy_id)
        strategies.append(strategy)
    combining = [s for s in strategies
                 if catalog.expression_ops(s["entry_expression"]) & (
                     catalog.CLAIM_OPS - {"primitive", "raw", "level_aggregate"})]
    strategy_set = create_artifact("knowledge_strategy_set", {
        "state": "STRATEGIES_READY" if strategies else "NO_EXECUTABLE_STRATEGY",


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
    write_artifact(output / "01_knowledge_strategies.json", strategy_set)

    if request.variants_per_hypothesis is not None:
        expected = request.strategy_count * request.variants_per_hypothesis
        if len(raw_strategies) != request.strategy_count or rejected or len(strategies) != expected:
            progress("GENERATION_PARTIAL", requested=expected, valid=len(strategies), rejected=rejected)

    discovery_units: dict[str, Any] = {}
    discovery_frozen_units: dict[str, Any] = {}


    concurrency = _unit_concurrency(request, replay)
    outcomes = _run_units(
        [(str(strategy["strategy_id"]),
          partial(_optimize_strategy, strategy, request, stage_symbols["discovery"], output,
                  replay, Path(root), runtime))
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
    write_artifact(output / "02_discovery" / "discovery_artifact.json", discovery)

    exit_search_set = None
    if request.exit_search and discovery_frozen_units:
        exit_units: dict[str, Any] = {}
        for strategy_id, frozen in list(discovery_frozen_units.items()):
            progress("EXIT_SEARCH_RUNNING", strategy_id=strategy_id, completed=len(exit_units),
                     total=len(discovery_frozen_units))
            exit_units[strategy_id], discovery_frozen_units[strategy_id] = _search_exit(
                frozen, request, stage_symbols["discovery"], output, replay, Path(root))
        exit_search_set = create_artifact("exit_search_set", {
            "state": "EXIT_SEARCH_COMPLETE", "catalog_schema": exits.EXIT_CATALOG_SCHEMA, "units": exit_units,
        }, parents={"research_context": context["artifact_id"],
                    "direct_net_discovery_set": discovery["artifact_id"]})
        write_artifact(output / "02_discovery" / "exit_search_artifact.json", exit_search_set)

    progress("REFINEMENT_RUNNING", parents=len(discovery_frozen_units))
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
    )
    frozen_units = refinement["payload"]["units"]
    frozen_set = create_artifact("frozen_strategy_set", {
        "state": "STRATEGIES_FROZEN" if frozen_units else "NO_STRATEGY_TO_FREEZE",
        "frozen_before_validation": True,
        "units": frozen_units,
    }, parents={"research_context": context["artifact_id"],
                "knowledge_strategy_set": strategy_set["artifact_id"],
                "direct_net_discovery_set": discovery["artifact_id"],
                **({"exit_search_set": exit_search_set["artifact_id"]} if exit_search_set else {}),
                "refined_strategy_set": refinement["artifact_id"]})
    write_artifact(output / "04_frozen_strategies.json", frozen_set)

    progress("VALIDATION_RUNNING", strategies=len(frozen_units))
    if replay is replay_variant and frozen_units:
        validation_units = replay_variant_batch(
            frozen_units, stage_symbols["validation"], request.validation_dates,
            output / "05_validation" / "batch", int(request.workers), Path(root))
        for strategy_id, summary in validation_units.items():
            write_json(output / "05_validation" / "units" / strategy_id / "summary.json", summary)
    else:
        validation_units = {
            strategy_id: replay(
                frozen, stage_symbols["validation"], request.validation_dates,
                output / "05_validation" / "units" / strategy_id,
                int(request.workers), Path(root))
            for strategy_id, frozen in frozen_units.items()
        }
    validation = create_artifact("validation_replay_set", {
        "state": "VALIDATION_COMPLETE", "units": validation_units,
        "strategy_changed": False,
    }, parents={"research_context": context["artifact_id"],
                "frozen_strategy_set": frozen_set["artifact_id"]})
    write_artifact(output / "05_validation" / "validation_artifact.json", validation)


    test_strategies = frozen_units
    selected_strategy_id = None
    if request.select_on_validation and frozen_units:
        from .table1 import select_validation
        selected_strategy_id = select_validation(frozen_units, validation_units)
        test_strategies = {selected_strategy_id: frozen_units[selected_strategy_id]}
        write_json(output / "05_validation" / "selection.json", {
            "selected_strategy_id": selected_strategy_id,
            "selected_before_test": True,
            "criterion": "highest complete Validation account net P&L; strategy ID breaks ties",
        })
    progress("OOS_RUNNING", strategies=len(test_strategies))
    if replay is replay_variant and test_strategies:
        final_units = replay_variant_batch(
            test_strategies, stage_symbols["final"], request.final_dates,
            output / "06_final" / "batch", int(request.workers), Path(root))
        for strategy_id, summary in final_units.items():
            write_json(output / "06_final" / "units" / strategy_id / "summary.json", summary)
    else:
        final_units = {
            strategy_id: replay(
                frozen, stage_symbols["final"], request.final_dates,
                output / "06_final" / "units" / strategy_id,
                int(request.workers), Path(root))
            for strategy_id, frozen in test_strategies.items()
        }
    final = create_artifact("final_replay_set", {
        "state": "FINAL_COMPLETE", "units": final_units,
        "strategy_changed_after_freeze": False,
        "validation_used_for_selection": bool(request.select_on_validation),
        "selected_strategy_id": selected_strategy_id,
    }, parents={"research_context": context["artifact_id"],
                "frozen_strategy_set": frozen_set["artifact_id"],
                "validation_replay_set": validation["artifact_id"]})
    write_artifact(output / "06_final" / "final_artifact.json", final)

    memory_file = _memory_path(request, output)
    agent_memory.save(memory_file, agent_memory.merge(
        agent_memory.load(memory_file),
        agent_memory.entries_from(output.name, frozen_units, validation_units)))
    state = "FINAL_COMPLETE" if frozen_units else "NO_EXECUTABLE_STRATEGY"
    run_artifact = create_artifact("free_research_run", {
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
    return {"state": state, "artifacts": run_artifact["payload"]["artifacts"],
            "run": run_artifact, "refinement": refinement,
            "validation": validation, "final": final}
