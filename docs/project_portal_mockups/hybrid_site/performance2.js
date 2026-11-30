(() => {
  'use strict';
  const $ = s => document.querySelector(s);
  const escape = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const fmt = (v, digits=0) => v == null ? '—' : Number(v).toLocaleString('ko-KR',{minimumFractionDigits:digits,maximumFractionDigits:digits});
  const signed = (v, digits=0) => v == null ? '—' : `${v>0?'+':''}${fmt(v,digits)}`;
  const cls = v => v == null || v === 0 ? 'neutral' : v>0?'positive':'negative';
  const money = v => `<span class="money ${cls(v)}">${signed(v)}${v==null?'':'원'}</span>`;
  const pct = v => v == null ? '—' : `${fmt(v*100,2)}%`;
  const date = v => escape(v.replace(/^(\d{4})(\d{2})(\d{2})$/,'$1.$2.$3'));
  const dates = values => values.length>2?`${date(values[0])}–${date(values.at(-1))}<br>${values.length}거래일`:values.map(date).join(' · ');
  const labels = {discovery:'발굴 / Refinement',validation:'4월 Val',oos:'4월 OOS',quote_proxy:'18일 · 호가 추정'};
  const reasons = {trailing_ask_queue:'추적 지정가',exit_limit_timeout:'매도 대기 종료 → 시장가',stop_bid_depth:'손절 시장가',horizon_bid_depth:'보유시간 종료 → 시장가',session_end_bid_depth:'장 종료 시장가'};
  let data, selectedId, selectedStage='quote_proxy';
  const details = new Map();
  function render() {
    const query=$('#searchInput').value.trim().toLowerCase(),kind=$('#kindFilter').value,result=$('#resultFilter').value,sort=$('#sortSelect').value,stage=$('#metricStage').value;
    const scope=stage==='quote_proxy'?'18일':'4월 OOS';
    document.querySelectorAll('[data-metric-scope]').forEach(el=>el.textContent=scope);
    $('#metricScopeNote').textContent=`수익률·거래 수·승률·거래당 평균·중앙값·최대 낙폭: ${stage==='quote_proxy'?'7/22–8/14의 18일 호가 기반 추정':'4/23–4/24의 OOS 이틀'} 기준. 계좌 수익률의 분모는 초기 1천만원입니다.`;
    const rows=data.algorithms.filter(a => (!kind||a.kind===kind) && (!query||[a.id,a.parent,a.title,a.hypothesis].join(' ').toLowerCase().includes(query)) &&
      (!result || result==='positive'&&a.stages[stage].net_pnl_krw>0 || result==='both'&&a.stages.oos.net_pnl_krw>0&&a.stages.validation.net_pnl_krw>0 || result==='negative'&&a.stages[stage].net_pnl_krw<0));
    rows.sort((a,b) => sort==='id'?a.id.localeCompare(b.id):sort==='loss'?a.stages[stage].net_pnl_krw-b.stages[stage].net_pnl_krw:b.stages[sort==='active'?stage:sort].net_pnl_krw-a.stages[sort==='active'?stage:sort].net_pnl_krw);
    $('#recordCount').textContent=`${rows.length} / ${data.algorithms.length}개 표시`;
    $('#archiveRows').innerHTML=rows.map(a=>{const o=a.stages[stage];return `<tr><td><div class="pa-algorithm"><strong>${escape(a.id)}</strong><span>${escape(a.title)}</span><span class="tag">${a.kind==='parent'?'부모':a.population==='FILLED_ONLY'?'개선안 · 실제 체결 장부':'개선안 · 전체 결정 장부'}</span></div></td><td>${money(a.stages.discovery.net_pnl_krw)}</td><td>${money(a.stages.validation.net_pnl_krw)}</td><td>${money(a.stages.oos.net_pnl_krw)}</td><td class="proxy-cell">${money(a.stages.quote_proxy.net_pnl_krw)}</td><td class="${cls(o.total_return)}">${signed(o.total_return*100,2)}%</td><td>${fmt(o.fills)}건</td><td>${o.win_rate==null?'—':fmt(o.win_rate*100,1)+'%'}</td><td>${money(o.mean_net_pnl_krw)}</td><td>${money(o.median_net_pnl_krw)}</td><td>${pct(o.max_drawdown)}</td><td><button data-id="${escape(a.id)}">상세 · 그래프 ↗</button></td></tr>`}).join('')||'<tr><td colspan="12" class="pa-empty">조건에 맞는 전략이 없습니다.</td></tr>';
  }
  function renderDetail(d) {
    const metrics=[['순손익',m=>money(m.net_pnl_krw)],['계좌 수익률',m=>pct(m.total_return)],['거래 수',m=>fmt(m.fills)+'건'],['승률',m=>m.win_rate==null?'—':fmt(m.win_rate*100,1)+'%'],['거래당 평균 순손익',m=>money(m.mean_net_pnl_krw)],['거래 순손익 중앙값',m=>money(m.median_net_pnl_krw)],['최대 낙폭 (MDD)',m=>pct(m.max_drawdown)],['Sharpe · 일별 관측 수',m=>`${fmt(m.sharpe,2)} · ${fmt(m.sharpe_observations)}일`],['거래 수익률 합계 · 보조 지표',m=>`${signed(m.net_bps_total,2)} bps`],['일부만 매수 체결된 주문',m=>fmt(m.partial_entries)+'건'],['자금 부족으로 건너뛴 주문',m=>fmt(m.skipped_insufficient_cash)+'건'],['데이터 상태',m=>m.source_state==='INCOMPLETE'?'원본 일부 누락':'완료'],['장부·계좌 순손익 대조',m=>m.ledger_cash_match?'일치':'미확인']];
    const q=d.stages.quote_proxy,chart=q.chart;
    $('#detailTitle').textContent=d.id;
    $('#detailBody').innerHTML=`<p><strong>${escape(d.title)}</strong><br>${escape(d.rationale)}</p><p class="detail-meta">부모 ${escape(d.parent)} · 초기 1천만원 / 주문당 100만원 · 비용 23 bps · 소수점 수량 허용</p><div class="detail-table"><table><thead><tr><th>지표</th>${Object.keys(labels).map(s=>`<th>${labels[s]}<br>${dates(d.stages[s].metrics.dates)}</th>`).join('')}</tr></thead><tbody>${metrics.map(([name,value])=>`<tr><th>${name}</th>${Object.keys(labels).map(s=>`<td>${value(d.stages[s].metrics)}</td>`).join('')}</tr>`).join('')}</tbody></table></div><p class="ledger-note">4월은 체결 이벤트를 사용하고, 18일 평가는 호가 잔량 변화로 진입 지표와 체결을 추정합니다. 기간·입력·체결 가정이 달라 수치 차이를 목적함수 효과로 해석할 수 없습니다. Sharpe는 일별 수익률 기준이며 하루 구간은 계산하지 않습니다.</p><section class="proxy-chart"><h3>18일 누적 순손익 · 호가 기반 추정</h3><p class="ledger-note">전략별 초기 1천만원에서 18일간 잔액을 이어서 계산. 일별 마감 값이며, MDD는 별도로 장중 평가액까지 반영합니다. 7/22는 11:06부터, 8/13은 10:09부터 관측했습니다. 날짜별 246~248종목의 가용 데이터 기준입니다.</p><div class="chart-scroll"><img src="${escape(chart.url)}?v=20260908-18days" alt="${escape(d.id)}의 18일 일별 마감 누적 순손익. 최종 ${signed(q.metrics.net_pnl_krw)}원. 7월 22일과 8월 13일은 장중 일부만 관측." width="1050" height="380"></div><div class="chart-downloads"><a href="${escape(chart.url)}" download>성과 그래프 SVG ↓</a><a href="${escape(chart.daily_csv)}" download>일별 성과 CSV ↓</a></div><details><summary>일별 마감 수치 18일</summary><div class="detail-table"><table><thead><tr><th>날짜</th><th>평가액</th><th>누적 순손익</th><th>일 수익률</th><th>데이터</th></tr></thead><tbody>${chart.daily.map(r=>`<tr><td>${date(r.date)}</td><td>${fmt(r.equity_krw)}원</td><td>${money(r.net_pnl_krw)}</td><td>${pct(r.return)}</td><td>${r.available_symbols}종목${r.partial_session?' · 장중 일부':''}</td></tr>`).join('')}</tbody></table></div></details></section><h3>개별 체결 장부</h3><div class="ledger-tabs">${Object.keys(labels).map(s=>`<button data-stage="${s}" aria-pressed="${s===selectedStage}">${labels[s]}</button>`).join('')}</div><div id="ledgerBody"></div><details><summary>진입 조건과 선택된 파라미터</summary><p class="ledger-note">조건식의 UNRESOLVED 항목에는 아래 선택된 파라미터를 대입합니다. 18일 평가에서 전략 조건과 파라미터는 다시 최적화하지 않았습니다.</p><pre>${escape(JSON.stringify({parameters:d.parameters,entry_expression:d.entry_expression},null,2))}</pre></details>`;
    renderLedger(d);
  }
  function renderLedger(d) {
    const s=d.stages[selectedStage];
    $('#detailBody').querySelectorAll('[data-stage]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.stage===selectedStage)));
    $('#ledgerBody').innerHTML=`<div class="ledger-heading"><span>${labels[selectedStage]} · 전체 ${fmt(s.ledger.rows)}건</span><a href="${escape(s.ledger.url)}" download>전체 체결 장부 CSV.GZ ↓</a></div><p class="ledger-note">앞 ${s.preview.length}건 미리보기. 모든 체결은 다운로드 파일에 포함됩니다. 시간은 한국 장중 시각이며, 수량은 ${selectedStage==='quote_proxy'?'호가 기반 모델의 추정 체결량':'백테스트 체결량'}입니다. 매도 가격은 나눠 체결된 가격의 수량 가중 평균입니다.</p><div class="detail-table ledger-table"><table><thead><tr><th>종목</th><th>매수 체결</th><th>매도 완료</th><th>매수 가격</th><th>평균 매도 가격</th><th>수량</th><th>순손익</th><th>청산 사유</th></tr></thead><tbody>${s.preview.map(t=>`<tr><td>${escape(t.symbol_name)}<br><small>${escape(t.symbol)}</small></td><td>${escape(t.fill_time?.slice(0,19))}</td><td>${escape(t.exit_time?.slice(0,19))}</td><td>${fmt(t.entry_price,2)}원</td><td>${fmt(t.exit_price,2)}원</td><td>${fmt(t.executed_quantity,3)}</td><td>${money(t.net_pnl_krw)}</td><td>${escape(reasons[t.exit_reason]||t.exit_reason)}</td></tr>`).join('')||'<tr><td colspan="8">체결 없음</td></tr>'}</tbody></table></div>`;
  }
  async function openDetail(id) {
    if(!data.algorithms.some(a=>a.id===id))return;
    selectedId=id;selectedStage=$('#metricStage').value;$('#detailTitle').textContent=id;$('#detailBody').textContent='상세 결과 불러오는 중';
    if(!$('#detailDialog').open)$('#detailDialog').showModal();
    const url=new URL(location.href);url.searchParams.set('algorithm',id);history.replaceState(null,'',url);
    try {if(!details.has(id)){const r=await fetch(`performance2-details/${encodeURIComponent(id)}.json?v=20260908-18days`);if(!r.ok)throw new Error(`HTTP ${r.status}`);details.set(id,await r.json());}if(selectedId===id)renderDetail(details.get(id));}
    catch(e){if(selectedId===id)$('#detailBody').textContent=`상세 데이터를 불러오지 못했습니다: ${e.message}`;}
  }
  $('#archiveRows').addEventListener('click',e=>{const b=e.target.closest('[data-id]');if(b)openDetail(b.dataset.id);});
  $('#detailBody').addEventListener('click',e=>{const b=e.target.closest('[data-stage]');if(b&&details.has(selectedId)){selectedStage=b.dataset.stage;renderLedger(details.get(selectedId));}});
  $('#closeDetail').addEventListener('click',()=>$('#detailDialog').close());
  $('#detailDialog').addEventListener('close',()=>{selectedId=null;const u=new URL(location.href);u.searchParams.delete('algorithm');history.replaceState(null,'',u);});
  ['searchInput','kindFilter','resultFilter','sortSelect','metricStage'].forEach(id=>$('#'+id).addEventListener(id==='searchInput'?'input':'change',()=>{if(data)render();}));
  fetch('performance2-data.json?v=20260908-18days').then(r=>{if(!r.ok)throw new Error(`HTTP ${r.status}`);return r.json();}).then(value=>{
    data=value;const c=data.counts;
    $('#dataStatus').textContent=`${c.strategies}개 · 18일 추가 평가 기록`;
    $('#proxyCount').textContent=`${c.quote_proxy_positive} / ${c.strategies}개 순이익`;
    $('#summaryCards').innerHTML=[['평가 전략',`${c.strategies}개`,`부모 ${c.parents}개 + 개선안 ${c.refinements}개`],['4월 Val 순이익',`${c.val_positive} / ${c.strategies}`,'2026.04.22 · 1일'],['4월 OOS 순이익',`${c.oos_positive} / ${c.strategies}`,'2026.04.23–24 · 2일'],['4월 Val·OOS 모두 순이익',`${c.both_positive}개`,'관측된 결과 · 유효성 확증 아님']].map(([label,value,note])=>`<article><span>${label}</span><strong>${value}</strong><small>${note}</small></article>`).join('');
    $('#footerStatus').textContent=`Sandbox 17 · 18일 평가 완료 ${new Date(data.quote_proxy.completed_at).toLocaleString('ko-KR',{timeZone:'Asia/Seoul'})} KST`;
    render();const id=new URL(location.href).searchParams.get('algorithm');if(id)openDetail(id);
  }).catch(e=>{$('#dataStatus').textContent='데이터 로드 실패';$('#archiveRows').innerHTML=`<tr><td colspan="12" class="error">결과를 불러오지 못했습니다: ${escape(e.message)}</td></tr>`;});
})();
