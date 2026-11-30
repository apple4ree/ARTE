"""Descriptive sensitivity of cached constraint-writer outcomes; no new inference.

Run: python framework/analysis_templates/llm_lob_sensitivity.py
"""
from pathlib import Path
import hashlib
import json

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "ChatReport/15_llm_lob/constraint_test"
EVALUATORS = ("gemma", "qwen", "claude")
WRITERS = ("rule", "small", "gpt", "claude")
SUBSETS = {"all": EVALUATORS}
SUBSETS.update({f"without_{w}": tuple(x for x in EVALUATORS if x != w) for w in EVALUATORS})
SUBSETS.update({f"only_{w}": (w,) for w in EVALUATORS})


def measure(g, evaluators):
    rates = [g.loc[g[f"absent_{w}"].eq(1), f"full_{w}"].mean() for w in evaluators]
    valid = [r for r in rates if pd.notna(r)]
    return {
        "novel_one": float(np.mean(valid)) if valid else np.nan,
        "evaluators_with_absent": len(valid),
        "absent_checklist_paths": int(sum(g[f"absent_{w}"].sum() for w in evaluators)),
        "solved_checklist_paths": int(sum((g[f"absent_{w}"] * g[f"full_{w}"]).sum() for w in evaluators)),
    }


def main():
    runs, history = OUT / "constraint_runs.csv", OUT / "history_counts.csv"
    final_runs = ROOT / "ChatReport/15_llm_lob/final_checks/final_checks_runs.csv"
    d, h = pd.read_csv(runs), pd.read_csv(history)
    keys = ["request", "symbol", "start"]
    assert set(d.kind) == set(WRITERS) and len(d) == 2304
    assert d.request.nunique() == 24 and d.symbol.nunique() == 6 and d.start.nunique() == 24
    assert not d.duplicated(["kind"] + keys).any()
    assert d.groupby(keys).kind.nunique().eq(4).all()
    assert d.groupby(["kind", "request"]).size().eq(24).all()
    assert d.groupby(["kind", "request", "symbol"]).size().eq(4).all()
    assert not h.duplicated(["request", "symbol", "writer"]).any()
    assert len(h) == 24 * 6 * 3 and set(h.writer) == set(EVALUATORS)
    for w in EVALUATORS:
        for prefix in ("absent", "full"):
            assert d[f"{prefix}_{w}"].isin([0, 1]).all()
        expected = h[h.writer.eq(w)].set_index(["request", "symbol"]).real_full.eq(0)
        observed = expected.reindex(pd.MultiIndex.from_frame(d[["request", "symbol"]]))
        assert observed.notna().all()
        assert np.array_equal(observed.to_numpy(), d[f"absent_{w}"].to_numpy())
    assert np.array_equal(d.n_absent.to_numpy(), d[[f"absent_{w}" for w in EVALUATORS]].sum(axis=1).to_numpy())
    assert np.array_equal(d.met_absent.to_numpy(), sum(d[f"absent_{w}"] * d[f"full_{w}"] for w in EVALUATORS).to_numpy())

    panel, per_request, leave_one = [], [], []
    for writer in WRITERS:
        g = d[d.kind.eq(writer)]
        for subset, evaluators in SUBSETS.items():
            base = {"kind": writer, "subset": subset, "evaluators": "+".join(evaluators)}
            panel.append({**base, **measure(g, evaluators)})
            for request in sorted(g.request.unique()):
                per_request.append({**base, "request": request, **measure(g[g.request.eq(request)], evaluators)})
                leave_one.append({**base, "excluded_request": request, **measure(g[g.request.ne(request)], evaluators)})
    panel, per_request, leave_one = map(pd.DataFrame, (panel, per_request, leave_one))
    assert len(panel) == 28 and len(per_request) == len(leave_one) == 672
    for name, frame in (("panel", panel), ("by_request", per_request), ("leave_one_request", leave_one)):
        frame.to_csv(OUT / f"sensitivity_{name}.csv", index=False, float_format="%.12g")
    final = pd.read_csv(final_runs)
    assert len(final) == 2880 and not final.duplicated(["kind"] + keys).any()
    assert final.groupby(["kind", "request", "symbol"]).size().eq(4).all()
    coverage = []
    for study, frame in ((15, final), (17, d)):
        for writer, g in frame.groupby("kind"):
            cells = pd.concat([
                g[g[f"absent_{w}"].eq(1)].groupby(["request", "symbol"])[f"full_{w}"].agg(["sum", "size"])
                .reset_index().assign(evaluator=w) for w in EVALUATORS
            ], ignore_index=True)
            assert cells["size"].eq(4).all()
            cells["covered"] = cells["sum"].gt(0)
            coverage.append({
                "registration": study, "kind": writer,
                "n_absent_cells": len(cells), "n_covered_cells": int(cells.covered.sum()),
                "pooled_cell_coverage": cells.covered.mean(),
                "macro_cell_coverage": cells.groupby("evaluator").covered.mean().mean(),
                "macro_path_success": measure(g, EVALUATORS)["novel_one"],
                "pooled_path_success": cells["sum"].sum() / cells["size"].sum(),
                "requests_with_any_solution": cells.loc[cells.covered, "request"].nunique(),
                "requests_with_absent_cells": cells.request.nunique(),
                "n_requests": g.request.nunique(),
            })
    pd.DataFrame(coverage).to_csv(OUT / "sensitivity_coverage.csv", index=False, float_format="%.12g")
    usecase = []
    for (writer, request), g in final.groupby(["kind", "request"]):
        usecase.append({"kind": writer, "request": request, "n_paths": len(g),
                        "unfilled_count": int(g.unfilled.sum()), "unfilled_share": g.unfilled.mean(),
                        "twap_q95": g.twap.quantile(.95), "twap_median": g.twap.median()})
    pd.DataFrame(usecase).to_csv(OUT / "sensitivity_usecase_by_request.csv", index=False, float_format="%.12g")
    rule = d[d.kind.eq("rule")].groupby("request").n_constraints.agg(["size", "min", "mean", "max"])
    rule["zero_constraint_paths"] = d[d.kind.eq("rule")].groupby("request").n_constraints.apply(lambda x: x.eq(0).sum())
    rule.reset_index().rename(columns={"size": "n_paths", "min": "min_constraints", "mean": "mean_constraints", "max": "max_constraints"}).to_csv(
        OUT / "sensitivity_rule_coverage.csv", index=False, float_format="%.12g")
    ranges = leave_one.groupby(["kind", "subset"]).novel_one.agg(["min", "max"]).reset_index()
    summary = {
        "analysis": "descriptive sensitivity of cached outcomes, not a new confirmatory test",
        "seed": None,
        "randomness": "none; deterministic aggregation",
        "inputs_sha256": {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in (runs, history, final_runs, Path(__file__))},
        "rows": len(d),
        "metric": "mean of per-evaluator full-success rates among that evaluator's absent checklist-paths; evaluators without absent cells omitted",
        "common_subsets": "each evaluator subset is identical for all four writers",
        "by_request_note": "requests with no absent cells for a subset have an empty novel_one; no absent cells counted as failures",
        "leave_one_request_ranges": ranges.to_dict(orient="records"),
        "coverage_note": "coverage counts each absent request-stock-evaluator cell once if any of its four starts succeeds; path success counts successful starts within cells",
        "coverage": coverage,
        "usecase_note": "per-request execution diagnostics are descriptive; requested dormancy can itself increase passive nonfills",
    }
    (OUT / "sensitivity_summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
    print(panel[["kind", "subset", "novel_one"]].to_string(index=False))
    print(ranges[ranges.subset.eq("all")].to_string(index=False))


if __name__ == "__main__":
    main()
