(() => {
  "use strict";
  const DATA_URL = "prior-day-atlas-sweep-results.json?v=20260803-v1";
  const $ = (selector) => document.querySelector(selector);
  const node = (tag, className, text) => { const el = document.createElement(tag); if (className) el.className = className; if (text !== undefined) el.textContent = text; return el; };
  const number = (value, digits = 0) => new Intl.NumberFormat("ko-KR", {minimumFractionDigits:digits, maximumFractionDigits:digits}).format(Number(value));
  const signed = (value, digits = 2) => `${Number(value) >= 0 ? "+" : ""}${number(value, digits)}`;

  function renderFunnel(data) {
    const f = data.funnel;
    const rows = [
      ["전체 실행", f.runs, "3종목군 × 8개 창", ""],
      ["후보 없음", f.no_promotion_runs, "음성 결과 보존", "bad"],
      ["OOS 도달", f.oos_runs, "패키지 생성 가능", ""],
      ["패키지 관측", f.packages, `비양수 ${f.non_positive_packages}`, ""],
      ["양수 결과", f.positive_packages, `서로 다른 거래 ${f.distinct_positive_behaviors}`, "good"],
    ];
    const root = $("#funnel"); root.replaceChildren();
    rows.forEach(([label, value, note, cls]) => { const card=node("article",cls); card.append(node("span","",label),node("strong","",number(value)),node("small","",note)); root.append(card); });
  }

  function renderReference(data) {
    const a = data.reference_audit;
    const rows = [
      ["Discovery · Eval 참조", number(a.discovery_recorded_references), "저장된 종목·날짜 기준일", ""],
      ["당일·미래 참조", number(a.discovery_same_or_future + a.oos_same_or_future), "기록된 전체 기준일", ""],
      ["OOS 기준일 커버리지", `${number(a.oos_coverage * 100, 1)}%`, `${number(a.oos_resolved)} / ${number(a.oos_slots)}`, ""],
      ["OOS 기준일 없음", number(a.oos_missing), "해당 종목·일 거래 건너뜀", "alert"],
    ];
    const root=$("#referenceAudit"); root.replaceChildren(); rows.forEach(([label,value,note,cls])=>{const card=node("article",`audit-card ${cls}`.trim());card.append(node("span","",label),node("strong","",value),node("small","",note));root.append(card);});
  }

  function renderWindows(data) {
    const root=$("#windowMap");root.replaceChildren();root.append(node("div","corner","종목군"));
    for(let w=0;w<data.contract.windows;w+=1)root.append(node("div","window-head",`W${w}`));
    data.contract.clusters.forEach((cluster)=>{
      root.append(node("div","cluster-head",`${cluster}\n${data.contract.cluster_sizes[cluster]}종목`));
      for(let w=0;w<data.contract.windows;w+=1){const row=data.window_rows.find((x)=>x.cluster===cluster&&x.window===w);const cell=node("article",`window-cell ${row.state}`);cell.append(node("strong","",row.state==="positive"?"양수 포함":row.state==="non_positive"?"비양수":"후보 없음"),node("span","",row.reason),node("small","",row.attempts?`시도 ${number(row.attempts)} · 체결 ${number(row.fills)}`:"OOS 패키지 0"));root.append(cell);}
    });
  }

  function renderPerformance(data) {
    const p=data.performance,f=data.funnel;const rows=[
      ["전체 시도",number(p.attempts),`체결 ${number(p.fills)}`,""],
      ["체결률",`${number(p.fill_rate*100,1)}%`,"maker-or-skip",""],
      ["총 순손익",`${signed(p.sum_queue_net_bps,2)} bps`,`패키지 ${number(f.packages)}개 합계`,p.sum_queue_net_bps>=0?"positive":"negative"],
      ["시도당 평균",`${signed(p.mean_queue_net_bps_per_attempt,3)} bps`,"미체결 시도 net 0 포함",p.mean_queue_net_bps_per_attempt>=0?"positive":"negative"],
    ];const root=$("#performance");root.replaceChildren();rows.forEach(([label,value,note,cls])=>{const card=node("article",`metric ${cls}`.trim());card.append(node("span","",label),node("strong","",value),node("small","",note));root.append(card);});$("#pnlBar").style.width=`${Math.min(49,Math.max(8,Math.abs(p.mean_queue_net_bps_per_attempt)*18))}%`;
  }

  function renderPositive(data) {
    const root=$("#positivePackages");root.replaceChildren();const seen=new Set();data.positive_packages.forEach((row)=>{const duplicate=seen.has(row.behavior_group);seen.add(row.behavior_group);const card=node("article",`positive-card ${duplicate?"duplicate":""}`.trim());const header=node("header");header.append(node("b","",`${row.cluster} · W${row.window}`),node("span","",duplicate?`${row.behavior_group} 동일 거래`:`${row.behavior_group} 고유 거래`));card.append(header,node("strong","",`${signed(row.sum_queue_net_bps,2)} bps`),node("small","",`시도 ${number(row.attempts)} · 체결 ${number(row.fills)} · 평균 ${signed(row.mean_queue_net_bps_per_attempt,3)}`),node("code","",row.formula));root.append(card);});
  }

  function renderArity(data) {
    const a=data.arity;const stages=[["평가 카드","eval_cards"],["승격","promoted"],["OOS 패키지","oos_packages"]];const max=Math.max(...stages.flatMap(([,key])=>[a[key]["3"],a[key]["4"]]),1);const root=$("#arityChart");root.replaceChildren();stages.forEach(([stage,key])=>{[3,4].forEach((arity)=>{const value=a[key][String(arity)];const row=node("div","arity-row");row.append(node("strong","",`${stage} · ${arity}조건`));const track=node("div","arity-track");const fill=node("div","arity-fill",value?number(value):"");fill.style.width=`${value?Math.max(2,value/max*100):0}%`;track.append(fill);row.append(track,node("div","arity-value",`${number(value)}개`));root.append(row);});});
  }

  function renderMatrix(data) {
    const root=$("#nextMatrix");root.replaceChildren();root.append(node("div","head","백분위 정책"),node("div","head","3조건"),node("div","head","4조건"));data.next_experiment.threshold_policies.forEach((policy)=>{root.append(node("div","row-head",policy.label));data.next_experiment.arities.forEach((arity)=>{const cell=node("div","cell");cell.append(node("span","",`${arity}조건 후보만 별도 순위`),node("b","",`Top ${data.next_experiment.equal_top_k}`));root.append(cell);});});
  }

  function render(data) {
    $("#decisionLabel").textContent=data.decision.label;$("#decisionSummary").textContent=data.decision.summary;
    renderFunnel(data);renderReference(data);renderWindows(data);renderPerformance(data);renderPositive(data);renderArity(data);renderMatrix(data);
    const list=$("#boundaries");list.replaceChildren();data.boundaries.forEach((text)=>list.append(node("li","",text)));$("#footnote").textContent=`생성 ${data.created_at} UTC · ${data.sources.sweep}`;
  }
  fetch(DATA_URL,{cache:"no-store"}).then((response)=>{if(!response.ok)throw new Error(response.status);return response.json();}).then(render).catch((error)=>{$("#decisionSummary").textContent=`결과 파일을 불러오지 못했습니다: ${error.message}`;});
})();
