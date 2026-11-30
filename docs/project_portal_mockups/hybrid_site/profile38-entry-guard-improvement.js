"use strict";

const DATA_URL = "profile38-entry-guard-improvement.json?v=20260729-v2";

const integer = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 0 });

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function fmt(value, digits = 2) {
  const numeric = Number(value);
  if (!Number.isFinite(numeric)) return "—";
  return numeric.toLocaleString("ko-KR", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

function signed(value, digits = 2) {
  const numeric = Number(value);
  if (!Number.isFinite(numeric)) return "—";
  return `${numeric > 0 ? "+" : ""}${fmt(numeric, digits)}`;
}

function polarity(value) {
  return Number(value) >= 0 ? "positive" : "negative";
}

function qLabel(value) {
  return `q${Math.round(Number(value) * 100)}`;
}

function conditionText(predicate) {
  const [feature, op, quantile] = predicate;
  return `${feature} ${op} ${qLabel(quantile)}`;
}

function renderHero(data) {
  const baseline = data.ask_depth_experiment.rows[0].overall;
  const selected = data.ask_depth_experiment.rows.find(
    (row) => Number(row.quantile) === Number(data.ask_depth_experiment.selected_quantile)
  ).overall;
  const forwardBaseline = data.forward_oos.baseline.summary;
  const forwardSelected = data.forward_oos.selected.summary;
  document.querySelector("#heroScore").innerHTML = `
    <article class="before">
      <span>현재 실행 baseline · OOS-1~3</span>
      <strong>${signed(baseline.sum_queue_net_bps, 0)}</strong>
      <small>${integer.format(baseline.attempts)} attempts · ${baseline.positive_dates}/${baseline.total_dates} positive days</small>
    </article>
    <i>→</i>
    <article class="after">
      <span>ask depth q20 · OOS-1~3</span>
      <strong>${signed(selected.sum_queue_net_bps, 0)}</strong>
      <small>다음 5일 q20 ${signed(forwardSelected.sum_queue_net_bps, 0)} · baseline ${signed(forwardBaseline.sum_queue_net_bps, 0)} bps</small>
    </article>`;
}

function renderContract(data) {
  const setting = data.experiment_setting;
  const cards = [
    ["Threshold", "pooled frozen discovery", setting.threshold_contract],
    ["Execution", "maker entry → maker exit", setting.exit_execution],
    ["Changed", "entry guard 1개", setting.changed_component],
    ["Unchanged", "universe · exit · fee", setting.unchanged_components.join(" · ")],
  ];
  document.querySelector("#contractCards").innerHTML = cards.map(([label, title, detail]) => `
    <article class="contract-card">
      <span>${esc(label)}</span>
      <strong>${esc(title)}</strong>
      <p>${esc(detail)}</p>
    </article>`).join("");

  const baseChips = data.baseline_rule.entry.map((row) =>
    `<span class="rule-chip">${esc(conditionText(row))}</span>`
  ).join("");
  const selectedChips = data.selected_rule.entry.map((row, index) =>
    `<span class="rule-chip ${index === data.selected_rule.entry.length - 1 ? "added" : ""}">${esc(conditionText(row))}</span>`
  ).join("");
  document.querySelector("#ruleFlow").innerHTML = `
    <article class="rule-box">
      <header><b>Baseline · 4-condition AND</b><span>${esc(data.identity.base_content_hash)}</span></header>
      <div class="rule-chips">${baseChips}</div>
    </article>
    <div class="rule-arrow">→</div>
    <article class="rule-box selected">
      <header><b>Selected · 5-condition AND</b><span>${esc(data.identity.selected_content_hash)}</span></header>
      <div class="rule-chips">${selectedChips}</div>
    </article>`;

  const timeline = [
    ["Discovery", setting.discovery_dates, "entry·exit 기준분포 고정"],
    ["OOS-1", setting.oos_periods["OOS-1"], "baseline 및 개선 탐색"],
    ["OOS-2", setting.oos_periods["OOS-2"], "baseline 및 개선 탐색"],
    ["OOS-3", setting.oos_periods["OOS-3"], "baseline 및 개선 탐색"],
    ["Forward", setting.forward_dates, "baseline · 고정 q20 동시 비교"],
  ];
  document.querySelector("#dateTimeline").innerHTML = timeline.map(([label, dates, note]) => `
    <article class="date-stage">
      <span>${esc(label)}</span>
      <b>${esc(dates[0])} → ${esc(dates[dates.length - 1])}</b>
      <small>${esc(note)} · ${dates.length}일</small>
    </article>`).join("");
}

function renderRebuild(data) {
  const old = data.analysis_rebuild.old_oos1_only;
  const current = data.analysis_rebuild.current_oos1_to_oos3;
  const population = (klass, label, attempts, losses, negative, other, profit, note) => `
    <article class="population-card ${klass}">
      <span>${esc(label)}</span>
      <strong>${integer.format(losses)} losses</strong>
      <small>${esc(note)}${attempts ? ` · ${integer.format(attempts)} attempts` : ""}</small>
      <dl>
        <div><dt>최고 BID 음수</dt><dd>${integer.format(negative)}</dd></div>
        <div><dt>나머지 손실</dt><dd>${integer.format(other)}</dd></div>
        <div><dt>수익 비교군</dt><dd>${integer.format(profit)}</dd></div>
      </dl>
    </article>`;
  const currentLosses = current.groups.negative_peak_loss + current.groups.other_loss;
  document.querySelector("#rebuildComparison").innerHTML = `
    ${population("", "기존 페이지", null, old.losses, old.negative_peak_loss, old.other_loss, old.profit, "historical OOS-1 only")}
    <div class="rebuild-arrow">→</div>
    ${population("current", "현재 재분석", current.attempts, currentLosses, current.groups.negative_peak_loss, current.groups.other_loss, current.groups.profit, "current OOS-1~3")}`;

  document.querySelector("#lossPeriodGrid").innerHTML = Object.entries(current.by_period).map(([period, row]) => {
    const losses = row.negative_peak_loss + row.other_loss;
    const rate = losses ? row.negative_peak_loss / losses * 100 : 0;
    return `
      <article class="loss-period-card">
        <span>${esc(period)}</span>
        <div>
          <b>${integer.format(row.negative_peak_loss)}건</b>
          <small>손실 ${integer.format(losses)}건 중 ${fmt(rate, 1)}%<br>${integer.format(row.attempts)} attempts · ${integer.format(row.filled)} fills</small>
        </div>
      </article>`;
  }).join("");
  document.querySelector("#focusDefinition").textContent = data.analysis_rebuild.focus_definition;
  document.querySelector("#normalizationDefinition").textContent =
    `정규화: ${data.analysis_rebuild.normalization} · 검정: ${data.analysis_rebuild.tests.pooled}`;
}

function featureInterpretation(row) {
  const periods = Object.values(row.period_delta_vs_other_loss_pp);
  const allNegative = periods.every((value) => Number(value) < 0);
  const allPositive = periods.every((value) => Number(value) > 0);
  if (row.feature === "ask_depth_total_5") return "세 기간 모두 낮음 · guard 후보";
  if (row.feature === "deep_depth_imbalance_6_10") return "OOS-3에서 방향 반전";
  if (allNegative) return "세 기간 모두 낮음";
  if (allPositive) return "세 기간 모두 높음";
  return "기간별 방향 불일치";
}

function renderFeatures(data) {
  const features = data.analysis_rebuild.features;
  document.querySelector("#featureRows").innerHTML = features.map((row) => {
    const contrast = row.vs_other_loss;
    const deltas = Object.entries(row.period_delta_vs_other_loss_pp);
    return `
      <tr>
        <td><code>${esc(row.feature)}</code></td>
        <td>${fmt(row.negative_peak_signal_median_pct, 1)}%</td>
        <td class="delta ${polarity(contrast.median_delta_pp)}">${signed(contrast.median_delta_pp, 1)}pp</td>
        <td>${fmt(contrast.bh_q_value, 4)}</td>
        <td><div class="period-deltas">${deltas.map(([period, value]) =>
          `<span class="${polarity(value)}">${esc(period.replace("OOS-", "O"))} ${signed(value, 1)}</span>`
        ).join("")}</div></td>
        <td>${esc(featureInterpretation(row))}</td>
      </tr>`;
  }).join("");

  const ask = features.find((row) => row.feature === "ask_depth_total_5");
  const deep = features.find((row) => row.feature === "deep_depth_imbalance_6_10");
  const matched = features.find((row) => row.feature === "vamp_bbo");
  document.querySelector("#featureCallouts").innerHTML = `
    <article class="feature-callout">
      <span>방향 반복</span>
      <strong>ask depth는 -24.2 / -21.4 / -15.3pp</strong>
      <p>나머지 손실보다 세 기간 모두 낮아, 낮은 매도호가 깊이를 제외하는 <code>&gt; qN</code> guard 방향을 택했습니다.</p>
    </article>
    <article class="feature-callout">
      <span>첫 후보의 약점</span>
      <strong>deep depth는 OOS-3 ${signed(deep.period_delta_vs_other_loss_pp["OOS-3"], 1)}pp</strong>
      <p>OOS-1·2에서 낮았지만 OOS-3에서 뒤집혀, q50 전체 양수만으로 최종 채택하지 않았습니다.</p>
    </article>
    <article class="feature-callout">
      <span>통계 범위</span>
      <strong>ask depth pooled q=${fmt(ask.vs_other_loss.bh_q_value, 4)}</strong>
      <p>나머지 손실 대비 5% 보정 기준에는 못 미쳤습니다. 동일 종목·날짜에서 수익군 대비 남은 feature는 ${esc(matched.feature)}였습니다.</p>
    </article>`;
}

function renderSweep(rootSelector, experiment, selectedQuantile = null) {
  const rows = experiment.rows;
  const maxAbs = Math.max(...rows.map((row) => Math.abs(Number(row.overall.sum_queue_net_bps))));
  document.querySelector(rootSelector).innerHTML = rows.map((row) => {
    const value = Number(row.overall.sum_queue_net_bps);
    const width = Math.max(1.5, Math.abs(value) / maxAbs * 48);
    const isSelected = selectedQuantile !== null &&
      Number(row.quantile) === Number(selectedQuantile);
    const label = row.quantile === null ? "baseline" : qLabel(row.quantile);
    return `
      <div class="sweep-row ${isSelected ? "selected" : ""}">
        <span class="sweep-label">${esc(label)}</span>
        <div class="sweep-track">
          <i class="sweep-bar ${polarity(value)}" style="width:${width}%"></i>
        </div>
        <b class="sweep-net ${polarity(value)}">${signed(value, 0)}</b>
        <div class="sweep-periods">
          ${["OOS-1", "OOS-2", "OOS-3"].map((period) => {
            const net = row.periods[period].sum_queue_net_bps;
            return `<span class="${polarity(net)}">${period.replace("OOS-", "O")} ${signed(net, 0)}</span>`;
          }).join("")}
        </div>
      </div>`;
  }).join("");
}

function renderExperiments(data) {
  document.querySelector("#deepConclusion").textContent =
    data.deep_depth_experiment.conclusion;
  document.querySelector("#askConclusion").textContent =
    data.ask_depth_experiment.conclusion;
  renderSweep("#deepSweep", data.deep_depth_experiment);
  renderSweep("#askSweep", data.ask_depth_experiment, data.ask_depth_experiment.selected_quantile);
}

function metric(label, value, note, klass = "") {
  return `<article class="metric"><span>${esc(label)}</span><strong class="${klass}">${esc(value)}</strong><small>${esc(note)}</small></article>`;
}

function renderSelected(data) {
  const rule = data.selected_rule;
  document.querySelector("#selectedPackage").innerHTML = `
    <article class="selected-rule-card">
      <span>5-condition AND entry</span>
      <div class="rule-chips">${rule.entry.map((row, index) =>
        `<span class="rule-chip ${index === rule.entry.length - 1 ? "added" : ""}">${esc(conditionText(row))}</span>`
      ).join("")}</div>
    </article>
    <article class="package-id-card">
      <span>content hash</span>
      <strong>${esc(data.identity.selected_content_hash)}</strong>
      <small>${esc(rule.package_path)}</small>
    </article>`;
  const selected = data.ask_depth_experiment.rows.find(
    (row) => Number(row.quantile) === Number(data.ask_depth_experiment.selected_quantile)
  ).overall;
  const baseline = data.ask_depth_experiment.rows[0].overall;
  document.querySelector("#selectedMetrics").innerHTML = [
    metric("전체 queue net", `${signed(selected.sum_queue_net_bps, 1)} bps`, `baseline ${signed(baseline.sum_queue_net_bps, 1)}`, "positive"),
    metric("개선폭", `${signed(selected.sum_queue_net_bps - baseline.sum_queue_net_bps, 1)} bps`, "OOS-1~3 합산", "positive"),
    metric("시도 / 체결", `${integer.format(selected.attempts)} / ${integer.format(selected.fills)}`, `${fmt(selected.fill_rate * 100, 1)}% fill`),
    metric("양수 날짜", `${selected.positive_dates} / ${selected.total_dates}`, "OOS-1~3"),
    metric("상위 5건 제거", `${signed(selected.remove_top_5_trades_bps, 1)} bps`, "남은 전체 net", polarity(selected.remove_top_5_trades_bps)),
  ].join("");
}

function renderForward(data) {
  const forward = data.forward_oos;
  const baseline = forward.baseline;
  const selected = forward.selected;
  const baseSummary = baseline.summary;
  const selectedSummary = selected.summary;
  const baseOutcomes = baseline.outcomes;
  const selectedOutcomes = selected.outcomes;
  const delta = forward.delta_selected_minus_baseline;
  document.querySelector("#forwardKpis").innerHTML = [
    metric("queue net · baseline → q20", `${signed(baseSummary.sum_queue_net_bps, 1)} → ${signed(selectedSummary.sum_queue_net_bps, 1)}`, `Δ ${signed(delta.sum_queue_net_bps, 1)} bps`),
    metric("시도 · baseline → q20", `${integer.format(baseSummary.attempts)} → ${integer.format(selectedSummary.attempts)}`, `Δ ${integer.format(delta.attempts)}건`),
    metric("체결 · baseline → q20", `${integer.format(baseSummary.fills)} → ${integer.format(selectedSummary.fills)}`, `Δ ${integer.format(delta.fills)}건`),
    metric("시도당 평균 · baseline → q20", `${signed(baseSummary.mean_queue_net_bps_per_attempt, 3)} → ${signed(selectedSummary.mean_queue_net_bps_per_attempt, 3)}`, `Δ ${signed(delta.mean_queue_net_bps_per_attempt, 3)} bps`, polarity(delta.mean_queue_net_bps_per_attempt)),
    metric("양수 날짜 · baseline → q20", `${baseSummary.positive_dates}/${baseSummary.total_dates} → ${selectedSummary.positive_dates}/${selectedSummary.total_dates}`, "동일한 5거래일", "positive"),
    metric("profit factor · baseline → q20", `${fmt(baseOutcomes.profit_factor, 3)} → ${fmt(selectedOutcomes.profit_factor, 3)}`, `win ${fmt(baseOutcomes.win_rate * 100, 1)}% → ${fmt(selectedOutcomes.win_rate * 100, 1)}%`, "positive"),
  ].join("");

  const dateRows = forward.dates.map((date) => [
    date,
    baseline.per_date[date],
    selected.per_date[date],
  ]);
  const maxDate = Math.max(...dateRows.flatMap(([, baseRow, selectedRow]) => [
    Math.abs(Number(baseRow.sum_queue_net_bps)),
    Math.abs(Number(selectedRow.sum_queue_net_bps)),
  ]));
  document.querySelector("#forwardDates").innerHTML = dateRows.map(([date, baseRow, selectedRow]) => {
    const baseNet = Number(baseRow.sum_queue_net_bps);
    const selectedNet = Number(selectedRow.sum_queue_net_bps);
    return `
      <div class="comparison-group">
        <strong>${date.slice(4, 6)}-${date.slice(6, 8)}</strong>
        <div class="comparison-bar-row">
          <span>baseline</span>
          <div class="bar-track"><i class="bar-fill baseline ${polarity(baseNet)}" style="width:${Math.max(2, Math.abs(baseNet) / maxDate * 100)}%"></i></div>
          <b class="${polarity(baseNet)}">${signed(baseNet, 1)}</b>
        </div>
        <div class="comparison-bar-row">
          <span>q20</span>
          <div class="bar-track"><i class="bar-fill selected ${polarity(selectedNet)}" style="width:${Math.max(2, Math.abs(selectedNet) / maxDate * 100)}%"></i></div>
          <b class="${polarity(selectedNet)}">${signed(selectedNet, 1)}</b>
        </div>
      </div>`;
  }).join("");
  document.querySelector("#forwardDateSummary").textContent =
    `baseline ${baseSummary.positive_dates}/${baseSummary.total_dates} · q20 ${selectedSummary.positive_dates}/${selectedSummary.total_dates} 양수`;

  const tailRows = [
    ["원본", baseSummary.sum_queue_net_bps, selectedSummary.sum_queue_net_bps],
    ["상위 1건 제거", baseline.concentration.remove_top_1_trade_bps, selected.concentration.remove_top_1_trade_bps],
    ["상위 5건 제거", baseline.concentration.remove_top_5_trades_bps, selected.concentration.remove_top_5_trades_bps],
    ["상위 1% 제거", baseline.concentration.remove_top_1pct_profit_trades_bps, selected.concentration.remove_top_1pct_profit_trades_bps],
    ["상위 5% 제거", baseline.concentration.remove_top_5pct_profit_trades_bps, selected.concentration.remove_top_5pct_profit_trades_bps],
  ];
  const maxTail = Math.max(...tailRows.flatMap(([, baseValue, selectedValue]) => [
    Math.abs(Number(baseValue)),
    Math.abs(Number(selectedValue)),
  ]));
  document.querySelector("#forwardTail").innerHTML = tailRows.map(([label, baseValue, selectedValue]) => `
    <div class="comparison-group">
      <strong>${esc(label)}</strong>
      <div class="comparison-bar-row">
        <span>baseline</span>
        <div class="bar-track"><i class="bar-fill baseline ${polarity(baseValue)}" style="width:${Math.max(2, Math.abs(Number(baseValue)) / maxTail * 100)}%"></i></div>
        <b class="${polarity(baseValue)}">${signed(baseValue, 1)}</b>
      </div>
      <div class="comparison-bar-row">
        <span>q20</span>
        <div class="bar-track"><i class="bar-fill selected ${polarity(selectedValue)}" style="width:${Math.max(2, Math.abs(Number(selectedValue)) / maxTail * 100)}%"></i></div>
        <b class="${polarity(selectedValue)}">${signed(selectedValue, 1)}</b>
      </div>
    </div>`).join("");
  document.querySelector("#forwardComparisonNote").textContent = forward.comparison_note;
  document.querySelector("#coverageNote").textContent = forward.coverage_note;
}

function renderReproduction(data) {
  const reproduction = data.reproduction;
  document.querySelector("#reproductionSteps").innerHTML = reproduction.steps.map((row) => `
    <article class="repro-step">
      <span>${row.step}</span>
      <strong>${esc(row.title)}</strong>
      <p>${esc(row.detail)}</p>
    </article>`).join("");
  document.querySelector("#scriptList").innerHTML = reproduction.scripts.map((path) =>
    `<code>${esc(path)}</code>`
  ).join("");
  document.querySelector("#artifactList").innerHTML = data.artifacts.map((path) =>
    `<code>${esc(path)}</code>`
  ).join("");
  document.querySelector("#boundaryText").textContent = data.interpretation.boundary;
}

function render(data) {
  renderHero(data);
  renderContract(data);
  renderRebuild(data);
  renderFeatures(data);
  renderExperiments(data);
  renderSelected(data);
  renderForward(data);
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
      `<div class="error-card">개선 기록 데이터를 불러오지 못했습니다: ${esc(error.message)}</div>`
    );
  });
