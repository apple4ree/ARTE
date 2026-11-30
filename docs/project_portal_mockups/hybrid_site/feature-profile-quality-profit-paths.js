"use strict";

const DATA_URL = document.body.dataset.catalog;
const PAGE_SIZE = 12;
const nf = new Intl.NumberFormat("ko-KR");
const one = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 1 });
const compact = new Intl.NumberFormat("ko-KR", { notation: "compact", maximumFractionDigits: 1 });
const price = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 2 });
const windowCache = new Map();
const catalogCache = new Map();
let data = null;
let events = [];
let filtered = [];
let page = 1;

const $ = (selector) => document.querySelector(selector);
const esc = (value) => String(value ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;");
const finite = (value) => Number.isFinite(Number(value));
const signed = (value) => finite(value) ? `${Number(value) > 0 ? "+" : Number(value) < 0 ? "−" : ""}${one.format(Math.abs(Number(value)))}` : "—";
const pct = (value) => finite(value) ? `${one.format(Number(value) * 100)}%` : "—";
const roleLabel = (role) => ({
  legacy_time_baseline: "무작위 시간대",
  context_failure: "비슷한 상태 실패",
  near_miss: "Near-miss",
  mechanism_failure: "메커니즘 실패",
  context_and_near: "Context ∩ Near-miss",
  all_strict: "세 비교 모두",
})[role] || role;

function options(selector, values, label = (value) => value, blank = false) {
  const rows = blank ? ['<option value="">전체</option>'] : [];
  rows.push(...values.map((value) => `<option value="${esc(value)}">${esc(label(value))}</option>`));
  $(selector).innerHTML = rows.join("");
}

function renderSummary() {
  const scope = data.scope;
  $("#heroCount strong").textContent = nf.format(scope.unique_start_events);
  $("#heroCount small").textContent = `${nf.format(scope.horizon_region_observations)}개 horizon 관측 · ${nf.format(scope.partitions)}개 종목-일`;
  const s30 = scope.region_rows.find((row) => row.horizon_key === "S30");
  const s240 = scope.region_rows.find((row) => row.horizon_key === "S240");
  $("#summaryMetrics").innerHTML = `
    <article><span>고유 시작 사건</span><strong>${nf.format(scope.unique_start_events)}</strong><small>horizon 중복을 합친 가격 경로 단위</small></article>
    <article><span>Horizon별 Profit 구간</span><strong>${nf.format(scope.horizon_region_observations)}</strong><small>7개 horizon 관측 합계</small></article>
    <article><span>S30 품질 틱 비율</span><strong>${one.format(Number(s30.quality_tick_rate) * 100)}%</strong><small>완전 관측 가능 틱 중 통과</small></article>
    <article><span>종목별 왕복 비용</span><strong>23 / 3bp</strong><small>주식 / ETF·ETN</small></article>`;
}

function barRows(rows, valueKey, formatter = (value) => nf.format(value), inverse = false) {
  const max = Math.max(...rows.map((row) => Number(row[valueKey])), 1e-12);
  return rows.map((row) => {
    const value = Number(row[valueKey]);
    const width = Math.max(2, value / max * 100);
    return `<div class="bar-row"><span>${esc(row.label)}</span><div class="bar-track"><i style="width:${width}%" class="${inverse ? "muted-bar" : ""}"></i></div><b>${formatter(value)}</b></div>`;
  }).join("");
}

function renderEntryAnalysis() {
  const entry = data.entry_analysis;
  if (!entry) {
    $("#candidateSurvival").innerHTML = '<div class="loader">새 분석 데이터를 갱신하는 중…</div>';
    $("#matchBalance").innerHTML = '<div class="loader">새 분석 데이터를 갱신하는 중…</div>';
    $("#horizonEffect").innerHTML = '<div class="loader">새 분석 데이터를 갱신하는 중…</div>';
    $("#clusterSignals").innerHTML = '<div class="loader">새 분석 데이터를 갱신하는 중…</div>';
    $("#jointSpotlight").innerHTML = '<h3>새 분석 데이터를 갱신하는 중…</h3>';
    return;
  }
  const countOrder = ["legacy_time_baseline", "context_failure", "near_miss", "context_and_near", "all_strict"];
  const counts = countOrder.map((key) => ({ label: roleLabel(key), value: Number(entry.selected_counts[key] || 0) }));
  $("#candidateSurvival").innerHTML = barRows(counts, "value");

  const balanceOrder = ["legacy_time_baseline", "context_failure", "mechanism_failure", "near_miss"];
  const balances = balanceOrder.map((role) => {
    const row = entry.match_balance.find((item) => item.role === role);
    return { label: roleLabel(role), value: Number(row?.median_abs_standardized_difference || 0) };
  });
  $("#matchBalance").innerHTML = barRows(balances, "value", (value) => value.toFixed(3), true);

  const horizonOrder = ["T100", "S30", "S60", "S90", "S120", "S180", "S240"];
  const horizons = horizonOrder.map((key) => entry.horizon_effect.find((row) => row.horizon_key === key)).filter(Boolean);
  const maxEffect = Math.max(...horizons.map((row) => Number(row.median_effect)), 1e-12);
  $("#horizonEffect").innerHTML = horizons.map((row) => `<div class="horizon-column"><b>${esc(row.horizon_key)}</b><div class="vertical-track"><i style="height:${Math.max(3, Number(row.median_effect) / maxEffect * 100)}%"></i></div><strong>${Number(row.median_effect).toFixed(3)}</strong><small>${pct(row.median_symbol_day_consistency)} 방향 일치</small></div>`).join("");

  $("#clusterSignals").innerHTML = entry.clusters.map((cluster) => {
    const top = cluster.top_candidates[0];
    const clue = top ? `<b>${esc(top.feature_form)} · ${esc(top.feature)}</b><small>${top.direction < 0 ? "Profit 쪽이 더 낮음" : "Profit 쪽이 더 높음"} · 효과 ${Number(top.median_effect).toFixed(3)}</small>` : `<b>엄격한 공통 후보 없음</b><small>Context와 Near-miss를 함께 통과하지 못함</small>`;
    return `<article class="cluster-signal-card"><header><strong>${esc(cluster.cluster_id)}</strong><span>${nf.format(cluster.both_candidates)}개 공통</span></header>${clue}<div class="candidate-dots"><i style="--count:${cluster.context_candidates}" title="Context ${cluster.context_candidates}"></i><i style="--count:${cluster.near_miss_candidates}" title="Near-miss ${cluster.near_miss_candidates}"></i></div></article>`;
  }).join("");

  const joint = entry.joint_highlights[0];
  $("#jointSpotlight").innerHTML = joint ? `<span>같은 틱 공동 발생 · ${esc(joint.cluster_id)}</span><h3>${esc(joint.left_feature)}<br>＋ ${esc(joint.right_feature)}</h3><p>${esc(joint.left_form)}과 ${esc(joint.right_form)}이 같은 Profit 진입에서 함께 나타난 비율</p><div class="compare-bars"><div><label>Profit 표본</label><i><b style="width:${Number(joint.profit_fraction) * 100}%"></b></i><strong>${pct(joint.profit_fraction)}</strong></div><div><label>비슷한 실패</label><i><b style="width:${Number(joint.control_fraction) * 100}%"></b></i><strong>${pct(joint.control_fraction)}</strong></div></div><footer>${Number(joint.lift).toFixed(2)}배 더 자주 관측 · 수익 확률이 아니라 표본 내 조건 출현률</footer>` : `<h3>서로 다른 feature군의 공동 후보 없음</h3>`;
}

function currentFeatureRows() {
  const cluster = $("#clusterFilter").value;
  const horizon = $("#horizonFilter").value;
  const mode = $("#holdingMode").value;
  const source = mode === "oracle_best_bid" ? data.feature_contract.oracle_rows : data.feature_contract.rows;
  let rows = source.filter((row) => row.cluster_id === cluster && row.horizon_key === horizon);
  const sort = $("#featureSort").value;
  if (sort === "name") rows.sort((a, b) => a.feature.localeCompare(b.feature));
  else if (sort === "missing") rows.sort((a, b) => Number(a.missing_rate_entry) - Number(b.missing_rate_entry));
  else rows.sort((a, b) => Number(b.normalized_abs_delta_p50 ?? -1) - Number(a.normalized_abs_delta_p50 ?? -1));
  return rows;
}

function holdingPathChart(row, oracle) {
  const keys = oracle ? ["entry_p50", "q25_p50", "q50_p50", "q75_p50", "oracle_best_p50"] : ["entry_p50", "q25_p50", "q50_p50", "q75_p50", "confirmation_p50"];
  const labels = oracle ? ["진입", "25%", "50%", "75%", "최고"] : ["진입", "25%", "50%", "75%", "확인"];
  const raw = keys.map((key) => Number(row[key]));
  const scale = Number(row.entry_iqr);
  if (!raw.every(Number.isFinite) || !Number.isFinite(scale) || scale <= 1e-12) return "";
  const normalized = raw.map((value) => (value - raw[0]) / scale);
  let low = Math.min(0, ...normalized), high = Math.max(0, ...normalized);
  const margin = Math.max((high - low) * .2, .2); low -= margin; high += margin;
  const width = 440, height = 190, pad = { left: 34, right: 18, top: 19, bottom: 31 };
  const x = (index) => pad.left + index / 4 * (width - pad.left - pad.right);
  const y = (value) => pad.top + (high - value) / Math.max(1e-12, high - low) * (height - pad.top - pad.bottom);
  const path = normalized.map((value, index) => `${index ? "L" : "M"}${x(index).toFixed(2)},${y(value).toFixed(2)}`).join(" ");
  return `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="${esc(row.feature)} 보유 중 중앙값 변화"><line class="feature-zero" x1="${pad.left}" y1="${y(0)}" x2="${width - pad.right}" y2="${y(0)}"></line><path class="feature-path" d="${path}"></path>${normalized.map((value, index) => `<circle class="feature-point" cx="${x(index)}" cy="${y(value)}" r="4"><title>${labels[index]}: ${raw[index]}</title></circle><text class="feature-axis-label" x="${x(index)}" y="${height - 10}" text-anchor="middle">${labels[index]}</text>`).join("")}<text class="feature-axis-label" x="${pad.left - 6}" y="${y(0) + 3}" text-anchor="end">0</text><text class="feature-end-value" x="${x(4)}" y="${Math.max(13, y(normalized[4]) - 9)}" text-anchor="end">${signed(normalized[4])} IQR</text></svg>`;
}

function renderHoldingCharts(rows, oracle) {
  const chartRows = rows.filter((row) => holdingPathChart(row, oracle)).slice(0, 8);
  $("#holdingCharts").innerHTML = chartRows.length ? chartRows.map((row) => {
    const delta = Number(row.delta_p50);
    return `<article class="holding-feature-card"><header><div><span>${esc(row.feature)}</span><small>${nf.format(row.paired_nonmissing)}개 짝 표본</small></div><b class="${delta > 0 ? "delta-positive" : delta < 0 ? "delta-negative" : ""}">${signed(delta)}</b></header>${holdingPathChart(row, oracle)}</article>`;
  }).join("") : '<div class="empty">그래프로 표시할 수 있는 연속형 feature가 없습니다.</div>';
}

function renderFeatures() {
  const oracle = $("#holdingMode").value === "oracle_best_bid";
  $("#holdingEndLabel").textContent = oracle ? "최고 BID" : "10틱 확인";
  $("#holdingDeltaLabel").textContent = oracle ? "최고−진입" : "확인−진입";
  $("#holdingDescription").textContent = oracle
    ? "진입부터 horizon 최고 BID까지 5개 지점에서 같은 계산식을 반복 측정한 값"
    : "진입부터 +10bp 연속 10틱 확인까지 5개 지점에서 같은 계산식을 반복 측정한 값";
  const rows = currentFeatureRows();
  renderHoldingCharts(rows, oracle);
  $("#featureRows").innerHTML = rows.map((row) => {
    const delta = Number(row.delta_p50);
    const end = oracle ? row.oracle_best_p50 : row.confirmation_p50;
    return `<tr><td title="${esc(row.feature)}">${esc(row.feature)}</td><td>${signed(row.entry_p50)}</td><td>${signed(row.q25_p50)}</td><td>${signed(row.q50_p50)}</td><td>${signed(row.q75_p50)}</td><td>${signed(end)}</td><td class="${delta > 0 ? "delta-positive" : delta < 0 ? "delta-negative" : ""}">${signed(delta)}</td><td>${nf.format(row.paired_nonmissing)}</td></tr>`;
  }).join("");
}

function catalogRow(cluster, horizon) {
  return data.catalogs.find((row) => row.cluster_id === cluster && row.horizon_key === horizon);
}

async function loadEventCatalog() {
  const cluster = $("#clusterFilter").value;
  const horizon = $("#horizonFilter").value;
  const row = catalogRow(cluster, horizon);
  if (!row) throw new Error(`catalog missing: ${cluster}/${horizon}`);
  if (!catalogCache.has(row.url)) catalogCache.set(row.url, fetch(row.url, { cache: "no-store" }).then((response) => {
    if (!response.ok) throw new Error(`event catalog HTTP ${response.status}`);
    return response.json();
  }));
  const payload = await catalogCache.get(row.url);
  events = payload.events;
  fillEventFilters();
  applyFilters(false);
}

function fillEventFilters() {
  const symbols = [...new Set(events.map((row) => row.symbol))].sort();
  const dates = [...new Set(events.map((row) => row.date))].sort();
  options("#symbolFilter", symbols, (value) => value, true);
  options("#dateFilter", dates, (value) => value, true);
}

function applyFilters(scroll = true) {
  const symbol = $("#symbolFilter").value;
  const date = $("#dateFilter").value;
  filtered = events.filter((row) => (!symbol || row.symbol === symbol) && (!date || row.date === date));
  const sort = $("#sortOrder").value;
  filtered.sort((a, b) => {
    if (sort === "mae") return Number(a.preconfirmation_mae_net_bps) - Number(b.preconfirmation_mae_net_bps);
    if (sort === "confirm") return Number(a.confirmation_hold_ticks) - Number(b.confirmation_hold_ticks);
    if (sort === "best") return Number(b.oracle_best_net_bps) - Number(a.oracle_best_net_bps);
    return `${a.date}-${a.start_time}-${a.symbol}`.localeCompare(`${b.date}-${b.start_time}-${b.symbol}`);
  });
  page = 1;
  renderPage(scroll);
}

function line(points, x, y, column) {
  return points.map((point, index) => `${index ? "L" : "M"}${x(point[1]).toFixed(2)},${y(point[column]).toFixed(2)}`).join(" ");
}

function chart(payload, event) {
  const points = payload.events[event.event_id].points;
  const width = 860, height = 285, pad = { left: 58, right: 18, top: 28, bottom: 35 };
  const minT = Math.min(...points.map((point) => Number(point[1])), 0);
  const maxT = Math.max(...points.map((point) => Number(point[1])), 1);
  const fee = Number(event.fee_bps_rt ?? data.contract.fee_bps_rt);
  const target = Number(event.entry_ask) * (1 + (fee + Number(data.contract.min_profit_bps)) / 10000);
  const floor = Number(event.entry_ask) * (1 + (fee + Number(data.contract.mae_floor_bps)) / 10000);
  const prices = points.flatMap((point) => [Number(point[2]), Number(point[3])]); prices.push(target, floor);
  let low = Math.min(...prices), high = Math.max(...prices); const margin = Math.max((high - low) * .08, high * .0001); low -= margin; high += margin;
  const x = (value) => pad.left + (Number(value) - minT) / Math.max(1e-9, maxT - minT) * (width - pad.left - pad.right);
  const y = (value) => pad.top + (high - Number(value)) / Math.max(1e-9, high - low) * (height - pad.top - pad.bottom);
  const yTicks = Array.from({ length: 5 }, (_, i) => low + (high - low) * i / 4);
  const entryX = x(0), streakX = x(event.streak_start_seconds), confirmX = x(event.confirmation_hold_seconds), oracleX = x(event.oracle_hold_seconds);
  return `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="${esc(event.symbol)} ${esc(event.date)} 품질 수익 가격 경로">
    ${yTicks.map((value) => `<line class="grid-line" x1="${pad.left}" y1="${y(value)}" x2="${width - pad.right}" y2="${y(value)}"></line><text class="axis-label" x="${pad.left - 7}" y="${y(value) + 3}" text-anchor="end">${price.format(value)}</text>`).join("")}
    <line class="target-line" x1="${pad.left}" y1="${y(target)}" x2="${width - pad.right}" y2="${y(target)}"></line><line class="floor-line" x1="${pad.left}" y1="${y(floor)}" x2="${width - pad.right}" y2="${y(floor)}"></line>
    <line class="entry-line" x1="${entryX}" y1="${pad.top}" x2="${entryX}" y2="${height - pad.bottom}"></line><line class="streak-line" x1="${streakX}" y1="${pad.top}" x2="${streakX}" y2="${height - pad.bottom}"></line><line class="confirm-line" x1="${confirmX}" y1="${pad.top}" x2="${confirmX}" y2="${height - pad.bottom}"></line><line class="oracle-line" x1="${oracleX}" y1="${pad.top}" x2="${oracleX}" y2="${height - pad.bottom}"></line>
    <path class="path-bid" d="${line(points, x, y, 2)}"></path><path class="path-ask" d="${line(points, x, y, 3)}"></path>
    <text class="axis-label" x="${entryX + 5}" y="${pad.top + 12}">진입</text><text class="axis-label" x="${streakX + 5}" y="${pad.top + 26}">+10 시작</text><text class="axis-label" x="${confirmX - 5}" y="${pad.top + 12}" text-anchor="end">10틱 확인</text><text class="axis-label" x="${oracleX + 5}" y="${pad.top + 42}">최고 BID</text>
    <text class="axis-label" x="${width - pad.right}" y="${height - 10}" text-anchor="end">${one.format(maxT)}초</text></svg>`;
}

function card(event) {
  const fee = Number(event.fee_bps_rt ?? data.contract.fee_bps_rt);
  const asset = event.asset_class || "기존 분류";
  return `<article class="event-card" data-event-id="${esc(event.event_id)}"><header><div><span class="tag">${esc(event.cluster_id)} · ${esc(event.horizon_key)} · ${esc(asset)} ${one.format(fee)}bp · REGION ${nf.format(event.region_length_ticks)}T</span><h3>${esc(event.symbol)} · ${esc(event.date)} ${esc(event.start_time)}</h3></div><div class="best">${signed(event.oracle_best_net_bps)}bp<small>horizon 최고 순수익</small></div></header><div class="chart"><div class="loader">가격 경로 불러오는 중…</div></div><div class="event-meta"><div><span>+10bp 구간 시작</span><b>${nf.format(event.streak_start_hold_ticks)}틱 · ${one.format(event.streak_start_seconds)}초</b></div><div><span>10틱 확인 완료</span><b>${nf.format(event.confirmation_hold_ticks)}틱 · ${one.format(event.confirmation_hold_seconds)}초</b></div><div><span>Horizon 최고 BID</span><b>${nf.format(event.oracle_hold_ticks)}틱 · ${one.format(event.oracle_hold_seconds)}초</b></div><div><span>확인 전 최저</span><b>${signed(event.preconfirmation_mae_net_bps)}bp</b></div></div></article>`;
}

async function loadWindow(event) {
  if (!windowCache.has(event.window_url)) windowCache.set(event.window_url, fetch(event.window_url, { cache: "no-store" }).then((response) => {
    if (!response.ok) throw new Error(`window HTTP ${response.status}`); return response.json();
  }));
  const element = document.querySelector(`[data-event-id="${CSS.escape(event.event_id)}"]`);
  if (!element) return;
  try { const payload = await windowCache.get(event.window_url); const current = document.querySelector(`[data-event-id="${CSS.escape(event.event_id)}"]`); if (current) current.querySelector(".chart").innerHTML = chart(payload, event); }
  catch (_error) { element.querySelector(".chart").innerHTML = '<div class="error">가격 경로를 불러오지 못했습니다.</div>'; }
}

function renderPage(scroll = false) {
  const pages = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE)); page = Math.min(page, pages);
  const start = (page - 1) * PAGE_SIZE, rows = filtered.slice(start, start + PAGE_SIZE);
  $("#eventGrid").innerHTML = rows.length ? rows.map(card).join("") : '<div class="empty">선택한 조건의 사건이 없습니다.</div>';
  $("#resultSummary").textContent = rows.length ? `${nf.format(filtered.length)}건 중 ${nf.format(start + 1)}–${nf.format(start + rows.length)}건` : "선택한 조건의 사건 없음";
  $("#pageStatus").textContent = `${page} / ${pages}`; $("#previousPage").disabled = page <= 1; $("#nextPage").disabled = page >= pages;
  rows.forEach(loadWindow); if (scroll) window.scrollTo({ top: $(".path-panel").offsetTop - 10, behavior: "smooth" });
}

function wire() {
  $("#clusterFilter").addEventListener("change", async () => { renderFeatures(); await loadEventCatalog(); });
  $("#horizonFilter").addEventListener("change", async () => { renderFeatures(); await loadEventCatalog(); });
  $("#holdingMode").addEventListener("change", renderFeatures);
  $("#featureSort").addEventListener("change", renderFeatures);
  ["#symbolFilter", "#dateFilter", "#sortOrder"].forEach((selector) => $(selector).addEventListener("change", () => applyFilters(true)));
  $("#resetFilters").addEventListener("click", () => { $("#symbolFilter").value = ""; $("#dateFilter").value = ""; $("#sortOrder").value = "time"; applyFilters(true); });
  $("#previousPage").addEventListener("click", () => { if (page > 1) { page -= 1; renderPage(true); } });
  $("#nextPage").addEventListener("click", () => { if (page < Math.ceil(filtered.length / PAGE_SIZE)) { page += 1; renderPage(true); } });
}

async function init() {
  try {
    const response = await fetch(DATA_URL, { cache: "no-store" }); if (!response.ok) throw new Error(`main HTTP ${response.status}`); data = await response.json();
    const clusters = [...new Set(data.catalogs.map((row) => row.cluster_id))].sort(); const horizons = [...new Set(data.catalogs.map((row) => row.horizon_key))].sort((a, b) => a === "T100" ? -1 : b === "T100" ? 1 : Number(a.slice(1)) - Number(b.slice(1)));
    options("#clusterFilter", clusters); options("#horizonFilter", horizons); $("#horizonFilter").value = horizons.includes("S30") ? "S30" : horizons[0];
    renderSummary(); renderEntryAnalysis(); renderFeatures(); wire(); await loadEventCatalog();
  } catch (error) { $("#eventGrid").innerHTML = `<div class="error">데이터를 불러오지 못했습니다. ${esc(error.message)}</div>`; $("#resultSummary").textContent = "데이터 오류"; }
}

init();
