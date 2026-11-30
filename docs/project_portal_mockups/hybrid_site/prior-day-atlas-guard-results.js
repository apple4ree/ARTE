"use strict";

const GUARD_DATA_URL = document.body.dataset.reportUrl;
const guardInteger = new Intl.NumberFormat("ko-KR");
const guardDecimal = new Intl.NumberFormat("ko-KR", {maximumFractionDigits:2});
const guardEsc = (value) => String(value ?? "").replace(/[&<>"]/g, (char) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[char]));
const guardSigned = (value, digits=2) => `${Number(value)>0?"+":""}${Number(value||0).toLocaleString("ko-KR",{maximumFractionDigits:digits})}`;
const guardVerdictClass = (value) => value === "PROFITABLE" ? "positive" : "negative";
const guardRule = (row) => Array.isArray(row?.predicate) ? row.predicate.join(" ") : "ABSTAIN";

function guardMetric(label,value,note){return `<article class="hero-metric"><span>${guardEsc(label)}</span><strong>${guardEsc(value)}</strong><small>${guardEsc(note)}</small></article>`;}

function renderGuardReport(data){
  const overall=data.overall,base=overall.baseline,variant=overall.cluster_guard,total=data.package_count;
  document.querySelector("#pageDescription").textContent=data.description;
  document.querySelector("#heroMetrics").innerHTML=[
    guardMetric("guard 양수",`${variant.positive_packages}/${total}`,"동일 날짜·동일 패키지"),
    guardMetric("baseline 양수",`${base.positive_packages}/${total}`,"추가 조건 없는 paired arm"),
    guardMetric("합산 net 차이",`${guardSigned(overall.delta_guard_minus_baseline.sum_queue_net_bps)} bps`,"겹치는 패키지 관측 합산"),
    guardMetric("시도 유지율",`${(overall.attempt_retention*100).toFixed(1)}%`,`${guardInteger.format(base.attempts)} → ${guardInteger.format(variant.attempts)}`),
  ].join("");
  document.querySelector("#headlineAnswer").textContent=data.headline;
  const contract=data.contract;
  document.querySelector("#contractGrid").innerHTML=[
    ["패키지",`${total}개 전부`,`양수·비양수 모두 유지`],
    ["비교 날짜",contract.oos_dates.join(" · "),"조건 선택 뒤 고정 블록"],
    ["백분위",contract.reference_policy,"종목별 직전 유효일"],
    ["불변","entry 원식 · exit · cost · queue","추가 predicate 외 동일"],
  ].map(([tag,title,body])=>`<article class="contract-card"><span>${guardEsc(tag)}</span><strong>${guardEsc(title)}</strong><p>${guardEsc(body)}</p></article>`).join("");
  document.querySelector("#selectionGrid").innerHTML=Object.entries(data.selections).map(([key,row])=>`<article class="feature-card"><header><b>${guardEsc(key)}</b><span>${guardEsc(row.status||"SELECTED")}</span></header><h3>${guardEsc(guardRule(row))}</h3><p>결과를 보기 전에 고정했고 이 비교 결과로 q나 방향을 다시 선택하지 않습니다.</p></article>`).join("");
  document.querySelector("#clusterGrid").innerHTML=Object.entries(data.clusters).map(([key,row])=>`<article class="feature-card"><header><b>${guardEsc(key)}</b><span>${guardInteger.format(row.packages)} packages</span></header><h3>양수 ${row.baseline.positive_packages} → ${row.cluster_guard.positive_packages}</h3><div class="period-deltas"><span>net ${guardSigned(row.delta_guard_minus_baseline.sum_queue_net_bps)} bps</span><span>시도 ${(row.attempt_retention*100).toFixed(1)}%</span><span>개선 ${row.packages_improved_net}</span><span>악화 ${row.packages_worsened_net}</span></div><p>비양수→양수 ${row.nonpositive_to_positive}개 · 양수→비양수 ${row.positive_to_nonpositive}개</p></article>`).join("");
  const t=overall.tradeoff;
  const tradeoffs=[
    ["제거한 baseline 시도",guardInteger.format(t.removed_attempts),`체결 ${guardInteger.format(t.removed_fills)}건`],
    ["피한 손실",`${guardDecimal.format(t.avoided_loss_bps)} bps`,`제거 시도의 음수 net`],
    ["포기한 수익",`${guardDecimal.format(t.sacrificed_profit_bps)} bps`,`제거 시도의 양수 net`],
    ["대체 시도",guardInteger.format(t.added_replacement_attempts),`체결 ${guardInteger.format(t.added_replacement_fills)}건`],
    ["대체 수익 / 손실",`${guardDecimal.format(t.added_replacement_profit_bps)} / ${guardDecimal.format(t.added_replacement_loss_bps)} bps`,`retry schedule에서 새로 생긴 시도`],
    ["재조정된 arm 차이",`${guardSigned(t.reconciled_delta_bps)} bps`,`모든 구성요소 합`],
  ];
  document.querySelector("#tradeoffGrid").innerHTML=tradeoffs.map(([title,value,note])=>`<article class="forward-card"><header><b>${guardEsc(title)}</b></header><div class="forward-metrics"><div><span>value</span><strong>${guardEsc(value)}</strong></div></div><p>${guardEsc(note)}</p></article>`).join("");
  document.querySelector("#packageRows").innerHTML=data.packages.map((row)=>{const b=row.baseline.summary,g=row.cluster_guard.summary;return `<tr><td class="hash">${guardEsc(row.package_uid)}</td><td>${guardEsc(row.cluster_key)}</td><td>${guardEsc(Array.isArray(row.guard_predicate)?row.guard_predicate.join(" "):"ABSTAIN")}</td><td class="${guardVerdictClass(row.baseline_verdict)}">${guardEsc(row.baseline_verdict)}<br>${guardSigned(b.sum_queue_net_bps)}bps</td><td class="${guardVerdictClass(row.guard_verdict)}">${guardEsc(row.guard_verdict)}<br>${guardSigned(g.sum_queue_net_bps)}bps</td><td class="${Number(row.delta_guard_minus_baseline.sum_queue_net_bps)>=0?'positive':'negative'}">${guardSigned(row.delta_guard_minus_baseline.sum_queue_net_bps)}bps</td><td>${guardInteger.format(b.attempts)} → ${guardInteger.format(g.attempts)}</td><td>${b.positive_dates} → ${g.positive_dates}</td></tr>`;}).join("");
  document.querySelector("#boundaryList").innerHTML=data.boundaries.map((body,index)=>`<article><span>경계 ${index+1}</span><p>${guardEsc(body)}</p></article>`).join("");
  document.querySelector("#sourceList").innerHTML=Object.entries(data.sources).map(([key,row])=>`<code>${guardEsc(key)} · ${guardEsc(row.path)} · sha256 ${guardEsc(row.sha256)}</code>`).join("");
}

fetch(GUARD_DATA_URL,{cache:"no-store"}).then((response)=>{if(!response.ok)throw new Error(`HTTP ${response.status}`);return response.json();}).then(renderGuardReport).catch((error)=>{document.querySelector("#headlineAnswer").innerHTML=`<span class="error">실험이 아직 완료되지 않았습니다: ${guardEsc(error.message)}</span>`;});
