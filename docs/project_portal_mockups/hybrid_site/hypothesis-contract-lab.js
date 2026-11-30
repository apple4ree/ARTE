(() => {
  "use strict";

  const DATA_URL = "hypothesis-contract-lab.json?v=20260804-v1";
  const integer = new Intl.NumberFormat("ko-KR");
  const state = { data: null, operator: "sequence", pilot: 0 };

  const $ = (selector) => document.querySelector(selector);
  const esc = (value) => String(value ?? "—").replace(/[&<>'"]/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;",
  })[char]);
  const yesNo = (value) => value ? "예" : "아니오";
  const defaultValue = (value) => {
    if (value && typeof value === "object" && "default" in value) return value.default;
    return value;
  };

  function setupNavigation() {
    const menu = $(".menu");
    const scrim = $(".nav-scrim");
    const close = () => {
      document.body.classList.remove("nav-open");
      menu?.setAttribute("aria-expanded", "false");
    };
    menu?.addEventListener("click", () => {
      const open = document.body.classList.toggle("nav-open");
      menu.setAttribute("aria-expanded", String(open));
    });
    scrim?.addEventListener("click", close);
  }

  function renderMetrics(data) {
    const corpus = data.corpus;
    $("#metricAll").textContent = integer.format(corpus.catalog_proposals);
    $("#metricStructured").textContent = integer.format(corpus.structured_proposal_records);
    $("#metricCode").textContent = integer.format(corpus.code_sources);
    $("#metricUnique").textContent = integer.format(corpus.unique_proposal_ids);
    $("#metricFixtures").textContent = `${data.experiment.passed}/${data.experiment.fixture_count}`;
    $("#longBiasCount").textContent = integer.format(corpus.side_counts.find((row) => row.key === "long")?.count || 0);
    $("#dataContractVersion").textContent = data.schema;
    $("#semanticsVersion").textContent = data.contract_version;
  }

  function renderFamilyChart(families) {
    const width = 780;
    const labelWidth = 205;
    const plotWidth = 505;
    const rowHeight = 34;
    const top = 18;
    const height = top + families.length * rowHeight + 26;
    const max = Math.max(...families.map((row) => row.count), 1);
    const ticks = [0, .25, .5, .75, 1];
    const grid = ticks.map((ratio) => {
      const x = labelWidth + ratio * plotWidth;
      return `<line class="chart-grid" x1="${x}" y1="8" x2="${x}" y2="${height - 24}"></line><text class="chart-axis" x="${x}" y="${height - 7}" text-anchor="middle">${Math.round(max * ratio)}</text>`;
    }).join("");
    const bars = families.map((row, index) => {
      const y = top + index * rowHeight;
      const barWidth = row.count / max * plotWidth;
      return `<g><text class="chart-label" x="0" y="${y + 16}">${esc(row.label)}</text><rect class="family-bar" x="${labelWidth}" y="${y + 4}" width="${barWidth}" height="19" rx="4"><title>${esc(row.label)} · ${row.count}개</title></rect><text class="chart-value" x="${Math.min(width - 24, labelWidth + barWidth + 7)}" y="${y + 18}">${row.count}</text></g>`;
    }).join("");
    $("#familyChart").innerHTML = `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="가설 계열별 수량 막대 그래프">${grid}${bars}</svg>`;
  }

  function renderShapeChart(corpus) {
    const stepColors = ["#175cd3", "#2e90fa", "#84adf4"];
    const modeColors = ["#0e9384", "#f79009"];
    const total = corpus.structured_proposal_records;
    const stepRows = corpus.step_counts.slice().sort((a, b) => Number(a.key) - Number(b.key));
    let x = 25;
    const stepRects = stepRows.map((row, index) => {
      const width = 500 * row.count / total;
      const rect = `<rect x="${x}" y="54" width="${width}" height="48" fill="${stepColors[index]}" rx="${index === 0 ? 8 : 0}"><title>${row.key}단계 · ${row.count}개</title></rect>`;
      x += width;
      return rect;
    }).join("");
    const entryRows = corpus.entry_modes;
    let entryX = 25;
    const entryRects = entryRows.map((row, index) => {
      const width = 500 * row.count / total;
      const rect = `<rect x="${entryX}" y="174" width="${width}" height="48" fill="${modeColors[index]}" rx="${index === 0 ? 8 : 0}"><title>${row.key} · ${row.count}개</title></rect>`;
      entryX += width;
      return rect;
    }).join("");
    $("#shapeChart").innerHTML = `<svg viewBox="0 0 550 270" role="img" aria-label="단계 수와 진입 방식 누적 막대 그래프"><text class="chart-label" x="25" y="29">순차 조건 단계 수</text>${stepRects}<text class="chart-label" x="25" y="149">진입 주문 방식</text>${entryRects}<text class="chart-axis" x="25" y="248">0</text><text class="chart-axis" x="525" y="248" text-anchor="end">${total} structured proposals</text></svg>`;
    const legends = [
      ...stepRows.map((row, index) => ({ label: `${row.key}단계 · ${row.count}`, color: stepColors[index] })),
      ...entryRows.map((row, index) => ({ label: `${row.key} 진입 · ${row.count}`, color: modeColors[index] })),
    ];
    $("#shapeLegend").innerHTML = legends.map((row) => `<div><i style="background:${row.color}"></i>${esc(row.label)}</div>`).join("");
  }

  const statusLabel = {
    reference_ready: "REFERENCE READY",
    draft_only: "DRAFT ONLY",
    data_required: "DATA REQUIRED",
  };

  function renderOperators(data) {
    const cards = $("#operatorCards");
    cards.innerHTML = data.operator_contracts.map((row) => `<button type="button" class="operator-card ${row.id === state.operator ? "active" : ""}" data-operator="${esc(row.id)}"><span>${esc(statusLabel[row.status])}<i class="operator-status ${esc(row.status)}"></i></span><b>${esc(row.name)}</b><code>${esc(row.notation)}</code></button>`).join("");
    cards.querySelectorAll("button").forEach((button) => button.addEventListener("click", () => {
      state.operator = button.dataset.operator;
      renderOperators(data);
    }));
    const selected = data.operator_contracts.find((row) => row.id === state.operator) || data.operator_contracts[0];
    $("#operatorDetail").innerHTML = `<div><h3>${esc(selected.name)} <code>${esc(selected.notation)}</code></h3><p>${esc(selected.definition)}</p><div class="decision-list">${selected.decisions.map((item) => `<span>${esc(item)}</span>`).join("")}</div></div><div class="operator-visual">${esc(selected.visual)}</div>`;
  }

  function thresholdText(condition) {
    const threshold = defaultValue(condition.threshold);
    return `${condition.feature} ${condition.op} ${threshold}`;
  }

  function renderPilotOptions(data) {
    const select = $("#pilotSelect");
    select.innerHTML = data.pilot_cases.map((row, index) => `<option value="${index}">${esc(row.proposal_id)}</option>`).join("");
    select.value = String(state.pilot);
    select.addEventListener("change", () => {
      state.pilot = Number(select.value);
      renderPilot(data.pilot_cases[state.pilot], data);
    });
    renderPilot(data.pilot_cases[state.pilot], data);
  }

  function renderPilot(pilot, data) {
    $("#pilotFamily").textContent = pilot.display_family;
    $("#pilotId").textContent = pilot.proposal_id;
    $("#pilotHypothesis").textContent = pilot.hypothesis;
    $("#pilotLobHypothesis").textContent = pilot.lob_hypothesis;
    $("#pilotBadges").innerHTML = [
      `<span class="mode">${esc(pilot.execution.entry_mode)} → ${esc(pilot.execution.exit_mode)}</span>`,
      `<span>${pilot.steps.length} steps</span>`,
      `<span>${pilot.regime.length} regime guards</span>`,
      `<span>${esc(pilot.side)}</span>`,
    ].join("");

    const sequence = [];
    pilot.steps.forEach((step, index) => {
      sequence.push(`<article class="step-box"><span>STEP ${index + 1}</span><ul>${step.map((condition) => `<li>${esc(thresholdText(condition))}</li>`).join("")}</ul></article>`);
      if (index < pilot.steps.length - 1) {
        const lag = defaultValue(pilot.step_lags[index]) ?? "?";
        sequence.push(`<div class="step-arrow">→<small>≤ ${esc(lag)}<br>unit 미명시</small></div>`);
      }
    });
    $("#pilotSequence").innerHTML = sequence.join("");

    const audit = pilot.code_audit;
    const auditFacts = [
      ["Sequence clock", audit.sequence_clock, audit.sequence_clock !== "ticks"],
      ["Entry timeout", audit.entry_timeout_clock, audit.entry_timeout_clock !== "seconds"],
      ["max_gap boundary", audit.sequence_boundary, audit.sequence_boundary !== "inclusive"],
      ["완료 상태 소비", yesNo(audit.consume_on_match), !audit.consume_on_match],
      ["Regime 검사", audit.regime_evaluated_at_signal ? "signal tick" : "unresolved", false],
      ["기존 validator", audit.static_runtime_valid ? "valid" : "unknown", false],
    ];
    $("#codeAudit").innerHTML = auditFacts.map(([label, value, diff]) => `<article><span>${esc(label)}</span><b class="${diff ? "diff" : ""}">${esc(value)}</b></article>`).join("");
    $("#codeEvidence").innerHTML = audit.evidence.map((row) => `<code><i>L${row.line}</i><span>${esc(row.text)}</span></code>`).join("");
    $("#ambiguityGrid").innerHTML = data.ambiguity_axes.map((axis) => `<article class="ambiguity-item"><b>${esc(axis.label)}</b><div>${axis.choices.map((choice) => `<span>${esc(choice)}</span>`).join("")}</div></article>`).join("");
  }

  function simulatorValues() {
    return {
      maxGap: Number($("#maxGap").value),
      eventGap: Number($("#eventGap").value),
      boundary: $("#boundaryMode").value,
      consume: $("#consumeMode").value,
      reset: $("#resetMode").value,
    };
  }

  function renderSimulator(data) {
    const values = simulatorValues();
    $("#maxGapOutput").textContent = `${values.maxGap} ticks`;
    $("#eventGapOutput").textContent = `${values.eventGap} ticks`;
    const aTick = 1;
    const bTick = Math.min(9, aTick + values.eventGap);
    const dayBoundary = 5;
    const sameDay = bTick < dayBoundary;
    const strictlyAfter = values.eventGap > 0;
    const within = values.boundary === "inclusive" ? values.eventGap <= values.maxGap : values.eventGap < values.maxGap;
    const survivesDay = values.reset === "carry" || sameDay;
    const signal = strictlyAfter && within && survivesDay;
    const repeated = signal && values.consume === "retain" && bTick + 1 <= 9;
    const verdict = $("#simVerdict");
    verdict.textContent = signal ? (repeated ? "SIGNAL × 2" : "SIGNAL") : "NO SIGNAL";
    verdict.classList.toggle("no-signal", !signal);
    $("#simRuleText").textContent = `A보다 뒤에서 B가 ${values.maxGap} ticks ${values.boundary === "inclusive" ? "이내" : "미만"} 발생`;

    const rows = [
      { label: "SESSION", values: Array.from({ length: 10 }, (_, i) => i < dayBoundary ? "D1" : "D2") },
      { label: "STEP A", values: Array.from({ length: 10 }, (_, i) => i === aTick ? "●" : "") },
      { label: "STEP B", values: Array.from({ length: 10 }, (_, i) => i === bTick || (repeated && i === bTick + 1) ? "●" : "") },
      { label: "RESULT", values: Array.from({ length: 10 }, (_, i) => signal && (i === bTick || (repeated && i === bTick + 1)) ? "◆" : (!signal && i === bTick ? "×" : "")) },
    ];
    let cells = `<div class="time-cell label tick">tick</div>${Array.from({ length: 10 }, (_, i) => `<div class="time-cell tick">${i}</div>`).join("")}`;
    rows.forEach((row) => {
      cells += `<div class="time-cell label">${row.label}</div>`;
      row.values.forEach((value, index) => {
        let klass = "";
        if (row.label === "STEP A" && value) klass = "event-a";
        if (row.label === "STEP B" && value) klass = "event-b";
        if (row.label === "RESULT" && value === "◆") klass = "signal";
        if (row.label === "RESULT" && value === "×") klass = "expired";
        if (row.label === "SESSION" && index === dayBoundary) klass = "event-a";
        cells += `<div class="time-cell ${klass}">${esc(value)}</div>`;
      });
    });
    $("#interactiveTimeline").innerHTML = `<div class="time-grid">${cells}</div>`;

    let explanation;
    if (!strictlyAfter) explanation = "B가 A와 같은 tick에 발생했습니다. strict_after=true이므로 완료되지 않습니다.";
    else if (!survivesDay) explanation = "A의 미완료 상태가 거래일 경계에서 초기화됐습니다. B만으로는 새 sequence가 시작되지 않습니다.";
    else if (!within) explanation = `A→B 간격 ${values.eventGap}이 허용 ${values.maxGap}을 벗어났습니다. 경계 정책은 ${values.boundary}입니다.`;
    else if (repeated) explanation = "첫 B에서 신호가 났지만 완료 상태를 보존했기 때문에 다음 B에서도 중복 신호가 발생합니다.";
    else explanation = `A 이후 ${values.eventGap} ticks에 B가 발생했고 완료 상태를 소비했습니다.`;
    $("#simExplanation").textContent = explanation;

    const contract = JSON.parse(JSON.stringify(data.contract_example));
    contract.entry.max_gap.value = values.maxGap;
    contract.entry.max_gap.boundary = values.boundary;
    contract.entry.consume_on_match = values.consume === "consume";
    contract.reset_on = values.reset === "reset" ? ["trading_day_change", "invalid_observation", "clock_reversal"] : ["invalid_observation", "clock_reversal"];
    $("#contractJson").textContent = JSON.stringify(contract, null, 2);
    $("#referenceCode").textContent = data.experiment.reference_code;
  }

  function bindSimulator(data) {
    $("#contractControls").querySelectorAll("input, select").forEach((control) => control.addEventListener("input", () => renderSimulator(data)));
    renderSimulator(data);
  }

  function renderFixtures(data) {
    $("#fixtureSummary").textContent = `${data.experiment.fixture_count}개 경계 사례 중 ${data.experiment.passed}개가 Python reference trace와 일치합니다.`;
    $("#fixtureGrid").innerHTML = data.experiment.fixtures.map((fixture) => {
      const signalSet = new Set(fixture.actual);
      const a = fixture.steps[0];
      const b = fixture.steps[1];
      const trace = fixture.clocks.map((clock, index) => {
        const classes = ["mini-tick"];
        if (a[index]) classes.push("a");
        if (b[index]) classes.push("b");
        if (signalSet.has(index)) classes.push("signal");
        return `<div class="${classes.join(" ")}" title="index ${index} · clock ${clock}">${clock}</div>`;
      }).join("");
      return `<article class="fixture-card ${fixture.passed ? "pass" : "fail"}"><header><b>${esc(fixture.label)}</b><span>${fixture.passed ? "PASS" : "FAIL"}</span></header><div class="mini-trace" style="--ticks:${fixture.clocks.length}">${trace}</div><p>expected [${fixture.expected.join(", ") || "none"}] · actual [${fixture.actual.join(", ") || "none"}]</p></article>`;
    }).join("");
  }

  function renderAgentComparison(data) {
    $("#agentComparisonRows").innerHTML = data.pilot_cases.map((pilot) => {
      const audit = pilot.code_audit;
      return `<tr><td><code>${esc(pilot.proposal_id)}</code></td><td class="${audit.sequence_clock === "ticks" ? "aligned" : "different"}">${esc(audit.sequence_clock)}</td><td class="${audit.entry_timeout_clock === "seconds" ? "aligned" : "different"}">${esc(audit.entry_timeout_clock)}</td><td class="${audit.sequence_boundary === "inclusive" ? "aligned" : "different"}">${esc(audit.sequence_boundary)}</td><td class="${audit.consume_on_match ? "aligned" : "different"}">${audit.consume_on_match ? "consume" : "retain"}</td><td>${audit.regime_evaluated_at_signal ? "signal tick" : "unresolved"}</td></tr>`;
    }).join("");
  }

  function renderRepresentativeRows(data) {
    const mode = $("#caseModeFilter").value;
    const query = $("#caseSearch").value.trim().toLowerCase();
    const rows = data.corpus.representative_cases.filter((row) => {
      if (mode !== "all" && row.entry_mode !== mode) return false;
      const haystack = `${row.display_family} ${row.cluster_id} ${row.cluster_label} ${row.proposal_id}`.toLowerCase();
      return !query || haystack.includes(query);
    });
    $("#representativeRows").innerHTML = rows.map((row) => {
      const url = `feature-profile-generation-runs.html?run=${encodeURIComponent(row.run_id)}`;
      return `<tr><td>${esc(row.display_family)}<br><code>${esc(row.proposal_id)}</code></td><td>${esc(row.cluster_id)} · ${esc(row.horizon_key)}<br><small>${esc(row.cluster_label)}</small></td><td>${row.step_count} steps<br><small>${row.regime_count} regime</small></td><td>${esc(row.entry_mode)} → ${esc(row.exit_mode)}</td><td class="${row.has_code ? "yes" : "no"}">${row.has_code ? "있음" : "없음"}</td><td><a href="${url}">run 열기 →</a></td></tr>`;
    }).join("") || `<tr><td colspan="6">조건에 맞는 대표 가설이 없습니다.</td></tr>`;
  }

  function bindCatalog(data) {
    $("#caseModeFilter").addEventListener("change", () => renderRepresentativeRows(data));
    $("#caseSearch").addEventListener("input", () => renderRepresentativeRows(data));
    renderRepresentativeRows(data);
  }

  function render(data) {
    state.data = data;
    renderMetrics(data);
    renderFamilyChart(data.corpus.families);
    renderShapeChart(data.corpus);
    renderOperators(data);
    renderPilotOptions(data);
    bindSimulator(data);
    renderFixtures(data);
    renderAgentComparison(data);
    bindCatalog(data);
  }

  async function init() {
    setupNavigation();
    try {
      const response = await fetch(DATA_URL, { cache: "no-store" });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      render(await response.json());
    } catch (error) {
      const main = $(".contract-lab-page");
      main.insertAdjacentHTML("afterbegin", `<div class="repo-error"><b>규약 연구실 데이터를 불러오지 못했습니다.</b><br>${esc(error.message)}</div>`);
    }
  }

  init();
})();
