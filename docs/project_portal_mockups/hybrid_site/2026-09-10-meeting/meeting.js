(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const BLUE='#286df1', TEAL='#008779', RED='#d95161';
  const stages=[['discovery','발굴'],['validation','Val'],['original','OOS'],['july','OOS2']];
  const fmt=n=>n.toLocaleString('ko-KR',{maximumFractionDigits:0});
  const money=n=>(n>0?'+':'')+(n/10000).toFixed(1)+'만';
  const date=s=>s.slice(4,6)+'.'+s.slice(6,8);
  const color=n=>n>0?TEAL:n<0?RED:'#8090a5';
  const config={responsive:true,displaylogo:false,modeBarButtonsToRemove:['select2d','lasso2d','autoScale2d'],toImageButtonOptions:{format:'png',scale:2}};
  function plot(id,traces,extra={}) {
    return Plotly.react(id,traces,{paper_bgcolor:'transparent',plot_bgcolor:'transparent',font:{family:'Pretendard, Noto Sans KR, Segoe UI, sans-serif',color:'#64758a',size:12},margin:{l:54,r:24,t:20,b:46},showlegend:false,...extra},config);
  }
  function updateFill(){const p=+$('fill').value;$('fill-value').value=p+'%';$('fill-bar').style.width=p+'%';$('fill-money').textContent=fmt(p*100)+'원';$('fill-choice').textContent=p===50?'동률 · A와 B 각각 5,000원':p>50?'원화 순손익 기준 A 우세':p===0?'A 체결 없음 · 원화 순손익 기준 B 우세':'원화 순손익 기준 B 우세'}
  $('fill').addEventListener('input',updateFill);updateFill();
  document.querySelectorAll('[data-case]').forEach(b=>b.addEventListener('click',()=>{
    const isA=b.dataset.case==='8';document.querySelectorAll('[data-case]').forEach(x=>x.setAttribute('aria-pressed',String(x===b)));
    $('case-name').textContent=isA?'하이드로리튬 · 101670 · 04.23':'에스아이리소스 · 065420 · 04.23';
    $('case-title').textContent=isA?'392주 매수 → 246주 + 146주 청산':'1,846주 매수 → 지정가 1,721주 → 잔량 125주 시장가';
    $('case-net').textContent=isA?'−16,433.52원':'+3,103.91원';$('case-net').className=isA?'loss':'win';
    $('case-image').src='sandbox17-backtest-objective/trade-'+b.dataset.case+'.png';$('case-image').alt=$('case-name').textContent+' · 원본 호가와 매수·매도 이벤트 및 보유 수량';
  }));
  $('present').addEventListener('click',()=>{const on=document.body.classList.toggle('presenting');$('present').setAttribute('aria-pressed',String(on));$('present').textContent=on?'발표 모드 종료':'발표 모드';window.dispatchEvent(new Event('resize'))});
  document.addEventListener('keydown',e=>{if(e.key==='Escape'&&document.body.classList.contains('presenting')){$('present').click()}});
  $('close-dialog').addEventListener('click',()=>$('day-dialog').close());
  const observer=new IntersectionObserver(entries=>{for(const e of entries)if(e.isIntersecting){document.querySelectorAll('.chapter-nav a').forEach(a=>a.classList.toggle('active',a.hash==='#'+e.target.id))}},{rootMargin:'-10% 0px -70% 0px'});document.querySelectorAll('.chapter').forEach(s=>observer.observe(s));
  let data, selectedDays=[], yRange=[-1,1];
  const current=()=>data.algorithms.find(a=>a.key===+$('algorithm').value);
  const visibleDays=(a,stage)=>a.stages[stage]?.days.filter(d=>$('include-partial').checked||d.start<=32400)||[];
  function axis(range){return {xaxis:{range:[0,390],tickvals:[0,120,240,390],ticktext:['09:00','11:00','13:00','15:30'],gridcolor:'#e7edf4',zeroline:false},yaxis:{range,title:{text:'만원'},gridcolor:'#e7edf4',zerolinecolor:'#9badbf'}}}
  function openDay(day){$('dialog-title').textContent='#'+String(current().key).padStart(2,'0')+' · '+date(day.date)+' · '+money(day.net)+'원';if(!$('day-dialog').open)$('day-dialog').showModal();plot('day-chart',[{x:day.curve.map(p=>p[0]),y:day.curve.map(p=>p[1]/10000),mode:'lines',line:{color:color(day.net),width:2},hovertemplate:'개장 후 %{x:.1f}분<br>%{y:.2f}만원<extra></extra>'}],axis(yRange));}
  function spark(day){
    const W=270,H=158,L=36,R=9,T=12,B=25,lo=yRange[0],hi=yRange[1];
    const x=v=>L+v/390*(W-L-R),y=v=>T+(hi-v)/(hi-lo)*(H-T-B);
    const path=day.curve.map((p,i)=>(i?'L':'M')+x(p[0]).toFixed(2)+','+y(p[1]/10000).toFixed(2)).join('');
    return '<svg viewBox="0 0 '+W+' '+H+'" role="img" aria-label="'+date(day.date)+' 장중 NET '+money(day.net)+'원"><g stroke="#e8edf3">'+[lo,0,hi].map(v=>'<line x1="'+L+'" y1="'+y(v)+'" x2="'+(W-R)+'" y2="'+y(v)+'"/>').join('')+'</g><g fill="#8493a5" font-size="10">'+[lo,0,hi].map(v=>'<text x="'+(L-4)+'" y="'+(y(v)+3)+'" text-anchor="end">'+(Math.abs(v)<.01?'0':v.toFixed(1))+'</text>').join('')+'<text x="'+L+'" y="'+(H-7)+'">09:00</text><text x="'+(W-R)+'" y="'+(H-7)+'" text-anchor="end">15:30</text></g><path d="'+path+'" fill="none" stroke="'+color(day.net)+'" stroke-width="1.6" stroke-linejoin="round"/></svg>';
  }
  function renderMean(){if(!$('mean-detail').open)return;const lines=selectedDays.map(d=>({x:d.curve.map(p=>p[0]),y:d.curve.map(p=>p[1]/10000),mode:'lines',name:date(d.date),line:{color:color(d.net),width:1},opacity:.24,hoverinfo:'skip'}));const mean=Array.from({length:391},(_,i)=>{const vs=selectedDays.map(d=>d.minute[i]).filter(v=>v!==null&&v!==undefined);return vs.length?vs.reduce((a,b)=>a+b,0)/vs.length/10000:null});lines.push({x:mean.map((_,i)=>i),y:mean,mode:'lines',name:'같은 분 평균',line:{color:BLUE,width:3},hovertemplate:'개장 후 %{x}분<br>평균 %{y:.2f}만원<extra></extra>'});plot('mean-chart',lines,axis(yRange))}
  function renderPaths(){
    const a=current(),stage=$('stage').value;selectedDays=visibleDays(a,stage);
    $('path-basis').textContent=a.cohort==='sandbox17'?'Sandbox 17 · performance2 원본 계좌 · 수량·부분 체결·청산 유지 · Val/OOS 종목 누락 포함 · 7–8월 호가 기반 추정':'기존 Top10 · 저장된 체결을 100만원 기준으로 환산한 계좌 · 7–8월 호가 기반 추정';
    const values=selectedDays.flatMap(d=>[d.min/10000,d.max/10000]);let lo=Math.min(0,...values),hi=Math.max(0,...values),pad=Math.max((hi-lo)*.08,.1);yRange=[lo-pad,hi+pad];
    $('stage-strip').replaceChildren(...stages.map(([k,label])=>{const ds=visibleDays(a,k),b=document.createElement('button');b.type='button';b.setAttribute('aria-pressed',String(stage===k));const strong=document.createElement('b');strong.textContent=label+' · '+ds.length+'일';const span=document.createElement('span');span.textContent=ds.length?date(ds[0].date)+'–'+date(ds.at(-1).date)+' · '+money(ds.reduce((s,d)=>s+d.net,0))+'원':'기록 없음';b.append(strong,span);b.addEventListener('click',()=>{$('stage').value=k;renderPaths()});return b}));
    $('path-summary').textContent=selectedDays.length+'일 · 수익 '+selectedDays.filter(d=>d.net>0).length+'일 / 손실 '+selectedDays.filter(d=>d.net<0).length+'일 / 보합 '+selectedDays.filter(d=>d.net===0).length+'일 · 표시 날짜 NET 합계 '+money(selectedDays.reduce((s,d)=>s+d.net,0))+'원';
    $('day-columns').replaceChildren();
    for(const [kind,title,predicate] of [['positive','수익일',d=>d.net>0],['negative','손실일',d=>d.net<0],['zero','보합일',d=>d.net===0]]){
      const ds=selectedDays.filter(predicate);if(kind==='zero'&&!ds.length)continue;
      const group=document.createElement('article');group.className='outcome '+kind;const h=document.createElement('h3');h.textContent=title;const count=document.createElement('span');count.textContent=ds.length+'일';h.append(count);const grid=document.createElement('div');grid.className='day-grid';
      for(const d of ds){const b=document.createElement('button');b.type='button';b.className='day-card';b.setAttribute('aria-label',date(d.date)+' '+money(d.net)+'원 경로 확대');b.innerHTML='<header><span>'+date(d.date)+(d.start>32400?' · 부분':'')+'</span><b style="color:'+color(d.net)+'">'+money(d.net)+'</b></header>'+spark(d);b.addEventListener('click',()=>openDay(d));grid.append(b)}
      if(!ds.length){const empty=document.createElement('p');empty.className='empty';empty.textContent='해당 날짜 없음';grid.append(empty)}group.append(h,grid);$('day-columns').append(group);
    }renderMean();
  }
  async function renderMap(){
    const group=$('analysis-group').value,algs=data.algorithms.filter(a=>group==='all'||a.cohort===group),dates=visibleDays(algs[0],'july').map(d=>d.date),matrix=algs.map(a=>dates.map(date=>a.stages.july.days.find(d=>d.date===date)?.net/10000));
    const bound=Math.max(.1,...matrix.flat().filter(Number.isFinite).map(Math.abs)),keys=algs.map(a=>'#'+String(a.key).padStart(2,'0')+(a.cohort==='sandbox17'?' S17':''));
    const mapHeight=Math.max(300,algs.length*29+90),totalHeight=Math.max(300,algs.length*26+90);
    $('heatmap').style.height=mapHeight+'px';$('totals').style.height=totalHeight+'px';
    $('map-status').textContent='2026.07.22–08.14 중 '+dates.length+'일 표시 · '+($('include-partial').checked?'부분 수집일 2일 포함':'부분 수집일 2일 제외')+' · '+algs.length+'개 전략 · 단위 만원';
    await plot('heatmap',[{type:'heatmap',x:dates.map(date),y:keys,z:matrix,zmin:-bound,zmax:bound,zmid:0,colorscale:[[0,'#c93852'],[.5,'#f6f8fb'],[1,'#008779']],xgap:3,ygap:3,colorbar:{title:{text:'만원'},thickness:10,len:.85},customdata:algs.map(a=>dates.map(d=>a.id)),hovertemplate:'%{y} · %{x}<br>%{z:.2f}만원<br>%{customdata}<extra></extra>'}],{height:mapHeight,margin:{l:78,r:55,t:8,b:50},xaxis:{type:'category',tickangle:-45,tickfont:{size:11},fixedrange:true},yaxis:{autorange:'reversed',type:'category',fixedrange:true}});
    $('heatmap').removeAllListeners('plotly_click');$('heatmap').on('plotly_click',e=>{const point=e.points[0],row=keys.indexOf(point.y),col=dates.map(date).indexOf(point.x);$('algorithm').value=String(algs[row].key);$('stage').value='july';renderPaths();renderTradeOutcomes();openDay(algs[row].stages.july.days.find(d=>d.date===dates[col]))});
    const totals=matrix.map(row=>row.filter(Number.isFinite).reduce((s,x)=>s+x,0));
    plot('totals',[{type:'bar',orientation:'h',y:keys,x:totals,marker:{color:totals.map(color)},text:totals.map(n=>(n>0?'+':'')+n.toFixed(1)),textposition:'auto',customdata:algs.map(a=>a.id),hovertemplate:'%{y} · %{x:.2f}만원<br>%{customdata}<extra></extra>'}],{height:totalHeight,margin:{l:78,r:35,t:12,b:50},xaxis:{title:{text:'표시 날짜 NET 합계 · 만원'},zerolinecolor:'#a4b3c5',gridcolor:'#e8edf4'},yaxis:{autorange:'reversed',type:'category'}});
  }

  const tradeNames={july:'7–8월',original:'OOS',april:'4월 확대',discovery:'발굴',validation:'Val'};
  let tradeStats;

  function renderTradeSummary(s,labels,colors,number){
    const groups=['win','loss',...(s.groups.zero.net.n?['zero']:[])];
    plot('trade-count-chart',groups.map(k=>({type:'bar',orientation:'h',name:labels[k],x:[s.groups[k].share*100],y:['전체 거래'],marker:{color:colors[k]},text:[s.groups[k].share>=.12?labels[k]+'<br>'+fmt(s.groups[k].net.n)+'건 · '+number(s.groups[k].share*100)+'%':''],textposition:'inside',insidetextanchor:'middle',textfont:{color:'#fff',size:14},customdata:[s.groups[k].net.n],hovertemplate:labels[k]+' %{customdata:,}건<br>%{x:.1f}%<extra></extra>'})),{barmode:'stack',bargap:.55,showlegend:true,legend:{orientation:'h',traceorder:'normal',x:0,y:1.2},margin:{l:22,r:30,t:50,b:45},xaxis:{range:[0,100],tickvals:[0,25,50,75,100],ticktext:['0%','25%','50%','75%','100%'],gridcolor:'#e7edf4',fixedrange:true},yaxis:{visible:false,fixedrange:true}});
    const keys=['win','loss','all'].filter(k=>s.groups[k].net.n),means=[];
    let limit=1;
    for(const k of keys){const n=s.groups[k].net;limit=Math.max(limit,Math.abs(n.mean),...(n.mean_ci||[]).map(Math.abs));if(n.mean_ci)means.push({x:n.mean_ci,y:[labels[k],labels[k]],mode:'lines',line:{color:colors[k],width:6},opacity:.45,hovertemplate:labels[k]+' 평균 95% 구간<br>%{x:,.1f}원<extra></extra>'});means.push({x:[n.mean],y:[labels[k]],mode:'markers+text',cliponaxis:false,text:[number(n.mean)+'원'],textposition:'top center',textfont:{color:colors[k],size:12},marker:{size:11,color:colors[k],line:{color:'white',width:1.5}},hovertemplate:labels[k]+' 평균 %{x:,.1f}원<extra></extra>'})}
    plot('trade-mean-chart',means,{margin:{l:42,r:28,t:40,b:45},xaxis:{range:[-limit*1.28,limit*1.28],title:{text:'거래당 평균 NET · 원'},tickformat:',.0f',nticks:5,gridcolor:'#e7edf4',zerolinecolor:'#91a6be',zerolinewidth:1.5},yaxis:{type:'category',categoryorder:'array',categoryarray:keys.map(k=>labels[k]),autorange:'reversed',fixedrange:true}});
    const totals=[s.groups.win.net.total/10000,s.groups.loss.net.total/10000,s.groups.all.net.total/10000];
    plot('trade-total-chart',[{type:'waterfall',x:['총이익','총손실','전체 NET'],measure:['relative','relative','total'],y:[totals[0],totals[1],0],customdata:totals,text:totals.map(v=>(v>0?'+':'')+number(v)+'만'),textposition:'outside',cliponaxis:false,connector:{line:{color:'#9badc2',width:1}},increasing:{marker:{color:TEAL}},decreasing:{marker:{color:RED}},totals:{marker:{color:BLUE}},hovertemplate:'%{x}<br>%{customdata:,.2f}만원<extra></extra>'}],{margin:{l:56,r:22,t:35,b:42},waterfallgap:.45,yaxis:{title:{text:'만원'},gridcolor:'#e7edf4',zerolinecolor:'#9badc2',rangemode:'tozero'},xaxis:{fixedrange:true}});
    const holds=['win','loss','all'].filter(k=>s.groups[k].holding.n);
    const values=holds.flatMap(k=>[s.groups[k].holding.mean,s.groups[k].holding.quantiles[3]]);
    plot('trade-duration-chart',[['mean','평균',BLUE],['median','중앙값','#91add5']].map(([key,name,color])=>({type:'bar',name,x:holds.map(k=>labels[k]),y:holds.map(k=>key==='mean'?s.groups[k].holding.mean:s.groups[k].holding.quantiles[3]),marker:{color},text:holds.map(k=>number(key==='mean'?s.groups[k].holding.mean:s.groups[k].holding.quantiles[3])),textposition:'outside',cliponaxis:false,hovertemplate:name+' %{y:.1f}초<extra>%{x}</extra>'})),{showlegend:true,legend:{orientation:'h',x:0,y:1.2},barmode:'group',bargap:.35,margin:{l:48,r:16,t:50,b:42},xaxis:{fixedrange:true},yaxis:{title:{text:'초'},range:[0,Math.max(1,...values)*1.3],gridcolor:'#e7edf4'}});
  }

  function renderTradeOutcomes(){
    if(!tradeStats)return;
    const a=current(),periods=tradeStats.algorithms.find(x=>x.key===a.key).periods;
    [...$('trade-period').options].forEach(o=>o.disabled=!periods[o.value]);
    if(!periods[$('trade-period').value])$('trade-period').value='july';
    const period=$('trade-period').value,s=periods[period];
    $('trade-source').href=a.cohort==='sandbox17'?'performance2.html':'top10-oos-distribution-20260908.html#trade-statistics';$('trade-source').textContent=a.cohort==='sandbox17'?'performance2 원본 ↗':'원문 거래 통계 ↗';
    const labels={win:'수익',loss:'손실',zero:'본전',all:'전체'},colors={win:TEAL,loss:RED,zero:'#94a2b5',all:BLUE};
    const number=(v,decimals=1)=>v===null||v===undefined?'—':v.toLocaleString('ko-KR',{minimumFractionDigits:decimals,maximumFractionDigits:decimals});
    $('trade-strategy').textContent='#'+String(a.key).padStart(2,'0')+' · '+a.name;
    $('trade-scope').textContent=tradeNames[period]+' · 거래 발생 '+s.days+'일 · '+fmt(s.n)+'건'+' · 원본 기간 전체 · 날짜 필터 미적용';
    const metrics=[['승률',number(s.groups.win.share*100)+'%'],['평균 이익 / 평균 손실 크기',number(s.payoff,2)+'배'],['총이익 / 총손실 크기',number(s.profit_factor,2)+'배'],['상위 5% 수익 거래의 이익 비중',s.top5_win_share===null?'—':number(s.top5_win_share*100)+'%']];
    $('trade-kpis').replaceChildren(...metrics.map(([label,value])=>{const d=document.createElement('div'),span=document.createElement('span'),strong=document.createElement('strong');span.textContent=label;strong.textContent=value;d.append(span,strong);return d}));
    const legend={orientation:'h',x:0,y:1.16,font:{size:12}};
    plot('trade-daily',['win','loss','all'].map(k=>({type:'scatter',mode:'lines+markers',name:labels[k],connectgaps:false,x:s.daily.map(d=>date(d.date)),y:s.daily.map(d=>k==='all'?d.mean:d[k+'_mean']),marker:{size:5},line:{color:colors[k],width:1.6},customdata:s.daily.map(d=>[d.wins,d.losses,d.n]),hovertemplate:labels[k]+' · %{x}<br>평균 %{y:,.1f}원<br>수익 %{customdata[0]} / 손실 %{customdata[1]} / 전체 %{customdata[2]}건<extra></extra>'})),{showlegend:true,legend,margin:{l:62,r:18,t:52,b:58},xaxis:{type:'category',tickangle:-45,tickfont:{size:10}},yaxis:{title:{text:'거래당 평균 NET · 원'},gridcolor:'#e7edf4',zerolinecolor:'#a7b4c4'}});
    plot('trade-holding',['win','loss'].filter(k=>s.groups[k].holding.n).map(k=>{const g=s.groups[k].holding,q=g.quantiles;return {type:'box',name:labels[k],x:[labels[k]],q1:[q[2]],median:[q[3]],q3:[q[4]],lowerfence:[q[1]],upperfence:[q[5]],marker:{color:colors[k]},boxpoints:false,customdata:[[g.mean,q[0],q[6],g.n]],hovertemplate:labels[k]+'<br>중앙값 %{median:.1f}초<br>평균 %{customdata[0]:.1f}초<br>최소 %{customdata[1]:.1f} / 최대 %{customdata[2]:.1f}초<br>%{customdata[3]}건<extra></extra>'}}),{margin:{l:62,r:18,t:35,b:58},yaxis:{title:{text:'보유시간 · 초'},rangemode:'tozero',gridcolor:'#e7edf4'}});
    renderTradeSummary(s,labels,colors,number);
    const table=$('trade-table');table.querySelectorAll('thead,tbody').forEach(el=>el.remove());
    const groups=['win','loss',...(s.groups.zero.net.n?['zero']:[]),'all'];
    const head=document.createElement('thead'),hr=document.createElement('tr'),body=document.createElement('tbody');
    const heading=document.createElement('th');heading.scope='col';heading.textContent='지표';hr.append(heading);
    for(const k of groups){const th=document.createElement('th');th.scope='col';th.className='group-'+k;th.textContent=k==='all'?'전체 거래':labels[k]+' 거래';hr.append(th)}head.append(hr);
    const rows=[
      ['거래 수 · 건',g=>number(g.net.n,0),'key-row'],
      ['전체 거래 비중 · %',g=>number(g.share*100),''],
      ['평균 NET · 원',g=>number(g.net.mean),'key-row'],
      ['평균 95% 구간 · 원',g=>g.net.mean_ci?g.net.mean_ci.map(v=>number(v,2)).join(' ~ '):g.net.n?'날짜 부족':'—',''],
      ['중앙값 NET · 원',g=>g.net.quantiles?number(g.net.quantiles[3]):'—',''],
      ['표준편차 · 원',g=>number(g.net.sd),''],
      ['P10 / P90 · 원',g=>g.net.quantiles?number(g.net.quantiles[1])+' / '+number(g.net.quantiles[5]):'—',''],
      ['평균 NET · bp',g=>number(g.bps.mean,2),''],
      ['평균 보유시간 · 초',g=>number(g.holding.mean),'key-row'],
      ['중앙 보유시간 · 초',g=>g.holding.quantiles?number(g.holding.quantiles[3]):'—',''],
      ['총 NET · 원',g=>number(g.net.total),'total-row']
    ];
    for(const [label,value,cls] of rows){const tr=document.createElement('tr');tr.className=cls;const th=document.createElement('th');th.scope='row';th.textContent=label;tr.append(th);for(const k of groups){const td=document.createElement('td');td.className='group-'+k;td.textContent=value(s.groups[k]);tr.append(td)}body.append(tr)}
    table.append(head,body);
    $('trade-table-note').textContent=(s.groups.zero.net.n?'본전 거래도 별도 열에 표시.':'본전 거래 0건.')+' 수익·손실은 개별 거래 NET 기준이며, 전체에는 모든 거래를 포함합니다.';
  }

  async function start(){
    const [response,statsResponse]=await Promise.all([fetch('2026-09-10-meeting/data.json?v=7'),fetch('2026-09-10-meeting/trade-statistics.json?v=7')]);
    if(!response.ok||!statsResponse.ok)throw new Error('Meeting data could not load');
    [data,tradeStats]=await Promise.all([response.json(),statsResponse.json()]);
    $('algorithm').replaceChildren(...[['top10','기존 Top10 · 14개'],['sandbox17','추가 Sandbox 17 · 5개']].map(([cohort,label])=>{const group=document.createElement('optgroup');group.label=label;for(const a of data.algorithms.filter(a=>a.cohort===cohort)){const o=document.createElement('option');o.value=a.key;o.textContent='#'+String(a.key).padStart(2,'0')+' · '+a.name;group.append(o)}return group}));$('algorithm').value='15';
    const added=data.algorithms.filter(a=>a.cohort==='sandbox17');
    plot('selection-chart',[['validation','Val','#91add5'],['original','OOS',BLUE],['july','7–8월 · 18일',TEAL]].map(([stage,label,c])=>({type:'bar',name:label,x:added.map(a=>'#'+a.key),y:added.map(a=>a.stages[stage].summary.net_pnl_krw/10000),marker:{color:c},customdata:added.map(a=>a.source_id),hovertemplate:'%{customdata}<br>'+label+' %{y:.2f}만원<extra></extra>'})),{barmode:'group',showlegend:true,legend:{orientation:'h',y:1.15},margin:{l:56,r:20,t:45,b:40},yaxis:{title:{text:'기간 NET · 만원'},gridcolor:'#e7edf4'},xaxis:{fixedrange:true}});
    $('analysis-group').addEventListener('change',()=>renderMap().catch(fail));
    $('algorithm-key').replaceChildren(...data.algorithms.map(a=>{const d=document.createElement('div');d.textContent='#'+String(a.key).padStart(2,'0')+' '+a.id;return d}));
    for(const [cls,count] of [['both',7],['val',12],['oos',4],['neither',47]])for(let i=0;i<count;i++){const c=document.createElement('i');c.className=cls;$('coverage').append(c)}
    const counts=data.sandbox.counts,metrics=data.sandbox.metrics;
    plot('order-flow',[{type:'bar',orientation:'h',x:[metrics.fills,counts.unfilled,metrics.skipped_insufficient_cash],y:['매수·청산 완료','접수 후 매수 미체결','자금 부족'],marker:{color:[BLUE,'#afc0d8','#e9b75f']},text:[metrics.fills,counts.unfilled,metrics.skipped_insufficient_cash].map(n=>fmt(n)+'건'),textposition:'outside',cliponaxis:false,hovertemplate:'%{y}: %{x}건<extra></extra>'}],{margin:{l:133,r:50,t:8,b:28},xaxis:{range:[0,1100],gridcolor:'#edf1f5',ticksuffix:'건'},yaxis:{autorange:'reversed',fixedrange:true}});
    $('algorithm').addEventListener('change',renderPaths);$('stage').addEventListener('change',renderPaths);$('mean-detail').addEventListener('toggle',renderMean);$('include-partial').addEventListener('change',()=>{renderMap().catch(fail);renderPaths()});
    $('algorithm').addEventListener('change',renderTradeOutcomes);$('trade-period').addEventListener('change',renderTradeOutcomes);
    renderTradeOutcomes();renderPaths();await renderMap();
  }
  function fail(error){console.error(error);$('load-error').hidden=false}
  start().catch(fail);

  async function renderLiveEnvironment(){
    const response=await fetch('2026-09-10-meeting/live-environment-20260910.json?v=9');
    if(!response.ok)throw new Error('Environment snapshot unavailable');
    const snapshot=await response.json(),s=snapshot.current,rows=s.recorded_per_minute;
    renderLiveDiagnostics(snapshot);
    plot('env-rate-chart',[{type:'bar',x:rows.map(r=>r.at_kst.slice(11,16)+(r.partial?'*':'')),y:rows.map(r=>r.count),marker:{color:rows.map(r=>r.partial?'#a6b6c9':TEAL)},customdata:rows.map(r=>r.partial?'부분 관측 분':'온전한 분'),hovertemplate:'%{x}<br>%{y:,}건 저장<br>%{customdata}<extra></extra>'}],{margin:{l:58,r:16,t:28,b:60},xaxis:{type:'category',tickangle:-45,tickfont:{size:11},fixedrange:true},yaxis:{title:{text:'호가 기록 · 건/분'},gridcolor:'#e7edf4',rangemode:'tozero'}});
    const measures=[['signal_compute_ms','신호 계산'],['receive_to_process_ms','수신 → 처리'],['receive_to_record_ms','수신 → 저장'],['api_http_roundtrip_ms','API 조회 왕복']];
    const traces=[['p50','p50 · 중앙값','#9db3d1'],['p95','p95',BLUE],['p99','p99',RED]].map(([k,label,c])=>({type:'scatter',mode:'markers',name:label,x:measures.map(([key])=>s.distributions[key][k]),y:measures.map(([,name])=>name),marker:{color:c,size:k==='p95'?12:8},customdata:measures.map(([key])=>[s.distributions[key].n,s.distributions[key].total_n]),hovertemplate:label+' %{x:.3f}ms<br>집계 표본 %{customdata[0]:,} / 전체 %{customdata[1]:,}<extra>%{y}</extra>'}));
    plot('env-latency-chart',traces,{showlegend:true,legend:{orientation:'h',x:0,y:1.15},margin:{l:111,r:24,t:50,b:58},xaxis:{type:'log',range:[-2,4],tickvals:[.01,.1,1,10,100,1000,10000],ticktext:['0.01','0.1','1','10','100','1천','1만'],title:{text:'ms · 로그 눈금'},gridcolor:'#e7edf4'},yaxis:{type:'category',autorange:'reversed',fixedrange:true}});
  }
  renderLiveEnvironment().catch(error=>{console.error(error);$('environment-error').hidden=false});

  function renderLiveDiagnostics(snapshot){
    const s=snapshot.current,d=s.diagnostics,bands=d.apparent_age_bands;
    plot('env-age-chart',[{type:'bar',x:bands.map(b=>b.label),y:bands.map(b=>100*b.count/d.apparent_age_ms.n),text:bands.map(b=>(100*b.count/d.apparent_age_ms.n).toFixed(2)+'%'),textposition:'outside',cliponaxis:false,customdata:bands.map(b=>b.count),marker:{color:bands.map((b,i)=>i<2?TEAL:i<4?BLUE:RED)},hovertemplate:'%{x}<br>%{customdata:,}건 · %{y:.2f}%<extra></extra>'}],{margin:{l:48,r:16,t:30,b:56},yaxis:{range:[0,105],ticksuffix:'%',gridcolor:'#e7edf4'},xaxis:{type:'category',fixedrange:true,tickfont:{size:10}}});
    const gaps=[...d.per_symbol].sort((a,b)=>b.max_gap_ms-a.max_gap_ms).slice(0,10);
    plot('env-gap-chart',[{type:'bar',orientation:'h',x:gaps.map(r=>r.max_gap_ms/1000),y:gaps.map(r=>r.symbol),text:gaps.map(r=>(r.max_gap_ms/1000).toFixed(1)+'초'),textposition:'outside',cliponaxis:false,marker:{color:'#7d9cc9'},customdata:gaps.map(r=>r.count),hovertemplate:'%{y}<br>최대 수신 간격 %{x:.2f}초<br>기록 %{customdata:,}건<extra></extra>'}],{margin:{l:68,r:60,t:20,b:45},xaxis:{title:{text:'연속 수신 사이 간격 · 초'},gridcolor:'#e7edf4',rangemode:'tozero'},yaxis:{type:'category',autorange:'reversed',fixedrange:true}});
    const measures=[['record_queue_wait_ms','저장 큐 투입'],['receive_to_process_ms','수신 → 처리'],['signal_compute_ms','신호 계산'],['record_write_ms','파일 기록'],['receive_to_record_ms','수신 → 저장'],['api_rate_wait_ms','REST 전송 대기'],['api_http_roundtrip_ms','HTTP 왕복'],['account_query_ms','계좌 조회 성공']];
    plot('env-tail-chart',[['p50','p50','#a5b7cd'],['p95','p95',BLUE],['p99','p99',RED]].map(([key,name,c])=>({type:'scatter',mode:'markers',name,x:measures.map(([k])=>s.distributions[k][key]),y:measures.map(([,label])=>label),marker:{size:key==='p50'?7:10,color:c},customdata:measures.map(([k])=>[s.distributions[k].n,s.distributions[k].total_n]),hovertemplate:name+' %{x:.3f}ms<br>표본 %{customdata[0]:,} / 전체 %{customdata[1]:,}<extra>%{y}</extra>'})),{showlegend:true,legend:{orientation:'h',y:1.13},margin:{l:116,r:20,t:42,b:55},xaxis:{type:'log',range:[-2,4],tickvals:[.01,.1,1,10,100,1000,10000],ticktext:['0.01','0.1','1','10','100','1천','1만'],title:{text:'ms · 로그 눈금'},gridcolor:'#e7edf4'},yaxis:{type:'category',autorange:'reversed',fixedrange:true}});
    const bins=new Map(d.per_minute.map(r=>[r.at_kst.slice(11,16),{ok:0,fail:0}]));
    for(const e of d.account_completions){const minute=e.at_kst.slice(11,16);if(!bins.has(minute))bins.set(minute,{ok:0,fail:0});bins.get(minute)[e.kind==='ACCOUNT_OBSERVED'?'ok':'fail']++;}
    const rows=[...bins].sort((a,b)=>a[0].localeCompare(b[0]));
    plot('env-account-chart',[['ok','성공',TEAL],['fail','실패',RED]].map(([k,name,c])=>({type:'bar',name,x:rows.map(([t])=>t),y:rows.map(([,v])=>v[k]),marker:{color:c},hovertemplate:name+' %{x} · %{y}회<extra></extra>'})),{barmode:'stack',showlegend:true,legend:{orientation:'h',y:1.13},margin:{l:46,r:16,t:42,b:55},xaxis:{type:'category',nticks:8,tickangle:-45,fixedrange:true},yaxis:{title:{text:'조회 완료 · 회/분'},dtick:1,gridcolor:'#e7edf4'}});
  }
})();
