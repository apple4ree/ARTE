(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const n = (v, d=0) => v == null ? '—' : Number(v).toLocaleString('ko-KR', {maximumFractionDigits:d});
  const won = v => v == null ? '—' : `${v > 0 ? '+' : ''}${n(v)}원`;
  const time = value => value ? new Date(value).toLocaleString('ko-KR', {timeZone:'Asia/Seoul', hour12:false}) : '미확인';
  const elapsed = seconds => seconds == null ? '미확인' : seconds < 60 ? `${Math.floor(seconds)}초 전` : seconds < 3600 ? `${Math.floor(seconds/60)}분 전` : `${Math.floor(seconds/3600)}시간 ${Math.floor(seconds%3600/60)}분 전`;
  const states = {RUNNING:'실행 중',COMPLETE:'종료됨',UNRESOLVED:'미완료',ERROR:'오류 종료',STOPPED:'중단됨'};
  const orderStates = {OPEN:'접수 완료',PARTIAL:'부분 체결',PENDING_SUBMIT:'전송 대기',CANCEL_PENDING:'취소 확인 중',UNKNOWN:'상태 확인 필요'};
  const reasons = {stop_bid_depth:'손절',horizon_bid_depth:'보유 시간 종료',exit_limit_timeout:'지정가 시간 초과',trailing_ask_queue:'추적 청산',session_end_bid_depth:'세션 종료',recovery_session_end:'복구 후 청산'};
  const eventNames = {RUN_START:'실행 시작',SESSION_READY:'거래 준비 완료',SESSION_END:'세션 종료 요청',SESSION_FINISHED:'세션 정리 종료',SESSION_INTERRUPTED:'세션 장애',ORDER_INTENT:'주문 생성',HTTP_WORK_QUEUED:'전송 대기',ORDER_SENT:'주문 전송',ORDER_ACK:'주문 접수',ORDER_REJECTED:'주문 거절',ORDER_UNKNOWN:'주문 상태 확인 필요',FILL:'체결 확인',BROKER_FILL_RECEIVED:'체결 통보 수신',POSITION_CLOSED:'보유 청산 완료',CANCEL_INTENT:'취소 요청',CANCEL_ACCEPTED:'취소 접수',CANCEL_CONFIRMED:'취소 확인',ENTRY_SIGNAL:'진입 신호',EXIT_TRIGGER:'청산 조건 발생',ACCOUNT_OBSERVED:'계좌 조회',ACCOUNT_RECONCILED:'계좌 일치 확인',ACCOUNT_RECONCILIATION_RESULT:'계좌 복구 확인',ACCOUNT_RECOVERY_STARTED:'계좌 복구 시작',FILL_RECOVERED_FROM_QUERY:'조회로 누락 체결 확인',ORDER_QUERY_APPLIED:'주문 조회 반영',FEED_CONNECTED:'시세 연결',FEED_DISCONNECTED:'시세 연결 끊김',NOTICE_DECODE_FAILED:'체결 통보 해석 실패',EXECUTION_STOPPED:'주문 실행부 종료',EXECUTION_STARTED:'주문 실행부 시작',EXECUTION_FEED_COMPLETE:'수신 종료',QUOTE_SUBSCRIBED:'호가 구독',ORDER_QUERY_FAILED:'주문 조회 실패',RECOVERY_FLAT_CONFIRMED:'복구 청산 확인',RECOVERY_FEED_ENDED:'복구 수신 종료',RECOVERY_EXIT_ENABLED:'복구 청산 시작',RESTORE_REQUIRES_RECONCILIATION:'저장 상태 복구·계좌 확인 대기',NOTICE_FORMAT_OBSERVED:'체결 형식 확인'};
  let paused = false, pending = false, selected = '', algorithm = '', sessions = [], selectionVersion = 0, last = null, receivedAt = 0, optionsKey = '', failed = false;

  const latencyLabels={receive_to_process_ms:'호가 수신 → 처리',decision_to_send_ms:'주문 결정 → 전송',order_ack_ms:'전송 → 접수 응답',cancel_confirmation_ms:'취소 요청 → 확인',api_http_roundtrip_ms:'API 왕복'};
  let bookSymbol='', bookKey='', bookOptionsKey='';
  const ms=v=>v==null?'미측정':`${n(v,1)} ms`;
  const quantity=v=>v==null?'—':`${n(v)}주`;
  const pnlClass=v=>v>0?'positive':v<0?'negative':'';
  const shortTime=value=>value?new Date(value).toLocaleTimeString('ko-KR',{timeZone:'Asia/Seoul',hour12:false}):'—';
  const operationEvent=e=>/FAIL|ERROR|UNKNOWN|DISCONNECT/.test(e.kind)||! /^(ORDER|CANCEL|FILL|BROKER_|POSITION|ENTRY|EXIT|HTTP_WORK)/.test(e.kind);
  Object.assign(eventNames,{SESSION_ERROR:'세션 오류',ACCOUNT_OBSERVATION_FAILED:'계좌 조회 실패',BROKER_BUYING_POWER:'매수 가능 수량 조회'});
  function put(id,value){$(id).textContent=value;}
  function el(tag,className='',value){const node=document.createElement(tag);node.className=className;if(value!=null)node.textContent=value;return node;}
  function row(cells){const tr=el('tr');cells.forEach(value=>{const td=el('td');if(value&&typeof value==='object'){td.textContent=value.text;td.className=value.className||'';}else td.textContent=value??'—';tr.append(td);});return tr;}
  function table(id,rows,columns,empty){const body=$(id);body.replaceChildren();if(!rows.length){const tr=el('tr'),td=el('td','empty-row',empty);td.colSpan=columns;tr.append(td);body.append(tr);}else rows.forEach(c=>body.append(row(c)));}
  const num=value=>({text:value,className:'num'});
  function svgEl(tag,attrs={},value){const e=document.createElementNS('http://www.w3.org/2000/svg',tag);Object.entries(attrs).forEach(([k,v])=>e.setAttribute(k,v));if(value!=null)e.textContent=value;return e;}

  function renderChart(points,available){
    const root=$('chart');root.replaceChildren();
    if(!available||!points.length){const label=available?'아직 청산된 거래가 없습니다':'저장 장부를 읽지 못했습니다';root.textContent=label;root.setAttribute('aria-label',label);return;}
    const svg=svgEl('svg',{viewBox:'0 0 740 210',preserveAspectRatio:'none'});
    const values=points.map(p=>p.pnl),minimum=Math.min(0,...values),maximum=Math.max(0,...values),span=Math.max(1,maximum-minimum),low=minimum-span*.12,high=maximum+span*.12;
    const first=points[0].utc_ns,lastStamp=points.at(-1).utc_ns;
    const x=i=>80+(lastStamp===first ? 0.5 : (points[i].utc_ns-first)/(lastStamp-first))*635,y=v=>170-(v-low)/(high-low)*140;
    for(let i=0;i<4;i++){const v=low+(high-low)*i/3;svg.append(svgEl('line',{x1:76,y1:y(v),x2:724,y2:y(v),class:'grid'}));svg.append(svgEl('text',{x:65,y:y(v)+4,'text-anchor':'end'},n(v)));}
    const d=points.map((p,i)=>i?`H${x(i)} V${y(p.pnl)}`:`M${x(i)},${y(p.pnl)}`).join(' '),loss=values.at(-1)<0;
    if(points.length>1){svg.append(svgEl('path',{d:`${d} L${x(points.length-1)},${y(0)} L${x(0)},${y(0)} Z`,fill:loss?'#eef5fe':'#fcf0f1'}));svg.append(svgEl('path',{d,class:`line${loss?' loss':''}`}));}
    points.forEach((p,i)=>{const dot=svgEl('circle',{cx:x(i),cy:y(p.pnl),r:points.length>50?2:3.5,fill:p.pnl<0?'#3676c7':'#c14a51'});dot.append(svgEl('title',{},`${time(p.utc_ns/1e6)} · ${won(p.pnl)}`));svg.append(dot);});
    svg.append(svgEl('text',{x:80,y:200},shortTime(first/1e6)));if(points.length>1)svg.append(svgEl('text',{x:715,y:200,'text-anchor':'end'},shortTime(lastStamp/1e6)));
    root.append(svg);root.setAttribute('aria-label',`최근 청산 ${points.length}개 기록, 누적 비교손익 ${won(points.at(-1).pnl)}`);
  }

  function renderLatency(data){
    const root=$('latency-chart');root.replaceChildren();const svg=svgEl('svg',{viewBox:'0 0 680 218',preserveAspectRatio:'none'});
    const entries=Object.entries(latencyLabels),max=Math.max(1,...entries.flatMap(([k])=>['p50','p95','p99'].map(p=>data[k][p]??0)));
    const start=139,width=488;for(let i=0;i<=4;i++){const x=start+width*i/4;svg.append(svgEl('line',{x1:x,y1:15,x2:x,y2:183,stroke:'#edf1f5'}));svg.append(svgEl('text',{x,y:209,'text-anchor':'middle'},`${n(max*i/4,1)}`));}
    entries.forEach(([key,label],index)=>{const y=29+index*34;svg.append(svgEl('text',{x:126,y:y+4,'text-anchor':'end'},label));const d=data[key];
      if(d.p95==null){svg.append(svgEl('text',{x:start+12,y:y+4},'미측정'));return;}
      svg.append(svgEl('line',{x1:start,y1:y,x2:start+width*(d.p99??d.p95)/max,y2:y,stroke:'#dce7f5','stroke-width':7,'stroke-linecap':'round'}));
      ['p99','p95','p50'].forEach(p=>{if(d[p]==null)return;const dot=svgEl('circle',{cx:start+width*d[p]/max,cy:y,r:p==='p95'?5:3.5,fill:{p50:'#bacfeb',p95:'#3182f6',p99:'#244773'}[p]});dot.append(svgEl('title',{},`${label} ${p}: ${ms(d[p])}`));svg.append(dot);});
    });root.append(svg);
    table('latencies',entries.map(([key,label])=>[label,num(n(data[key].n)),...['p50','p95','p99','max'].map(p=>num(n(data[key][p],1)))]),6,'측정값이 없습니다.');
  }

  function bar(root,label,value,total,detail,color=''){
    const header=el('div','bar-header');header.append(el('span','',label),el('strong','',detail));const track=el('div','bar-track');
    if(value!=null&&total>0){const fill=el('div',`bar-fill ${color}`);fill.style.width=`${Math.max(0,Math.min(100,value/total*100))}%`;track.append(fill);}
    root.append(header,track);
  }
  function renderExecution(s){
    const root=$('fill-bars');root.replaceChildren();let total=0,filled=0;
    const rows=[];for(const side of ['BUY','SELL']){const d=s.order_stats[side],label=side==='BUY'?'매수':'매도';if(!d)continue;total+=d.quantity;filled+=d.filled_quantity;
      bar(root,label,d.filled_quantity,d.quantity,`${n(d.filled_quantity)} / ${n(d.quantity)}주${d.quantity?` · ${n(d.filled_quantity/d.quantity*100,1)}%`:''}`,side.toLowerCase());
      rows.push([label,num(n(d.orders)),num(n(d.filled_orders)),num(n(d.cancelled)),num(n(d.rejected))]);}
    if(!rows.length)root.append(el('p','muted','저장 장부를 읽지 못했습니다.'));
    table('order-stats',rows,5,'주문 집계 미확인');put('fill-rate',total?`${n(filled/total*100,1)}%`:'—');
    const t=s.trade_stats;put('closed-count',t.closed==null?'—':`${n(t.closed)}건`);put('win-loss',t.closed==null?'—':`${n(t.wins)} / ${n(t.losses)} / ${n(t.flat)}`);put('average-pnl',t.closed?won(t.pnl/t.closed):'—');
  }
  function renderBook(){
    if(!last)return;const s=last,quotes=s.quotes||[];
    if(bookKey!==s.key){bookKey=s.key;bookSymbol=s.positions[0]?.symbol||s.closed_trades[0]?.symbol||quotes[0]?.symbol||'';}
    if(!quotes.some(q=>q.symbol===bookSymbol))bookSymbol=quotes[0]?.symbol||'';
    const options=JSON.stringify(quotes.map(q=>q.symbol).sort());if(options!==bookOptionsKey){$('book-symbol').replaceChildren();JSON.parse(options).forEach(symbol=>$('book-symbol').append(new Option(symbol,symbol)));bookOptionsKey=options;}
    $('book-symbol').value=bookSymbol;$('book-symbol').disabled=!quotes.length;
    const q=quotes.find(q=>q.symbol===bookSymbol),body=$('orderbook');body.replaceChildren();
    if(!q){put('spread','—');put('book-time','저장 호가 없음');table('orderbook',[],4,s.records_available?'저장된 호가가 없습니다.':'저장 장부를 읽지 못했습니다.');return;}
    const bid=q.bid_price[0],ask=q.ask_price[0];put('spread',bid>0&&ask>=bid?`${n(ask-bid)}원 · ${n((ask-bid)/bid*10000,1)}bp`:'미확인');put('book-time',`저장 ${time(q.received_utc_ns/1e6)}`);
    const maximum=Math.max(1,...q.bid_qty.filter(v=>v!=null),...q.ask_qty.filter(v=>v!=null));
    for(let i=0;i<Math.max(q.bid_price.length,q.ask_price.length);i++){
      const tr=row([num(n(q.bid_qty[i])),{text:n(q.bid_price[i]),className:'num side-buy'},{text:n(q.ask_price[i]),className:'num side-sell'},num(n(q.ask_qty[i]))]);
      [0,3].forEach((cell,j)=>{tr.children[cell].classList.add('depth');if(j)tr.children[cell].classList.add('ask');tr.children[cell].style.setProperty('--depth',`${Math.max(0,Math.min(100,((j?q.ask_qty[i]:q.bid_qty[i])??0)/maximum*100))}%`);});body.append(tr);
    }
  }
  function renderRuntime(s){
    put('cpu',s.runtime.cpu_percent_one_core==null?'미측정':`${n(s.runtime.cpu_percent_one_core,1)}%`);put('memory',s.runtime.rss_bytes==null?'미측정':`${n(s.runtime.rss_bytes/1048576,1)} MB`);put('disk',s.runtime.disk_free_bytes==null?'미측정':`${n(s.runtime.disk_free_bytes/1073741824,1)} GB`);
    const root=$('queue-bars');root.replaceChildren();for(const [key,label] of [['execution','주문 처리 대기'],['record','기록 저장 대기']]){
      const current=s.queues[`${key}_queue_length`],peak=s.queues[`${key}_queue_high_water`];bar(root,label,current,peak,`${n(current)}건 / 관측 최대 ${n(peak)}건`);}
    const detail=el('div','bar-header');detail.append(el('span','','진행 중 HTTP 요청'),el('strong','',`${n(s.queues.http_work_in_flight)}건`));root.append(detail);
  }
  function freshness(){
    if(!last)return;const s=last,delta=(Date.now()-receivedAt)/1000,sourceAge=s.age_seconds==null?null:s.age_seconds+delta;
    const active=s.state==='RUNNING'&&sourceAge!=null&&sourceAge<=15&&!failed,residual=s.records_available&&(s.positions.length||s.orders.length);
    const stateLabel=s.state==='RUNNING'&&!active?'갱신 중단':states[s.state]||'상태 미확인';let banner=`종료 기록 · ${time(s.updated_at)}`,style='';
    if(failed){banner='연결 재시도 중 · 마지막 수신 기록';style='warning';}
    else if(s.state==='RUNNING'&&!active){banner=`갱신 중단 · 마지막 기록 ${time(s.updated_at)}`;style='warning';}
    else if(active){banner=s.recovery_required?'주문·체결 상태 확인 중':'실행 기록 수신 중';style=s.recovery_required?'warning':'good';}
    else if(residual||['ERROR','UNRESOLVED'].includes(s.state)){banner+=residual?' · 보유·미완료 주문 확인 필요':' · 오류 기록 확인';style='warning';}
    put('run-state',stateLabel);$('run-state').className=`status-pill ${style}`;put('run-detail',`기록 ${elapsed(sourceAge)}`);put('banner',banner);$('banner').className=style;
    put('connection',failed?'연결 재시도 중':paused?'화면 갱신 일시정지':'모니터 연결됨');$('connection-dot').className=`dot ${failed||paused?'warn':'good'}`;
    const accountAge=elapsed(s.account.age_seconds==null?null:s.account.age_seconds+delta);put('cash-detail',`계좌 전체 · 조회 ${accountAge}${s.account.error?' · 최근 조회 실패':''}`);
    const flow=$('connection-flow');flow.replaceChildren();[['시세',active&&s.feed_connected?'연결':'미확인',active&&s.feed_connected],['주문 구독',active&&s.entry_ready?'준비됨':'미확인',active&&s.entry_ready],['계좌 조회',s.account.error?'조회 실패':accountAge,false]].forEach(([label,value,good])=>{const node=el('div',`flow-node ${good?'good':''}`);node.append(el('span','',label),el('strong','',!active&&label!=='계좌 조회'?'현재 연결 미확인':value));flow.append(node);});
    const health=[['실행 상태',stateLabel],['복구 요청',s.recovery_required?'기록 있음':'기록상 없음'],['세션 정리',s.settlement==='COMPLETE'?'완료':s.settlement==='UNRESOLVED'?'미완료':'별도 기록 없음'],['불일치 체결 통보',s.metrics.unmatched_fill_notices==null?'미측정':`${n(s.metrics.unmatched_fill_notices)}건`]];
    const dl=$('health');dl.replaceChildren();health.forEach(([label,value])=>{const div=el('div');div.append(el('dt','',label),el('dd','',value));dl.append(div);});
  }
  function renderSelectors(){
    const stamp=JSON.stringify([algorithm,selected,sessions.map(s=>[s.strategy_id,s.key,s.environment])]);if(stamp===optionsKey)return;
    $('algorithm').replaceChildren();[...new Set(sessions.map(s=>s.strategy_id))].sort().forEach(id=>$('algorithm').append(new Option(id==='UNKNOWN'?'알고리즘 미확인':id,id)));$('algorithm').value=algorithm;
    $('session').replaceChildren(new Option('이 알고리즘의 최신 세션 자동 선택',''));sessions.filter(s=>s.strategy_id===algorithm).forEach(s=>$('session').append(new Option(`${s.environment==='demo'?'모의':'실전'} · ${s.key}`,s.key)));$('session').value=selected;optionsKey=stamp;
  }
  function render(data){
    sessions=data.sessions;if(!algorithm&&data.selected)algorithm=data.selected.strategy_id;renderSelectors();$('empty').hidden=!!data.selected;$('workspace').hidden=!data.selected;
    if(!data.selected){last=null;put('connection','모니터 연결됨');$('connection-dot').className='dot good';$('empty').querySelector('h2').textContent='아직 거래 세션이 없습니다';$('empty').querySelector('p').textContent='거래 기록이 저장되면 자동으로 표시됩니다.';return;}
    const s=last=data.selected;receivedAt=Date.now();put('strategy',`${s.strategy_id||'라이브 트레이딩'} · ${s.key}`);
    put('environment',s.environment==='demo'?'모의':'실전');$('environment').className=`badge ${s.environment==='real'?'real':''}`;
    put('position-count',s.records_available?`${s.positions.length}종목`:'미확인');put('position-detail',s.records_available?`총 ${quantity(s.positions.reduce((sum,p)=>sum+p.quantity,0))} 보유`:'저장 장부 미확인');put('order-count',s.records_available?`${n(s.orders.length)}건`:'미확인');
    put('pnl',won(s.metrics.realized_23bp_comparison_pnl_krw));$('pnl').className=pnlClass(s.metrics.realized_23bp_comparison_pnl_krw);
    put('cash',s.account.summary.dnca_tot_amt==null?'—':`${n(s.account.summary.dnca_tot_amt)}원`);put('account-equity',s.account.summary.tot_evlu_amt==null?'—':`${n(s.account.summary.tot_evlu_amt)}원`);
    put('latency-kpi',ms(s.latency.receive_to_process_ms.p95));put('api-latency',ms(s.latency.api_http_roundtrip_ms.p95));put('ack-latency',ms(s.latency.order_ack_ms.p95));put('disconnect-count',s.counts.feed_disconnects==null?'미측정':`${n(s.counts.feed_disconnects)}회`);
    put('quote-count',n(s.counts.quote_received));put('signal-count',n(s.counts.ENTRY_SIGNAL));put('sent-count',n(s.counts.ORDER_SENT));
    const missing=s.records_available?null:'저장 장부를 읽지 못했습니다.';
    table('positions',s.positions.map(p=>[{text:p.symbol,className:'symbol'},num(quantity(p.quantity)),num(n(p.entry_price,1)),num(n(p.last_bid)),p.exit_mode?`${reasons[p.exit_reason]||'청산'} · ${p.exit_mode==='MARKET'?'시장가':'지정가'}`:'보유 중']),5,missing||'확인된 보유 주식이 없습니다.');
    table('orders',s.orders.map(o=>[{text:`${o.symbol} · ${o.side==='BUY'?'매수':'매도'}`,className:o.side==='BUY'?'side-buy':'side-sell'},orderStates[o.status]||o.status,num(`${n(o.filled)} / ${n(o.quantity)}`),num(o.kind==='MARKET'?'시장가':n(o.price))]),4,missing||'미완료 주문이 없습니다.');
    table('closed-trades',s.closed_trades.map(t=>[shortTime(t.utc_ns/1e6),{text:t.symbol,className:'symbol'},num(n(t.bought_quantity)),{text:won(t.net_23bp_comparison_pnl_krw),className:`num ${pnlClass(t.net_23bp_comparison_pnl_krw)}`}]),4,missing||'아직 청산된 거래가 없습니다.');
    table('events',s.events.filter(e=>!operationEvent(e)).map(e=>[time(e.utc_ns/1e6),eventNames[e.kind]||e.kind,{text:e.symbol||'—',className:'symbol'},num(n(e.quantity)),num(n(e.price))]),5,missing||'최근 주문·체결 기록이 없습니다.');
    table('incidents',s.events.filter(operationEvent).map(e=>[shortTime(e.utc_ns/1e6),{text:eventNames[e.kind]||e.kind,className:/FAIL|ERROR|UNKNOWN|DISCONNECT/.test(e.kind)?'event-error':''},e.error_type||'—']),3,missing||'최근 연결·장애 기록이 없습니다.');
    renderChart(s.pnl_history,s.records_available);renderExecution(s);renderLatency(s.latency);renderRuntime(s);renderBook();put('source-time',`기록 ${time(s.updated_at)} · 한국 시간`);freshness();
  }
  async function refresh(force=false){
    if(pending||(!force&&(paused||document.hidden)))return;pending=true;const version=selectionVersion,query=new URLSearchParams();if(algorithm)query.set('strategy',algorithm);if(selected)query.set('session',selected);
    try{const response=await fetch(`/api/live-monitor?${query}`,{cache:'no-store',signal:AbortSignal.timeout(8000)});if(!response.ok)throw new Error(`HTTP ${response.status}`);const data=await response.json();if(version!==selectionVersion)return;failed=false;render(data);}
    catch(error){if(version!==selectionVersion)return;failed=true;if(last)freshness();else{put('connection','서버 연결 실패');$('connection-dot').className='dot warn';$('empty').hidden=false;$('empty').querySelector('h2').textContent='모니터에 연결하지 못했습니다';$('empty').querySelector('p').textContent='자동으로 다시 연결하고 있습니다.';}}
    finally{pending=false;if(version!==selectionVersion)refresh(true);}
  }
  function showArea(name){for(const area of ['trading','environment']){const active=area===name;const tab=$(`tab-${area}`);tab.setAttribute('aria-selected',String(active));tab.tabIndex=active?0:-1;$(`area-${area}`).hidden=!active;}}
  for(const area of ['trading','environment']){$(`tab-${area}`).addEventListener('click',()=>showArea(area));$(`tab-${area}`).addEventListener('keydown',event=>{if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;event.preventDefault();const next=event.key==='Home'?'trading':event.key==='End'?'environment':area==='trading'?'environment':'trading';showArea(next);$(`tab-${next}`).focus();});}
  $('book-symbol').addEventListener('change',()=>{bookSymbol=$('book-symbol').value;renderBook();});
  $('algorithm').addEventListener('change',()=>{algorithm=$('algorithm').value;selected='';selectionVersion++;renderSelectors();refresh(true);});
  $('session').addEventListener('change',()=>{selected=$('session').value;selectionVersion++;refresh(true);});
  $('pause').addEventListener('click',()=>{paused=!paused;put('pause',paused?'갱신 재개':'일시정지');put('refresh-note',paused?'화면 갱신 중지':'2초마다 갱신');freshness();if(!paused)refresh(true);});
  $('refresh').addEventListener('click',()=>refresh(true));document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh();});refresh();setInterval(refresh,2000);setInterval(freshness,1000);
})();
