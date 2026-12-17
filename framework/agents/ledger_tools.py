"""정제 중인 전략의 발굴 장부만 읽는 도구. 장부는 호출별로 처음 조회할 때 한 번 연다."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from framework.config import sha256_file, sha256_json
from framework.evaluation.diagnose import _decision_summary
from framework.agents.runtime import assert_no_test_artifact

KEY = ["symbol", "date", "entry_tick"]
FEATURES = ["spread_ticks", "book_imbalance", "mid_return_20t_bps"]
GROUPS = ["symbol", "date", "status", "entry_order_terminal_status", "exit_reason", "wait_bucket", "pattern_match"]
COLUMNS = KEY + FEATURES + ["queue_imbalance_best", "contract_id", "status", "entry_order_terminal_status", "exit_reason",
    "entry_time", "fill_time", "executed_quantity", "order_qty", "net_pnl_krw", "net_bps", "pattern_match"]
LIMIT = {"type": "integer", "minimum": 1, "maximum": 20}
SCOPE = {"symbol": {"type": "string"}, "date": {"type": "string"}}
PAGE = {"limit": LIMIT, "offset": {"type": "integer", "minimum": 0}}
OUTCOMES = ["profit", "loss", "flat", "filled", "unfilled", "censored"]
FILTERS = {**SCOPE, "outcome": {"type": "string", "enum": OUTCOMES}}


def _tool(name, description, properties, required=()):
    return {"name": name, "description": description,
            "inputSchema": {"type": "object", "properties": properties,
                            "required": list(required), "additionalProperties": False}}


TOOLS = [
    _tool("list_ledger_rows", "Page through this strategy's Discovery decisions. Profit/loss/flat use "
          "closed FILLED monetary PnL. Use episode_id with get_book_episode when present.", {**FILTERS, **PAGE}),
    _tool("group_ledger_rows", "Group all matching decisions before paging. Wait is signal-to-fill seconds "
          "for FILLED rows. Unknown amounts are excluded from totals.", {**FILTERS, **PAGE,
          "group_by": {"type": "string", "enum": GROUPS}}, ["group_by"]),
    _tool("find_similar_decisions", "Find nearest other decisions by mean absolute percentile difference "
          "in available entry features only. Optionally filter by outcome, symbol or date.", {**FILTERS,
          "reference_id": {"type": "string"}, "limit": LIMIT}, ["reference_id"]),
    _tool("compare_strategy_fills", "Compare current and previous Discovery fills by symbol, date and "
          "entry tick. Delta is current minus previous on shared keys. Quantity and execution may differ.",
          {**SCOPE, **PAGE, "change": {"type": "string", "enum": ["kept", "dropped", "new"]}}),
]
NAMES = {tool["name"] for tool in TOOLS}


def _read(source, access, *, previous=False):
    path = Path(source["ledger"]).resolve()
    assert_no_test_artifact(str(path), where="Discovery ledger")
    if not path.is_file() or sha256_file(path) != source["ledger_sha256"]:
        raise ValueError("Discovery 장부가 없거나 호출 시점과 다르다")
    columns = KEY + ["contract_id", "status", "net_pnl_krw"] if previous else COLUMNS
    with pq.ParquetFile(path) as parquet:
        names = set(parquet.schema_arrow.names)
        frame = parquet.read(columns=[c for c in columns if c in names]).to_pandas()
    if source.get("ledger_contract_id") is not None:
        frame = frame.loc[frame["contract_id"].eq(str(source["ledger_contract_id"]))]
    elif "contract_id" in frame and frame["contract_id"].nunique(dropna=False) > 1:
        raise ValueError("공유 장부의 계약 ID가 없다")
    frame = frame.loc[frame["date"].astype(str).isin(access["dates"])].copy()
    if access["population"] == "FILLED_ONLY":
        frame = frame.loc[frame["status"].eq("FILLED")].copy()
    elif access["population"] != "ALL_DECISIONS":
        raise ValueError("허용되지 않은 장부 범위")
    frame["symbol"] = frame["symbol"].astype(str)
    frame["date"] = frame["date"].astype(str)
    frame["net_pnl_krw"] = pd.to_numeric(frame.get("net_pnl_krw", np.nan), errors="coerce")
    frame["net_pnl_krw"] = frame["net_pnl_krw"].where(
        frame["status"].eq("FILLED") & np.isfinite(frame["net_pnl_krw"]))
    return frame.reset_index(drop=True)


def fills_by_key(frame):
    filled = frame.loc[frame["status"].eq("FILLED")]
    amounts = pd.to_numeric(filled["net_pnl_krw"], errors="coerce")
    groups = amounts.where(np.isfinite(amounts)).groupby([filled[key] for key in KEY])
    return groups.sum().where(groups.count().eq(groups.size()))


def _select(frame, *, symbol=None, date=None, outcome=None):
    if symbol is not None:
        frame = frame.loc[frame["symbol"].eq(symbol)]
    if date is not None:
        frame = frame.loc[frame["date"].eq(date)]
    if outcome is None:
        return frame
    if outcome not in OUTCOMES:
        raise ValueError("지원하지 않는 outcome")
    net = frame["net_pnl_krw"]
    mask = {"profit": net.gt(0), "loss": net.lt(0), "flat": net.eq(0)}.get(outcome)
    return frame.loc[mask if mask is not None else frame["status"].eq(outcome.upper())]


class Ledger:
    def __init__(self, access, episodes):
        self.access = access
        self.previous = None
        self.frame = _read(access["current"], access)
        self.ranks = None
        frame = self.frame
        self.prefix = "decision:" + sha256_json(access)[:16] + ":"
        self.episodes = {(e["symbol"], e["date"], e["anchor_tick"]): e["episode_id"] for e in episodes}
        if {"fill_time", "entry_time"} <= set(frame):
            wait = (pd.to_numeric(frame["fill_time"], errors="coerce")
                    - pd.to_numeric(frame["entry_time"], errors="coerce")).where(frame["status"].eq("FILLED"))
            frame["wait_seconds"] = wait.where(wait.ge(0))
            frame["wait_bucket"] = pd.cut(frame["wait_seconds"], [0, 1, 5, np.inf],
                                           labels=["<1s", "1-5s", ">=5s"], right=False).astype(object)

    def _rows(self, frame):
        rows = json.loads(frame.drop(columns=["contract_id", "entry_time", "fill_time"],
                                     errors="ignore").to_json(orient="records"))
        for index, row in zip(frame.index, rows):
            row["id"] = self.prefix + str(index)
            key = tuple(row[k] for k in KEY)
            if key in self.episodes:
                row["episode_id"] = self.episodes[key]
        return rows

    def list_ledger_rows(self, offset=0, limit=8, **filters):
        frame = _select(self.frame, **filters)
        return {"total": len(frame), "results": self._rows(frame.iloc[offset:offset + limit])}

    def group_ledger_rows(self, group_by, offset=0, limit=8, **filters):
        if group_by not in GROUPS or group_by not in self.frame:
            raise ValueError("해당 그룹 열을 사용할 수 없다")
        frame = _select(self.frame, **filters)
        groups = frame.groupby(group_by, dropna=False, observed=True, sort=True)
        rows = []
        for i, (key, group) in enumerate(groups):
            if i >= offset + limit:
                break
            if i < offset:
                continue
            summary = _decision_summary(group)
            pnl = summary["pnl"]
            rows.append({"id": f"group:{sha256_json([self.prefix, filters, group_by, i])[:16]}",
                         "key": None if pd.isna(key) else str(key),
                         "rows": len(group), "filled": summary["filled"], "unfilled": summary["unfilled"],
                         "censored": summary["censored"], "known_fills": pnl["filled_rows"],
                         "filled_net": pnl["total"], "mean_per_known_fill": pnl["mean_per_filled_row"]})
        return {"total": groups.ngroups, "matched_rows": len(frame), "group_by": group_by, "results": rows}

    def find_similar_decisions(self, reference_id, limit=5, **filters):
        if not isinstance(reference_id, str) or not reference_id.startswith(self.prefix):
            raise ValueError("list_ledger_rows에서 받은 현재 장부의 id가 필요하다")
        index = reference_id.removeprefix(self.prefix)
        if not index.isdecimal() or int(index) not in self.frame.index:
            raise ValueError("list_ledger_rows에서 받은 현재 장부의 id가 필요하다")
        reference = self.frame.loc[[int(index)]]
        if self.ranks is None:
            # 두 잔량 지표는 같은 순위다. 과거 장부의 빈 값만 비율에서 복원한다.
            inputs = self.frame[[c for c in FEATURES if c in self.frame]].copy()
            if "queue_imbalance_best" in self.frame:
                fallback = 2 * self.frame["queue_imbalance_best"] - 1
                if "book_imbalance" in inputs:
                    fallback = inputs["book_imbalance"].fillna(fallback)
                inputs["book_imbalance"] = fallback
            self.ranks = inputs.rank(pct=True)
        features = self.ranks.loc[reference.index[0]].dropna().index.tolist()
        if not features:
            raise ValueError("비교할 진입 시점 지표가 없다")
        ranks = self.ranks[features]
        distance = ranks.sub(ranks.loc[reference.index[0]]).abs().mean(axis=1, skipna=False)
        candidates = _select(self.frame, **filters).drop(index=reference.index, errors="ignore")
        nearest = distance.loc[candidates.index].dropna().nsmallest(limit)
        return {"features": features, "reference": self._rows(reference)[0],
                "results": self._rows(candidates.loc[nearest.index].assign(distance=nearest))}

    def compare_strategy_fills(self, symbol=None, date=None, change=None, offset=0, limit=8):
        if not self.access.get("previous"):
            raise ValueError("첫 라운드에는 비교할 이전 전략이 없다")
        if self.previous is None:
            self.previous = _read(self.access["previous"], self.access, previous=True)
        old = fills_by_key(_select(self.previous, symbol=symbol, date=date))
        new = fills_by_key(_select(self.frame, symbol=symbol, date=date))
        pairs = pd.concat([old.rename("previous_net"), new.rename("current_net")], axis=1)
        pairs["change"] = np.select([~pairs.index.isin(old.index), ~pairs.index.isin(new.index)],
                                    ["new", "dropped"], default="kept")
        pairs["delta"] = pairs.current_net - pairs.previous_net
        if change is not None:
            if change not in ("kept", "dropped", "new"):
                raise ValueError("지원하지 않는 change")
            pairs = pairs.loc[pairs.change.eq(change)]
        page = pairs.iloc[offset:offset + limit].reset_index()
        rows = json.loads(page.to_json(orient="records"))
        for row in rows:
            row["id"] = "fill:" + sha256_json([self.prefix, *[row[k] for k in KEY]])[:16]
        return {"previous_strategy_id": self.access["previous"]["strategy_id"],
                "total": len(pairs), "results": rows}

    def query(self, name, arguments):
        for key, minimum in (("limit", 1), ("offset", 0)):
            value = arguments.get(key, minimum)
            if type(value) is not int or value < minimum or (key == "limit" and value > 20):
                raise ValueError("limit은 1~20 정수, offset은 0 이상 정수여야 한다")
        if name not in NAMES:
            raise ValueError("지원하지 않는 장부 도구")
        result = getattr(self, name)(**arguments)
        return {"stage": "Discovery", "population": self.access["population"],
                "currency": self.access["currency"], "strategy_id": self.access["current"]["strategy_id"],
                **result}
