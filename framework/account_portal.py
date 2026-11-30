"""성과 페이지에 등록된 전체 장부의 계좌 지표를 계산하고 상세 payload에 게시한다.

실행: python -m framework.account_portal --workers 8
원본 장부와 규칙은 유지하며, 중단 후 같은 명령을 실행하면 완료 결과를 재사용한다.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import time

import numpy as np
import pandas as pd
import pyarrow.compute as pc
import pyarrow.parquet as pq

from . import account, amount, data
from .config import REPO, TICK_ROOT, now_utc, write_json


SITE = REPO / "docs/project_portal_mockups/hybrid_site"
OUTPUT = REPO / "framework/Experiments/performance_accounts_20260907"
STAGES = ("discovery", "validation", "oos")
COLUMNS = {"stage", "contract_id", "symbol", "date", "status", "fill_tick", "exit_tick",
           "entry_price", "gross_bps", "net_bps", "net_if_filled_bps", "attempt_net_bps",
           "source_ledger", "entry_time_s", "entry_tick"}


@lru_cache(maxsize=128)
def load_quotes(symbol: str, date: str, *, root: Path = TICK_ROOT):
    """정본 data.load와 동일한 호가 격자. 가격만 읽고 실행별 중복 로드를 피한다."""
    paths = quote_files(date, root).get(symbol, [])
    if len(paths) != 1:
        raise ValueError(f"원본 가격 파일이 없거나 중복됨: {symbol}/{date}")
    source = paths[0]
    stat = source.stat()
    identity = f"{source}:{stat.st_size}:{stat.st_mtime_ns}".encode()
    path = OUTPUT / "quotes" / (hashlib.sha256(identity).hexdigest()[:24] + ".npy")
    if not path.exists():
        table = pq.read_table(source, columns=["data_type", "local_time", "bid1_price", "ask1_price"])
        table = table.filter(pc.and_(pc.equal(table["data_type"], data.QUOTE_ROW), pc.and_(
            pc.greater_equal(table["local_time"], data.SESSION_START),
            pc.less(table["local_time"], data.SESSION_END))))
        table = table.take(pc.sort_indices(table, sort_keys=[("local_time", "ascending")]))
        bid = table["bid1_price"].to_numpy().astype(float)
        ask = table["ask1_price"].to_numpy().astype(float)
        valid = np.isfinite(bid) & np.isfinite(ask) & (bid > 0) & (ask > bid)
        values = np.empty(int(valid.sum()), dtype=[("time", "i8"), ("bid", "f8")])
        values["time"] = table["local_time"].to_numpy()[valid]
        values["bid"] = bid[valid]
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(f".{os.getpid()}.tmp")
        with temporary.open("wb") as stream:
            np.save(stream, values)
        os.replace(temporary, path)
    values = np.load(path, mmap_mode="r")
    return values["time"], values["bid"]


@lru_cache(maxsize=32)
def quote_files(date: str, root: Path) -> dict:
    files = {}
    for path in (root / date).glob("*.parquet"):
        symbol = path.name.split("_", 1)[0]
        files.setdefault(symbol, []).append(path)
    return files


def detail_path(aid: str) -> Path:
    return SITE / ("sandbox11-performance-details" if aid.startswith("S11__")
                   else "performance-details") / f"{aid}.json"


def source_frame(algorithm: dict) -> tuple[pd.DataFrame, dict]:
    aid = algorithm["algorithm_id"]
    url = (algorithm.get("individual_ledger") or {}).get("url")
    if url:
        path = SITE / url
        frame = pd.read_csv(path, usecols=lambda key: key in COLUMNS,
                            dtype={"symbol": str, "date": str, "contract_id": str})
        expected = algorithm["individual_ledger"].get("rows")
        if expected is not None and len(frame) != expected:
            raise ValueError(f"전체 체결 장부 행 수 불일치: {len(frame)} != {expected}")
        if "net_bps" not in frame:
            field = "net_if_filled_bps" if "net_if_filled_bps" in frame else "attempt_net_bps"
            frame["net_bps"] = frame[field]
    elif algorithm.get("trade_catalog_url"):
        url = algorithm["trade_catalog_url"]
        path = SITE / url
        catalog = json.loads(path.read_text())
        rows = [row for symbol in catalog.get("symbols", []) for row in symbol.get("trades", [])]
        if catalog.get("is_preview") or len(rows) != catalog.get("trade_count"):
            raise ValueError("미리보기 장부로 전체 계좌를 계산할 수 없다")
        frame = pd.DataFrame(rows).rename(columns={"fill_i": "fill_tick", "exit_i": "exit_tick",
                                                    "stored_net_bps": "net_bps"})
    else:
        return pd.DataFrame(), {"state": "NOT_RUN", "reason": "저장된 백테스트 체결 장부 없음"}
    source = {"url": url, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "rows": len(frame)}
    if not len(frame):
        frame = pd.DataFrame(columns=[*COLUMNS])
    if "status" in frame and len(frame) and not frame["status"].eq("FILLED").all():
        raise ValueError("개별 체결 장부에 FILLED 이외의 행이 있다")
    frame["status"] = "FILLED"
    frame["contract_id"] = aid
    frame["date"] = frame["date"].astype(str)
    from .data import symbol_key
    frame["symbol"] = frame["symbol"].astype(str).map(symbol_key)
    return frame, source


def calculate(aid: str, basis: str = "account", notional_krw: float = amount.NOTIONAL_KRW) -> dict:
    path = detail_path(aid)
    payload = json.loads(path.read_text())
    algorithm = payload["hierarchy"][0]["windows"][0]["algorithms"][0]
    output_root = OUTPUT.with_name(f"performance_{basis}s_20260907")
    output = output_root / "results" / f"{aid}.json"
    metrics_key = f"{basis}_metrics"
    frame, source = source_frame(algorithm)
    dates_by_stage = {stage: algorithm.get("stage_metrics", {}).get(stage, {}).get(
        "dates", algorithm.get(f"{stage}_dates", [])) for stage in STAGES}
    identity = hashlib.sha256(json.dumps({"source": source, "dates": dates_by_stage,
        "basis": basis, "notional_krw": notional_krw,
        "account_code": hashlib.sha256(Path(account.__file__).read_bytes()).hexdigest(),
        "batch_code": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}, sort_keys=True).encode()).hexdigest()
    if output.exists():
        previous = json.loads(output.read_text())
        if previous.get("identity") == identity and previous.get("state") == "COMPLETE":
            return previous
    result = {"algorithm_id": aid, "identity": identity, "created_at": now_utc(),
              "source": source, "basis": basis, metrics_key: {}, "unavailable": {}, "state": "COMPLETE"}
    for stage in STAGES:
        dates = sorted(set(map(str, dates_by_stage[stage])))
        stored = algorithm.get("stage_metrics", {}).get(stage, {})
        if stored.get("state") in {"PENDING", "BACKTEST_ERROR", "BACKTEST_RUNNING"}:
            state = stored["state"]
            result["unavailable"][stage] = {
                "state": state,
                "reason": "원본 백테스트에서 오류가 발생한 구간이라 성과 지표를 계산할 수 없습니다."
                          if state == "BACKTEST_ERROR" else "이 구간의 백테스트 결과가 아직 완료되지 않았습니다."}
            continue
        if not dates or source.get("state") == "NOT_RUN":
            result["unavailable"][stage] = {"state": "NOT_RUN", "reason": "이 구간의 백테스트가 실행되지 않았습니다."}
            continue
        unit = frame.loc[frame["stage"].eq(stage)].copy()
        expected = stored.get("fills")
        if expected is not None and len(unit) != expected:
            raise ValueError(f"{stage} 체결 수 불일치: 장부 {len(unit)}, 상세 {expected}")
        if stored.get("net_bps") is not None and not np.isclose(
                unit["net_bps"].sum(), stored["net_bps"], rtol=1e-8, atol=1e-5):
            raise ValueError(f"{stage} 순손익 합계가 상세 페이지와 다르다")
        summary, trades, _curve = account.replay(
            unit, dates, quote_loader=load_quotes,
            equity_fraction=0.1 if basis == "compound" else None,
            notional_krw=notional_krw if basis == "amount" else None)
        if not np.isclose(trades["account_net_pnl_krw"].sum(), summary["net_pnl_krw"], rtol=0, atol=1e-4):
            raise ValueError("계좌 장부 합계와 순손익 불일치")
        summary["algorithm_id"] = aid
        summary["stage"] = stage
        summary["source"] = source
        result[metrics_key][stage] = summary
    write_json(output, result)
    return result


def publish(result: dict) -> None:
    path = detail_path(result["algorithm_id"])
    payload = json.loads(path.read_text())
    algorithm = payload["hierarchy"][0]["windows"][0]["algorithms"][0]
    basis = result.get("basis", "account")
    algorithm[f"{basis}_metrics"] = {stage: {key: value for key, value in report.items()
        if key not in {"daily_returns", "daily_pnl", "artifacts"}} for stage, report in result[f"{basis}_metrics"].items()}
    algorithm[f"{basis}_unavailable"] = result["unavailable"]
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--basis", choices=("account", "amount", "compound"), default="account")
    parser.add_argument("--notional-krw", type=float, default=amount.NOTIONAL_KRW)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--only", action="append")
    parser.add_argument("--prefix")
    parser.add_argument("--status-file", type=Path)
    args = parser.parse_args()
    if args.status_file is None:
        args.status_file = OUTPUT.with_name(f"performance_{args.basis}s_20260907") / "status.json"
    index = json.loads((SITE / "performance-index.json").read_text())
    ids = [a["algorithm_id"] for g in index["hierarchy"] for w in g["windows"] for a in w["algorithms"]]
    if args.only:
        ids = [aid for aid in ids if aid in args.only]
    if args.prefix:
        ids = [aid for aid in ids if aid.startswith(args.prefix)]
    OUTPUT.mkdir(parents=True, exist_ok=True)
    status = {"state": "RUNNING", "started_at": now_utc(), "total": len(ids),
              "completed": 0, "computed_stages": 0, "not_run_stages": 0, "errors": {}, "last_algorithm": None}
    write_json(args.status_file, status)
    started = time.monotonic()
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        pending = {pool.submit(calculate, aid, args.basis, args.notional_krw): aid for aid in ids}
        for future in as_completed(pending):
            aid = pending[future]
            try:
                result = future.result()
                publish(result)
                status["completed"] += 1
                status["computed_stages"] += len(result[f"{args.basis}_metrics"])
                status["not_run_stages"] += len(result["unavailable"])
            except Exception as error:
                status["errors"][aid] = f"{type(error).__name__}: {error}"
            status.update(last_algorithm=aid, elapsed_seconds=round(time.monotonic() - started, 1),
                          updated_at=now_utc())
            write_json(args.status_file, status)
            print(f"{status['completed']}/{len(ids)} algorithms; {status['computed_stages']} stages; "
                  f"{len(status['errors'])} errors; {aid}", flush=True)
    status.update(state="COMPLETE" if not status["errors"] else "INCOMPLETE", finished_at=now_utc())
    write_json(args.status_file, status)


if __name__ == "__main__":
    main()
