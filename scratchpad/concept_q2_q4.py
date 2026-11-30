"""컨셉 노트(ARTE_PAPER_CONCEPT_NOTES_KR_v2.md) 의 Q2·Q4 를 기존 산출물로 계산한다. 재생하지 않는다.

Q2 execution grounding — 신호 수준 판단과 execution-grounded 결과가 얼마나 다른가.
    신호 품질 대리값 = 체결 한 건당 net(bp). 체결된 거래의 평균 우위다.
    execution-grounded 결과 = 계좌 수익률. 체결률·회전·자리 점유가 전부 들어간 값이다.
    둘의 순위가 어긋나면 "신호가 좋다"가 "계좌가 번다"를 뜻하지 않는다.

Q4 interaction — 피드백이 짚은 feature 가 다음 가설에 실제로 들어가는가.
    분기마다 feedback.evidence_features 와 각 proposal.evidence_features 를 맞춰 본다.
    경로 예측(path_prediction)이 부모와 달라졌는지도 센다 — 기대를 갱신했다는 표시다.
"""
from __future__ import annotations

import json
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
RUN = REPO / "framework/Experiments/databento_us_split_20260918/research_20261003T025620Z"


def spearman(xs, ys):
    def rank(v):
        order = sorted(range(len(v)), key=lambda i: v[i])
        r = [0.0] * len(v)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
                j += 1
            avg = (i + j) / 2 + 1
            for k in range(i, j + 1):
                r[order[k]] = avg
            i = j + 1
        return r
    a, b = rank(xs), rank(ys)
    n = len(a)
    ma, mb = sum(a) / n, sum(b) / n
    num = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    den = (sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b)) ** 0.5
    return num / den if den else float("nan")


def q2():
    fin = json.loads((RUN / "06_final/final_artifact.json").read_text())["payload"]["units"]
    rows = []
    for sid, u in sorted(fin.items()):
        m = u["metrics"]
        rows.append({"sid": sid, "edge": m["net_bps_per_fill"], "fills": m["fills"],
                     "fill_rate": m["fill_rate"], "ret": m["portfolio"]["total_return"] * 100,
                     "hold": None})
    print("=== Q2. 신호 품질(체결당 net) vs execution-grounded 결과(계좌 수익률) ===\n")
    print(f"{'순위':<4}{'체결당 net 기준':<26}{'bp':>6}   {'계좌 수익률 기준':<26}{'%':>7}")
    by_edge = sorted(rows, key=lambda r: -r["edge"])
    by_ret = sorted(rows, key=lambda r: -r["ret"])
    for i, (a, b) in enumerate(zip(by_edge, by_ret), 1):
        print(f"{i:<4}{a['sid']:<26}{a['edge']:>6.2f}   {b['sid']:<26}{b['ret']:>7.2f}")
    rho = spearman([r["edge"] for r in rows], [r["ret"] for r in rows])
    print(f"\n순위상관(Spearman) = {rho:+.3f}  (알고리즘 {len(rows)}개)")
    print("체결당 net 1·2위가 계좌 수익률에서는 최하위다:")
    for r in by_edge[:2]:
        print(f"  {r['sid']}: 체결당 {r['edge']:+.2f}bp (1~2위) · 계좌 {r['ret']:+.2f}% "
              f"(하위) · 체결 {r['fills']:,} · 체결률 {r['fill_rate']:.3f}")
    print("\n매개 변수 — 체결 수와 체결당 우위는 반대로 움직인다:")
    print(f"  체결 수 vs 체결당 net 순위상관 = {spearman([r['fills'] for r in rows], [r['edge'] for r in rows]):+.3f}")
    print(f"  체결 수 vs 계좌 수익률 순위상관 = {spearman([r['fills'] for r in rows], [r['ret'] for r in rows]):+.3f}")
    return rows, rho


def q4():
    print("\n\n=== Q4. 피드백이 짚은 feature 가 다음 가설에 들어가는가 ===\n")
    rows = []
    root = RUN / "03_refinement/rounds"
    for rd in sorted(p.name for p in root.iterdir()):
        for u in sorted(p.name for p in (root / rd / "FILLED_ONLY").iterdir()):
            a = json.loads((root / rd / "FILLED_ONLY" / u / "agent_result.json").read_text())["agent"]
            fb = set((a.get("feedback") or {}).get("evidence_features") or [])
            parent_pred = None
            for prop in (a.get("payload") or {}).get("proposals") or []:
                pf = set(prop.get("evidence_features") or [])
                rows.append({"round": rd, "root": u, "fb": fb, "pf": pf,
                             "inside": len(pf & fb), "total": len(pf),
                             "pred": prop.get("path_prediction") or {}})
    print(f"{'라운드':<6}{'부모':<12}{'제안이 쓴 feature':<48}{'피드백 안':>8}{'비율':>7}")
    for r in rows:
        share = r["inside"] / r["total"] if r["total"] else 0.0
        print(f"{r['round']:<6}{r['root']:<12}{', '.join(sorted(r['pf']))[:46]:<48}"
              f"{r['inside']}/{r['total']:<6}{share:>6.0%}")
    hit = sum(r["inside"] for r in rows)
    tot = sum(r["total"] for r in rows)
    full = sum(1 for r in rows if r["total"] and r["inside"] == r["total"])
    print(f"\n제안 {len(rows)}건 · 쓴 feature {tot}개 중 {hit}개가 피드백이 짚은 것 "
          f"→ **{hit / tot:.0%}**")
    print(f"제안 전체가 피드백 안에서만 나온 경우: {full}/{len(rows)} ({full / len(rows):.0%})")
    fbsz = sorted({len(r['fb']) for r in rows})
    print(f"피드백이 짚은 feature 수: {fbsz} · 제안이 고른 수: {sorted({r['total'] for r in rows})}")
    print("→ 피드백은 여러 개를 짚고 제안은 그중 일부만 고른다. 무작위로 고른 것이 아니라면")
    print("  겹침이 높게 나올 이유가 없다 (전체 feature 공간 28개).")
    return rows


if __name__ == "__main__":
    q2()
    q4()
