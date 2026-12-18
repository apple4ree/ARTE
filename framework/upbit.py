"""업비트 KRW 10단계 호가를 KST 수신 시각으로 읽고 ARTE 계좌에 재생한다."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from . import market

MARKET = "UPBIT_KRW"
SCHEMA = b"upbit_l10.v1"
MAX_GAP_S = 5
BOOK = [f"{side}_{field}_{level}" for side in ("ask", "bid")
        for field in ("price", "size") for level in range(1, 11)]
COLUMNS = ["market", "timestamp", "collected_at", *BOOK]


def import_quotes(paths, symbols, root, *, max_delay_s=5.0):
    """한 형식의 원본만 사용한다. 지연·누락은 보간하지 않는다."""
    if not symbols or not all(re.fullmatch(r"KRW-[A-Z0-9]+", s) for s in symbols):
        raise ValueError("KRW-BTC 형식으로 종목을 지정하세요")
    formats = {path.suffix for path in paths}
    if formats not in ({".csv"}, {".parquet"}):
        raise ValueError("CSV와 Parquet 중 한 형식만 선택하세요")
    parts = []
    for path in paths:
        chunks = (pd.read_csv(path, usecols=COLUMNS, chunksize=50000) if path.suffix == ".csv"
                  else [pd.read_parquet(path, columns=COLUMNS, filters=[("market", "in", symbols)])])
        for chunk in chunks:
            subset = chunk[chunk.market.isin(symbols)]
            if len(subset):
                parts.append(subset)
    if not parts:
        raise ValueError("선택한 종목의 호가가 없습니다")
    df = pd.concat(parts, ignore_index=True)
    received = pd.to_datetime(df.collected_at, format="ISO8601", utc=True).dt.tz_convert("Asia/Seoul")
    df["date"] = received.dt.strftime("%Y%m%d")
    df["us"] = ((received - received.dt.normalize()) // pd.Timedelta(microseconds=1)).astype("int64")
    df["delay_s"] = (received - pd.to_datetime(df.timestamp, unit="ms", utc=True)).dt.total_seconds()
    valid = df.delay_s.between(0, max_delay_s) & (df.bid_price_1 < df.ask_price_1)
    valid &= np.isfinite(df[BOOK]).all(axis=1) & (df[BOOK] > 0).all(axis=1)
    for side, sign in (("ask", 1), ("bid", -1)):
        prices = df[[f"{side}_price_{i}" for i in range(1, 11)]].to_numpy()
        valid &= (sign * np.diff(prices, axis=1) > 0).all(axis=1)
    clean = df[valid].sort_values("us", kind="stable").drop_duplicates(["market", "date", "us"])
    if set(clean.market) != set(symbols):
        raise ValueError("유효한 호가가 없는 종목이 있습니다")
    report = []
    for (symbol, date), group in clean.groupby(["market", "date"]):
        if len(group) < 2:
            raise ValueError(f"{symbol}/{date} 호가 부족")
        folder = root / date
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{symbol}_UPBIT.parquet"
        table = pa.Table.from_pandas(group, preserve_index=False)
        pq.write_table(table.replace_schema_metadata({b"upbit.schema": SCHEMA}), path)
        report.append(dict(symbol=symbol, date=date, quotes=len(group),
                           first=group.collected_at.iloc[0], last=group.collected_at.iloc[-1],
                           max_gap_s=group.us.diff().max() / 1e6))
    return {"source_rows": len(df), "excluded": len(df) - len(clean), "partitions": report}


def load_arrays(path):
    table = pq.read_table(path)
    if table.schema.metadata[b"upbit.schema"] != SCHEMA:
        raise ValueError("알 수 없는 업비트 호가 형식")
    us = table["us"].to_numpy()
    arrays = {"time_s": us / 1e6, "local_time": (us // 3600000000 * 10000000000
              + us // 60000000 % 60 * 100000000 + us % 60000000),
              "session_open_s": 0.0, "upbit_snapshot": True,
              "quote_segment": np.cumsum(np.r_[False, np.diff(us) > MAX_GAP_S * 1e6])}
    for side in ("bid", "ask"):
        for field, key in (("price", "price"), ("size", "qty")):
            arrays[f"{side}_{key}"] = np.column_stack([
                table[f"{side}_{field}_{i}"].to_numpy() for i in range(1, 11)]).astype(float)
    return arrays, path


def sweep(arrays, start, end, budget):
    """매수는 원화 예산으로, 매도는 매수한 수량으로 10단계까지 소진한다."""
    def consume(prices, sizes, target, buy):
        remaining = target
        result = 0.0
        for price, size in zip(prices, sizes):
            amount = min(remaining, size * price if buy else size)
            result += amount / price if buy else amount * price
            remaining -= amount
            if remaining <= target * 1e-12:
                return result
        raise ValueError("10단계 호가 잔량 부족으로 전량 체결을 가정할 수 없습니다")

    qty = consume(arrays["ask_price"][start], arrays["ask_qty"][start], budget, True)
    proceeds = consume(arrays["bid_price"][end], arrays["bid_qty"][end], qty, False)
    if min(budget, proceeds) < 5000:
        raise ValueError("원화 마켓 최소 주문 금액 미달")
    return budget / qty, proceeds / qty, qty


def replay(root, output, symbols, dates, signal, notional, initial_cash):
    from . import account, canonical, config
    if market.active()["market_id"] != MARKET:
        raise ValueError("FRAMEWORK_MARKET에 업비트 원화 시장 설정을 지정하세요")
    profile = {
        "profile_id": "UPBIT_KRW_L10_S30", "input_format": "upbit_l10",
        "decision": {"basis": "EVERY_TICK", "interval_seconds": None, "delay_ticks": 1},
        "entry": {"model": "TAKER_L10"},
        "exit": {"model": "TAKER_L10", "max_holding_seconds": 30},
        "horizon": {"primary_seconds": 30}, "queue": {"order_notional_krw": notional},
        "fee_bps": config.FEE_BPS, "max_gap_s": MAX_GAP_S,
    }
    profile["profile_sha256"] = config.sha256_json(profile)[:16]
    contract = {"entry_program": {"signal": signal}}
    config.write_json(output / "contract.json", contract)
    config.write_json(output / "execution.json", profile)
    path = output / "ledger.parquet"
    result = canonical.run_backtest({"UPBIT": contract}, {"UPBIT": symbols}, dates, path,
                                   canonical=profile, root=root, workers=1)
    if result["errors"] or result["missing"]:
        raise ValueError((result["errors"] + result["missing"])[:3])
    frame = pd.read_parquet(path)
    summary, trades, _ = account.replay(frame, dates, root=root, initial_cash_krw=initial_cash,
                                         notional_krw=notional)
    trades.to_parquet(output / "trades.parquet", index=False)
    summary.update(market=market.identity(), decisions=result["totals"], symbols=symbols)
    config.write_json(output / "summary.json", summary)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--input", type=Path, nargs="+")
    source.add_argument("--prepared", type=Path, help="이미 변환한 업비트 실행 폴더")
    parser.add_argument("--symbols", nargs="+")
    parser.add_argument("--market-discovery", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--signal", type=Path, help="ARTE 진입식 JSON. 기본은 최우선 호가 잔량 불균형 > 0.5")
    parser.add_argument("--fee-bps", type=float, default=10, help="가정한 왕복 비용")
    parser.add_argument("--notional", type=float, default=100000)
    parser.add_argument("--cash", type=float, default=10000000)
    args = parser.parse_args()
    if not np.isfinite(args.fee_bps) or args.fee_bps < 0:
        parser.error("왕복 비용은 0 이상의 유한한 값이어야 합니다")
    signal = json.loads(args.signal.read_text()) if args.signal else {
        "op": "compare", "input": {"op": "primitive", "primitive_id": "book_imbalance"},
        "comparator": ">", "value": 0.5}
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    if args.prepared:
        base = args.prepared.resolve()
        old = market.load(base / "market.json")
        if old["market_id"] != MARKET:
            parser.error("업비트 원화 시장 실행 폴더가 아닙니다")
        root = Path(old["data_root"])
        report = json.loads((base / "inputs.json").read_text())
        if args.symbols:
            report["partitions"] = [p for p in report["partitions"] if p["symbol"] in args.symbols]
            if set(args.symbols) != {p["symbol"] for p in report["partitions"]}:
                parser.error("저장된 호가에 없는 종목입니다")
    else:
        root = output / "quotes"
        report = import_quotes(args.input, args.symbols or ["KRW-BTC"], root)
    symbols = sorted({p["symbol"] for p in report["partitions"]})
    dates = sorted({p["date"] for p in report["partitions"]})
    spec = market.write_spec({"market_id": MARKET, "data_root": str(root),
                              "fee_bps": args.fee_bps, "timezone": "Asia/Seoul",
                              "feature_text": {"minute_of_session": {
                                  "observable_description": "자정 KST부터 지난 분 (0~1440)"}}}, output / "market.json")
    # 비용은 config와 catalog 최초 import 때 확정된다.
    os.environ[market.ENV] = str(spec)
    from . import config
    if args.input:
        report["files"] = [{"name": p.name, "sha256": config.sha256_file(p)} for p in args.input]
    config.write_json(output / "inputs.json", report)
    if args.market_discovery:
        from . import market_discovery
        observations = market_discovery.discover({d: symbols for d in dates}, root)
        config.write_json(output / "market_discovery.json", observations)
    summary = replay(root, output, symbols, dates, signal, args.notional, args.cash)
    print(json.dumps({k: summary[k] for k in ("symbols", "dates", "fills", "net_pnl_krw", "decisions")},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
