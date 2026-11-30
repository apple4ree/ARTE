"""아홉 번째 등록 이탈 분석 (deviation_cv_shuffle.md): 섞은 5겹으로 W3 다시. writer_test 는 동결이라 함수만 바꿔 끼운다.

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.writer_test_shuffled
"""
import numpy as np, pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import cross_val_predict, StratifiedKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from llm_lob import writer_test as T, writer_eval as E, heldout as H, config as C
d = pd.read_csv(T.OUT / "writer_test_runs.csv")
real = pd.DataFrame([{"kind": "real", "symbol": sym, **E.facts(p, H.ref(sym))} for sym in C.SYMBOLS for _, p in E.real_minutes(sym)])
oof = {}
for kind, g in d.groupby("kind"):
    x = pd.concat([real.assign(y=0), g.assign(y=1)], ignore_index=True)
    Xf = np.column_stack([x[list(E.FEATS)].fillna(0).to_numpy()] + [(x["symbol"] == s).to_numpy(float) for s in C.SYMBOLS])
    clf = make_pipeline(StandardScaler(), LogisticRegression(max_iter=3000, class_weight="balanced"))
    pr = cross_val_predict(clf, Xf, x["y"].to_numpy(), cv=StratifiedKFold(5, shuffle=True, random_state=0), method="predict_proba")[:, 1]
    oof[kind] = (pr[len(real):], pr[:len(real)])
from sklearn.metrics import roc_auc_score
print({k: round(roc_auc_score(np.r_[np.zeros(len(r)), np.ones(len(g))], np.r_[r, g]), 3) for k, (g, r) in oof.items()})
t = T.confirm(d, real, oof)
t.to_csv(T.OUT / "writer_test_confirm_shuffled.csv", index=False)
print(t.round(4).to_string())
