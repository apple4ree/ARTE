const $=id=>document.getElementById(id);
const number=n=>Number(n).toLocaleString('en-US');
const escape=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const reduced=matchMedia('(prefers-reduced-motion:reduce)').matches;
const paths={play:'M8 5 19 12 8 19Z',pause:'M8 5v14M16 5v14',expand:'M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5',collapse:'M3 8h5V3m8 0v5h5M8 21v-5H3m18 0h-5v5',restart:'M4 10a8 8 0 1 1 1 8M4 4v6h6',arrow:'M5 12h14m-5-5 5 5-5 5'};
const icon=name=>`<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="${paths[name]}"/></svg>`;
const jumps=[2,7,13.5,23.5,28.5];
let data,scene,time=0,stage=0,playing=!reduced,speed=1,visible=true,previous=performance.now(),rowIndex=0,detailKey='';
let catalogMode='features',catalogFamily='flow',catalogFeature='signed_aggr_flow_20',catalogOperator='compare',assemblyTimers=[];
const names=['후보 생성','발굴 구간 탐색','피드백·정제','전략 동결','Validation·Final'];
function activeStage(t){return t<5?0:t<10?1:t<16?2:t<21?1:t<25?3:4;}
function isChild(){return time>=16;}
function currentUnit(){return isChild()?data.child:data.parent;}
const dates=values=>values.map(d=>`${d.slice(4,6)}.${d.slice(6)}`).join(' · ');
function playback(value){
  playing=value;
  $('play').innerHTML=icon(playing?'pause':'play')+`<span>${playing?'일시정지':time>=30?'다시 보기':'재생'}</span>`;
  $('play').setAttribute('aria-label',playing?'설명 일시정지':'설명 재생');
}
function setTime(value){
  time=Math.max(0,Math.min(30,value));stage=activeStage(time);
  $('scrubber').value=Math.round(time*100);
  $('scrubber').setAttribute('aria-valuetext',`${time.toFixed(1)}초, ${names[stage]}`);
  $('clock').textContent=`${time.toFixed(1).padStart(4,'0')} / 30초`;
  $('phase-caption').textContent=time>=28?'Validation 기록을 다음 연구로':time>=16&&time<21?'정제 조건을 다시 탐색':names[stage];
  scene?.setTime(time);scene?.select(stage);
  document.querySelectorAll('[data-stage]').forEach(el=>el.setAttribute('aria-pressed',String(Number(el.dataset.stage)===stage)));
  if(data){
    const key=`${stage}:${isChild()}`;
    if(detailKey!==key){detailKey=key;renderDetail();}
    const progress=time>=16?Math.max(0,Math.min(1,(time-18)/2.4)):Math.max(0,Math.min(1,(time-5)/3.6));
    document.querySelectorAll('.trial-grid i').forEach((el,i)=>el.classList.toggle('active',i/24<progress));
  }
}
function selectStage(value){playback(false);setTime(jumps[value]);}
function renderDetail(){
  const r=data.record,u=currentUnit(),loop=stage===1&&isChild();
  const descriptions=[
    'Knowledge Agent가 카탈로그와 이전 연구의 기억을 읽고 가설·진입식을 만듭니다.',
    loop?'정제 후보도 같은 발굴 구간에서 파라미터를 다시 탐색합니다. 판정 날짜의 재생은 다음 정제 부모 선택에 사용됩니다.':'진입식의 파라미터 조합을 발굴 구간에서 재생합니다. 이 기록은 이후 청산 조건도 발굴 구간에서 탐색했습니다.',
    'Feedback Agent가 장부를 해석하고, Refinement Agent가 그 피드백을 읽어 새 진입식을 제안합니다.',
    '부모와 실행 가능한 정제 후보를 함께 동결합니다. 조건·파라미터·실행 설정을 Final 전에 고정합니다.',
    '동결한 전략을 Validation과 Final에서 재생합니다. 동결 조건과 Validation 기록은 다음 연구의 기억으로 남습니다.',
  ];
  const ports=[['지표·연산자 + 기억','가설·진입식'],['진입식 + 발굴 데이터','탐색 결과·주문 장부'],['발굴 장부 + 부모 조건','피드백·새 진입식'],['부모 + 정제 후보','고정된 전략 계약'],['동결 조건 + 다른 날짜','재생 결과·Validation 기억']];
  $('candidate-tag').textContent=isChild()?'KS001 · L1 → R01 · FO01':'KS001 · L1 · 초기 후보';
  $('candidate-tag').title=u.id;
  $('step-number').textContent=`0${stage+1}`;
  $('step-title').textContent=loop?'정제한 조건을 다시 탐색':names[stage];
  $('step-description').textContent=descriptions[stage];
  $('ports').innerHTML=`<div><small>INPUT</small><span>${ports[stage][0]}</span></div>${icon('arrow')}<div><small>OUTPUT</small><span>${ports[stage][1]}</span></div>`;
  let demo='';
  if(stage===0){
    demo='<div class="demo-chips"><a class="demo-chip" href="#catalog" data-catalog-feature="signed_aggr_flow_20"><b>매수 주도 체결 흐름 ↗</b><code>signed_aggr_flow_20</code></a><a class="demo-chip" href="#catalog" data-catalog-feature="book_imbalance_velocity"><b>호가 불균형의 증가 ↗</b><code>book_imbalance_velocity</code></a></div>';
  }else if(stage===1){
    demo=`<div class="search-demo"><div class="trial-grid" aria-hidden="true">${'<i></i>'.repeat(24)}</div><div class="search-values"><div><strong>${loop?r.child_trials:r.parent_trials}</strong>재생한 조합</div><div><strong>${loop?'50~85%':'85%'}</strong>${loop?'가격 변화의 분위 구간':'두 지표의 분위 문턱'}</div></div></div>`;
  }else if(stage===2){
    demo='<div class="feedback-demo"><div><small>Feedback · 기록의 해석</small><p>가격 변화의 중간 구간과 최상위 구간에서 결과가 달랐다.</p></div><div><small>Refinement · 새 진입식</small><p>최근 5틱 가격 변화의 50% 이상 · 85% 이하 구간.</p></div></div>';
  }else if(stage===3){
    demo=`<div class="freeze-demo"><strong>${r.frozen_count}</strong><div>초기 ${r.initial_candidates}개 + 정제 ${r.refined_count}개를 동결<code>선택 후보 ${escape(data.child.id)}</code><code>계약 ${data.child.contract_hash.slice(0,16)}</code></div></div>`;
  }else{
    demo=`<div class="evaluation-demo"><div><strong>Validation</strong><span>${dates(r.dates.validation)}</span><span>${r.stage_states['05_validation'].BACKTEST_COMPLETE}개 재생 완료 · 기억에 반영</span></div><div><strong>Final</strong><span>${dates(r.dates.final)}</span><span>${r.stage_states['06_final'].BACKTEST_COMPLETE}개 재생 완료 · 에이전트에 미전달</span></div></div>`;
  }
  $('step-demo').innerHTML=demo;
  const evidence=[
    ['Knowledge Agent가 생성한 실제 기록입니다. 핵심 주장 2개를 여러 표현으로 확장했습니다. 이 사례는 LEVEL 표현의 후보입니다.',[['가설',r.hypotheses+'개'],['초기 후보',r.initial_candidates+'개'],['후보',data.parent.id]],'framework/agents/strategy.py\n01_knowledge_strategies.json'],
    [loop?'새 진입식의 분위 문턱과 기존 스프레드 문턱 조합을 다시 재생했습니다. 순손익 최적화는 발굴 구간에 한정됩니다.':'이 기록은 초기 진입 조합을 탐색한 뒤 청산 카탈로그도 재생했습니다. 아래 주문·체결 수는 선택된 청산 설정으로 다시 만든 발굴 장부입니다.',[['탐색 조합',loop?r.child_trials:r.parent_trials],['발굴 날짜',dates(r.dates.discovery)],['청산 탐색',r.exit_search.cells+'개 설정']], 'framework/workflows/free_research.py\n_optimize_strategy() · _search_exit()'],
    ['피드백은 관측, 원인 후보, 다른 설명, 다음 재생에서 확인할 예측을 구분합니다. 저장된 설명은 에이전트의 진단이며 확인된 인과관계로 취급하지 않습니다.',[['정제 관점','FILLED_ONLY'],['이 분기의 제안',data.proposals.length+'개'],['표시한 제안','첫 번째 제안']], 'framework/agents/refinement.py\nfeedback_prompt() → hypothesis_prompt()'],
    ['Final 평가 대상을 Validation 성적으로 다시 걸러내지 않습니다. 이 실행에서는 Validation이 정제 중 다음 부모 선택에 이미 사용됐으므로, Validation 이전 동결로 표시하지 않습니다.',[['전체 동결',r.frozen_count+'개'],['Final 이전 동결',r.frozen_before_final?'예':'아니요'],['정제 중 Validation 사용',r.validation_used_during_refinement?'예':'아니요']], 'framework/workflows/free_research.py\n04_frozen_strategies.json'],
    ['표시된 완료 수는 각 전략의 summary.json 상태를 확인한 값입니다. Final·OOS2 결과는 에이전트 기억에 전달되지 않습니다. 선택적으로 실행하는 OOS2는 이 장면에서 생략했습니다.',[['Validation 완료',r.stage_states['05_validation'].BACKTEST_COMPLETE+'개'],['Final 완료',r.stage_states['06_final'].BACKTEST_COMPLETE+'개'],['기억 입력','동결 조건 + Validation']], 'framework/memory.py\nentries_from(run, frozen_units, validation_units)'],
  ][stage];
  $('evidence-text').textContent=evidence[0];
  $('evidence-values').innerHTML=evidence[1].map(([k,v])=>`<div><dt>${escape(k)}</dt><dd>${escape(v)}</dd></div>`).join('');
  $('evidence-source').textContent=evidence[2];
}
function renderLedger(){
  const row=data.ledger_rows[rowIndex];
  $('ledger-label').textContent=`${row.symbol} · ${row.date.slice(0,4)}.${row.date.slice(4,6)}.${row.date.slice(6)} · ${rowIndex+1}/${data.ledger_rows.length}`;
  $('previous-row').disabled=rowIndex===0;$('next-row').disabled=rowIndex===data.ledger_rows.length-1;
  $('order-timeline').innerHTML=`<div class="order-stops"><div>진입 결정<b>틱 ${number(row.entry_tick)}</b></div><div>매수 체결<b>틱 ${number(row.fill_tick)}</b></div><div>청산<b>틱 ${number(row.exit_tick)}</b></div></div>`;
  const fields=[['체결 수량',`${number(row.executed_quantity)}주`],['진입 가격',`${number(row.entry_price)}원`],['평균 청산 가격',`${Number(row.exit_price).toLocaleString('en-US',{maximumFractionDigits:2})}원`],['비용 반영 손익',`${Number(row.net_pnl_krw).toLocaleString('en-US',{maximumFractionDigits:2})}원`]];
  $('ledger-details').innerHTML=fields.map(([k,v])=>`<div><dt>${k}</dt><dd>${v}</dd></div>`).join('');
}
const catalogNumber=n=>Number(n).toLocaleString('en-US',{maximumSignificantDigits:4});
const catalogCodes=values=>values.map(x=>`<code>${escape(x)}</code>`).join('');
function catalogFields(fields){return `<dl class="catalog-fields">${fields.map(([k,v])=>`<div><dt>${escape(k)}</dt><dd>${escape(v)}</dd></div>`).join('')}</dl>`;}
function renderCatalog(){
  const c=data.catalog,featureMode=catalogMode==='features';
  document.querySelectorAll('[data-catalog-mode]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.catalogMode===catalogMode)));
  $('catalog-families').hidden=!featureMode;
  const family=c.families.find(f=>f.family===catalogFamily);
  const items=featureMode?c.features.filter(f=>f.family===catalogFamily):c.operators;
  $('catalog-item-label').textContent=featureMode?'지표 선택':'연산자 선택';
  $('catalog-family-description').textContent=featureMode?family.observes:'연산자는 입력 값의 종류와 필수 인자를 정합니다. 숫자를 비교하면 참·거짓 조건이 되고, 조건끼리 다시 조합할 수 있습니다.';
  $('catalog-item').innerHTML=items.map(x=>`<option value="${escape(x.name||x.op)}">${escape(x.name||x.op)}</option>`).join('');
  $('catalog-item').value=featureMode?catalogFeature:catalogOperator;
  document.querySelectorAll('[data-catalog-family]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.catalogFamily===catalogFamily)));
  renderCatalogItem();
}
function renderCatalogItem(){
  const c=data.catalog,featureMode=catalogMode==='features';
  const profileDates=[...new Set(c.profile.date_range)].map(d=>`${d.slice(0,4)}.${d.slice(4,6)}.${d.slice(6)}`).join(' ~ ');
  const item=featureMode?c.features.find(f=>f.name===catalogFeature):c.operators.find(o=>o.op===catalogOperator);
  let content='';
  if(featureMode){
    const stats=item.observed,policy=item.threshold_policy;
    const labels={rolling_prior_100_ticks_quantile:'직전 100틱 분위 문턱',literal:'숫자 문턱',execution_only:'실행값 · 직접 비교 제외',derived_input_only:'다른 식의 입력으로 사용',derived_duplicate:'중복 지표 · 직접 비교 제외'};
    let profile='<p>이 지표의 관측 범위는 현재 profile에 없습니다.</p>';
    if(stats){
      const span=stats.max-stats.min,left=span?100*(stats.p1-stats.min)/span:0,width=span?100*(stats.p99-stats.p1)/span:100;
      profile=`<div class="profile-scale" aria-hidden="true"><i style="left:${left}%;width:${width}%"></i></div><div class="profile-endpoints"><span>최소 ${catalogNumber(stats.min)}</span><span>최대 ${catalogNumber(stats.max)}</span></div>${catalogFields([['1% · 99% 분위',`${catalogNumber(stats.p1)} · ${catalogNumber(stats.p99)}`],['관측',`${number(stats.observations)}개 · ${stats.cases}개 사례`]])}<p>막대는 전체 범위 안의 1~99% 분위 구간입니다.</p>`;
    }
    content=`<div class="catalog-definition"><span class="role">지표 정의 · ${escape(item.family)}</span><h3>${escape(item.name)}</h3><p>${escape(item.observable_description)}</p>${catalogFields([['값의 종류',item.value_type==='numeric'?'numeric · 숫자':item.value_type],['단위',item.unit],['과거 범위',`${item.lookback} ${item.time_basis} · 현재 관측 ${item.current_included?'포함':'제외'}`],['정의 버전',item.definition_id]])}<div class="catalog-dependencies"><small>필요 데이터</small><div class="catalog-code-list">${catalogCodes(item.dependencies)}</div></div></div><div class="catalog-context"><article><h4>관측 profile</h4><small>측정 데이터 ${profileDates}<br>${escape(c.profile.id)}</small>${profile}</article><article><h4>사용 규칙</h4><div class="catalog-policy">${policy.allowed.map(x=>`<span>${escape(labels[x]||x)}</span>`).join('')}</div><p>${escape(policy.note)}</p>${policy.duplicate_of?`<p>대신 쓰는 지표: <code>${escape(policy.duplicate_of)}</code></p>`:''}</article></div>`;
  }else{
    const inputs=Object.entries(item.inputs);
    const domains=Object.entries(item.domains);
    content=`<div class="catalog-definition"><span class="role">연산자 정의</span><h3>${escape(item.op)}</h3><p>${escape(item.doc)}</p><div class="operator-signature"><div><small>INPUT</small>${inputs.length?inputs.map(([k,v])=>`<span><code>${escape(k)}</code> ${escape(v)}</span>`).join(''):'<span>하위 표현식 없음</span>'}</div><span aria-hidden="true">→</span><div><small>OUTPUT</small><strong>${escape(item.output)}</strong></div></div>${catalogFields([['필수 인자',item.required.join(', ')],['시간 연산',item.temporal?'예':'아니요'],['문턱을 받는 인자',item.thresholds.join(', ')||'없음']])}</div><div class="catalog-context operator-context"><article><h4>인자의 허용값</h4>${domains.length?domains.map(([k,v])=>`<p><code>${escape(k)}</code></p><div class="catalog-code-list">${catalogCodes(v)}</div>`).join(''):'<p>별도로 나열된 선택값이 없습니다. 필수 인자와 입력 타입은 따릅니다.</p>'}</article><article><h4>표현식의 연결 규칙</h4><p>각 연산자의 출력이 다음 연산자의 입력 타입에 맞아야 합니다. 예를 들어 <code>compare</code>는 숫자를 받아 참·거짓을 내고, <code>all</code>은 참·거짓 조건들을 받습니다.</p></article></div>`;
  }
  $('catalog-detail').innerHTML=content+'<details><summary>에이전트가 읽는 항목 JSON</summary><pre></pre></details>';
  $('catalog-detail').querySelector('pre').textContent=JSON.stringify(item,null,2);
}
function assemblyStep(step){
  $('catalog-assembly').dataset.step=step;
  document.querySelectorAll('[data-build-step]').forEach(b=>{b.setAttribute('aria-pressed',String(Number(b.dataset.buildStep)===step));b.classList.toggle('reached',Number(b.dataset.buildStep)<=step);});
  $('assembly-caption').textContent=[
    'primitive가 체결 흐름과 호가 불균형 변화의 값을 각각 읽습니다. 둘 다 아직 숫자입니다.',
    'compare가 각 숫자를 자기 지표의 Q85와 비교합니다. 결과는 각각 참 또는 거짓입니다.',
    'all이 두 조건을 묶습니다. 이 핵심 조건에 기록된 스프레드 조건을 더한 전체 진입식이 발굴 구간 탐색으로 넘어갑니다.',
  ][step-1];
}
function stopAssembly(){assemblyTimers.forEach(clearTimeout);assemblyTimers=[];$('catalog-replay').disabled=false;$('catalog-replay').textContent='조합 과정 재생 ↻';}
function playAssembly(){
  stopAssembly();assemblyStep(1);$('catalog-replay').disabled=true;$('catalog-replay').textContent='조합 과정 재생 중';
  assemblyTimers=[setTimeout(()=>assemblyStep(2),2500),setTimeout(()=>assemblyStep(3),5000),setTimeout(stopAssembly,7500)];
}
function populateCatalog(){
  const c=data.catalog;
  $('catalog-counts').textContent=`${c.families.length}개 묶음 · ${c.features.length}개 지표 · ${c.operators.length}개 연산자`;
  $('feature-count').textContent=c.features.length;$('operator-count').textContent=c.operators.length;
  $('catalog-families').innerHTML=c.families.map(f=>`<button type="button" data-catalog-family="${escape(f.family)}" aria-pressed="false"><span>${escape(f.observes.split(' — ')[0])}</span><small>${f.features.length}</small></button>`).join('');
  $('catalog-entry-prices').innerHTML=catalogCodes(c.entry_prices);
  $('catalog-exits').innerHTML=catalogCodes(Object.keys(c.exit_catalog.upper));
  $('catalog-exit-json').textContent=JSON.stringify(c.exit_catalog,null,2);
  renderCatalog();assemblyStep(3);
  if(!reduced){const observer=new IntersectionObserver(entries=>{if(entries[0].isIntersecting){playAssembly();observer.disconnect();}},{threshold:.65});observer.observe($('catalog-assembly'));}
}
function populate(){
  const r=data.record;
  $('checked-date').textContent=data.meta.source_checked_at.slice(0,10).replaceAll('-','.');
  $('parent-id').textContent=data.parent.id;$('child-id').textContent=data.child.id;
  $('parent-expression').textContent=JSON.stringify({entry_expression:data.parent.expression,parameters:data.parent.parameters},null,2);
  $('child-expression').textContent=JSON.stringify({entry_expression:data.child.expression,parameters:data.child.parameters},null,2);
  $('feedback-observation').textContent='저장된 피드백은 최근 5틱 가격 변화의 중간 구간까지는 순손익이 나아졌지만, 최상위 구간에서는 다시 악화됐다고 기록했습니다.';
  $('feedback-rival').textContent=data.feedback.rival_explanation;
  $('feedback-full').textContent=data.feedback.observation+'\n\n'+data.feedback.loss_mechanism+'\n\n'+data.feedback.prediction;
  $('ledger-counts').innerHTML=[['진입 결정',r.counts.scorable],['제출 주문',r.counts.orders],['체결',r.counts.fills]].map(([label,n])=>`<div><strong>${number(n)}</strong>${label}</div>`).join('');
  $('record-source').textContent=data.meta.run_id;
  $('source-files').innerHTML=[...data.meta.source_files,...data.meta.artifacts].map(x=>`<div class="source-row"><span>${escape(x.path)}</span><code title="${x.sha256}">${x.sha256.slice(0,20)}</code></div>`).join('');
  populateCatalog();renderLedger();setTime(0);
}
document.querySelectorAll('[data-catalog-mode]').forEach(b=>b.addEventListener('click',()=>{catalogMode=b.dataset.catalogMode;renderCatalog();}));
$('catalog-families').addEventListener('click',event=>{const b=event.target.closest('[data-catalog-family]');if(!b)return;catalogFamily=b.dataset.catalogFamily;catalogFeature=data.catalog.families.find(f=>f.family===catalogFamily).features[0];renderCatalog();});
$('catalog-item').addEventListener('change',event=>{if(catalogMode==='features')catalogFeature=event.target.value;else catalogOperator=event.target.value;renderCatalogItem();});
$('step-demo').addEventListener('click',async event=>{
  const link=event.target.closest('[data-catalog-feature]');if(!link)return;
  catalogMode='features';catalogFeature=link.dataset.catalogFeature;catalogFamily=data.catalog.features.find(f=>f.name===catalogFeature).family;renderCatalog();playback(false);
  if(document.fullscreenElement){event.preventDefault();await document.exitFullscreen();location.hash='catalog';$('catalog').scrollIntoView();}
});
$('catalog-replay').addEventListener('click',playAssembly);
document.querySelectorAll('[data-build-step]').forEach(b=>b.addEventListener('click',()=>{stopAssembly();assemblyStep(Number(b.dataset.buildStep));}));
$('play').addEventListener('click',()=>{if(time>=30)setTime(0);playback(!playing);});
$('restart').innerHTML=icon('restart');$('restart').addEventListener('click',()=>{setTime(0);playback(true);});
$('fullscreen').innerHTML=icon('expand')+'<span>전체화면</span>';
$('fullscreen').addEventListener('click',async()=>{
  try{if(document.fullscreenElement)await document.exitFullscreen();else await $('arte-monitor').requestFullscreen();}catch(error){console.warn('Fullscreen unavailable.',error);}
});
document.addEventListener('fullscreenchange',()=>{
  const full=!!document.fullscreenElement;$('fullscreen').innerHTML=icon(full?'collapse':'expand')+`<span>${full?'화면 줄이기':'전체화면'}</span>`;
  $('fullscreen').setAttribute('aria-label',full?'전체화면 닫기':'ARTE 전체화면');
});
$('scrubber').addEventListener('input',event=>{playback(false);setTime(Number(event.target.value)/100);});
$('speed').addEventListener('change',event=>{speed=Number(event.target.value);});
for(const [id,delta]of[['previous-row',-1],['next-row',1]])$(id).addEventListener('click',()=>{rowIndex=Math.max(0,Math.min(data.ledger_rows.length-1,rowIndex+delta));renderLedger();});
document.querySelectorAll('.fallback-stages [data-stage]').forEach(el=>el.addEventListener('click',()=>selectStage(Number(el.dataset.stage))));
new IntersectionObserver(entries=>{visible=entries[0].isIntersecting;},{threshold:.1}).observe($('arte-monitor'));
function animate(now){
  const dt=Math.min((now-previous)/1000,.1);previous=now;
  if(!document.hidden){
    if(data&&playing&&visible){setTime(time+dt*speed);if(time>=30)playback(false);}
    scene?.render();
  }
  requestAnimationFrame(animate);
}
async function initialize(){
  playback(playing);
  try{
    const response=await fetch('./data/story.json?v=arte-2');if(!response.ok)throw new Error(`기록 응답 ${response.status}`);
    data=await response.json();populate();window.__arteDataReady=true;
  }catch(error){$('load-error').hidden=false;$('load-error').textContent='사례를 불러오지 못했습니다. '+error.message;$('play').disabled=true;$('scrubber').disabled=true;return;}
  try{
    const {createArteScene}=await import('./scene.js?v=arte-1');scene=createArteScene($('arte-scene'),selectStage,data.record);scene.select(0);scene.setTime(0);window.__arteReady=true;
  }catch(error){$('arte-scene').querySelector('canvas')?.remove();$('fallback').hidden=false;console.warn('3D unavailable; saved records remain available.',error);}
  requestAnimationFrame(animate);
}
initialize();
