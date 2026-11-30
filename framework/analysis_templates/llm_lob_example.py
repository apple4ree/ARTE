"""Regenerate the first stored constraint request as an illustration, not a test.

Run from the repository root: .venv/bin/python framework/analysis_templates/llm_lob_example.py
Uses existing market grids and renderer weights; makes no LLM calls.
"""
from pathlib import Path
import hashlib
import json
import sys

import numpy as np
import pandas as pd
import torch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from llm_lob import constraint as K, constraint_test as CT, heldout as H
from llm_lob import renderer as R, renderer2 as R2, windows as W


def main():
    torch.set_num_threads(8)
    source = ROOT / "ChatReport/15_llm_lob/constraint_test/constraints_gpt.jsonl"
    entry = json.loads(source.read_text().splitlines()[0])
    request = next(q for q in json.loads(CT.REQUESTS.read_text()) if q["id"] == entry["request"])
    start = W.Start(entry["symbol"], entry["date"], 0, entry["t0"])
    R2.GUIDE = 2.0
    path = R2.render_many([(start,) + K.parse(entry["response"])], seed=0, n=64)[0]
    observed = R.frame_at(R.arrays(start.symbol, start.date), start.t0)
    u = H.ref(start.symbol)
    scores = {w: float(H.satisfied(path, checks, u, False)) for w, checks in request["check"].items()}
    # The decoder constructs positive spreads/depth, nonnegative volume and bounded imbalance.
    valid = bool(np.all(path["spread"] > 0) and np.all(path["depth"] > 0)
                 and np.all(path["buy"] >= 0) and np.all(path["sell"] >= 0)
                 and np.all(np.abs(path["imb"]) <= 1)
                 and all(np.isfinite(v).all() for v in path.values()))
    assert valid
    rows = []
    for kind, p in (("generated", path), ("observed", observed)):
        for t in range(60):
            # The stored grid and renderer already express prices in ticks.
            rows.append({"kind": kind, "second": t + 1, "mid_ticks": p["mid"][t + 1] - p["mid"][0],
                         "buy": p["buy"][t], "sell": p["sell"][t], "spread": p["spread"][t], "depth": p["depth"][t]})
    out = source.parent
    pd.DataFrame(rows).to_csv(out / "example_path.csv", index=False)
    weights = R2.DIR / "model.pt"
    meta = {"selection": "first stored GPT constraint record, chosen before regeneration", "request": request,
            "symbol": start.symbol, "date": start.date, "t0": start.t0, "seed": 0, "candidates": 64,
            "guidance": 2.0, "batch_size": 1, "checklist_items_met": scores, "structural_checks_pass": valid,
            "note": "Illustrative regeneration; batching differs from the original study. Not an original scored path or new confirmatory evidence.",
            "inputs_sha256": {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                              for p in (source, CT.REQUESTS, weights, Path(__file__))}}
    (out / "example_metadata.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(json.dumps({k: meta[k] for k in ("symbol", "date", "t0", "checklist_items_met", "structural_checks_pass", "note")}), flush=True)


if __name__ == "__main__":
    main()
