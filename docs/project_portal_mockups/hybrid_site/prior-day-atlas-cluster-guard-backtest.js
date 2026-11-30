(function(){
  const fmt=(value,d=1)=>Number.isFinite(Number(value))?`${Number(value)>=0?"+":""}${Number(value).toFixed(d)}`:"–";
  const num=(value)=>Number(value||0).toLocaleString("ko-KR");
  const esc=(value)=>String(value??"").replace(/[&<>'"]/g,(c)=>({"&":"&amp;","<":"&lt;",">":"&gt;","'":"&#39;",'"':"&quot;"}[c]));
  const deltaClass=(value)=>Number(value)>0?"delta-positive":Number(value)<0?"delta-negative":"";
  const rule=(row)=>`${row.feature} ${row.operator} q${Math.round(Number(row.quantile)*100)}`;
  function summaryCard(key,block){
    const done=Number(block.completed_algorithms),total=Number(block.total_algorithms),result=block.result,complete=done===total;
    if(!result)return `<article class="result-card partial"><header><h3>${esc(key)}</h3><span>0 / ${total}</span></header><div class="waiting">baseline 결과를 기다리는 중입니다.</div></article>`;
    const b=result.baseline,g=result.cluster_guard,d=result.delta_guard_minus_baseline;
    return `<article class="result-card ${complete?"complete":"partial"}"><header><h3>${esc(key)}</h3><span>${done} / ${total} ${complete?"완료":"부분 결과"}</span></header><div class="result-metrics"><div><small>baseline net</small><b>${fmt(b.sum_queue_net_bps)} bps</b></div><div><small>guard net</small><b>${fmt(g.sum_queue_net_bps)} bps</b></div><div><small>net 변화</small><b class="${deltaClass(d.sum_queue_net_bps)}">${fmt(d.sum_queue_net_bps)} bps</b></div><div><small>시도 변화</small><b>${num(b.attempts)} → ${num(g.attempts)}</b></div><div><small>체결 변화</small><b>${num(b.fills)} → ${num(g.fills)}</b></div><div><small>개선 / 악화</small><b>${result.algorithms_improved_sum_bps} / ${result.algorithms_worsened_sum_bps}</b></div></div></article>`;
  }
  function render(data){
    const completed=Number(data.completed_algorithms),total=Number(data.total_algorithms),pct=total?completed/total*100:0;
    document.querySelector("#statusLabel").textContent=data.complete?"전체 재생 완료":"백테스트 실행 중 · 부분 결과";
    document.querySelector("#progressCount").textContent=`${completed} / ${total}`;
    document.querySelector("#progressBar").style.width=`${pct}%`;
    document.querySelector("#updatedAt").textContent=`마지막 갱신 ${new Date(data.updated_at).toLocaleString("ko-KR",{timeZone:"UTC"})} UTC`;
    document.querySelector("#guardGrid").innerHTML=Object.entries(data.cluster_selections).map(([key,row])=>`<article class="guard-card"><header><h3>${esc(key)}</h3><span>후보 ${row.eligible_candidate_count}개 중 1위</span></header><code class="predicate">${esc(rule(row))}</code><div class="guard-evidence"><div><b>${fmt(row.evidence.b_minus_profit_pp)}pp</b><small>B − 수익</small></div><div><b>${fmt(row.evidence.b_minus_other_loss_pp)}pp</b><small>B − 기타 손실</small></div><div><b>${fmt(row.evidence.deduplicated_loss_minus_profit_pp)}pp</b><small>중복 제거 손실 − 수익</small></div><div><b>${(Number(row.direction_consistency)*100).toFixed(0)}%</b><small>패키지 방향 일관성</small></div></div></article>`).join("");
    const overall=document.querySelector("#overallResult");
    if(data.overall){const b=data.overall.baseline,g=data.overall.cluster_guard,d=data.overall.delta_guard_minus_baseline;overall.innerHTML=`<div class="overall"><div><span>${data.complete?"전체 결과":"완료분만 합친 부분 결과"}</span><b>${completed}/${total}</b></div><div><span>baseline net</span><b>${fmt(b.sum_queue_net_bps)} bps</b></div><div><span>guard net</span><b>${fmt(g.sum_queue_net_bps)} bps</b></div><div><span>net 변화</span><b class="${deltaClass(d.sum_queue_net_bps)}">${fmt(d.sum_queue_net_bps)} bps</b></div></div>`}else{overall.innerHTML='<div class="waiting">첫 번째 알고리즘의 cluster guard 재생을 진행하고 있습니다.</div>'}
    document.querySelector("#clusterResults").innerHTML=Object.entries(data.by_cluster).map(([key,row])=>summaryCard(key,row)).join("");
  }
  async function load(){try{const base=document.body.dataset.progress;const response=await fetch(`${base}?t=${Date.now()}`,{cache:"no-store"});if(!response.ok)throw new Error(`HTTP ${response.status}`);render(await response.json())}catch(error){document.querySelector("#overallResult").innerHTML=`<div class="waiting">진행 데이터를 읽지 못했습니다: ${esc(error.message)}</div>`}}
  load();setInterval(load,60000);
})();
