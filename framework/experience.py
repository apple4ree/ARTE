"""실행별 Research Graph에서 다음 실행이 검색할 수 있는 정제 경험만 추린다."""
from __future__ import annotations

import json
import math
from pathlib import Path
import sqlite3

from . import memory
from .config import sha256_json

CHANGE_FIELDS = ("entry_expression", "selected_parameters", "entry_price", "exit_choice", "state_exit_expression")
EVENTS = ("strategy_recorded", "refinement_observed", "agent_completed")


def _events(root):
    """원본 DB는 읽기 전용으로 연다. DB가 없는 백업은 작업 기록으로 읽는다."""
    database = root / "research_graph.sqlite"
    if database.is_file():
        db = sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            rows = db.execute("""SELECT data FROM nodes WHERE kind='event'
                AND json_extract(data,'$.event') IN (?,?,?) ORDER BY rowid""", EVENTS)
            for (raw,) in rows:
                yield json.loads(raw)
            return
        finally:
            db.close()
    journal = root / "trajectory.jsonl"
    if journal.is_file():
        with journal.open("rb") as stream:
            for line in stream:
                try:
                    event = json.loads(line)
                except (ValueError, UnicodeDecodeError):
                    continue
                if isinstance(event, dict) and event.get("event") in EVENTS:
                    yield event


def _call(event):
    invocation = event.get("invocation") or {}
    tools = invocation.get("tool_calls") or []
    usage = invocation.get("usage") or {}
    usage = usage.get("totals") or usage
    tokens = usage.get("total_tokens")
    if tokens is None and all(isinstance(usage.get(k), int) for k in ("input_tokens", "output_tokens")):
        tokens = usage["input_tokens"] + usage["output_tokens"]
    if tokens is None and all(isinstance(usage.get(k), int) for k in ("prompt_tokens", "completion_tokens")):
        tokens = usage["prompt_tokens"] + usage["completion_tokens"]
    return {"id": event["call_id"], "role": event.get("role"),
            "model": invocation.get("response_model") or invocation.get("model"),
            "tools": [tool["tool"] for tool in tools if tool.get("tool")],
            "errors": sum("error" in tool for tool in tools),
            "seconds": invocation.get("elapsed_seconds"), "tokens": tokens,
            "consulted": sorted({key for tool in tools if not tool.get("error")
                                 for key in tool.get("document_ids", []) if key.startswith("memory:")})}


def attach(root, entries, units):
    """동결된 식과 부모가 일치하는 마지막 기록을 연결한다. 평가 수치는 메모리에서만 읽는다."""
    calls, observations, strategies = {}, {}, {}
    for event in _events(Path(root)):
        if event["event"] == "agent_completed":
            if event.get("call_id") and event.get("role") in (
                    "knowledge_strategy_generation", "knowledge_strategy_repair",
                    "entry_refinement_loss_feedback", "entry_refinement_feedback_repair",
                    "entry_refinement_feedback_hypothesis", "entry_refinement_hypothesis_repair"):
                calls[event["call_id"]] = _call(event)
        elif event["event"] == "refinement_observed":
            observations[event["id"]] = event
        else:
            key = event["strategy_id"]
            unit = units.get(key)
            if (unit and event.get("strategy")
                    and event.get("parent_strategy_id") == (unit.get("refinement_lineage") or {}).get("parent_strategy_id")
                    and sha256_json(event["strategy"]) == sha256_json(unit.get("strategy"))):
                strategies[key] = event
    for row in entries:
        record = strategies.get(row["unit"])
        if not record:
            continue
        source = observations.get(record.get("observation_id"))
        details = {"event_id": record["id"], "changed_fields": sorted(set(record.get("changes", {})) & set(CHANGE_FIELDS))}
        ids = record.get("call_ids") or []
        if source:
            dates = set(map(str, source.get("dates") or []))
            discovery = units[row["unit"]].get("discovery_summary") or {}
            if (not dates or not dates <= set(map(str, discovery.get("dates") or []))
                    or source.get("parent_strategy_id") != row.get("parent_unit")):
                continue
            index = (record.get("proposal_rank") or 0) - 1
            if not 0 <= index < len(source.get("hypotheses") or []):
                continue
            hypothesis = source["hypotheses"][index]
            feedback = source["feedback"]
            ids = source.get("call_ids") or ids
            details.update(round=source.get("round"), population=source.get("population"),
                           retrieved_memory_ids=source.get("retrieved_memory_ids", []),
                           observation=feedback.get("observation"), mechanism=feedback.get("loss_mechanism"),
                           rival=hypothesis.get("rival_explanation") or feedback.get("rival_explanation"),
                           prediction=feedback.get("prediction"), change_prediction=hypothesis.get("change_prediction"),
                           evidence_ids=sorted(set(feedback.get("evidence_ids", [])) | set(hypothesis.get("evidence_ids", []))),
                           unverified_count=sum(len(claim.get("unverified_evidence_ids", [])) for claim in (feedback, hypothesis)))
        details["calls"] = [calls[key] for key in dict.fromkeys(ids) if key in calls]
        row["experience"] = details
    return entries


def project(entries, blocked_runs):
    """이번 검색에 보이는 문서로만 과거 호출의 참조를 연결한다."""
    allowed = {f"memory:{row['run']}/{row['unit']}" for row in entries}
    for row in entries:
        exp = row.pop("experience", None)
        if not exp or row["run"] in blocked_runs:
            continue
        safe = {k: exp[k] for k in ("event_id", "changed_fields", "round", "population", "observation",
                "mechanism", "rival", "prediction", "change_prediction", "evidence_ids", "unverified_count") if k in exp}
        safe["calls"] = []
        safe["retrieved_memory_ids"] = sorted(allowed.intersection(exp.get("retrieved_memory_ids", [])))
        for call in exp.get("calls", []):
            item = {k: call.get(k) for k in ("id", "role", "model", "tools", "errors", "seconds", "tokens")}
            item["consulted"] = sorted(allowed.intersection(call.get("consulted", [])))
            safe["calls"].append(item)
        row["experience"] = safe


def search_text(row):
    exp = row.get("experience") or {}
    parts = [exp.get(k) for k in ("observation", "mechanism", "rival", "prediction", "change_prediction")]
    parts.extend(exp.get("changed_fields", []))
    for call in exp.get("calls", []):
        parts.extend([call["role"], call["model"], *call["tools"]])
    return " ".join(str(part) for part in parts if part)


def _value(row):
    validation = row["validation"]
    field = "net_pnl_krw" if "net_pnl_krw" in validation else "net_bps_total"
    value = validation.get(field)
    if isinstance(value, (int, float)) and math.isfinite(value):
        return field, value
    return None, None


def _comparison(row, parent):
    field, value = _value(row)
    if not parent or value is None:
        return None
    old_field, old_value = _value(parent)
    dates = row.get("validation_dates")
    if not dates or dates != parent.get("validation_dates") or field != old_field:
        return None
    if field == "net_pnl_krw" and (not row.get("currency") or row["currency"] != parent.get("currency")):
        return None
    delta = value - old_value
    direction = "improved" if delta > 0 else "worsened" if delta < 0 else "unchanged"
    return {"field": field, "parent_value": old_value, "delta": delta, "direction": direction}


def search(entries, *, run=None, strategy=None, feature_names=None, role=None, model=None, tool=None,
           changed_field=None, outcome=None, comparison=None, profile_sha256=None, limit=5, offset=0):
    """허용된 메모리 안에서만 집계한다. 같은 호출이 제안 여러 개를 만들 수 있다."""
    if type(limit) is not int or not 1 <= limit <= 10 or type(offset) is not int or offset < 0:
        raise ValueError("limit은 1~10, offset은 0 이상 정수여야 한다")
    if feature_names is not None and (not isinstance(feature_names, list)
                                      or not all(isinstance(v, str) and v for v in feature_names)):
        raise ValueError("feature_names는 Feature 이름 목록이어야 한다")
    if changed_field is not None and changed_field not in CHANGE_FIELDS:
        raise ValueError("알 수 없는 변경 항목")
    if outcome not in (None, "positive", "negative", "flat") or comparison not in (None, "improved", "worsened", "unchanged"):
        raise ValueError("검증 손익 또는 부모 비교 조건이 잘못됐다")
    by_key = {(row["run"], row["unit"]): row for row in entries}
    results, runs, calls = [], set(), {}
    retrieved, consulted = set(), set()
    totals = {"matched": 0, "positive": 0, "negative": 0, "flat": 0, "unknown": 0,
              "improved": 0, "worsened": 0, "unchanged": 0, "incomparable": 0,
              "alignment_hits": 0, "alignment_total": 0}
    for key in sorted(by_key):
        row = by_key[key]
        if (run and row["run"] != run) or (strategy and row["unit"] != strategy):
            continue
        if profile_sha256 and (row.get("execution_context") or {}).get("profile_sha256") != profile_sha256:
            continue
        exp = row.get("experience") or {}
        if changed_field and changed_field not in exp.get("changed_fields", []):
            continue
        features = memory._features(row.get("entry_expression"))
        if not set(feature_names or ()) <= features:
            continue
        matched_calls = [call for call in exp.get("calls", [])
                         if (not role or role == call["role"]) and (not model or model == call["model"])
                         and (not tool or tool in call["tools"])]
        if (role or model or tool) and not matched_calls:
            continue
        field, value = _value(row)
        sign = "unknown" if value is None else ("positive" if value > 0 else "negative" if value < 0 else "flat")
        change = _comparison(row, by_key.get((row["run"], row.get("parent_unit"))))
        direction = change["direction"] if change else "incomparable"
        if (outcome and outcome != sign) or (comparison and comparison != direction):
            continue
        totals["matched"] += 1
        totals[sign] += 1
        totals[direction] += 1
        hits = row["validation"].get("alignment_hits")
        measured = row["validation"].get("alignment_total")
        if hits is not None and measured:
            totals["alignment_hits"] += hits
            totals["alignment_total"] += measured
        runs.add(row["run"])
        retrieved.update(exp.get("retrieved_memory_ids", []))
        for call in matched_calls:
            calls[(row["run"], call["id"])] = call
            consulted.update(call.get("consulted", []))
        if offset < totals["matched"] <= offset + limit:
            hypothesis = row.get("hypothesis") or {}
            results.append({"id": f"memory:{row['run']}/{row['unit']}", "parent": row.get("parent_unit"),
                            "title": hypothesis.get("title") if isinstance(hypothesis, dict) else str(hypothesis),
                            "features": sorted(features),
                            "validation_dates": row.get("validation_dates"), "field": field, "value": value,
                            "currency": row.get("currency"), "fills": row["validation"].get("fills"),
                            "parent_comparison": change, "changed_fields": exp.get("changed_fields"),
                            "observation": exp.get("observation"), "models": sorted({c["model"] for c in matched_calls if c["model"]})})
    totals.update(runs=len(runs), calls=len(calls), retrieved_memories=len(retrieved),
                  consulted_memories=len(consulted), tool_calls=sum(len(c["tools"]) for c in calls.values()),
                  tool_errors=sum(c["errors"] for c in calls.values()))
    for name in ("tokens", "seconds"):
        values = [c[name] for c in calls.values() if c.get(name) is not None]
        totals[name] = sum(values) if values else None
        totals[name + "_known_calls"] = len(values)
    return {"results": results, "total": totals["matched"], "offset": offset, "summary": totals,
            "boundary": "Validation only. Parent deltas require identical validation dates and units. Calls are deduplicated across strategies."}
