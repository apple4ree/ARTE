(function(){
  const host=document.querySelector("#clusterFeatureAnalysis");
  if(!host)return;
  const url=document.body.dataset.clusterFeatureCatalog;
  const escapeHtml=(value)=>String(value??"").replace(/[&<>'"]/g,(char)=>({"&":"&amp;","<":"&lt;",">":"&gt;","'":"&#39;",'"':"&quot;"}[char]));
  const fmt=(value,digits=1)=>Number.isFinite(Number(value))?`${Number(value)>=0?"+":""}${Number(value).toFixed(digits)}`:"–";
  const integer=(value)=>Number(value||0).toLocaleString("ko-KR");
  const groupMap=(row)=>Object.fromEntries((row.groups||[]).map((item)=>[item.group,item]));
  const byFeature=(rows)=>Object.fromEntries((rows||[]).map((row)=>[row.feature,row]));
  const deltaTrack=(label,value,max=25)=>{
    const number=Number(value||0);const width=Math.min(50,Math.abs(number)/max*50);const side=number<0?"neg":"pos";
    return `<div class="cluster-delta-pair"><small>${escapeHtml(label)}</small><div class="cluster-delta-track"><i class="${side}" style="width:${width.toFixed(1)}%"></i></div><span class="cluster-delta-value">${fmt(number)}pp</span></div>`;
  };
  const featureLabel=(feature)=>escapeHtml(String(feature).replace(/^raw:/,""));
  let catalog=null;let selected=null;

  function scopeCards(){
    const total=catalog.clusters.reduce((sum,row)=>sum+Number(row.scope.filled_algorithm_trade_observations||0),0);
    return `<div class="cluster-scope-grid">${catalog.clusters.map((row)=>{const groups=groupMap(row);const trades=Number(row.scope.filled_algorithm_trade_observations||0);return `<article class="cluster-scope-card"><header><h3>${escapeHtml(row.cluster_key)}</h3><span>${escapeHtml(row.cluster_label)}</span></header><div class="cluster-scope-metrics"><div><b>${integer(row.scope.algorithm_observations)}</b><small>packages</small></div><div><b>${integer(trades)}</b><small>trades</small></div><div><b>${integer(groups.negative_peak_loss?.trades)}</b><small>B losses</small></div><div><b>${integer(row.deduplicated.retained_unique_signals)}</b><small>unique signals</small></div></div><div class="cluster-share-track"><i style="width:${total?trades/total*100:0}%"></i></div></article>`}).join("")}</div>`;
  }

  function adverseRows(row){
    return (row.adverse_features||[]).slice().sort((a,b)=>Math.max(Math.abs(Number(b.signal_delta_vs_other_loss_pp||0)),Math.abs(Number(b.signal_delta_vs_profit_pp||0)))-Math.max(Math.abs(Number(a.signal_delta_vs_other_loss_pp||0)),Math.abs(Number(a.signal_delta_vs_profit_pp||0)))).slice(0,7).map((feature)=>`<div class="cluster-feature-row"><div class="cluster-feature-name"><code>${featureLabel(feature.feature)}</code><span>#${feature.contrast_rank}</span></div>${deltaTrack("B-기타",feature.signal_delta_vs_other_loss_pp)}${deltaTrack("B-수익",feature.signal_delta_vs_profit_pp)}</div>`).join("");
  }

  function followupRows(row){
    const direct=byFeature(row.direct_features),consistency=byFeature(row.consistency_features),dedup=byFeature(row.deduplicated.features);
    const features=Object.keys(direct).sort((a,b)=>Math.max(Math.abs(Number(direct[b]?.loss_minus_profit_median_pp||0)),Math.abs(Number(dedup[b]?.deduplicated_delta_pp||0)))-Math.max(Math.abs(Number(direct[a]?.loss_minus_profit_median_pp||0)),Math.abs(Number(dedup[a]?.deduplicated_delta_pp||0)))).slice(0,7);
    return features.map((feature)=>{const a=direct[feature]||{},b=consistency[feature]||{},c=dedup[feature]||{};const same=Math.sign(Number(a.loss_minus_profit_median_pp||0))===Math.sign(Number(c.deduplicated_delta_pp||0));const stable=same&&Number(b.direction_consistency||0)>=.6;return `<div class="cluster-feature-row"><div class="cluster-feature-name"><code>${featureLabel(feature)}</code><span>#${c.rank||"–"}</span></div>${deltaTrack("전체",a.loss_minus_profit_median_pp)}${deltaTrack("중복제거",c.deduplicated_delta_pp)}<div class="cluster-stability"><span class="${stable?"stable":same?"":"flip"}">${same?"방향 유지":"방향 반전"}</span><span>패키지 ${integer(b.packages_compared)}개</span><span>일관성 ${Number.isFinite(Number(b.direction_consistency))?(Number(b.direction_consistency)*100).toFixed(0)+"%":"–"}</span></div></div>`}).join("");
  }

  function detail(key){
    const row=catalog.clusters.find((item)=>item.cluster_key===key);if(!row)return;
    selected=key;document.querySelectorAll(".cluster-tab").forEach((button)=>button.classList.toggle("active",button.dataset.cluster===key));
    const groups=groupMap(row);const trades=Number(row.scope.filled_algorithm_trade_observations||0);const bCount=Number(groups.negative_peak_loss?.trades||0);const warning=trades<1000||bCount<100;
    const panel=document.querySelector("#clusterFeatureDetail");
    panel.innerHTML=`<div class="cluster-detail-head"><div><h3>${escapeHtml(key)} 내부 재분석</h3><p>${integer(row.scope.algorithm_observations)}개 패키지, ${integer(trades)}개 체결 관측을 다른 종목군과 섞지 않고 다시 비교했습니다.</p></div><span class="cluster-warning ${warning?"":"ok"}">${warning?"표본 제한 · 방향성 위주 해석":"기술 통계 표본 확보"}</span></div><div class="cluster-analysis-columns"><section class="cluster-analysis-card"><header><span>B ADVERSE COHORT</span><h4>최고 BID 음수 손실의 진입 feature</h4><p>음수는 B가 비교군보다 낮은 백분위, 양수는 높은 백분위입니다.</p></header><div class="cluster-feature-list">${adverseRows(row)}</div></section><section class="cluster-analysis-card"><header><span>ALL LOSS · THREE CHECKS</span><h4>전체 손실과 수익의 3단계 재비교</h4><p>전체 관측과 원신호 중복 제거 결과, 패키지별 방향 일관성을 함께 표시합니다.</p></header><div class="cluster-feature-list">${followupRows(row)}</div></section></div>`;
  }

  function matrix(title,metricGetter){
    const score={};catalog.clusters.forEach((row)=>metricGetter(row).forEach((item)=>{score[item.feature]=Math.max(score[item.feature]||0,Math.abs(Number(item.value||0)))}));
    const features=Object.keys(score).sort((a,b)=>score[b]-score[a]).slice(0,9);
    const maps=Object.fromEntries(catalog.clusters.map((row)=>[row.cluster_key,Object.fromEntries(metricGetter(row).map((item)=>[item.feature,Number(item.value||0)]))]));
    const max=Math.max(1,...features.flatMap((feature)=>catalog.clusters.map((row)=>Math.abs(maps[row.cluster_key][feature]||0))));
    return `<section class="cluster-matrix"><h4>${escapeHtml(title)}</h4><div class="cluster-matrix-table"><span></span>${catalog.clusters.map((row)=>`<span class="head">${escapeHtml(row.cluster_key)}</span>`).join("")}${features.map((feature)=>`<span class="feature">${featureLabel(feature)}</span>${catalog.clusters.map((row)=>{const value=maps[row.cluster_key][feature]||0;const cls=value<0?"neg":value>0?"pos":"";const heat=(.2+.65*Math.abs(value)/max).toFixed(2);return `<span class="cluster-heat ${cls}" style="--heat:${heat}">${fmt(value)}pp</span>`}).join("")}`).join("")}</div></section>`;
  }

  function render(){
    host.innerHTML=`${scopeCards()}<div class="cluster-tabs" role="tablist">${catalog.clusters.map((row)=>`<button class="cluster-tab" type="button" data-cluster="${escapeHtml(row.cluster_key)}">${escapeHtml(row.cluster_key)} 자세히</button>`).join("")}</div><div id="clusterFeatureDetail" class="cluster-detail"></div><div class="cluster-matrix-wrap"><h3>종목군 사이에서 방향이 반복되는가?</h3><p>빨강은 손실군이 수익보다 낮고, 파랑은 높습니다. 색의 진하기는 이 화면 안의 상대적 격차입니다.</p><div class="cluster-matrix-grid">${matrix("B 손실 − 수익",(row)=>(row.adverse_features||[]).map((feature)=>({feature:feature.feature,value:feature.signal_delta_vs_profit_pp})))}${matrix("전체 손실 − 수익 · 원신호 중복 제거",(row)=>(row.deduplicated.features||[]).map((feature)=>({feature:feature.feature,value:feature.deduplicated_delta_pp})))}</div></div><div class="cluster-feature-boundary">종목군별 표본 크기와 패키지 수가 다르므로 색의 크기를 종목군 성과 순위로 읽으면 안 됩니다. 특히 MK04는 350개 체결·B 25건뿐입니다. 이 화면은 동일 분석을 분리 재실행한 기술 통계이며 새 OOS 검증이 아닙니다.</div>`;
    host.querySelectorAll(".cluster-tab").forEach((button)=>button.addEventListener("click",()=>detail(button.dataset.cluster)));
    detail(catalog.clusters[0].cluster_key);
  }

  fetch(url).then((response)=>{if(!response.ok)throw new Error(`HTTP ${response.status}`);return response.json()}).then((data)=>{catalog=data;render()}).catch((error)=>{host.innerHTML=`<div class="cluster-feature-loader">종목군별 분석을 읽지 못했습니다: ${escapeHtml(error.message)}</div>`});
})();
