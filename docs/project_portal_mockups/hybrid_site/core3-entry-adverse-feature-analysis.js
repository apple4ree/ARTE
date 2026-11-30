"use strict";

(() => {
  const root = document.querySelector("#adverseFeatureAnalysis");
  if (!root) return;

  const DATA_URL = document.body.dataset.adverseCatalog || "core3-entry-adverse-feature-analysis.json";
  const integer = new Intl.NumberFormat("ko-KR");
  const oneDecimal = new Intl.NumberFormat("ko-KR", {
    maximumFractionDigits: 1,
    minimumFractionDigits: 1,
  });
  const groupOrder = ["negative_peak_loss", "other_loss", "profit"];
  const groupLabels = {
    negative_peak_loss: "최고 BID 음수 손실",
    other_loss: "나머지 손실",
    profit: "수익 거래",
  };

  function esc(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  function clamp(value) {
    return Math.max(0, Math.min(100, Number(value) || 0));
  }

  function signed(value) {
    const number = Number(value);
    if (!Number.isFinite(number)) return "—";
    return `${number > 0 ? "+" : number < 0 ? "−" : ""}${oneDecimal.format(Math.abs(number))}pp`;
  }

  function phase(group, phaseId) {
    return group.phases.find((row) => row.phase === phaseId) || {};
  }

  function track(group, groupId, featureName) {
    const pre20 = phase(group, "pre20");
    const signal = phase(group, "signal");
    const fill = phase(group, "fill");
    const left = clamp(signal.p25);
    const width = Math.max(1, clamp(signal.p75) - left);
    const description = [
      `${groupLabels[groupId]} ${featureName}`,
      `신호 20틱 전 ${oneDecimal.format(clamp(pre20.median))} percentile`,
      `신호 ${oneDecimal.format(clamp(signal.median))} percentile`,
      `체결 ${oneDecimal.format(clamp(fill.median))} percentile`,
    ].join(", ");
    return `
      <div class="feature-group-row ${esc(groupId)}">
        <span>${esc(groupLabels[groupId])}</span>
        <div class="feature-track" role="img" aria-label="${esc(description)}">
          <i class="signal-iqr" style="left:${left}%;width:${width}%"></i>
          <i class="phase-dot pre20" style="left:${clamp(pre20.median)}%"></i>
          <i class="phase-dot signal" style="left:${clamp(signal.median)}%"></i>
          <i class="phase-dot fill" style="left:${clamp(fill.median)}%"></i>
        </div>
      </div>`;
  }

  function featureCard(feature) {
    const groups = Object.fromEntries(feature.groups.map((row) => [row.group, row]));
    const entryRule = Number(feature.entry_rule_algorithm_count) > 0
      ? `<b class="entry-rule-badge">ENTRY · ${integer.format(feature.entry_rule_algorithm_count)} ALG</b>`
      : "";
    return `
      <article class="feature-contrast-card">
        <header>
          <div><span>#${integer.format(feature.contrast_rank)} contrast</span><strong>${esc(feature.feature)}</strong></div>
          ${entryRule}
        </header>
        <div class="feature-deltas">
          <span>대 나머지 손실 <b>${signed(feature.signal_delta_vs_other_loss_pp)}</b></span>
          <span>대 수익 <b>${signed(feature.signal_delta_vs_profit_pp)}</b></span>
          <span>신호→체결 격차 <b>${signed(feature.signal_to_fill_shift_gap_vs_other_loss_pp)}</b></span>
        </div>
        <div class="feature-group-tracks">
          ${groupOrder.map((groupId) => track(groups[groupId], groupId, feature.feature)).join("")}
        </div>
      </article>`;
  }

  function render(analysis) {
    const groups = Object.fromEntries(analysis.groups.map((row) => [row.group, row]));
    const other = groups.other_loss;
    root.innerHTML = `
      <div class="adverse-group-summary">
        <article class="negative_peak_loss"><span>집중 분석</span><strong>${integer.format(groups.negative_peak_loss.trades)}건</strong><small>표시 구간 최고 BID &lt; 0</small></article>
        <article class="other_loss"><span>나머지 손실</span><strong>${integer.format(other.trades)}건</strong><small>0인 ${integer.format(other.zero_peak_trades)}건 + 양수 ${integer.format(other.positive_peak_trades)}건</small></article>
        <article class="profit"><span>수익 대조군</span><strong>${integer.format(groups.profit.trades)}건</strong><small>저장 queue net &gt; 0</small></article>
        <article class="feature-count"><span>대조 feature</span><strong>${integer.format(analysis.features.length)}개</strong><small>${integer.format(analysis.scope.algorithm_observations)}개 동결 알고리즘 관측</small></article>
      </div>
      <div class="adverse-observations">
        ${analysis.observations.map((row) => `<article><strong>${esc(row.title)}</strong><p>${esc(row.body)}</p></article>`).join("")}
      </div>
      <div class="feature-reading-key">
        <p>각 동결 알고리즘·종목 안의 전체 OOS 진입 시도에서 낮음 0 → 높음 100으로 맞춘 위치입니다. 같은 원시 신호의 알고리즘별 반복을 보존한 기술적 대조이며, 인과 추정이 아닙니다.</p>
        <div><span><i class="phase-dot pre20"></i>신호−20틱</span><span><i class="phase-dot signal"></i>신호</span><span><i class="phase-dot fill"></i>queue 체결</span><span><i class="signal-iqr"></i>신호 IQR</span></div>
      </div>
      <div class="feature-contrast-grid">${analysis.features.map(featureCard).join("")}</div>`;
  }

  fetch(DATA_URL, { cache: "no-store" })
    .then((response) => {
      if (!response.ok) throw new Error(`analysis HTTP ${response.status}`);
      return response.json();
    })
    .then((analysis) => {
      if (analysis.schema !== "core3_entry_adverse_feature_analysis.v1") {
        throw new Error("unexpected Core3 adverse-analysis schema");
      }
      render(analysis);
    })
    .catch(() => {
      root.innerHTML = '<div class="feature-analysis-loader">Core3 진입 feature 분석을 불러오지 못했습니다.</div>';
    });
})();
