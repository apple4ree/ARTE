(function(){
  "use strict";
  const data=window.QUANT_DATA;
  const content=window.PERFORMANCE_TEMPLATE;
  const $=id=>document.getElementById(id);
  const press=(selector,active)=>document.querySelectorAll(selector).forEach(x=>x.setAttribute("aria-pressed",String(x===active)));

  document.querySelectorAll(".rp-theme").forEach(button=>button.addEventListener("click",()=>{
    const root=document.documentElement;
    root.dataset.theme=root.dataset.theme==="dark"?"light":"dark";
  }));

  const page=document.body.dataset.page;
  document.querySelectorAll(".rp-nav a").forEach(link=>link.classList.toggle("active",link.dataset.nav===page));

  if(page==="overview"){
    $("template-strategies").innerHTML=content.strategies.map(item=>`<a class="rp-strategy" href="${item.href}"><div><span class="rp-strategy-code">${item.code}</span><h3>${item.name}</h3><p>${item.description}</p></div><div><span class="rp-badge ${item.statusClass}">${item.status}</span><span class="rp-strategy-arrow">↗</span></div><footer>${item.stats.map(([k,v])=>`<span>${k} <b>${v}</b></span>`).join("")}</footer></a>`).join("");
    $("template-events").innerHTML=content.events.map(item=>`<article class="rp-event"><time>${item.date}</time><code>${item.code}</code><div><h3>${item.title}</h3><p>${item.description}</p></div><a href="${item.href}">${item.link}</a></article>`).join("");
    QuantCharts.equity($("portfolio-equity"),{series:["net","benchmark"],height:350});
    QuantCharts.drawdown($("portfolio-drawdown"),{height:175});
  }

  if(page==="algorithm"){
    $("algo-description").textContent=data.algorithm.description;
    $("algo-hypothesis").textContent=data.algorithm.hypothesis;
    $("algo-rules").innerHTML=data.algorithm.rules.map(x=>`<li>${x}</li>`).join("");
    $("algo-params").innerHTML=data.algorithm.parameters.map(([k,v])=>`<div><dt>${k}</dt><dd>${v}</dd></div>`).join("");
    let range="all";
    const render=()=>{QuantCharts.equity($("algo-equity"),{range,series:["net","gross","benchmark"],height:380});QuantCharts.drawdown($("algo-drawdown"),{range,height:190})};
    $("algo-range").addEventListener("click",event=>{const b=event.target.closest("button[data-range]");if(!b)return;range=b.dataset.range;document.querySelectorAll("#algo-range button").forEach(x=>x.classList.toggle("selected",x===b));press("#algo-range button",b);render()});
    press("#algo-range button",document.querySelector("#algo-range .selected"));
    QuantCharts.heatmap($("algo-heatmap"));render();
  }

  if(page==="trades"){
    let selected=data.trades[0],filter="all";
    function renderDetail(){const t=selected;$("trade-code").textContent=`[예시 날짜] · ${t.id}`;$("trade-name").textContent=`${t.symbol} [SIDE]`;$("trade-pnl").textContent=`예시 ${t.pnl>=0?"+":"−"}$${Math.abs(t.pnl).toLocaleString()}`;$("trade-pnl").style.color=t.pnl>=0?"var(--rp-green)":"var(--rp-red)";$("trade-note").textContent=t.note;$("trade-prices").textContent=`[예시] ${t.entry.toFixed(2)} → ${t.exit.toFixed(2)}`;$("trade-return").textContent=`[예시] ${t.returnPct>=0?"+":""}${t.returnPct.toFixed(2)}%`;$("trade-duration").textContent="[예시 보유시간]";QuantCharts.candles($("trade-candles"),t,{height:410})}
    function renderList(){const rows=data.trades.filter(t=>filter==="all"||t.result===filter);if(!rows.some(t=>t.id===selected.id))selected=rows[0];$("trade-list").innerHTML=rows.map(t=>`<button type="button" class="rp-trade-button${t.id===selected.id?" selected":""}" data-trade="${t.id}" aria-pressed="${t.id===selected.id}"><span>[예시 날짜] · ${t.id}</span><b>${t.symbol} [SIDE]</b><em class="${t.pnl<0?"loss":""}">예시 ${t.pnl>=0?"+":"−"}$${Math.abs(t.pnl).toLocaleString()}</em></button>`).join("");renderDetail()}
    $("trade-list").addEventListener("click",event=>{const b=event.target.closest("button[data-trade]");if(!b)return;selected=data.trades.find(t=>t.id===b.dataset.trade);renderList()});
    $("trade-filter").addEventListener("click",event=>{const b=event.target.closest("button[data-filter]");if(!b)return;filter=b.dataset.filter;document.querySelectorAll("#trade-filter button").forEach(x=>x.classList.toggle("selected",x===b));press("#trade-filter button",b);renderList()});
    press("#trade-filter button",document.querySelector("#trade-filter .selected"));renderList();
  }

  if(page==="validation"){
    $("template-runs").innerHTML=content.runs.map(run=>`<article class="rp-run"><code>${run.id}</code><div><h3>${run.title}</h3><p>${run.description}</p></div>${run.metrics.map(([k,v])=>`<span>${k}<b>${v}</b></span>`).join("")}</article>`).join("");
    $("template-notes").innerHTML=content.notes.map(note=>`<article class="rp-note"><span>${note.meta}</span><h3>${note.title}</h3><p>${note.description}</p><em>[링크 입력 위치] ↗</em></article>`).join("");
  }

  if(page==="profile"){
    $("researcher-summary").textContent=content.researcher.summary;
    $("researcher-affiliation").textContent=content.researcher.affiliation;
    $("researcher-contact").textContent=content.researcher.contact;
  }
})();
