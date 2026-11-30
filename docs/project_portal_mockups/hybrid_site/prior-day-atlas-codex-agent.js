(() => {
  'use strict';
  const DATA_URL = document.body.dataset.agentCatalog || 'prior-day-atlas-codex-agent.json?v=20260803-01';
  const $ = (id) => document.getElementById(id);
  const fmt = (value, digits = 0) => Number(value ?? 0).toLocaleString('ko-KR', {maximumFractionDigits: digits});
  const esc = (value) => String(value ?? '').replace(/[&<>"]/g, (char) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[char]));
  const pct = (value) => `${(Number(value || 0) * 100).toFixed(1)}%`;
  const cohortLabel = {adverse_b_loss:'B 음수 고점 손실',other_loss:'나머지 손실',profit:'수익'};

  function setText(id, value) { const node = $(id); if (node) node.textContent = value; }

  function markerPoint(marker, x, y) {
    if (!marker || !Number.isFinite(Number(marker.event_from_fill)) || !Number.isFinite(Number(marker.bid_bps))) return '';
    return `<circle class="marker" cx="${x(Number(marker.event_from_fill)).toFixed(1)}" cy="${y(Number(marker.bid_bps)).toFixed(1)}" r="3.4"></circle>`;
  }

  function sparkline(row) {
    const checkpoints = row.checkpoints || [];
    const markers = row.markers || {};
    const all = checkpoints.concat(Object.values(markers));
    const xs = all.map((point) => Number(point.event_from_fill)).filter(Number.isFinite);
    const ys = all.map((point) => Number(point.bid_bps)).filter(Number.isFinite).concat([0]);
    if (!xs.length || !ys.length) return '';
    const width = 360, height = 150, padX = 18, padY = 16;
    const minX = Math.min(...xs), maxX = Math.max(...xs);
    const minY = Math.min(...ys), maxY = Math.max(...ys);
    const x = (value) => padX + (Number(value) - minX) / Math.max(1, maxX - minX) * (width - padX * 2);
    const y = (value) => height - padY - (Number(value) - minY) / Math.max(1, maxY - minY) * (height - padY * 2);
    const points = checkpoints.map((point) => `${x(point.event_from_fill).toFixed(1)},${y(point.bid_bps).toFixed(1)}`).join(' ');
    const labels = [['signal','S'],['fill','F'],['exit_execution','X']].map(([key,label]) => {
      const point = markers[key];
      if (!point) return '';
      return `${markerPoint(point,x,y)}<text x="${x(point.event_from_fill).toFixed(1)}" y="${Math.max(10,y(point.bid_bps)-7).toFixed(1)}" text-anchor="middle">${label}</text>`;
    }).join('');
    return `<svg class="path-chart" viewBox="0 0 ${width} ${height}" role="img" aria-label="${esc(cohortLabel[row.cohort])} BID 경로"><line class="zero" x1="${padX}" x2="${width-padX}" y1="${y(0).toFixed(1)}" y2="${y(0).toFixed(1)}"></line><text x="${padX}" y="${Math.max(9,y(0)-4).toFixed(1)}">0 bps</text><polyline class="path" points="${points}"></polyline>${labels}</svg>`;
  }

  function renderPaths(rows) {
    $('pathGrid').innerHTML = rows.map((row) => {
      const net = Number(row.execution?.stored_net_bps || 0);
      const maxBid = Number(row.diagnostic_b?.recomputed_max_bid_bps_fill_through_diagnostic_end || 0);
      return `<article class="path-card ${esc(row.cohort)}"><div class="path-head"><b>${esc(cohortLabel[row.cohort])}</b><span>${esc(row.symbol)} · ${esc(row.date)}</span></div>${sparkline(row)}<div class="path-metrics"><div><small>stored net</small><b>${net>0?'+':''}${fmt(net,1)} bps</b></div><div><small>max BID</small><b>${maxBid>0?'+':''}${fmt(maxBid,1)} bps</b></div><div><small>queue wait</small><b>${fmt(row.execution?.queue_wait_seconds,1)}s</b></div></div></article>`;
    }).join('');
  }

  function renderFeatureBars(rows) {
    const top = rows.slice(0, 8);
    const max = Math.max(1, ...top.flatMap((row) => [Math.abs(Number(row.signal_delta_vs_other_loss_pp || 0)), Math.abs(Number(row.signal_delta_vs_profit_pp || 0))]));
    $('featureBars').innerHTML = top.map((row) => {
      const value = Number(row.signal_delta_vs_profit_pp || 0);
      const width = Math.min(50, Math.abs(value) / max * 50);
      const cls = value < 0 ? 'negative' : 'positive';
      const style = value < 0 ? `width:${width}%` : `width:${width}%`;
      return `<div class="feature-row"><div class="feature-name" title="${esc(row.feature)}">${esc(row.feature)}</div><div class="diverge"><i class="${cls}" style="${style}"></i></div><div class="feature-value">${value>0?'+':''}${fmt(value,1)}pp</div><div class="feature-sub">vs 나머지 손실 ${Number(row.signal_delta_vs_other_loss_pp)>0?'+':''}${fmt(row.signal_delta_vs_other_loss_pp,1)}pp · vs 수익 ${value>0?'+':''}${fmt(value,1)}pp</div></div>`;
    }).join('');
  }

  function renderAssessments(rows) {
    const label = {candidate_entry_guard:'진입 후보',mechanism_diagnostic_only:'메커니즘만',avoid_uniform_guard:'일괄 가드 회피'};
    $('featureAssessments').innerHTML = rows.map((row) => `<article class="assessment"><header><strong>${esc(row.feature)}</strong><span class="use ${esc(row.research_use)}">${esc(label[row.research_use] || row.research_use)}</span></header><p>${esc(row.observed_direction_ko)}</p><p><b>충돌:</b> ${esc(row.existing_predicate_conflict_ko)}</p></article>`).join('');
  }

  function renderClusterAssessments(rows) {
    const node = $('clusterAssessments');
    if (!node) return;
    const labels = {USE_CONTROLLER_CANDIDATE:'조건 사용',ABSTAIN:'조건 없음'};
    node.innerHTML = rows.map((row) => {
      const decision = String(row.entry_guard_decision || 'UNKNOWN');
      return `<article class="cluster-card ${esc(decision.toLowerCase())}"><header><strong>${esc(row.cluster_key)}</strong><span class="cluster-decision ${esc(decision.toLowerCase())}">${esc(labels[decision] || decision)}</span></header><p>${esc(row.diagnosis_ko)}</p><div class="cluster-rule"><small>동결된 첫 비교</small><b>${esc(row.controller_candidate_ko)}</b></div><p class="cluster-question"><b>다음 질문:</b> ${esc(row.next_mechanism_question_ko)}</p></article>`;
    }).join('');
  }

  function renderReading(agent) {
    const path = agent.price_path_reading || {};
    const rows = [
      ['Entry selection','신호 시점',path.entry_selection_ko],
      ['Fill selection','queue 체결',path.fill_selection_ko],
      ['Exit lifecycle','청산·사후 꼬리',path.exit_lifecycle_ko],
    ];
    $('lifecycleReading').innerHTML = rows.map(([step,title,body]) => `<article><span>${esc(step)}</span><b>${esc(title)}</b><p>${esc(body)}</p></article>`).join('');
    $('observationGrid').innerHTML = (agent.observations || []).map((row) => `<article class="observation"><span class="strength">${esc(row.strength)}</span><b>${esc(row.claim_ko)}</b><p>${esc(row.caveat_ko)}</p></article>`).join('');
  }

  function renderAudit(audit) {
    const raw = audit.raw || {}, final = audit.normalized || {}, fixes = audit.corrections || [];
    const valid = Number(final.citation_count || 0) - Number(final.invalid_count || 0);
    setText('citationValid', `${valid}/${fmt(final.citation_count)}`);
    setText('rawCitationState', `${fmt(raw.invalid_count)} invalid`);
    setText('citationFixes', `${fmt(fixes.length)} prefix fixes`);
    setText('finalCitationState', `${fmt(final.invalid_count)} invalid`);
    setText('metricCitations', fmt(final.invalid_count));
    const angle = final.citation_count ? valid / final.citation_count * 100 : 0;
    $('citationDonut').style.background = `conic-gradient(var(--green) 0 ${angle}%, #fee2e2 ${angle}% 100%)`;
  }

  function renderPrompt(prompts) {
    $('promptChanges').innerHTML = (prompts.v2_changes || []).map((text,index) => `<article><span>0${index+1}</span><p>${esc(text)}</p></article>`).join('');
    setText('promptV1', prompts.executed_v1 || '');
    setText('promptV2', prompts.locked_v2 || '');
  }

  function renderExperiment(experiment) {
    if (!experiment) return;
    setText('experimentQuestion', experiment.question_ko || '');
    setText('experimentFrozen', experiment.frozen_change_ko || '');
    setText('experimentArms', experiment.comparison_arms_ko || '');
    setText('experimentThreshold', experiment.threshold_reference_ko || '');
    setText('experimentMetrics', experiment.primary_metrics_ko || '');
    setText('experimentStop', experiment.seal_and_stop_rule_ko || '');
  }

  function renderTokens(run) {
    const input = Number(run.input_tokens || 0), cached = Number(run.cached_input_tokens || 0), output = Number(run.output_tokens || 0), total = Number(run.total_tokens || 0);
    const fresh = Math.max(0, input - cached), denominator = Math.max(1, input + output);
    setText('tokenTotal', `${fmt(total)} tokens`);
    setText('tokenDetail', `${fmt(cached)} cached · ${fmt(fresh)} fresh · ${fmt(output)} output`);
    $('tokenCached').style.width = `${cached / denominator * 100}%`;
    $('tokenFresh').style.width = `${fresh / denominator * 100}%`;
    $('tokenOutput').style.width = `${output / denominator * 100}%`;
  }

  function render(data) {
    if (data.schema !== 'prior_day_atlas_codex_agent_page.v1') throw new Error(`unexpected schema: ${data.schema}`);
    setText('heroSummary', data.agent.overall_reading_ko);
    setText('metricPackages', fmt(data.scope.packages));
    setText('metricTrades', fmt(data.scope.algorithm_trade_rows));
    setText('metricAdverse', fmt(data.scope.adverse_b_rows));
    setText('metricPaths', fmt(data.scope.representative_paths));
    setText('metricRuntime', `${fmt(Number(data.run.elapsed_seconds)/60,1)}m`);
    renderTokens(data.run);
    renderPaths(data.price_paths || []);
    renderFeatureBars(data.feature_contrasts || []);
    renderAssessments(data.agent.feature_assessment || []);
    renderClusterAssessments(data.agent.cluster_assessments || []);
    renderReading(data.agent);
    renderAudit(data.citation_audit || {});
    renderPrompt(data.prompts || {});
    renderExperiment(data.agent.recommended_first_experiment || null);
    setText('driftWhy', data.agent.recommended_first_experiment?.why_first_ko || '');
    $('boundaryGrid').innerHTML = (data.boundaries || []).map((text) => `<article>${esc(text)}</article>`).join('');
  }

  fetch(DATA_URL, {cache:'no-store'})
    .then((response) => { if (!response.ok) throw new Error(`HTTP ${response.status}`); return response.json(); })
    .then(render)
    .catch((error) => {
      setText('heroSummary', `데이터를 불러오지 못했습니다: ${error.message}`);
      $('pathGrid').innerHTML = `<div class="loading">${esc(error.message)}</div>`;
    });
})();
