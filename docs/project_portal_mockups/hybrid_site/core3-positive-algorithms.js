"use strict";

const DATA_URL = "core3-positive-algorithms.json?v=20260730-core3-v2";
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

function cleanFeature(value) {
  return String(value).replace(/^exit:/, "").replace(/^raw:/, "");
}

function conditionText(condition) {
  const [feature, op, threshold] = condition;
  return `${cleanFeature(feature)} ${op} q${Math.round(Number(threshold) * 100)}`;
}

function featureFromToken(token) {
  return String(token).replace(/_(?:<|>)_q\d+$/, "").replace(/^raw:/, "");
}

function shortGroupLabel(label) {
  if (label.includes("매도호가취약")) return "호가취약";
  if (label.includes("초고변동성")) return "초고변";
  if (label.includes("저호가이동")) return "저호가이동";
  return label;
}

function renderHero(data) {
  const groups = data.groups;
  document.querySelector("#heroScore").innerHTML = groups.map((group) => {
    const tone = group.positive_packages ? "positive" : "neutral";
    return `<article class="${tone}">
      <span>${esc(group.label)}</span>
      <strong>${integer.format(group.positive_packages)}</strong>
      <small>OOS 양수 / 평가 ${integer.format(group.promoted_packages)}</small>
    </article>`;
  }).join("");
}

function renderGroupDonuts(groups) {
  document.querySelector("#groupDonuts").innerHTML = groups.map((group) => {
    const rate = group.promoted_packages
      ? group.positive_packages / group.promoted_packages * 100
      : 0;
    const color = rate > 0 ? "#12b76a" : "#98a2b3";
    return `<div class="donut-item">
      <div class="donut" style="--value:${rate};--color:${color}">
        <b>${group.positive_packages}/${group.promoted_packages}</b>
      </div>
      <strong>${esc(group.label)}</strong>
      <small>${integer.format(group.symbols)}종목 · 8개 창 완료</small>
    </div>`;
  }).join("");
}

function runClass(run) {
  if (run.positive_packages > 0) return "profit";
  if (run.result_class === "OOS_COMPLETE") return "loss";
  return "none";
}

function renderWindowMatrix(groups) {
  document.querySelector("#windowMatrix").innerHTML = groups.map((group) => `
    <div class="matrix-row">
      <div class="matrix-label">
        <b>${esc(group.label)}</b>
        <small>${integer.format(group.symbols)}개 핵심 종목</small>
      </div>
      ${group.windows.map((run) => {
        const kind = runClass(run);
        const detail = kind === "profit"
          ? `양수 ${run.positive_packages}`
          : kind === "loss"
            ? `평가 ${run.positive_packages + run.non_positive_packages}`
            : "승격 없음";
        return `<div class="matrix-cell ${kind}" title="창 ${run.window} · 선택 ${run.selected} · 승격 ${run.promoted}">
          <b>w${run.window}</b><span>${detail}</span>
        </div>`;
      }).join("")}
    </div>`).join("");
}

function renderAllPackageBars(packages) {
  const maxAbs = Math.max(
    ...packages.map((row) => Math.abs(Number(row.mean_queue_net_bps_per_attempt) || 0)),
    1,
  );
  document.querySelector("#allPackageBars").innerHTML = packages.map((row) => {
    const value = Number(row.mean_queue_net_bps_per_attempt) || 0;
    const height = Math.max(2, Math.abs(value) / maxAbs * 47);
    const polarity = value > 0 ? "positive" : "negative";
    return `<div class="package-bar-wrap">
      <i class="package-bar ${polarity}" style="height:${height}%"></i>
      <span class="package-bar-label">${esc(shortGroupLabel(row.cluster_label))}·${row.window}</span>
      <span class="bar-tip">${esc(row.cluster_label)} · w${row.window}<br>${row.content_hash.slice(0,8)} · ${signed(value,3)}bps</span>
    </div>`;
  }).join("");
}

function renderAlgorithmSummary(data) {
  const scope = data.scope;
  const cards = [
    ["양수 패키지 관측", scope.positive_package_observations, "OOS 기준"],
    ["비양수 패키지 관측", scope.package_observations - scope.positive_package_observations, "삭제 없이 보존", "loss-total"],
    ["양수 시도 / 체결", `${integer.format(scope.positive_attempts)} / ${integer.format(scope.positive_fills)}`, "미체결 시도 0bps"],
    ["양수 패키지 총 net", `${signed(scope.positive_sum_queue_net_bps,0)} bps`, "겹치는 시도 중복 포함"],
  ];
  document.querySelector("#algorithmSummary").innerHTML = cards.map(([label, value, note, cls = ""]) => `
    <article><span>${label}</span><strong class="${cls}">${value}</strong><small>${note}</small></article>
  `).join("");
}

function renderFeatureFrequency(packages) {
  const counts = new Map();
  packages.forEach((row) => row.conditions.forEach((token) => {
    const feature = featureFromToken(token);
    counts.set(feature, (counts.get(feature) || 0) + 1);
  }));
  const rows = [...counts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  const max = Math.max(...rows.map((row) => row[1]), 1);
  document.querySelector("#featureFrequency").innerHTML = rows.map(([feature, count]) => `
    <div class="feature-row">
      <code>${esc(feature)}</code>
      <div class="feature-track"><i style="width:${count / max * 100}%"></i></div>
      <b>${count}</b>
    </div>`).join("");
}

function renderPositiveScatter(packages) {
  const width = 680;
  const height = 270;
  const pad = { left: 48, right: 18, top: 18, bottom: 34 };
  const maxX = Math.max(...packages.map((row) => Number(row.mean_queue_net_bps_per_attempt) || 0), 1);
  const maxY = Math.max(...packages.map((row) => Number(row.fills) || 0), 1);
  const x = (value) => pad.left + Number(value) / maxX * (width - pad.left - pad.right);
  const y = (value) => height - pad.bottom - Math.sqrt(Number(value) / maxY) * (height - pad.top - pad.bottom);
  const ticks = [0, .25, .5, .75, 1].map((ratio) => ratio * maxX);
  document.querySelector("#positiveScatter").innerHTML = `
    <svg viewBox="0 0 ${width} ${height}" role="img" aria-label="양수 패키지 시도당 손익과 체결수 산점도">
      ${ticks.map((tick) => `<line class="scatter-grid" x1="${x(tick)}" y1="${pad.top}" x2="${x(tick)}" y2="${height-pad.bottom}"></line>`).join("")}
      <line class="scatter-axis" x1="${pad.left}" y1="${height-pad.bottom}" x2="${width-pad.right}" y2="${height-pad.bottom}"></line>
      <line class="scatter-axis" x1="${pad.left}" y1="${pad.top}" x2="${pad.left}" y2="${height-pad.bottom}"></line>
      ${ticks.map((tick) => `<text class="scatter-label" x="${x(tick)}" y="${height-12}" text-anchor="middle">${fmt(tick,2)}</text>`).join("")}
      <text class="scatter-label" x="9" y="${pad.top+5}">fills</text>
      ${packages.map((row) => `
        <circle class="scatter-dot" cx="${x(row.mean_queue_net_bps_per_attempt)}" cy="${y(row.fills)}"
          r="${5 + Math.sqrt(row.attempts) / 18}">
          <title>${row.content_hash.slice(0,8)} · ${row.cluster_label} · w${row.window} · ${signed(row.mean_queue_net_bps_per_attempt,3)}bps · ${row.fills} fills</title>
        </circle>`).join("")}
    </svg>`;
}

function renderPositiveCards(packages) {
  document.querySelector("#positiveCards").innerHTML = packages.map((row) => `
    <article class="positive-algorithm-card">
      <header>
        <div><span>${esc(row.cluster_label)} · window ${row.window}</span><strong>${row.content_hash.slice(0,8)}</strong></div>
        <b>${signed(row.mean_queue_net_bps_per_attempt,3)}</b>
      </header>
      <code>${esc(row.conditions.map((token) => token.replaceAll("_", " ")).join(" · "))}</code>
      <footer>
        <span>시도<b>${integer.format(row.attempts)}</b></span>
        <span>체결<b>${integer.format(row.fills)}</b></span>
        <span>총 net<b>${signed(row.sum_queue_net_bps,1)}</b></span>
      </footer>
    </article>`).join("");
}

function renderRetainedNegativeSummary(groups) {
  const rows = groups.flatMap((group) => group.windows
    .filter((run) => run.non_positive_packages > 0)
    .map((run) => ({ group, run })));
  document.querySelector("#retainedNegativeSummary").innerHTML = rows.map(({ group, run }) => `
    <article class="negative-item">
      <strong>${esc(group.label)} · w${run.window}</strong>
      <code>비양수 ${integer.format(run.non_positive_packages)} · 시도 ${integer.format(run.attempts)} · 체결 ${integer.format(run.fills)}</code>
    </article>`).join("");
}

function renderRepresentative(rep) {
  document.querySelector("#representativeNote").textContent = rep.selection_note;
  document.querySelector("#entryRule").innerHTML = rep.entry_structure
    .map((condition) => `<span class="condition-chip">${esc(conditionText(condition))}</span>`)
    .join("");
  document.querySelector("#exitRule").innerHTML = rep.exit_rule.length
    ? rep.exit_rule.map((condition) => `<span class="condition-chip">${esc(conditionText(condition))}</span>`).join("")
    : `<span class="condition-chip">고정 fallback</span>`;

  const summary = rep.summary;
  const filled = rep.outcomes.filled_trade_population;
  const concentration = rep.concentration;
  const kpis = [
    ["대표 패키지", rep.content_hash.slice(0, 8), "사후 시각 표본"],
    ["시도 / 체결", `${integer.format(summary.attempts)} / ${integer.format(summary.fills)}`, `fill ${fmt(summary.fill_rate * 100,1)}%`],
    ["총 queue net", `${signed(summary.sum_queue_net_bps,0)} bps`, `${signed(summary.mean_queue_net_bps_per_attempt,3)} / attempt`],
    ["양수 OOS 날짜", `${summary.positive_dates} / ${summary.total_dates}`, "날짜별 합 기준"],
    ["체결 승률", `${fmt(filled.win_rate * 100,1)}%`, `${filled.wins}승 · ${filled.losses}패`],
    ["Profit factor", fmt(filled.profit_factor,3), `HHI ${fmt(concentration.positive_pnl_hhi,5)}`],
  ];
  document.querySelector("#representativeKpis").innerHTML = kpis.map(([label, value, note]) => `
    <article><span>${label}</span><strong>${value}</strong><small>${note}</small></article>`).join("");

  const attempts = summary.attempts;
  const fills = summary.fills;
  const fillRate = fills / attempts * 100;
  document.querySelector("#fillOutcome").innerHTML = `
    <div class="mini-donut" style="background:conic-gradient(#12b76a 0 ${fillRate}%,#e4e7ec ${fillRate}% 100%)">
      <div><b>${fmt(fillRate,1)}%</b><span>modeled fill</span></div>
    </div>
    <div class="outcome-stack">
      ${[
        ["win","이익 체결",filled.wins,fills],
        ["loss","손실 체결",filled.losses,fills],
        ["flat","미체결",attempts-fills,attempts],
      ].map(([kind,label,value,total]) => `
        <div class="outcome-row"><span><b>${label}</b><i>${integer.format(value)}</i></span>
          <div class="outcome-track"><i class="${kind}" style="width:${value/Math.max(total,1)*100}%"></i></div>
        </div>`).join("")}
    </div>`;

  renderDivergingRows("#dateBars", Object.entries(summary.per_date).map(([date, row]) => ({
    label: `${date.slice(4,6)}-${date.slice(6,8)}`,
    value: row.sum_queue_net_bps,
  })));
  renderDivergingRows("#tailBars", [
    { label: "원래 net", value: summary.sum_queue_net_bps },
    { label: "최대 1건 제거", value: concentration.remove_top_1_trade.remaining_net },
    { label: "상위 5건 제거", value: concentration.remove_top_5_trades.remaining_net },
    { label: "상위 1% 제거", value: concentration.remove_top_1pct.remaining_net },
    { label: "상위 5% 제거", value: concentration.remove_top_5pct.remaining_net },
  ]);
}

function renderDivergingRows(selector, rows) {
  const max = Math.max(...rows.map((row) => Math.abs(Number(row.value) || 0)), 1);
  document.querySelector(selector).innerHTML = rows.map((row) => {
    const value = Number(row.value) || 0;
    return `<div class="${selector.includes("tail") ? "tail-row" : "date-row"}">
      <span>${esc(row.label)}</span>
      <div class="diverge-track"><i class="${value >= 0 ? "pos" : "neg"}" style="width:${Math.abs(value)/max*49}%"></i></div>
      <b style="color:${value >= 0 ? "#067647" : "#b42318"}">${signed(value,0)}</b>
    </div>`;
  }).join("");
}

function pathData(points, x, y, key) {
  return points.map((point, index) =>
    `${index ? "L" : "M"}${x(point.i).toFixed(2)},${y(point[key]).toFixed(2)}`
  ).join(" ");
}

function areaData(points, x, y) {
  const ask = points.map((point) => `${x(point.i)},${y(point.ask)}`).join(" ");
  const bid = [...points].reverse().map((point) => `${x(point.i)},${y(point.bid)}`).join(" ");
  return `${ask} ${bid}`;
}

function renderPriceCharts(trades) {
  document.querySelector("#priceCharts").innerHTML = trades.map((trade) => {
    const points = trade.window.points;
    const width = 960;
    const height = 320;
    const pad = { left: 62, right: 26, top: 30, bottom: 42 };
    const prices = points.flatMap((point) => [point.bid, point.ask]);
    let minPrice = Math.min(...prices);
    let maxPrice = Math.max(...prices);
    const margin = Math.max((maxPrice - minPrice) * .09, maxPrice * .0002);
    minPrice -= margin;
    maxPrice += margin;
    const minI = points[0].i;
    const maxI = points[points.length - 1].i;
    const x = (value) => pad.left + (value - minI) / Math.max(maxI - minI, 1) * (width - pad.left - pad.right);
    const y = (value) => pad.top + (maxPrice - value) / Math.max(maxPrice - minPrice, 1) * (height - pad.top - pad.bottom);
    const yTicks = Array.from({ length: 5 }, (_, index) => minPrice + (maxPrice - minPrice) * index / 4).reverse();
    const markers = [
      { label: "신호", i: trade.signal_i, price: trade.entry_price, color: "#7f56d9" },
      { label: "진입", i: trade.fill_i, price: trade.entry_price, color: "#12b76a" },
      { label: "청산", i: trade.exit_i, price: trade.exit_price, color: "#f04438" },
    ];
    const netColor = trade.stored_net_bps >= 0 ? "#067647" : "#b42318";
    return `<article class="price-card">
      <header>
        <div class="trade-title"><span>${esc(trade.selection_label)}</span><strong>${esc(trade.symbol_name)} <i class="symbol-code">${trade.symbol}</i> · ${trade.date}</strong></div>
        <div class="trade-meta"><b style="color:${netColor}">${signed(trade.stored_net_bps,2)} bps</b><small>${trade.exit_mode} exit · hold ${fmt(trade.hold_seconds,0)}s</small></div>
      </header>
      <div class="price-svg-wrap">
        <svg class="price-svg" viewBox="0 0 ${width} ${height}" role="img" aria-label="${esc(trade.symbol_name)} ${trade.date} 가격 경로와 진입 청산">
          ${yTicks.map((tick) => `
            <line class="price-grid" x1="${pad.left}" y1="${y(tick)}" x2="${width-pad.right}" y2="${y(tick)}"></line>
            <text class="axis-label" x="${pad.left-8}" y="${y(tick)+3}" text-anchor="end">${fmt(tick,0)}</text>`).join("")}
          <polygon class="spread-area" points="${areaData(points,x,y)}"></polygon>
          <path class="price-mid" d="${pathData(points,x,y,"mid")}"></path>
          <path class="price-bid" d="${pathData(points,x,y,"bid")}"></path>
          <path class="price-ask" d="${pathData(points,x,y,"ask")}"></path>
          ${markers.map((marker) => `
            <line class="event-line" x1="${x(marker.i)}" y1="${pad.top}" x2="${x(marker.i)}" y2="${height-pad.bottom}" stroke="${marker.color}"></line>
            <circle cx="${x(marker.i)}" cy="${y(marker.price)}" r="5" fill="${marker.color}" stroke="#fff" stroke-width="2"></circle>
            <text class="event-label" x="${x(marker.i)}" y="${pad.top+12}" text-anchor="middle" fill="${marker.color}">${marker.label}</text>`).join("")}
        </svg>
      </div>
      <footer class="trade-foot">
        <div><span>신호 → 체결</span><b>${fmt(trade.signal_to_fill_seconds,1)}초</b></div>
        <div><span>보유</span><b>${fmt(trade.hold_seconds,1)}초</b></div>
        <div><span>진입가</span><b>${fmt(trade.entry_price,0)}</b></div>
        <div><span>청산가</span><b>${fmt(trade.exit_price,0)}</b></div>
        <div><span>queue net</span><b style="color:${netColor}">${signed(trade.stored_net_bps,2)}bps</b></div>
      </footer>
    </article>`;
  }).join("");
}

function renderEvaluator(evaluator) {
  const root = document.querySelector("#evaluatorPanel");
  if (!evaluator || evaluator.status === "PENDING") {
    root.innerHTML = `<div class="loading-card"><span class="pulse"></span>${esc(evaluator?.note || "Evaluator 산출물 준비 중")}</div>`;
    return;
  }
  const synthesis = evaluator.synthesis || {};
  root.innerHTML = `
    <div class="evaluator-hero">
      <div class="eval-status"><div><strong>${esc(evaluator.status)}</strong><span>research evidence status</span></div></div>
      <div class="eval-copy">
        <h3>${esc(evaluator.subject_label)}</h3>
        <p>${esc(synthesis.summary_ko || synthesis.summary || "")}</p>
        ${synthesis.summary ? `<details class="eval-english"><summary>Complete English synthesis</summary><p lang="en">${esc(synthesis.summary)}</p></details>` : ""}
        <div class="evaluator-source">${esc(evaluator.subject_boundary || evaluator.boundary || "")}</div>
      </div>
    </div>
    <div class="finding-grid">
      ${(evaluator.findings || []).map((finding) => `
        <article class="finding-card ${esc(finding.tone || "")}">
          <span>${esc(finding.role)}</span>
          <strong>${esc(finding.title)}</strong>
          <p>${esc(finding.body)}</p>
          ${finding.body_en ? `<details class="finding-english"><summary>English</summary><p lang="en">${esc(finding.body_en)}</p></details>` : ""}
        </article>`).join("")}
    </div>`;
}

async function init() {
  const response = await fetch(DATA_URL, { cache: "no-store" });
  if (!response.ok) throw new Error(`data load failed: ${response.status}`);
  const data = await response.json();
  renderHero(data);
  renderGroupDonuts(data.groups);
  renderWindowMatrix(data.groups);
  renderAllPackageBars(data.packages);
  renderAlgorithmSummary(data);
  renderFeatureFrequency(data.positive_packages);
  renderPositiveScatter(data.positive_packages);
  renderPositiveCards(data.positive_packages);
  renderRetainedNegativeSummary(data.groups);
  renderRepresentative(data.representative);
  renderPriceCharts(data.representative_trades);
  renderEvaluator(data.evaluator);
}

init().catch((error) => {
  console.error(error);
  document.querySelectorAll(".loading-card").forEach((node) => {
    node.textContent = `데이터를 불러오지 못했습니다: ${error.message}`;
  });
});
