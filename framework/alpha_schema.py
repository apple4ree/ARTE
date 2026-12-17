"""발굴 관측에서 경제적 가설을 만들고 기존 전략 DSL에 연결한다."""
import json

from . import catalog
from .agents import journal
from .config import sha256_json, write_json
from .market_discovery import _proposal


def _schemas(reply, patterns, count):
    rows = reply.get("schemas")
    if not isinstance(rows, list) or len(rows) != count:
        raise ValueError(f"schemas에 가설 {count}개가 필요하다")
    result = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or row.get("pattern_id") not in patterns:
            raise ValueError("발굴한 pattern_id를 인용해야 한다")
        fields = {}
        for key in ("event", "context", "direction", "output"):
            if not isinstance(row.get(key), str) or not row[key].strip():
                raise ValueError(f"{key} 설명이 없다")
            fields[key] = row[key].strip()
        qualities = row.get("qualities")
        if (not isinstance(qualities, list) or not 1 <= len(qualities) <= 3
                or not all(isinstance(q, str) and q.strip() for q in qualities)):
            raise ValueError("qualities는 관측 가능한 성질 1~3개의 목록이다")
        fields["qualities"] = [q.strip() for q in qualities]
        identity = "AS-" + sha256_json({**fields, "qualities": sorted(fields["qualities"])})[:16]
        if identity in seen:
            raise ValueError("동일한 가설을 반복했다")
        seen.add(identity)
        result.append({"schema_id": identity, "pattern_id": row["pattern_id"], **fields})
    return result


def generate(report, request, runner, output):
    patterns = {p["pattern_id"] for r in report["rounds"] for p in r["patterns"]}
    if not patterns:
        raise ValueError("반복 관측된 패턴이 없어 가설 생성을 중단한다. market_discovery.json을 확인한다")
    prompt = f"""Use only these discovery measurements. No tools. Propose {request.strategy_count} distinct
testable economic hypotheses for LONG entries. Return only JSON with a schemas array in Korean.
Keep all keys in English. Each array item has SIX required keys including pattern_id at top level.
JSON format: {{"schemas":[{{"pattern_id":"<id>","event":"...","context":"...","qualities":["..."],
"direction":"...","output":"..."}}]}}. Replace <id> with one of {sorted(patterns)}.
Five economic fields:
event (observed signal changes), context (simultaneous context changes), qualities (list of 1-3
observable properties), direction (hypothesized price response and mechanism), output (entry signal).
Directions in changes are successive signs -1 down, 0 flat, +1 up, separated by step_ticks.
These signs measure differences only. A rising imbalance may still be negative.
Do not claim dominance, a zero crossing or a magnitude from change signs alone.
Distinguish observations from predictions. Counts are neither fills nor profit evidence.
Do not introduce measurements absent from the cited pattern.\n""" + json.dumps(report, ensure_ascii=False)
    rows, call = _proposal(output / "alpha_schema_agent.json", "alpha_schema_generation", prompt,
                           request, runner, lambda reply: _schemas(reply, patterns, request.strategy_count))
    for row in rows:
        row["observed_pattern"] = observed_pattern(report, row["pattern_id"])
    path = output / "alpha_schema.json"
    write_json(path, {"schema": "alpha_schema.v1", "schemas": rows})
    journal.artifact_saved(path)
    for row in rows:
        journal.record("schema_recorded", schema=row, call_id=call)
    return rows


def observed_pattern(report, pattern_id):
    for row in report["rounds"]:
        for pattern in row["patterns"]:
            if pattern["pattern_id"] == pattern_id:
                return {"pattern_id": pattern_id, "step_ticks": pattern["step_ticks"],
                        "changes": pattern["changes"], "signal": row["plan"]["signal"],
                        "context": row["plan"]["context"]}
    raise ValueError("발굴한 pattern_id를 인용해야 한다")


def pattern_alignment(frame, strategy):
    """진입 판단 시점의 원형 일치 여부. 체결 시점의 재측정은 하지 않는다."""
    pattern = strategy.get("observed_pattern")
    if not pattern:
        return None
    def counts(rows):
        column = rows.get("pattern_match")
        measured = int(column.count()) if column is not None else 0
        matched = int(column.sum()) if measured else 0
        return {"total": len(rows), "matched": matched, "different": measured - matched,
                "unknown": len(rows) - measured}
    return {"pattern_id": pattern["pattern_id"], "decisions": counts(frame),
            "fills": counts(frame.loc[frame["status"].eq("FILLED")])}


def instructions(schemas):
    if not schemas:
        return ""
    return """
Implement exactly one hypothesis per supplied schema in the listed order. Include schema_id
in each strategy next to strategy_id. Variants share this schema. Use the cited round’s signal
expression in every entry_expression and cite it in claims. You can insert {"op":"observed_signal"}
as a shorthand anywhere a numeric expression is allowed. It expands to the exact numeric DSL.
{"op":"observed_context"} expands to the context expression. Use only raw inputs for state.
COMPOSITE applies when a single cut combines multiple distinct raw inputs, even within a shorthand.
Use PRE_ANCHOR_CHANGE and PERSISTENCE for two different temporal forms when suitable.
Keep the pattern's event, context and time scale in the strategy rationale. Do not infer profitability.
Use observed_pattern as the measured reference. Changes are not levels or zero crossings.
Implement both successive changes of both expressions in the first variant. Explain any
relaxation in the other variants. Their actual entry ticks are compared to the same reference.
Schemas:
""" + json.dumps(schemas, ensure_ascii=False)


def bind(hypothesis, schema, report):
    """관측식 참조를 실행 전에 펼친다. 결과에는 기존 DSL만 남는다."""
    if hypothesis.get("schema_id") != schema["schema_id"]:
        raise ValueError(f"schema_id는 {schema['schema_id']}여야 한다")
    plan = next(row["plan"] for row in report["rounds"]
                if any(p["pattern_id"] == schema["pattern_id"] for p in row["patterns"]))

    def expand(value):
        if isinstance(value, list):
            return [expand(item) for item in value]
        if isinstance(value, dict):
            for key in ("signal", "context"):
                if value == {"op": "observed_" + key}:
                    return plan[key]
            return {k: expand(v) for k, v in value.items()}
        return value

    def contains_signal(expr):
        if isinstance(expr, list):
            return any(contains_signal(item) for item in expr)
        if not isinstance(expr, dict):
            return False
        if expr == plan["signal"]:
            return True
        op = catalog.OPERATORS.get(str(expr.get("op")))
        return bool(op and any(contains_signal(expr.get(k)) for k in op.inputs))

    result = catalog.normalize_expression(expand(hypothesis))
    for variant in result.get("variants") or []:
        if not isinstance(variant, dict) or not contains_signal(variant.get("entry_expression")):
            raise ValueError('각 진입식에 선택한 관측식 {"op":"observed_signal"}을 사용한다')
    return result
