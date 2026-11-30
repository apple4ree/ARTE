(function(){
  "use strict";
  const d=window.QUANT_DATA;
  const $=id=>document.getElementById(id);
  const press=(selector,active)=>document.querySelectorAll(selector).forEach(x=>x.setAttribute("aria-pressed",String(x===active)));
  $("ra-description").textContent=d.algorithm.description;
  $("ra-hypothesis").textContent=d.algorithm.hypothesis;
  $("ra-rules").innerHTML=d.algorithm.rules.map(x=>`<li>${x}</li>`).join("");
  $("ra-params").innerHTML=d.algorithm.parameters.map(([k,v])=>`<div><dt>${k}</dt><dd>${v}</dd></div>`).join("");
  $("ra-caveat").textContent=d.methodology.caveat;

  const statPairs=[["Gross PnL","$713,540"],["Fees","−$38,210"],["Slippage","−$27,010"],["Net PnL","$648,320"],["CAGR","21.1%"],["Sharpe","1.77"],["Sortino","2.67"],["Calmar","1.78"],["Max drawdown","−11.86%"],["Win rate","58.5%"],["Profit factor","1.68"],["Volatility","8.3%"],["Trades","241"],["Avg win","+0.94%"],["Avg loss","−0.78%"],["Expectancy","+0.23R"],["Avg hold","2h 18m"],["Loss streak","6"],["Turnover","7.4×"],["Exposure","38.2%"],["Fill rate","96.8%"],["Excess return","+36.4%"],["SPY correlation","0.41"],["OOS window","6 months"]];
  $("ra-stats").innerHTML=statPairs.map(([k,v])=>`<article><span>${k}</span><b>${v}</b></article>`).join("");

  function episodes(){
    const points=d.equity;const found=[];let start=0,low=0,lowIndex=0,inEpisode=false;
    points.forEach((p,i)=>{if(p.drawdown<0&&!inEpisode){start=Math.max(0,i-1);low=p.drawdown;lowIndex=i;inEpisode=true}if(inEpisode&&p.drawdown<low){low=p.drawdown;lowIndex=i}if(inEpisode&&(p.drawdown===0||i===points.length-1)){found.push({start,lowIndex,end:i,low});inEpisode=false}});
    return found.sort((a,b)=>a.low-b.low).slice(0,3);
  }
  $("ra-episode-list").innerHTML=episodes().map((x,i)=>`<article class="ra-episode"><span>0${i+1}</span><div><small>PEAK</small><b>${d.equity[x.start].date}</b></div><div><small>TROUGH</small><b>${d.equity[x.lowIndex].date} · ${x.low.toFixed(2)}%</b></div><div><small>RECOVERY</small><b>${d.equity[x.end].date} · ${x.end-x.start}D</b></div><i style="--depth:${Math.min(100,Math.abs(x.low)/11.86*100)}%"></i></article>`).join("");

  const svgNS="http://www.w3.org/2000/svg";
  function rolling(windowSize,kind){const values=[];for(let i=windowSize;i<d.equity.length;i++){const r=[];for(let j=i-windowSize+1;j<=i;j++)r.push(d.equity[j].net/d.equity[j-1].net-1);const avg=r.reduce((a,b)=>a+b,0)/r.length;const sd=Math.sqrt(r.reduce((a,b)=>a+(b-avg)**2,0)/(r.length-1));values.push(kind==="sharpe"?(avg*252-.041)/(sd*Math.sqrt(252)):sd*Math.sqrt(252)*100)}return values}
  function lens(kind){const data=kind==="drawdown"?d.equity.map(x=>x.drawdown):rolling(63,kind);const width=1100,height=280,pad={l:48,r:18,t:22,b:34},min=Math.min(...data),max=Math.max(...data),range=max-min||1,x=i=>pad.l+i/(data.length-1)*(width-pad.l-pad.r),y=v=>pad.t+(max-v)/range*(height-pad.t-pad.b),path=data.map((v,i)=>`${i?"L":"M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");const zero=min<0&&max>0?`<line x1="${pad.l}" y1="${y(0)}" x2="${width-pad.r}" y2="${y(0)}" stroke="#a9a59d" stroke-dasharray="3 4"/>`:"";const color=kind==="drawdown"?"#c63f32":kind==="sharpe"?"#304d76":"#27745c";$("ra-lens-chart").innerHTML=`<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="${kind} 시계열"><g fill="none">${[0,.25,.5,.75,1].map(t=>`<line x1="${pad.l}" y1="${pad.t+t*(height-pad.t-pad.b)}" x2="${width-pad.r}" y2="${pad.t+t*(height-pad.t-pad.b)}" stroke="#dedad1"/>`).join("")}${zero}<path d="${path}" stroke="${color}" stroke-width="2" vector-effect="non-scaling-stroke"/></g><g fill="#777a75" font-size="10" font-family="ui-monospace,monospace"><text x="${pad.l}" y="${height-10}">2024-01</text><text x="${width/2}" y="${height-10}" text-anchor="middle">2025-04</text><text x="${width-pad.r}" y="${height-10}" text-anchor="end">2026-08</text><text x="${pad.l-8}" y="${pad.t+4}" text-anchor="end">${max.toFixed(1)}</text><text x="${pad.l-8}" y="${height-pad.b}" text-anchor="end">${min.toFixed(1)}</text></g></svg>`;const config={drawdown:["Underwater path",`Worst ${min.toFixed(2)}%`,"Peak-to-trough, net of modeled costs"],sharpe:["63-day rolling Sharpe",`Low ${min.toFixed(2)} / High ${max.toFixed(2)}`,"252D annualized · risk-free 4.1%"],vol:["63-day realized volatility",`Range ${min.toFixed(1)}–${max.toFixed(1)}%`,"Close-to-close · 252D annualized"]}[kind];$("ra-lens-title").textContent=config[0];$("ra-lens-min").textContent=config[1];$("ra-lens-note").textContent=config[2]}
  document.querySelector(".ra-lens-controls").addEventListener("click",e=>{const b=e.target.closest("button[data-lens]");if(!b)return;document.querySelectorAll(".ra-lens-controls button").forEach(x=>x.classList.toggle("selected",x===b));press(".ra-lens-controls button",b);lens(b.dataset.lens)});

  const tradeCopy={0:["추세 복귀 가설이 끝까지 유지됐습니다.","부분 청산 뒤 잔여 수량을 신호 반전과 목표가 중첩 구간에서 종료했습니다.","$184.20","Signal decay + target"],1:["변동성 확대와 모멘텀 붕괴가 일치했습니다.","평균 회귀가 빠르게 진행되어 보유시간을 줄이고 계획된 조건에서 종료했습니다.","$132.80","Residual mean reversion"],2:["확산도 반등이 가격으로 이어지지 않았습니다.","진입 후 breadth가 다시 약화되어 추가 진입 없이 시간 손절과 가격 손절을 함께 실행했습니다.","$96.40","Time stop + price stop"]};
  function renderTrade(index){const t=d.trades[index],copy=tradeCopy[index];$("ra-trade-code").textContent=`${t.id} · ${t.symbol} ${t.side}`;$("ra-trade-date").textContent=`${t.date} · ${t.duration}`;$("ra-trade-pnl").textContent=`${t.pnl>=0?"+":"−"}$${Math.abs(t.pnl).toLocaleString()}`;$("ra-trade-pnl").style.color=t.pnl>=0?"var(--ra-green)":"var(--ra-red)";$("ra-trade-heading").textContent=copy[0];$("ra-trade-note").textContent=copy[1];$("ra-trade-prices").textContent=`${t.entry.toFixed(2)} → ${t.exit.toFixed(2)}`;$("ra-trade-return").textContent=`${t.returnPct>=0?"+":""}${t.returnPct.toFixed(2)}% / ${t.pnl>=0?"+":"−"}$${Math.abs(t.pnl).toLocaleString()}`;$("ra-trade-cost").textContent=copy[2];$("ra-trade-decision").textContent=copy[3];QuantCharts.candles($("ra-candles"),t,{height:390})}
  document.querySelector(".ra-trade-tabs").addEventListener("click",e=>{const b=e.target.closest("button[data-trade]");if(!b)return;document.querySelectorAll(".ra-trade-tabs button").forEach(x=>x.classList.toggle("selected",x===b));press(".ra-trade-tabs button",b);renderTrade(Number(b.dataset.trade))});
  press(".ra-lens-controls button",document.querySelector(".ra-lens-controls .selected"));
  press(".ra-trade-tabs button",document.querySelector(".ra-trade-tabs .selected"));
  lens("drawdown");renderTrade(2);
})();
