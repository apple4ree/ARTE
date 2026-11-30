"use strict";

const DATA_URL = document.body.dataset.reportUrl ||
  "profile38-entry-guard-transfer.json?v=20260729-v1";
const integer = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 0 });

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function fmt(value, digits = 1) {
  if (value === null || value === undefined || value === "") return "—";
  const number = Number(value);
  if (!Number.isFinite(number)) return "—";
  return number.toLocaleString("ko-KR", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

function signed(value, digits = 1) {
  if (value === null || value === undefined || value === "") return "—";
  const number = Number(value);
  if (!Number.isFinite(number)) return "—";
  return `${number > 0 ? "+" : ""}${fmt(number, digits)}`;
}

function polarity(value) {
  return Number(value) >= 0 ? "positive" : "negative";
}

function statusBadge(judgment) {
  return `<span class="status ${esc(judgment.status)}">${esc(judgment.label)}</span>`;
}

function renderHero(data) {
  const aggregate = data.aggregate;
  const cards = [
    ["대상 패키지", `${aggregate.source_candidates}개`, "기존 수익 2 · 손해 2"],
    ["표본 유지 통과", `${aggregate.eligible_guards}/4`, "baseline fill 50% 이상"],
    ["forward net 개선", `${aggregate.eligible_forward_net_improved}/${aggregate.eligible_guards}`, "유지조건 통과안 기준"],
    ["forward 효율 개선", `${aggregate.eligible_forward_efficiency_improved}/${aggregate.eligible_guards}`, "시도당 평균 기준"],
  ];
  document.querySelector("#heroMetrics").innerHTML = cards.map(([label, value, note]) => `
    <article class="hero-metric"><span>${esc(label)}</span><strong>${esc(value)}</strong><small>${esc(note)}</small></article>
  `).join("");
  document.querySelector("#headlineAnswer").textContent =
    `${data.method_conclusion.answer} ${data.method_conclusion.usable_method}`;
}

function renderContract(data) {
  const contract = data.experiment_contract;
  const cards = [
    ["Select", "기존 수익 2 · 손해 2", contract.source_selection],
    ["Reset", "현재 실행 baseline", contract.current_baseline_note],
    ["Feature", "비진입 feature 1개", contract.feature_rule],
    ["Sweep", "tail 10~50%", contract.guard_rule],
    ["Lock", "다음 5일 직접 비교", contract.forward_rule],
  ];
  document.querySelector("#contractGrid").innerHTML = cards.map(([label, title, detail]) => `
    <article class="contract-card"><span>${esc(label)}</span><strong>${esc(title)}</strong><p>${esc(detail)}</p></article>
  `).join("");
}

function renderReset(data) {
  document.querySelector("#resetRows").innerHTML = data.candidates.map((row) => {
    const current = row.current_baseline;
    return `<tr>
      <td><span class="hash">${esc(row.short_hash)}</span><br><small>${esc(row.run_key)}</small></td>
      <td>${esc(row.source_class_label)}</td>
      <td class="${polarity(row.historical_oos1.sum_queue_net_bps)}">${signed(row.historical_oos1.sum_queue_net_bps, 1)} bps</td>
      <td class="${polarity(current.sum_queue_net_bps)}">${signed(current.sum_queue_net_bps, 1)} bps</td>
      <td>${integer.format(current.attempts)} / ${integer.format(current.fills)}</td>
      <td>${current.positive_dates}/${current.total_dates}</td>
    </tr>`;
  }).join("");
  const screening = data.current_candidate_screening;
  document.querySelector("#screeningNote").innerHTML =
    `<strong>현재 실행 양수 후보 탐색: ${screening.positive}/${screening.packages}</strong> · ` +
    `${esc(screening.run_key)} 26개를 모두 OOS-1~3에 재생했지만 전부 음수였습니다. ` +
    `가장 덜 음수인 패키지도 ${signed(screening.best.sum_queue_net_bps, 1)}bps여서, ` +
    `${esc(screening.selection_effect)}.`;
}

function renderFeatures(data) {
  document.querySelector("#featureCards").innerHTML = data.candidates.map((row) => {
    const evidence = row.feature_evidence;
    const guard = row.guard;
    const focus = row.loss_population.focus_by_period;
    const periodDeltas = Object.entries(evidence.period_delta_pp);
    return `<article class="feature-card">
      <header><span>${esc(row.source_class_label)} · ${esc(row.run_key)}</span><b>${esc(row.short_hash)}</b></header>
      <h3>${esc(evidence.feature)}</h3>
      <span class="guard-chip">${esc(evidence.feature)} ${esc(guard.operator)} q${Math.round(guard.quantile * 100)}</span>
      <div class="focus-counts">${Object.entries(focus).map(([period, count]) =>
        `<span>${esc(period)} focus ${integer.format(count)}건</span>`
      ).join("")}</div>
      <div class="period-deltas">${periodDeltas.map(([period, value]) =>
        `<span class="${polarity(value)}">${esc(period)} ${signed(value, 1)}pp</span>`
      ).join("")}</div>
      <p>pooled Δ ${signed(evidence.pooled_median_delta_pp, 1)}pp · rank-biserial ${signed(evidence.pooled_rank_biserial, 3)} · BH q ${fmt(evidence.pooled_bh_q, 4)}</p>
    </article>`;
  }).join("");
}

function renderSweeps(data) {
  document.querySelector("#sweepCards").innerHTML = data.candidates.map((row) => {
    const series = [
      { label: "baseline", value: row.sweep.baseline.sum_queue_net_bps, selected: false },
      ...row.sweep.variants.map((variant) => ({
        label: `${Math.round(variant.removed_tail_fraction * 100)}% 제거`,
        value: variant.overall.sum_queue_net_bps,
        selected: variant.selected,
      })),
    ];
    const maxAbs = Math.max(...series.map((item) => Math.abs(Number(item.value))));
    return `<article class="sweep-card">
      <header><b>${esc(row.short_hash)} · ${esc(row.guard.feature)}</b>${statusBadge(row.judgment)}</header>
      <div class="sweep-rows">${series.map((item) => {
        const width = Math.max(1.5, Math.abs(Number(item.value)) / maxAbs * 50);
        return `<div class="sweep-row ${item.selected ? "selected" : ""}">
          <span>${esc(item.label)}</span>
          <div class="sweep-track"><i class="sweep-fill ${polarity(item.value)}" style="width:${width}%"></i></div>
          <b class="${polarity(item.value)}">${signed(item.value, 0)}</b>
        </div>`;
      }).join("")}</div>
      <div class="eligibility-note">선택 ${esc(row.guard.label)} · fill ${integer.format(row.sweep.selected.fills)} / 최소 ${integer.format(row.guard.minimum_fills)} · ${row.guard.eligibility_met ? "유지조건 통과" : "유지조건 탈락"}</div>
    </article>`;
  }).join("");
}

function renderForward(data) {
  document.querySelector("#forwardRows").innerHTML = data.candidates.map((row) => {
    const baseline = row.forward.baseline.summary;
    const selected = row.forward.selected_guard.summary;
    const delta = row.forward.delta_guard_minus_baseline;
    return `<tr>
      <td><span class="hash">${esc(row.short_hash)}</span></td>
      <td>${statusBadge(row.judgment)}</td>
      <td class="${polarity(baseline.sum_queue_net_bps)}">${signed(baseline.sum_queue_net_bps, 1)}</td>
      <td class="${polarity(selected.sum_queue_net_bps)}">${signed(selected.sum_queue_net_bps, 1)}</td>
      <td class="${polarity(delta.sum_queue_net_bps)}">${signed(delta.sum_queue_net_bps, 1)}</td>
      <td class="${polarity(delta.mean_queue_net_bps_per_attempt)}">${signed(delta.mean_queue_net_bps_per_attempt, 3)}</td>
      <td>${baseline.positive_dates}/${baseline.total_dates} → ${selected.positive_dates}/${selected.total_dates}</td>
      <td>${fmt(baseline.profit_factor, 3)} → ${fmt(selected.profit_factor, 3)}</td>
    </tr>`;
  }).join("");

  document.querySelector("#forwardCards").innerHTML = data.candidates.map((row) => {
    const baseline = row.forward.baseline.summary;
    const selected = row.forward.selected_guard.summary;
    const delta = row.forward.delta_guard_minus_baseline;
    return `<article class="forward-card">
      <header><b>${esc(row.short_hash)} · ${esc(row.guard.feature)}</b>${statusBadge(row.judgment)}</header>
      <div class="forward-metrics">
        <div><span>net 차이</span><strong class="${polarity(delta.sum_queue_net_bps)}">${signed(delta.sum_queue_net_bps, 1)}</strong></div>
        <div><span>시도 / 체결</span><strong>${integer.format(baseline.attempts)}/${integer.format(baseline.fills)} → ${integer.format(selected.attempts)}/${integer.format(selected.fills)}</strong></div>
        <div><span>상위 5건 제거 차이</span><strong class="${polarity(delta.remove_top_5_trades_bps)}">${signed(delta.remove_top_5_trades_bps, 1)}</strong></div>
      </div>
      <p>${esc(row.judgment.detail)}</p>
    </article>`;
  }).join("");
}

function renderMethod(data) {
  const allLoss = data.experiment_contract.feature_population ===
    "all_loss_vs_profit";
  const steps = allLoss ? [
    ["1", "baseline 고정", "직전 실험과 같은 현재 실행 OOS-1~3 baseline 사용"],
    ["2", "전체 손실 결합", "최고 BID 음수 손실과 나머지 손실을 한 모집단으로 결합"],
    ["3", "수익과 비교", "비-entry feature가 세 기간에서 같은 방향인지 확인"],
    ["4", "대칭 tail sweep", "손실 방향의 10~50%를 5단계로 제거"],
    ["5", "표본 유지 gate", "fill 50% 이상과 양수 날짜 감소 제한을 먼저 적용"],
    ["6", "고정 forward", "선택에 쓰지 않은 다음 5일에서 baseline과 비교"],
  ] : [
    ["1", "baseline 재생", "과거 표기 대신 현재 실행으로 OOS-1~3를 다시 계산"],
    ["2", "초반 역행 분리", "체결 뒤 최고 BID가 한 번도 양수가 아닌 손실을 focus로 분리"],
    ["3", "방향 반복 확인", "기존 진입 외 feature가 기간별 같은 방향인지 확인"],
    ["4", "대칭 tail sweep", "위험 방향의 10~50%를 5단계로 제거"],
    ["5", "표본 유지 gate", "fill 50% 이상과 양수 날짜 감소 제한을 먼저 적용"],
    ["6", "고정 forward", "다음 5일 baseline을 이겨야 개선으로 판정"],
  ];
  document.querySelector("#methodSteps").innerHTML = steps.map(([number, title, detail]) => `
    <article class="method-step"><span>${esc(number)}</span><strong>${esc(title)}</strong><p>${esc(detail)}</p></article>
  `).join("");
  document.querySelector("#methodNo").textContent = data.method_conclusion.answer;
  document.querySelector("#methodYes").textContent = data.method_conclusion.usable_method;
  document.querySelector("#methodBoundary").textContent = data.method_conclusion.observed_boundary;
}

function renderReproduction(data) {
  document.querySelector("#scriptList").innerHTML = data.reproduction.scripts.map((path) =>
    `<code>${esc(path)}</code>`
  ).join("");
  document.querySelector("#artifactList").innerHTML = data.candidates.flatMap((row) =>
    Object.entries(row.artifacts).map(([label, path]) =>
      `<code>${esc(row.short_hash)} · ${esc(label)} · ${esc(path)}</code>`
    )
  ).join("");
}

function render(data) {
  renderHero(data);
  renderContract(data);
  renderReset(data);
  renderFeatures(data);
  renderSweeps(data);
  renderForward(data);
  renderMethod(data);
  renderReproduction(data);
}

fetch(DATA_URL, { cache: "no-store" })
  .then((response) => {
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  })
  .then(render)
  .catch((error) => {
    document.querySelector(".report").insertAdjacentHTML(
      "afterbegin",
      `<div class="error">전이성 검증 데이터를 불러오지 못했습니다: ${esc(error.message)}</div>`
    );
  });
