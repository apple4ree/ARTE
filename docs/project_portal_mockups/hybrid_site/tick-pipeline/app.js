const $ = id => document.getElementById(id);
const number = value => Number(value).toLocaleString('en-US');
const fixed = (value, digits = 2) => value == null || !Number.isFinite(value) ? '결측' : Number(value).toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits });
const bytes = value => (value / 1024).toFixed(1) + ' KB';
const escape = value => String(value).replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char]));
const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
const controlIcons = {"pause": "<path d=\"M8 5v14M16 5v14\"/>", "play": "<path d=\"m8 5 11 7-11 7Z\"/>", "expand": "<path d=\"M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5\"/>", "collapse": "<path d=\"M3 8h5V3m8 0v5h5M8 21v-5H3m18 0h-5v5\"/>", "restart": "<path d=\"M4 10a8 8 0 1 1 1 8M4 4v6h6\"/>", "plus": "<path d=\"M12 5v14M5 12h14\"/>", "down": "<path d=\"M12 3v14m-5-5 5 5 5-5M5 21h14\"/>", "arrow": "<path d=\"M5 12h14m-5-5 5 5-5 5\"/>"};
const controlLabel=(icon,text)=>`<svg class="ui-icon" viewBox="0 0 24 24" aria-hidden="true">${controlIcons[icon]}</svg><span>${text}</span>`;
let dataset,pipeline,current=0,position=0,speed=1,selectedStage=0;
let playing=!reduced,mode='journey',journeyTime=0,monitorVisible=true;
const stageStarts=[0,3.6,7,12,17],stageScenes=[1.4,5.4,10,15.5,19.5];
const clamp=value=>Math.max(0,Math.min(1,value));
const artifacts={
  events:{name:'원본 이벤트',detail:'호가 + 체결 · 원본 시각',icon:'events',color:'#dce8cf'},
  quote:{name:'호가',detail:'10단계 가격·잔량 + 시각',icon:'quote',color:'#80d7c2'},
  trade:{name:'체결',detail:'체결가·수량·방향 + 시각',icon:'trade',color:'#efbc85'},
  valid:{name:'유효 호가',detail:'거래시간·가격 검사 통과',icon:'quote',color:'#80d7c2'},
  array:{name:'정렬된 배열',detail:'호가별 가격·잔량·체결량',icon:'array',color:'#80d7c2'},
  feature:{name:'계산된 지표',detail:'호가 불균형·스프레드·잔량',icon:'feature',color:'#d1edaa'},
  npz:{name:'NPZ',detail:'정렬된 배열 → 백테스트',icon:'array',color:'#80d7c2'},
  parquet:{name:'Parquet',detail:'계산된 지표 → 조회·분석',icon:'parquet',color:'#d1edaa'},
};
const stagePorts=[
  {input:[['events','원본 Parquet 파일']],output:[['quote','02 정제로'],['trade','03 시간 정렬로']]},
  {input:[['quote','01 수집 원본에서']],output:[['valid','03 시간 정렬로']]},
  {input:[['valid','02 정제에서'],['trade','01 수집 원본에서']],output:[['array','04 지표 계산 + 05 NPZ 저장으로']]},
  {input:[['array','03 시간 정렬에서']],output:[['feature','05 Parquet 저장으로']]},
  {input:[['feature','04 지표 계산에서'],['array','03 시간 정렬에서']],output:[['npz','백테스트에서 재사용'],['parquet','조회·비교·집계에 사용']]},
];
function stages(m, frame) {
  return [
    { title: '수집 원본', description: '수집된 Parquet에는 호가와 체결 이벤트가 함께 들어 있습니다. 데이터 종류를 구분하고 원본 시각과 가격·수량을 읽습니다.',
      facts: [['원본 호가', number(m.quote_rows) + '건'], ['원본 체결', number(m.trade_rows) + '건'], ['원본 파일', (m.source_bytes / 1e6).toFixed(1) + ' MB']], source: 'framework/data.py\n_load_parquet()' },
    { title: '유효한 호가만 남기기', description: '09:00 이상, 15:20 미만의 호가를 선택합니다. 가격이 양수이고 매도호가가 매수호가보다 높은 관측을 남깁니다.',
      facts: [['시간 범위 밖 호가', number(m.out_of_session_quotes) + '건'], ['장중 무효 호가', number(m.invalid_session_quotes) + '건'], ['유효 호가', number(m.valid_quote_rows) + '건']], source: 'framework/data.py\nSESSION_START ≤ time < SESSION_END' },
    { title: '호가에 체결을 연결', description: '시간순 호가를 기준으로 각 체결을 체결 시각 이상의 첫 호가에 배정합니다. 해당 호가까지 발생한 매수·매도 체결량을 집계합니다.',
      facts: [['정렬된 호가 인덱스', number(frame.tick)], ['구간 매수 체결량', number(frame.buy_volume) + '주'], ['구간 매도 체결량', number(frame.sell_volume) + '주']], source: 'framework/data.py\nsearchsorted(..., side="left")' },
    { title: '같은 정의로 계산', description: '공통 Catalog가 호가 불균형, 스프레드, 10단계 잔량을 계산합니다. 원본 필드가 부족하면 관련 지표를 제외하고 이유를 남깁니다.',
      facts: [['호가 불균형', fixed(frame.features.book_imbalance, 4)], ['스프레드', fixed(frame.features.spread_bps, 3) + ' bps'], ['샘플 계산 지표', m.features.length + '개']], source: 'framework/catalog/features.py\ncompute_features()' },
    { title: '저장한 뒤, 서로 다른 일에', description: '시간 정렬에서 만든 배열은 NPZ로 재사용합니다. 계산된 지표는 Parquet 표로 모아 필요한 종목·날짜를 조회합니다.',
      facts: [['샘플 저장 행', number(m.sample_quotes) + '행'], ['배열 파일', bytes(m.artifacts[0].bytes)], ['지표 파일', bytes(m.artifacts[1].bytes)]], source: 'framework/data.py · featureprofile.py\n샘플: pipeline_site/export_sample.py' },
  ];
}

const shortNames=['수집 원본','정제','시간 정렬','지표 계산','적재·활용'];
const summaries=[
  '원본 이벤트를 호가와 체결로 나눕니다.',
  '거래시간·가격·호가 관계를 확인해 유효 호가만 남깁니다.',
  '체결을 해당 호가에 연결해 매수·매도 체결량을 합칩니다.',
  '정렬된 배열에서 호가 불균형·스프레드·잔량을 계산합니다.',
  '배열은 NPZ로 재사용하고, 지표는 Parquet으로 조회합니다.',
];
function selectStage(stage,seek=true){
  if(seek&&mode==='journey'){
    journeyTime=stageScenes[stage];togglePlayback(false);pipeline?.setJourney(journeyTime);updateTransport();
  }
  selectedStage=stage;pipeline?.select(stage);
  document.querySelectorAll('[data-stage]').forEach(button=>button.setAttribute('aria-pressed',String(Number(button.dataset.stage)===stage)));
  renderFacts();renderDemo();
}
function updateTransport(){
  if(!dataset)return;
  const f=dataset.frames[current],guided=mode==='journey';
  $('scrubber').max=guided?2000:dataset.frames.length-1;
  $('scrubber').value=guided?Math.round(journeyTime*100):current;
  $('scrubber').setAttribute('aria-label',guided?'처리 과정의 장면':'재생할 호가 시점');
  $('scrubber').setAttribute('aria-valuetext',guided?`${journeyTime.toFixed(1)}초, ${shortNames[selectedStage]}`:`${f.clock}, ${current+1}번째 호가`);
  $('clock').textContent=guided?`처리 과정 ${journeyTime.toFixed(1).padStart(4,'0')} / 20초`:f.clock+' KST';
  $('frame-counter').textContent=guided?'같은 호가를 끝까지 추적':`${current+1} / ${dataset.frames.length} 호가`;
  if($('selected-quote').dataset.index!==String(current)){
    $('selected-quote').innerHTML=`<b>#${current+1}</b><span>${f.clock.slice(0,12)}</span>`;
    $('selected-quote').dataset.index=current;
  }
  $('selected-quote').title=`정렬된 호가 인덱스 ${f.tick} · ${f.clock} KST`;
  $('previous-quote').disabled=current===0;$('next-quote').disabled=current===dataset.frames.length-1;
  $('pipeline-monitor').dataset.mode=mode;
  const end=stageStarts[selectedStage+1]??20;
  $('stage-demo').style.setProperty('--step-progress',guided?clamp((journeyTime-stageStarts[selectedStage])/(end-stageStarts[selectedStage])):1);
  $('stage-demo').style.setProperty('--result-progress',guided?clamp((journeyTime-14)/1.5):1);
}
function setJourney(time){
  journeyTime=Math.max(0,Math.min(20,time));
  const stage=stageStarts.findLastIndex(start=>journeyTime>=start);
  if(stage!==selectedStage)selectStage(stage,false);
  pipeline?.setJourney(journeyTime);updateTransport();
}
const packedSeconds=value=>{const s=String(value).padStart(12,'0');return Number(s.slice(0,2))*3600+Number(s.slice(2,4))*60+Number(s.slice(4,6))+Number(s.slice(6))/1e6;};
function renderDemo(){
  if(!dataset)return;
  const f=dataset.frames[current],fmt=number;
  const bid=fmt(f.bid_qty[0]),ask=fmt(f.ask_qty[0]);
  const field=(name,value,kind='')=>`<div class="demo-field ${kind}"><span>${name}</span><strong>${value}</strong></div>`;
  let html='';
  if(selectedStage===0){
    html=`<div class="demo-fields">${field('매수 1호가',fmt(f.bid_price[0])+'원','bid-color')}${field('매도 1호가',fmt(f.ask_price[0])+'원','ask-color')}${field('같은 구간의 체결',f.trades.length+'건')}</div>`;
  }else if(selectedStage===1){
    const rejected=dataset.rejected_example[0],stamp=String(rejected.local_time).padStart(12,'0');
    const rules=[['거래시간',f.local_time>=90000000000&&f.local_time<152000000000],['양수 가격',f.bid_price[0]>0&&f.ask_price[0]>0],['매도 > 매수',f.ask_price[0]>f.bid_price[0]]];
    html=`<div class="filter-rules">${rules.map(([name,ok])=>`<span class="${ok?'rule-pass':'rule-fail'}"><i aria-hidden="true"></i>${name}<b>${ok?'통과':'제외'}</b></span>`).join('')}</div><small class="rejected-example">별도 장전 원본 예시 ${stamp.slice(0,2)}:${stamp.slice(2,4)}:${stamp.slice(4,6)} → 거래시간 밖으로 제외</small>`;
  }else if(selectedStage===2){
    const previous=dataset.frames[Math.max(0,current-1)];
    const trades=dataset.events.filter(e=>e.data_type===11&&e.current_price>0&&[1,2].includes(e.askbid_type)&&(!current||e.local_time>previous.local_time)&&e.local_time<=f.local_time);
    const start=packedSeconds(current?previous.local_time:(trades[0]?.local_time??f.local_time)),duration=Math.max(.000001,packedSeconds(f.local_time)-start);
    const dots=trades.map(e=>`<circle cx="${(12+clamp((packedSeconds(e.local_time)-start)/duration)*330).toFixed(2)}" cy="${e.askbid_type===2?12:28}" r="3" fill="${e.askbid_type===2?'#81dfc6':'#f0be83'}"><title>${e.trading_volume}주 · ${e.local_time}</title></circle>`).join('');
    html=`<div class="align-demo"><div class="trade-timeline"><svg viewBox="0 0 360 40" preserveAspectRatio="none" role="img" aria-label="이전 호가 이후 체결을 선택 호가에 연결"><path d="M12 20H344"/><path class="quote-boundary" d="M344 4V36"/>${dots}</svg><div><span>${previous.clock.slice(0,12)}</span><b>${f.clock.slice(0,12)}</b></div></div><div class="array-row"><span>호가 #${current+1}</span><b class="bid-color">매수 ${fmt(f.buy_volume)}주</b><b class="ask-color">매도 ${fmt(f.sell_volume)}주</b></div></div>`;
  }else if(selectedStage===3){
    html=`<div class="calculation-demo"><div class="fraction"><span><b class="bid-color">${bid}</b> − <b class="ask-color">${ask}</b></span><span><b class="bid-color">${bid}</b> + <b class="ask-color">${ask}</b></span></div><span class="equals">=</span><strong class="calculation-result">${fixed(f.features.book_imbalance,4)}</strong><span class="calculation-label">호가 불균형<small>1호가 매수·매도 잔량으로 계산</small></span></div>`;
  }else{
    html=`<div class="storage-demo"><a href="./data/book-sample.npz" download><span class="mint-route">NPZ</span><b>[가격 · 잔량 · 체결량]</b><small>배열 재사용 → 백테스트 입력</small></a><a href="./data/features-sample.parquet" download><span class="lime-route">Parquet</span><b>${f.clock.slice(0,12)} │ ${fixed(f.features.book_imbalance,4)}</b><small>지표 열 선택 → 조회·분석</small></a></div>`;
  }
  $('stage-demo').innerHTML=html;$('stage-demo').dataset.stage=selectedStage;updateTransport();
}
function renderFacts(){
  if(!dataset)return;
  const f=dataset.frames[current],m=dataset.meta,stage=stages(m,f)[selectedStage];
  $('monitor-stage-id').textContent=`0${selectedStage+1}`;
  $('monitor-title').textContent=stage.title;
  $('monitor-description').textContent=summaries[selectedStage];
  const io=stagePorts[selectedStage];
  const chips=side=>io[side].map(([key])=>`<span style="color:${artifacts[key].color}">${artifacts[key].name}</span>`).join('<i>+</i>');
  $('monitor-io').innerHTML=`<div><small>INPUT</small>${chips('input')}</div><b aria-hidden="true"><svg class="ui-icon" viewBox="0 0 24 24">${controlIcons.arrow}</svg></b><div><small>OUTPUT</small>${chips('output')}</div>`;
  $('monitor-facts').innerHTML=stage.facts.map(([key,value])=>`<div><dt>${escape(key)}</dt><dd>${escape(value)}</dd></div>`).join('');
  const evidence=[
    `${f.clock} · 원본은 data_type 12(호가)와 11(체결)을 구분합니다.`,
    `매수 ${number(f.bid_price[0])}원 > 0, 매도 ${number(f.ask_price[0])}원 > 매수. 제외되는 호가는 별도의 실제 장전 원본 예시입니다.`,
    `이 호가 구간의 체결 ${f.trades.length}건. 매수 ${number(f.buy_volume)}주, 매도 ${number(f.sell_volume)}주를 연결합니다.`,
    `(${number(f.bid_qty[0])} − ${number(f.ask_qty[0])}) ÷ (${number(f.bid_qty[0])} + ${number(f.ask_qty[0])}) = ${fixed(f.features.book_imbalance,4)}`,
    `다운로드는 ${m.sample_quotes}개 호가의 샘플입니다. NPZ는 배열 8개, Parquet은 종목·날짜·시각과 지표 4개를 담습니다.`,
  ];
  $('monitor-evidence').textContent=stage.description+' '+evidence[selectedStage];
  $('monitor-source').textContent=stage.source;
}
function updateFrame(index) {
  current = Math.max(0, Math.min(dataset.frames.length - 1, index));
  const frame = dataset.frames[current];
  updateTransport();
  const fields = {
    data_type: 12, local_time: frame.local_time,
    bid1_price: frame.bid_price[0], ask1_price: frame.ask_price[0],
    bid1_quantity: frame.bid_qty[0], ask1_quantity: frame.ask_qty[0],
  };
  $('raw-record').innerHTML = '{\n' + Object.entries(fields).map(([key, value], i, items) => `  <span class="json-key">"${key}"</span>: <span class="json-value">${escape(value)}</span>${i < items.length - 1 ? ',' : ''}`).join('\n') + '\n}';
  $('trade-count').textContent = frame.trades.length + '건';
  $('trade-list').innerHTML = frame.trades.length ? frame.trades.map(trade => `<div class="trade-item"><span class="${trade.side === 2 ? 'bid-color' : 'ask-color'}">${trade.side === 2 ? '매수' : '매도'}</span><span>${number(trade.price)}원</span><span>${number(trade.volume)}주</span></div>`).join('') : '<span>이 호가 구간에는 체결이 없음</span>';
  const max = Math.max(...frame.bid_qty, ...frame.ask_qty, 1);
  $('orderbook').innerHTML = frame.bid_price.map((price, i) => `<div class="book-row"><div class="book-bar"><i style="width:${frame.bid_qty[i] / max * 100}%"></i><span>${number(frame.bid_qty[i])}</span></div><div class="book-price"><span>${number(price)}</span><span>${number(frame.ask_price[i])}</span></div><div class="book-bar ask"><i style="width:${frame.ask_qty[i] / max * 100}%"></i><span>${number(frame.ask_qty[i])}</span></div></div>`).join('');
  $('spread-won').textContent = number(frame.ask_price[0] - frame.bid_price[0]) + '원';
  const imbalance = frame.features.book_imbalance;
  $('imbalance').textContent = fixed(imbalance, 4);
  $('imbalance-mark').style.left = (imbalance == null ? 50 : (imbalance + 1) * 50) + '%';
  $('feature-values').innerHTML = [
    ['스프레드', fixed(frame.features.spread_bps, 3) + ' bps'],
    ['매수 10단계 잔량', number(frame.features.bid_depth_total_10) + '주'],
    ['매도 10단계 잔량', number(frame.features.ask_depth_total_10) + '주'],
  ].map(([key, value]) => `<div><dt>${key}</dt><dd>${value}</dd></div>`).join('');
  renderFacts();
  pipeline?.setFrame(current,dataset);renderDemo();
}

function togglePlayback(value){
  playing=value;pipeline?.setRunning(playing);
  $('play').innerHTML=controlLabel(playing?'pause':'play',playing?'일시정지':mode==='journey'&&journeyTime>=20?'다시 보기':'재생');
  $('play').setAttribute('aria-label',playing?'재생 일시정지':'데이터와 그림 재생');
  $('pipeline-monitor').classList.toggle('paused',!playing);
}
document.querySelectorAll('.fallback-stages [data-stage]').forEach(button=>button.addEventListener('click',()=>selectStage(Number(button.dataset.stage))));
$('play').addEventListener('click',()=>{
  if(mode==='journey'&&journeyTime>=20)setJourney(0);
  togglePlayback(!playing);
});
$('restart').addEventListener('click',()=>{
  if(!dataset)return;
  pipeline?.restart();
  if(mode==='journey')setJourney(0);else{position=0;updateFrame(0);}
  togglePlayback(true);
});
$('scrubber').addEventListener('input',event=>{
  if(!dataset)return;
  togglePlayback(false);
  if(mode==='journey')setJourney(Number(event.target.value)/100);
  else{updateFrame(Number(event.target.value));position=dataset.frames[current].time_s-dataset.frames[0].time_s;}
});
function setMode(next){
  if(!dataset||mode===next)return;
  mode=next;
  $('mode-journey').setAttribute('aria-pressed',String(mode==='journey'));
  $('mode-replay').setAttribute('aria-pressed',String(mode==='replay'));
  if(mode==='journey')setJourney(0);else{pipeline?.setJourney(null);position=dataset.frames[current].time_s-dataset.frames[0].time_s;}
  updateTransport();togglePlayback(!reduced);
}
$('mode-journey').addEventListener('click',()=>setMode('journey'));
$('mode-replay').addEventListener('click',()=>setMode('replay'));
for(const [id,delta] of [['previous-quote',-1],['next-quote',1]])$(id).addEventListener('click',()=>{
  if(!dataset)return;
  updateFrame(current+delta);position=dataset.frames[current].time_s-dataset.frames[0].time_s;
  if(mode==='journey')setJourney(0);else togglePlayback(false);
});
$('speed').addEventListener('change',event=>{speed=Number(event.target.value);});
$('fullscreen').addEventListener('click',async()=>{
  try{if(document.fullscreenElement)await document.exitFullscreen();else await $('pipeline-monitor').requestFullscreen();}
  catch(error){console.warn('Fullscreen unavailable.',error);}
});
document.addEventListener('fullscreenchange',()=>{
  $('fullscreen').innerHTML=controlLabel(document.fullscreenElement?'collapse':'expand',document.fullscreenElement?'화면 줄이기':'전체화면');
  $('fullscreen').setAttribute('aria-label',document.fullscreenElement?'전체화면 닫기':'파이프라인 전체화면');
});
let last=performance.now();
const monitorObserver=new IntersectionObserver(entries=>{monitorVisible=entries[0].isIntersecting;},{threshold:.1});monitorObserver.observe($('pipeline-monitor'));
function animate(now){
  const elapsed=Math.min((now-last)/1000,.1);last=now;
  if(!document.hidden){
    if(dataset&&playing&&monitorVisible){
      if(mode==='journey'){
        setJourney(journeyTime+elapsed*speed);
        if(journeyTime>=20)togglePlayback(false);
      }else{
        position+=elapsed*speed;
        const frames=dataset.frames,total=dataset.meta.sample_seconds;
        if(position>total+.5){position=0;updateFrame(0);}
        const time=frames[0].time_s+position;let next=current;
        while(next<frames.length-1&&frames[next+1].time_s<=time)next++;
        if(next!==current)updateFrame(next);
      }
    }
    pipeline?.render(elapsed*speed);
  }
  requestAnimationFrame(animate);
}
async function initialize() {
  try {
    const response = await fetch('./data/sample.json');
    if (!response.ok) throw new Error(`데이터 파일 응답 ${response.status}`);
    dataset = await response.json();
    const m = dataset.meta;
    $('source-rows').textContent = number(m.source_rows);
    $('source-columns').textContent = m.source_columns;
    $('scrubber').max = dataset.frames.length - 1;
    $('npz-size').textContent = bytes(m.artifacts[0].bytes);
    $('parquet-size').textContent = bytes(m.artifacts[1].bytes);
    const provenance = [
      ['원본 파일', m.source_file], ['원본 SHA-256', m.source_sha256],
      ['샘플 구간 / KST', dataset.frames[0].clock + ' ~ ' + dataset.frames.at(-1).clock],
      ['샘플 입력', `${m.sample_events}개 이벤트 / ${m.sample_quotes}개 유효 호가 / ${fixed(m.sample_seconds, 3)}초`],
      ['계산 정의', m.catalog_hash], ['캐시 스키마', m.cache_schema],
      ...m.features.map(feature => [feature.name, feature.definition_id + ' · ' + feature.unit]),
      ...m.artifacts.map(artifact => [artifact.name, 'SHA-256 ' + artifact.sha256]),
    ];
    $('provenance-values').innerHTML = provenance.map(([key, value]) => `<div><dt>${escape(key)}</dt><dd>${escape(value)}</dd></div>`).join('');
    updateFrame(Math.min(1,dataset.frames.length-1));
    position = dataset.frames[current].time_s - dataset.frames[0].time_s;
    selectStage(0,false);togglePlayback(playing);
    window.__pipelineReady = true;
  } catch (error) {
    $('load-error').hidden = false;
    $('load-error').textContent = '재생 데이터를 불러오지 못했습니다. ' + error.message + ' · 페이지를 새로고침해 주세요.';
    $('clock').textContent = '데이터 로드 실패';
    $('play').disabled = true;
    $('scrubber').disabled = true;
    console.error(error);
  }
  if(dataset){
    try{
      const {createPipeline}=await import('./scene.js?v=journey-8');
      pipeline=createPipeline($('monitor-scene'),selectStage);
      pipeline.setFrame(current,dataset);pipeline.select(selectedStage);pipeline.setJourney(journeyTime);pipeline.setRunning(playing);
      window.__monitorReady=true;
    }catch(error){
      $('monitor-scene').querySelector('canvas')?.remove();
      $('monitor-fallback').hidden=false;
      console.warn('WebGL unavailable; data views remain accessible.',error);
    }
  }
  requestAnimationFrame(animate);
}
initialize();
