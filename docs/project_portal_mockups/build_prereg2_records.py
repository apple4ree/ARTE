"""사전등록 2차 W1a·W2a·W3a 의 동결 unit 을 성과 포털 기록으로 내보낸다.

각 unit 의 발굴·Validation·Final 요약과 체결 장부를 읽어
evaluation-trade-replay.json 에 그룹 하나를 넣고 거래 카탈로그를 쓴다.
가격경로 창은 build_performance_trade_windows.py 가 이어서 만든다.
"""

from __future__ import annotations

import glob
import json
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SITE = Path(__file__).parent / "hybrid_site"
PAYLOAD_PATH = SITE / "evaluation-trade-replay.json"
CATALOG_DIR = SITE / "evaluation-trade-replay-catalogs"
EXPERIMENTS = PROJECT_ROOT / "Sandbox_12/framework/Experiments"

PREREG_GROUP = ("PREREG2_SPREAD_GATE_20260903", "사전등록 2차 · 스프레드 문턱 · 250종목")
MINI_GROUP = ("MINI_MEMORY_20260904", "mini memory · 발굴과 Final 을 3주 떼어놓은 실험")
COST_BPS = 23.0

RUNS = [
    {"tag": "W1a", "dir": "prereg2_W1a_20260903", "group": PREREG_GROUP,
     "window_id": "PREREG2-W1A", "window_label": "W1a · 발굴 04-10 · Val 04-13 · Final 04-14~15", "excluded": False},
    {"tag": "W1b", "dir": "prereg2_W1b_20260903", "group": PREREG_GROUP,
     "window_id": "PREREG2-W1B", "window_label": "W1b · 발굴 04-10 · Val 04-13 · Final 04-14~15", "excluded": False},
    {"tag": "W2a", "dir": "prereg2_W2a_20260903", "group": PREREG_GROUP,
     "window_id": "PREREG2-W2A", "window_label": "W2a · 발굴 04-16 · Val 04-17 · Final 04-20~21", "excluded": False},
    {"tag": "W2b", "dir": "prereg2_W2b_20260903", "group": PREREG_GROUP,
     "window_id": "PREREG2-W2B", "window_label": "W2b · 발굴 04-16 · Val 04-17 · Final 04-20~21", "excluded": False},
    {"tag": "W3a", "dir": "prereg2_W3a_20260903", "group": PREREG_GROUP,
     "window_id": "PREREG2-W3A", "window_label": "W3a · 발굴 04-22 · Val 04-23 · Final 04-24 (확증 표본 제외)", "excluded": True},
    {"tag": "W3b", "dir": "prereg2_W3b_20260903", "group": PREREG_GROUP,
     "window_id": "PREREG2-W3B", "window_label": "W3b · 발굴 04-22 · Val 04-23 · Final 04-24 (확증 표본 제외)", "excluded": True},
    {"tag": "MINI", "dir": "mini_memory_20260904", "group": MINI_GROUP,
     "window_id": "MINI-MEMORY", "window_label": "mini memory · 발굴 04-02 · Val 04-03 · Final 04-22~23", "excluded": False},
]

LEDGER_COLUMNS = [
    "contract_id", "symbol", "date", "status",
    "entry_tick", "fill_tick", "exit_tick",
    "entry_price", "net_bps", "gross_bps", "exit_reason", "holding_seconds",
]



TIME_BASIS = {"tick": "틱", "clock": "초"}
COMPARATOR = {">": "보다 크다", ">=": "이상이다", "<": "보다 작다", "<=": "이하다"}


def describe_node(node, params: dict) -> str:
    """진입식 트리를 한 줄 문장으로 편다. 미해소 값은 동결된 파라미터로 채운다."""
    if not isinstance(node, dict):
        if isinstance(node, str) and node.startswith("UNRESOLVED:"):
            name = node.split(":", 1)[1]
            value = params.get(name)
            return f"{name}={value:g}" if isinstance(value, (int, float)) else name
        return f"{node:g}" if isinstance(node, float) else str(node)
    op = node.get("op")
    unit = TIME_BASIS.get(node.get("time_basis"), node.get("time_basis") or "")
    if op == "primitive":
        return str(node["primitive_id"])
    if op in ("all", "any"):
        joiner = " 그리고 " if op == "all" else " 또는 "
        return "(" + joiner.join(describe_node(a, params) for a in node["args"]) + ")"
    if op == "compare":
        return f"{describe_node(node['input'], params)} 이(가) {describe_node(node['value'], params)} {COMPARATOR.get(node['comparator'], node['comparator'])}"
    if op == "compare_values":
        return f"{describe_node(node['left'], params)} 이(가) {describe_node(node['right'], params)} {COMPARATOR.get(node['comparator'], node['comparator'])}"
    if op == "difference":
        return f"{describe_node(node['input'], params)} 의 {node['lag']}{unit} 전 대비 변화"
    if op == "rolling_mean":
        return f"{describe_node(node['input'], params)} 의 최근 {node['window']}{unit} 평균"
    if op == "rolling_zscore":
        return f"{describe_node(node['input'], params)} 의 최근 {node['window']}{unit} 표준화값"
    if op == "persistence":
        return f"[{describe_node(node['condition'], params)}] 이 최근 {node['window']}{unit} 중 {node['min_true']}번 이상 성립"
    if op in ("sequence", "sequence_once"):
        once = " (한 번만)" if op == "sequence_once" else ""
        return (f"[{describe_node(node['setup'], params)}] 뒤 {node['min_lag']}~{node['max_lag']}{unit} 안에 "
                f"[{describe_node(node['trigger'], params)}]{once}")
    if op == "ratio":
        return f"({describe_node(node['numerator'], params)}) / ({describe_node(node['denominator'], params)})"
    if op == "subtract":
        return f"({describe_node(node['left'], params)} - {describe_node(node['right'], params)})"
    if op == "add":
        return f"({describe_node(node['left'], params)} + {describe_node(node['right'], params)})"
    if op == "negate":
        return f"-({describe_node(node['input'], params)})"
    if op == "absolute":
        return f"|{describe_node(node['input'], params)}|"
    if op == "log1p":
        return f"log1p({describe_node(node['input'], params)})"
    return op or "?"


def hypothesis_of(unit: dict) -> str:
    strategy = unit.get("strategy") or {}
    prediction = strategy.get("path_prediction") or {}
    parts = [strategy.get("title", ""), strategy.get("rationale", "")]
    if prediction:
        parts.append("예상 경로 — " + " · ".join(f"{k}: {v}" for k, v in prediction.items()))
    return " ".join(x for x in parts if x)


def entry_labels(unit: dict, base: dict | None = None) -> list[str]:
    strategy = unit.get("strategy") or {}
    params = unit.get("parameters") or {}
    # 정제 후보는 claims 를 따로 쓰지 않는다. 같은 run 의 기저 unit 것을 물려받는다.
    claims = strategy.get("claims") or ((base or {}).get("strategy") or {}).get("claims") or []
    inherited = " (기저 가설에서)" if not strategy.get("claims") and claims else ""
    labels = [
        f"진입 · {c['claim_id']} {c['text']}" + (f" ({c['feature']})" if c.get("feature") else "") + inherited
        for c in claims
    ]
    expression = strategy.get("entry_expression")
    if expression:
        labels.append(f"진입식 · {describe_node(expression, params)}")
    if params:
        labels.append("동결 문턱 · " + " · ".join(f"{k}={v:g}" if isinstance(v, (int, float)) else f"{k}={v}"
                                                 for k, v in params.items()))
    return labels


def exit_labels(unit: dict) -> list[str]:
    exit_rule = (unit.get("execution_profile") or {}).get("exit") or {}
    entry_rule = (unit.get("execution_profile") or {}).get("entry") or {}
    cost = (unit.get("execution_profile") or {}).get("cost") or {}
    labels = []
    if entry_rule:
        labels.append(f"주문 · {entry_rule.get('post_price')} 지정가 · 최대 대기 {entry_rule.get('max_rest_seconds')}초")
    if exit_rule:
        labels.append(f"청산 · {exit_rule.get('post_price')} 지정가 · 손절 {exit_rule.get('stop_gross_bps')}bp(gross)"
                      f" · 추적 {exit_rule.get('trailing_drawdown_gross_bps')}bp · 지정가 대기 {exit_rule.get('limit_rest_seconds')}초")
    if cost:
        labels.append(f"비용 · 왕복 {cost.get('explicit_cost_bps')}bp (스프레드는 체결가에 포함)")
    return labels


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def payload_of(artifact: dict) -> dict:
    return artifact.get("payload") or artifact


def stage_block(summary: dict | None) -> dict | None:
    if not summary:
        return None
    metrics = summary.get("metrics") or {}
    if metrics.get("net_bps_total") is None:
        return None
    return {
        "dates": summary.get("dates") or [],
        "net_bps": float(metrics["net_bps_total"]),
        "attempts": metrics.get("scorable"),
        "fills": metrics.get("fills"),
    }


class LedgerCache:
    """같은 batch ledger 를 여러 unit 이 공유하므로 한 번만 읽는다."""

    def __init__(self) -> None:
        self._frames: dict[str, pd.DataFrame] = {}

    def filled(self, path: str, contract_id: str) -> pd.DataFrame:
        frame = self._frames.get(path)
        if frame is None:
            frame = pd.read_parquet(path, columns=LEDGER_COLUMNS)
            frame = frame[frame["status"] == "FILLED"]
            self._frames[path] = frame
        return frame[frame["contract_id"] == contract_id]


SANDBOX_ROOT = EXPERIMENTS.parents[1]


def ledger_path(value: str) -> str:
    """장부 경로가 run 마다 절대·상대로 갈린다. 상대면 Sandbox_12 기준으로 푼다."""
    path = Path(value)
    return str(path if path.is_absolute() else SANDBOX_ROOT / path)


def trades_of(cache: LedgerCache, summary: dict | None, stage: str, algorithm_id: str) -> list[dict]:
    if not summary or not summary.get("ledger"):
        return []
    rows = cache.filled(ledger_path(summary["ledger"]), summary["ledger_contract_id"])
    trades = []
    for _index, row in rows.iterrows():
        entry_price = float(row["entry_price"])
        gross = float(row["gross_bps"])
        signal_i, fill_i, exit_i = int(row["entry_tick"]), int(row["fill_tick"]), int(row["exit_tick"])
        trades.append({
            "trade_id": f"{algorithm_id}:{stage}:{row['symbol']}:{row['date']}:{signal_i}",
            "symbol": str(row["symbol"]),
            "date": str(row["date"]),
            "stage": stage,
            "signal_i": signal_i,
            "fill_i": fill_i,
            "exit_i": exit_i,
            "entry_price": entry_price,
            "exit_price": round(entry_price * (1.0 + gross / 1e4), 4),
            "stored_net_bps": float(row["net_bps"]),
            "gross_bps": gross,
            "explicit_cost_bps": COST_BPS,
            "exit_reason": row["exit_reason"],
            "hold_seconds": float(row["holding_seconds"]),
            "signal_time": f"tick {signal_i}",
            "fill_time": f"tick {fill_i}",
            "exit_time": f"tick {exit_i}",
        })
    return trades


def status_label(run: dict, final: dict | None) -> str:
    if run["excluded"]:
        return "확증 표본 제외 · 04-24 탐색"
    if final is None:
        return "Final 결과 없음"
    return "Final 양수 · 확증 판정 전" if final["net_bps"] > 0 else "Final 음수 · 확증 판정 전"


def build_run(run: dict, cache: LedgerCache) -> tuple[dict, list[tuple[str, dict]]]:
    root = EXPERIMENTS / run["dir"]
    frozen = payload_of(read_json(root / "04_frozen_strategies.json"))["units"]
    validation = payload_of(read_json(root / "05_validation/validation_artifact.json"))["units"]
    final = payload_of(read_json(root / "06_final/final_artifact.json"))["units"]
    created_at = read_json(root / "research_run.json")["created_at"]

    algorithms = []
    catalogs = []
    for unit in sorted(frozen):
        variant_id = frozen[unit]["variant_id"]
        matches = glob.glob(str(root / "**" / "variants" / variant_id / "summary.json"), recursive=True)
        discovery_summary = read_json(Path(matches[0])) if matches else None
        validation_summary = validation.get(unit)
        final_summary = final.get(unit)

        prefix = "MINI" if run["group"] is MINI_GROUP else "PREREG2"
        algorithm_id = f"{prefix}_{run['tag']}__{unit}"
        stages = {
            "discovery": stage_block(discovery_summary),
            "validation": stage_block(validation_summary),
            "oos": stage_block(final_summary),
        }
        # 확증 표본에서 뺀 창은 마지막 구간을 OOS 로 표시하지 않는다. 04-24 하루짜리 탐색이다.
        final_stage = "exploration" if run["excluded"] else "oos"
        trades = (
            trades_of(cache, discovery_summary, "discovery", algorithm_id)
            + trades_of(cache, validation_summary, "validation", algorithm_id)
            + trades_of(cache, final_summary, final_stage, algorithm_id)
        )
        symbols = sorted({t["symbol"] for t in trades})
        catalog = {
            "schema": "evaluation_trade_catalog.v1",
            "algorithm_id": algorithm_id,
            "trade_count": len(trades),
            "symbols": [
                {"id": symbol, "label": symbol, "trade_count": sum(t["symbol"] == symbol for t in trades),
                 "trades": [t for t in trades if t["symbol"] == symbol]}
                for symbol in symbols
            ],
        }
        catalogs.append((algorithm_id, catalog))

        algorithms.append({
            "algorithm_id": algorithm_id,
            "algorithm_label": f"{run['tag']} · {unit}",
            "family_id": run["group"][1],
            "group_id": run["group"][0],
            "window_id": run["window_id"],
            "experiment_date": created_at[:10],
            "evaluation_completed_at": created_at,
            "evaluation_state": (final_summary or {}).get("state") or "NO_FINAL",
            "performance_status_label": status_label(run, stages["oos"]),
            "trade_count": len(trades),
            "symbol_count": len(symbols),
            "symbol_scope_label": f"{run['group'][1]} · 체결 {len(symbols)}종목",
            "stage_metrics": {k: v for k, v in stages.items() if v},
            "discovery_dates": (stages["discovery"] or {}).get("dates", []),
            "validation_dates": (stages["validation"] or {}).get("dates", []),
            "oos_dates": (stages["oos"] or {}).get("dates", []),
            "display_dates_label": run["window_label"],
            "trade_catalog_url": f"evaluation-trade-replay-catalogs/{algorithm_id}.json",
            "trade_catalog_scope": {"rows": len(trades), "total_rows": len(trades), "is_preview": False},
            "path": str((EXPERIMENTS / run["dir"]).relative_to(PROJECT_ROOT)),
            "unit_id": unit,
            "variant_id": variant_id,
            "contract_sha256": ((frozen[unit].get("contract") or {}).get("contract_sha256") or "")[:16],
            "strategy_sha256": ((frozen[unit].get("strategy") or {}).get("strategy_sha256")
                                or (((frozen[unit].get("contract") or {}).get("provenance") or {}).get("strategy_sha256")) or "")[:16],
            "execution_model": (frozen[unit].get("execution_profile") or {}).get("profile_id"),
            "frozen_parameters": frozen[unit].get("parameters") or {},
            "hypothesis_summary": hypothesis_of(frozen[unit]),
            "entry_rule_labels": entry_labels(frozen[unit], frozen.get(unit.split("__R01__")[0])),
            "exit_rule_labels": exit_labels(frozen[unit]),
        })

    window = {
        "id": run["window_id"],
        "label": run["window_label"],
        "trade_count": sum(a["trade_count"] for a in algorithms),
        "profitable_algorithm_count": sum(
            1 for a in algorithms if (a["stage_metrics"].get("oos") or {}).get("net_bps", 0) > 0
        ),
        "algorithms": algorithms,
    }
    return window, catalogs


def main() -> None:
    cache = LedgerCache()
    windows_by_group: dict[tuple[str, str], list[dict]] = {}
    all_catalogs = []
    for run in RUNS:
        window, catalogs = build_run(run, cache)
        windows_by_group.setdefault(run["group"], []).append(window)
        all_catalogs.extend(catalogs)
        print(f"  {run['tag']}: unit {len(window['algorithms'])}개 · 거래 {window['trade_count']:,}건")

    CATALOG_DIR.mkdir(parents=True, exist_ok=True)
    for algorithm_id, catalog in all_catalogs:
        (CATALOG_DIR / f"{algorithm_id}.json").write_text(
            json.dumps(catalog, ensure_ascii=False), encoding="utf-8"
        )

    payload = read_json(PAYLOAD_PATH)
    ids = {group_id for group_id, _label in windows_by_group}
    payload["hierarchy"] = [g for g in payload["hierarchy"] if g.get("id") not in ids]
    for (group_id, group_label), windows in windows_by_group.items():
        payload["hierarchy"].append({
            "id": group_id,
            "label": group_label,
            "evaluation_window_count": len(windows),
            "profitable_algorithm_count": sum(w["profitable_algorithm_count"] for w in windows),
            "trade_count": sum(w["trade_count"] for w in windows),
            "windows": windows,
        })
    PAYLOAD_PATH.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    total = sum(w["trade_count"] for ws in windows_by_group.values() for w in ws)
    print(f"카탈로그 {len(all_catalogs)}개 · 거래 {total:,}건 · 그룹 {len(windows_by_group)}개 반영")


if __name__ == "__main__":
    main()
