"""저장된 실행 상태와 Final 계좌를 조회한다."""

from pathlib import Path

from ..config import REPO, read_json
from ..canonical import objective_value


def account_state(summary):
    if summary.get("state") == "BACKTEST_ERROR":
        return "ERROR"
    portfolio = (summary.get("metrics") or {}).get("portfolio") or {}
    state = portfolio.get("state")
    return state if state in ("COMPLETE", "INCOMPLETE") else "UNKNOWN"


def account_counts(units):
    counts = dict(total=len(units), COMPLETE=0, INCOMPLETE=0, ERROR=0, UNKNOWN=0)
    for summary in units.values():
        counts[account_state(summary)] += 1
    return counts


def input_evidence(run, ledger, contract_id):
    if not ledger:
        return {}
    manifest = (REPO / ledger).resolve().with_name("ledger_manifest.json")
    if not manifest.is_relative_to(run) or not manifest.is_file():
        return {}
    evidence = {"source": str(manifest)}
    # 세부 조회 한 건이 큰 배치의 전체 manifest를 메모리에 올리는 것을 막는다.
    if manifest.stat().st_size > 32 * 1024**2:
        return evidence
    data = read_json(manifest)
    if not contract_id and len(data.get("contracts", [])) == 1:
        contract_id = data["contracts"][0]
    if contract_id:
        for name in ("missing", "errors"):
            records = [item for item in data.get(name, []) if isinstance(item, dict)
                       and item.get("contract_id") == contract_id]
            evidence[name] = {"count": len(records), "example": next(iter(records), None)}
    return evidence


def lookup(run: Path, strategy: str | None = None):
    if not run.is_dir():
        run = REPO / "framework/Experiments" / run
    run = run.resolve()
    statuses = []
    for name in ("research_run.json", "resume_status.json", "status.json"):
        path = run / name
        if path.is_file():
            data = read_json(path)
            data = data.get("payload", data)
            statuses.append((data.get("updated_at") or data.get("created_at") or "",
                             name, data.get("state", "UNKNOWN"), data.get("error")))
    final = next((f for folder in ("06_final", "05_final")
                  if (f := run / folder / "final_artifact.json").is_file()), None)
    if not statuses and final is None:
        raise ValueError(f"실행 상태 또는 Final 기록을 찾을 수 없어. {run}")
    stamp, source, state, error = max(statuses, key=lambda s: (s[0], s[1])) if statuses else (
        None, None, "UNKNOWN", None)
    result = {"run": str(run), "state": state, "updated_at": stamp, "state_source": source,
              "error": error, "final_source": str(final) if final else None,
              "final_accounts": None, "ranking": []}
    if final is None:
        if strategy is not None:
            raise ValueError(f"Final 기록이 아직 없어. {run}")
        return result
    units = read_json(final)["payload"]["units"]
    result["final_accounts"] = account_counts(units)
    for key, summary in units.items():
        if account_state(summary) == "COMPLETE":
            net = objective_value(summary["metrics"])
            if net is not None:
                result["ranking"].append({"strategy": key, "net_pnl_krw": net})
    result["ranking"].sort(key=lambda row: (-row["net_pnl_krw"], row["strategy"]))
    if strategy is not None:
        if strategy not in units:
            raise ValueError(f"Final에서 전략을 찾을 수 없어. {strategy}")
        summary = units[strategy]
        p = (summary.get("metrics") or {}).get("portfolio") or {}
        result["strategy"] = {"id": strategy, "account_state": account_state(summary),
                              "open_positions": p.get("open_positions"),
                              "incomplete_reasons": p.get("incomplete_reasons"),
                              "errors": summary.get("errors"), "ledger": summary.get("ledger"),
                              "ledger_contract_id": summary.get("ledger_contract_id") or p.get("contract_id"),
                              "net_pnl_krw": p.get("net_pnl_krw"), "fills": p.get("fills")}
        ledger = summary.get("ledger")
        if ledger:
            result["strategy"]["ledger_file_exists"] = (REPO / ledger).is_file()
        if result["strategy"]["account_state"] == "INCOMPLETE":
            result["strategy"]["input_evidence"] = input_evidence(
                run, summary.get("ledger"), result["strategy"]["ledger_contract_id"])
    return result


def display(result):
    lines = [f"실행 기록  {result['state']}  ({result['state_source'] or '상태 기록 없음'})"]
    if result["error"]:
        lines.append(f"실행 오류  {result['error']}")
    c = result["final_accounts"]
    if c is None:
        return "\n".join([*lines, "Final 계좌 집계 없음"])
    lines.append(f"Final 계좌  전체 {c['total']} · 완료 {c['COMPLETE']} · 미완료 {c['INCOMPLETE']}"
                 f" · 재생 오류 {c['ERROR']} · 상태 미기록 {c['UNKNOWN']}")
    lines.append(f"근거  {result['final_source']}")
    detail = result.get("strategy")
    if detail:
        lines.append(f"전략  {detail['id']}  ({detail['account_state']})")
        if detail["account_state"] != "COMPLETE":
            reasons = detail["errors"] or detail["incomplete_reasons"] or []
            if detail["open_positions"]:
                lines.append(f"미청산 포지션  {detail['open_positions']}")
            if reasons:
                lines.append("기록된 사유  " + " / ".join(map(str, reasons)))
            elif not detail["open_positions"]:
                lines.append("요약에 세부 사유 미기록")
            evidence = detail.get("input_evidence", {})
            for key, label in (("missing", "입력 누락"), ("errors", "입력 오류")):
                record = evidence.get(key)
                if record and record["count"]:
                    example = record["example"]
                    lines.append(f"{label} {record['count']}건  {example.get('reason') or example}")
            if evidence:
                lines.append(f"입력 기록  {evidence['source']}")
        if detail["net_pnl_krw"] is not None:
            lines.append(f"기록된 순손익  {detail['net_pnl_krw']:,.0f}원")
        if detail["ledger"]:
            location = "파일 있음" if detail["ledger_file_exists"] else "기록 경로에 파일 없음"
            lines.append(f"장부  {detail['ledger']}  ({location})")
    elif result["ranking"]:
        lines.append("완료 계좌 순손익 상위 5개")
        lines.extend(f"{row['strategy']}  {row['net_pnl_krw']:,.0f}원" for row in result["ranking"][:5])
    else:
        lines.append("순위를 매길 완료 계좌 없음")
    return "\n".join(lines)
