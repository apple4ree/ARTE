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
  const first = data.first_cycle;
  const tail = data.tail_cycle;
  const secondary = data.secondary_cycle;
  const causal = data.causal_cycle;
  const baseline = first.overall.baseline;
  const q50 = first.overall.cluster_guard;
  const tailArm = tail.overall.cluster_guard;
  const secondaryBase = secondary.overall.baseline;
  const secondaryArm = secondary.overall.cluster_guard;
  const causalBase = causal.overall.baseline;
  const causalArm = causal.overall.cluster_guard;
  const uniqueLedgers = data.causal_audit_summary.unique_guard_attempt_ledgers;
  document.querySelector("#heroMetrics").innerHTML = [
    metric("prior-day 개발 양수", `${causalArm.positive_packages}/63`, `수치 목표 ${data.target.authoritative_majority_target}/63 달성`),
    metric("고유 시도 원장", `${uniqueLedgers}개`, "62개는 독립 전략 수가 아님"),
    metric("secondary 양수", `${secondaryArm.positive_packages}/63`, "full-block-rank proxy exact 결과"),
    metric("원 baseline", `${baseline.positive_packages}/63`, data.causal_secondary_baseline_verified ? "네 사이클 연결 동일성 검증" : "검증 실패"),
  ].join("");
  document.querySelector("#headlineAnswer").textContent = `${data.headline}. 양수 관측은 원 baseline ${baseline.positive_packages}/63 → q50 ${q50.positive_packages}/63 → tail ${tailArm.positive_packages}/63 → secondary ${secondaryArm.positive_packages}/63 → prior-day replacement ${causalArm.positive_packages}/63입니다. 마지막 값은 같은 결과에 맞춘 in-sample 개발치이며 27개 고유 원장으로 겹칩니다.`;

  document.querySelector("#contractGrid").innerHTML = [
    ["공통", "baseline 63/63 동일", "패키지 hash와 7개 baseline 지표 재검증"],
    ["첫 사이클", "strict q50 / ABSTAIN", first.role],
    ["tail 사이클", "MK02·05 q10 / MK07 q20", tail.role],
    ["secondary", "spread/depth 상위 꼬리", secondary.role],
    ["prior-day", "MK02 imbalance q50 · MK07 kyle q90 · MK05 유지", causal.role],
    ["백분위", tail.contract.reference_policy, "정확 재생은 당일·미래 참조 없이 종목별 최신 이전 거래일"],
    ["불변", "exit · cost · snapshot queue", "네 사이클 모두 청산·비용·체결 모델 유지"],
  ].map(([tag,title,body]) => `<article class="contract-card"><span>${esc(tag)}</span><strong>${esc(title)}</strong><p>${esc(body)}</p></article>`).join("");

  document.querySelector("#clusterGrid").innerHTML = Object.keys(tail.clusters).map((key) => {
    const firstRow = first.clusters[key], tailRow = tail.clusters[key], secondaryRow = secondary.clusters[key], causalRow = causal.clusters[key];
    const firstPredicate = firstRow.selection.predicate ? firstRow.selection.predicate.join(" ") : "ABSTAIN";
    const tailPredicate = tailRow.selection.predicate.join(" ");
    const secondaryPredicate = secondaryRow.selection.predicate.join(" ");
    const causalPredicate = causalRow.selection.predicate ? causalRow.selection.predicate.join(" ") : "secondary byte-identical 유지";
    return `<article class="feature-card"><header><b>${esc(key)}</b><span>${integer.format(tailRow.packages)} packages</span></header><h3>${esc(causalPredicate)}</h3><span class="guard-chip">양수 ${tailRow.baseline.positive_packages} → ${firstRow.cluster_guard.positive_packages} → ${tailRow.cluster_guard.positive_packages} → ${secondaryRow.cluster_guard.positive_packages} → ${causalRow.cluster_guard.positive_packages}</span><div class="period-deltas"><span>q50 ${esc(firstPredicate)}</span><span>tail ${esc(tailPredicate)}</span><span>secondary ${esc(secondaryPredicate)}</span><span>prior-day net Δ ${signed(causalRow.delta_guard_minus_baseline.sum_queue_net_bps)}bps</span></div><p>prior-day replacement는 secondary 대비 비양수→양수 ${causalRow.nonpositive_to_positive}개, 양수→비양수 ${causalRow.positive_to_nonpositive}개입니다.</p></article>`;
  }).join("");

  const t = tail.overall.tradeoff, s = secondary.overall.tradeoff, c = causal.overall.tradeoff;
  const tradeoffs = [
    ["tail 양수 변화", `${tail.overall.baseline.positive_packages} → ${tailArm.positive_packages}`, `재조정 ${signed(t.reconciled_delta_bps)}bps`],
    ["secondary 양수 변화", `${secondaryBase.positive_packages} → ${secondaryArm.positive_packages}`, `재조정 ${signed(s.reconciled_delta_bps)}bps`],
    ["prior-day 양수 변화", `${causalBase.positive_packages} → ${causalArm.positive_packages}`, `재조정 ${signed(c.reconciled_delta_bps)}bps`],
    ["prior-day 피한 손실", `${decimal.format(c.avoided_loss_bps)} bps`, `제거 시도 ${integer.format(c.removed_attempts)}건`],
    ["prior-day 포기 수익", `${decimal.format(c.sacrificed_profit_bps)} bps`, `제거 체결 ${integer.format(c.removed_fills)}건`],
    ["prior-day 대체 시도", integer.format(c.added_replacement_attempts), `대체 수익 ${decimal.format(c.added_replacement_profit_bps)}bps · 손실 ${decimal.format(c.added_replacement_loss_bps)}bps`],
  ];
  document.querySelector("#tradeoffGrid").innerHTML = tradeoffs.map(([title,value,note]) => `<article class="forward-card"><header><b>${esc(title)}</b></header><div class="forward-metrics"><div><span>value</span><strong>${esc(value)}</strong></div></div><p>${esc(note)}</p></article>`).join("");

  document.querySelector("#packageRows").innerHTML = data.packages.map((row) => {
    const b = row.baseline.summary, f = row.first.summary, trow = row.tail.summary, srow = row.secondary.summary, crow = row.causal.summary;
    const firstRule = row.first_abstained ? "ABSTAIN" : row.first_predicate.join(" ");
    const causalRule = row.causal_abstained ? "KEEP secondary" : row.causal_predicate.join(" ");
    return `<tr><td class="hash">${esc(row.package_uid)}</td><td>${esc(row.cluster_key)}</td><td class="${verdictClass(row.baseline_verdict)}">${esc(row.baseline_verdict)}<br>${signed(b.sum_queue_net_bps)}bps</td><td class="${verdictClass(row.first_verdict)}">${esc(firstRule)}<br>${signed(f.sum_queue_net_bps)}bps</td><td class="${verdictClass(row.tail_verdict)}">${esc(row.tail_predicate.join(" "))}<br>${signed(trow.sum_queue_net_bps)}bps</td><td class="${verdictClass(row.secondary_verdict)}">${esc(row.secondary_predicate.join(" "))}<br>${signed(srow.sum_queue_net_bps)}bps</td><td class="${verdictClass(row.causal_verdict)}">${esc(causalRule)}<br>${signed(crow.sum_queue_net_bps)}bps</td><td class="${Number(row.first_delta.sum_queue_net_bps)>=0?'positive':'negative'}">${signed(row.first_delta.sum_queue_net_bps)}bps</td><td class="${Number(row.tail_delta.sum_queue_net_bps)>=0?'positive':'negative'}">${signed(row.tail_delta.sum_queue_net_bps)}bps</td><td class="${Number(row.secondary_delta.sum_queue_net_bps)>=0?'positive':'negative'}">${signed(row.secondary_delta.sum_queue_net_bps)}bps</td><td class="${Number(row.causal_delta.sum_queue_net_bps)>=0?'positive':'negative'}">${signed(row.causal_delta.sum_queue_net_bps)}bps</td><td>${integer.format(b.attempts)} → ${integer.format(f.attempts)} → ${integer.format(trow.attempts)} → ${integer.format(srow.attempts)} → ${integer.format(crow.attempts)}</td><td>${b.positive_dates} → ${f.positive_dates} → ${trow.positive_dates} → ${srow.positive_dates} → ${crow.positive_dates}</td></tr>`;
  }).join("");

  const steps = [
    ["01","원장","0/63 개발 코호트 전수 보존"],
    ["02","첫 사이클","Agent+strict q50, MK05 ABSTAIN"],
    ["03","피드백","q50이 tail 구조를 놓친다는 개발 진단"],
    ["04","재설계","q10/q20를 별도 manifest로 봉인"],
    ["05","동일 날짜 tail 재생","16/63으로 수치 목표 미달"],
    ["06","결과 적합 재설계","같은 tail 결과로 secondary 조건 선택"],
    ["07","정확 재생","수치는 in-sample 개발 적합으로만 기록"],
    ["08","괴리 피드백","full-block rank 57/63 예상이 exact 25/63으로 붕괴"],
    ["09","prior-day 재설계","기록된 직전 유효일 숫자 문턱으로 다시 선별"],
    ["10","전체 exact 재생","MK02·MK07 조건 교체, MK05 유지, 62/63"],
    ["11","중복 감사","62개 관측은 고유 attempt ledger 27개"],
    ["12","승격 보류","새 완전 5일 블록까지 독립 확인 불가"],
  ];
  document.querySelector("#methodSteps").innerHTML = steps.map(([n,title,body]) => `<article class="method-step"><span>${n}</span><strong>${esc(title)}</strong><p>${esc(body)}</p></article>`).join("");
  document.querySelector("#methodTarget").textContent = `요청 27/54를 63개 전수 기준 과반 ${data.target.authoritative_majority_target}/63으로 대응했고 prior-day 개발 관측은 ${causalArm.positive_packages}/63으로 수치 목표를 달성했습니다. 독립 목표 달성으로는 세지 않습니다.`;
  document.querySelector("#methodObserved").textContent = `secondary ${causalBase.positive_packages}/63에서 prior-day replacement ${causalArm.positive_packages}/63으로 바뀌었고 합산 queue net 변화는 ${signed(causal.overall.delta_guard_minus_baseline.sum_queue_net_bps)}bps입니다. 62개 양수 관측은 ${uniqueLedgers}개 고유 원장으로 겹칩니다.`;
  document.querySelector("#methodBoundary").textContent = data.boundaries.join(" ");
  document.querySelector("#sourceList").innerHTML = Object.entries(data.sources).map(([key,row]) => `<code>${esc(key)} · ${esc(row.path)} · sha256 ${esc(row.sha256)}</code>`).join("");
}

fetch(DATA_URL, {cache:"no-store"}).then((response) => { if (!response.ok) throw new Error(`HTTP ${response.status}`); return response.json(); }).then(render).catch((error) => {
  document.querySelector("#headlineAnswer").innerHTML = `<span class="error">네 사이클 비교가 아직 완료되지 않았습니다: ${esc(error.message)}</span>`;
});
