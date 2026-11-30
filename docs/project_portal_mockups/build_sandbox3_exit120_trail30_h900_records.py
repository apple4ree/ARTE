"""Sandbox_3의 새 청산 규칙 전수 재실행 중 구간별 양수 기록을 성과 아카이브에 반영한다."""

from __future__ import annotations

import json
import re
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
SITE = Path(__file__).parent / "hybrid_site"
PAYLOAD_PATH = SITE / "evaluation-trade-replay.json"
RUN_DIR = PROJECT_ROOT / "Sandbox_3/runs/2026-08-24-high-spread30-exit120-trail30-h900-all566-v1"
SUMMARY_PATH = RUN_DIR / "summary.json"
PLAN_PATH = RUN_DIR / "plan.json"
PROFIT_EVENTS_PATH = RUN_DIR / "profit_events.json"

GROUP_ID = "SANDBOX3_EXIT120_TRAIL30_H900_ALL566"
WINDOW_ID = "EXIT120_TRAIL30_H900_REGIME_MATCHED"
VERSION = "20260824-sandbox3-exit120-trail30-h900-all566-v1"


def read_json(path: Path) -> dict:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def stage_metrics(metrics: dict, dates: list[str]) -> dict:
    return {
        "dates": dates,
        "net_bps": float(metrics["net_bps_total"]),
        "gross_bps": float(metrics["gross_bps_total"]),
        "attempts": int(metrics["eligible_decisions"]),
        "scorable_decisions": int(metrics["scorable"]),
        "fills": int(metrics["fills"]),
        "unfilled": int(metrics["unfilled"]),
        "censored": int(metrics["censored"]),
        "fill_rate": metrics["fill_rate"],
        "net_bps_per_decision": metrics["net_bps_per_decision"],
        "net_bps_per_fill": metrics["net_bps_per_fill"],
        "net_bps_per_day": metrics["net_bps_per_day"],
    }


def selected_discovery(candidate: dict) -> dict:
    return candidate["discovery_by_regime"][candidate["selected_regime"]]["metrics"]


def positive_stage(candidate: dict) -> str:
    if candidate["oos"]["metrics"]["net_bps_total"] > 0:
        return "oos"
    if candidate["validation"]["metrics"]["net_bps_total"] > 0:
        return "validation"
    return "discovery"


def stage_label(stage: str) -> str:
    return {"discovery": "Discovery", "validation": "Validation", "oos": "OOS"}[stage]


def focus_metrics(candidate: dict, stage: str) -> dict:
    if stage == "discovery":
        return selected_discovery(candidate)
    return candidate[stage]["metrics"]


def refresh_counts(payload: dict) -> None:
    for group in payload["hierarchy"]:
        for window in group["windows"]:
            window["trade_count"] = sum(int(row.get("trade_count", 0)) for row in window["algorithms"])
            window["profitable_algorithm_count"] = sum(
                row.get("profit_check", {}).get("verdict") == "PROFITABLE"
                for row in window["algorithms"]
            )
        group["evaluation_window_count"] = len(group["windows"])
        group["trade_count"] = sum(window["trade_count"] for window in group["windows"])
        group["profitable_algorithm_count"] = sum(
            window["profitable_algorithm_count"] for window in group["windows"]
        )


def record(candidate: dict, summary: dict) -> dict:
    stage = positive_stage(candidate)
    focus = focus_metrics(candidate, stage)
    algorithm_id = f"SANDBOX3-EXIT120-TRAIL30-H900-{candidate['candidate_id']}"
    blocks = summary["blocks"]
    discovery = selected_discovery(candidate)
    validation = candidate["validation"]["metrics"]
    oos = candidate["oos"]["metrics"]
    regime = candidate["selected_regime"]
    focus_name = stage_label(stage)

    return {
        "id": algorithm_id.lower(),
        "path": [
            str(PLAN_PATH.relative_to(PROJECT_ROOT)),
            str(SUMMARY_PATH.relative_to(PROJECT_ROOT)),
            str(PROFIT_EVENTS_PATH.relative_to(PROJECT_ROOT)),
        ],
        "experiment_date": summary["created_at"][:10],
        "evaluation_state": summary["state"],
        "evaluation_run_id": RUN_DIR.name,
        "evaluation_completed_at": summary["created_at"],
        "evaluation_subject": candidate["candidate_id"],
        "evaluation_label": f"Sandbox 3 · {candidate['candidate_id']} · {focus_name} 양수",
        "group_id": GROUP_ID,
        "window_id": WINDOW_ID,
        "algorithm_id": algorithm_id,
        "algorithm_label": f"Sandbox 3 · {candidate['candidate_id']} · {focus_name} 양수",
        "package_content_hash": None,
        "performance_status_label": f"{focus_name} 양수 · 3구간 최종 통과 아님",
        "performance_status_class": "is-inconclusive",
        "profit_check": {
            "verdict": "STAGE_POSITIVE_ONLY",
            "primary": "all_three_stage_net_bps_after_fees",
            "secondary": f"{stage}_net_bps_after_fees",
            "sum_queue_net_bps": float(focus["net_bps_total"]),
            "mean_queue_net_bps_per_attempt": focus["net_bps_per_decision"],
            "attempts": int(focus["eligible_decisions"]),
            "fills": int(focus["fills"]),
            "robustness_used": False,
            "accepted_after_fees_all_three": False,
        },
        "evaluation_summary": {
            "schema": "sandbox3_exit_variant_stage_positive.v1",
            "evaluation_run_id": RUN_DIR.name,
            "completed_at": summary["created_at"],
            "evaluation_state": summary["state"],
            "synthesis": {
                "status": "STAGE_POSITIVE_NOT_FINAL",
                "summary": (
                    f"This candidate was positive after the 23bp fee in {focus_name}, but did not meet "
                    "the required positive-after-fees result in Discovery, Validation, and OOS together."
                ),
                "summary_ko": (
                    f"이 후보는 수수료 23bp 반영 뒤 {focus_name}에서는 양수였지만, "
                    "Discovery·Validation·OOS 모두 양수라는 최종 통과 조건은 충족하지 못했습니다."
                ),
                "display_scope": "566개 후보 전수 재실행 · 구간별 양수 기록만 공개 · 최종 통과 0개",
                "authority": {"promotion": "none", "gate_override": "forbidden"},
            },
            "specialists": [],
            "status_counts": {"STAGE_POSITIVE_ONLY": 1, "FINAL_POSITIVE": 0},
            "ledger": {
                "attempts": int(focus["eligible_decisions"]),
                "fills": int(focus["fills"]),
                "unfilled": int(focus["unfilled"]),
                "censored": int(focus["censored"]),
                "fill_rate": focus["fill_rate"],
                "wins": None,
                "losses": None,
                "flats": int(focus["unfilled"]) + int(focus["censored"]),
                "filled_win_rate": None,
                "net_bps": float(focus["net_bps_total"]),
                "profit_factor": None,
            },
            "robustness": {
                "status": "NOT_SUPPORTED",
                "summary": "세 구간 모두 수수료 후 양수 조건을 충족하지 못해 최종 수익 증거가 없습니다.",
            },
            "evidence_boundary": {
                "sealed_holdout_present": True,
                "multiple_testing_correction_documented": False,
                "positive_after_fees_all_three": False,
                "missing_evidence": ["positive Discovery, Validation, and OOS for the same candidate"],
            },
        },
        "adapter_version": "sandbox3_exit120_trail30_h900_stage_positive.v1",
        "symbol_count": 30,
        "symbol_scope_label": f"스프레드 상위 30종목 · {regime} 상태 표본",
        "symbols": [],
        "discovery_dates": blocks["DISCOVERY"],
        "validation_dates": blocks["VALIDATION"],
        "oos_dates": blocks["OOS"],
        "display_dates": blocks["OOS"],
        "display_dates_label": "Discovery 2026-03-16~20 · Validation 2026-03-23~27 · OOS 2026-03-30~04-03",
        "entry_structure": [],
        "entry_rule_labels": [f"진입 · {candidate['condition']}"],
        "hypothesis_summary": (
            f"선택 상태는 {regime}입니다. {focus_name} 순손익이 수수료 후 양수여서 기록했지만, "
            "같은 후보가 세 구간 모두 양수인 것은 아닙니다."
        ),
        "exit_rule": [],
        "exit_rule_labels": [
            "손절 · 체결 뒤 BID1이 진입가보다 gross 기준 120bp 이상 내려가면 BID1 시장가 매도",
            "추적 청산 · 최고 ASK1에서 30bp 이상 밀리면 ASK1 지정가를 게시하고 ASK1 변화 때 재게시",
            "추적 주문 실패 · 60초 안에 체결되지 않으면 BID1 시장가 매도, 대기 중 −120bp 손절 우선",
            "시간 종료 · 체결 뒤 900초가 지난 뒤 처음 관측된 BID1으로 시장가 매도",
            "수수료 · 왕복 23bp를 순손익에 반영",
        ],
        "execution_model": "BID1 queue entry · BID/ASK fill · gross −120bp stop · −30bp highest-ASK1 trail · 60s timeout · 900s horizon · 23bp round-trip fee",
        "attempts": int(focus["eligible_decisions"]),
        "modeled_entry_fills": int(focus["fills"]),
        "completed_trades": int(focus["fills"]),
        "trade_count": int(focus["fills"]),
        "stage_metrics": {
            "note": "선택 상태별 재실행 결과입니다. 세 구간 모두 수수료 후 양수인 후보는 없습니다.",
            "selected_regime": regime,
            "discovery": stage_metrics(discovery, blocks["DISCOVERY"]),
            "validation": stage_metrics(validation, blocks["VALIDATION"]),
            "oos": stage_metrics(oos, blocks["OOS"]),
        },
    }


def update_cache_versions() -> None:
    replacements = {
        SITE / "performance.html": (r"performance-archive\.js\?v=[^\"']+", f"performance-archive.js?v={VERSION}"),
        SITE / "performance-archive.js": (r"evaluation-trade-replay\.json\?v=[^\"']+", f"evaluation-trade-replay.json?v={VERSION}"),
        SITE / "performance-detail.html": (r"performance\.js\?v=[^\"']+", f"performance.js?v={VERSION}"),
        SITE / "performance.js": (r"evaluation-trade-replay\.json\?v=[^\"']+", f"evaluation-trade-replay.json?v={VERSION}"),
        SITE / "evaluation-trade-replay.html": (r"evaluation-trade-replay\.js\?v=[^\"']+", f"evaluation-trade-replay.js?v={VERSION}"),
        SITE / "evaluation-trade-replay.js": (r"evaluation-trade-replay\.json\?v=[^\"']+", f"evaluation-trade-replay.json?v={VERSION}"),
    }
    for path, (pattern, replacement) in replacements.items():
        text = path.read_text(encoding="utf-8")
        updated, count = re.subn(pattern, replacement, text)
        if count != 1:
            raise RuntimeError(f"cache version update mismatch for {path}: {count}")
        path.write_text(updated, encoding="utf-8")


def main() -> None:
    summary = read_json(SUMMARY_PATH)
    plan = read_json(PLAN_PATH)
    if summary["candidate_count"] != 566 or summary["accepted_after_fees_all_three_count"] != 0:
        raise RuntimeError("expected Sandbox_3 all-566 final result is not present")
    if plan["cost_policy"] != "canonical bid/ask fills include spread; explicit fee is 23 bps":
        raise RuntimeError("expected 23bp cost policy is not present")

    candidates = summary["results"]
    selected = [
        candidate
        for candidate in candidates
        if candidate["selected_regime"] is not None
        and (
            selected_discovery(candidate)["net_bps_total"] > 0
        or candidate["validation"]["metrics"]["net_bps_total"] > 0
        or candidate["oos"]["metrics"]["net_bps_total"] > 0
        )
    ]
    selected.sort(key=lambda candidate: (positive_stage(candidate), candidate["candidate_id"]))
    if len(selected) != 14:
        raise RuntimeError(f"expected 14 stage-positive candidates, got {len(selected)}")

    items = [record(candidate, summary) for candidate in selected]
    payload = read_json(PAYLOAD_PATH)
    payload["runs"] = [row for row in payload.get("runs", []) if row.get("group_id") != GROUP_ID]
    payload["runs"].extend(items)
    payload["hierarchy"] = [group for group in payload["hierarchy"] if group.get("id") != GROUP_ID]
    payload["hierarchy"].append({
        "id": GROUP_ID,
        "label": "Sandbox 3 · 새 청산 규칙 · 구간별 양수 기록",
        "windows": [{
            "id": WINDOW_ID,
            "label": "566개 전수 재실행 · 구간별 양수 14개 · 최종 통과 0개",
            "algorithms": items,
        }],
    })
    refresh_counts(payload)
    payload["created_at"] = summary["created_at"]
    payload.setdefault("population", {})["sandbox3_exit_variant_stage_positive_records"] = len(items)
    for path in (PLAN_PATH, SUMMARY_PATH, PROFIT_EVENTS_PATH):
        source = str(path.relative_to(PROJECT_ROOT))
        if source not in payload.setdefault("source_artifacts", []):
            payload["source_artifacts"].append(source)
    note = (
        "Sandbox_3 exit120/trail30/h900 replay exposes only stage-positive records here; "
        "no candidate was positive after fees in Discovery, Validation, and OOS together."
    )
    if note not in payload.setdefault("limitations", []):
        payload["limitations"].append(note)
    PAYLOAD_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    update_cache_versions()
    print(f"wrote {len(items)} stage-positive Sandbox_3 records")


if __name__ == "__main__":
    main()
