"use strict";

const DATA_URL = "profile38-entry-guard-research-journey.json?v=20260731-v17";
const intFmt = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 0 });

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function fmt(value, digits = 1) {
  const number = Number(value);
  if (!Number.isFinite(number)) return String(value ?? "—");
  return number.toLocaleString("ko-KR", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

function signed(value, digits = 1) {
  const number = Number(value);
  if (!Number.isFinite(number)) return "—";
  return `${number > 0 ? "+" : ""}${fmt(number, digits)}`;
}

function polarity(value) {
  return Number(value) >= 0 ? "positive" : "negative";
}

function statusClass(status) {
  return ["SUPPORTED", "PARTIAL", "FAILED", "REJECTED"].includes(status)
    ? status : "";
}

function exampleTone(tone) {
  return ["supported", "partial", "failed", "rejected"].includes(tone)
    ? tone : "";
}

function renderExample(example) {
  const stats = (example.stats || []).map((stat) => {
    const value = typeof stat.value === "number"
      ? fmt(stat.value, Number.isInteger(stat.value) ? 0 : 1)
      : esc(stat.value);
    return `<div>
      <span>${esc(stat.label)}</span>
      <strong>${value} <small>${esc(stat.unit)}</small></strong>
    </div>`;
  }).join("");
  return `<article class="evidence-example ${exampleTone(example.tone)}">
    <span class="example-tag">${esc(example.tag)}</span>
    <h4>${esc(example.title)}</h4>
    <p>${esc(example.body)}</p>
    <div class="example-stats">${stats}</div>
  </article>`;
}

function visualShell(visual, content, className = "") {
  return `<section class="data-visual ${esc(className)}">
    <header>
      <div><span>DATA VISUAL</span><h4>${esc(visual.title)}</h4></div>
      <p>${esc(visual.subtitle)}</p>
    </header>
    ${content}
  </section>`;
}

function bounds(values, includeZero = true) {
  const clean = values.map(Number).filter(Number.isFinite);
  if (includeZero) clean.push(0);
  let min = Math.min(...clean);
  let max = Math.max(...clean);
  if (min === max) {
    min -= 1;
    max += 1;
  }
  const pad = (max - min) * 0.08;
  return [min - pad, max + pad];
}

function renderPricePaths(visual) {
  const charts = visual.series.map((series) => {
    const width = 520;
    const height = 176;
    const left = 42;
    const right = 12;
    const top = 15;
    const bottom = 28;
    const xs = series.points.map((point) => Number(point.x));
    const ys = series.points.map((point) => Number(point.y));
    const minX = Math.min(...xs);
    const maxX = Math.max(...xs);
    const [minY, maxY] = bounds(ys);
    const x = (value) => left + (Number(value) - minX) /
      (maxX - minX || 1) * (width - left - right);
    const y = (value) => top + (maxY - Number(value)) /
      (maxY - minY || 1) * (height - top - bottom);
    const path = series.points.map((point, index) =>
      `${index === 0 ? "M" : "L"}${x(point.x).toFixed(2)},${y(point.y).toFixed(2)}`
    ).join(" ");
    const zeroY = y(0);
    const entryX = x(series.entry_x);
    const exitX = x(series.exit_x);
    const preWidth = Math.max(0, entryX - left);
    return `<article class="path-chart">
      <div><b>${esc(series.label)}</b><small>${esc(series.note)}</small></div>
      <svg viewBox="0 0 ${width} ${height}" role="img" aria-label="${esc(series.label)} BID path">
        <rect x="${left}" y="${top}" width="${preWidth}" height="${height - top - bottom}" class="pre-zone"/>
        <line x1="${left}" x2="${width - right}" y1="${zeroY}" y2="${zeroY}" class="zero-line"/>
        <line x1="${entryX}" x2="${entryX}" y1="${top}" y2="${height - bottom}" class="entry-line"/>
        <line x1="${exitX}" x2="${exitX}" y1="${top}" y2="${height - bottom}" class="exit-line"/>
        <path d="${path}" class="price-path"/>
        <circle cx="${entryX}" cy="${y(0)}" r="4" class="entry-dot"/>
        <text x="${left}" y="${top + 4}" class="axis-label">${signed(maxY, 0)}</text>
        <text x="${left}" y="${height - bottom}" class="axis-label">${signed(minY, 0)}</text>
        <text x="${entryX + 5}" y="${top + 11}" class="event-label">진입</text>
        <text x="${Math.min(exitX + 5, width - 38)}" y="${top + 25}" class="event-label exit">청산</text>
        <text x="${left}" y="${height - 8}" class="axis-label">${fmt(minX, 0)}s</text>
        <text x="${width - right - 25}" y="${height - 8}" class="axis-label">${fmt(maxX, 0)}s</text>
      </svg>
    </article>`;
  }).join("");
  return visualShell(visual, `<div class="path-grid">${charts}</div>`, "price-visual");
}

function renderStackedGroups(visual) {
  const colors = Object.fromEntries(
    visual.legend.map((item) => [item.key, item.color])
  );
  const legend = visual.legend.map((item) =>
    `<span><i style="background:${esc(item.color)}"></i>${esc(item.label)}</span>`
  ).join("");
  const rows = visual.rows.map((row) => {
    const segments = row.segments.map((segment) => {
      const width = Number(segment.value) / Number(row.total) * 100;
      return `<i style="width:${width}%;background:${esc(colors[segment.key])}" title="${esc(segment.key)} ${intFmt.format(segment.value)}"></i>`;
    }).join("");
    const counts = row.segments.map((segment) =>
      `<span>${intFmt.format(segment.value)}</span>`
    ).join("");
    return `<div class="stack-row">
      <div class="stack-label"><b>${esc(row.label)}</b><small>${intFmt.format(row.attempts)} 시도 · ${intFmt.format(row.total)} 체결</small></div>
      <div class="stack-body"><div class="stack-track">${segments}</div><div class="stack-counts">${counts}</div></div>
    </div>`;
  }).join("");
  return visualShell(
    visual,
    `<div class="visual-legend">${legend}</div><div class="stacked-chart">${rows}</div>`,
    "stacked-visual"
  );
}

function renderFeatureDumbbells(visual) {
  const maxDelta = Math.max(...visual.rows.flatMap((row) =>
    row.period_deltas.map((value) => Math.abs(Number(value)))
  ));
  const rows = visual.rows.map((row) => {
    const groups = [
      ["최고 BID 음수 손실", row.focus, "#f04438"],
      ["나머지 손실", row.other, "#fdb022"],
      ["수익 거래", row.profit, "#12b76a"],
    ].map(([label, value, color]) => `
      <div class="feature-group-bar">
        <span>${esc(label)}</span>
        <div><i style="width:${Number(value)}%;background:${color}"></i></div>
        <b>${fmt(value, 1)}</b>
      </div>
    `).join("");
    const periods = row.period_deltas.map((value, index) => {
      const geometry = barGeometry(value, maxDelta);
      return `<div class="feature-oos-row">
        <span>OOS-${index + 1}</span>
        <div>
          <i class="center-line"></i>
          <b class="${polarity(value)}" style="left:${geometry.left}%;width:${geometry.width}%"></b>
        </div>
        <strong class="${polarity(value)}">${signed(value, 1)}pp</strong>
      </div>`;
    }).join("");
    return `<article class="feature-compare-card ${row.consistent ? "consistent" : "reversed"}">
      <header>
        <div><code>${esc(row.label)}</code><h5>${esc(row.plain_label)}</h5></div>
        <span>${row.consistent ? "OOS 방향 유지" : "OOS-3 방향 반전"}</span>
      </header>
      <div class="feature-compare-body">
        <section>
          <b>세 거래군 중앙 백분위</b>
          <div class="feature-group-bars">${groups}</div>
          <small>0 낮음 · 100 높음</small>
        </section>
        <aside class="${polarity(row.pooled_delta)}">
          <span>핵심 차이</span>
          <strong>${signed(row.pooled_delta, 1)}pp</strong>
          <p>${esc(row.reading)}</p>
        </aside>
        <section>
          <b>기간별 차이 · 음수군 − 나머지 손실</b>
          <div class="feature-oos-bars">${periods}</div>
          <small>← 더 낮음 · 0 · 더 높음 →</small>
        </section>
      </div>
      <footer>${esc(row.decision)}</footer>
    </article>`;
  }).join("");
  return visualShell(
    visual,
    `<div class="feature-compare-list">${rows}</div>`,
    "feature-visual"
  );
}

function renderQuantileSweep(visual) {
  const width = 1000;
  const height = 310;
  const left = 65;
  const right = 35;
  const top = 30;
  const bottom = 48;
  const labels = visual.series[0].points.map((point) => point.x);
  const allY = visual.series.flatMap((series) =>
    series.points.map((point) => Number(point.y))
  );
  const [minY, maxY] = bounds(allY);
  const x = (index) => left + index / (labels.length - 1 || 1) *
    (width - left - right);
  const y = (value) => top + (maxY - Number(value)) /
    (maxY - minY || 1) * (height - top - bottom);
  const zeroY = y(0);
  const grid = [minY, 0, maxY].map((value) =>
    `<g><line x1="${left}" x2="${width - right}" y1="${y(value)}" y2="${y(value)}" class="${value === 0 ? "zero-line" : "grid-line"}"/><text x="4" y="${y(value) + 4}" class="axis-label">${signed(value, 0)}</text></g>`
  ).join("");
  const seriesSvg = visual.series.map((series) => {
    const polyline = series.points.map((point, index) =>
      `${x(index)},${y(point.y)}`
    ).join(" ");
    const points = series.points.map((point, index) => {
      const selected = point.x === series.selected_x;
      return `<g>
        <circle cx="${x(index)}" cy="${y(point.y)}" r="${selected ? 7 : 5}" fill="${esc(series.color)}" class="${selected ? "selected-point" : ""}"/>
        <text x="${x(index)}" y="${y(point.y) - 10}" text-anchor="middle" class="fill-label">${intFmt.format(point.fills)}</text>
      </g>`;
    }).join("");
    return `<polyline points="${polyline}" fill="none" stroke="${esc(series.color)}" stroke-width="4" stroke-linejoin="round"/>${points}`;
  }).join("");
  const xLabels = labels.map((label, index) =>
    `<text x="${x(index)}" y="${height - 14}" text-anchor="middle" class="x-label">${esc(label)}</text>`
  ).join("");
  const legend = visual.series.map((series) =>
    `<span><i style="background:${esc(series.color)}"></i>${esc(series.label)}</span>`
  ).join("");
  return visualShell(
    visual,
    `<div class="visual-legend">${legend}</div><svg class="sweep-svg" viewBox="0 0 ${width} ${height}" role="img" aria-label="${esc(visual.title)}">${grid}${seriesSvg}${xLabels}</svg>`,
    "sweep-visual"
  );
}

function barGeometry(value, maxAbs) {
  const width = Math.abs(Number(value)) / (maxAbs || 1) * 47;
  return {
    width,
    left: Number(value) >= 0 ? 50 : 50 - width,
  };
}

function renderPairedDiverging(visual) {
  const maxAbs = Math.max(
    ...visual.rows.flatMap((row) =>
      [Math.abs(Number(row.before)), Math.abs(Number(row.after))]
    )
  );
  const rows = visual.rows.map((row) => {
    const before = barGeometry(row.before, maxAbs);
    const after = barGeometry(row.after, maxAbs);
    const status = row.status
      ? `<span class="status ${statusClass(row.status)}">${esc(row.status)}</span>`
      : "";
    return `<div class="paired-row">
      <div class="paired-label"><b>${esc(row.label)}</b>${status}<small>${esc(row.note || "")}</small></div>
      <div class="diverging-track">
        <i class="center-line"></i>
        <b class="before-bar" style="left:${before.left}%;width:${before.width}%"></b>
        <b class="after-bar" style="left:${after.left}%;width:${after.width}%;background:${esc(visual.after_color)}"></b>
      </div>
      <div class="paired-values"><span>${signed(row.before, 1)}</span><strong>${signed(row.after, 1)}</strong><i class="${polarity(Number(row.after) - Number(row.before))}">${signed(Number(row.after) - Number(row.before), 1)}</i></div>
    </div>`;
  }).join("");
  const legend = `
    <span><i style="background:#98a2b3"></i>${esc(visual.before_label)}</span>
    <span><i style="background:${esc(visual.after_color)}"></i>${esc(visual.after_label)}</span>
    <span class="zero-legend">← 손실 · 0 · 수익 →</span>`;
  return visualShell(
    visual,
    `<div class="visual-legend">${legend}</div><div class="paired-chart">${rows}</div>`,
    "paired-visual"
  );
}

function renderLossDefinitionLedger(visual) {
  const rows = visual.rows.map((row) => {
    const total = Number(row.all_loss_count) || 1;
    const specialWidth = Number(row.special_count) / total * 100;
    const addedWidth = Number(row.added_count) / total * 100;
    const profitWidth = Number(row.profit_count) /
      Math.max(Number(row.all_loss_count), Number(row.profit_count), 1) * 100;
    const maxBand = Math.max(
      ...row.special_bands.map((band) => Number(band.count)),
      ...row.added_bands.map((band) => Number(band.count)),
      1
    );
    const lossBands = row.special_bands.map((band, index) => {
      const added = row.added_bands[index];
      return `<div class="ledger-band-row">
        <span>${esc(band.label)} bps</span>
        <div class="ledger-band-bars">
          <i class="special" style="width:${Number(band.count) / maxBand * 100}%"></i>
          <i class="added" style="width:${Number(added.count) / maxBand * 100}%"></i>
        </div>
      </div>`;
    }).join("");
    const tradeCard = (trade, tone, heading, note) => `
      <article class="ledger-trade ${tone}">
        <span>${esc(heading)}</span>
        <h5>${esc(trade.symbol)} <small>${esc(trade.date)}</small></h5>
        <p>${esc(note)}</p>
        <div><b>${signed(trade.net_bps, 1)} <small>실현 net bps</small></b><b>${signed(trade.peak_bid_bps, 1)} <small>진입 뒤 최고 BID</small></b></div>
      </article>`;
    return `<article class="loss-ledger-row">
      <header>
        <div><span>동결 알고리즘</span><h5>${esc(row.label)}</h5></div>
        <p>전체 손실 ${intFmt.format(row.all_loss_count)}건 중 특수 손실은 ${intFmt.format(row.special_count)}건입니다.</p>
      </header>
      <div class="definition-compare">
        <section class="definition-a">
          <span>A · 특수 손실 대조</span>
          <div class="definition-track"><i class="special" style="width:${specialWidth}%"></i><i class="added" style="width:${addedWidth}%"></i></div>
          <p><b>빨강 ${intFmt.format(row.special_count)}</b> 최고 BID 음수 손실 <em>vs</em> <b>주황 ${intFmt.format(row.added_count)}</b> 나머지 손실</p>
          <code>${esc(row.a_feature)} ${esc(row.a_rule)}</code>
        </section>
        <i class="definition-arrow">→</i>
        <section class="definition-b">
          <span>B · 전체 손실 대 수익</span>
          <div class="definition-track"><i class="special" style="width:${specialWidth}%"></i><i class="added" style="width:${addedWidth}%"></i></div>
          <div class="profit-reference"><i style="width:${profitWidth}%"></i><span>초록 ${intFmt.format(row.profit_count)} 수익 거래 · B의 대조군</span></div>
          <p><b>빨강 + 주황 ${intFmt.format(row.all_loss_count)}</b> 모든 실현 손실 <em>vs</em> <b class="profit-text">초록 수익</b></p>
          <code>${esc(row.b_feature)} ${esc(row.b_rule)}</code>
        </section>
      </div>
      <details class="loss-ledger-details">
        <summary><span>실제 장부와 손실 분포</span><b>펼쳐서 보기</b></summary>
        <div class="loss-ledger-detail-body">
          <section class="ledger-distribution">
            <header><span>LOSS SHAPE</span><p>각 막대의 길이는 해당 알고리즘 안에서 가장 많은 구간을 100%로 둔 체결 건수입니다.</p></header>
            <div class="ledger-band-legend"><span><i class="special"></i>A가 보던 특수 손실</span><span><i class="added"></i>B에서 더한 나머지 손실</span></div>
            <div>${lossBands}</div>
          </section>
          <section class="ledger-trades">
            ${tradeCard(row.special_example, "special", "A가 보던 실제 특수 손실", "진입 뒤 최고 BID가 0 아래에 머문 손실 체결")}
            ${tradeCard(row.added_example, "added", "B가 새로 포함한 실제 손실", "한 번은 진입가 위로 회복했지만 최종적으로 손실로 청산된 체결")}
          </section>
        </div>
      </details>
    </article>`;
  }).join("");
  return visualShell(
    visual,
    `<div class="loss-ledger-intro"><span><i class="special"></i>A가 본 특수 손실</span><span><i class="added"></i>B가 추가한 나머지 손실</span><span><i class="profit"></i>B의 대조군: 수익 거래</span></div><div class="loss-ledger-list">${rows}</div>`,
    "loss-ledger-visual"
  );
}

function forwardVerdict(pair) {
  const baseline = Number(pair.baseline_net_bps);
  const guard = Number(pair.guard_net_bps);
  if (guard > 0) return { label: "양수 net", tone: "positive" };
  if (guard > baseline) return { label: "손실 감소", tone: "partial" };
  return { label: "baseline보다 악화", tone: "negative" };
}

function renderForwardReplayLedger(visual) {
  const rows = visual.rows.map((row) => {
    const lanes = row.methods.map((method) => {
      const max = Math.max(
        Number(method.baseline_fills),
        Number(method.guard_fills),
        1
      );
      const sharedWidth = Number(method.shared_fills) / max * 100;
      const blockedWidth = Number(method.baseline_only_fills) / max * 100;
      const newWidth = Number(method.guard_only_fills) / max * 100;
      const verdict = forwardVerdict(method);
      const example = (trade, kind, title, body) => trade ? `
        <article class="forward-trade ${kind}">
          <span>${esc(title)}</span><h6>${esc(trade.symbol)} <small>${esc(trade.date)}</small></h6>
          <p>${esc(body)}</p>
          <b>${signed(trade.net_bps, 1)} <small>실현 net bps · queue 대기 ${fmt(trade.wait_seconds, 0)}초</small></b>
        </article>` : `
        <article class="forward-trade ${kind} empty"><span>${esc(title)}</span><p>해당 cohort의 체결이 없습니다.</p></article>`;
      return `<article class="forward-method ${esc(method.tone)}">
        <header><div><span>${esc(method.label)}</span><code>${esc(method.guard_feature)} ${esc(method.guard_rule)}</code></div><b class="${verdict.tone}">${esc(verdict.label)}</b></header>
        <div class="replay-flow">
          <section><span>baseline 체결 ${intFmt.format(method.baseline_fills)}</span><div class="replay-track"><i class="shared" style="width:${sharedWidth}%"></i><i class="blocked" style="width:${blockedWidth}%"></i></div></section>
          <i>↓</i>
          <section><span>추가 조건 적용 체결 ${intFmt.format(method.guard_fills)}</span><div class="replay-track"><i class="shared" style="width:${sharedWidth}%"></i><i class="new" style="width:${newWidth}%"></i></div></section>
        </div>
        <div class="replay-legend"><span><i class="shared"></i>공통 ${intFmt.format(method.shared_fills)}</span><span><i class="blocked"></i>baseline에만 ${intFmt.format(method.baseline_only_fills)}</span><span><i class="new"></i>재생 뒤 신규 ${intFmt.format(method.guard_only_fills)}</span></div>
        <details class="forward-trade-details"><summary>실제 달라진 체결 보기 <b>펼치기</b></summary><div>
          ${example(method.blocked_example, "blocked", "추가 조건으로 막힌 baseline 체결", "baseline에는 체결됐지만 추가 조건을 붙여 다시 실행한 결과에는 남지 않은 거래")}
          ${example(method.new_example, "new", "재생 뒤 새로 생긴 체결", "앞선 진입이 막힌 뒤 새 시도 스케줄에서 발생한 거래")}
        </div></details>
      </article>`;
    }).join("");
    return `<article class="forward-ledger-row">
      <header><div><span>동결 알고리즘</span><h5>${esc(row.label)}</h5></div><p>같은 baseline 거래 목록에서 A와 B를 각각 다시 실행한 결과입니다.</p></header>
      <div class="forward-method-grid">${lanes}</div>
    </article>`;
  }).join("");
  return visualShell(
    visual,
    `<div class="forward-ledger-list">${rows}</div>`,
    "forward-ledger-visual"
  );
}

function renderDiagnosticPanels(visual) {
  const panels = visual.panels.map((panel) => {
    const max = Math.max(...panel.bars.map((bar) => Math.abs(Number(bar.value))));
    const bars = panel.bars.map((bar) => `
      <div class="diagnostic-bar">
        <span>${esc(bar.label)}</span>
        <div><i style="width:${Math.abs(Number(bar.value)) / (max || 1) * 100}%;background:${esc(bar.color)}"></i></div>
        <b>${fmt(bar.value, panel.unit === "건" ? 0 : 1)} <small>${esc(panel.unit)}</small></b>
      </div>
    `).join("");
    return `<article><h5>${esc(panel.title)}</h5>${bars}</article>`;
  }).join("");
  return visualShell(
    visual,
    `<div class="diagnostic-grid">${panels}</div>`,
    "diagnostic-visual"
  );
}

function renderVisual(visual) {
  if (!visual) return "";
  if (visual.type === "price_paths") return renderPricePaths(visual);
  if (visual.type === "stacked_groups") return renderStackedGroups(visual);
  if (visual.type === "feature_dumbbells") return renderFeatureDumbbells(visual);
  if (visual.type === "quantile_sweep") return renderQuantileSweep(visual);
  if (visual.type === "paired_diverging") return renderPairedDiverging(visual);
  if (visual.type === "loss_definition_ledger") return renderLossDefinitionLedger(visual);
  if (visual.type === "forward_replay_ledger") return renderForwardReplayLedger(visual);
  if (visual.type === "diagnostic_panels") return renderDiagnosticPanels(visual);
  if (visual.type === "concentration_dashboard") return renderConcentrationDashboard(visual.audit);
  return "";
}

function qLabel(method) {
  return `${method.feature} ${method.operator} q${Math.round(method.quantile * 100)}`;
}

function renderAlgorithmContext(data) {
  const context = data.algorithm_context;
  const target = document.querySelector("#algorithmContext");
  if (!context || !target) return;

  const signals = context.entry_signals.map((signal) => `
    <li><code>${esc(signal.rule)}</code><span>${esc(signal.plain)}</span></li>
  `).join("");
  const flow = context.flow.map((item, index) => `
    <li><span>${String(index + 1).padStart(2, "0")}</span><p><b>${esc(item.label)}</b>${esc(item.text)}</p></li>
  `).join("");

  target.innerHTML = `
    <header class="algorithm-heading">
      <div>
        <span>ANALYSIS TARGET</span>
        <h3>${esc(context.name)} <small>${esc(context.scope)}</small></h3>
      </div>
      <p>${esc(context.positioning)}</p>
    </header>
    <div class="algorithm-grid">
      <article>
        <span>무엇을 보나</span>
        <h4>단기 호가·체결 상태</h4>
        <p>${esc(context.market_hypothesis)}</p>
      </article>
      <article class="entry-contract">
        <span>언제 들어가나</span>
        <h4>기존 진입 4조건 A</h4>
        <ul>${signals}</ul>
      </article>
      <article>
        <span>어떻게 끝내나</span>
        <h4>약화 신호 뒤 청산</h4>
        <p>${esc(context.exit_contract)}</p>
      </article>
      <article class="research-contract">
        <span>이번에 바꾸는 것</span>
        <h4>A는 고정, B 하나만 추가</h4>
        <p>${esc(context.research_contract)}</p>
      </article>
    </div>
    <ol class="algorithm-flow">${flow}</ol>
    <details class="algorithm-book">
      <summary>
        <span>VISUAL EXAMPLE</span>
        <b>호가창 그림으로 보는 445b의 진입과 청산</b>
        <small>클릭해서 펼치기</small>
      </summary>
      <div class="book-explainer">
        <figure class="book-figure">
          <svg viewBox="0 0 720 438" role="img" aria-label="위에 ASK 5부터 ASK 1까지, 아래에 BID 1부터 BID 5까지 쌓인 호가창과 445b BID maker 진입 위치를 보여주는 개념도">
            <defs>
              <marker id="book-arrow" markerWidth="8" markerHeight="8" refX="6" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8Z" fill="#475467"/></marker>
            </defs>
            <text x="44" y="30" class="book-svg-title ask-title">매도호가 · ASK</text>
            <text x="666" y="30" text-anchor="end" class="book-svg-caption">매도 잔량</text>
            <g class="bid-levels">
              <rect x="155" y="260" width="365" height="25" rx="5"/>
              <rect x="155" y="295" width="300" height="25" rx="5"/>
              <rect x="155" y="330" width="395" height="25" rx="5"/>
              <rect x="155" y="365" width="335" height="25" rx="5"/>
              <rect x="155" y="400" width="370" height="25" rx="5"/>
            </g>
            <g class="ask-levels">
              <rect x="155" y="52" width="324" height="25" rx="5"/>
              <rect x="155" y="87" width="390" height="25" rx="5"/>
              <rect x="155" y="122" width="295" height="25" rx="5"/>
              <rect x="155" y="157" width="350" height="25" rx="5"/>
              <rect x="155" y="192" width="332" height="25" rx="5"/>
            </g>
            <text x="144" y="70" text-anchor="end" class="book-price">ASK 5</text>
            <text x="144" y="105" text-anchor="end" class="book-price">ASK 4</text>
            <text x="144" y="140" text-anchor="end" class="book-price">ASK 3</text>
            <text x="144" y="175" text-anchor="end" class="book-price">ASK 2</text>
            <text x="144" y="210" text-anchor="end" class="book-price best">ASK 1</text>
            <path d="M590,52 L590,217" class="book-bracket guard-bracket"/>
            <path d="M590,52 L580,52 M590,217 L580,217" class="book-bracket guard-bracket"/>
            <text x="602" y="122" class="book-guard-annotation">후보 B</text>
            <text x="602" y="137" class="book-guard-annotation">ASK 1~5</text>
            <text x="602" y="152" class="book-guard-annotation">누적 잔량</text>
            <rect x="155" y="225" width="395" height="18" rx="6" class="spread-zone"/>
            <text x="352" y="238" text-anchor="middle" class="spread-label">spread · 상위 20%</text>
            <text x="144" y="280" text-anchor="end" class="book-price best">BID 1</text>
            <text x="144" y="315" text-anchor="end" class="book-price">BID 2</text>
            <text x="144" y="350" text-anchor="end" class="book-price">BID 3</text>
            <text x="144" y="385" text-anchor="end" class="book-price">BID 4</text>
            <text x="144" y="420" text-anchor="end" class="book-price">BID 5</text>
            <text x="44" y="436" class="book-svg-title bid-title">매수호가 · BID</text>
            <text x="666" y="436" text-anchor="end" class="book-svg-caption">매수 잔량</text>
            <path d="M578,295 L578,425" class="book-bracket"/>
            <path d="M578,295 L568,295 M578,425 L568,425" class="book-bracket"/>
            <text x="590" y="348" class="book-annotation">기존 A</text>
            <text x="590" y="363" class="book-annotation">BBO 밖</text>
            <text x="590" y="378" class="book-annotation">매수 잔량</text>
            <circle cx="520" cy="272" r="8" class="entry-marker"/>
            <path d="M520,280 L472,418" class="book-arrow" marker-end="url(#book-arrow)"/>
            <text x="238" y="425" class="book-entry">네 조건 충족 → BID 1 maker queue 대기</text>
            <circle cx="487" cy="204" r="7" class="exit-marker"/>
            <path d="M487,196 L557,56" class="book-arrow" marker-end="url(#book-arrow)"/>
            <text x="425" y="49" class="book-exit">약화 시 ASK maker 청산</text>
          </svg>
          <figcaption>개념도입니다. 막대 길이는 실제 특정 종목의 주문량이 아니라, 445b가 읽는 호가창 구조와 주문 위치를 나타냅니다.</figcaption>
        </figure>
        <div class="book-readings">
          <article class="book-entry-reading">
            <span>진입에서 보는 것</span>
            <p><b>매수 측 잔량 우위</b>와 <b>최근 순 공격적 매수</b>가 있고, spread와 활동성 조건까지 충족하면 BID 1에 maker 주문을 낸다.</p>
          </article>
          <article class="book-guard-reading">
            <span>이번 연구에서 더 보는 것</span>
            <p>기존 그림의 진입 판단 A는 그대로 둔다. <b>ask_depth_total_5</b> 같은 비-entry feature B가 낮은 손실 진입을 골라낼 수 있는지만 별도로 시험한다.</p>
          </article>
          <article class="book-exit-reading">
            <span>청산에서 보는 것</span>
            <p>진입 때와 같은 신호를 단순 반대로 쓰지 않는다. 짧은 불균형과 최우선 큐 불균형이 약해진 뒤의 별도 청산 계약을 사용한다.</p>
          </article>
        </div>
      </div>
    </details>
    <aside class="algorithm-example">
      <span>실제 거래로 보는 출발점</span>
      <p><b>${esc(context.example.title)}</b>${esc(context.example.body)}</p>
    </aside>
    <p class="algorithm-boundary">${esc(context.boundary)}</p>
  `;
}

function renderJourney(data) {
  document.querySelector("#journeyList").innerHTML = data.journey.map((row) => {
    const examples = row.examples || [];
    const concentrationDashboard = row.visual?.type === "concentration_dashboard";
    const links = row.links || [];
    return `
    <article class="journey-card" id="${esc(row.anchor)}">
      <div class="step-rail"><span>${esc(row.step)}</span><i></i></div>
      <div class="journey-body">
        <header><span>${esc(row.label)}</span><h3>${esc(row.title)}</h3></header>
        <div class="change-axis"><b>이번 단계의 고정·변경</b><p>${esc(row.changed)}</p></div>
        ${renderVisual(row.ledger_visual)}
        ${renderVisual(row.visual)}
        ${(row.detail || []).length ? `<div class="detail-copy">${row.detail.map((paragraph) =>
          `<p>${esc(paragraph)}</p>`
        ).join("")}</div>` : ""}
        ${examples.length ? `<div class="example-label"><span>실제 예시</span><i></i></div><div class="example-grid">${examples.map(renderExample).join("")}</div>` : ""}
        ${concentrationDashboard ? "" : `<div class="result-box">
          <b>관찰 · 해석</b>
          <p class="finding">${esc(row.finding)}</p>
          <div class="mini-metrics">${row.metrics.map((metric) => `
            <div><span>${esc(metric.label)}</span><strong>${typeof metric.value === "number" ? fmt(metric.value, Number.isInteger(metric.value) ? 0 : 1) : esc(metric.value)} <small>${esc(metric.unit)}</small></strong></div>
          `).join("")}</div>
        </div><aside class="decision-box"><b>결정</b><p>${esc(row.decision || "다음 단계의 질문만 남기고 규칙 변경은 보류한다.")}</p></aside><aside class="next-step"><b>다음</b><span>${esc(row.next_step || "")}</span></aside>`}
        ${links.length ? `<div class="card-links">${links.map((link) =>
          `<a href="${esc(link.href)}">${esc(link.label)} ↗</a>`
        ).join("")}</div>` : ""}
      </div>
    </article>
  `;
  }).join("");
}

function renderRepresentative(data) {
  const rows = data.representative_experiment.exploration_rows;
  const maxAbs = Math.max(...rows.map((row) =>
    Math.abs(Number(row.sum_queue_net_bps))
  ));
  document.querySelector("#representativeBars").innerHTML = rows.map((row) => {
    const width = Math.max(3, Math.abs(Number(row.sum_queue_net_bps)) / maxAbs * 100);
    return `<div class="bar-row">
      <div><b>${esc(row.label)}</b><small>${esc(row.feature)}</small></div>
      <div class="bar-track"><i class="${polarity(row.sum_queue_net_bps)}" style="width:${width}%"></i></div>
      <strong class="${polarity(row.sum_queue_net_bps)}">${signed(row.sum_queue_net_bps, 1)}</strong>
      <span>${intFmt.format(row.attempts)} 시도 · ${intFmt.format(row.fills)} 체결 · ${row.positive_dates}/${row.total_dates}일</span>
    </div>`;
  }).join("");

  const forward = data.representative_experiment.forward;
  const cards = [
    ["합산 net", forward.baseline.sum_queue_net_bps, forward.guard.sum_queue_net_bps, "bps"],
    ["시도당 평균", forward.baseline.mean_queue_net_bps_per_attempt, forward.guard.mean_queue_net_bps_per_attempt, "bps"],
    ["양수 날짜", forward.baseline.positive_dates, forward.guard.positive_dates, "/5"],
    ["Profit factor", forward.baseline_profit_factor, forward.guard_profit_factor, ""],
  ];
  document.querySelector("#representativeForward").innerHTML = cards.map(([label, before, after, unit]) => `
    <div>
      <span>${esc(label)}</span>
      <strong>${fmt(before, label === "양수 날짜" ? 0 : 3)} → ${fmt(after, label === "양수 날짜" ? 0 : 3)} <small>${esc(unit)}</small></strong>
      <i class="${polarity(Number(after) - Number(before))}">${signed(Number(after) - Number(before), label === "양수 날짜" ? 0 : 3)}</i>
    </div>
  `).join("");
}

function renderTransfer(data) {
  document.querySelector("#transferLedger").innerHTML = renderLossDefinitionLedger(
    data.transfer_ledger
  );
}

function methodCell(method) {
  return `<div class="method-cell">
    <span class="status ${statusClass(method.status)}">${esc(method.status_label)}</span>
    <code>${esc(qLabel(method))}</code>
    <b class="${polarity(method.forward_guard_net_bps)}">추가 조건 ${signed(method.forward_guard_net_bps, 1)}</b>
    <small class="${polarity(method.forward_delta_net_bps)}">baseline 대비 ${signed(method.forward_delta_net_bps, 1)} bps</small>
    <small>발굴 fill ${intFmt.format(method.exploration_baseline_fills)}→${intFmt.format(method.exploration_guard_fills)}</small>
  </div>`;
}

function renderPackages(data) {
  document.querySelector("#forwardLedger").innerHTML = renderForwardReplayLedger(
    data.forward_ledger
  );
}

function methodStatus(status) {
  return ["SUPPORTED", "PARTIAL", "EXPLORATORY", "BLOCKED"].includes(status)
    ? status : "EXPLORATORY";
}

function renderMethodology(data) {
  const method = data.methodology_validation;
  const verdict = method.verdict;
  document.querySelector("#methodVerdict").innerHTML = `
    <span class="method-status ${methodStatus(verdict.status)}">${esc(verdict.label)}</span>
    <div><h3>${esc(verdict.headline)}</h3><p>${esc(verdict.detail)}</p></div>
    <i>현재 근거는 성과를 보증하지 않고<br>다음 검증의 기준을 정합니다.</i>
  `;

  document.querySelector("#methodologyLadder").innerHTML = method.evidence_ladder.map((row, index) => `
    <article class="ladder-step ${methodStatus(row.status)}">
      <header><span>${String(index + 1).padStart(2, "0")}</span><i></i></header>
      <span class="method-status ${methodStatus(row.status)}">${esc(row.status_label)}</span>
      <h3>${esc(row.label)}</h3>
      <b>${esc(row.span)}</b>
      <p>${esc(row.detail)}</p>
    </article>
  `).join("");

  const selection = method.selection;
  const bhScale = Math.min(100, selection.bh_min_q / 0.1 * 100);
  document.querySelector("#methodSelection").innerHTML = `
    <div class="selection-funnel">
      <div><strong>${intFmt.format(selection.feature_contrasts)}</strong><span>feature 대조</span></div>
      <i>×</i>
      <div><strong>${selection.tail_variants}</strong><span>tail q</span></div>
      <i>→</i>
      <div><strong>${selection.selected_packages}</strong><span>전이 알고리즘</span></div>
    </div>
    <div class="feature-tiles" aria-label="${intFmt.format(selection.feature_contrasts)} feature comparisons">${Array.from({ length: selection.feature_contrasts }, (_, index) =>
      `<i class="${index < selection.tail_variants ? "selected" : ""}"></i>`
    ).join("")}</div>
    <div class="tail-scale"><span>q10</span><i></i><i></i><i></i><i></i><i></i><span>q50</span></div>
    <div class="bh-gauge">
      <div><span>BH q</span><b>α 0.050</b></div>
      <div class="bh-track"><i class="bh-alpha" style="left:50%"></i><i class="bh-marker" style="left:${bhScale}%"></i></div>
      <p><b>최소 q ${fmt(selection.bh_min_q, 3)}</b> · 선정 feature ${selection.bh_passes}/${selection.selected_packages}개 통과</p>
    </div>
    <small>${esc(selection.detail)}</small>
  `;

  const scope = data.scope;
  const calendar = [
    ["동결 기준", `${scope.discovery_dates.length}일`, "SUPPORTED"],
    ["feature·q 발굴", `${Object.values(scope.exploration_periods).flat().length}일`, "EXPLORATORY"],
    ["선택 후 비교", "2026-04-20~24", "PARTIAL"],
    ["더 이후 확증", "coverage 없음", "BLOCKED"],
  ];
  document.querySelector("#methodTimeline").innerHTML = `
    <div class="time-rail">${calendar.map(([label, span, status], index) => `
      <article class="${methodStatus(status)}" style="--rail:${index === 1 ? 3 : 1}">
        <span>${esc(label)}</span><b>${esc(span)}</b><i class="method-status ${methodStatus(status)}">${esc(status)}</i>
      </article>`).join("")}</div>
    <div class="calendar-caption"><b>고정</b> discovery → <b>선택</b> OOS-1·2·3 → <b>평가</b> 2026-04-20~24 → <b>미완료</b> 이후 독립 기간</div>
  `;

  document.querySelector("#methodNextEvidence").innerHTML = method.next_evidence.map((row, index) => `
    <article><span>${String(index + 1).padStart(2, "0")}</span><div><b>${esc(row.label)}</b><p>${esc(row.detail)}</p></div></article>
  `).join("");
}

function renderConcentrationDashboard(audit) {
  if (!audit) return "";
  const feature = audit.feature_audit;
  const symbols = audit.symbol_loo;
  const dates = audit.date_loo;
  const forward = audit.forward_audit;
  const massRows = [
    ...feature.top_symbols.map((row) => ({
      ...row,
      label: row.symbol,
      tone: "loss-profit",
    })),
    {
      label: `나머지 ${intFmt.format(feature.other_symbol_count)}종목`,
      trades: feature.other_trades,
      loss: null,
      profit: null,
      share_pct: feature.other_trades / feature.fills * 100,
      tone: "tail",
    },
  ];
  const massChart = massRows.map((row) => {
    const width = Math.max(2, Number(row.share_pct));
    const mix = row.tone === "tail" ? "" : `
      <span class="mass-loss" style="width:${Number(row.loss) / Number(row.trades) * 100}%"></span>
      <span class="mass-profit" style="width:${Number(row.profit) / Number(row.trades) * 100}%"></span>`;
    return `<div class="mass-row">
      <code>${esc(row.label)}</code>
      <div class="mass-track" title="${esc(row.label)} · ${intFmt.format(row.trades)}체결"><i class="mass-fill ${esc(row.tone)}" style="width:${width}%">${mix}</i></div>
      <b>${fmt(row.share_pct, 1)}%</b>
    </div>`;
  }).join("");

  const allDeltas = [
    ...symbols.rows.map((row) => Number(row.delta_pp)),
    ...dates.rows.map((row) => Number(row.delta_pp)),
    Number(feature.pooled_delta_pp),
  ];
  const minDelta = Math.min(...allDeltas) - 0.35;
  const maxDelta = Math.max(...allDeltas) + 0.35;
  const deltaPos = (value) => (Number(value) - minDelta) / (maxDelta - minDelta) * 100;
  const symbolDots = symbols.rows.map((row, index) => `<i class="removal-dot" style="left:${deltaPos(row.delta_pp)}%;top:${8 + index % 5 * 15}px" title="${esc(row.id)} 제외 · ${fmt(row.delta_pp, 2)}pp · ${intFmt.format(row.removed_trades)}체결"></i>`).join("");
  const baselinePos = deltaPos(feature.pooled_delta_pp);
  const dateBars = dates.rows.slice().sort((a, b) => String(a.id).localeCompare(String(b.id))).map((row) => `
    <div class="date-removal" title="${esc(row.id)} 제외 · ${fmt(row.delta_pp, 2)}pp">
      <i style="height:${Math.max(12, Math.abs(Number(row.delta_pp)) / Math.max(Math.abs(dates.delta_min_pp), Math.abs(dates.delta_max_pp)) * 100)}%"></i>
      <span>${esc(String(row.id).slice(4))}</span>
    </div>`).join("");

  const forwardRows = [
    ...forward.top_rows.map((row) => ({ ...row, type: "positive" })),
    ...forward.detractors.map((row) => ({ ...row, type: "negative" })),
  ];
  const forwardMax = Math.max(...forwardRows.map((row) => Math.abs(Number(row.delta_net_bps))));
  const forwardChart = forwardRows.map((row) => {
    const geometry = barGeometry(row.delta_net_bps, forwardMax);
    return `<div class="forward-contribution-row ${esc(row.type)}">
      <code>${esc(row.symbol)}</code>
      <div class="forward-contribution-track"><i></i><b style="left:${geometry.left}%;width:${Math.max(1, geometry.width)}%"></b></div>
      <strong>${signed(row.delta_net_bps, 0)}</strong>
    </div>`;
  }).join("");
  const topSymbol = forward.top_rows[0];
  const topOneShare = Number(feature.top_one_share_pct);
  const topFiveShare = Number(feature.top_five_share_pct);
  const topEightShare = feature.top_symbols.reduce(
    (sum, row) => sum + Number(row.share_pct), 0
  );
  const midShare = topFiveShare - topOneShare;
  const lowerTopShare = topEightShare - topFiveShare;
  const tailShare = 100 - topEightShare;
  const donutStyle = [
    `#f04438 0 ${topOneShare}%`,
    `#f79009 ${topOneShare}% ${topFiveShare}%`,
    `#7f56d9 ${topFiveShare}% ${topEightShare}%`,
    `#98a2b3 ${topEightShare}% 100%`,
  ].join(", ");

  return `
    <header class="concentration-heading compact">
      <div><span>09 · CONCENTRATION AUDIT</span><h3>한 종목·하루가 결과를 만들었나</h3></div>
      <div class="concentration-meta"><b>${esc(audit.algorithm.short_hash)}</b><code>${esc(audit.algorithm.feature)}</code><span>15D selection → 5D replay</span></div>
    </header>
    <div class="concentration-kpis">
      <article class="good"><i>✓</i><strong>${intFmt.format(symbols.rank_one_count)}/${intFmt.format(feature.symbols)}</strong><span>종목 제외 뒤 1위</span></article>
      <article class="good"><i>✓</i><strong>${intFmt.format(dates.rank_one_count)}/${intFmt.format(dates.rows.length)}</strong><span>날짜 제외 뒤 1위</span></article>
      <article class="watch"><i>!</i><strong>${signed(forward.without_top_one_bps, 0)}</strong><span>상위 기여 제외 후</span></article>
    </div>
    <div class="concentration-grid">
      <figure class="concentration-card mass-card">
        <figcaption><span>01 · TRADE MASS</span><h4>체결 분포</h4></figcaption>
        <div class="mass-donut-layout">
          <div class="mass-donut" style="background:conic-gradient(${donutStyle})"><div><strong>${intFmt.format(feature.symbols)}</strong><span>종목</span></div></div>
          <div class="donut-legend"><span><i class="donut-one"></i>최대 1종목 <b>${fmt(topOneShare, 1)}%</b></span><span><i class="donut-five"></i>2~5위 <b>${fmt(midShare, 1)}%</b></span><span><i class="donut-eight"></i>6~8위 <b>${fmt(lowerTopShare, 1)}%</b></span><span><i class="donut-tail"></i>나머지 ${intFmt.format(feature.other_symbol_count)} <b>${fmt(tailShare, 1)}%</b></span></div>
        </div>
        <div class="mass-legend compact"><span><i class="mass-loss"></i>손실</span><span><i class="mass-profit"></i>수익</span></div>
        <div class="mass-chart">${massChart}</div>
      </figure>
      <figure class="concentration-card removal-card">
        <figcaption><span>02 · LEAVE-ONE-OUT</span><h4>제거 민감도</h4></figcaption>
        <div class="removal-scale"><span>${fmt(minDelta, 1)}pp</span><span>원래 ${fmt(feature.pooled_delta_pp, 1)}pp</span><span>${fmt(maxDelta, 1)}pp</span></div>
        <div class="removal-scatter"><i class="removal-baseline" style="left:${baselinePos}%"></i>${symbolDots}</div>
        <div class="removal-summary"><div><strong>${intFmt.format(symbols.rank_one_count)}/${intFmt.format(feature.symbols)}</strong><span>종목</span></div><div><strong>${fmt(symbols.delta_min_pp, 1)} ~ ${fmt(symbols.delta_max_pp, 1)}pp</strong><span>범위</span></div></div>
        <div class="date-removal-strip"><b>날짜 제거</b><div>${dateBars}</div><small>${intFmt.format(dates.rank_one_count)}/${intFmt.format(dates.rows.length)} · same rank</small></div>
      </figure>
      <figure class="concentration-card forward-card">
        <figcaption><span>03 · 2026-04-20~24 REPLAY</span><h4>종목별 개선 기여도</h4></figcaption>
        <div class="forward-legend"><span><i class="positive"></i>개선</span><span><i class="negative"></i>악화</span><small>bps</small></div>
        <div class="forward-contribution-chart">${forwardChart}</div>
        <div class="forward-removal-callout"><div><span>최대 기여</span><b>${esc(topSymbol.symbol)} · ${signed(topSymbol.delta_net_bps, 0)}</b><small>${fmt(forward.top_one_net_share_pct, 0)}% of net</small></div><i>→</i><div class="remaining"><span>제외 후</span><b>${signed(forward.without_top_one_bps, 0)}</b><small>${intFmt.format(forward.positive_after_every_symbol_removal)}/${intFmt.format(forward.symbols)} 양수</small></div></div>
      </figure>
    </div>
    <div class="concentration-outcomes">
      <article class="good"><i>✓</i><span>FEATURE</span><b>${intFmt.format(feature.fills)} fills · ${intFmt.format(feature.symbol_dates)} cells</b></article>
      <article class="mixed"><i>≈</i><span>HETEROGENEITY</span><b>${intFmt.format(feature.within_dense_expected_direction)}/${intFmt.format(feature.within_dense_symbols)} 같은 방향</b></article>
      <article class="watch"><i>!</i><span>2026-04-20~24</span><b>${signed(forward.total_delta_net_bps, 0)} → ${signed(forward.without_top_one_bps, 0)}</b></article>
    </div>
  `;
}

function renderLedger(data) {
  document.querySelector("#linkGrid").innerHTML = data.links.map((link) =>
    `<a href="${esc(link.href)}"><span>${esc(link.label)}</span><b>페이지 열기 ↗</b></a>`
  ).join("");
  document.querySelector("#sourceList").innerHTML = Object.entries(data.sources).map(([key, path]) =>
    `<code>${esc(key)} · ${esc(path)}</code>`
  ).join("");
  document.querySelector("#generatedAt").textContent =
    `generated ${new Date(data.generated_at).toISOString()}`;
}

function render(data) {
  renderAlgorithmContext(data);
  renderJourney(data);
  renderLedger(data);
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
      `<div class="error">연구 흐름 데이터를 불러오지 못했습니다: ${esc(error.message)}</div>`
    );
  });
