"""Sandbox_5의 완료된 공동 Refinement 결과를 성과 아카이브에 기록한다."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd


PROJECT_ROOT = Path(__file__).resolve().parents[2]
SITE = Path(__file__).parent / "hybrid_site"
PAYLOAD_PATH = SITE / "evaluation-trade-replay.json"
RESULT_PATH = PROJECT_ROOT / (
    "Sandbox_5/refinement/B001-S5_B1_H19__unfavorable_round_trip_cost_state/"
    "joint_refinement.json"
)
UNITS_PATH = PROJECT_ROOT / "Sandbox_5/refinement/units.json"
LEDGER_PATH = PROJECT_ROOT / (
    "Sandbox_5/refinement/B001-S5_B1_H19__unfavorable_round_trip_cost_state/"
    "rounds/01/parent/ledger.parquet"
)
PUBLIC_LEDGER_PATH = SITE / "sandbox5-h19-filled-trade-ledger.csv.gz"
GROUP_ID = "SANDBOX5_JOINT_REFINEMENT"
WINDOW_ID = "H19_DISCOVERY_20260317_20260320"
ALGORITHM_ID = "SANDBOX5-H19-SPREAD-COST-RATIO-Q50"
LEDGER_COLUMNS = [
    "contract_id", "symbol", "date", "decision_index", "episode_index",
    "entry_tick", "status", "fill_tick", "exit_tick", "prior_reference_date",
    "order_type", "entry_price", "gross_bps", "net_bps", "cohort",
    "diagnostic_cohort", "max_favorable_gross_bps", "max_adverse_gross_bps",
    "early_max_net_bps", "exit_reason", "holding_seconds",
]


def read_json(path: Path) -> dict:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def export_filled_ledger() -> dict:
    ledger = pd.read_parquet(LEDGER_PATH, columns=LEDGER_COLUMNS)
    filled = ledger.loc[ledger["status"].eq("FILLED")].copy()
    filled.to_csv(PUBLIC_LEDGER_PATH, index=False, compression="gzip")
    return {
        "url": PUBLIC_LEDGER_PATH.name,
        "format": "csv.gz",
        "rows": int(len(filled)),
        "bytes": int(PUBLIC_LEDGER_PATH.stat().st_size),
        "sha256": hashlib.sha256(PUBLIC_LEDGER_PATH.read_bytes()).hexdigest(),
        "scope": "completed FILLED decisions only; UNFILLED and CENSORED rows remain in the canonical parquet source",
    }


def refresh_counts(payload: dict) -> None:
    for group in payload["hierarchy"]:
        for window in group["windows"]:
            window["trade_count"] = sum(int(row.get("trade_count", 0))
                                        for row in window["algorithms"])
            window["profitable_algorithm_count"] = sum(
                row.get("profit_check", {}).get("verdict") == "PROFITABLE"
                for row in window["algorithms"]
            )
        group["evaluation_window_count"] = len(group["windows"])
        group["trade_count"] = sum(window["trade_count"] for window in group["windows"])
        group["profitable_algorithm_count"] = sum(
            window["profitable_algorithm_count"] for window in group["windows"]
        )


def record(result: dict, unit: dict, individual_ledger: dict) -> dict:
    round_one = result["rounds"][0]
    metrics = round_one["parent_metrics"]
    search = round_one["parent_parameter_search"]
    filled = int(metrics["fills"])
    decisions = int(metrics["decisions"])
    total_net = float(metrics["total_net_bps"])
    return {
        "id": ALGORITHM_ID.lower(),
        "path": [
            str(UNITS_PATH.relative_to(PROJECT_ROOT)),
            str(RESULT_PATH.relative_to(PROJECT_ROOT)),
            str(LEDGER_PATH.relative_to(PROJECT_ROOT)),
        ],
        "experiment_date": result["created_at"][:10],
        "evaluation_state": result["state"],
        "evaluation_run_id": "sandbox5_joint_refinement/H19",
        "evaluation_completed_at": result["created_at"],
        "evaluation_subject": result["candidate_id"],
        "evaluation_label": "Sandbox 5 1위 · q0.50 · 공동 Refinement",
        "group_id": GROUP_ID,
        "window_id": WINDOW_ID,
        "algorithm_id": ALGORITHM_ID,
        "algorithm_label": "Sandbox 5 · H19 spread/cost ratio · q0.50",
        "package_content_hash": unit["spec"]["specification_sha256"],
        "performance_status_label": "Discovery 음수 · 정제 변화 없음",
        "performance_status_class": "is-inconclusive",
        "profit_check": {
            "verdict": "DISCOVERY_NEGATIVE",
            "primary": "net_bps_per_decision",
            "secondary": "total_net_bps",
            "sum_queue_net_bps": total_net,
            "mean_queue_net_bps_per_attempt": float(metrics["bps_per_decision"]),
            "attempts": decisions,
            "fills": filled,
            "robustness_used": False,
        },
        "evaluation_summary": {
            "schema": "sandbox5_joint_refinement_summary.v1",
            "evaluation_run_id": "sandbox5_joint_refinement/H19",
            "completed_at": result["created_at"],
            "evaluation_state": result["state"],
            "synthesis": {
                "status": "DISCOVERY_NEGATIVE_REFINEMENT_NO_CHANGE",
                "summary": "The top Sandbox_5 profit-region-overlap condition selected q0.50 in Fit/Confirm Discovery. Its fixed-exit canonical ledger was negative, and no entry-guard variant survived the Discovery shortlist. No validation or OOS result exists.",
                "summary_ko": "Sandbox_5 수익구간 중첩 1위 조건은 Discovery Fit/Confirm에서 q0.50을 선택했습니다. 고정 청산 정본 원장은 음수였고, Discovery 가드 shortlist에 남은 변형이 없어 정제 변화 없이 종료됐습니다. Validation과 OOS 결과는 없습니다.",
                "display_scope": "Discovery Fit 2026-03-17~18 · Confirm 2026-03-19~20 · exact canonical fixed-exit ledger; no Val/OOS",
                "authority": {"promotion": "none", "gate_override": "forbidden"},
            },
            "specialists": [],
            "status_counts": {
                "ENTRY_REFINEMENT_NO_CHANGE": 1,
                "DISCOVERY_NEGATIVE": 1,
            },
            "ledger": {
                "attempts": decisions,
                "fills": filled,
                "unfilled": int(metrics["unfilled"]),
                "censored": int(metrics["censored"]),
                "fill_rate": filled / decisions,
                "wins": None,
                "losses": None,
                "flats": int(metrics["unfilled"]) + int(metrics["censored"]),
                "filled_win_rate": None,
                "net_bps": total_net,
                "profit_factor": None,
            },
            "robustness": {"status": "NOT_RUN", "summary": "Discovery 단계가 음수여서 Validation/OOS는 열지 않았습니다."},
            "evidence_boundary": {
                "sealed_holdout_present": False,
                "multiple_testing_correction_documented": False,
                "missing_evidence": ["positive Discovery", "Validation", "OOS backtest"],
            },
        },
        "adapter_version": "sandbox5_joint_refinement_record.v1",
        "symbol_count": int(metrics["symbols"]),
        "symbol_scope_label": "Discovery 2,465종목 · 2026-03-17~20",
        "symbols": [],
        "discovery_dates": [*result["fit_dates"], *result["confirm_dates"]],
        "validation_dates": [],
        "oos_dates": [],
        "display_dates": [*result["fit_dates"], *result["confirm_dates"]],
        "display_dates_label": "Discovery Fit 2일 · Confirm 2일 · 2,465종목",
        "entry_structure": [["spread_to_round_trip_cost_ratio", ">=", float(round_one["parent_q"])]],
        "entry_rule_labels": [
            "진입 · spread_to_round_trip_cost_ratio가 같은 종목의 직전 유효일 q0.50 이상일 때, 매 틱 BID1 지정가 매수 주문을 냅니다.",
        ],
        "hypothesis_summary": (
            "H19는 왕복 비용 대비 스프레드 비율이 불리한 상태를 수익구간 중첩으로 찾은 조건입니다. "
            f"Fit Jaccard {search['fit']['jaccard']:.3f}, Confirm Jaccard {search['confirmation']['jaccard']:.3f}였지만, "
            "정본 고정 청산 원장은 음수였고 가드 정제도 개선안을 남기지 못했습니다."
        ),
        "exit_rule": [],
        "exit_rule_labels": [
            "고정 청산 · gross −10bp 손절은 BID1 시장가로 나갑니다.",
            "추적 청산 · 최고 ASK1 대비 −10bp면 ASK1 지정가를 게시하고, ASK1 변화 시 다시 게시합니다.",
            "추적 지정가가 60초 안에 체결되지 않으면 BID1 시장가로 나갑니다.",
            "수수료 · 정본 프로필의 명시적 비용을 순손익에 반영합니다.",
        ],
        "execution_model": "CANONICAL_QUEUE_V8 · every tick · BID1 queue entry · fixed −10bp stop / −10bp highest-ASK1 trail",
        "attempts": decisions,
        "modeled_entry_fills": filled,
        "completed_trades": filled,
        "trade_count": filled,
        "individual_ledger": individual_ledger,
        "stage_metrics": {
            "note": "Discovery 원장의 정본 순성과입니다. Validation/OOS 장부는 없습니다.",
            "discovery": {
                "dates": [*result["fit_dates"], *result["confirm_dates"]],
                "net_bps": total_net,
                "attempts": decisions,
                "fills": filled,
                "unfilled": int(metrics["unfilled"]),
                "censored": int(metrics["censored"]),
                "net_bps_per_decision": float(metrics["bps_per_decision"]),
                "net_bps_per_fill": float(metrics["bps_per_fill"]),
            },
        },
    }


def main() -> None:
    result = read_json(RESULT_PATH)
    if result["state"] != "ENTRY_REFINEMENT_NO_CHANGE":
        raise RuntimeError(f"완료된 H19 Refinement 상태가 아니다: {result['state']}")
    units = read_json(UNITS_PATH)
    unit = next(item for item in units["units"] if item["candidate_id"] == result["candidate_id"])
    individual_ledger = export_filled_ledger()
    item = record(result, unit, individual_ledger)
    if individual_ledger["rows"] != int(item["evaluation_summary"]["ledger"]["fills"]):
        raise RuntimeError("공개 개별 체결 장부 행 수가 원장 체결 수와 다르다")
    payload = read_json(PAYLOAD_PATH)
    payload["runs"] = [row for row in payload.get("runs", []) if row.get("algorithm_id") != ALGORITHM_ID]
    payload["runs"].append(item)
    payload["hierarchy"] = [row for row in payload["hierarchy"] if row.get("id") != GROUP_ID]
    payload["hierarchy"].append({
        "id": GROUP_ID,
        "label": "Sandbox 5 · 수익구간 중첩 Refinement",
        "windows": [{
            "id": WINDOW_ID,
            "label": "H19 · Discovery q0.50 · 정제 변화 없음",
            "algorithms": [item],
        }],
    })
    refresh_counts(payload)
    payload["created_at"] = datetime.now(timezone.utc).isoformat()
    payload.setdefault("population", {})["sandbox5_joint_refinement_records"] = 1
    for path in (UNITS_PATH, RESULT_PATH, LEDGER_PATH):
        source = str(path.relative_to(PROJECT_ROOT))
        if source not in payload.setdefault("source_artifacts", []):
            payload["source_artifacts"].append(source)
    note = "Sandbox_5 H19 is a negative Discovery fixed-exit replay with no accepted refinement variant; it has no Validation or OOS result."
    if note not in payload.setdefault("limitations", []):
        payload["limitations"].append(note)
    PAYLOAD_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {ALGORITHM_ID}")


if __name__ == "__main__":
    main()
