(function(){
  "use strict";
  const d=window.QUANT_DATA,$=id=>document.getElementById(id),press=(selector,active)=>document.querySelectorAll(selector).forEach(x=>x.setAttribute("aria-pressed",String(x===active)));
  $("en-description").textContent=d.algorithm.description;
  $("en-hypothesis").textContent=d.algorithm.hypothesis;
  $("en-rules").innerHTML=d.algorithm.rules.map(x=>`<li>${x}</li>`).join("");
  $("en-params").innerHTML=d.algorithm.parameters.map(([k,v])=>`<div><dt>${k}</dt><dd>${v}</dd></div>`).join("");
  $("en-caveat").textContent=d.methodology.caveat;
  const stats=[["Gross PnL","$713,540"],["Fees","−$38,210"],["Slippage","−$27,010"],["Net PnL","$648,320"],["CAGR","21.1%"],["Sharpe","1.77"],["Sortino","2.67"],["Calmar","1.78"],["Max drawdown","−11.86%"],["Win rate","58.5%"],["Profit factor","1.68"],["Volatility","8.3%"],["Trades","241"],["Avg win","+0.94%"],["Avg loss","−0.78%"],["Expectancy","+0.23R"],["Avg hold","2h 18m"],["Loss streak","6"],["Turnover","7.4×"],["Exposure","38.2%"],["Fill rate","96.8%"],["Excess return","+36.4%"],["SPY correlation","0.41"],["OOS window","6 months"]];
  $("en-stats").innerHTML=stats.map(([k,v])=>`<article><span>${k}</span><b>${v}</b></article>`).join("");
  const runs={418:{change:"청산 신호에 유동성 비용 임계값을 추가했습니다.",ret:"+64.83%",sh:"1.77",dd:"−11.86%",tr:"241",verdict:"PROMOTE TO PAPER"},407:{change:"실현 변동성 백분위에 따라 포지션 크기를 세 구간으로 조정했습니다.",ret:"+60.41%",sh:"1.69",dd:"−13.02%",tr:"253",verdict:"KEEP"},392:{change:"advance/decline impulse 합의 필터를 처음 도입했습니다.",ret:"+53.18%",sh:"1.51",dd:"−14.66%",tr:"278",verdict:"KEEP"},361:{change:"가격 잔차 모멘텀만 사용하는 비교 기준선입니다.",ret:"+31.74%",sh:"0.96",dd:"−19.82%",tr:"346",verdict:"BASELINE"}};
  document.querySelector(".en-run-list").addEventListener("click",e=>{const b=e.target.closest("button[data-run]");if(!b)return;document.querySelectorAll(".en-run-list button").forEach(x=>x.classList.toggle("selected",x===b));press(".en-run-list button",b);const r=runs[b.dataset.run];$("en-run-id").textContent=`RUN ${b.dataset.run} · COMPLETED`;$("en-run-verdict").textContent=r.verdict;$("en-run-change").textContent=r.change;$("en-run-return").textContent=r.ret;$("en-run-sharpe").textContent=r.sh;$("en-run-dd").textContent=r.dd;$("en-run-trades").textContent=r.tr});
  const ablations=[["FULL MODEL",64.83,"BASE",100],["− Breadth impulse",41.26,"−23.57pp",63.6],["− Volatility sizing",50.09,"−14.74pp",77.3],["− Liquidity gate",55.48,"−9.35pp",85.6],["− Partial exit",58.72,"−6.11pp",90.6]];
  $("en-ablation").innerHTML=ablations.map(([n,r,diff,w])=>`<article><span>${n}</span><i style="--bar:${w}%"></i><b>+${r}%</b><em>${diff}</em></article>`).join("");
  const tradeTitles=["Breadth recovery confirmed","Residual mean reversion","False recovery / time stop"],tradeNotes=["과매도 회복과 breadth 확산이 겹친 뒤 추가 진입, 0.65R 부분 청산, 신호 반전에서 최종 청산했습니다.","변동성 확대와 잔차 모멘텀 붕괴가 함께 나타난 정상적인 숏 평균 회귀 거래입니다.","breadth 반등이 지속되지 않아 추가 진입 없이 가격·시간 손절을 실행한 최악 거래 표본입니다."];
  function trade(i){const t=d.trades[i];$("en-trade-id").textContent=`${t.id} · ${t.symbol} ${t.side}`;$("en-trade-pnl").textContent=`${t.pnl>=0?"+":"−"}$${Math.abs(t.pnl).toLocaleString()}`;$("en-trade-pnl").style.color=t.pnl>=0?"var(--en-green)":"var(--en-red)";$("en-trade-title").textContent=tradeTitles[i];$("en-trade-note").textContent=tradeNotes[i];$("en-trade-prices").textContent=`${t.entry.toFixed(2)} → ${t.exit.toFixed(2)}`;$("en-trade-return").textContent=`${t.returnPct>=0?"+":""}${t.returnPct.toFixed(2)}% · ${t.duration}`;QuantCharts.candles($("en-candles"),t,{height:360})}
  document.querySelector(".en-trade-filter").addEventListener("click",e=>{const b=e.target.closest("button[data-trade]");if(!b)return;document.querySelectorAll(".en-trade-filter button").forEach(x=>x.classList.toggle("selected",x===b));press(".en-trade-filter button",b);trade(Number(b.dataset.trade))});
  QuantCharts.equity($("en-equity"),{series:["net","gross","benchmark"],height:350});
  press(".en-run-list button",document.querySelector(".en-run-list .selected"));
  press(".en-trade-filter button",document.querySelector(".en-trade-filter .selected"));
  trade(0);
})();
