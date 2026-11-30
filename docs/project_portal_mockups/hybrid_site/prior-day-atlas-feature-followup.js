(function(){
  'use strict';

  const host=document.getElementById('featureFollowup');
  if(!host)return;
  const source=document.body.dataset.followupCatalog;
  const number=new Intl.NumberFormat('ko-KR');
  const esc=(value)=>String(value??'').replace(/[&<>"']/g,(char)=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
  const fmt=(value,digits=1)=>Number.isFinite(Number(value))?Number(value).toFixed(digits):'—';
  const signed=(value)=>Number.isFinite(Number(value))?`${Number(value)>0?'+':''}${fmt(value)}pp`:'—';
  const pct=(value)=>Math.max(1,Math.min(99,Number(value)||0));

  function directCard(row){
    const loss=row.loss?.median;
    const profit=row.profit?.median;
    const q=Number(row.bh_q_value);
    return `<article class="followup-feature-card">
      <header><strong>${esc(row.feature)}</strong><span>손실−수익 ${signed(row.loss_minus_profit_median_pp)}</span></header>
      <div class="median-track" aria-label="손실 중앙값 ${fmt(loss)}, 수익 중앙값 ${fmt(profit)}">
        <i class="median-dot loss" style="left:${pct(loss)}%"></i><i class="median-dot profit" style="left:${pct(profit)}%"></i>
      </div>
      <div class="track-key"><span><i class="loss"></i>손실 ${fmt(loss)}</span><span><i class="profit"></i>수익 ${fmt(profit)}</span><span>BH q ${Number.isFinite(q)?q.toPrecision(2):'—'}</span></div>
    </article>`;
  }

  function consistencyCard(row){
    const total=Math.max(1,Number(row.packages_compared)||0);
    const lower=Number(row.loss_lower_packages)||0;
    const higher=Number(row.loss_higher_packages)||0;
    const equal=Number(row.equal_packages)||0;
    return `<article class="followup-feature-card">
      <header><strong>${esc(row.feature)}</strong><span>방향 일치 ${fmt(Number(row.direction_consistency)*100,0)}%</span></header>
      <div class="consistency-bar" aria-label="손실이 낮음 ${lower}, 같음 ${equal}, 손실이 높음 ${higher}">
        <i class="lower" style="width:${lower/total*100}%"></i><i class="equal" style="width:${equal/total*100}%"></i><i class="higher" style="width:${higher/total*100}%"></i>
      </div>
      <div class="consistency-counts"><span>손실 쪽 낮음 <b>${lower}</b></span><span>같음 <b>${equal}</b></span><span>손실 쪽 높음 <b>${higher}</b></span><span>중앙값 <b>${signed(row.median_package_delta_pp)}</b></span></div>
    </article>`;
  }

  function deltaPosition(value,scale){return 50+(Math.max(-scale,Math.min(scale,Number(value)||0))/scale)*46;}
  function dedupCard(row,scale){
    const original=Number(row.algorithm_weighted_delta_pp)||0;
    const unique=Number(row.deduplicated_delta_pp)||0;
    return `<article class="followup-feature-card">
      <header><strong>${esc(row.feature)}</strong>${row.direction_flipped?'<span class="flip-badge">방향 반전</span>':`<span>고유 신호 ${signed(unique)}</span>`}</header>
      <div class="delta-pair" aria-label="반복 포함 ${signed(original)}, 중복 제거 ${signed(unique)}">
        <i class="delta-marker original" style="left:${deltaPosition(original,scale)}%"></i><i class="delta-marker unique" style="left:${deltaPosition(unique,scale)}%"></i>
      </div>
      <div class="delta-pair-labels"><span>−${fmt(scale,0)}pp</span><span>0</span><span>+${fmt(scale,0)}pp</span></div>
      <div class="pair-key"><span><i class="original"></i>반복 포함 ${signed(original)}</span><span><i class="unique"></i>고유 신호 ${signed(unique)}</span></div>
    </article>`;
  }

  function render(data){
    const scope=data.scope;
    const direct=data.step1_direct_loss_vs_profit.features;
    const consistency=data.step2_algorithm_direction_consistency.features;
    const dedup=data.step3_deduplicated_consensus_signals;
    const large=direct.filter((row)=>Math.abs(Number(row.loss_minus_profit_median_pp)||0)>=10).length;
    const directionStrong=consistency.filter((row)=>Number(row.direction_consistency)>=.75 && Math.abs(Number(row.median_package_delta_pp)||0)>=5).length;
    const flips=dedup.features.filter((row)=>row.direction_flipped).length;
    const consistencyView=[...consistency].sort((a,b)=>(Number(b.direction_consistency)*Math.abs(Number(b.median_package_delta_pp)||0))-(Number(a.direction_consistency)*Math.abs(Number(a.median_package_delta_pp)||0))).slice(0,8);
    const dedupView=[...dedup.features].sort((a,b)=>Math.max(Math.abs(Number(b.algorithm_weighted_delta_pp)||0),Math.abs(Number(b.deduplicated_delta_pp)||0))-Math.max(Math.abs(Number(a.algorithm_weighted_delta_pp)||0),Math.abs(Number(a.deduplicated_delta_pp)||0))).slice(0,8);
    const scale=Math.max(10,Math.ceil(Math.max(...dedupView.flatMap((row)=>[Math.abs(Number(row.algorithm_weighted_delta_pp)||0),Math.abs(Number(row.deduplicated_delta_pp)||0)]))/5)*5);
    host.innerHTML=`
      <div class="followup-verdict"><span>READ</span><div><strong>차이가 아예 없는 것은 아니지만, 일부 feature에만 집중됩니다.</strong><p>전체 ${scope.features}개 중 중앙값 차이가 10pp 이상인 feature는 ${large}개입니다. 알고리즘마다 방향까지 비교하고 원시 신호 중복을 제거해도 같은 결론인지 아래에서 차례로 확인합니다.</p></div></div>
      <div class="followup-scope">
        <article><span>동결 알고리즘</span><strong>${number.format(scope.packages)}</strong></article>
        <article><span>체결 관측행</span><strong>${number.format(scope.algorithm_trade_rows)}</strong></article>
        <article><span>손실 관측행</span><strong>${number.format(scope.loss_rows)}</strong></article>
        <article><span>수익 관측행</span><strong>${number.format(scope.profit_rows)}</strong></article>
        <article><span>공통 FEATURE</span><strong>${number.format(scope.features)}</strong></article>
      </div>
      <section class="followup-step">
        <header><span class="followup-step-no">1</span><div><h3>전체 손실과 전체 수익을 바로 비교</h3><p>각 점은 진입 시점 feature가 해당 알고리즘·종목 분포에서 몇 백분위였는지의 중앙값입니다.</p></div><span class="followup-step-result">10pp 이상 ${large} / ${scope.features}</span></header>
        <div class="direct-grid">${direct.slice(0,8).map(directCard).join('')}</div>
      </section>
      <section class="followup-step">
        <header><span class="followup-step-no">2</span><div><h3>알고리즘마다 같은 방향인지 확인</h3><p>거래가 많은 알고리즘 하나가 전체 차이를 만들지 않도록 54개 알고리즘에 각각 한 표를 줍니다.</p></div><span class="followup-step-result">일치≥75%·차이≥5pp ${directionStrong}개</span></header>
        <div class="consistency-grid">${consistencyView.map(consistencyCard).join('')}</div>
      </section>
      <section class="followup-step">
        <header><span class="followup-step-no">3</span><div><h3>같은 원시 신호의 반복을 제거</h3><p>종목·날짜·진입 시점이 같은 행을 하나로 묶고, 반복 관측의 손익 방향이 모두 같은 신호만 남깁니다.</p></div><span class="followup-step-result">방향 반전 ${flips} / ${scope.features}</span></header>
        <div class="dedup-funnel">
          <article><span>알고리즘 체결행</span><strong>${number.format(scope.algorithm_trade_rows)}</strong><small>반복 포함</small></article><i>→</i>
          <article><span>고유 원시 신호</span><strong>${number.format(dedup.raw_signal_keys)}</strong><small>symbol · date · entry_i</small></article><i>→</i>
          <article class="warn"><span>방향 합의 신호</span><strong>${number.format(dedup.retained_unique_signals)}</strong><small>혼합 손익 ${number.format(dedup.mixed_outcome_signals_excluded)}개 제외</small></article>
        </div>
        <div class="dedup-grid">${dedupView.map((row)=>dedupCard(row,scale)).join('')}</div>
      </section>
      <p class="followup-boundary">해석 경계 · ${esc(data.boundary)}</p>`;
  }

  fetch(source,{cache:'no-store'}).then((response)=>{if(!response.ok)throw new Error(`HTTP ${response.status}`);return response.json();}).then(render).catch((error)=>{host.innerHTML=`<div class="followup-error">3단계 feature 분석을 불러오지 못했습니다: ${esc(error.message)}</div>`;});
})();
