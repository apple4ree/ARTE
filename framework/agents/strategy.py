"""Agent 전략 생성 프롬프트, 출력 검사, 실행 계약 변환."""
from __future__ import annotations

import copy
import itertools
import json
import math
from typing import Any, Mapping, Sequence

from .. import catalog, contract, exits, memory as agent_memory, path_alignment as PA, profit_target as PT
from ..config import clean, sha256_json

PARAMETER_KINDS = ("rolling_quantile", "literal")
UNRESOLVED = catalog.UNRESOLVED_PREFIX


def _catalog_for_agent() -> dict[str, Any]:
    """Agent 어휘. 정제와 **같은 함수**를 쓴다.

    전에는 두 곳이 각자 손으로 목록을 만들어 필드 이름까지 달랐고, 둘 다 관측 범위와
    임계 규칙을 버렸다. 그래서 Agent 가 정수 count 에 `> 0.9` 를, 관측 p1=-40 인
    feature 에 `> 0.5` 를 박았다.
    """
    return catalog.agent_vocabulary(policy=catalog.agent_causal_policy(),
                                    visibility="grounding_visible")


def generation_prompt(strategy_count: int, grid_cap: int = 50, memory_text: str = "",
                      variants_per_hypothesis: int | None = None,
                      order_latency_ms: float = 0.0, *,
                      catalog_context: Mapping[str, Any] | None = None) -> str:
    variant_count = (str(variants_per_hypothesis) if variants_per_hypothesis is not None
                     else f"{MIN_VARIANTS_PER_HYPOTHESIS} or {MAX_VARIANTS_PER_HYPOTHESIS}")
    outcomes = ("You receive a memory of earlier runs (below) and nothing else about outcomes: no\n"
                "PROFIT/LOSS labels, no Evidence, no successful candidates." if memory_text else
                "You receive no market outcomes, PROFIT/LOSS labels, Evidence, prior\n"
                "results, or successful candidates.")
    memory_block = agent_memory.prompt_block(memory_text)
    latency = (f"\n\nEvery order (entry, exit, cancel) reaches the market {order_latency_ms:g} ms after the tick\n"
               "that triggered it, and the book keeps moving in that time. A state that lasts only a few\n"
               "milliseconds may be gone, or already traded against, when the order arrives." if order_latency_ms else "")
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
            "entry_price": " | ".join(catalog.ENTRY_PRICES) + " — optional, default BID1",
            "exit": {"upper": " | ".join(exits.upper_kinds()), "trailing_ticks": 1.0, "trailing_rest_seconds": 900,
                     "target_pct": 1.5, "price_stop_spread": None, "time_stop_seconds": 3600,
                     "lower_execution": "MARKET | ASK1_FOLLOW", "follow_seconds": 300,
                     "note": "optional — omit the whole key to keep the default exit"},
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
                "state_exit_expression": "optional — a boolean expression like entry_expression; omit the key for none",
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

Optuna searches only the entry condition and its parameters on Discovery net PnL with the three most
profitable fills removed, so a condition that wins only through a few lucky trades is not selected. LONG side,
decision timing, order handling, entry execution, fill model, and {catalog.FEE_BPS:g} bps cost are fixed by the
canonical backtest. The exit is yours to choose per hypothesis (see "# Exit" below); without one the
default exit is used. The selected entry condition and its exit are frozen and replayed unchanged on
Validation and Final dates. Do not simplify ideas to
satisfy a mechanism story. {cite} Return JSON only.{latency}

A raw threshold on a feature means the same number must be right for every symbol, and symbols
differ by orders of magnitude. The operator list below is the whole vocabulary — the schema example
shows the smallest possible expression, not a preferred one.

Time is measured two ways. A tick window means a different span of time on every symbol: on one
KRX day, 100 ticks lasted about 1 minute on the busiest tenth of symbols, 7 minutes on the median
symbol and 36 minutes on the quietest tenth. A `clock` window is seconds and means the same span on
every symbol. The default exit trails 1% below the best ASK1 for up to 1800 seconds; the exit
catalog holds up to 23400 seconds, which is the whole session (positions are flattened before the
close). Choose the holding time that the move your entry predicts needs.

{exits.COST_NOTE}

{exits.MOVE_NOTE}

Classic market indicators are compositions of these operators. A few shapes, written short
(`mid` is the `mid_price` primitive, `N s` a clock window) — shapes, not recommendations:

  moving-average gap   (mid − rolling_mean(mid, 300 s)) / rolling_std(mid, 300 s)    Bollinger-style
  average cross        compare_values(ema(mid, 60 s), ema(mid, 600 s), >)          MACD sign
  range breakout       compare_values(mid, rolling_max(mid, 900 s), >=)            at a 15-minute high
  session position     compare_values(mid, cumulative(mid, max), >=)               at the day's high
  volume-weighted gap  mid vs cumulative(price × volume, sum) / cumulative(volume, sum)   VWAP-like
  up-move share        rolling_sum(positive_part(difference(mid, 1 tick)), 300 s)
                       / rolling_sum(absolute(difference(mid, 1 tick)), 300 s)     RSI-like
  realized volatility  rolling_std(difference(mid, 1 tick), 300 s)

Each feature carries `observed` (its actual min/max/p1/p99) and `threshold_policy` (which kinds of
threshold it accepts, and what to use instead when it accepts none). Read both before writing any
number. A feature whose `threshold_policy.allowed` contains `execution_only`, `derived_duplicate`
or `derived_input_only` cannot be the direct target of a comparison — use the named alternative,
or use it as material inside a ratio or difference.

{memory_block}# Claims and variants

Split each hypothesis into atomic `claims` before writing any expression. One claim states one
observable thing. A claim is not an interpretation and not a prediction — "aggressive selling is
sustained" is a claim, "sellers are exhausted" is not.

A claim's `feature` can be a catalog name or a numeric expression over `raw`,
`level_aggregate` and/or `primitive`. A raw-only expression is valid. Cite the exact raw
fields and book levels used by each variant in its claims. For example:

  {{"op": "subtract", "left": {{"op": "raw", "field": "buy_volume"}},
    "right": {{"op": "raw", "field": "sell_volume"}}}}

  {{"op": "ratio", "numerator": {{"op": "primitive", "primitive_id": "bid_depth_total_5"}},
    "denominator": {{"op": "primitive", "primitive_id": "ask_depth_total_5"}},
    "zero_policy": "nan"}}
  {{"op": "subtract", "left": {{"op": "primitive", "primitive_id": "book_slope_bid"}},
    "right": {{"op": "primitive", "primitive_id": "book_slope_ask"}}}}

These are examples — the operators you combine with and the features you
combine are yours to choose. Use {claim_ops} for quantities.
`rolling_median` reads individual trade_prices or trade_volumes through this tick
(time_basis "trade", window in trades). Use it only when individual trades are available.
Put comparisons, branching and changes over time in variants. To keep the quantity just
before an event, use value_when(condition, lag(input, 1 tick)).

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
  PRE_ANCHOR_CHANGE  a change against a prior observation, uses `difference`, `lag` or `value_when`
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
Every windowed operator takes `time_basis: tick` or `clock`; a clock `window`, `lag` or
`max_lag` is in seconds. A clock window yields no value until that many seconds of the session have
passed.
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

  fill_rate                   entry-filled orders / posted entry orders (rejects excluded). HIGH above 20%.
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

# Entry price

Each hypothesis may carry `entry_price`, where its LONG limit order is posted; all its variants use
it. BID1 (default) joins the best bid queue. BID1-1 / BID1-2 rest one / two ticks below it: a cheaper
fill by one tick (about 0.13% of price at the KRX median, half the round-trip cost) but fewer fills,
and the fills you do get lean toward moments when price is falling into you. BID1+1 steps one tick
inside the spread, first in line, when the spread is at least two ticks (otherwise it stays at BID1).
ASK1 is a limit at the best ask that trades at once. Choose from what your entry predicts about the
next seconds.

# Exit

Each hypothesis may carry one `exit`, chosen from the exit catalog below; all its variants use it.
Give the fields that choice's `upper` kind uses (TRAILING: trailing_ticks and trailing_rest_seconds;
TARGET: target_pct; ASK1_FIXED: neither) plus price_stop_spread (null = no price stop),
time_stop_seconds and lower_execution (ASK1_FOLLOW also takes follow_seconds). Every value must be in
the catalog. Omit `exit` to use the default (trail 1% below the best ASK1, no price stop, up to 1800 seconds).
Pick the exit from the size and duration of the move your entry predicts.

A variant may also carry `state_exit_expression`: a boolean expression in the same vocabulary as
`entry_expression` (same operators and features; thresholds as `UNRESOLVED:<name>` declared in that
variant's `parameters` and searched together with the entry, so they count toward the grid). While a
position is held, the first tick on which it is true sends the position out through the exit's lower
execution (MARKET, or ASK1_FOLLOW). Write it as "the reason I bought is gone" — the state the entry
relied on has reversed — not as a price level; price levels are the catalog's job. The catalog exit
still applies alongside it. Omit it to exit by the catalog exit alone.

Only inside `state_exit_expression`, two facts about the open position can be compared, as
`{{"op": "position", "field": "return_pct" | "holding_seconds", "comparator": "> | >= | < | <=", "value": 0.5}}`:
`return_pct` is BID1 now vs your fill price in % (gross, before the {catalog.FEE_BPS:g} bps cost) and
`holding_seconds` is time since the fill. Put such a comparison at the top or directly inside
`all` / `any`, e.g. `all(<flow reversed>, position return_pct >= 0.5)` or
`all(position holding_seconds >= 1800, position return_pct < 0)`. Its `value` is a number or an
`UNRESOLVED:<name>` declared with `kind: literal`.

{json.dumps(exits.exit_catalog(), ensure_ascii=False, indent=1)}

JSON schema example. The `entry_expression` here is the smallest expression the schema accepts,
shown to fix the JSON shape — not a template to follow:
{json.dumps(schema, ensure_ascii=False, indent=2)}

Raw causal inputs:
{json.dumps(raw_inputs, ensure_ascii=False, indent=2)}

Catalog features, operators and their rules. `families` groups the features by what they observe —
the price and its cost, resting depth, order flow, recent price movement, where today stands
(prior close, price limits, volatility-interruption bands), and the whole market around the symbol.
Read the family cards before the feature list:
{json.dumps(_catalog_for_agent() if catalog_context is None else catalog_context, ensure_ascii=False, indent=1)}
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
    """임계 연산자의 **직접** 입력이 된 feature 이름.

    `compare(spread_bps, 20)` 은 잡고 `compare(ratio(spread_bps, x), 3)` 은 안 잡는다.
    정책이 금지하는 것은 절대 원값 조건이지 재료로 쓰는 것이 아니다.
    """
    out: set[str] = set()
    for node in _walk(expression):
        if not isinstance(node, Mapping) or node.get("op") not in {"compare", "crossover"}:
            continue
        target = node.get("input")
        if isinstance(target, Mapping) and target.get("op") == "primitive":
            out.add(str(target["primitive_id"]))
    return out


def _scale_free(target: Any) -> bool:
    """z-score 이거나, z-score 들을 부호·덧셈·뺄셈으로만 엮은 값인가.

    z-score 는 "표준편차 몇 개만큼" 이라 그 합·차·절댓값도 스케일이 없다. 생성 A/B 에서
    `add(zscore, zscore) > 숫자` 가 두 번 거절됐는데 옳은 식이었다.
    """
    if not isinstance(target, Mapping):
        return False
    op = target.get("op")
    # time_since 는 초다 — "30초" 는 어느 종목에서나 같은 시간이라 숫자로 자를 수 있다 (2026-10-26)
    if op in ("rolling_zscore", "time_since"):
        return True
    if op in {"absolute", "negate"}:
        return _scale_free(target.get("input"))
    if op in {"add", "subtract"}:
        return _scale_free(target.get("left")) and _scale_free(target.get("right"))
    return False


def _derived_threshold_problems(expression: Mapping[str, Any],
                                kinds: Mapping[str, str]) -> list[str]:
    """가공해서 만든 값은 rolling_quantile 로만 자른다.

    Catalog feature 에는 실측 범위(`observed`)가 있어 절대 숫자를 쓸 근거가 되지만,
    가공한 값에는 그 범위가 없다. 게다가 가공하는 이유가 "숫자 하나가 모든 종목에서
    맞아야 하는" 문제를 피하려는 것인데, 거기에 다시 절대 숫자를 적으면 원래 문제로
    돌아간다. rolling_quantile 은 그 값의 직전 100틱 분포에서 자르므로 절대 크기를
    몰라도 된다.

    가공은 두 가지 다다 — 같은 순간에 feature 를 합친 것(ratio·subtract)과 시간을 쓴
    것(difference·rolling_*) 모두. 원시 feature 를 그대로 비교할 때만 예외다.

    `rolling_zscore` 로 감싼 것은 예외다. 결과가 "그 값의 최근 표준편차 몇 개만큼" 이라
    안에 무엇이 들었든 종목 크기와 무관하다 — 이 규칙이 막으려는 문제를 이미 푼
    연산자다. 5차 정제에서 제안 10건이 전부 이것 때문에 거절됐고, 그 10건은 옳은
    식이었다. 부호만 바꾸는 absolute·negate 로 한 번 더 감싼 것도 같다.
    """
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
                f"{sorted(derived)} 로 가공한 값을 절대 숫자로 자른다: {cut!r}. "
                "rolling_quantile 파라미터로 자르라 — 가공한 값에는 실측 범위가 없다")
    return problems


def _causal_problems(expression: Mapping[str, Any]) -> list[str]:
    problems: list[str] = []
    try:
        catalog.validate_expression(expression, allow_unresolved=True)
        inferred = catalog.infer_expression_type(expression, allow_unresolved=True)
        if inferred.value_type not in {"boolean", "event"}:
            problems.append("entry_expression 결과가 boolean/event가 아니다")
    except (KeyError, TypeError, ValueError) as error:
        problems.append(f"entry_expression DSL 오류: {error}")
    for feature in sorted(_feature_names(expression)):
        try:
            resolved = catalog.resolve(feature)
        except (KeyError, ValueError):
            problems.append(f"Catalog에 없는 feature: {feature}")
            continue
        if resolved not in catalog.FEATURES:
            problems.append(f"Catalog에 없는 feature: {feature}")
            continue
        if not catalog.FEATURES[resolved].causal:
            problems.append(f"미래 feature는 사용할 수 없다: {feature}")
    for feature in sorted(_threshold_targets(expression)):
        problem = catalog.condition_problem(feature)
        if problem:
            problems.append(problem)
    for node in _walk(expression):
        if not isinstance(node, Mapping):
            continue
        op = str(node.get("op") or "")
        if op == "difference" and float(node.get("lag", 0)) <= 0:
            problems.append("difference lag는 0보다 커야 한다")
        if op in {"rolling_zscore", "rolling_sum", "rolling_mean", "rolling_std",
                  "rolling_min", "rolling_max", "persistence", "ema"}:
            window = int(node.get("window", 0))
            if window < 1:
                problems.append(f"{op} window는 1 이상이어야 한다")
            minimum = int(node.get("min_observations", window))
            if minimum < 1 or minimum > window:
                problems.append(f"{op} min_observations는 1..window여야 한다")
            if op == "persistence" and not 1 <= int(node.get("min_true", 0)) <= window:
                problems.append("persistence min_true는 1..window여야 한다")
        if op == "sequence":
            minimum, maximum = float(node.get("min_lag", -1)), float(node.get("max_lag", -1))
            if minimum < 0 or maximum < minimum:
                problems.append("sequence lag는 0 <= min_lag <= max_lag여야 한다")
    return problems


# 같은 가설을 몇 가지 형태로 펼칠지. 최소를 둔 이유는 실측이다 — 상한만 두면
# --strategy-count 가 커질 때 Agent 가 예산을 나눠 쓰느라 가설마다 1개씩만 낸다
# (가설 2개 요청 -> variant 5개, 가설 10개 요청 -> variant 10개, 전부 1개씩).
# 그러면 같은 가설의 표현을 견줄 수 없어 variants 가 있으나 마나가 된다.
MIN_VARIANTS_PER_HYPOTHESIS = 2
MAX_VARIANTS_PER_HYPOTHESIS = 3


def _claim_problems(raw: Mapping[str, Any], *,
                    require_state: bool = True) -> tuple[dict[str, frozenset[str]], list[str]]:
    """가설을 원자 주장으로 쪼갠 것. 각 주장은 하나의 관측을 가리킨다.

    자유 문장 `rationale` 만으로는 "이 식이 그 가설을 표현하나" 를 기계로 물을 수 없다.
    주장마다 feature 를 적게 하면 식에 쓰인 feature 와 대조할 수 있다.
    """
    claims = raw.get("claims")
    if not isinstance(claims, list) or not claims:
        return {}, ["claims가 비었다. 가설을 원자 주장으로 쪼개야 한다"]
    out: dict[str, frozenset[str]] = {}
    problems: list[str] = []
    for item in claims:
        if not isinstance(item, Mapping):
            problems.append("claim이 객체가 아니다")
            continue
        claim_id = str(item.get("claim_id") or "").strip()
        text = str(item.get("text") or "").strip()
        if not claim_id or claim_id in out:
            problems.append(f"claim_id가 없거나 중복됐다: {claim_id!r}")
            continue
        if not text:
            problems.append(f"{claim_id}.text가 비었다")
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
    """claim 의 raw 상태 선언. 재생 때 신호 참/거짓 틱의 분포를 이 식으로 비교한다."""
    if not isinstance(state, Mapping):
        return [f"{claim_id}.state가 없거나 객체가 아니다"]
    problems: list[str] = []
    if str(state.get("direction")) not in STATE_DIRECTIONS:
        problems.append(f"{claim_id}.state.direction은 {list(STATE_DIRECTIONS)} 중 하나다")
    expression = state.get("expression")
    if not isinstance(expression, Mapping):
        return [*problems, f"{claim_id}.state.expression이 객체가 아니다"]
    if _feature_names(expression):
        problems.append(f"{claim_id}.state.expression은 raw 입력만 쓴다. catalog feature 는 순환이다")
    try:
        info = catalog.infer_expression_type(expression)
        if info.value_type != "numeric":
            problems.append(f"{claim_id}.state.expression은 숫자여야 한다: {info.value_type}")
    except catalog.ExpressionError as error:
        problems.append(f"{claim_id}.state.expression 오류: {error}")
    return problems


def _tagged_nodes(expression: Any) -> list[dict[str, Any]]:
    """claim_ids 가 달린 노드들 (자기 선언). 순회 순서대로."""
    return [copy.deepcopy(node) for node in _walk(expression)
            if isinstance(node, Mapping) and node.get("claim_ids")]


def _claim_features(claim_id: str, feature: Any) -> tuple[frozenset[str], list[str]]:
    """claim 이 지목한 관측의 feature 들.

    Catalog 이름 하나이거나, 원시 필드와 등록 지표를 같은 순간에 조합한 식이다. 합치면 카탈로그에
    없던 관측을 만들 수 있다 — `ratio(bid_depth_total_5, ask_depth_total_5)` 는
    "매수 깊이가 매도보다 두껍다" 를 종목 크기와 무관하게 재는 하나의 수량이다.
    """
    if isinstance(feature, str):
        name = feature.strip()
        try:
            resolved = catalog.resolve(name)
        except (KeyError, ValueError):
            return frozenset(), [f"{claim_id}.feature가 Catalog에 없다: {name!r}"]
        if resolved not in catalog.FEATURES:
            return frozenset(), [f"{claim_id}.feature가 Catalog에 없다: {name!r}"]
        return frozenset({resolved}), []
    if not isinstance(feature, Mapping):
        return frozenset(), [f"{claim_id}.feature가 Catalog 이름도 조합식도 아니다"]
    ops = catalog.expression_ops(feature)
    outside = sorted(ops - catalog.CLAIM_OPS)
    if outside:
        return frozenset(), [
            f"{claim_id}.feature 조합에 쓸 수 없는 연산이 있다: {outside}. "
            f"claim 은 같은 순간의 수량이다. 시간 연산과 비교는 variant 쪽이다"]
    try:
        catalog.validate_expression(feature, allow_unresolved=False)
        if catalog.infer_expression_type(feature, allow_unresolved=False).value_type != "numeric":
            return frozenset(), [f"{claim_id}.feature 조합이 수량이 아니다"]
    except (KeyError, TypeError, ValueError) as error:
        return frozenset(), [f"{claim_id}.feature 조합 DSL 오류: {error}"]
    names = catalog.observation_sources(feature)
    for name in _feature_names(feature):
        try:
            resolved = catalog.resolve(name)
        except (KeyError, ValueError):
            return frozenset(), [f"{claim_id}.feature 조합에 Catalog에 없는 feature: {name}"]
        if resolved not in catalog.FEATURES:
            return frozenset(), [f"{claim_id}.feature 조합에 Catalog에 없는 feature: {name}"]
        if not catalog.FEATURES[resolved].causal:
            return frozenset(), [f"{claim_id}.feature 조합에 미래를 보는 feature: {resolved}"]
    if not names:
        return frozenset(), [f"{claim_id}.feature 조합이 feature를 하나도 안 쓴다"]
    return frozenset(names), []


def _variant_problems(raw: Mapping[str, Any], claims: Mapping[str, frozenset[str]],
                      expected_count: int | None = None) -> list[str]:
    """variant 는 같은 가설의 **다른 표현**이어야 한다. 이름만 바꾼 것은 거절한다."""
    variants = raw.get("variants")
    if not isinstance(variants, list) or not variants:
        return ["variants가 비었다"]
    problems: list[str] = []
    if expected_count is not None and len(variants) != expected_count:
        problems.append(f"variant는 정확히 {expected_count}개여야 한다: {len(variants)}개")
    elif expected_count is None and not MIN_VARIANTS_PER_HYPOTHESIS <= len(variants) <= MAX_VARIANTS_PER_HYPOTHESIS:
        problems.append(f"variant는 {MIN_VARIANTS_PER_HYPOTHESIS}개 이상 "
                        f"{MAX_VARIANTS_PER_HYPOTHESIS}개 이하다: {len(variants)}개")
    seen_ids: set[str] = set()
    seen_representations: set[str] = set()
    for item in variants:
        if not isinstance(item, Mapping):
            problems.append("variant가 객체가 아니다")
            continue
        vid = str(item.get("variant_id") or "").strip()
        label = f"variant[{vid or '?'}]"
        if not vid or vid in seen_ids:
            problems.append(f"variant_id가 없거나 중복됐다: {vid!r}")
            continue
        seen_ids.add(vid)
        representation = str(item.get("representation") or "")
        if representation not in catalog.REPRESENTATIONS:
            problems.append(f"{label}.representation이 허용값 밖이다: {representation!r}")
        elif representation in seen_representations:
            problems.append(
                f"{label}.representation이 다른 variant와 같다: {representation}. "
                "같은 가설의 다른 표현이어야 한다")
        else:
            seen_representations.add(representation)
        expression = item.get("entry_expression")
        if not isinstance(expression, Mapping):
            problems.append(f"{label}.entry_expression이 객체가 아니다")
            continue
        if (representation in catalog.REPRESENTATIONS
                and not catalog.representation_matches(representation, expression)):
            problems.append(
                f"{label}이 {representation}이라고 했는데 식이 그 형태가 아니다: "
                f"{sorted(catalog.expression_ops(expression))}")
        cited = [str(c) for c in (item.get("claim_ids") or [])]
        missing = sorted(set(cited) - set(claims))
        if not cited:
            problems.append(f"{label}.claim_ids가 비었다")
        elif missing:
            problems.append(f"{label}.claim_ids가 없는 claim을 가리킨다: {missing}")
        # 말과 식의 기계적 대조 — 식에 쓴 feature 는 인용한 주장의 feature 여야 한다.
        allowed = {name for c in cited if c in claims for name in claims[c]}
        used = catalog.observation_sources(expression)
        extra = sorted(used - allowed)
        if extra and allowed:
            problems.append(
                f"{label}의 식이 인용하지 않은 주장의 feature를 쓴다: {extra}. "
                f"claim_ids에 넣거나 식에서 빼라")
        problems.extend(_claim_node_problems(label, expression, cited, claims))
    return problems


def _claim_node_problems(label: str, expression: Mapping[str, Any], cited: Sequence[str],
                         claims: Mapping[str, frozenset[str]]) -> list[str]:
    """claim → node 자기 선언. 인용한 claim 마다 그것을 구현한 불리언 노드에 `claim_ids` 를 단다.

    사후에 식을 거꾸로 해석하지 않으려고 생성 시점에 받아 둔다. 나중에 재구성한 signal 을
    바로 이 노드들과 틱마다 대조한다.
    """
    problems: list[str] = []
    tagged: set[str] = set()
    for node in _walk(expression):
        if not isinstance(node, Mapping) or "claim_ids" not in node:
            continue
        ids = node["claim_ids"]
        if not isinstance(ids, list) or not ids or not all(isinstance(c, str) for c in ids):
            problems.append(f"{label}의 노드 claim_ids는 비지 않은 문자열 목록이어야 한다")
            continue
        unknown = sorted(set(ids) - set(cited))
        if unknown:
            problems.append(f"{label}의 노드가 variant가 인용하지 않은 claim을 단다: {unknown}")
        try:
            boolean = catalog.infer_expression_type(node, allow_unresolved=True).value_type in ("boolean", "event")
        except catalog.ExpressionError as error:
            problems.append(f"{label}의 claim_ids {ids} 표현식 오류: {error}")
            continue
        if not boolean:
            problems.append(f"{label}의 claim_ids {ids}가 불리언 노드가 아닌 곳에 달렸다: {node.get('op')}")
        allowed = {name for c in ids if c in claims for name in claims[c]}
        used = catalog.observation_sources(node)
        for claim_id in ids:
            if claim_id in claims and not used.intersection(claims[claim_id]):
                problems.append(f"{label}의 노드가 {claim_id}의 관측 입력을 쓰지 않는다")
        extra = sorted(used - allowed)
        if extra and allowed:
            problems.append(f"{label}의 claim_ids {ids} 노드가 그 claim에 없는 feature를 쓴다: {extra}")
        tagged.update(ids)
    untagged = sorted(set(cited) - tagged)
    if untagged:
        problems.append(f"{label}이 인용한 claim을 구현한 노드에 claim_ids를 달지 않았다: {untagged}")
    return problems


def _path_prediction_problems(raw: Mapping[str, Any], *, required: bool) -> list[str]:
    """예측은 원장 열과 1:1 인 범주값이어야 채점된다. 자유 문장은 받지 않는다."""
    value = raw.get("path_prediction")
    if value is None:
        return ["path_prediction이 없다"] if required else []
    if not isinstance(value, Mapping):
        return ["path_prediction이 객체가 아니다"]
    problems: list[str] = []
    for name, allowed in PA.FIELDS.items():
        actual = value.get(name)
        if actual is None:
            problems.append(f"path_prediction에 {name}이 없다")
        elif str(actual) not in allowed:
            problems.append(f"path_prediction.{name}이 허용값 밖이다: {actual!r}")
    for name in sorted(set(value) - set(PA.FIELDS)):
        problems.append(f"path_prediction에 모르는 항목이 있다: {name}")
    return problems


def _state_exit_parts(expression: Mapping[str, Any],
                      parameters: Mapping[str, Mapping[str, Any]]) -> tuple[list[Mapping[str, Any]], list[str]]:
    """상태 청산식을 시장 부분식들과 포지션 비교로 가른다. 포지션 비교는 여기서 검사한다.

    포지션 비교는 식 맨 위이거나 `all`/`any` 아래에만 온다 — 엔진이 그 구조로만 보유 중에 푼다.
    문턱은 숫자이거나 literal 파라미터다 (분위 문턱은 하루치 분포가 없어 못 쓴다).
    """
    if not isinstance(expression, Mapping):
        return [], ["state_exit_expression 의 노드가 객체가 아니다"]
    op = expression.get("op")
    if op == contract.POSITION_OP:
        problems = []
        if expression.get("field") not in contract.POSITION_FIELDS:
            problems.append(f"position.field 는 {list(contract.POSITION_FIELDS)} 중 하나다: {expression.get('field')!r}")
        if expression.get("comparator") not in contract.POSITION_COMPARATORS:
            problems.append(f"position.comparator 는 {list(contract.POSITION_COMPARATORS)} 중 하나다")
        value = expression.get("value")
        if isinstance(value, str) and value.startswith(UNRESOLVED):
            kind = (parameters.get(value.removeprefix(UNRESOLVED)) or {}).get("kind")
            if kind not in (None, "literal"):
                problems.append(f"position 문턱 {value} 는 literal 파라미터여야 한다 (rolling_quantile 은 못 쓴다)")
        elif isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            problems.append("position.value 는 유한한 숫자나 UNRESOLVED literal 이다")
        return [], problems
    if op in ("all", "any") and contract.has_position_terms(expression):
        markets, problems = [], []
        args = expression.get("args")
        if not isinstance(args, list) or not args:
            return [], [f"state_exit_expression 의 {op} 에 args 가 없다"]
        for arg in args:
            part, more = _state_exit_parts(arg, parameters)
            markets += part
            problems += more
        return markets, problems
    if contract.has_position_terms(expression):
        return [], [f"position 비교는 식 맨 위나 all/any 바로 아래에만 쓸 수 있다 ({op} 안에서 못 쓴다)"]
    return [expression], []


def validate_strategy(raw: Mapping[str, Any], *,
                      require_path_prediction: bool = True) -> tuple[dict[str, Any] | None,
                                                                     list[str]]:
    problems: list[str] = []
    strategy_id = str(raw.get("strategy_id") or "").strip()
    if not strategy_id:
        problems.append("strategy_id가 없다")
    expression = catalog.normalize_expression(raw.get("entry_expression"))
    if not isinstance(expression, Mapping):
        problems.append("entry_expression이 객체가 아니다")
        return None, problems
    if "execution_grid" in raw:
        problems.append("execution_grid는 사용할 수 없다. 정본 실행 규칙이 고정된다")
    if "side" in raw or "exit_expression" in raw:
        problems.append("side와 청산식은 전략 입력이 아니다. LONG과 정본 청산식이 고정된다")
    if raw.get("entry_price") is not None and raw["entry_price"] not in catalog.ENTRY_PRICES:
        problems.append(f"entry_price 가 진입 가격 카탈로그 밖이다: {raw['entry_price']!r}")
    # 상태 청산: 보유 중 이 식이 참이 되면 하한 실행으로 나간다. 진입식과 같은 어휘·같은 임계 규칙
    state_exit = raw.get("state_exit_expression")
    if state_exit is not None:
        state_exit = catalog.normalize_expression(state_exit)
        if not isinstance(state_exit, Mapping):
            problems.append("state_exit_expression이 객체가 아니다")
            state_exit = None

    parameters: dict[str, dict[str, Any]] = {}
    for item in raw.get("parameters") or []:
        if not isinstance(item, Mapping):
            problems.append("parameter가 객체가 아니다")
            continue
        name, kind = str(item.get("name") or ""), str(item.get("kind") or "")
        values = list(item.get("values") or [])
        if not name or name in parameters:
            problems.append(f"parameter 이름이 없거나 중복됐다: {name!r}")
            continue
        if kind not in PARAMETER_KINDS:
            problems.append(f"지원하지 않는 parameter kind: {kind!r}")
            continue
        if not values:
            problems.append(f"parameter grid가 비었다: {name}")
            continue
        try:
            floats = [float(value) for value in values]
        except (TypeError, ValueError):
            problems.append(f"parameter 값이 숫자가 아니다: {name}")
            continue
        if any(isinstance(value, bool) for value in values) or not all(
                math.isfinite(value) for value in floats):
            problems.append(f"parameter 값이 유한하지 않다: {name}")
            continue
        numeric = [int(value) if value.is_integer() else value for value in floats]
        if kind == "rolling_quantile" and not all(0.0 <= value < 1.0 for value in floats):
            problems.append(f"rolling_quantile은 0 이상 1 미만이어야 한다: {name}")
        parameters[name] = {"name": name, "kind": kind, "values": numeric}
    problems.extend(_path_prediction_problems(raw, required=require_path_prediction))
    parent_nodes = raw.get("parent_claim_nodes") or []
    placeholders = (_placeholder_names(expression) | _placeholder_names(parent_nodes)
                    | (_placeholder_names(state_exit) if state_exit else set()))
    if placeholders != set(parameters):
        problems.append(
            f"UNRESOLVED 자리와 parameter가 다르다: expression={sorted(placeholders)}, "
            f"parameters={sorted(parameters)}")
    # 같은 rolling_quantile 이름은 한 입력에만 붙는다. 입력마다 분위 컷이 다르므로 두 입력에
    # 같은 이름을 쓰면 재생이 "서로 다른 tick 기준" 으로 멈춘다 — 검사에서 못 잡으면 그 unit 의
    # 격자 전체가 BACKTEST_ERROR 로 죽는다 (사전등록 2차 W2b: 18개 중 13개, 시도 630회).
    bound: dict[str, set[str]] = {}
    # 상태 청산식은 포지션 비교를 떼고 남은 시장 부분식만 진입식과 같은 검사를 받는다
    state_markets, position_problems = (_state_exit_parts(state_exit, parameters) if state_exit
                                        else ([], []))
    problems.extend(position_problems)
    for node in itertools.chain(_walk(expression), *(_walk(m) for m in state_markets)):
        if not isinstance(node, Mapping) or node.get("op") not in {"compare", "crossover"}:
            continue
        cut = node.get("value") if node.get("op") == "compare" else node.get("threshold")
        if isinstance(cut, str) and cut.startswith(catalog.UNRESOLVED_PREFIX):
            bound.setdefault(cut.removeprefix(catalog.UNRESOLVED_PREFIX), set()).add(
                json.dumps(node.get("input"), sort_keys=True))
    for name, inputs in sorted(bound.items()):
        if len(inputs) > 1 and parameters.get(name, {}).get("kind") == "rolling_quantile":
            problems.append(
                f"rolling_quantile 파라미터 {name} 를 서로 다른 입력 {len(inputs)}곳에 썼다. "
                "분위 컷은 입력마다 다르므로 이름을 나눠라")
    for target in (expression, *state_markets):
        problems.extend(_derived_threshold_problems(
            target, {name: str(item["kind"]) for name, item in parameters.items()}))
    literal_parameters = [item for item in parameters.values() if item["kind"] == "literal"]
    names = [str(item["name"]) for item in literal_parameters]
    grids = [list(item["values"]) for item in literal_parameters]
    combinations = itertools.product(*grids) if grids else [()]
    for combination in combinations:
        candidate = _replace_literals(expression, dict(zip(names, combination)))
        problems.extend(_causal_problems(candidate))
        for market in state_markets:
            problems.extend(f"state_exit_expression: {problem}" for problem in
                            _causal_problems(_replace_literals(market, dict(zip(names, combination)))))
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
        # 가설 계보. 같은 hypothesis_id 를 가진 전략들은 한 가설의 다른 표현이다.
        "hypothesis_id": (str(raw["hypothesis_id"]) if raw.get("hypothesis_id") else None),
        "representation": (str(raw["representation"]) if raw.get("representation") else None),
        "claims": ([dict(c) for c in raw["claims"]] if isinstance(raw.get("claims"), list)
                   else None),
        "claim_ids": ([str(c) for c in raw["claim_ids"]]
                      if isinstance(raw.get("claim_ids"), list) else None),
        "parent_claim_nodes": (copy.deepcopy(list(parent_nodes)) if parent_nodes else None),
        "priority": ([str(x) for x in raw["priority"]] if isinstance(raw.get("priority"), list) else None),
        **({"exit": dict(raw["exit"])} if isinstance(raw.get("exit"), Mapping) else {}),
        **({"state_exit_expression": dict(state_exit)} if state_exit else {}),
        **({"entry_price": str(raw["entry_price"])} if raw.get("entry_price") is not None else {}),
    }), []


def expand_hypothesis(raw: Mapping[str, Any], *,
                      expected_count: int | None = None,
                      require_state: bool = True) -> tuple[list[dict[str, Any]], list[str]]:
    """가설 하나를 variant 마다 전략 하나로 펼친다.

    아래 단계(Optuna·Refinement·동결·재생)는 그대로 둔다. 펼친 전략은 예전과 같은
    모양이고, `hypothesis_id`·`representation`·`claims` 로 계보만 더 붙는다.
    같은 가설의 variant 들은 `path_prediction` 을 공유한다 — 예측은 가설 수준의
    주장이지 표현 수준의 주장이 아니다.
    """
    raw = catalog.normalize_expression(raw)
    base = str(raw.get("strategy_id") or "").strip()
    if not base:
        return [], ["strategy_id가 없다"]
    claims, problems = _claim_problems(raw, require_state=require_state)
    problems = list(problems) + _variant_problems(raw, claims, expected_count)
    priority = raw.get("priority")
    if priority is not None:
        problems.extend(_priority_problems(priority))
    if raw.get("entry_price") is not None and raw["entry_price"] not in catalog.ENTRY_PRICES:
        problems.append(f"entry_price 가 진입 가격 카탈로그 밖이다: {raw['entry_price']!r} (허용 {list(catalog.ENTRY_PRICES)})")
    if raw.get("exit") is not None:
        from .refinement import exit_problem
        if (problem := exit_problem(raw["exit"])) is not None:
            problems.append(f"exit 가 청산 카탈로그와 맞지 않는다: {problem}")
    if problems:
        return [], problems
    shared = {
        "title": str(raw.get("title") or base),
        "rationale": str(raw.get("rationale") or ""),
        "claims": [dict(item) for item in raw["claims"]],
        "path_prediction": raw.get("path_prediction"),
        # 신호 강도로 쓸 feature. 가설 수준이라 variant 가 공유한다. 없으면 카탈로그 기본값.
        "priority": ([catalog.resolve(str(x)) for x in priority] if priority else None),
        # 가설 수준 청산. variant 가 공유한다. 없으면 칸이 없고 run 의 기본 청산 (예전 해시 그대로)
        **({"exit": dict(raw["exit"])} if raw.get("exit") is not None else {}),
        **({"entry_price": str(raw["entry_price"])} if raw.get("entry_price") is not None else {}),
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
            **({"state_exit_expression": dict(item["state_exit_expression"])}
               if isinstance(item.get("state_exit_expression"), Mapping) else {}),
        })
    return out, []


def _priority_problems(priority: Any) -> list[str]:
    """`priority` 는 조건으로 쓸 수 있는 catalog feature 이름 1~2개다. 공식이 아니다."""
    if not isinstance(priority, list) or not 1 <= len(priority) <= 2 or not all(isinstance(x, str) for x in priority):
        return ["priority는 catalog feature 이름 1~2개의 목록이어야 한다"]
    problems = []
    for name in priority:
        if catalog.resolve(name) not in catalog.FEATURES:
            problems.append(f"priority feature 가 카탈로그에 없다: {name}")
        elif catalog.condition_problem(name):
            problems.append(f"priority 로 쓸 수 없는 feature 다: {name}")
    if len(set(catalog.resolve(x) for x in priority)) != len(priority):
        problems.append("priority feature 가 중복됐다")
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
        if op in {"lag", "difference"} and str(node.get("time_basis")) == "tick":
            warmup = max(warmup, int(node.get("lag") or 0))
        if op in {"rolling_zscore", "rolling_sum", "rolling_mean", "rolling_std",
                  "rolling_min", "rolling_max", "persistence", "ema"} \
                and str(node.get("time_basis")) == "tick":
            warmup = max(warmup, int(node.get("window") or 0))
        if op == "sequence" and str(node.get("time_basis")) == "tick":
            warmup = max(warmup, int(node.get("max_lag") or 0))
    return warmup


def _contract(strategy: Mapping[str, Any], values: Mapping[str, float]) -> dict[str, Any]:
    kinds = {str(item["name"]): str(item["kind"]) for item in strategy["parameters"]}
    literals = {name: value for name, value in values.items() if kinds[name] == "literal"}
    expression = _replace_literals(strategy["entry_expression"], literals)
    state_exit = (_replace_literals(strategy["state_exit_expression"], literals)
                  if strategy.get("state_exit_expression") else None)
    interfaces = {}
    for name, kind in kinds.items():
        if kind != "rolling_quantile":
            continue
        interfaces[name] = {
            "status": "SEARCHABLE", "value": None, "role": "signal_threshold",
            "threshold_source": {"kind": catalog.THRESHOLD_ROLLING_PRIOR_100_TICKS_QUANTILE},
        }
    # 선언: 부모 노드(정제 자식) 가 있으면 그것, 없으면 이 식의 태그 노드. 상태식은 claims 에서.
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
            **({"observed_pattern": strategy["observed_pattern"]} if strategy.get("observed_pattern") else {}),
            "warmup_ticks": max(_warmup_ticks(expression, bool(interfaces)),
                                _warmup_ticks(state_exit, bool(interfaces)) if state_exit else 0),
            **({"state_exit": state_exit} if state_exit else {}),
            # 진입 지정가 자리. 없으면 BID1 (예전 해시 그대로)
            **({"entry_price": str(strategy["entry_price"])} if strategy.get("entry_price") else {}),
            # 우선순위 규칙이 켜진 계좌가 신호 강도를 재는 feature. 가설이 안 내면 기본값.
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


