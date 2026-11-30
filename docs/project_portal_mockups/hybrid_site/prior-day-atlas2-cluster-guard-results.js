"use strict";

const DATA_URL = document.body.dataset.reportUrl;
const integer = new Intl.NumberFormat("ko-KR");
const decimal = new Intl.NumberFormat("ko-KR", {maximumFractionDigits: 2});
const esc = (value) => String(value ?? "").replace(/[&<>"]/g, (char) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[char]));
const signed = (value, digits = 2) => `${Number(value) > 0 ? "+" : ""}${Number(value).toLocaleString("ko-KR", {maximumFractionDigits: digits})}`;
const verdictClass = (value) => value === "PROFITABLE" ? "positive" : "negative";

function metric(label, value, note) {
  return `<article class="hero-metric"><span>${esc(label)}</span><strong>${esc(value)}</strong><small>${esc(note)}</small></article>`;
}

function render(data) {
  const overall = data.overall;
  const base = overall.baseline;
  const guard = overall.cluster_guard;
  document.querySelector("#heroMetrics").innerHTML = [
    metric("guard 양수", `${guard.positive_packages}/63`, `목표 ${data.target.authoritative_majority_target}/63`),
    metric("같은 날짜 baseline", `${base.positive_packages}/63`, "guard 없는 paired arm"),
    metric("합산 net 차이", `${signed(overall.delta_guard_minus_baseline.sum_queue_net_bps)} bps`, "package 관측 합산"),
    metric("시도 유지율", `${(overall.attempt_retention * 100).toFixed(1)}%`, `${integer.format(base.attempts)} → ${integer.format(guard.attempts)}`),
  ].join("");
  document.querySelector("#headlineAnswer").textContent = `${data.headline}. 같은 비교 날짜의 baseline ${base.positive_packages}/63에서 guard ${guard.positive_packages}/63으로 바뀌었고, 비양수→양수 전환은 ${overall.nonpositive_to_positive}개, 양수→비양수 전환은 ${overall.positive_to_nonpositive}개입니다.`;

  const selections = data.contract.cluster_selections;
  document.querySelector("#contractGrid").innerHTML = [
    ["변경", "진입 조건 하나", "MK02·MK07만 종목군별 predicate 추가"],
    ["ABSTAIN", "MK05 identity", "strict 후보가 없어 baseline 그대로 유지"],
    ["날짜", data.contract.oos_dates.join(" · "), "선택 후 한 번 개봉한 고정 블록"],
    ["백분위", data.contract.reference_policy, "같은 날·미래 참조 금지"],
    ["불변", "exit · cost · queue", "arm 간 청산과 실행 범위 동일"],
  ].map(([tag,title,body]) => `<article class="contract-card"><span>${esc(tag)}</span><strong>${esc(title)}</strong><p>${esc(body)}</p></article>`).join("");

  document.querySelector("#clusterGrid").innerHTML = Object.entries(data.clusters).map(([key,row]) => {
    const predicate = row.selection.predicate ? row.selection.predicate.join(" ") : "ABSTAIN · baseline identity";
    return `<article class="feature-card"><header><b>${esc(key)}</b><span>${integer.format(row.packages)} packages</span></header><h3>${esc(predicate)}</h3><span class="guard-chip">양수 ${row.baseline.positive_packages} → ${row.cluster_guard.positive_packages}</span><div class="period-deltas"><span>net ${signed(row.delta_guard_minus_baseline.sum_queue_net_bps)} bps</span><span>시도 ${(row.attempt_retention*100).toFixed(1)}%</span><span>개선 ${row.packages_improved_net}</span><span>악화 ${row.packages_worsened_net}</span></div><p>${row.abstained_packages ? `ABSTAIN ${row.abstained_packages}개를 양·음 결과 모두 그대로 보존했습니다.` : `비양수→양수 ${row.nonpositive_to_positive}개, 양수→비양수 ${row.positive_to_nonpositive}개입니다.`}</p></article>`;
  }).join("");

  const t = overall.tradeoff;
  const tradeoffs = [
    ["제거한 baseline 시도", integer.format(t.removed_attempts), `체결 ${integer.format(t.removed_fills)}건`],
    ["피한 손실", `${decimal.format(t.avoided_loss_bps)} bps`, "제거 시도의 음수 net 절댓값"],
    ["포기한 수익", `${decimal.format(t.sacrificed_profit_bps)} bps`, "제거 시도의 양수 net"],
    ["대체 시도", integer.format(t.added_replacement_attempts), `체결 ${integer.format(t.added_replacement_fills)}건`],
    ["대체 수익 / 손실", `${decimal.format(t.added_replacement_profit_bps)} / ${decimal.format(t.added_replacement_loss_bps)} bps`, "retry schedule로 새로 생긴 시도"],
    ["재조정된 arm 차이", `${signed(t.reconciled_delta_bps)} bps`, "모든 구성요소 합 = 실제 net 차이"],
  ];
  document.querySelector("#tradeoffGrid").innerHTML = tradeoffs.map(([title,value,note]) => `<article class="forward-card"><header><b>${esc(title)}</b></header><div class="forward-metrics"><div><span>value</span><strong>${esc(value)}</strong></div></div><p>${esc(note)}</p></article>`).join("");

  document.querySelector("#packageRows").innerHTML = data.packages.map((row) => {
    const b = row.baseline.summary, g = row.cluster_guard.summary;
    return `<tr><td class="hash">${esc(row.package_uid)}</td><td>${esc(row.cluster_key)}</td><td>${row.guard_abstained ? "ABSTAIN" : esc(row.guard_predicate.join(" "))}</td><td class="${verdictClass(row.baseline_verdict)}">${esc(row.baseline_verdict)}<br>${signed(b.sum_queue_net_bps)}bps</td><td class="${verdictClass(row.guard_verdict)}">${esc(row.guard_verdict)}<br>${signed(g.sum_queue_net_bps)}bps</td><td class="${Number(row.delta_guard_minus_baseline.sum_queue_net_bps)>=0?'positive':'negative'}">${signed(row.delta_guard_minus_baseline.sum_queue_net_bps)}bps</td><td>${integer.format(b.attempts)} → ${integer.format(g.attempts)}</td><td>${b.attempts ? (g.attempts/b.attempts*100).toFixed(1) : "0.0"}%</td><td>${b.positive_dates} → ${g.positive_dates}</td></tr>`;
  }).join("");

  const steps = [
    ["01","진단","2026-04-17까지 노출 근거만 사용"],
    ["02","종목군 분할","MK02·MK05·MK07 별도 후보"],
    ["03","Agent 감사","read-only, evidence paths 검증"],
    ["04","봉인","feature·방향·q·hash 고정"],
    ["05","한 번 개봉","2026-04-20~24 paired replay"],
    ["06","중단","같은 날짜에서 재선택 금지"],
  ];
  document.querySelector("#methodSteps").innerHTML = steps.map(([n,title,body]) => `<article class="method-step"><span>${n}</span><strong>${esc(title)}</strong><p>${esc(body)}</p></article>`).join("");
  document.querySelector("#methodTarget").textContent = `요청 27/54를 전체 63개에 임의 축소하지 않고 과반 32/63으로 대응했습니다. 실제 guard 결과는 ${guard.positive_packages}/63입니다.`;
  document.querySelector("#methodObserved").textContent = `같은 날짜 baseline 대비 양수 패키지 ${signed(overall.delta_guard_minus_baseline.positive_packages,0)}개, 합산 queue net ${signed(overall.delta_guard_minus_baseline.sum_queue_net_bps)}bps, 시도당 평균 ${signed(overall.delta_guard_minus_baseline.mean_queue_net_bps_per_attempt,4)}bps 변화가 관측됐습니다.`;
  document.querySelector("#methodBoundary").textContent = data.boundaries.join(" ");
  document.querySelector("#sourceList").innerHTML = Object.entries(data.sources).map(([key,row]) => `<code>${esc(key)} · ${esc(row.path)} · sha256 ${esc(row.sha256)}</code>`).join("");
}

fetch(DATA_URL, {cache:"no-store"}).then((response) => { if (!response.ok) throw new Error(`HTTP ${response.status}`); return response.json(); }).then(render).catch((error) => {
  document.querySelector("#headlineAnswer").innerHTML = `<span class="error">봉인 비교가 아직 완료되지 않았습니다: ${esc(error.message)}</span>`;
});
