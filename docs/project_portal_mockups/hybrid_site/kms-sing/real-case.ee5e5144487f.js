'use strict';
// A manual evidence review, explicitly separate from the synthetic scenario explorer.
window.KMS_REAL_CASE_RENDER=(selected)=>{
 const c=window.KMS_REAL_CASE;
 const key=c.steps[selected]?selected:({'classify':'step7','material-change':'step7','s4-saved':'step7'})[selected]||'summary';
 const s=c.steps[key];
 const e=v=>String(v).replace(/[&<>"']/g,x=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[x]));
 const refs=ids=>ids.map(id=>{const r=c.sources[id];return `<a href="${e(r.url)}" target="_blank" rel="noopener" title="${e(r.locator)}">${e(id)} ↗</a>`;}).join(' · ');
 const list=items=>'<ul>'+items.map(x=>'<li>'+e(x)+'</li>').join('')+'</ul>';
 const order=Object.keys(c.steps),previous=order[s.number-2];
 return `<article class="real-case">
 <header class="case-heading"><p class="connection-label">해외 실제 공시 사례 · 승인되지 않은 검토 기록</p><h3>${e(c.title)}</h3><p>${e(c.mode)}</p><div class="case-dates"><span>판단 기준 ${e(c.asOf)}</span><span>자료 확인 ${e(c.reviewDate)}</span></div></header>
 <nav class="case-step-nav" aria-label="실제 사례 7단계">${order.map(k=>`<a href="#overall/${k}/case" ${k===key?'aria-current="step"':''}>${c.steps[k].number}단계</a>`).join('')}</nav>
 <div class="case-state"><strong>${s.number}/7 · ${e(s.status)}</strong><h3>${e(s.title)}</h3><p>${e(s.input)}</p></div>
 ${key==='step1'?`<div class="case-metrics"><div><strong>5,370,608</strong><span>공시 보유 주식 수</span></div><div><strong>5.72%</strong><span>해당 13F 평가액 비중</span></div></div><details class="case-source"><summary>계산식과 해석 범위</summary><p>${e(c.holdings.weightFormula)} = ${c.holdings.weightPercent.toFixed(4)}%</p><p>${e(c.holdings.shareRatioFormula)} = ${c.holdings.shareRatioPercent.toFixed(4)}%</p><p>${e(c.holdings.limits)}</p></details>`:''}
 <section><h4>이번에 실제로 한 일</h4><ol class="case-actions">${s.actions.map(x=>'<li>'+e(x)+'</li>').join('')}</ol></section>
 ${s.facts.length?`<section><h4>확인한 근거와 해석 경계</h4>${s.facts.map(f=>`<div class="case-fact"><b>${e(f.label)}</b><p>${e(f.text)}</p><small>${refs(f.refs)}</small></div>`).join('')}</section>`:''}
 ${s.memo?`<section class="case-memo"><h4>검토 메모 · 의결 의견 미확정</h4><p>${e(s.memo)}</p></section>`:''}
 <div class="output-card"><strong>이 단계의 실제 산출물</strong>${e(s.output)}</div>
 <section class="case-gaps"><h4>드러난 설계 공백</h4>${list(s.gaps)}</section>
 <section><h4>Harness에 요구되는 통제</h4><p>${e(s.control)}</p></section>
 <nav class="case-next" aria-label="사례 이전 다음">${previous?`<a href="#overall/${previous}/case">← ${s.number-1}단계</a>`:''}<a href="#overall/${s.next}/case">${s.number===7?'1단계 입력으로 돌아가기':s.number+1+'단계로 이어 보기'} →</a></nav>
 <details class="case-source"><summary>근거 목록 · 발행일과 확인 범위</summary><p>자료 확인일 ${e(c.reviewDate)}. 발행일은 아래에 개별 표시한다. 모두 직접 인용이 아닌 확인 내용 요약이다.</p>${Object.entries(c.sources).map(([id,r])=>`<section><h4><a href="${e(r.url)}" target="_blank" rel="noopener">${e(id)} · ${e(r.title)} ↗</a></h4><small>발행 ${e(r.date)} · ${e(r.locator)}</small><p>${e(r.supports)}</p><p class="connection-caution">한계: ${e(r.limit)}</p></section>`).join('')}</details>
 <details class="case-source"><summary>제외한 자료 · 과거 시점 보호</summary>${c.excluded.map(r=>`<p><a href="${e(r.url)}" target="_blank" rel="noopener">${e(r.title)} ↗</a><br>${e(r.reason)}</p>`).join('')}</details>
 <details class="case-source"><summary>조사 범위·접근 실패·미완료 기록</summary><p>${e(c.scope)}</p>${list(c.audit)}</details>
 <p class="context-note">${e(c.conclusion)}. 담당자 승인이나 실제 투표가 이루어진 것으로 표시하지 않습니다.</p></article>`;
};
