"""성과 상세 페이지가 알고리즘 하나만 받도록 개별 payload 파일을 만든다."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

SITE = Path(__file__).parent / "hybrid_site"
PAYLOAD_PATH = SITE / "evaluation-trade-replay.json"
INDEX_PATH = SITE / "performance-index.json"
OUT_DIR = SITE / "performance-details"
SANDBOX11_DIR = SITE / "sandbox11-performance-details"
DROP_KEYS = {"completed_trades"}
REPO = Path(__file__).resolve().parents[2]


def saved_account_result(algorithm: dict, basis: str = "account") -> dict:
    path = REPO / f"framework/Experiments/performance_{basis}s_20260907/results" / f"{algorithm['algorithm_id']}.json"
    if not path.exists():
        return {}
    result = json.loads(path.read_text(encoding="utf-8"))
    url = (algorithm.get("individual_ledger") or {}).get("url") or algorithm.get("trade_catalog_url")
    if (result.get("source") or {}).get("url") != url:
        return {}
    if url:
        expected_sha = (algorithm.get("individual_ledger") or {}).get("sha256")
        if not expected_sha and (SITE / url).is_file():
            expected_sha = hashlib.sha256((SITE / url).read_bytes()).hexdigest()
        if expected_sha != (result.get("source") or {}).get("sha256"):
            return {}
    return result


def account_metrics(algorithm: dict) -> dict:
    """상세 페이지가 가리키는 정확한 구간 장부의 계좌 결과만 연결한다."""
    result = {}
    stage_dates = {
        stage: (algorithm.get("stage_metrics") or {}).get(stage, {}).get(
            "dates", algorithm.get(f"{stage}_dates", []))
        for stage in ("discovery", "validation", "oos")
    }
    reports = {**(algorithm.get("account_metrics") or {}),
               **(saved_account_result(algorithm).get("account_metrics") or {})}
    for stage, report in reports.items():
        if stage in stage_dates and sorted(report.get("dates", [])) == sorted(stage_dates[stage]):
            result[stage] = {key: value for key, value in report.items()
                             if key not in {"daily_returns", "artifacts"}}
    condition_url = (algorithm.get("condition_artifact") or {}).get("url")
    if not condition_url:
        return result
    condition_path = (SITE / condition_url).resolve()
    if not condition_path.is_relative_to(SITE.resolve()) or not condition_path.is_file():
        return result
    condition = json.loads(condition_path.read_text(encoding="utf-8"))
    for stage, source in (condition.get("stage_results") or {}).items():
        if stage not in {"discovery", "validation", "oos"}:
            continue
        report = (source.get("metrics") or {}).get("account")
        ledger_path = source.get("ledger")
        if report is None and ledger_path and not source.get("ledger_contract_id"):
            path = (REPO / ledger_path).resolve().with_name("account_summary.json")
            if path.is_relative_to(REPO) and path.is_file():
                report = json.loads(path.read_text(encoding="utf-8"))
        expected_dates = stage_dates[stage]
        if not report or sorted(report.get("dates", [])) != sorted(expected_dates):
            continue
        if report.get("source_fills") != (source.get("metrics") or {}).get("fills"):
            continue
        # 원본 경로와 대용량 틱 장부 대신 화면에 필요한 계좌 요약만 공개한다.
        result[stage] = {key: value for key, value in report.items()
                         if key not in {"artifacts", "daily_returns"}}
    return result


def indexed_ids() -> set[str] | None:
    """성과 표에 실린 알고리즘만 만든다. 목록 파일이 없으면 전부 만든다."""
    if not INDEX_PATH.exists():
        return None
    index = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    return {
        algorithm["algorithm_id"]
        for group in index["hierarchy"]
        for window in group["windows"]
        for algorithm in window["algorithms"]
    }


def main() -> None:
    payload = json.loads(PAYLOAD_PATH.read_text(encoding="utf-8"))
    wanted = indexed_ids()
    entries = [
        (group, window, algorithm)
        for group in payload["hierarchy"]
        for window in group.get("windows", [])
        for algorithm in window.get("algorithms", [])
    ]
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    written = 0
    for group, window, algorithm in entries:
        algorithm_id = algorithm["algorithm_id"]
        if wanted is not None and algorithm_id not in wanted:
            continue
        if (SANDBOX11_DIR / f"{algorithm_id}.json").exists():
            continue
        algorithm = {**algorithm, "account_metrics": account_metrics(algorithm),
                     "account_unavailable": saved_account_result(algorithm).get("unavailable", {})}
        for basis in ("amount", "compound"):
            saved = saved_account_result(algorithm, basis)
            algorithm[f"{basis}_metrics"] = {
                stage: {key: value for key, value in report.items()
                        if key not in {"daily_pnl", "daily_returns", "artifacts"}}
                for stage, report in saved.get(f"{basis}_metrics", {}).items()
                if sorted(report.get("dates", [])) == sorted(algorithm.get("stage_metrics", {}).get(
                    stage, {}).get("dates", algorithm.get(f"{stage}_dates", [])))
            }
            algorithm[f"{basis}_unavailable"] = saved.get("unavailable", {})
        detail = {
            "schema": payload["schema"],
            "created_at": payload["created_at"],
            "algorithm_total": len(wanted) if wanted is not None else len(entries),
            "hierarchy": [
                {
                    **{key: value for key, value in group.items() if key != "windows"},
                    "windows": [
                        {
                            **{key: value for key, value in window.items() if key != "algorithms"},
                            "algorithms": [
                                {key: value for key, value in algorithm.items() if key not in DROP_KEYS}
                            ],
                        }
                    ],
                }
            ],
        }
        (OUT_DIR / f"{algorithm_id}.json").write_text(
            json.dumps(detail, ensure_ascii=False), encoding="utf-8"
        )
        written += 1

    print(f"{written}개 상세 payload 작성 · {OUT_DIR}")


if __name__ == "__main__":
    main()
