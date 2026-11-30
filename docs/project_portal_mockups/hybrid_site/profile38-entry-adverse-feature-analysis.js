"use strict";

(() => {
  const root = document.querySelector("#adverseFeatureAnalysis");
  if (!root) return;

  const DATA_URL = document.body.dataset.catalog || "profile38-entry-loss-trades.json";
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
    const groups = Object.fromEntries(
      feature.groups.map((row) => [row.group, row])
    );
    return `
      <article class="feature-contrast-card">
        <header>
          <div>
            <span>#${integer.format(feature.contrast_rank)} contrast</span>
            <strong>${esc(feature.feature)}</strong>
          </div>
          ${feature.is_entry_rule ? '<b class="entry-rule-badge">ENTRY RULE</b>' : ""}
        </header>
        <div class="feature-deltas">
          <span>대 나머지 손실 <b>${signed(feature.signal_delta_vs_other_loss_pp)}</b></span>
          <span>대 수익 <b>${signed(feature.signal_delta_vs_profit_pp)}</b></span>
        </div>
        <div class="feature-group-tracks">
          ${groupOrder.map((groupId) =>
            track(groups[groupId], groupId, feature.feature)
          ).join("")}
        </div>
      </article>`;
  }

  function render(analysis) {
    const groups = Object.fromEntries(
      analysis.groups.map((row) => [row.group, row])
    );
    const other = groups.other_loss;
    root.innerHTML = `
      <div class="adverse-group-summary">
        <article class="negative_peak_loss">
          <span>집중 분석</span>
          <strong>${integer.format(groups.negative_peak_loss.trades)}건</strong>
          <small>최고 BID &lt; 0</small>
        </article>
        <article class="other_loss">
          <span>나머지 손실</span>
          <strong>${integer.format(other.trades)}건</strong>
          <small>0인 ${integer.format(other.zero_peak_trades)}건 + 양수 ${integer.format(other.positive_peak_trades)}건</small>
        </article>
        <article class="profit">
          <span>수익 대조군</span>
          <strong>${integer.format(groups.profit.trades)}건</strong>
          <small>저장 queue net &gt; 0</small>
        </article>
        <article class="feature-count">
          <span>대조 feature</span>
          <strong>${integer.format(analysis.features.length)}개</strong>
          <small>진입 신호 주변 3개 시점</small>
        </article>
      </div>
      <div class="adverse-observations">
        ${analysis.observations.map((row) => `
          <article>
            <strong>${esc(row.title)}</strong>
            <p>${esc(row.body)}</p>
          </article>`).join("")}
      </div>
      <div class="feature-reading-key">
        <p>각 종목의 전체 OOS 진입 시도 안에서 낮음 0 → 높음 100으로 맞춘 위치입니다. raw값은 표시하지 않습니다.</p>
        <div>
          <span><i class="phase-dot pre20"></i>신호−20틱</span>
          <span><i class="phase-dot signal"></i>신호</span>
          <span><i class="phase-dot fill"></i>체결</span>
          <span><i class="signal-iqr"></i>신호 IQR</span>
        </div>
      </div>
      <div class="feature-contrast-grid">
        ${analysis.features.map(featureCard).join("")}
      </div>`;
  }

  fetch(DATA_URL, { cache: "no-store" })
    .then((response) => {
      if (!response.ok) throw new Error(`catalog HTTP ${response.status}`);
      return response.json();
    })
    .then((catalog) => {
      if (!catalog.entry_adverse_feature_analysis) {
        throw new Error("entry adverse feature analysis is missing");
      }
      render(catalog.entry_adverse_feature_analysis);
    })
    .catch(() => {
      root.innerHTML = '<div class="feature-analysis-loader">feature 분석을 불러오지 못했습니다.</div>';
    });
})();
