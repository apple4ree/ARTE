"""발굴 구간에서 주문·손익을 보지 않고 두 지표의 반복 변화 경로를 찾는다."""
import json
from itertools import combinations
from pathlib import Path

import numpy as np

from . import catalog, contract, data, market_wide
from .agents import journal, runtime
from .config import BACKTEST_CACHE_ROOT, TICK_ROOT, read_json, sha256_json, write_json


FEATURES = ("book_imbalance", "spread_ticks", "mid_return_20t_bps", "signed_aggr_flow_20")
STEPS = (20, 100)


def _features(arrays, include_market):
    names = FEATURES + (("market_signed_flow_60s",) if include_market else ())
    values = catalog.compute_features(names, catalog.Book(arrays))
    if "signed_aggr_flow_20" in values:
        volume = np.asarray(arrays["buy_volume"]) + np.asarray(arrays["sell_volume"])
        values["signed_aggr_flow_20"][~(catalog.rolling_sum(volume, 20) > 0)] = np.nan
    return values


def _paths(values, step, anchors=None):
    # t-2k, t-k, t 의 두 변화 부호를 0~8로 부호화한다. 앞 20틱은 준비 구간.
    if anchors is None:
        anchors = np.arange(20 + 2 * step, len(values), 2 * step + 1)
    a, b, c = values[anchors - 2 * step], values[anchors - step], values[anchors]
    valid = np.isfinite(a) & np.isfinite(b) & np.isfinite(c)
    code = np.full(len(anchors), -1, dtype=np.int8)
    code[valid] = (np.sign(b[valid] - a[valid]) + 1) * 3 + np.sign(c[valid] - b[valid]) + 1
    return anchors, code


def pattern_matches(engine, pattern, signal):
    """발굴과 같은 두 변화 부호를 실제 신호 틱에서만 대조한다. -1은 관측 불가."""
    step = pattern["step_ticks"]
    ticks = np.flatnonzero(signal)
    # 발굴 표본의 시작점과 별개로 실제 판단에는 t-2k까지 유효한 값이 필요하다.
    ticks = ticks[ticks >= 2 * step]
    match = np.full(len(signal), -1, dtype=np.int8)
    valid = np.ones(len(ticks), dtype=bool)
    same = valid.copy()
    for key in ("signal", "context"):
        try:
            series = engine.evaluate(pattern[key])
        except (KeyError, IndexError):
            return match
        _, codes = _paths(series, step, ticks)
        first, second = pattern["changes"][key]
        valid &= codes >= 0
        same &= codes == (first + 1) * 3 + second + 1
    match[ticks[valid]] = same[valid]
    return match


def _directions(code):
    return [code // 3 - 1, code % 3 - 1]


def discover(members_by_date, root, *, plan=None):
    """Read one symbol-day at a time. Keep counts and at most two examples per path."""
    counts, totals, coverage = {}, {}, {}
    loaded = missing = unavailable = 0
    steps = [plan["step_ticks"]] if plan else STEPS
    for date, members in sorted(members_by_date.items()):
        # 다른 데이터 루트의 시장 집계를 섞거나 발굴 중 전 종목 캐시를 새로 만들지 않는다.
        include_market = (Path(root).resolve() == Path(TICK_ROOT).resolve()
                          and market_wide._cache_path(date, BACKTEST_CACHE_ROOT).is_file())
        for symbol in sorted(set(members)):
            try:
                arrays, _ = data.load(symbol, date, root)
            except FileNotFoundError:
                missing += 1
                continue
            if plan:
                try:
                    values = _evaluate(plan, arrays, include_market)
                except (KeyError, IndexError):
                    unavailable += 1
                    continue
            else:
                values = _features(arrays, include_market)
            loaded += 1
            for name, series in values.items():
                if np.isfinite(series).any():
                    coverage[name] = coverage.get(name, 0) + 1
            for step in steps:
                paths = {name: _paths(series, step) for name, series in values.items()}
                for left, right in combinations(paths, 2):
                    anchors, a = paths[left]
                    _, b = paths[right]
                    valid = (a >= 0) & (b >= 0)
                    if "quote_segment" in arrays:
                        segment = arrays["quote_segment"]
                        valid &= segment[anchors] == segment[anchors - 2 * step - 20]
                    pair = (left, right, step)
                    totals[pair] = totals.get(pair, 0) + int(valid.sum())
                    codes, first, frequencies = np.unique(
                        a[valid] * 9 + b[valid], return_index=True, return_counts=True)
                    ticks = anchors[valid][first]
                    for code, tick, n in zip(codes.tolist(), ticks.tolist(), frequencies.tolist()):
                        if code == 4 * 9 + 4:  # 두 지표 모두 정지
                            continue
                        key = (pair, code)
                        if key not in counts:
                            counts[key] = {"step_ticks": step,
                                "changes": {left: _directions(code // 9), right: _directions(code % 9)},
                                "occurrences": 0, "symbol_days": 0, "examples": []}
                        row = counts[key]
                        row["occurrences"] += n
                        row["symbol_days"] += 1
                        if len(row["examples"]) < 2:
                            row["examples"].append({"symbol": symbol, "date": date, "anchor_tick": tick})
            del arrays, values
    if not loaded and not unavailable:
        raise ValueError("Market Discovery에서 읽을 수 있는 발굴 구간 종목·날짜가 없다")
    patterns = [{**row, "observed_windows": totals[pair]} for (pair, _), row in counts.items()
                if row["occurrences"] >= 3]
    patterns.sort(key=lambda row: (-row["symbol_days"], -row["occurrences"]))
    return {"schema": "market_discovery.v1", "dates": sorted(members_by_date),
            "loaded_symbol_days": loaded, "missing_symbol_days": missing, "feature_symbol_days": coverage,
            **({"unavailable_symbol_days": unavailable} if plan else {}),
            "steps_ticks": list(steps), "min_occurrences": 3, "patterns": patterns[:8]}


def _evaluate(plan, arrays, include_market):
    engine = contract.ExpressionRuntime(arrays)
    values = {}
    for key in ("signal", "context"):
        expression = plan[key]
        for source in catalog.observation_sources(expression):
            if source.startswith("raw:") and "[" in source:
                field, level = source[4:-1].split("[")
                if int(level) > arrays[field].shape[1]:
                    raise KeyError(source)
            if source in catalog.FEATURES and catalog.FEATURES[source].scope == "market" and not include_market:
                raise KeyError(source)
        values[key] = engine.evaluate(expression)
    return values


def _proposal(path, role, prompt, request, runner, parse):
    """같은 요청은 저장된 결정으로 재개한다. 잘못된 식은 원인과 함께 한 번 다시 요청한다."""
    identity = sha256_json([role, request.model, request.effort, prompt])
    if path.is_file():
        saved = read_json(path)
        if saved["identity"] != identity:
            raise ValueError(f"{path.name}의 관측 요청이 변경됐다. 새 실행 폴더를 사용한다")
        return parse(saved["response"]), saved["invocation"]["call_id"]
    for attempt in range(2):
        reply, call = runtime.invoke(runner, role=role, prompt=prompt, model=request.model, effort=request.effort)
        try:
            result = parse(reply)
        except (TypeError, ValueError, KeyError) as exc:
            journal.record("observation_rejected", role=role, call_id=call.call_id, error=str(exc),
                           response=reply)
            if attempt:
                raise
            prompt += "\nCorrect this response " + json.dumps(reply, ensure_ascii=False) + "\nError: " + str(exc)
            continue
        write_json(path, {"identity": identity, "response": reply, "invocation": call.as_dict()})
        journal.artifact_saved(path)
        return result, call.call_id


def _plan(reply, history):
    plan = catalog.normalize_expression({k: reply[k] for k in ("signal", "context", "step_ticks", "reason")})
    if type(plan["step_ticks"]) is not int or plan["step_ticks"] < 1:
        raise ValueError("step_ticks는 양의 정수다")
    if not isinstance(plan["reason"], str) or not plan["reason"].strip():
        raise ValueError("관측 이유가 필요하다")
    for key in ("signal", "context"):
        expr = plan[key]
        info = catalog.infer_expression_type(expr)
        for node in catalog._walk_expression(expr):
            if not isinstance(node, dict):
                continue
            if "window" in node and not 1 <= node.get("min_observations", 1) <= node["window"]:
                raise ValueError("1 <= min_observations <= window")
            if node.get("op") in ("sequence", "sequence_once") and not 0 <= node["min_lag"] <= node["max_lag"]:
                raise ValueError("0 <= min_lag <= max_lag")
        sources = catalog.observation_sources(expr)
        if info.value_type != "numeric" or not sources:
            raise ValueError("시세 입력을 읽는 수치 식만 쓸 수 있다")
        for source in sources:
            if source in catalog.FEATURES and not catalog.FEATURES[source].causal:
                raise ValueError(f"시점 이후의 입력은 쓸 수 없다: {source}")
        if key == "signal" and catalog.expression_ops(expr) - catalog.CLAIM_OPS:
            raise ValueError("signal은 가설에서 사용할 수 있는 관측식이어야 한다")
    if plan["signal"] == plan["context"]:
        raise ValueError("두 관측식이 동일하다")
    if any(all(plan[k] == row["plan"][k] for k in ("signal", "context", "step_ticks")) for row in history):
        raise ValueError("이전 관측식 또는 간격을 수정한다")
    return plan


def explore(members, root, request, runner, output):
    """Agent가 발굴 결과를 읽고 다음 관측식과 샘플 간격을 설계한다."""
    vocab = catalog.agent_vocabulary(policy=catalog.agent_causal_policy())
    menu = {"raw": vocab["raw_fields"], "signal_ops": sorted(catalog.CLAIM_OPS),
            "features": [f["name"] for f in vocab["features"]],
            "operators": [{k: op[k] for k in ("op", "required", "domains")} for op in vocab["operators"]]}
    scope = sha256_json({date: sorted(items) for date, items in members.items()})
    history = []
    for i in range(1, request.observation_rounds + 1):
        prompt = """Design one causal observation pair for tick-market discovery. Return only JSON with keys
signal, context, step_ticks, reason (Korean). Both expressions must be different numeric DSL trees.
Design your own signal using signal_ops. Prefer combining raw inputs. Use raw field and level 1..10
for book arrays, no level for scalars. A registered feature uses op primitive and primitive_id.
Context may also use rolling operators. Choose a positive integer tick spacing. At t-2k, t-k, t
we count pairs of successive change signs -1,0,1 in non-overlapping windows. No outcomes are given.
On later rounds use measured counts and coverage to change the expressions or spacing and explain why.
Use only this input. No tools, files or code execution.
"""
        prompt += json.dumps({"catalog": menu, "scope": scope, "previous_rounds": history}, ensure_ascii=False)
        plan, call = _proposal(output / f"observation_{i:02}.json", "market_observation_design",
                               prompt, request, runner, lambda reply: _plan(reply, history))
        report = discover(members, root, plan=plan)
        for rank, pattern in enumerate(report["patterns"], 1):
            pattern["pattern_id"] = f"R{i}P{rank}"
        row = {"round": i, "plan": plan, **report}
        history.append(row)
        journal.record("market_observed", observation=row, call_id=call)
        result = {"schema": "market_discovery.v2", "dates": sorted(members), "rounds": history}
        write_json(output / "market_discovery.json", result)
    return result
