"""미국장 틱을 1분봉 OHLCV+VWAP 로 접는다. 비교 방법(R&D-Agent-Quant · FaVOR · AlphaForge · AlphaQCM)의 공통 입력.

framework/ 는 import 하지 않는다. 원본 parquet 을 직접 읽는다. 정본이 바뀌어도 비교군 입력이 따라 흔들리지 않게.

봉 정의
  · 체결가 기준. open/high/low/close = 그 분 안 첫/최고/최저/마지막 체결가, volume = 체결 수량 합,
    vwap = Σ(가격 × 수량) / Σ수량
  · 방향 표시가 없는 체결(Nasdaq 숨은 주문 체결)도 넣는다. 실제로 오간 거래다
  · 시각은 봉 시작 시각(뉴욕). 09:30 봉 = [09:30:00, 09:31:00). 봉 t 를 보고 한 결정은 t+1분부터 집행할 수 있다
  · 체결이 없는 분은 가격 NaN, volume 0. 채우지 않는다
  · factor = 1 (이 기간 분할 없음: 전일 종가 대비 시가 갭이 8% 넘는 날이 없다), change = 직전 봉 close 대비
  · 정규장(09:30~16:00) 밖 체결과 flags 에 bad ts / bad book 표시된 체결은 뺀다

종목군
  a10  지금 우리 run(research_20260929T031718Z)과 같은 10종목. 쪼개 둔 원본(split)에서 읽는다
  b    S&P 500 구성 종목 중 Nasdaq 상장 보통주. Nasdaq 전종목 원본(processed/bulk)에서 읽는다.
       목록은 universe_b.json (--build-universe-b 로 만든다)
  둘 다 벤치마크 SPY 를 봉에 넣되 Qlib instruments/all.txt 에서는 뺀다 (사고팔 종목이 아니다)

출력 (data/<universe>/)
  bars_1min.parquet, bars_day.parquet   긴 표 (datetime, instrument, 필드)
  qlib/                                  Qlib 형식 (calendars · instruments · features/*.{1min,day}.bin)
  manifest.json                          원본 identity · 종목-일별 체결 수 · 빈 분 수 · 못 찾은 종목

    .venv/bin/python baseline/make_bars.py --universe a10
    .venv/bin/python baseline/make_bars.py --build-universe-b
    .venv/bin/python baseline/make_bars.py --universe b --processes 2
"""
from __future__ import annotations

import argparse
import csv
import glob
import json
import re
import xml.etree.ElementTree as ET
import zipfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.compute as pc
import pyarrow.parquet as pq

SPLIT = Path("/home/dgu/tick/databento_us/split")
PROCESSED = Path("/home/dgu/tick/databento_us/processed")
FILE_MANIFESTS = Path("/home/dgu/tick/databento_us/manifests/files")
HERE = Path(__file__).resolve().parent
REFERENCE = HERE / "data" / "reference"
UNIVERSE_B = HERE / "universe_b.json"
BENCHMARK = "SPY"
A10 = ("AAPL", "AMZN", "GOOGL", "INTC", "IREN", "KLAC", "MSFT", "MU", "NVDA", "PLTR")
# 발굴 · 검증 · Final 15일만 만든다. 봉인 구간(09-08~09-14)은 만들지 않는다
SPLITS = {
    "train": ("20260817", "20260818", "20260819", "20260820", "20260821"),
    "valid": ("20260824", "20260825", "20260826", "20260827", "20260828"),
    "test": ("20260831", "20260901", "20260902", "20260903", "20260904"),
}
FIELDS = ("open", "high", "low", "close", "volume", "vwap", "factor", "change")
BAD_FLAGS = 4 | 8          # F_MAYBE_BAD_BOOK | F_BAD_TS_RECV
TRADE_ROW = 11
UNDEF_PRICE = 2**63 - 1


BAR_SECONDS = 60          # 봉 길이(초). --seconds 로 바뀐다


def to_bars(ts: np.ndarray, price: np.ndarray, volume: np.ndarray, session: dict) -> pd.DataFrame:
    width = int(BAR_SECONDS) * 1_000_000_000
    minutes = int((session["close_ns"] - session["open_ns"]) // width)
    bar = (ts.astype(np.int64) - session["open_ns"]) // width
    grouped = pd.DataFrame({"bar": bar, "price": price, "volume": volume, "value": price * volume}).groupby("bar")
    out = pd.DataFrame({"open": grouped["price"].first(), "high": grouped["price"].max(),
                        "low": grouped["price"].min(), "close": grouped["price"].last(),
                        "volume": grouped["volume"].sum(), "value": grouped["value"].sum()})
    out = out.reindex(range(minutes))
    out["volume"] = out["volume"].fillna(0.0)
    out["vwap"] = out["value"] / out["volume"].where(out["volume"] > 0)
    out = out.drop(columns="value")
    start = pd.Timestamp(session["open_ns"], tz="UTC").tz_convert(session["timezone"]).tz_localize(None)
    out.index = start + pd.to_timedelta(out.index * int(BAR_SECONDS), unit="s")
    return out


def split_bars(symbol: str, date: str) -> tuple[pd.DataFrame, dict]:
    """쪼개 둔 원본(split) 한 종목-일."""
    path = glob.glob(str(SPLIT / date / f"{symbol}_*.parquet"))
    if len(path) != 1:
        raise FileNotFoundError(f"{symbol} {date}: parquet {len(path)}개")
    session = json.loads(pq.read_schema(path[0]).metadata[b"databento_us.session"])
    frame = pq.read_table(path[0], columns=["ts_recv", "current_price", "trading_volume", "source_flags"],
                          filters=[("data_type", "=", TRADE_ROW), ("ts_recv", ">=", session["open_ns"]),
                                   ("ts_recv", "<", session["close_ns"])]).to_pandas()
    frame = frame[((frame["source_flags"].to_numpy() & BAD_FLAGS) == 0)
                  & (frame["current_price"] > 0) & (frame["trading_volume"] > 0)]
    bars = to_bars(frame["ts_recv"].to_numpy(), frame["current_price"].to_numpy(float),
                   frame["trading_volume"].to_numpy(float), session)
    stat = Path(path[0]).stat()
    return bars, {"symbol": symbol, "date": date, "path": path[0], "bytes": stat.st_size, "mtime_ns": stat.st_mtime_ns,
                  "trades": int(len(frame)), "empty_minutes": int(bars["close"].isna().sum())}


def bulk_bars(date: str, symbols: tuple[str, ...]) -> tuple[list[tuple[str, pd.DataFrame, dict]], list[str]]:
    """Nasdaq 전종목 원본 하루. 파일을 행 묶음씩 읽어 체결만 거른다 (메모리 0.2GB 안팎)."""
    complete = json.loads((PROCESSED / date / "bulk" / "complete.json").read_text())
    job, session = complete["job_id"], complete["session"]
    day = f"{date[:4]}-{date[4:6]}-{date[6:]}"
    wanted = set(symbols)
    parts: dict[str, list] = {s: [] for s in symbols}
    for name in complete["files"]:
        mapping = json.loads((FILE_MANIFESTS / job / (Path(name).stem + ".json")).read_text())["symbol_mappings"]
        ids = {int(e["symbol"]): s for s, entries in mapping.items() if s in wanted
               for e in entries if str(e["start_date"]) <= day < str(e["end_date"])}
        if not ids:
            continue
        keys = np.array(sorted(ids), dtype=np.uint32)
        names = np.array([ids[k] for k in keys], dtype=object)
        source = pq.ParquetFile(PROCESSED / date / "bulk" / job / name)
        for index in range(source.metadata.num_row_groups):
            table = source.read_row_group(index, columns=["instrument_id", "ts_recv", "price", "size", "action", "flags"])
            table = table.filter(pc.equal(table["action"], pc.cast(b"T", table.schema.field("action").type)))
            instrument = table["instrument_id"].to_numpy()
            ts = table["ts_recv"].to_numpy().astype(np.int64)
            price = table["price"].to_numpy()
            size = table["size"].to_numpy()
            keep = (np.isin(instrument, keys) & (ts >= session["open_ns"]) & (ts < session["close_ns"])
                    & ((table["flags"].to_numpy() & BAD_FLAGS) == 0) & (price != UNDEF_PRICE) & (price > 0) & (size > 0))
            if keep.any():
                who = names[np.searchsorted(keys, instrument[keep])]
                chunk = pd.DataFrame({"symbol": who, "ts": ts[keep], "price": price[keep] / 1e9, "size": size[keep].astype(float)})
                for symbol, group in chunk.groupby("symbol"):
                    parts[symbol].append(group)
    out, missing = [], []
    for symbol in symbols:
        if not parts[symbol]:
            missing.append(symbol)
            continue
        frame = pd.concat(parts[symbol]).sort_values("ts", kind="stable")
        bars = to_bars(frame["ts"].to_numpy(), frame["price"].to_numpy(), frame["size"].to_numpy(), session)
        out.append((symbol, bars, {"symbol": symbol, "date": date, "job": job, "trades": int(len(frame)),
                                   "empty_minutes": int(bars["close"].isna().sum())}))
    print(f"{date} 끝 · {len(out)}종목 · 못 찾음 {missing}", flush=True)
    return out, missing


def add_factor_change(frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame.sort_values(["instrument", "datetime"]).reset_index(drop=True)
    frame["factor"] = 1.0
    previous = frame.groupby("instrument")["close"].transform(lambda s: s.ffill().shift())
    frame["change"] = frame["close"] / previous - 1.0
    return frame


def day_bars(minute: pd.DataFrame) -> pd.DataFrame:
    frame = minute.assign(date=minute["datetime"].dt.normalize(), value=minute["vwap"] * minute["volume"])
    grouped = frame.groupby(["instrument", "date"])
    out = pd.DataFrame({
        "open": grouped["open"].first(), "high": grouped["high"].max(), "low": grouped["low"].min(),
        "close": grouped["close"].last(), "volume": grouped["volume"].sum(), "value": grouped["value"].sum(),
    }).reset_index().rename(columns={"date": "datetime"})
    out["vwap"] = out["value"] / out["volume"]
    return add_factor_change(out.drop(columns="value"))


def dump_qlib(frame: pd.DataFrame, root: Path, freq: str) -> None:
    """Qlib 바이너리 형식. bin = [달력 시작 위치, 값...] float32 little-endian."""
    calendar = pd.DatetimeIndex(sorted(frame["datetime"].unique()))
    text = "%Y-%m-%d %H:%M:%S" if freq != "day" else "%Y-%m-%d"
    (root / "calendars").mkdir(parents=True, exist_ok=True)
    (root / "calendars" / f"{freq}.txt").write_text("\n".join(calendar.strftime(text)) + "\n")
    lines = []
    for symbol, part in frame.groupby("instrument"):
        series = part.set_index("datetime").reindex(calendar)
        folder = root / "features" / symbol.lower()
        folder.mkdir(parents=True, exist_ok=True)
        for field in FIELDS:
            np.hstack([[0.0], series[field].to_numpy(float)]).astype("<f4").tofile(folder / f"{field}.{freq}.bin")
        if symbol != BENCHMARK:
            lines.append(f"{symbol}\t{calendar[0]:%Y-%m-%d} 00:00:00\t{calendar[-1]:%Y-%m-%d} 23:59:59")
    (root / "instruments").mkdir(parents=True, exist_ok=True)
    (root / "instruments" / "all.txt").write_text("\n".join(lines) + "\n")


def dump_pseudo_minute(bars: pd.DataFrame, root: Path, seconds: int) -> None:
    """초 단위 봉을 '분봉' 으로 이름만 바꿔 Qlib 에 넣는다.

    Qlib 은 month/week/day/minute 주기만 받아서 `1s` 를 거부한다. AlphaForge 처럼
    Qlib 위에서만 도는 비교군을 초 해상도로 돌리려면 초 하나를 가짜 1분으로 매겨야 한다.
    실제 하루(23,400초)는 가짜 60일(각 390분)이 된다. 연산자의 `N봉 전` 은 `N초 전` 이다.
    pseudo_minute_map.csv 가 가짜 시각 ↔ 실제 시각을 잇는다.
    """
    real = pd.DatetimeIndex(sorted(bars["datetime"].unique()))
    per_day = 390
    start = pd.Timestamp("2001-01-02 09:30:00")
    fake = []
    for i in range(len(real)):
        day, slot = divmod(i, per_day)
        fake.append(start + pd.Timedelta(days=day) + pd.Timedelta(minutes=slot))
    fake = pd.DatetimeIndex(fake)
    mapping = pd.DataFrame({"pseudo_datetime": fake, "datetime": real})
    moved = bars.merge(mapping, on="datetime", how="left")
    moved = moved.drop(columns="datetime").rename(columns={"pseudo_datetime": "datetime"})
    dump_qlib(moved, root, "1min")
    root.mkdir(parents=True, exist_ok=True)
    mapping.to_csv(root / "pseudo_minute_map.csv", index=False)
    bounds = {}
    for name, dates in SPLITS.items():
        mask = mapping["datetime"].dt.strftime("%Y%m%d").isin(dates)
        got = mapping.loc[mask, "pseudo_datetime"]
        bounds[name] = [str(got.min()), str(got.max())]
    (root / "pseudo_minute_splits.json").write_text(json.dumps(bounds, indent=1))
    print(f"가짜 분봉 {len(moved):,}행 · 달력 {len(real):,} · 구간 {bounds}", flush=True)


def dump_pseudo_day(minute: pd.DataFrame, root: Path) -> None:
    """1분봉 하나를 '하루' 로 매긴 Qlib 일봉. 일봉만 받는 코드(FaVOR · R&D-Agent)를 고치지 않고 돌리려고.

    가짜 날짜는 2001-01-02 부터 영업일로 매긴다. pseudo_day_map.csv 가 가짜 날짜 ↔ 실제 분을 잇는다.
    구간 경계(학습·검증·테스트)도 같은 표로 옮긴다.
    """
    real = pd.DatetimeIndex(sorted(minute["datetime"].unique()))
    fake = pd.bdate_range("2001-01-02", periods=len(real))
    mapping = pd.DataFrame({"pseudo_date": fake, "datetime": real})
    root.mkdir(parents=True, exist_ok=True)
    mapping.to_csv(root / "pseudo_day_map.csv", index=False)
    frame = minute.merge(mapping, on="datetime").drop(columns="datetime").rename(columns={"pseudo_date": "datetime"})
    dump_qlib(frame, root, "day")
    bounds = {}
    for name, dates in SPLITS.items():
        inside = mapping[mapping["datetime"].dt.strftime("%Y%m%d").isin(dates)]
        bounds[name] = [f"{inside['pseudo_date'].min():%Y-%m-%d}", f"{inside['pseudo_date'].max():%Y-%m-%d}"]
    (root / "pseudo_day_splits.json").write_text(json.dumps(bounds, indent=1))


def spy_tickers(path: Path) -> set[str]:
    """SPY 보유 종목 xlsx 의 Ticker 열. openpyxl 없이 xlsx(xml) 를 직접 읽는다."""
    book = zipfile.ZipFile(path)
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    strings = ["".join(t.text or "" for t in si.iter(f"{{{ns['m']}}}t"))
               for si in ET.fromstring(book.read("xl/sharedStrings.xml")).findall("m:si", ns)]
    sheet = next(n for n in book.namelist() if n.startswith("xl/worksheets/sheet"))
    rows = []
    for row in ET.fromstring(book.read(sheet)).iter(f"{{{ns['m']}}}row"):
        cells = {}
        for cell in row.findall("m:c", ns):
            value = cell.find("m:v", ns)
            if value is not None:
                cells[re.match(r"[A-Z]+", cell.get("r")).group()] = (
                    strings[int(value.text)] if cell.get("t") == "s" else value.text)
        rows.append(cells)
    header = next(i for i, cells in enumerate(rows) if cells.get("A") == "Name")
    column = next(k for k, v in rows[header].items() if v == "Ticker")
    return {cells[column] for cells in rows[header + 1:] if re.fullmatch(r"[A-Z.\-]+", cells.get(column) or "")}


def build_universe_b() -> dict:
    """S&P 500 구성 종목 중 Nasdaq 상장 보통주. 기간(08-17~09-04) 당시 구성으로 되돌린다.

    09-21 정기 변경을 되돌린다: 그날 들어온 BE · ILMN · P 를 빼고 나간 TTD · TAP · BLDR 를 넣는다.
    08-18 RDDT 가 AVB 를 대신했지만 둘 다 NYSE 라 이 목록과 무관하다.
    """
    members = spy_tickers(REFERENCE / "spy_holdings_20260925.xlsx")
    members = (members - {"BE", "ILMN", "P"}) | {"TTD", "TAP", "BLDR"}
    with open(REFERENCE / "nasdaqlisted_20260929.txt") as handle:
        listed = {row["Symbol"] for row in csv.DictReader(handle, delimiter="|")
                  if row.get("Test Issue") == "N" and row.get("ETF") == "N"}
    record = {
        "symbols": sorted(m for m in members if m in listed), "benchmark": BENCHMARK,
        "rule": "S&P 500 members as of 2026-08-17..09-04 that are Nasdaq-listed (not ETF, not test issue)",
        "sources": {"spy_holdings": "State Street SPY daily holdings, as of 2026-09-25",
                    "nasdaq_listed": "nasdaqtrader.com SymDir nasdaqlisted.txt, 2026-09-29"},
        "adjustments": {"2026-09-21 quarterly rebalance undone": {"removed_additions": ["BE", "ILMN", "P"],
                                                                  "restored_deletions": ["TTD", "TAP", "BLDR"]},
                        "2026-08-18 RDDT for AVB": "both NYSE, no effect"},
    }
    UNIVERSE_B.write_text(json.dumps(record, indent=1) + "\n")
    print(f"universe_b: {len(record['symbols'])}종목 → {UNIVERSE_B}")
    return record


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--universe", choices=("a10", "b"), default="a10")
    parser.add_argument("--seconds", type=int, default=60, help="봉 길이(초). 60 이 기존 1분봉")
    parser.add_argument("--processes", type=int, default=2, help="b 에서 날짜를 동시에 몇 개 읽을지")
    parser.add_argument("--build-universe-b", action="store_true")
    parser.add_argument("--pseudo-day", action="store_true", help="이미 만든 1분봉으로 가짜 일봉 Qlib 만 만든다")
    args = parser.parse_args()
    globals()["BAR_SECONDS"] = int(args.seconds)
    if args.build_universe_b:
        build_universe_b()
        return
    if args.pseudo_day:
        out = HERE / "data" / args.universe
        dump_pseudo_day(pd.read_parquet(out / "bars_1min.parquet"), out / "qlib_pseudo_day")
        print(f"가짜 일봉 → {out / 'qlib_pseudo_day'}")
        return
    dates = [d for split in SPLITS.values() for d in split]
    out = HERE / "data" / args.universe
    parts, records, missing = [], [], {}
    if args.universe == "a10":
        symbols = (*A10, BENCHMARK)
        for date in dates:
            for symbol in symbols:
                bars, record = split_bars(symbol, date)
                parts.append(bars.rename_axis("datetime").reset_index().assign(instrument=symbol))
                records.append(record)
            print(f"{date} 끝", flush=True)
    else:
        symbols = (*json.loads(UNIVERSE_B.read_text())["symbols"], BENCHMARK)
        with ProcessPoolExecutor(args.processes) as pool:
            for date, (result, lost) in zip(dates, pool.map(bulk_bars, dates, [symbols] * len(dates))):
                for symbol, bars, record in result:
                    parts.append(bars.rename_axis("datetime").reset_index().assign(instrument=symbol))
                    records.append(record)
                if lost:
                    missing[date] = lost
    minute = add_factor_change(pd.concat(parts, ignore_index=True))
    out.mkdir(parents=True, exist_ok=True)
    if args.seconds != 60:
        # 해상도 비교용 봉. 기존 1분봉 산출물은 건드리지 않고 따로 쓴다.
        tag = f"{args.seconds}s"
        minute.to_parquet(out / f"bars_{tag}.parquet", index=False)
        dump_pseudo_minute(minute, out / f"qlib_{tag}_as_min", args.seconds)
        print(f"{tag} 봉 {len(minute):,}행 → {out / f'qlib_{tag}'}", flush=True)
        return
    day = day_bars(minute)
    minute.to_parquet(out / "bars_1min.parquet", index=False)
    day.to_parquet(out / "bars_day.parquet", index=False)
    dump_qlib(minute, out / "qlib", "1min")
    dump_qlib(day, out / "qlib", "day")
    (out / "manifest.json").write_text(json.dumps({
        "universe": args.universe, "symbols": [s for s in symbols if s != BENCHMARK], "benchmark": BENCHMARK,
        "splits": SPLITS, "source": str(SPLIT if args.universe == "a10" else PROCESSED),
        "bar": "1min, trade price, all trades incl. no-side, regular session, bar label = start (America/New_York)",
        "rows_1min": len(minute), "rows_day": len(day), "missing": missing, "symbol_days": records,
    }, ensure_ascii=False, indent=1))
    print(f"1분봉 {len(minute):,}행 · 일봉 {len(day):,}행 · 빈 분 {sum(r['empty_minutes'] for r in records):,}"
          f" · 못 찾은 종목-일 {sum(len(v) for v in missing.values())} → {out}")


if __name__ == "__main__":
    main()
