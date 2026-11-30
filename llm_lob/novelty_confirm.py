"""열한 번째 등록 이탈 분석 (deviation_column_name.md): novelty.confirm 과 같은 계산, 작성자 열 이름만 author 로.

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.novelty_confirm
"""
import numpy as np
import pandas as pd

from . import control as K
from .novelty import OUT

cell = pd.read_csv(OUT / "novelty_cells.csv").rename(columns={"writer": "author"})
d = pd.read_csv(OUT / "novelty_runs.csv")
ab = cell[cell["absent"]]
w = ab.pivot_table(index=["request", "symbol", "author"], columns="kind", values="full").reset_index()
rows = []
est, lo, hi = K.boot(w["writer"], w["request"])
rows.append({"test": "N1", "est": est, "lo": lo, "hi": hi, "p": np.nan, "verdict": "지지" if lo > 0 else "지지 못 함"})
tt = []
for name, a in (("N2", "writer"), ("N3", "texture")):
    diff = w[a] - w["steer"]
    est, lo, hi = K.boot(diff, w["request"])
    tt.append({"test": name, "est": est, "lo": lo, "hi": hi, "p": K.signflip(diff.groupby(w["request"]).mean())})
tt = pd.DataFrame(tt)
tt["p_holm"] = K.holm(tt["p"].to_numpy())
tt["verdict"] = np.where(tt["p_holm"] < 0.05, np.where(tt["est"] > 0, "검출 (+)", "검출 (-)"), "검출 못 함")
for kind in ("writer", "texture", "steer"):
    g = d[d["kind"] == kind]
    rows.append({"test": f"N4_{kind}", "est": float(np.median(g["nn_dist"]) / np.median(g["nn_base_median"])),
                 "lo": np.nan, "hi": np.nan, "p": np.nan, "verdict": "보고만"})
t = pd.concat([pd.DataFrame(rows[:1]), tt, pd.DataFrame(rows[1:])], ignore_index=True)
t.to_csv(OUT / "novelty_confirm.csv", index=False)
print(t.round(4).to_string())
