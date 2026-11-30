"""채점 결과 csv → 논문 표 (tables.tex). 숫자를 손으로 옮기지 않기 위해 둔다.

    python paper/llm_lob/make_tables.py ChatReport/15_llm_lob/test_0c061d804279b58d
"""
import sys
from pathlib import Path

import pandas as pd

src = Path(sys.argv[1])
out = Path(__file__).with_name("tables.tex")
read = lambda name: pd.read_csv(src / f"{name}.csv") if (src / f"{name}.csv").exists() else pd.DataFrame()

scores, scale, valid, conf = read("a_scores"), read("a_scale"), read("a_validity"), read("a_confirm")
sel, cost, ext = read("a_select"), read("cost"), read("ext_confirm")
new = pd.concat([read("new_ratio"), read("new_confirm")], ignore_index=True)
MODELS = {"gpt": "GPT", "claude": "Claude"}
ROWS = [("persistence", "Persistence"), ("retrieval/A1", "Retrieval ($k$NN-5)"), ("uniform", "Uniform choice (10)")]
for m, name in MODELS.items():
    ROWS += [(f"{m}/A0", f"{name} write A0"), (f"{m}/A1", f"{name} write A1"), (f"{m}/A2", f"{name} write A2"),
             (f"{m}/A3", f"{name} write A3"), (f"{m}/select", f"{name} outcome choice"), (f"{m}/context", f"{name} context choice")]


def f(x, d=2):
    return "--" if pd.isna(x) else f"{x:.{d}f}"


def crps_of(method):
    """고르기·균등은 정확 CRPS(a_select), 쓰기는 fair, 검색은 정확 (a_scores 의 10초 중간가)."""
    if method == "uniform" and not sel.empty:          # 정확 CRPS: 같은 시작점 60개 위에서 (고르기 − 균등) 를 되돌린다
        r = sel[sel["compare"] == "− uniform"].iloc[0]
        return r["crps"] - r["mean_diff"], None, None
    if method.endswith(("/select", "/context")) and not sel.empty:
        r = sel[sel["method"] == method]
        if len(r):
            return r["crps"].iloc[0], None, None
    r = scores[(scores["method"] == method) & (scores["var"] == "mid") & (scores["h"] == 10)]
    return (r["mean"].iloc[0], r["lo"].iloc[0], r["hi"].iloc[0]) if len(r) else (None, None, None)


lines = [r"\begin{table}[t]", r"\centering\small", r"\resizebox{\columnwidth}{!}{%", r"\begin{tabular}{lcccc}", r"\toprule",
         r"Method & Valid & Move & Risk & CRPS$_{10\mathrm{s}}$ \\", r"\midrule"]
for method, name in ROWS:
    v = valid[valid["method"] == method]["ok"]
    s = scale[scale["method"] == method]
    c, lo, hi = crps_of(method)
    if c is None and s.empty:
        continue
    lines.append(" & ".join([name, f(v.iloc[0] * 100, 1) if len(v) else "--",
                             f(s["ratio"].iloc[0]) if len(s) else "--", f(s["q95_ratio"].iloc[0]) if len(s) else "--",
                             f(c) if c is not None else "--"]) + r" \\")
lines += [r"\bottomrule", r"\end{tabular}}",
          r"\caption{Test days. A0 to A3: the model writes the next ten seconds from the current book only (A0), with the real past thirty "
          r"seconds (A1), with the past of another moment (A2), or as A1 plus three retrieved real continuations as examples (A3). Outcome and "
          r"context choice: the model weights ten retrieved candidates. Valid: share of generated seconds that satisfy all book rules without repair (\%). "
          r"Move and Risk: mean and 95th-percentile absolute 10\,s mid-price change, generated over realized. "
          r"CRPS of the 10\,s mid-price change in ticks (lower is better).}",
          r"\label{tab:main}", r"\end{table}", ""]

if not conf.empty:
    lines += [r"\begin{table}[t]", r"\centering\small", r"\resizebox{\columnwidth}{!}{%", r"\begin{tabular}{llccc}", r"\toprule",
              r"Test & Model & Estimate [95\% CI] & $p_{\mathrm{Holm}}$ & Verdict \\", r"\midrule"]
    for _, r in conf.iterrows():
        test, model = r["id"].rsplit(" ", 1)
        lines.append(" & ".join([test.replace("_", r"\_"), MODELS.get(model, model),
                                 f"{f(r['est'])} [{f(r['lo'])}, {f(r['hi'])}]", f(r.get("p_holm"), 3),
                                 str(r["verdict"])]) + r" \\")
    # 두 번째 등록 (새 시작점 300개) · 세 번째 등록 (새 종목 4개). Holm 은 각 등록 안에서
    for block in (ext, new):
        if block.empty:
            continue
        lines.append(r"\midrule")
        for _, r in block.iterrows():
            test, model = r["id"].rsplit(" ", 1)
            lines.append(" & ".join([test, MODELS.get(model, model), f"{f(r['est'])} [{f(r['lo'])}, {f(r['hi'])}]",
                                     f(r["p_holm"], 3), str(r["verdict"]).replace("−", "$-$")]) + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}}",
              r"\caption{Pre-registered tests. F1: movement ratio of A1 writing (supported if the upper bound is below 0.5). "
              r"F2: history gains $G_{\mathrm{add}}=L_{A0}-L_{A1}$ and $G_{\mathrm{swap}}=L_{A2}-L_{A1}$. "
              r"F3: context choice minus A1 writing. F4: context choice minus uniform choice (60 starts). "
              r"Below the line, the second registration on 300 new starts: G1 and G2 repeat F3 and F4, "
              r"G3 is the gap of A1 writing over uniform choice in the more volatile half minus that in the calmer half. "
              r"Last block, the third registration on 240 starts of four new stocks: N1 repeats F1, "
              r"N2 is uniform choice minus A1 writing, N3 repeats G2, N4 is $k$NN-5 retrieval minus A1 writing, N5 repeats G3. "
              r"Holm correction within each registration. CRPS differences in ticks.}",
              r"\label{tab:prereg}", r"\end{table}", ""]

# 네 번째 등록 (제어기). 결과 폴더는 테스트 폴더 옆의 control_test
ctl = src.parent / "control_test"
if (ctl / "control_summary.csv").exists():
    summ = pd.read_csv(ctl / "control_summary.csv", index_col=0)
    cc = pd.read_csv(ctl / "control_confirm.csv")
    NAMES = [("fixed", "Zero knobs"), ("rule", "Keyword rule"), ("rule_time", "Time rule"),
             ("once_gpt", "GPT, one call"), ("feedback_gpt", "GPT, with feedback"),
             ("once_claude", "Claude, one call"), ("feedback_claude", "Claude, with feedback"),
             ("optimizer", "Checklist search")]
    VERDICT = {"검출 (+)": "detected (+)", "검출 (-)": "detected ($-$)", "비열등 지지": "non-inferior", "검출 못 함": "not detected"}
    TESTS = {"C1": "C1 one call $-$ keyword rule", "C2": "C2 one call $-$ time rule",
             "C3": "C3 one call $-$ checklist search", "C4": "C4 feedback $-$ one call"}
    lines += [r"\begin{table}[t]", r"\centering\small", r"\resizebox{\columnwidth}{!}{%", r"\begin{tabular}{lccc}", r"\toprule",
              r"Controller & All & Over time & Whole minute \\", r"\midrule"]
    for k, name in NAMES:
        r = summ.loc[k]
        lines.append(f"{name} & {f(r['sat'])} & {f(r['sat_timed'])} & {f(r['sat_whole'])}" + r" \\")
    lines += [r"\midrule", r"Test & & GPT & Claude \\", r"\midrule"]
    for t, name in TESTS.items():
        cell = []
        for m in MODELS:
            r = cc[(cc["test"] == t) & (cc["model"] == m)].iloc[0]
            cell.append(f"{f(r['diff'])} [{f(r['lo'])}, {f(r['hi'])}] {VERDICT[r['verdict']]}")
        lines.append(rf"\multicolumn{{2}}{{l}}{{{name}}} & {cell[0]} & {cell[1]}" + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}}",
              r"\caption{Fourth registration: 24 unseen scenario requests on six stocks. Top: mean share of hidden checklist "
              r"items satisfied (20 starts $\times$ 5 paths per request and stock), for all requests, the 12 that change over "
              r"the minute and the 12 that do not. Bottom: request-level differences with 95\% intervals and Holm-corrected "
              r"verdicts (C3 tests non-inferiority with margin 0.05). Intervals are not adjusted for multiplicity. Checklist search is the registration's optimizer.}",
              r"\label{tab:control}", r"\end{table}", ""]

# 다섯 번째 등록 (목표값 생성기). 결과 폴더 steer_test2
st = src.parent / "steer_test2"
if (st / "steer_summary.csv").exists():
    summ = pd.read_csv(st / "steer_summary.csv", index_col=0)
    sc = pd.read_csv(st / "steer_confirm.csv")
    ROWS5 = [("No control", None, "steer_empty"), ("Keyword rule", "rule", "steer_rule"), ("Time rule", "rule_time", "steer_rule_time"),
             ("GPT, one call", "once_gpt", "steer_gpt"), ("Claude, one call", "once_claude", "steer_claude")]
    VERDICT = {"검출 (+)": "detected (+)", "검출 (-)": "detected ($-$)", "검출 못 함": "not detected"}
    TESTS5 = {"D1": "D1 targets $-$ knobs", "D2": "D2 targets $-$ time rule"}
    lines += [r"\begin{table}[t]", r"\centering\small", r"\resizebox{\columnwidth}{!}{%", r"\begin{tabular}{lcccc}", r"\toprule",
              r"& \multicolumn{2}{c}{All items} & \multicolumn{2}{c}{Fully satisfied} \\",
              r"Controller & Knobs & Targets & Knobs & Targets \\", r"\midrule"]
    for name, a, b in ROWS5:
        ka = (f(summ.loc[a, "sat"]), f(summ.loc[a, "all"])) if a else ("--", "--")
        lines.append(f"{name} & {ka[0]} & {f(summ.loc[b, 'sat'])} & {ka[1]} & {f(summ.loc[b, 'all'])}" + r" \\")
    lines += [r"\midrule", r"Test & & GPT & & Claude \\", r"\midrule"]
    for t, name in TESTS5.items():
        cell = []
        for m in MODELS:
            r = sc[(sc["test"] == t) & (sc["model"] == m)].iloc[0]
            cell.append(f"{f(r['diff'])} [{f(r['lo'])}, {f(r['hi'])}] {VERDICT[r['verdict']]}")
        lines.append(rf"\multicolumn{{2}}{{l}}{{{name}}} & {cell[0]} & \multicolumn{{2}}{{l}}{{{cell[1]}}}" + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}}",
              r"\caption{Fifth registration: 24 new requests on six stocks. Mean share of checklist items satisfied and share of "
              r"paths that satisfy every item, for knob controllers (as in Table~\ref{tab:control}) and target controllers. "
              r"Bottom: request-level differences with 95\% intervals (not adjusted for multiplicity) and Holm-corrected verdicts.}",
              r"\label{tab:steer}", r"\end{table}", ""]

# 여섯 번째 등록 (숨긴 통계). 결과 폴더 heldout_test3
ho = src.parent / "heldout_test3"
if (ho / "heldout_summary.csv").exists():
    summ = pd.read_csv(ho / "heldout_summary.csv", index_col=0)
    hc = pd.read_csv(ho / "heldout_confirm.csv")
    ROWS6 = [("No control (targets)", "steer_empty"), ("Keyword rule (targets)", "steer_rule"), ("Time rule (targets)", "steer_rule_time"),
             ("GPT, knobs", "once_gpt"), ("Claude, knobs", "once_claude"), ("Qwen, targets", "steer_qwen"),
             ("GPT, targets", "steer_gpt"), ("Claude, targets", "steer_claude")]
    VERDICT = {"검출 (+)": "detected (+)", "검출 (-)": "detected ($-$)", "검출 못 함": "not detected"}
    NAME6 = {"H1": "H1 targets $-$ time rule", "H2": "H2 targets $-$ knobs", "H3": "H3 Qwen $-$ time rule",
             "H4": "H4 targets $-$ Qwen"}
    MOD = {"gpt": "GPT", "claude": "Claude", "qwen": "Qwen"}
    lines += [r"\begin{table}[t]", r"\centering\small", r"\resizebox{\columnwidth}{!}{%", r"\begin{tabular}{lccc}", r"\toprule",
              r"Controller & Held-out items & All items & Fully satisfied \\", r"\midrule"]
    for name, k in ROWS6:
        r = summ.loc[k]
        lines.append(f"{name} & {f(r['held'])} & {f(r['sat'])} & {f(r['all'])}" + r" \\")
    lines += [r"\midrule", r"Test & Model & \multicolumn{2}{l}{Difference [95\% CI], verdict} \\", r"\midrule"]
    for _, r in hc.iterrows():
        lines.append(f"{NAME6[r['test']]} & {MOD[r['model']]} & " + rf"\multicolumn{{2}}{{l}}{{{f(r['diff'])} [{f(r['lo'])}, {f(r['hi'])}] {VERDICT[r['verdict']]}}}" + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}}",
              r"\caption{Sixth registration: 24 requests written by Gemma 4 31B on six stocks. Held-out items use seven statistics "
              r"that no controller can target (price-change frequency, drawdown, run-up, trading frequency, book imbalance, "
              r"time of the low and of the high). Tests use held-out items only, with Holm correction over seven tests. On Gemma's phrasing "
              r"the time rule found no time expression, so it equals the keyword rule. "
              r"Intervals are not adjusted for multiplicity.}",
              r"\label{tab:heldout}", r"\end{table}", ""]

# 쓸모 예시 (탐색): 60초 TWAP 매도 손실
uc = src.parent / "usecase" / "usecase_summary.csv"
if uc.exists():
    u = pd.read_csv(uc).set_index(["symbol", "sim"])
    SIMS = [("real_all", "Real, all test minutes"), ("real", "Real, same starts"), ("write_gpt", "GPT writes the book"),
            ("write_claude", "Claude writes the book"), ("stitch", "Stitching, no control"), ("stress", "Stitching, steered stress")]
    lines += [r"\begin{table}[t]", r"\centering\small", r"\resizebox{\columnwidth}{!}{%", r"\begin{tabular}{lcccccc}", r"\toprule",
              r"& \multicolumn{3}{c}{NVDA} & \multicolumn{3}{c}{MSFT} \\", r"Market & Mean & SD & 95\% & Mean & SD & 95\% \\", r"\midrule"]
    for k, name in SIMS:
        a, b = u.loc[("NVDA", k)], u.loc[("MSFT", k)]
        q95 = lambda r: "--" if k == "real" else f(r["q95"], 1)              # 같은 시작점은 종목당 10개라 95% 를 싣지 않는다
        lines.append(f"{name} & {f(a['mean'], 1)} & {f(a['sd'], 1)} & {q95(a)} & {f(b['mean'], 1)} & {f(b['sd'], 1)} & {q95(b)}" + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}}",
              r"\caption{Exploratory use case: loss of a sixty-second TWAP sell (one median best-level size per second, "
              r"against the bid book, no own impact) relative to the starting mid price, in ticks. Simulated markets start "
              r"from the 20 test starts of the rollout experiment (10 per stock, too few for a 95th percentile of the realized row). The stress request is ``A sell-off into a thin book: "
              r"the price falls fast and the book gets thin.''}",
              r"\label{tab:usecase}", r"\end{table}", ""]

# 부록: 사실성 검사·분리 실험 (탐색)
ck = src.parent / "checks"
if (ck / "realism_summary.csv").exists():
    t = pd.read_csv(ck / "realism_summary.csv", index_col=0)
    NAMES = [("real_all", "Real, all test minutes"), ("steer_empty", "Stitching, no control"), ("knobs_claude", "Claude, knobs"),
             ("knobs_gpt", "GPT, knobs"), ("steer_claude", "Claude, targets"), ("steer_gpt", "GPT, targets")]
    lines += [r"\begin{table*}[t]", r"\centering\small", r"\begin{tabular}{lcccccccc}", r"\toprule",
              r"& & & \multicolumn{2}{c}{Seam jump} & \multicolumn{4}{c}{Flow and price agree, by $|$move$|$} \\",
              r"Paths & Changes & Lag-1 & Spread & Depth & $\le$0.5 & 0.5--1 & 1--2 & $>$2 \\", r"\midrule"]
    for k, name in NAMES:
        r = t.loc[k]
        lines.append(" & ".join([name, f(r["changes"]), f(r["lag1"]), f(r["seam_spread"]), f(r["seam_depth"]),
                                 f(r["agree_0_0.5"]), f(r["agree_0.5_1"]), f(r["agree_1_2"]), f(r["agree_2_inf"])]) + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}",
              r"\caption{Exploratory realism checks on the fifth registration's requests (one path per start). Changes: share of "
              r"seconds with a mid-price change. Lag-1: autocorrelation of one-second mid changes. Seam jump: mean absolute "
              r"one-second change of the spread and of log depth in the second after a seam, over other seconds (real minutes "
              r"measured at the same seconds). Agreement: share of ten-second segments whose net trade flow has the sign of "
              r"the price move, by move size in typical ten-second moves. No generated book is crossed.}",
              r"\label{tab:realism}", r"\end{table*}", ""]
if (ck / "ablate_summary.csv").exists():
    t = pd.read_csv(ck / "ablate_summary.csv", header=[0, 1], index_col=0)
    NAMES = [("knobs_50", "Knobs, 50 candidates (fourth registration)"), ("knobs_200", "Knobs, 200 candidates"),
             ("targets_50", "Targets, 50 candidates"), ("targets_200_noalpha", "Targets, 200, no state penalty"),
             ("targets_200", "Targets, 200 (fifth registration)")]
    lines += [r"\begin{table}[t]", r"\centering\small", r"\resizebox{\columnwidth}{!}{%", r"\begin{tabular}{lcccc}", r"\toprule",
              r"& \multicolumn{2}{c}{Development} & \multicolumn{2}{c}{Fifth reg.} \\", r"Generator & GPT & Claude & GPT & Claude \\", r"\midrule"]
    for k, name in NAMES:
        r = t.loc[k]
        lines.append(f"{name} & {f(r[('dev', 'gpt')])} & {f(r[('dev', 'claude')])} & {f(r[('test2', 'gpt')])} & {f(r[('test2', 'claude')])}" + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}}",
              r"\caption{Exploratory ablation with the same model responses: checklist satisfaction when only the candidate pool, "
              r"the state penalty or the control type changes.}", r"\label{tab:ablate}", r"\end{table}", ""]

# 일곱 번째 등록 (세 작성자 기준표 평균). 결과 폴더 panel_test5
pn = src.parent / "panel_test5"
if (pn / "panel_summary.csv").exists():
    summ = pd.read_csv(pn / "panel_summary.csv", index_col=0)
    pc = pd.read_csv(pn / "panel_confirm.csv")
    ROWS7 = [("No control", "steer_empty"), ("Time rule", "steer_rule_time"), ("Time rule, strengthened", "bounds_rule_time"),
             ("GPT, knobs", "once_gpt"), ("Claude, knobs", "once_claude"), ("GPT, targets", "steer_gpt"), ("Claude, targets", "steer_claude")]
    VERDICT = {"검출 (+)": "detected (+)", "검출 (-)": "detected ($-$)", "검출 못 함": "not detected"}
    lines += [r"\begin{table}[t]", r"\centering\small", r"\resizebox{\columnwidth}{!}{%", r"\begin{tabular}{lcccc}", r"\toprule",
              r"& & \multicolumn{3}{c}{Checklist writer} \\", r"Controller & Panel & Gemma & GPT & Claude \\", r"\midrule"]
    for name, k in ROWS7:
        r = summ.loc[k]
        lines.append(f"{name} & {f(r['panel'])} & {f(r['gemma'])} & {f(r['gpt'])} & {f(r['claude'])}" + r" \\")
    lines += [r"\midrule", r"Test & & GPT & & Claude \\", r"\midrule"]
    for tname, name in (("P1", "P1 targets $-$ time rule"), ("P2", "P2 targets $-$ knobs")):
        cell = []
        for m in MODELS:
            r = pc[(pc["test"] == tname) & (pc["model"] == m)].iloc[0]
            cell.append(f"{f(r['diff'])} [{f(r['lo'])}, {f(r['hi'])}] {VERDICT[r['verdict']]}")
        lines.append(rf"\multicolumn{{2}}{{l}}{{{name}}} & {cell[0]} & \multicolumn{{2}}{{l}}{{{cell[1]}}}" + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}}",
              r"\caption{Seventh registration: 24 requests by Gemma, each scored by checklists from Gemma, GPT and Claude. "
              r"Panel is the mean of the three. Tests use the panel score, with Holm correction over four tests. The "
              r"strengthened time rule also reads number words and words such as early, middle and end, and sets ranges for the range generator.}",
              r"\label{tab:panel}", r"\end{table}", ""]

# ---- 재구성 본문 표: 10초 예측 (여덟 번째 등록, GPT) · 시나리오 (아홉·열·열한 번째 등록)
R = src.parent
VERD = {"검출 (+)": "detected (+)", "검출 (-)": "detected ($-$)", "검출 못 함": "not detected", "지지": "supported",
        "지지 못 함": "not supported", "검출 (에이전트 나음)": "detected (agent better)", "검출 (에이전트 못함)": "detected (agent worse)",
        "보고만": "reported"}
fa = R / "agent_test" / "agent_test_summary.csv"
if fa.exists():
    runs_ = pd.read_csv(R / "agent_test" / "agent_test_runs.csv")
    ok_ = set(runs_[runs_["method"] == "agent_gpt"]["sid"])
    runs_ = runs_[runs_["sid"].isin(ok_)]
    a = runs_.groupby("method").apply(lambda g: pd.Series({"move_ratio": g.gen_abs.sum() / g.real.abs().sum(), "exact": g.exact.mean(),
                                                           "fair": g.fair.mean()}), include_groups=False)
    ROWSF = [("A1_gpt", "GPT writes directly"), ("A1_claude", "Claude writes directly"), ("kNN-5", "$k$NN-5 retrieval"),
             ("qr", "Queue-reactive model"), ("kNN-50q", "$k$NN-50 quantiles"), ("agent_gpt", "GPT agent writer"), ("agent_claude", "Claude agent writer")]
    lines += [r"\begin{table}[t]", r"\centering\small", r"\resizebox{\columnwidth}{!}{%", r"\begin{tabular}{lccc}", r"\toprule",
              r"Method & Move & CRPS (set) & CRPS (fair) \\", r"\midrule"]
    for k, name in ROWSF:
        r = a.loc[k]
        lines.append(f"{name} & {f(r['move_ratio'])} & {f(r['exact'])} & {f(r['fair'])}" + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}}",
              r"\caption{Eighth registration: ten-second forecasts on the 299 of 300 test starts where the GPT agent returned paths (six stocks). Move: generated over realized "
              r"absolute ten-second mid-price change. CRPS in ticks, each method's five paths scored as a set (primary) or as random draws (fair). "
              r"The queue-reactive model is calibrated on the library days. On all its 300 starts the Claude agent's movement ratio is 0.90.}",
              r"\label{tab:forecast}", r"\end{table}", ""]
fw, ft, fn = R / "writer_test" / "writer_test_summary.csv", R / "texture_test" / "texture_test_summary.csv", R / "novelty" / "novelty_cells.csv"
if fw.exists() and ft.exists() and fn.exists():
    w = pd.read_csv(fw, index_col=0)
    t = pd.read_csv(ft, index_col=0)
    cells = pd.read_csv(fn)
    absent = cells[cells["absent"]].groupby("kind")["full"].mean()
    hist_ = pd.read_csv(R / "novelty" / "history_counts.csv")
    strict_pairs = hist_.groupby(["request", "symbol"])["real_full"].max().eq(0)
    strict_pairs = set(strict_pairs[strict_pairs].index)
    nr = pd.read_csv(R / "novelty" / "novelty_runs.csv")
    nr = nr[[(q, y) in strict_pairs for q, y in zip(nr["request"], nr["symbol"])]]
    strict = (nr["full_gemma"] * nr["full_qwen"] * nr["full_claude"]).groupby(nr["kind"]).mean()
    nconf = pd.read_csv(R / "novelty" / "novelty_confirm.csv").set_index("test")
    ROWSS = [("steer", "Retrieval steering", w), ("render", "LLM targets + renderer", w), ("qr_llm", "LLM sets queue model", w),
             ("writer", "Agent writer", w), ("texture", "Agent writer + texture", t)]
    lines += [r"\begin{table}[t]", r"\centering\small", r"\resizebox{\columnwidth}{!}{%", r"\begin{tabular}{lcccccc}", r"\toprule",
              r"& \multicolumn{2}{c}{Checklist met} & \multicolumn{2}{c}{Novel solved} & Real- & \\", r"Method & All & Rare & One & All 3 & ism & Dist. \\", r"\midrule"]
    for k, name, src_ in ROWSS:
        r = src_.loc[k]
        ab = f(absent.get(k, float("nan")))
        auc_ = f(t.loc[k, "auc_held2"]) if k in t.index and "auc_held2" in t.columns else "--"
        dist = f(nconf.loc[f"N4_{k}", "est"]) if f"N4_{k}" in nconf.index else "--"
        st_ = f(strict.get(k, float("nan")))
        lines.append(f"{name} & {f(r['panel'])} & {f(r['panel_rare'])} & {ab} & {st_} & {auc_} & {dist}" + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}}",
              r"\caption{Scenario writing on test starts (GPT, 24 unseen requests, six stocks). Checklist met: mean share of items met under "
              r"checklists from Gemma, Qwen and Claude, over all and over rare request--stock cells. Novel solved: share of paths that meet "
              r"every item of one model's checklist when no real minute in our 15 to 20 days of data meets that checklist (One), and that meet all "
              r"three checklists when no real minute meets any of them (All 3, 32 request--stock pairs). Realism: discriminator AUC against real "
              r"library minutes on six features fixed before the tenth registration (0.5 = indistinguishable, lower is better). Dist.: median "
              r"distance to the nearest real minute over the same distance between real minutes.}", r"\label{tab:scenario9}", r"\end{table}", ""]

# ---- 본문 표: 열세 번째 등록 (writer4 → 방법들), 열네 번째 등록 (있으면), 결합 진단 (탐색)
fr = R / "novel_render" / "novel_render_summary.csv"
if fr.exists():
    nr_ = pd.read_csv(fr, index_col=0)
    ROWS13 = [("steer", "Retrieval steering"), ("raw", "Agent writer, as written"), ("channel", "+ channel-wise texture"),
              ("renderer", "+ learned renderer")]
    lines += [r"\begin{table}[t]", r"\centering\small", r"\resizebox{\columnwidth}{!}{%", r"\begin{tabular}{lcccc}", r"\toprule",
              r"Method & Met & Novel solved [95\% CI] & Strict & Local AUC \\", r"\midrule"]
    for k, name in ROWS13:
        r = nr_.loc[k]
        ci = f" [{f(r['novel_lo'])}, {f(r['novel_hi'])}]" if pd.notna(r.get("novel_lo")) else ""
        lines.append(f"{name} & {f(r['panel'])} & {f(r['novel_one'])}{ci} & {f(r['novel_strict'])} & {f(r['auc_local'])}" + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}}",
              r"\caption{Thirteenth registration: 12 test starts (six stocks, two each) with 24 unseen requests (288 paths), GPT agent writer. "
              r"Checklist met: mean share of items met under checklists from Gemma, Qwen and Claude. Novel solved: share of paths that meet "
              r"every item of a checklist that no real minute in our data meets (197 request--stock--checklist cells, averaged over checklist writers). "
              r"Strict: share meeting all three checklists in the 32 request--stock pairs where none is met by history. Local AUC: a convolutional "
              r"discriminator on ten-second slices against real test-day minutes (0.5 = indistinguishable, lower is better).}",
              r"\label{tab:scenario}", r"\end{table}", ""]
ff = R / "final_test" / "final_summary.csv"
if ff.exists():
    fs = pd.read_csv(ff).set_index("kind")
    fcf = pd.read_csv(R / "final_test" / "final_confirm.csv").set_index("test")
    grouped = pd.read_csv(R / "final_checks" / "final_checks_auc.csv").set_index("kind")
    ROWSF2 = [("real", "Real minutes"), ("steer", "Retrieval steering"), ("w4_renderer", "Full path + renderer"),
              ("method", "Constraints + renderer")]
    lines += [r"\begin{table}[t]", r"\centering\small", r"\resizebox{\columnwidth}{!}{%", r"\begin{tabular}{lcccccc}", r"\toprule",
              r"& & \multicolumn{2}{c}{Novel solved} & \multicolumn{3}{c}{Discriminator AUC} \\", r"Method & Met & One & All 3 & Local & Minute & Content \\", r"\midrule"]
    for k, name in ROWSF2:
        r = fs.loc[k]
        lines.append(f"{name} & {f(r.get('panel'))} & {f(r.get('novel_one'))} & {f(r.get('novel_three'))} & {f(r['auc_local'])} & {f(r['auc_minute'])} & {f(r['auc_content'])}" + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}}",
              r"\caption{Fifteenth registration: 24 new requests and checklists, 24 new test starts (four per stock), 576 paths per method. "
              r"Met: share of checklist items met (three checklist writers). Novel solved: paths meeting every item of a checklist that no real "
              r"minute meets (One, averaged over writers), and meeting all three where none is met (All 3, 37 request--stock pairs). "
              r"Discriminators against real test-day minutes, each trained per method at equal size: ten-second slices with levels removed (Local), "
              r"whole sixty-second series (Minute) and ten-second segment statistics (Content). 576 held-out real minutes give the floor.}",
              r"\label{tab:final_random}", r"\end{table}", ""]
    lines += [r"\begin{table}[t]", r"\centering\small", r"\resizebox{\columnwidth}{!}{%", r"\begin{tabular}{lcccccc}", r"\toprule",
              r"& & \multicolumn{2}{c}{Absent success} & \multicolumn{3}{c}{Grouped AUC} \\", r"Method & Met & Macro & Strict & Local & Minute & Content \\", r"\midrule"]
    for k, name in ROWSF2:
        r = fs.loc[k]
        g = grouped.loc["real_random" if k == "real" else k]
        lines.append(f"{name} & {f(r.get('panel'))} & {f(r.get('novel_one'))} & {f(r.get('novel_three'))} & {f(g['auc_local'])} & {f(g['auc_minute'])} & {f(g['auc_content'])}" + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}}",
              r"\caption{Fifteenth registration: 24 new requests and starts, 576 paths per method. Met, Macro and Strict are defined in the setup. "
              r"Constraints uses the masked renderer. AUCs are exploratory, with folds grouped by start, and measure distinguishability, not economic feasibility. "
              r"The three discriminators are trained separately per method. Registered random-fold scores and tests appear in Appendix Table~\ref{tab:final_random}.}",
              r"\label{tab:final}", r"\end{table}", ""]
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.family": "serif", "font.size": 8, "axes.spines.top": False, "axes.spines.right": False})
    plot_scores = fs.copy()
    for k, _ in ROWSF2:
        for col in ("auc_local", "auc_minute", "auc_content"):
            plot_scores.loc[k, col] = grouped.loc["real_random" if k == "real" else k, col]
    fig, axes = plt.subplots(1, 2, figsize=(3.3, 2.2), sharey=True)
    cols = {"steer": "#42949E", "w4_renderer": "#B64342", "method": "#0F4D92", "real": "#55554f"}
    labs = {"steer": "Steering", "w4_renderer": "Path + renderer", "method": "Constraints +\nmasked renderer", "real": "Real"}
    for ax, m, title in ((axes[0], "auc_local", "Local"), (axes[1], "auc_minute", "Whole minute")):
        for k in ("steer", "w4_renderer", "method"):
            ax.scatter(plot_scores.loc[k, "novel_one"], plot_scores.loc[k, m], s=36, color=cols[k], edgecolor="white", linewidth=0.8, zorder=3)
            if m == "auc_local":
                off = {"steer": (4, 6), "w4_renderer": (-20, 6), "method": (-12, -20)}[k]
                ax.annotate(labs[k], (plot_scores.loc[k, "novel_one"], plot_scores.loc[k, m]), xytext=off, textcoords="offset points", fontsize=6.3, color="#33332f")
        ax.axhline(plot_scores.loc["real", m], color="#c3c2b7", lw=1)
        ax.set_title(title, fontsize=7.5)
        ax.set_xlim(-0.02, 0.36)
        ax.set_ylim(0.45, 1.02)
        ax.set_xlabel("Macro absent success", fontsize=7)
        ax.grid(color="#e6e5df", linewidth=0.6)
    axes[0].text(0.35, plot_scores.loc["real", "auc_local"] + 0.01, "real", fontsize=6.3, color="#55554f", ha="right", va="bottom")
    axes[0].set_ylabel("Grouped AUC (lower = less detectable)", fontsize=7)
    fig.tight_layout()
    fig.savefig(Path(__file__).with_name("fig_tradeoff.pdf"))
fw17 = R / "constraint_test" / "constraint_summary.csv"
if fw17.exists():
    w17 = pd.read_csv(fw17).set_index("kind")
    ROWSW = [("rule", "Keyword rules"), ("small", "Qwen 3.5 9B"), ("gpt", "GPT"), ("claude", "Claude")]
    lines += [r"\begin{table}[t]", r"\centering\small", r"\resizebox{\columnwidth}{!}{%", r"\begin{tabular}{lcccccc}", r"\toprule",
              r"Writer & Items & Met & Macro & Local & Minute & Content \\", r"\midrule"]
    for k, name in ROWSW:
        r = w17.loc[k]
        lines.append(f"{name} & {f(r['constraints_mean'], 1)} & {f(r['panel'])} & {f(r['novel_one'])} & {f(r['auc_local'])} & {f(r['auc_minute'])} & {f(r['auc_content'])}" + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}}",
              r"\caption{Seventeenth registration: who writes the constraints, with the renderer fixed. 24 new requests and checklists, 24 new starts, "
              r"576 paths per writer. Items: constrained segment items per path (of 54). Met and Macro as in Table~\ref{tab:final}. Discriminator AUCs "
              r"with folds grouped by start (reported only). Keyword rules were committed before the requests were generated.}",
              r"\label{tab:writers}", r"\end{table}", ""]
if fw17.exists():
    import json as _json
    _reqs = {r["id"]: r for r in _json.loads((Path(__file__).resolve().parents[2] / "llm_lob" / "requests_test8.json").read_text())}
    _runs = pd.read_csv(R / "constraint_test" / "constraint_runs.csv")
    _g = _runs.groupby(["request", "kind"])["met_absent"].mean().unstack()
    _rid = (_g["claude"] - _g["rule"]).idxmax()
    _cons = {}
    for _m in ("gpt", "claude", "small"):
        _e = [x for x in map(_json.loads, (R / "constraint_test" / f"constraints_{_m}.jsonl").read_text().splitlines()) if x["request"] == _rid][0]
        _cons[_m] = (_e["symbol"], _json.loads(_e["response"])["constraints"])
    _sym = _cons["gpt"][0]
    import sys as _sys
    _sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from llm_lob import rule_constraint as _RU, constraint as _K2
    _pl, _mk = _RU.constraints(_reqs[_rid]["text"], _sym)
    _rule = [{"item": _K2.FEATURES[k], "start": 10 * a, "end": 10 * a + 10, "value": float(_K2.from_plan(_pl[a, k], k))} for a, k in zip(*_mk.nonzero())]
    def _fmt(cs, n=7):
        out = [f"{c['item']} {c['start']}--{c['end']}\\,s: {c['value']:.2g}" for c in cs[:n]]
        return ", ".join(out) + (f", \\dots\\ ({len(cs)} in all)" if len(cs) > n else "")
    lines += [r"\begin{table*}[t]", r"\centering\small", r"\begin{tabular}{lp{0.82\textwidth}}", r"\toprule", r"Writer & Constraints (first seven, plain units) \\", r"\midrule"]
    for name, cs in (("Rules", _rule), ("Qwen 3.5 9B", _cons["small"][1]), ("GPT", _cons["gpt"][1]), ("Claude", _cons["claude"][1])):
        lines.append(f"{name} & {_fmt(cs)}" + r" \\")
    _txt = _reqs[_rid]["text"].replace("%", "\\%")
    lines += [r"\bottomrule", r"\end{tabular}",
              rf"\caption{{Constraints written for the seventeenth registration's request ``{_txt}'' ({_sym}, first start), the request with the largest "
              r"gain of Claude over the rules in absent cells solved. Units: ticks for mid change, high--low and spread, multiples of typical volume or "
              r"depth, shares for imbalance and the two seconds shares.}", r"\label{tab:example}", r"\end{table*}", ""]
fc = R / "redteam" / "coupling_dev.csv"
if fc.exists():
    cpd = pd.read_csv(fc).set_index("kind")
    cp = cpd["auc_local"]
    ROWSC = [("real", "None (real minute)"), ("shift2_price", "Price, own minute shifted 2\,s"), ("shift2_volume", "Volume, own minute shifted 2\,s"),
             ("shift2_depth", "Depth, own minute shifted 2\,s"), ("only_imb", "Imbalance, borrowed"), ("channel", "All, each channel borrowed separately"),
             ("joint", "All, jointly from one window"), ("renderer", "All, earlier renderer")]
    lines += [r"\begin{table}[t]", r"\centering\small", r"\begin{tabular}{lc}", r"\toprule", r"Seconds replaced & Local AUC \\", r"\midrule"]
    for k, name in ROWSC:
        lines.append(f"{name} & {f(cp.get(k, float('nan')))}" + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}",
              rf"\caption{{Where realism is lost (exploratory, development days only). We keep {int(cpd['n'].iloc[0])} real minutes (NVDA, MSFT, five "
              r"development days) and replace their seconds while keeping each ten-second segment's totals. Shifting one channel of the same real minute "
              r"by two seconds breaks coupling without borrowing. The local discriminator, as in Table~\ref{tab:final}, is trained against the other real "
              r"minutes of the same days (overlapping minutes removed), so untouched minutes score 0.5.}", r"\label{tab:coupling}", r"\end{table}", ""]
fm = R / "redteam" / "thirteen_matched.csv"
if fm.exists():
    mt = pd.read_csv(fm).set_index("kind")
    ROWSM = [("raw", "Writer, as written"), ("channel", "+ channel-wise texture"), ("renderer", "+ learned renderer"),
             ("steer_j0", "Retrieval steering, 1 path per start"), ("steer_4", "Retrieval steering, 4 paths per start")]
    lines += [r"\begin{table}[t]", r"\centering\small", r"\resizebox{\columnwidth}{!}{%", r"\begin{tabular}{lcccc}", r"\toprule",
              r"Paths & $n$ & Local AUC & Minute AUC & Content AUC \\", r"\midrule"]
    for k, name in ROWSM:
        r = mt.loc[k]
        lines.append(f"{name} & {int(r['n'])} & {f(r['local_mean'])} $\\pm$ {f(r['local_sd'])} & {f(r['minute'])} & {f(r['content'])}" + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}}",
              r"\caption{Realism of the thirteenth registration's paths under three discriminators (exploratory). Local: ten-second slices with levels "
              r"removed, mean $\pm$ s.d.\ over three discriminator training seeds. Minute: the whole sixty-second series. Content: logistic regression "
              r"on six statistics of each ten-second segment. Real class: test-day minutes. The registered steering comparison used four paths per start.}",
              r"\label{tab:matched}", r"\end{table}", ""]
fu2 = R / "usecase2" / "usecase2_summary.csv"
fn2 = R / "final_checks" / "final_checks_novelty.csv"
if fu2.exists() and fn2.exists():
    u2 = pd.read_csv(fu2, index_col=0)
    nv = pd.read_csv(fn2).set_index("kind")
    rows_u = [("Real test minutes", u2.loc["real", "twap_q95"], u2.loc["real", "unfilled"])]
    for k, name in (("steer", "Retrieval steering"), ("w4_renderer", "Path + renderer"), ("method", "Constraints + masked renderer")):
        rows_u.append((name, nv.loc[k, "twap_q95"], nv.loc[k, "unfilled"]))
    lines += [r"\begin{table}[t]", r"\centering\small", r"\resizebox{\columnwidth}{!}{%", r"\begin{tabular}{lcc}", r"\toprule", r"Paths & TWAP loss 95\% & Passive unfilled \\", r"\midrule"]
    for name, q, un in rows_u:
        lines.append(f"{name} & {f(q)} & {f(un * 100, 1)}\\%" + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}}",
              r"\caption{Use case on the fifteenth registration's paths (exploratory, 576 per method). TWAP loss: selling one unit per second at the bid, "
              r"start mid minus average price, in units of the stock's typical ten-second move. Passive unfilled: a one-unit sell at the ask that "
              r"buyer-initiated volume does not fill within sixty seconds (queue position ignored).}", r"\label{tab:usecase2}", r"\end{table}", ""]
fc3 = R / "final_checks" / "final_checks_auc.csv"
if fc3.exists():
    ca = pd.read_csv(fc3).set_index("kind")
    ROWSK = [("real_random", "Real minutes, random"), ("real_clustered", "Real minutes, 24 per start"), ("steer", "Retrieval steering"),
             ("steer_r2", "Steering path, masked renderer"), ("path_r2", "Written path, masked renderer"), ("w4_renderer", "Written path, renderer"),
             ("method", "Constraints, masked renderer")]
    lines += [r"\begin{table}[t]", r"\centering\small", r"\resizebox{\columnwidth}{!}{%", r"\begin{tabular}{lcccccc}", r"\toprule",
              r"& \multicolumn{3}{c}{All paths} & \multicolumn{3}{c}{Novel solutions only} \\", r"Paths & Local & Minute & Content & Local & Minute & Content \\", r"\midrule"]
    for k, name in ROWSK:
        r = ca.loc[k]
        nov_ = [f(r.get(f"auc_{m}_novel")) for m in ("local", "minute", "content")]
        lines.append(f"{name} & {f(r['auc_local'])} & {f(r['auc_minute'])} & {f(r['auc_content'])} & " + " & ".join(nov_) + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}}",
              r"\caption{Fifteenth registration's paths with discriminator folds grouped by start (exploratory). Novel solutions: paths that solve at least "
              r"one absent cell. Steering path and written path rows feed the full summary of that path to the same masked renderer with the same "
              r"guidance and 64 candidates.}", r"\label{tab:checks}", r"\end{table}", ""]
frb = R / "robust_test" / "robust_summary.csv"
if frb.exists():
    rb = pd.read_csv(frb, index_col=0)
    ROWSR = [("gpt_renderer", "GPT plan, renderer"), ("claude_renderer", "Claude plan, renderer"), ("qwen_renderer", "Qwen plan, renderer"),
             ("steer_renderer", "Steering path as plan, renderer"), ("history_renderer", "Random real plan, renderer"),
             ("gpt_renderer_n1", "GPT plan, one candidate"), ("gpt_renderer_small", "GPT plan, small renderer"),
             ("gpt_renderer_seed1", "GPT plan, renderer seed 1"), ("gpt_renderer_seed2", "GPT plan, renderer seed 2"),
             ("gpt_channel", "GPT plan, channel texture"), ("steer", "Retrieval steering")]
    lines += [r"\begin{table}[t]", r"\centering\small", r"\resizebox{\columnwidth}{!}{%", r"\begin{tabular}{lcccc}", r"\toprule",
              r"Condition & Met & Novel & AUC (CNN) & AUC (GBM) \\", r"\midrule"]
    for k, name in ROWSR:
        if k in rb.index:
            r = rb.loc[k]
            lines.append(f"{name} & {f(r['panel'])} & {f(r['novel_one'])} & {f(r['auc_local_cnn'])} & {f(r['auc_local_gbm'])}" + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}}",
              r"\caption{Fourteenth registration: other writer models, ablations and robustness on the thirteenth registration's test starts. "
              r"GBM: a gradient-boosted discriminator on the same ten-second slices.}", r"\label{tab:robust}", r"\end{table}", ""]

# 부록: 여덟~열한 번째 등록 판정
pr = []
fa = R / "agent_test" / "agent_test_confirm.csv"
if fa.exists():
    for _, r in pd.read_csv(fa).iterrows():
        pr.append((f"8 ({'Claude' if r.get('model') == 'claude' else 'GPT'})", r["test"], r["est"], r["lo"], r["hi"], r.get("p_holm"), r["verdict"]))
fw = R / "writer_test" / "writer_test_confirm.csv"
if fw.exists():
    for _, r in pd.read_csv(fw).iterrows():
        pr.append(("9", r["test"] + ("$^\\dagger$" if r["test"] == "W3" else ""), r["est"], r["lo"], r["hi"], r["p_holm"], r["verdict"]))
    fs = R / "writer_test" / "writer_test_confirm_shuffled.csv"
    if fs.exists():
        r = pd.read_csv(fs).set_index("test").loc["W3"]
        pr.append(("9 (fixed)", "W3", r["est"], r["lo"], r["hi"], r["p_holm"], r["verdict"]))
ftx = R / "texture_test" / "texture_test_confirm.csv"
if ftx.exists():
    for _, r in pd.read_csv(ftx).iterrows():
        pr.append(("10", r["test"], r["est"], r["lo"], r["hi"], r["p_holm"], r["verdict"]))
fnc = R / "novelty" / "novelty_confirm.csv"
if fnc.exists():
    for _, r in pd.read_csv(fnc).iterrows():
        if r["test"].startswith("N4"):
            continue
        pr.append(("11", "V" + r["test"][1:], r["est"], r["lo"], r["hi"], r.get("p_holm"), r["verdict"]))
if pr:
    lines += [r"\begin{table}[t]", r"\centering\small", r"\resizebox{\columnwidth}{!}{%", r"\begin{tabular}{llccc}", r"\toprule",
              r"Reg. & Test & Estimate [95\% CI] & $p_{\mathrm{Holm}}$ & Verdict \\", r"\midrule"]
    for reg, test, est, lo, hi, ph, v in pr:
        lines.append(f"{reg} & {test} & {f(est)} [{f(lo)}, {f(hi)}] & {f(ph, 3)} & {VERD.get(v, v)}" + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}}",
              r"\caption{Registrations 8 to 11. T0: agent movement ratio (supported if the lower bound exceeds 0.5). T1 to T4: agent minus A1, "
              r"$k$NN-5, queue-reactive model and $k$NN-50 quantiles (CRPS). W1, W2: writer minus steering (checklist met, rare and all cells). "
              r"W3: discriminator AUC writer minus steering, W4: writer minus renderer. $^\dagger$The registered W3 used unshuffled "
              r"cross-validation folds (a bug, documented), the fixed analysis shuffles them. X1 to X4: as W1 to W3 for writer + texture, "
              r"X4 against the plain writer. V1: writer success on novel cells (supported if the lower bound exceeds 0), V2, V3: writer and "
              r"writer + texture minus steering on novel cells (N1 to N3 in the registration files).}", r"\label{tab:prereg2}", r"\end{table}", ""]
pr3 = []
for reg, name, path_ in (("12", "Y", R / "novel_test" / "novel_test_confirm.csv"), ("13", "Z", R / "novel_render" / "novel_render_confirm.csv"),
                         ("14", "", R / "robust_test" / "robust_confirm.csv"), ("15", "", R / "final_test" / "final_confirm.csv"), ("16", "", R / "render_test" / "render_confirm.csv"),
                         ("17", "", R / "constraint_test" / "constraint_confirm.csv"), ("18", "", R / "revise_test" / "revise_confirm.csv")):
    if path_.exists():
        for _, r in pd.read_csv(path_).iterrows():
            if r["test"] == "report":
                continue
            pr3.append((reg, r["test"], r["est"], r["lo"], r["hi"], r.get("holm"), r["verdict"]))
if pr3:
    VERD.update({"검출 (−)": "detected ($-$)", "비열등": "non-inferior", "비열등 못 보임": "non-inferiority not shown"})
    lines += [r"\begin{table}[t]", r"\centering\small", r"\resizebox{\columnwidth}{!}{%", r"\begin{tabular}{llccc}", r"\toprule",
              r"Reg. & Test & Estimate [95\% CI] & $p_{\mathrm{Holm}}$ & Verdict \\", r"\midrule"]
    for reg, test, est, lo, hi, ph, v in pr3:
        lines.append(f"{reg} & {test} & {f(est)} [{f(lo)}, {f(hi)}] & {f(ph, 3)} & {VERD.get(v, v)}" + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}}",
              r"\caption{Registrations 12 to 18. Y1: channel-wise minus whole-window texture (novel solved). Y2: discriminator AUC on six new "
              r"hand-picked features, writer minus channel-wise texture. Y3: texture-checking writer minus steering (novel solved). Y4: "
              r"texture-checking writer minus writer (checklist met). Z1: local AUC, renderer minus channel-wise texture. Z2: renderer minus "
              r"steering (novel solved). Z3: renderer minus writer as written (novel solved), non-inferior if the lower bound exceeds $-$0.05. "
              r"Z4: local AUC, renderer minus steering. M1, M2: Claude and Qwen plans rendered, minus steering (novel solved). A1: GPT plan minus "
              r"steering path, both rendered (novel solved). R1, R2: Z1 with renderers trained on other seeds. R3: Z1 with a gradient-boosted "
              r"discriminator. F1: constraints + masked renderer minus steering (novel solved). F2 to F4: local, minute and content AUC, minus "
              r"path + renderer. F5 to F7: the same, minus steering. F8: novel solved minus path + renderer, non-inferior if the lower bound "
              r"exceeds $-$0.05. G1 to G3: local, minute and content AUC, larger renderer minus the fifteenth registration's, G4 to G6: minus "
              r"steering, both with folds and bootstrap grouped by start. G7: novel solved, larger minus fifteenth renderer (non-inferiority). "
              r"H1 to H3: pooled path success within absent cells, GPT, Claude and Qwen 3.5 9B constraints minus keyword rules. H4 to H6: checklist items met, the same. "
              r"J1, J2: checklist items met after two revisions minus first answer, GPT and Claude. J3, J4: novel solved, the same.}", r"\label{tab:prereg3}", r"\end{table}", ""]
fsd = R / "standard" / "standard_summary.csv"
if fsd.exists():
    sd = pd.read_csv(fsd, index_col=0)
    NAMES = {"kNN-50q": "$k$NN-50 quantiles", "agent_claude": "Claude agent", "agent_gpt": "GPT agent", "rw": "Volatility random walk",
             "qr": "Queue-reactive", "zi": "Zero-intelligence", "boot": "Unconditional bootstrap", "kNN-5": "$k$NN-5"}
    lines += [r"\begin{table}[t]", r"\centering\small", r"\resizebox{\columnwidth}{!}{%", r"\begin{tabular}{lcccccc}", r"\toprule",
              r"Method & Move & CRPS set & CRPS fair & $W_{\mathrm{move}}$ & $W_{\mathrm{depth}}$ & $W_{1\mathrm{s}}$ \\", r"\midrule"]
    for k, r in sd.iterrows():
        lines.append(f"{NAMES.get(k, k)} & {f(r['move_ratio'])} & {f(r['exact'])} & {f(r['fair'])} & {f(r['W_move'])} & {f(r['W_depth'])} & {f(r['W_1s'])}" + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}}",
              r"\caption{Exploratory comparison with standard methods on 197 development starts (NVDA, MSFT). $W$: Wasserstein distance to the "
              r"realized distribution over its standard deviation, for the ten-second move, depth and one-second mid changes.}",
              r"\label{tab:standard}", r"\end{table}", ""]

# 본문 표: 기준표 작성자별 점수 (여섯 번째 등록 경로, 발굴 구간 재채점)
fg = R / "checks" / "agreement_runs.csv"
if fg.exists():
    g = pd.read_csv(fg).pivot_table(index="cond", columns="writer", values="sat")
    ROWSA = [("steer_rule_time", "Time rule"), ("once_gpt", "GPT, knobs"), ("once_claude", "Claude, knobs"),
             ("steer_gpt", "GPT, targets"), ("steer_claude", "Claude, targets"), ("steer_qwen", "Qwen, targets")]
    lines += [r"\begin{table}[t]", r"\centering\small", r"\begin{tabular}{lccc}", r"\toprule",
              r"& \multicolumn{3}{c}{Checklist written by} \\", r"Controller & Gemma & GPT & Claude \\", r"\midrule"]
    for k, name in ROWSA:
        lines.append(f"{name} & {f(g.loc[k, 'gemma'])} & {f(g.loc[k, 'gpt'])} & {f(g.loc[k, 'claude'])}" + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}",
              r"\caption{The same steering paths (sixth registration, 24 Gemma requests, six stocks) scored by checklists from three models "
              r"(exploratory). Targets beat knobs under GPT's and Claude's checklists but not under Gemma's.}", r"\label{tab:agree}", r"\end{table}", ""]

# 추가 분석: 고정된 생성 결과의 평가자 및 요청 민감도 (등록 밖 기술 통계).
sp = R / "constraint_test" / "sensitivity_panel.csv"
sl = R / "constraint_test" / "sensitivity_leave_one_request.csv"
if sp.exists() and sl.exists():
    sensitivity = pd.read_csv(sp).set_index(["kind", "subset"])
    leave = pd.read_csv(sl)
    lines += [r"\begin{table}[t]", r"\centering\small", r"\resizebox{\columnwidth}{!}{%",
              r"\begin{tabular}{lrrrrrr}", r"\toprule", r"Writer & All & No Claude & Gemma & Qwen & Claude & LOO range \\", r"\midrule"]
    for k, name in ROWSW:
        vals = [sensitivity.loc[(k, subset), "novel_one"] * 100 for subset in ("all", "without_claude", "only_gemma", "only_qwen", "only_claude")]
        loo = leave[(leave.kind == k) & (leave.subset == "all")].novel_one * 100
        lines.append(name + " & " + " & ".join(f(v, 1) for v in vals) + f" & {f(loo.min(), 1)}--{f(loo.max(), 1)}" + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}}",
              r"\caption{Exploratory sensitivity of the seventeenth registration's cached outcomes. Entries are macro absent-cell success (\%). "
              r"No Claude removes Claude's checklist for every writer, retaining the same Gemma/Qwen evaluators for all. Single-evaluator columns use only that checklist. "
              r"LOO range recomputes the three-evaluator macro rate after excluding each of the 24 requests, one at a time. It is an influence range, not a confidence interval. "
              r"No new generation or significance test is involved. Gemma still supplies requests and one checklist.}",
              r"\label{tab:writer_sensitivity}", r"\end{table}", ""]

# 경로 성공률과 서로 다른 부재 칸의 커버리지는 분리해 표시한다.
coverage_file = R / "constraint_test" / "sensitivity_coverage.csv"
if coverage_file.exists():
    cv = pd.read_csv(coverage_file)
    lines += [r"\begin{table}[t]", r"\centering\small", r"\resizebox{\columnwidth}{!}{%",
              r"\begin{tabular}{rlrrr}", r"\toprule", r"Study & Method & Path macro & Cells covered & Requests \\", r"\midrule"]
    for reg, k, name in [(15, "steer", "Retrieval steering"), (15, "w4_renderer", "Full path + renderer"),
                         (15, "path_r2", "Full path + masked renderer"), (15, "method", "Constraints + renderer"),
                         (17, "rule", "Keyword rules"), (17, "small", "Qwen 3.5 9B"), (17, "gpt", "GPT"), (17, "claude", "Claude")]:
        row = cv[(cv.registration == reg) & (cv.kind == k)].iloc[0]
        lines.append(f"{reg} & {name} & {f(row.macro_path_success * 100, 1)} & {int(row.n_covered_cells)}/{int(row.n_absent_cells)} & {int(row.requests_with_any_solution)}/24" + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}}",
              r"\caption{Descriptive reaggregation of cached paths. Path macro (\%) averages generated-path success within absent cells over checklist writers. "
              r"Cells covered counts distinct request--stock--checklist cells with at least one success among four starts. Requests counts requests with any such success. "
              r"Constraints uses the masked renderer, while Full path + renderer uses the earlier one. "
              r"Each study has 21 requests with at least one absent cell out of 24. Coverage and path success are different quantities: the 9B model covers "
              r"more cells than rules but succeeds less often within absent cells. These are not new confirmatory tests.}",
              r"\label{tab:coverage}", r"\end{table}", ""]
    ur = pd.read_csv(R / "final_checks" / "final_checks_runs.csv")
    ur = ur[ur.kind == "method"]
    lines += [r"\begin{table}[t]", r"\centering\small", r"\resizebox{\columnwidth}{!}{%", r"\begin{tabular}{lrrr}", r"\toprule",
              r"Requests & Unfilled / paths & \% & TWAP q95 \\", r"\midrule"]
    groups = [("Dormant, gemma812", ur[ur.request == "gemma812"]), ("Dormant, gemma710", ur[ur.request == "gemma710"]),
              ("Other 22 requests", ur[~ur.request.isin(["gemma812", "gemma710"])]), ("All 24 requests", ur)]
    for name, g in groups:
        lines.append(f"{name} & {int(g.unfilled.sum())}/{len(g)} & {f(g.unfilled.mean() * 100, 2)} & {f(g.twap.quantile(.95))}" + r" \\")
    lines += [r"\bottomrule", r"\end{tabular}}",
              r"\caption{Exploratory request-conditioned diagnostic of the fifteenth registration's method paths. The two requests with the most nonfills "
              r"explicitly ask for almost no trading throughout the minute. They account for 39 of 42 nonfills. The remaining 22 requests have 3/528 nonfills. "
              r"This post hoc decomposition cannot identify model error separately from requested inactivity. TWAP units and simplified fill rules are as in "
              r"Table~\ref{tab:usecase2}. Unconditional real minutes are not matched to these requested scenarios.}",
              r"\label{tab:usecase_dormancy}", r"\end{table}", ""]

# 그림: 에이전트 단계별 (발굴 구간 30개)
fl = R / "agent" / "agent_summary.csv"
if fl.exists():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    lad = pd.read_csv(fl).set_index(["method", "model"])
    steps = [("A1", "Write\\neach"), ("plain5", "Five\\nat once"), ("ref5", "+ summary\\nstatistics"), ("nosim", "+ checking\\nloop")]
    fig, ax = plt.subplots(figsize=(3.2, 2.2))
    for m, name, col, mk in (("gpt", "GPT", "#2a78d6", "o"), ("claude", "Claude", "#eb6834", "s")):
        ys = [lad.loc[(k, m), "fair"] for k, _ in steps]
        mv = [lad.loc[(k, m), "move_ratio"] for k, _ in steps]
        ax.plot(range(4), ys, color=col, marker=mk, lw=1.4, label=name)
        for x, y, r in zip(range(4), ys, mv):
            ax.annotate(f"{r:.2f}", (x, y), xytext=(4, 3 if m == "gpt" else -9), textcoords="offset points", fontsize=6, color=col)
    knn = lad.loc[("kNN-5", "-"), "fair"]
    ax.axhline(knn, color="#1baf7a", lw=1, ls="--")
    ax.text(3.05, knn + 0.05, "$k$NN-5", fontsize=6.5, color="#1baf7a", ha="right", va="bottom")
    ax.set_xticks(range(4))
    ax.set_xticklabels([n.replace("\\n", "\n") for _, n in steps], fontsize=6.5)
    ax.set_ylabel("Fair CRPS (ticks)")
    ax.grid(axis="y", color="#e6e5df", linewidth=0.6)
    ax.legend(fontsize=6.5, frameon=False, loc="upper right")
    fig.tight_layout()
    fig.savefig(Path(__file__).with_name("fig_ladder.pdf"))

# 표마다 나눠서 본문 표는 tables.tex, 부록 표는 tables_appendix.tex 로
import re as _re
APPENDIX = ("tab:forecast", "tab:coupling", "tab:final_random", "tab:writer_sensitivity", "tab:coverage", "tab:usecase_dormancy", "tab:main", "tab:prereg", "tab:control", "tab:steer", "tab:heldout", "tab:panel", "tab:usecase", "tab:realism", "tab:ablate", "tab:prereg2", "tab:standard", "tab:scenario9", "tab:prereg3", "tab:robust", "tab:agree", "tab:matched", "tab:scenario", "tab:checks", "tab:example", "tab:usecase2")
blocks = _re.findall(r"\\begin\{table\*?\}.*?\\end\{table\*?\}", "\n".join(lines), _re.S)
blocks = [b for b in blocks if not any(f"\\label{{{x}}}" in b for x in ("tab:usecase", "tab:realism", "tab:ablate"))]   # 본문에서 쓰지 않는 옛 탐색 표
main_tex = [b for b in blocks if not any(f"\\label{{{x}}}" in b for x in APPENDIX)]
# The PDF retains evidence needed for the final claims, not the full development diary.
# All per-study CSVs, registrations and source calculations remain in the code archive.
APPENDIX_ORDER = ("tab:coupling", "tab:prereg3", "tab:final_random", "tab:checks", "tab:writer_sensitivity", "tab:coverage",
                  "tab:usecase2", "tab:main", "tab:forecast")
app_by_label = {_re.search(r"\\label\{([^}]+)\}", b).group(1): b for b in blocks if any(f"\\label{{{x}}}" in b for x in APPENDIX)}
app_tex = [app_by_label[label] for label in APPENDIX_ORDER if label in app_by_label]


def caption(block, text):
    begin, end = block.index(r"\caption{"), block.index(r"\label{")
    return block[:begin] + r"\caption{" + text + "}\n" + block[end:]


for idx, block in enumerate(app_tex):
    if r"\label{tab:main}" in block:
        keep = {"Method", "Retrieval ($k$NN-5)", "Uniform choice (10)", "GPT write A0", "GPT write A1", "GPT write A3",
                "Claude write A0", "Claude write A1", "Claude write A3"}
        block = "\n".join(line for line in block.splitlines()
                          if not (line.endswith(r"\\") and " & " in line and line.split(" & ", 1)[0] not in keep))
        block = caption(block, r"Selected prompt variants on the initial 60 test starts (NVDA and MSFT), not the final scenario pipeline. "
                        r"A0: current book only. A1: real past thirty seconds. A3: A1 plus three retrieved continuations. "
                        r"Retrieval examples raise GPT's movement ratio to 0.57, so the static-output result is prompt-dependent. "
                        r"Valid: basic book-rule validity (\%). Move and Risk: generated over realized mean and 95th-percentile absolute ten-second move. "
                        r"Uniform choice gives equal weight to ten retrieved real continuations. CRPS is in ticks. Complete comparisons remain in the code archive.")
    elif r"\label{tab:forecast}" in block:
        block = caption(block, r"Eighth registration: 299 of 300 test starts where the GPT agent returned paths. Move: generated over realized "
                        r"absolute ten-second mid-price change. CRPS (ticks) scores five paths as a set or as random draws (fair). "
                        r"Queue-reactive calibration uses library days. Against the neighbor-quantile sampler, the registered set-CRPS difference "
                        r"is +0.05 ticks [$-$0.00, 0.09] for GPT ($p_{\mathrm{Holm}}=0.105$) and +0.01 [−0.01, 0.04] for Claude "
                        r"($p_{\mathrm{Holm}}=0.480$), neither detected. A positive difference means larger agent error. "
                        r"Intervals are unadjusted. The Claude contrast uses all 300 of its starts (movement ratio 0.90), whereas the means above use the common 299.")
        block = block.replace("[−0.01", "[$-$0.01")
    elif r"\label{tab:prereg3}" in block:
        block = "\n".join(line for line in block.splitlines() if not _re.match(r"(?:12|13|14) & ", line))
        block = caption(block, r"All registered tests of studies 15 to 18, including null and adverse results. "
                        r"F1: pooled absent-cell path success, constraints minus steering. F2--F4: local, minute and content AUC, "
                        r"constraints minus full-path renderer. F5--F7: the same AUC differences versus steering. F8: pooled path success "
                        r"minus full-path renderer. G1--G3: AUC, larger minus original renderer. G4--G6: larger renderer minus steering "
                        r"(grouped folds and request/start bootstrap for all G1--G6). G7: pooled path success, larger minus original renderer. H1--H3: pooled path success, "
                        r"GPT, Claude and 9B minus rules. H4--H6: corresponding checklist-item differences. J1--J2: items met after "
                        r"two revisions minus first answer, GPT and Claude. J3--J4: corresponding pooled path-success differences. "
                        r"F8 and G7 use a five-percentage-point non-inferiority margin (lower bound $>-0.05$). "
                        r"Positive AUC differences mean easier detection. Other verdicts use Holm correction within the original registration, not a new correction over this shortened table. "
                        r"Intervals are unadjusted. Estimates are differences in proportions or AUC, rounded to two decimals.")
    elif r"\label{tab:final_random}" in block:
        registered_auc = pd.read_csv(R / "final_test" / "final_summary.csv").set_index("kind")
        rows = [r"\begin{table}[t]", r"\centering\small", r"\resizebox{\columnwidth}{!}{%", r"\begin{tabular}{lccc}", r"\toprule",
                r"Method & Local & Minute & Content \\", r"\midrule"]
        for k, name in ROWSF2:
            row = registered_auc.loc[k]
            rows.append(f"{name} & {f(row['auc_local'])} & {f(row['auc_minute'])} & {f(row['auc_content'])}" + r" \\")
        rows += [r"\bottomrule", r"\end{tabular}}", r"\caption{Original random-fold discriminator AUCs from the fifteenth registration "
                 r"(576 paths per method). This is the source of registered F2--F7, not the exploratory start-grouped AUCs in the main table. "
                 r"Lower means harder to distinguish. Each method's discriminator uses the same path count. Twenty-four paths share each start "
                 r"across random folds. Grouped controls are reported separately. Success rates are omitted here because the main table already reports them.}",
                 r"\label{tab:final_random}", r"\end{table}"]
        block = "\n".join(rows)
    elif r"\label{tab:usecase2}" in block:
        execution = pd.read_csv(R / "final_checks" / "final_checks_runs.csv")
        rates = pd.read_csv(R / "final_checks" / "final_checks_novelty.csv").set_index("kind")
        actual = pd.read_csv(R / "usecase2" / "usecase2_summary.csv", index_col=0).loc["real"]
        rows = [r"\begin{table}[t]", r"\centering\small", r"\resizebox{\columnwidth}{!}{%", r"\begin{tabular}{lrr}", r"\toprule",
                r"Paths / requested subset & TWAP q95 & Unfilled \\", r"\midrule"]
        baseline_rows = [("Real test minutes", actual.twap_q95, actual.unfilled)]
        for k, name in (("steer", "Retrieval steering"), ("w4_renderer", "Full path + renderer"), ("method", "Constraints + renderer")):
            baseline_rows.append((name, rates.loc[k, "twap_q95"], rates.loc[k, "unfilled"]))
        for name, twap, unfilled in baseline_rows:
            rows.append(f"{name} & {f(twap)} & {f(unfilled * 100, 1)}\\%" + r" \\")
        rows += [r"\midrule", r"\multicolumn{3}{l}{Constraints method, by request (post hoc)} \\"]
        paths = execution[execution.kind == "method"]
        for name, g in (("Dormant, gemma812", paths[paths.request == "gemma812"]), ("Dormant, gemma710", paths[paths.request == "gemma710"]),
                        ("Other 22 requests", paths[~paths.request.isin(["gemma812", "gemma710"]) ])):
            rows.append(f"{name} & {f(g.twap.quantile(.95))} & {int(g.unfilled.sum())}/{len(g)} ({f(g.unfilled.mean() * 100, 2)}\\%)" + r" \\")
        rows += [r"\bottomrule", r"\end{tabular}}", r"\caption{Exploratory execution diagnostics for study 15 (576 generated paths per method). "
                 r"TWAP q95: 95th-percentile loss from selling one unit per second at the bid, in typical ten-second-move units. Unfilled: a one-unit "
                 r"passive sell not filled within sixty seconds. Queue position and market impact are ignored. The two dormant requests account for "
                 r"39 of the method's 42 nonfills. Other requests have 3/528. This post hoc concentration does not establish causation. "
                 r"Real minutes are unconditional, so neither metric establishes calibration to the requested scenarios. Constraints uses the masked renderer, "
                 r"while Full path + renderer uses the earlier one.}",
                 r"\label{tab:usecase2}", r"\label{tab:usecase_dormancy}", r"\end{table}"]
        block = "\n".join(rows)
    elif r"\label{tab:checks}" in block:
        block = block.replace("Written path, renderer", "Full path + renderer").replace("Written path, masked renderer", "Full path + masked renderer").replace("Steering path, masked renderer", "Steering path + masked renderer").replace("Constraints, masked renderer", "Constraints + renderer").replace("Novel solutions only", "Absent successes only").replace("Novel solutions:", "Absent successes:")
    app_tex[idx] = block.replace(r"\begin{table}[t]", r"\begin{table}[!htbp]")
main_tex = [b.replace(r"\centering\small", r"\centering\small\setlength{\tabcolsep}{2.5pt}") for b in main_tex]
app_tex = [b.replace(r"\centering\small", r"\centering\small\setlength{\tabcolsep}{2.5pt}") for b in app_tex]
out.write_text("\n\n".join(main_tex) + "\n")
out.with_name("tables_appendix.tex").write_text("\n\n".join(app_tex) + "\n")
print(out, len(main_tex), len(app_tex))

# ---- 그림 1: 움직임 크기 비율 대 10초 CRPS. 색 = 역할 (쓰기·고르기·데이터 기준선), 모양 = 모델.
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROLE = {"write": ("#2a78d6", "Write numbers"), "choose": ("#eb6834", "Choose real continuations"),
        "data": ("#1baf7a", "Data baseline"), "hold": ("#8a8a85", "Persistence")}
SHAPE = {"gpt": "o", "claude": "s", None: "D"}
LABEL = {"A0": "A0", "A1": "A1", "A2": "A2", "A3": "A3", "select": "outcome", "context": "context"}
plt.rcParams.update({"font.family": "serif", "font.size": 8, "axes.spines.top": False, "axes.spines.right": False})
fig, ax = plt.subplots(figsize=(3.2, 2.4))
for method, _ in ROWS:
    s = scale[scale["method"] == method]
    c, _, _ = crps_of(method)
    if s.empty or c is None:
        continue
    model, _, kind = method.partition("/")
    if method == "persistence":
        role, model, tag = "hold", None, "Persistence"
    elif method in ("uniform", "retrieval/A1"):
        role, model, tag = "data", None, "kNN-5" if method == "retrieval/A1" else "uniform"
    else:
        role, tag = ("write" if kind.startswith("A") else "choose"), LABEL[kind]
    ax.scatter(s["ratio"].iloc[0], c, s=26, marker=SHAPE[model], color=ROLE[role][0], edgecolor="white", linewidth=0.8, zorder=3)
    if role in ("data", "hold") or kind == "A1" or (kind == "A3" and model == "gpt"):
        dy = -9 if model == "claude" else 3
        ax.annotate(tag, (s["ratio"].iloc[0], c), xytext=(4, dy), textcoords="offset points", fontsize=6.5, color="#55554f")
ax.axvline(1.0, color="#c3c2b7", linewidth=1, zorder=1)
ax.text(0.99, ax.get_ylim()[1], "real", ha="right", va="top", fontsize=6.5, color="#55554f")
ax.set_xlabel("Movement ratio (generated / real)")
ax.set_ylabel("CRPS of 10 s mid change (ticks)")
ax.grid(axis="y", color="#e6e5df", linewidth=0.6)
from matplotlib.lines import Line2D
handles = [Line2D([], [], marker="o", linestyle="", color=ROLE[k][0], label=ROLE[k][1]) for k in ROLE]
handles += [Line2D([], [], marker=SHAPE[m], linestyle="", color="#55554f", label=n) for m, n in MODELS.items()]
ax.legend(handles=handles, fontsize=6, frameon=False, loc="upper right", bbox_to_anchor=(1.0, 0.92))
fig.tight_layout()
fig.savefig(Path(__file__).with_name("fig_move_crps.pdf"))

# ---- 그림 2: 60초 이어 쓰기. 시간에 따른 10초 단위 CRPS (중간가 변화).
b = read("b_scores")
if not b.empty:
    fig, ax = plt.subplots(figsize=(3.2, 2.2))
    style = {"gpt": ("#2a78d6", "o", "GPT write"), "claude": ("#2a78d6", "s", "Claude write"),
             "retrieval": ("#1baf7a", "D", "kNN rollout")}
    # 모든 방법에 공통인 실제 결과의 흔들림을 빼려고 상태 유지 대비 차이로 그린다
    base = b[(b["method"] == "persistence") & (b["var"] == "mid")].groupby("h")["mean"].mean()
    ax.axhline(0, color="#8a8a85", linewidth=1)
    ax.text(60, 0.05, "persistence", ha="right", va="bottom", fontsize=6.5, color="#55554f")
    for method, (color, marker, name) in style.items():
        r = b[(b["method"] == method) & (b["var"] == "mid")].groupby("h")["mean"].mean()
        if len(r):
            ax.plot(r.index, (r - base).values, color=color, marker=marker, markersize=4, linewidth=1.6,
                    linestyle="--" if method == "claude" else "-", label=name)
    ax.set_xlabel("Seconds simulated")
    ax.set_ylabel("CRPS minus persistence (ticks)")
    ax.grid(axis="y", color="#e6e5df", linewidth=0.6)
    ax.legend(fontsize=6, frameon=False)
    fig.tight_layout()
    fig.savefig(Path(__file__).with_name("fig_rollout.pdf"))

# ---- 그림: 과거에 없던 시나리오 예시 (열한 번째 등록 칸 하나). 작성자·질감·조종 경로와 가장 가까운 실제 1분의 중간가.
try:
    import json as _json
    import numpy as _np
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from llm_lob import config as _C, heldout as _H, novelty as _N, steer as _S, texture as _T, writer as _X, writer_test as _WT
    REQ, SYM, T0 = "gemma506", "NVDA", 13457
    reqs = _WT.requests()
    i = [k for k, sc in enumerate(reqs) if sc[0] == REQ][0]
    s = [x for x in _WT.starts(SYM) if x.t0 == T0][0]
    path = [_json.loads(l)["path"] for l in (_WT.OUT / "episodes_writer.jsonl").read_text().splitlines()
            if _json.loads(l)["request"] == REQ and _json.loads(l)["symbol"] == SYM and _json.loads(l)["t0"] == T0][0]
    pw = _X.to_frame(s, path)[0]
    pt = _T.apply(s, pw, _np.random.default_rng([_C.SEED, 95, i, _C.SYMBOLS.index(SYM), T0, 1]))
    tg = _S.parse(_WT.raw()[f"steer|gpt|{SYM}|{REQ}"]["response"])[0]
    ps = _H.frame(s, _S.generate(s, tg, _np.random.default_rng([_C.SEED, 92, i, _C.SYMBOLS.index(SYM), T0, 0])))
    R_, keys = _N.real_features(SYM)
    u = _H.ref(SYM)
    sd = R_.std(0) + 1e-9
    q = _N.seg_features(pw["mid"], pw["spread"], pw["depth"], pw["buy"], pw["sell"], u)
    k = int(_np.argmin((((R_ - q) / sd) ** 2).sum(1)))
    d_, t_ = keys[k]
    arr = _N.arrays(SYM, d_)
    real_mid = arr["mid"][t_:t_ + 61]
    fig, ax = plt.subplots(figsize=(3.2, 2.5))
    sec = _np.arange(61)
    for m, name, col, ls in ((pw["mid"], "Agent writer", "#2a78d6", "-"), (pt["mid"], "Writer + texture", "#eb6834", "-"),
                             (ps["mid"], "Retrieval steering", "#1baf7a", "-"), (real_mid, "Nearest real minute", "#8a8a85", "--")):
        ax.plot(sec, (m - m[0]) / u["move"], color=col, lw=1.4, ls=ls, label=name)
    ax.axvline(20, color="#c3c2b7", lw=0.8)
    ax.set_xlabel("Seconds")
    ax.set_ylabel("Mid change (typical 10 s moves)")
    ax.grid(color="#e6e5df", linewidth=0.6)
    ax.legend(fontsize=6, frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.28), ncol=2)
    fig.tight_layout()
    fig.savefig(Path(__file__).with_name("fig_example.pdf"))
    print("example figure", d_, t_)
except Exception as error:                       # 예시 그림은 보조라 실패해도 표는 만든다
    print("example figure skipped:", repr(error)[:200])

# ---- 최종 방법: 실제 첫 요청과 저장된 조건을 보여주는 과정 그림.
from matplotlib.patches import FancyBboxPatch
import json as _json

_requests = _json.loads((Path(__file__).resolve().parents[2] / "llm_lob/requests_test8.json").read_text())
_example = _json.loads((R / "constraint_test/constraints_gpt.jsonl").read_text().splitlines()[0])
assert _example["request"] == _requests[0]["id"]
_constraints = _json.loads(_example["response"])["constraints"]
_examples = [_constraints[i] for i in (0, 4, 10)]
_values = [f"{c['start']}-{c['end']} s: {c['value']:g}" for c in _examples]
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 7.5, "pdf.fonttype": 42, "svg.fonttype": "none"})
fig, ax = plt.subplots(figsize=(6.3, 1.85))
fig.subplots_adjust(left=0.005, right=0.995, bottom=0.025, top=0.99)
ax.set(xlim=(0, 100), ylim=(0, 28))
ax.axis("off")
boxes = [(0.5, 19, "1  Request + book", "High-volume burst,\nprice bleeds lower,\nthen dormant market\nBook + real ranges", "#f4f4f4"),
         (22.5, 24, "2  LLM constraints", f"Buy volume {_values[0]}\n  (x typical volume)\nMid change 10-50 s:\n  {_examples[1]['value']:g} ticks per 10 s block\nTrade share {_values[2]}\nUnspecified items: masked", "#e5eff9"),
         (49.5, 16.5, "3  Renderer", "Real-data model\nConditions + mask\nGuidance 2\nFill unspecified\nvalues", "#e5eff9"),
         (69, 15, "4  Select", "64 candidates\nSmallest distance\non specified items", "#e5eff9"),
         (87, 12.5, "5  Output", "60 s aggregate\nsnapshots\nBest quotes\nDepth + volume", "#f4f4f4")]
for x, w, title, body, fill in boxes:
    ax.add_patch(FancyBboxPatch((x, 8), w, 17.5, boxstyle="round,pad=0.18,rounding_size=0.6", facecolor=fill, edgecolor="#0f4d92" if 22 < x < 85 else "#777777", linewidth=0.8))
    ax.text(x + w / 2, 23.7, title, ha="center", va="center", fontsize=7.1, weight="bold")
    ax.text(x + w / 2, 20.5, body, ha="center", va="top", fontsize=7.0, linespacing=1.25)
for left, right in zip(boxes, boxes[1:]):
    ax.annotate("", xy=(right[0] - 0.3, 17.5), xytext=(left[0] + left[1] + 0.3, 17.5), arrowprops={"arrowstyle": "-|>", "color": "#0f4d92", "lw": 1.0})
ax.text(1, 3.3, "Training: real seconds with randomly masked summaries", fontsize=6.5, va="center", color="#555555")
ax.annotate("", xy=(57.5, 7.8), xytext=(42, 3.3), arrowprops={"arrowstyle": "-|>", "color": "#777777", "lw": 0.8, "linestyle": "--"})
ax.text(63, 2.5, "Evaluation only: checklists + discriminators", fontsize=6.3, va="center", color="#555555")
ax.annotate("", xy=(90, 4.2), xytext=(93, 7.8), arrowprops={"arrowstyle": "-|>", "color": "#777777", "lw": 0.8})
fig.savefig(Path(__file__).with_name("fig_pipeline.pdf"))
plt.close(fig)

# ---- Final renderer output for the same first request shown in the pipeline.
example_csv = R / "constraint_test" / "example_path.csv"
if example_csv.exists():
    ex = pd.read_csv(example_csv)
    fig, axes = plt.subplots(2, 1, figsize=(3.3, 2.25), sharex=True)
    for kind, label, color, ls in (("generated", "Constraint + renderer", "#0F4D92", "-"), ("observed", "Observed continuation", "#767676", "--")):
        part = ex[ex.kind == kind]
        axes[0].plot([0] + part.second.tolist(), [0] + part.mid_ticks.tolist(), color=color, ls=ls, lw=1.0, label=label)
        axes[1].plot(part.second, part.buy + part.sell, color=color, ls=ls, lw=0.9)
    axes[0].set_ylabel("Mid change (ticks)", fontsize=7)
    axes[0].legend(fontsize=6, frameon=False, loc="upper left", ncol=1)
    axes[1].set_ylabel("Trade volume\n(shares / second)", fontsize=7)
    axes[1].set_xlabel("Seconds", fontsize=7)
    for ax in axes:
        ax.tick_params(labelsize=6.5)
        ax.grid(axis="y", color="#e5e5e5", lw=0.5)
    axes[1].set_xlim(0, 60)
    fig.tight_layout(pad=0.4)
    fig.savefig(Path(__file__).with_name("fig_rendered_example.pdf"))
    plt.close(fig)
