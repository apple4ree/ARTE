from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

if __package__:
    from .. import data as tickdata, profit
    from ..config import PROFIT_CACHE, TICK_ROOT, read_json
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from framework import data as tickdata, profit
    from framework.config import PROFIT_CACHE, TICK_ROOT, read_json


ACCESS_SCHEMA = "discovery_price_path_access.v1"
TOOL_SCHEMA = "discovery_price_path_tool.v1"


def access_manifest(package: Mapping[str, Any], *, profit_root: Path = PROFIT_CACHE,
                    tick_root: Path = TICK_ROOT) -> dict[str, Any]:
    
    source = package.get("path_observation") or {}
    anchors = source.get("anchors") or []
    required = {"anchor_id", "cohort", "cluster_id", "symbol", "date", "tick"}
    execution = _execution_by_anchor(package)
    cleaned = []
    for row in anchors:
        if not isinstance(row, Mapping) or not required <= set(row):
            continue
        row = {
            "anchor_id": str(row["anchor_id"]), "cohort": str(row["cohort"]),
            "cluster_id": str(row["cluster_id"]), "symbol": str(row["symbol"]).zfill(6),
            "date": str(row["date"]), "tick": int(row["tick"]),
            "entry_queue_status": row.get("entry_queue_status"),
            "entry_fill_tick": _int_or_none(row.get("entry_fill_tick")),
            "entry_wait_ticks": _int_or_none(row.get("entry_wait_ticks")),
            "entry_wait_seconds": _float_or_none(row.get("entry_wait_seconds")),
            "entry_queue_fraction": _float_or_none(row.get("entry_queue_fraction")),
            "entry_oracle_ask_tick": _int_or_none(row.get("entry_oracle_ask_tick")),
            "entry_fill_before_oracle_ask": _bool_or_none(
                row.get("entry_fill_before_oracle_ask")),
        }
        if str(row["anchor_id"]) in execution:
            row["canonical_execution"] = execution[str(row["anchor_id"])]
        cleaned.append(row)
    if not cleaned:
        raise ValueError("price path tool permitted Feature Profile anchor value")
    horizon = str(source.get("horizon_key") or (package.get("config") or {}).get("horizon_key") or "")
    if not horizon:
        raise ValueError("price path tool of horizon_key value")
    raw_root = package.get("discovery_profit_root") or profit_root


    source_profit_root = Path(str(raw_root)).expanduser().resolve() if raw_root else None



    available = (_cached_anchors(cleaned, horizon=horizon, profit_root=source_profit_root)
                 if source_profit_root is not None and source_profit_root.is_dir() else None)
    if available is not None:
        cleaned = available
    if not cleaned:
        raise FileNotFoundError(
            "linked discovery profit cache permitted in Feature Profile anchor value")
    return {
        "schema": ACCESS_SCHEMA,
        "horizon_key": horizon,
        "anchors": sorted(cleaned, key=lambda r: (r["cluster_id"], r["symbol"], r["date"],
                                                     r["tick"], r["anchor_id"])),
        "profit_root": str(source_profit_root) if source_profit_root is not None else None,
        "tick_root": str(Path(tick_root)),
        "path_source": ("CURRENT_DIRECTION_CACHE" if available is not None
                        else "RAW_TICK_ANCHOR_WINDOW"),
    }


def _execution_by_anchor(package: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    
    replay = package.get("canonical_execution_anchor_replay") or {}
    value = replay.get("outcomes_path")
    if not value:
        return {}
    path = _existing_path(value)
    if path is None:
        return {}
    try:
        frame = pd.read_parquet(path)
    except Exception:
        return {}
    required = {"anchor_id", "execution_label"}
    if not required <= set(frame):
        return {}
    fields = ("execution_label", "ledger_status", "fill_tick", "exit_tick", "entry_price",
              "net_bps", "gross_bps", "exit_reason", "holding_seconds", "diagnostic_cohort")
    return {
        str(row.anchor_id): {
            key: _number_or_none(getattr(row, key, None)) if key in {
                "fill_tick", "exit_tick", "entry_price", "net_bps", "gross_bps", "holding_seconds"}
            else (str(getattr(row, key)) if getattr(row, key, None) is not None
                  and not pd.isna(getattr(row, key)) else None)
            for key in fields if key in frame.columns
        }
        for row in frame.itertuples(index=False)
    }


def _existing_path(value: Any) -> Path | None:
    candidate = Path(str(value))
    choices = [candidate] if candidate.is_absolute() else [
        Path.cwd() / candidate,
        Path(__file__).resolve().parents[2] / candidate,
    ]
    return next((path for path in choices if path.is_file()), None)


def _cached_anchors(anchors: Sequence[Mapping[str, Any]], *, horizon: str,
                    profit_root: Path) -> list[dict[str, Any]] | None:
    
    partitions = Path(profit_root) / "partitions"
    if not partitions.is_dir():
        return None
    grouped: dict[tuple[str, str, str], list[Mapping[str, Any]]] = {}
    for row in anchors:
        key = (str(row["cluster_id"]), str(row["symbol"]).zfill(6), str(row["date"]))
        grouped.setdefault(key, []).append(row)
    available: list[dict[str, Any]] = []
    for (cluster, symbol, date), rows in grouped.items():
        label_path = partitions / cluster / symbol / date / "path_labels.parquet"
        if not label_path.exists():
            continue
        try:
            labels = profit.path_labels(cluster, symbol, date, horizon=horizon,
                                        root=Path(profit_root))
        except profit.CacheError:

            return None
        complete_column = f"complete__{horizon}"
        if complete_column not in labels:
            continue
        completed = {int(value) for value in labels.loc[labels[complete_column], "tick_idx"]}
        available.extend(dict(row) for row in rows if int(row["tick"]) in completed)
    return available


def write_access_manifest(path: Path, access: Mapping[str, Any]) -> None:

    from .runtime import assert_no_test_artifact

    assert_no_test_artifact(access, where="price_path access permissions")
    Path(path).write_text(json.dumps(access, ensure_ascii=False, sort_keys=True), encoding="utf-8")


def read_access_manifest(path: Path) -> dict[str, Any]:
    value = read_json(Path(path))
    if value.get("schema") != ACCESS_SCHEMA:
        raise ValueError("price path tool Access-permission format differs")
    if not value.get("anchors"):
        raise ValueError("price path tool Access permissions are empty")
    return value


def list_price_paths(access: Mapping[str, Any], *, cohort: str | None = None,
                     execution_label: str | None = None, diagnostic_cohort: str | None = None,
                     cluster: str | None = None,
                     limit: int = 6, offset: int = 0) -> dict[str, Any]:
    
    if limit < 1 or limit > 20:
        raise ValueError("limit must be in 1..20")
    if offset < 0:
        raise ValueError("offset must be >= 0")
    rows = list(access.get("anchors") or [])
    if cohort is not None:
        rows = [row for row in rows if row["cohort"] == str(cohort)]
    if execution_label is not None:
        rows = [row for row in rows
                if str((row.get("canonical_execution") or {}).get("execution_label"))
                == str(execution_label)]
    if diagnostic_cohort is not None:
        rows = [row for row in rows
                if str((row.get("canonical_execution") or {}).get("diagnostic_cohort"))
                == str(diagnostic_cohort)]
    if cluster is not None:
        rows = [row for row in rows if row["cluster_id"] == str(cluster)]
    total = len(rows)
    rows = rows[offset:offset + limit]
    return {
        "schema": TOOL_SCHEMA,
        "discovery_only": True,
        "horizon_key": access["horizon_key"],
        "available": len(rows), "total": total, "offset": offset,
        "paths": [{
            "path_id": path_id(row, str(access["horizon_key"])),
            "cohort": row["cohort"], "cluster_id": row["cluster_id"],
            "symbol": row["symbol"], "date": row["date"], "anchor_tick": row["tick"],
            "entry_queue_status": row.get("entry_queue_status"),
            **({"execution_label": row["canonical_execution"].get("execution_label")}
               if row.get("canonical_execution") is not None else {}),
            **({"diagnostic_cohort": row["canonical_execution"].get("diagnostic_cohort")}
               if row.get("canonical_execution") is not None else {}),
            **({"canonical_execution": row["canonical_execution"]}
               if row.get("canonical_execution") is not None else {}),
        } for row in rows],
    }


def get_price_path(access: Mapping[str, Any], *, cluster: str, symbol: str, date: str,
                   anchor_tick: int, horizon: str | None = None, pre_seconds: float = 10.0,
                   max_points: int = 160) -> dict[str, Any]:
    
    key = str(horizon or access["horizon_key"])
    if key != str(access["horizon_key"]):
        raise ValueError(f"In this call {access['horizon_key']} only this path may be opened")
    if not (0.0 <= float(pre_seconds) <= 60.0):
        raise ValueError("pre_seconds must be in 0..60 seconds")
    if not (8 <= int(max_points) <= 400):
        raise ValueError("max_points must be in 8..400")

    row = _allowed_anchor(access, cluster, symbol, date, anchor_tick)
    arrays, _source = tickdata.load(row["symbol"], row["date"], Path(access["tick_root"]))
    bid = np.asarray(arrays["bid_price"], dtype=float)[:, 0]
    ask = np.asarray(arrays["ask_price"], dtype=float)[:, 0]
    time_s = np.asarray(arrays["time_s"], dtype=float)
    start_tick = int(row["tick"])
    cached = access.get("path_source", "CURRENT_DIRECTION_CACHE") == "CURRENT_DIRECTION_CACHE"
    label = None
    if cached:
        root = access.get("profit_root")
        if root is None:
            raise ValueError("price path cache root value")
        labels = profit.path_labels(row["cluster_id"], row["symbol"], row["date"], horizon=key,
                                    root=Path(str(root)))
        selected = labels[labels.tick_idx == start_tick]
        if len(selected) != 1:
            raise ValueError("profitable path cache at anchor tick is missing")
        label = selected.iloc[0]
        if not bool(label[f"complete__{key}"]):
            raise ValueError("Not a complete profitable path")
        end_tick = start_tick + int(label[f"window_end_delta_ticks__{key}"])
        oracle_tick = start_tick + int(label[f"best_ask_delta_ticks__{key}"])
    else:
        end_tick = _raw_window_end(time_s, start_tick, key)
        future_ask = ask[start_tick + 1:end_tick + 1]
        oracle_tick = start_tick + 1 + int(np.argmax(future_ask))
    if end_tick >= len(time_s):
        raise ValueError("source tick Lengths differ from the profitable path")
    before_tick = int(np.searchsorted(time_s, time_s[start_tick] - float(pre_seconds), side="left"))
    indices = _sample_indices(before_tick, end_tick, int(max_points),
                              required=(start_tick, oracle_tick, end_tick))
    points = [{
        "tick": int(idx),
        "elapsed_ms": round(float((time_s[idx] - time_s[start_tick]) * 1000.0), 3),
        "bid_1": _float_or_none(bid[idx]), "ask_1": _float_or_none(ask[idx]),
    } for idx in indices]
    return {
        "schema": TOOL_SCHEMA,
        "path_id": path_id(row, key),
        "discovery_only": True,
        "execution_proof": False,
        "path_source": str(access.get("path_source", "CURRENT_DIRECTION_CACHE")),
        "cohort": row["cohort"], "cluster_id": row["cluster_id"],
        "symbol": row["symbol"], "date": row["date"], "horizon_key": key,
        "anchor": {"tick": start_tick, "bid_1": _float_or_none(bid[start_tick]),
                   "ask_1": _float_or_none(ask[start_tick])},
        "price_opportunity": {
            "entry_price": "BID1 at anchor", "exit_price": "future best ASK1",
            "best_ask_tick": oracle_tick, "best_ask_1": _float_or_none(ask[oracle_tick]),
            "best_ask_gross_bps": _raw_bps(bid[start_tick], ask[oracle_tick]),
            "window_end_tick": end_tick,
            "fixed_ask_gross_bps": _raw_bps(bid[start_tick], ask[end_tick]),
        },
        "entry_queue": {
            "status": row.get("entry_queue_status"),
            "fill_tick": row.get("entry_fill_tick"),
            "wait_ticks": row.get("entry_wait_ticks"),
            "wait_seconds": row.get("entry_wait_seconds"),
            "queue_fraction_ahead": row.get("entry_queue_fraction"),
            "fill_before_oracle_ask": row.get("entry_fill_before_oracle_ask"),
        },
        **({"canonical_execution": {
                **dict(row["canonical_execution"]),
                "discovery_diagnostic_only": True,
            }} if row.get("canonical_execution") is not None else {}),
        "points": points,
    }


def get_pre_anchor_microstructure(access: Mapping[str, Any], *, cluster: str, symbol: str,
                                  date: str, anchor_tick: int, horizon: str | None = None,
                                  pre_seconds: float = 30.0,
                                  max_points: int = 160) -> dict[str, Any]:
    
    key = str(horizon or access["horizon_key"])
    if key != str(access["horizon_key"]):
        raise ValueError(f"In this call {access['horizon_key']} only this path may be opened")
    if not (0.0 <= float(pre_seconds) <= 60.0):
        raise ValueError("pre_seconds must be in 0..60 seconds")
    if not (8 <= int(max_points) <= 400):
        raise ValueError("max_points must be in 8..400")

    row = _allowed_anchor(access, cluster, symbol, date, anchor_tick)
    arrays, _source = tickdata.load(row["symbol"], row["date"], Path(access["tick_root"]))
    bid = np.asarray(arrays["bid_price"], dtype=float)
    ask = np.asarray(arrays["ask_price"], dtype=float)
    bid_qty = np.asarray(arrays["bid_qty"], dtype=float)
    ask_qty = np.asarray(arrays["ask_qty"], dtype=float)
    time_s = np.asarray(arrays["time_s"], dtype=float)
    start_tick = int(row["tick"])
    if start_tick < 0 or start_tick >= len(time_s):
        raise ValueError("source tick at anchor value")
    before_tick = int(np.searchsorted(
        time_s, time_s[start_tick] - float(pre_seconds), side="left"))
    indices = _sample_indices(before_tick, start_tick, int(max_points), required=(start_tick,))
    buy = arrays.get("buy_volume")
    sell = arrays.get("sell_volume")
    has_trade_direction = buy is not None and sell is not None
    if has_trade_direction:
        buy = np.asarray(buy, dtype=float)
        sell = np.asarray(sell, dtype=float)

    def point(idx: int) -> dict[str, Any]:
        value = {
            "tick": int(idx),
            "elapsed_ms": round(float((time_s[idx] - time_s[start_tick]) * 1000.0), 3),
            "bid_1": _float_or_none(bid[idx, 0]),
            "ask_1": _float_or_none(ask[idx, 0]),
            "bid_qty_1": _float_or_none(bid_qty[idx, 0]),
            "ask_qty_1": _float_or_none(ask_qty[idx, 0]),
            "bid_depth_10": _float_or_none(np.sum(bid_qty[idx])),
            "ask_depth_10": _float_or_none(np.sum(ask_qty[idx])),
        }
        value["buy_volume"] = _float_or_none(buy[idx]) if has_trade_direction else None
        value["sell_volume"] = _float_or_none(sell[idx]) if has_trade_direction else None
        return value

    available_fields = ["bid_1", "ask_1", "bid_qty_1", "ask_qty_1",
                        "bid_depth_10", "ask_depth_10"]
    if has_trade_direction:
        available_fields.extend(("buy_volume", "sell_volume"))
    return {
        "schema": TOOL_SCHEMA,
        "path_id": path_id(row, key),
        "discovery_only": True,
        "execution_proof": False,
        "observation_boundary": "anchor tick at or before raw microstructure return only; post-anchor data none",
        "cohort": row["cohort"], "cluster_id": row["cluster_id"],
        "symbol": row["symbol"], "date": row["date"], "horizon_key": key,
        "anchor_tick": start_tick,
        "available_fields": available_fields,
        "points": [point(idx) for idx in indices],
    }


def _raw_window_end(time_s: np.ndarray, start_tick: int, horizon: str) -> int:
    
    if start_tick < 0 or start_tick >= len(time_s):
        raise ValueError("source tick at anchor value")
    prefix, value = str(horizon)[:1], str(horizon)[1:]
    if not value.isdigit() or prefix not in {"T", "S"}:
        raise ValueError(f"Unknown price path horizon: {horizon}")
    if prefix == "T":
        end = start_tick + int(value)
        complete = end < len(time_s)
    else:
        deadline = float(time_s[start_tick]) + float(int(value))
        end = int(np.searchsorted(time_s, deadline, side="right") - 1)
        complete = deadline <= float(time_s[-1]) and end > start_tick
    if not complete:
        raise ValueError("Not a complete profitable path")
    return int(end)


def _raw_bps(entry_bid: float, exit_ask: float) -> float | None:
    if not np.isfinite(entry_bid) or not np.isfinite(exit_ask) or entry_bid <= 0.0:
        return None
    return _float_or_none((float(exit_ask) / float(entry_bid) - 1.0) * 1.0e4)


def representative_observations(access: Mapping[str, Any]) -> dict[str, Any]:
    
    paths, observations = [], []
    for cohort in ("PROFIT", "LOSS"):
        available = list_price_paths(access, cohort=cohort, limit=1).get("paths") or []
        if not available:
            raise ValueError(f"{cohort} Price path unavailable")
        selected = available[0]
        path = get_price_path(
            access, cluster=str(selected["cluster_id"]), symbol=str(selected["symbol"]),
            date=str(selected["date"]), anchor_tick=int(selected["anchor_tick"]),
            max_points=80)
        paths.append(path)
        anchor, opportunity, queue = path["anchor"], path["price_opportunity"], path["entry_queue"]
        observations.append({
            "path_id": path["path_id"], "cohort": path["cohort"],
            "observations": [
                f"anchor tick {anchor['tick']} from BID1={anchor['bid_1']}, ASK1={anchor['ask_1']}",
                f"Future maximum ASK1={opportunity['best_ask_1']} occurs at tick {opportunity['best_ask_tick']} (discovery oracle)",
                f"entry queue status={queue['status']}, wait_ticks={queue['wait_ticks']}, fill_before_oracle_ask={queue['fill_before_oracle_ask']}",
            ],
        })
    return {"selection": "First permitted anchor path per cohort in sorted order", "paths": paths,
            "path_observations": observations}


def path_id(row: Mapping[str, Any], horizon: str) -> str:
    return f"{row['anchor_id']}:{horizon}"


def _allowed_anchor(access: Mapping[str, Any], cluster: str, symbol: str, date: str,
                    anchor_tick: int) -> dict[str, Any]:
    target = (str(cluster), str(symbol).zfill(6), str(date), int(anchor_tick))
    for row in access.get("anchors") or []:
        key = (str(row["cluster_id"]), str(row["symbol"]).zfill(6), str(row["date"]),
               int(row["tick"]))
        if key == target:
            return dict(row)
    raise ValueError("Feature Profile Discovery anchor Paths outside these anchors cannot be opened")


def _sample_indices(start: int, end: int, maximum: int, *, required: Sequence[int]) -> list[int]:
    all_indices = np.arange(start, end + 1, dtype=int)
    if len(all_indices) > maximum:
        all_indices = np.linspace(start, end, maximum, dtype=int)
    return sorted(set(int(v) for v in all_indices) | {int(v) for v in required})


def _float_or_none(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if np.isfinite(number) else None


def _number_or_none(value: Any) -> float | int | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(number):
        return None
    return int(number) if number.is_integer() else number


def _int_or_none(value: Any) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def _bool_or_none(value: Any) -> bool | None:
    return bool(value) if isinstance(value, (bool, np.bool_)) else None


TOOLS = [
    {
        "name": "list_price_paths",
        "description": "Find PROFIT/LOSS/BACKGROUND price paths at Discovery Feature Profile anchors and candidates by canonical execution diagnostic cohort.",
        "annotations": {"readOnlyHint": True, "destructiveHint": False,
                        "idempotentHint": True, "openWorldHint": False},
        "inputSchema": {
            "type": "object",
            "properties": {
                "cohort": {"type": "string", "enum": ["PROFIT", "LOSS", "BACKGROUND"]},
                "execution_label": {"type": "string"},
                "diagnostic_cohort": {"type": "string"},
                "cluster": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 20},
                "offset": {"type": "integer", "minimum": 0},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_price_path",
        "description": "Read BID1/ASK1 price movements and oracle price opportunities at one permitted Discovery anchor. This is not fill evidence.",
        "annotations": {"readOnlyHint": True, "destructiveHint": False,
                        "idempotentHint": True, "openWorldHint": False},
        "inputSchema": {
            "type": "object",
            "properties": {
                "cluster": {"type": "string"}, "symbol": {"type": "string"},
                "date": {"type": "string"}, "anchor_tick": {"type": "integer", "minimum": 0},
                "horizon": {"type": "string"},
                "pre_seconds": {"type": "number", "minimum": 0, "maximum": 60},
                "max_points": {"type": "integer", "minimum": 8, "maximum": 400},
            },
            "required": ["cluster", "symbol", "date", "anchor_tick"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_pre_anchor_microstructure",
        "description": "Read only raw quote prices, quote depth, and directional traded volumes preceding one permitted Discovery anchor. Do not return post-anchor prices or future outcomes.",
        "annotations": {"readOnlyHint": True, "destructiveHint": False,
                        "idempotentHint": True, "openWorldHint": False},
        "inputSchema": {
            "type": "object",
            "properties": {
                "cluster": {"type": "string"}, "symbol": {"type": "string"},
                "date": {"type": "string"}, "anchor_tick": {"type": "integer", "minimum": 0},
                "horizon": {"type": "string"},
                "pre_seconds": {"type": "number", "minimum": 0, "maximum": 60},
                "max_points": {"type": "integer", "minimum": 8, "maximum": 400},
            },
            "required": ["cluster", "symbol", "date", "anchor_tick"],
            "additionalProperties": False,
        },
    },
]


def serve(access: Mapping[str, Any], *, call_log: Path | None = None) -> None:
    
    for line in sys.stdin:
        request: Mapping[str, Any] | None = None
        try:
            request = json.loads(line)
            method = request.get("method")
            if method == "notifications/initialized":
                continue
            if method == "initialize":
                result = {"protocolVersion": request.get("params", {}).get("protocolVersion", "2025-03-26"),
                          "capabilities": {"tools": {}},
                          "serverInfo": {"name": "discovery-price-path", "version": "1.0"},
                          "instructions": (
                              "These tools are read-only. They expose only selected discovery "
                              "Feature Profile anchors. Future best ASK values are oracle price "
                              "opportunities, never execution, validation, or OOS proof.")}
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                params = request.get("params") or {}
                name, arguments = params.get("name"), params.get("arguments") or {}
                if name == "list_price_paths":
                    result_value = list_price_paths(access, **arguments)
                elif name == "get_price_path":
                    result_value = get_price_path(access, **arguments)
                elif name == "get_pre_anchor_microstructure":
                    result_value = get_pre_anchor_microstructure(access, **arguments)
                else:
                    raise ValueError(f"unknown tool: {name}")
                _record_call(call_log, str(name), arguments)
                result = {"content": [{"type": "text", "text": json.dumps(
                    result_value, ensure_ascii=False)}], "structuredContent": result_value}
            else:
                continue
            if "id" in request:
                _write({"jsonrpc": "2.0", "id": request["id"], "result": result})
        except Exception as exc:
            if isinstance(request, Mapping) and "id" in request:
                _write({"jsonrpc": "2.0", "id": request["id"],
                        "error": {"code": -32000, "message": str(exc)}})


def _write(value: Mapping[str, Any]) -> None:
    sys.stdout.write(json.dumps(value, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _record_call(path: Path | None, name: str, arguments: Mapping[str, Any]) -> None:
    if path is None:
        return
    with Path(path).open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"tool": str(name), "arguments": dict(arguments)},
                                ensure_ascii=False, sort_keys=True) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--access-manifest", required=True, type=Path)
    parser.add_argument("--call-log", type=Path, default=None)
    args = parser.parse_args()
    serve(read_access_manifest(args.access_manifest), call_log=args.call_log)


if __name__ == "__main__":
    main()
