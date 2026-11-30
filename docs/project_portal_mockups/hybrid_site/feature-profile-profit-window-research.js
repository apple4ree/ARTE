"use strict";

const DATA_URL = document.body.dataset.researchSource || "feature-profile-profit-window-research.json";
const COLORS = {
  ink: "#102a2d",
  muted: "#7b8b88",
  line: "#e4e9e4",
  teal: "#0c7c78",
  mint: "#78c8b8",
  coral: "#ef785f",
  amber: "#e9af52",
  blue: "#4f79a7",
  purple: "#7265a8",
  pale: "#dce3df",
  paper: "#fffef9",
};
const integer = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 0 });
const oneDecimal = new Intl.NumberFormat("ko-KR", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const twoDecimals = new Intl.NumberFormat("ko-KR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

const $ = (selector) => document.querySelector(selector);
const escapeHtml = (value) => String(value ?? "")
  .replaceAll("&", "&amp;")
  .replaceAll("<", "&lt;")
  .replaceAll(">", "&gt;")
  .replaceAll('"', "&quot;")
  .replaceAll("'", "&#039;");
const percent = (value, digits = 1) => `${(Number(value) * 100).toFixed(digits)}%`;
const shortCount = (value) => {
  const number = Number(value);
  if (number >= 1_000_000) return `${oneDecimal.format(number / 1_000_000)}M`;
  if (number >= 1_000) return `${oneDecimal.format(number / 1_000)}K`;
  return integer.format(number);
};
const horizonLabel = (row) => row.label || row.horizon_key;
const svg = (width, height, body, title) => `
  <svg viewBox="0 0 ${width} ${height}" role="presentation" aria-hidden="true">
    <title>${escapeHtml(title)}</title>${body}
  </svg>`;
const titleTag = (text) => `<title>${escapeHtml(text)}</title>`;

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
  document.querySelectorAll(".sidebar a").forEach((link) => link.addEventListener("click", close));
}

function renderHero(data) {
  $("#metricSymbols").textContent = integer.format(data.scope.core_symbols);
  $("#metricTicks").textContent = `${oneDecimal.format(data.scope.valid_ticks / 1_000_000)}M`;
  $("#metricRegions").textContent = integer.format(data.recommended_cache.regions);
  $("#metricHorizons").textContent = `${data.scope.horizon_count}개`;
  $("#metricAudit").textContent = data.status.study_audit;

  const positions = [
    [33, 79], [77, 110], [43, 156], [344, 135], [360, 242], [331, 360], [216, 410],
  ];
  $("#heroHorizonOrbit").innerHTML = data.scope.horizons.map((row, index) => {
    const [right, top] = positions[index];
    return `<button type="button" style="right:${right}px;top:${top}px" tabindex="-1">
      <span>${escapeHtml(row.label)}</span><small>${row.clock === "activity" ? "ACTIVITY" : "WALL"}</small>
    </button>`;
  }).join("");
}

function renderJourney(data) {
  const stateKo = {
    RECOVERED: "계보 회수",
    COMPLETE: "연결 검증",
    COMPLETE_DISCOVERY: "사후 연구 완료",
    CACHE_COMPLETE: "캐시 완료",
    DESIGNED_NOT_RUN: "설계 완료 · 미실행",
  };
  $("#journeyRail").innerHTML = data.timeline.map((row) => `
    <div class="journey-card ${row.state === "DESIGNED_NOT_RUN" ? "pending" : ""}">
      <article>
        <div class="phase"><span>PHASE ${escapeHtml(row.phase)}</span><time>${escapeHtml(row.date)}</time></div>
        <h3>${escapeHtml(row.title)}</h3>
        <p>${escapeHtml(row.visual)}</p>
        <strong>${escapeHtml(row.result)}</strong>
        <span class="state">${escapeHtml(stateKo[row.state] || row.state)}</span>
      </article>
    </div>`).join("");
}

function renderHorizonRibbon(data) {
  $("#horizonRibbon").innerHTML = data.scope.horizons.map((row) => `
    <article><span>${row.clock === "activity" ? "ACTIVITY CLOCK" : "WALL CLOCK"}</span><b>${escapeHtml(row.label)}</b><small>${escapeHtml(row.horizon_key)}</small></article>
  `).join("");
}

function renderCacheStack(data) {
  const stateKo = { COMPLETE: "완료 · 재사용", NEXT: "다음 구현", PENDING: "재계산 대기" };
  $("#cacheStack").innerHTML = data.cache_layers.map((row, index) => `
    <article class="cache-layer ${row.state.toLowerCase()}">
      <span class="layer-no">LAYER ${String(index + 1).padStart(2, "0")}</span>
      <h4>${escapeHtml(row.layer)}</h4>
      <b>${escapeHtml(row.rows_or_files)}</b>
      <p>${escapeHtml(row.recompute_when)}</p>
      <span class="layer-state">${escapeHtml(stateKo[row.state] || row.state)}</span>
    </article>`).join("");
}

function feeChart(rows) {
  const width = 1080;
  const height = 350;
  const left = 82;
  const right = 60;
  const top = 25;
  const bottom = 34;
  const plotWidth = width - left - right;
  const max = Math.max(...rows.map((row) => row.canonical_regions)) * 1.1;
  const step = (height - top - bottom) / rows.length;
  const parts = [];
  [0, 20000, 40000, 60000, 80000].forEach((tick) => {
    const x = left + (tick / max) * plotWidth;
    parts.push(`<line class="grid-line" x1="${x}" y1="${top}" x2="${x}" y2="${height - bottom}"/>`);
    parts.push(`<text class="axis-label" x="${x}" y="${height - 9}" text-anchor="middle">${integer.format(tick / 1000)}K</text>`);
  });
  rows.forEach((row, index) => {
    const y = top + index * step + 6;
    const oldWidth = row.uniform_regions / max * plotWidth;
    const newWidth = row.canonical_regions / max * plotWidth;
    parts.push(`<text class="row-label" x="${left - 12}" y="${y + 17}" text-anchor="end">${escapeHtml(horizonLabel(row))}</text>`);
    parts.push(`<rect x="${left}" y="${y}" width="${oldWidth}" height="10" rx="5" fill="${COLORS.pale}">${titleTag(`${row.label} · 23bps 일괄 ${integer.format(row.uniform_regions)}개`)}</rect>`);
    parts.push(`<rect x="${left}" y="${y + 14}" width="${newWidth}" height="13" rx="6" fill="${COLORS.teal}">${titleTag(`${row.label} · 자산군별 ${integer.format(row.canonical_regions)}개`)}</rect>`);
    parts.push(`<text class="highlight-label" x="${Math.min(left + newWidth + 8, width - 42)}" y="${y + 25}">+${oneDecimal.format(row.increase_percent)}%</text>`);
  });
  return svg(width, height, parts.join(""), "비용 정책에 따른 수익구간 수 비교");
}

function gapChart(rows) {
  const width = 600;
  const height = 305;
  const left = 55;
  const right = 34;
  const top = 32;
  const bottom = 50;
  const plotWidth = width - left - right;
  const plotHeight = height - top - bottom;
  const values = rows.map((row) => row.region_count);
  const min = Math.min(...values) - 4000;
  const max = Math.max(...values) + 4000;
  const x = (index) => left + index * plotWidth / (rows.length - 1);
  const y = (value) => top + (max - value) / (max - min) * plotHeight;
  const parts = [];
  [490000, 500000, 510000].forEach((tick) => {
    parts.push(`<line class="grid-line" x1="${left}" y1="${y(tick)}" x2="${width - right}" y2="${y(tick)}"/>`);
    parts.push(`<text class="axis-label" x="${left - 8}" y="${y(tick) + 3}" text-anchor="end">${integer.format(tick / 1000)}K</text>`);
  });
  const points = rows.map((row, index) => `${x(index)},${y(row.region_count)}`).join(" ");
  parts.push(`<polyline points="${points}" fill="none" stroke="${COLORS.teal}" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/>`);
  rows.forEach((row, index) => {
    const recommended = row.max_gap_seconds === 2;
    if (recommended) parts.push(`<line x1="${x(index)}" y1="${top - 8}" x2="${x(index)}" y2="${height - bottom}" stroke="${COLORS.coral}" stroke-width="1.5" stroke-dasharray="4 4"/>`);
    parts.push(`<circle cx="${x(index)}" cy="${y(row.region_count)}" r="${recommended ? 9 : 6}" fill="${recommended ? COLORS.coral : COLORS.paper}" stroke="${recommended ? COLORS.coral : COLORS.teal}" stroke-width="3">${titleTag(`${row.max_gap_seconds}초 · ${integer.format(row.region_count)}개`)}</circle>`);
    parts.push(`<text class="${recommended ? "highlight-label" : "value-label"}" x="${x(index)}" y="${y(row.region_count) - 14}" text-anchor="middle">${shortCount(row.region_count)}</text>`);
    parts.push(`<text class="axis-label" x="${x(index)}" y="${height - 20}" text-anchor="middle">${row.max_gap_seconds}초</text>`);
  });
  return svg(width, height, parts.join(""), "벽시계 gap cap sensitivity");
}

function dependencyFunnel(rows) {
  const width = 600;
  const height = 305;
  const center = width / 2;
  const top = 26;
  const step = 61;
  const maxWidth = 510;
  const minWidth = 180;
  const max = rows[0].count;
  const parts = [];
  rows.forEach((row, index) => {
    const ratio = row.count / max;
    const barWidth = minWidth + (maxWidth - minWidth) * ratio;
    const y = top + index * step;
    const fill = [COLORS.mint, COLORS.teal, COLORS.blue, COLORS.purple][index];
    parts.push(`<rect x="${center - barWidth / 2}" y="${y}" width="${barWidth}" height="43" rx="10" fill="${fill}" opacity="${1 - index * 0.08}">${titleTag(`${row.label}: ${integer.format(row.count)}`)}</rect>`);
    parts.push(`<text x="${center}" y="${y + 17}" text-anchor="middle" fill="#fff" font-size="9" font-weight="800">${escapeHtml(row.label)}</text>`);
    parts.push(`<text x="${center}" y="${y + 34}" text-anchor="middle" fill="#fff" font-size="15" font-weight="900">${integer.format(row.count)}</text>`);
    if (index < rows.length - 1) parts.push(`<text x="${center}" y="${y + 57}" text-anchor="middle" fill="#8a9996" font-size="10">↓ ${percent(rows[index + 1].count / row.count, 1)}</text>`);
  });
  return svg(width, height, parts.join(""), "수익구간 행에서 미래결과 의존 블록까지의 funnel");
}

function firstPassageChart(rows) {
  const width = 1080;
  const height = 390;
  const left = 98;
  const right = 68;
  const top = 28;
  const bottom = 42;
  const plotWidth = width - left - right;
  const step = (height - top - bottom) / rows.length;
  const maxSeconds = 240;
  const x = (value) => left + Math.min(Number(value), maxSeconds) / maxSeconds * plotWidth;
  const parts = [];
  [0, 30, 60, 90, 120, 180, 240].forEach((tick) => {
    parts.push(`<line class="grid-line" x1="${x(tick)}" y1="${top}" x2="${x(tick)}" y2="${height - bottom}"/>`);
    parts.push(`<text class="axis-label" x="${x(tick)}" y="${height - 15}" text-anchor="middle">${tick === 0 ? "0" : tick >= 60 ? `${tick / 60}분` : `${tick}초`}</text>`);
  });
  rows.forEach((row, index) => {
    const y = top + index * step + step / 2;
    const p25 = row.first_profit_hold_seconds_p25;
    const p50 = row.first_profit_hold_seconds_p50;
    const p75 = row.first_profit_hold_seconds_p75;
    const end = row.unit === "seconds" ? row.value : null;
    parts.push(`<text class="row-label" x="${left - 14}" y="${y + 3}" text-anchor="end">${escapeHtml(row.label)}</text>`);
    parts.push(`<line x1="${x(p25)}" y1="${y}" x2="${x(p75)}" y2="${y}" stroke="${COLORS.mint}" stroke-width="10" stroke-linecap="round">${titleTag(`${row.label} · p25 ${oneDecimal.format(p25)}초 · p50 ${oneDecimal.format(p50)}초 · p75 ${oneDecimal.format(p75)}초`)}</line>`);
    if (end !== null) parts.push(`<line x1="${x(end)}" y1="${y - 15}" x2="${x(end)}" y2="${y + 15}" stroke="${COLORS.coral}" stroke-width="2" opacity=".55"/>`);
    parts.push(`<circle cx="${x(p50)}" cy="${y}" r="6" fill="${COLORS.coral}" stroke="#fff" stroke-width="2"/>`);
    parts.push(`<text class="value-label" x="${Math.min(x(p50) + 11, width - 80)}" y="${y - 10}">${oneDecimal.format(p50)}초</text>`);
    parts.push(`<text class="note-label" x="${width - right + 8}" y="${y + 3}">${percent(row.first_profit_in_last_10pct_rate, 1)}</text>`);
  });
  parts.push(`<text class="axis-label" x="${width - right + 8}" y="${top - 8}">마지막 10%</text>`);
  return svg(width, height, parts.join(""), "horizon별 최초 수익 도달시간 p25, 중앙값, p75");
}

function positiveWindowChart(rows) {
  const seconds = rows.filter((row) => row.unit === "seconds");
  const width = 600;
  const height = 315;
  const left = 53;
  const right = 25;
  const top = 25;
  const bottom = 48;
  const plotWidth = width - left - right;
  const plotHeight = height - top - bottom;
  const max = 6;
  const group = plotWidth / seconds.length;
  const y = (value) => top + (max - value) / max * plotHeight;
  const parts = [];
  [0, 2, 4, 6].forEach((tick) => {
    parts.push(`<line class="grid-line" x1="${left}" y1="${y(tick)}" x2="${width - right}" y2="${y(tick)}"/>`);
    parts.push(`<text class="axis-label" x="${left - 7}" y="${y(tick) + 3}" text-anchor="end">${tick}초</text>`);
  });
  seconds.forEach((row, index) => {
    const center = left + group * index + group / 2;
    const barWidth = Math.min(25, group * .28);
    const first = row.first_positive_window_seconds_p50;
    const total = row.positive_wall_seconds_p50;
    parts.push(`<rect x="${center - barWidth - 2}" y="${y(first)}" width="${barWidth}" height="${height - bottom - y(first)}" rx="4" fill="${COLORS.coral}">${titleTag(`${row.label} · 첫 연속 양수창 ${twoDecimals.format(first)}초`)}</rect>`);
    parts.push(`<rect x="${center + 2}" y="${y(total)}" width="${barWidth}" height="${height - bottom - y(total)}" rx="4" fill="${COLORS.teal}">${titleTag(`${row.label} · 총 양수시간 ${twoDecimals.format(total)}초`)}</rect>`);
    parts.push(`<text class="axis-label" x="${center}" y="${height - 20}" text-anchor="middle">${escapeHtml(row.label)}</text>`);
  });
  return svg(width, height, parts.join(""), "horizon별 최초 연속 양수 quote 창과 총 양수 시간");
}

function strengthChart(rows) {
  const width = 600;
  const height = 315;
  const left = 50;
  const right = 25;
  const top = 25;
  const bottom = 50;
  const plotWidth = width - left - right;
  const plotHeight = height - top - bottom;
  const max = 10;
  const groups = Object.fromEntries(["STOCK", "ETF_ETN"].map((asset) => [asset, rows.filter((row) => row.asset_class === asset)]));
  const x = (index) => left + index * plotWidth / 6;
  const y = (value) => top + (max - value) / max * plotHeight;
  const parts = [];
  [0, 2, 4, 6, 8, 10].forEach((tick) => {
    parts.push(`<line class="grid-line" x1="${left}" y1="${y(tick)}" x2="${width - right}" y2="${y(tick)}"/>`);
    parts.push(`<text class="axis-label" x="${left - 7}" y="${y(tick) + 3}" text-anchor="end">${tick}</text>`);
  });
  [["STOCK", COLORS.blue], ["ETF_ETN", COLORS.amber]].forEach(([asset, color]) => {
    const points = groups[asset].map((row, index) => `${x(index)},${y(row.net_bps_p50)}`).join(" ");
    parts.push(`<polyline points="${points}" fill="none" stroke="${color}" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/>`);
    groups[asset].forEach((row, index) => parts.push(`<circle cx="${x(index)}" cy="${y(row.net_bps_p50)}" r="5" fill="${color}" stroke="#fff" stroke-width="2">${titleTag(`${asset} ${row.horizon_key} · p50 ${twoDecimals.format(row.net_bps_p50)}bps`)}</circle>`));
  });
  groups.STOCK.forEach((row, index) => parts.push(`<text class="axis-label" x="${x(index)}" y="${height - 20}" text-anchor="middle">${escapeHtml(row.horizon_key)}</text>`));
  parts.push(`<text class="axis-label" x="14" y="${top - 8}">bps</text>`);
  return svg(width, height, parts.join(""), "주식과 ETF ETN의 최고 순수익 중앙값");
}

function earliestChart(rows) {
  const width = 1080;
  const height = 230;
  const left = 110;
  const right = 30;
  const top = 36;
  const barHeight = 54;
  const plotWidth = width - left - right;
  const categories = [
    ["none_share", COLORS.pale, "없음"],
    ["fast_share", COLORS.teal, "fast"],
    ["medium_share", COLORS.blue, "medium"],
    ["slow_share", COLORS.purple, "slow"],
  ];
  const parts = [];
  rows.forEach((row, index) => {
    const y = top + index * 83;
    let cursor = left;
    parts.push(`<text class="row-label" x="${left - 15}" y="${y + 31}" text-anchor="end">${row.asset_class === "STOCK" ? "주식" : "ETF·ETN"}</text>`);
    categories.forEach(([key, color, label]) => {
      const segment = row[key] * plotWidth;
      parts.push(`<rect x="${cursor}" y="${y}" width="${segment}" height="${barHeight}" fill="${color}">${titleTag(`${label}: ${percent(row[key], 2)}`)}</rect>`);
      if (segment > 64) parts.push(`<text x="${cursor + segment / 2}" y="${y + 24}" text-anchor="middle" fill="${key === "none_share" ? COLORS.ink : "#fff"}" font-size="9" font-weight="850">${label}</text><text x="${cursor + segment / 2}" y="${y + 39}" text-anchor="middle" fill="${key === "none_share" ? COLORS.muted : "#fff"}" font-size="9">${percent(row[key], 1)}</text>`);
      cursor += segment;
    });
  });
  return svg(width, height, parts.join(""), "자산군별 어느 second horizon에서 처음 양수가 되는지의 분포");
}

function weightingChart(rows) {
  const width = 1080;
  const height = 330;
  const left = 65;
  const right = 35;
  const top = 25;
  const bottom = 50;
  const plotWidth = width - left - right;
  const plotHeight = height - top - bottom;
  const max = .28;
  const group = plotWidth / rows.length;
  const y = (value) => top + (max - value) / max * plotHeight;
  const parts = [];
  [0, .05, .10, .15, .20, .25].forEach((tick) => {
    parts.push(`<line class="grid-line" x1="${left}" y1="${y(tick)}" x2="${width - right}" y2="${y(tick)}"/>`);
    parts.push(`<text class="axis-label" x="${left - 8}" y="${y(tick) + 3}" text-anchor="end">${percent(tick, 0)}</text>`);
  });
  rows.forEach((row, index) => {
    const center = left + group * index + group / 2;
    const barWidth = Math.min(42, group * .3);
    const pooled = row.tick_weighted_positive_rate;
    const median = row.median_symbol_day_positive_rate;
    parts.push(`<rect x="${center - barWidth - 3}" y="${y(pooled)}" width="${barWidth}" height="${height - bottom - y(pooled)}" rx="5" fill="${COLORS.coral}">${titleTag(`${row.label} · tick 가중 ${percent(pooled, 2)}`)}</rect>`);
    parts.push(`<rect x="${center + 3}" y="${y(median)}" width="${barWidth}" height="${height - bottom - y(median)}" rx="5" fill="${COLORS.teal}">${titleTag(`${row.label} · 종목일 중앙 ${percent(median, 2)}`)}</rect>`);
    parts.push(`<text class="axis-label" x="${center}" y="${height - 19}" text-anchor="middle">${escapeHtml(row.label)}</text>`);
  });
  return svg(width, height, parts.join(""), "tick 가중 양수율과 전형적인 종목일 양수율 비교");
}

function renderCharts(data) {
  $("#feeChart").innerHTML = feeChart(data.fee_policy);
  $("#gapChart").innerHTML = gapChart(data.gap_sensitivity);
  $("#dependencyFunnel").innerHTML = dependencyFunnel(data.dependency_funnel);
  $("#firstPassageChart").innerHTML = firstPassageChart(data.horizon_paths);
  $("#positiveWindowChart").innerHTML = positiveWindowChart(data.horizon_paths);
  $("#strengthChart").innerHTML = strengthChart(data.strength_reference);
  $("#earliestChart").innerHTML = earliestChart(data.earliest_horizon_by_asset);
  $("#weightingChart").innerHTML = weightingChart(data.symbol_day_weighting);
}

function renderProfileAudit(data) {
  const audit = data.profile_audit;
  const rows = [
    { kicker: "FEE RELABEL", value: percent(audit.etf_baseline_newly_good_rate, 2), text: `${integer.format(audit.etf_baseline_rows)}개 ETF baseline 중 ${integer.format(audit.etf_baseline_newly_good)}개가 새 비용에서 양수`, rate: audit.etf_baseline_newly_good_rate },
    { kicker: "RIGHT CENSOR", value: integer.format(audit.right_censored_baseline_rows), text: `미완성 미래창은 negative가 아니라 NO_LABEL로 제외`, rate: Math.min(audit.right_censored_baseline_rate * 10, 1) },
    { kicker: "HORIZON DUPLICATE", value: percent(audit.duplicate_share_across_horizons, 2), text: `${integer.format(audit.profile_profit_rows)}행 중 고유 entry tick ${integer.format(audit.unique_profit_entry_ticks)}개`, rate: audit.duplicate_share_across_horizons },
    { kicker: "RAW SAMPLE CUT", value: `${audit.raw_samples_cut_at_12001_chars}/${audit.prompt_count}`, text: `88열 표가 모두 12,001자에서 잘려 대표성이 약함`, rate: audit.raw_samples_cut_at_12001_chars / audit.prompt_count },
    { kicker: "UNIT CONFLICT", value: `${audit.second_horizon_unit_conflicts}/42`, text: `metadata는 seconds, 안내는 N ticks로 충돌`, rate: audit.second_horizon_unit_conflicts / 42 },
  ];
  $("#profileAuditGrid").innerHTML = rows.map((row) => `
    <article class="audit-card"><span class="audit-kicker">${escapeHtml(row.kicker)}</span><b>${escapeHtml(row.value)}</b><p>${escapeHtml(row.text)}</p><div class="audit-bar"><i style="--w:${Math.min(row.rate * 100, 100)}%"></i></div></article>
  `).join("");

  const labels = {
    profit_vs_clean_none: "profit vs 어느 horizon도 수익 없음",
    profit_vs_slower_only: "profit vs 더 느린 horizon에서만 수익",
    profit_vs_wall_clock_only: "T100 수익 vs second horizon에서만 수익",
    strong_profit_vs_thin_profit: "강한 수익 vs 얇은 수익",
  };
  $("#contrastChart").innerHTML = data.contrast_audit.map((row) => `
    <article class="contrast-row">
      <h4>${escapeHtml(labels[row.contrast] || row.contrast)}</h4>
      <div class="contrast-metric"><span>Top20 겹침</span><div class="bar"><i style="--w:${row.top20_jaccard_median * 100}%"></i></div><b>${percent(row.top20_jaccard_median, 1)}</b></div>
      <div class="contrast-metric direction"><span>방향 일치</span><div class="bar"><i style="--w:${row.direction_agreement_median * 100}%"></i></div><b>${percent(row.direction_agreement_median, 1)}</b></div>
      <span class="sr-only">${row.comparisons}개 비교</span>
    </article>`).join("");
}

function renderPopulation(data) {
  const byCluster = new Map();
  data.agent_population.forEach((row) => {
    if (!byCluster.has(row.cluster_id)) byCluster.set(row.cluster_id, []);
    byCluster.get(row.cluster_id).push(row);
  });
  const assetLabel = { STOCK: "주식", ETF_ETN: "ETF·ETN" };
  $("#populationMatrix").innerHTML = [...byCluster.entries()].map(([cluster, rows]) => `
    <article class="population-cell">
      <h4>${escapeHtml(cluster)}<span>${integer.format(rows.reduce((sum, row) => sum + row.region_rows, 0))} regions</span></h4>
      ${rows.sort((a, b) => a.asset_class.localeCompare(b.asset_class)).map((row) => {
        const descriptive = row.eligibility === "DESCRIPTIVE_ONLY";
        return `<div class="asset-row"><span>${assetLabel[row.asset_class]}</span><div class="asset-status ${descriptive ? "descriptive" : ""}"><b>${integer.format(row.symbols)}종목</b><small>${integer.format(row.outcome_dependency_components)} dependency</small><em>${descriptive ? "HOLD" : "GO*"}</em></div></div>`;
      }).join("")}
    </article>`).join("");
}

function renderSources(data) {
  const items = [
    ...data.source_artifacts.map((path) => ["STUDY ARTIFACT", path]),
    ...data.source_contracts.map((path) => ["CONTRACT", path]),
    ["BUILDER", data.build.builder],
  ];
  $("#sourceLedger").innerHTML = items.map(([kind, path]) => `<div class="source-item"><span>${escapeHtml(kind)}</span><code>${escapeHtml(path)}</code></div>`).join("");
  $("#pageSchema").textContent = data.schema;
  $("#pageGeneratedAt").textContent = new Date(data.generated_at).toLocaleString("ko-KR", { timeZone: "UTC", dateStyle: "medium", timeStyle: "short" }) + " UTC";
}

function addLoadError(error) {
  const box = document.createElement("div");
  box.className = "page-error";
  box.textContent = `통합 연구 데이터를 불러오지 못했습니다: ${error.message}`;
  $(".fpw-hero")?.after(box);
  document.querySelectorAll(".chart").forEach((chart) => {
    chart.textContent = "차트 데이터를 불러오지 못했습니다.";
  });
}

async function init() {
  setupNavigation();
  try {
    const response = await fetch(DATA_URL, { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    if (data.schema !== "feature_profile_profit_window_research.v1") throw new Error(`unexpected schema ${data.schema}`);
    renderHero(data);
    renderJourney(data);
    renderHorizonRibbon(data);
    renderCacheStack(data);
    renderCharts(data);
    renderProfileAudit(data);
    renderPopulation(data);
    renderSources(data);
  } catch (error) {
    addLoadError(error instanceof Error ? error : new Error(String(error)));
  }
}

init();
