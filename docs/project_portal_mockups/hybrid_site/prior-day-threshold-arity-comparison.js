"use strict";
const THRESHOLD_URL=document.body.dataset.reportUrl;
const tEsc=(value)=>String(value??"").replace(/[&<>"]/g,(char)=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[char]));
const tInt=new Intl.NumberFormat("ko-KR");
const tSigned=(value,digits=2)=>value==null?"–":`${Number(value)>0?"+":""}${Number(value).toLocaleString("ko-KR",{maximumFractionDigits:digits})}`;
const tPct=(value)=>`${(Number(value||0)*100).toFixed(1)}%`;
const tMetric=(label,value,note)=>`<article class="hero-metric"><span>${tEsc(label)}</span><strong>${tEsc(value)}</strong><small>${tEsc(note)}</small></article>`;

function renderThreshold(data){
  const ranked=[...data.arms].sort((a,b)=>b.positive_rate-a.positive_rate||Number(b.mean_net_bps_per_attempt||-1e99)-Number(a.mean_net_bps_per_attempt||-1e99));
  const leader=ranked[0];
  document.querySelector("#heroMetrics").innerHTML=[
    tMetric("평가 패키지",tInt.format(data.evaluated_packages),"6 arm × 3종목군 × Top-K 30"),
    tMetric("양수 비율 1위",`${leader.positive_packages}/${leader.packages}`,`${leader.policy_label} · ${leader.arity}조건`),
    tMetric("1위 arm net",`${tSigned(leader.sum_net_bps)} bps`,`${tSigned(leader.mean_net_bps_per_attempt,4)} bps/시도`),
    tMetric("OOS 선택 사용","0","패키지 봉인 뒤 한 번 개봉"),
  ].join("");
  document.querySelector("#headlineAnswer").textContent=`${data.headline}. 다만 이 OOS는 기존 Atlas에 노출된 비교 구간이므로 독립 확증이 아니라 동일 기회의 상대 비교입니다.`;
  const c=data.contract;
  document.querySelector("#contractGrid").innerHTML=[
    ["정책","3개","pooled 고정 · 종목별 고정 · 종목별 전일"],
    ["조건 수","3 · 4","조건 수별로 따로 Top-K 봉인"],
    ["동일 K",`${c.top_k_per_arity}개`,`정책×조건 수×종목군마다 동일`],
    ["OOS",c.oos_dates.join(" · "),"선택에는 사용하지 않음"],
    ["불변","종목 · 날짜 · exit · queue","threshold policy와 arity만 비교"],
  ].map(([tag,title,body])=>`<article class="contract-card"><span>${tEsc(tag)}</span><strong>${tEsc(title)}</strong><p>${tEsc(body)}</p></article>`).join("");
  document.querySelector("#policyCompare").innerHTML=data.policies.map((row)=>{const d=row.arity4_minus_arity3;return `<article class="threshold-policy-card"><span>POLICY</span><h3>${tEsc(row.policy_label)}</h3><div class="threshold-delta"><div><span>전체 양수</span><b>${row.positive_packages}/${row.packages}</b></div><div><span>전체 net</span><b>${tSigned(row.sum_net_bps)} bps</b></div><div><span>4−3 양수</span><b>${tSigned(d.positive_packages,0)}</b></div><div><span>4−3 시도당</span><b>${tSigned(d.mean_net_bps_per_attempt,4)}</b></div></div></article>`;}).join("");
  document.querySelector("#armGrid").innerHTML=data.arms.map((row)=>`<article class="threshold-arm-card ${row.sum_net_bps>=0?'positive':'negative'}"><span>${tEsc(row.policy_label)}</span><h3>${row.arity}조건 · 양수 ${row.positive_packages}/${row.packages}</h3><div class="threshold-arm-metrics"><div><span>양수율</span><b>${tPct(row.positive_rate)}</b></div><div><span>net</span><b>${tSigned(row.sum_net_bps)} bps</b></div><div><span>시도</span><b>${tInt.format(row.attempts)}</b></div><div><span>시도당</span><b>${tSigned(row.mean_net_bps_per_attempt,4)}</b></div></div></article>`).join("");
  const headers=data.arms.map((row)=>`<div class="head">${tEsc(row.policy_label)}<br>${row.arity}조건</div>`).join("");
  const clusters=data.contract.clusters.map((cluster)=>`<div class="label">${tEsc(cluster)}</div>${data.arms.map((row)=>{const cell=row.clusters[cluster];return `<div class="${cell.sum_net_bps>=0?'cell-positive':'cell-negative'}"><strong>${cell.positive_packages}/${cell.packages} · ${tSigned(cell.sum_net_bps)}bps</strong><small>${tSigned(cell.mean_net_bps_per_attempt,4)} bps/시도</small></div>`;}).join("")}`).join("");
  document.querySelector("#clusterMatrix").innerHTML=`<div class="threshold-matrix"><div class="head">종목군</div>${headers}${clusters}</div>`;
  document.querySelector("#packageRows").innerHTML=data.packages.map((row)=>`<tr><td>${tEsc(data.arms.find((arm)=>arm.policy===row.policy)?.policy_label||row.policy)}</td><td>${row.arity}</td><td>${tEsc(row.cluster)}</td><td class="hash">${tEsc(row.package_hash.slice(0,16))}</td><td class="${row.verdict==='PROFITABLE'?'positive':'negative'}">${tEsc(row.verdict)}</td><td>${tInt.format(row.attempts)}</td><td>${tInt.format(row.fills)}</td><td>${tSigned(row.sum_net_bps)}bps</td><td>${tSigned(row.mean_net_bps_per_attempt,4)}</td></tr>`).join("");
  document.querySelector("#boundaryList").innerHTML=data.boundaries.map((body,index)=>`<article><span>경계 ${index+1}</span><p>${tEsc(body)}</p></article>`).join("");
  document.querySelector("#sourceList").innerHTML=Object.entries(data.sources).map(([key,row])=>`<code>${tEsc(key)} · ${tEsc(row.path)} · sha256 ${tEsc(row.sha256)}</code>`).join("");
}
fetch(THRESHOLD_URL,{cache:"no-store"}).then((response)=>{if(!response.ok)throw new Error(`HTTP ${response.status}`);return response.json();}).then(renderThreshold).catch((error)=>{document.querySelector("#headlineAnswer").innerHTML=`<span class="error">공정 비교가 아직 완료되지 않았습니다: ${tEsc(error.message)}</span>`;});
