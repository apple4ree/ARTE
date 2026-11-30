"use strict";

const DATA_URL = document.body.dataset.catalog || "core3-oos-trade-ledger.json";
const PAGE_SIZE = 12;
const integer = new Intl.NumberFormat("ko-KR");
const oneDecimal = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 1, minimumFractionDigits: 1 });
const priceFormat = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 2 });
const windowCache = new Map();

let catalog = null;
let filteredTrades = [];
let currentPage = 1;

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function signed(value, digits = 1) {
  const number = Number(value);
  if (!Number.isFinite(number)) return "—";
  const formatted = digits === 1 ? oneDecimal.format(Math.abs(number)) : integer.format(Math.abs(number));
  return `${number > 0 ? "+" : number < 0 ? "−" : ""}${formatted}`;
}

function number(value, digits = 1) {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? (digits ? oneDecimal.format(parsed) : integer.format(parsed)) : "—";
}

function netClass(value) {
  return Number(value) > 0 ? "positive" : Number(value) < 0 ? "negative" : "flat";
}

function shortHash(value) {
  return String(value || "—").slice(0, 8);
}

function windowLabel(value) {
  return catalog?.display?.window_unit === "arity" ? `${value}조건` : `w${value}`;
}

function packageLabel(row) {
  return `${row.run_key} · ${row.cluster_key} ${windowLabel(row.window)} · ${shortHash(row.content_hash)}`;
}

function median(values) {
  const sorted = values.map(Number).filter(Number.isFinite).sort((a, b) => a - b);
  if (!sorted.length) return NaN;
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}

function appendOptions(selector, values, label = (value) => value) {
  document.querySelector(selector).insertAdjacentHTML("beforeend", values.map((value) =>
    `<option value="${esc(value)}">${esc(label(value))}</option>`
  ).join(""));
}

function selectedUpstreamFilters() {
  return {
    cluster: document.querySelector("#clusterFilter").value,
    window: document.querySelector("#windowFilter").value,
    packageVerdict: document.querySelector("#packageVerdictFilter").value,
  };
}

function matchesUpstreamPackageFilters(row, { cluster, window, packageVerdict }) {
  return (!cluster || row.cluster_key === cluster) &&
    (!window || String(row.window) === window) &&
    (!packageVerdict || row.package_verdict === packageVerdict);
}

function refreshPackageFilter() {
  const select = document.querySelector("#packageFilter");
  const previouslySelected = select.value;
  const packages = catalog.packages
    .filter((row) => matchesUpstreamPackageFilters(row, selectedUpstreamFilters()))
    .sort((a, b) => packageLabel(a).localeCompare(packageLabel(b)));
  const defaultLabel = packages.length
    ? `전체 ${integer.format(packages.length)}개 알고리즘`
    : "조건에 맞는 알고리즘 없음";
  select.innerHTML = `<option value="">${defaultLabel}</option>${packages.map((row) =>
    `<option value="${esc(row.package_uid)}">${esc(packageLabel(row))}</option>`
  ).join("")}`;
  select.disabled = packages.length === 0;
  if (packages.some((row) => row.package_uid === previouslySelected)) select.value = previouslySelected;
}

function fillFilters() {
  const trades = catalog.trades;
  appendOptions("#clusterFilter", [...new Set(trades.map((row) => row.cluster_key))].sort(), (key) => {
    const row = trades.find((trade) => trade.cluster_key === key);
    return `${key} · ${row.cluster_label}`;
  });
  appendOptions("#windowFilter", [...new Set(trades.map((row) => row.window))].sort((a, b) => Number(a) - Number(b)), windowLabel);
  appendOptions("#symbolFilter", [...new Set(trades.map((row) => row.symbol))].sort());
  appendOptions("#dateFilter", [...new Set(trades.map((row) => row.date))].sort());
  refreshPackageFilter();
}

function renderSummary() {
  const scope = catalog.scope;
  const net = scope.sum_queue_net_bps;
  const populationLabel = scope.trade_population_label || "체결";
  const restrictedOutcome = scope.outcome_only || "";
  const allFilled = Number(scope.all_filled_trade_observations ?? scope.filled_trade_observations);
  const cardCount = Number(scope.filled_trade_observations);
  document.querySelector("#heroCount").innerHTML = `
    <span>${esc(populationLabel.toUpperCase())} ALGORITHM-TRADE ROWS</span>
    <strong>${integer.format(cardCount)}</strong>
    <small>${integer.format(scope.package_observations)}개 동결 알고리즘 · ${integer.format(scope.distinct_signal_observations)}개 원시 신호</small>`;
  document.querySelector("#summaryMetrics").innerHTML = `
    <article><span>완료 알고리즘</span><strong>${integer.format(scope.package_observations)}개</strong><small>양수 ${integer.format(scope.profitable_package_observations)} · 비양수 ${integer.format(scope.non_positive_package_observations)}</small></article>
    <article><span>${restrictedOutcome ? "전체 시도 → 전체 체결" : "전체 시도 → 체결"}</span><strong>${integer.format(scope.attempts)} → ${integer.format(allFilled)}</strong><small>체결률 ${oneDecimal.format(scope.fill_rate * 100)}% · 미체결 ${integer.format(scope.unfilled_attempts)}</small></article>
    <article><span>${restrictedOutcome ? "시각화 손실 / 전체 체결" : "체결 양수 / 음수"}</span><strong>${restrictedOutcome ? `${integer.format(cardCount)} / ${integer.format(allFilled)}` : `${integer.format(scope.filled_profit_observations)} / ${integer.format(scope.filled_loss_observations)}`}</strong><small>${restrictedOutcome ? "이 페이지는 음수 queue net만 카드로 표시" : `0 bps 체결 ${integer.format(scope.filled_flat_observations)}건`}</small></article>
    <article><span>알고리즘 관측 행 합계</span><strong class="${netClass(net)}">${signed(net)} bps</strong><small>의존된 관측의 기술적 합계 · 포트폴리오 수익률 아님</small></article>`;
}

function selectedPackage() {
  const packageUid = document.querySelector("#packageFilter").value;
  return packageUid ? catalog.packages.find((row) => row.package_uid === packageUid) : null;
}

function renderPackageDetail() {
  const packageRow = selectedPackage();
  const root = document.querySelector("#packageDetail");
  if (!packageRow) {
    root.hidden = true;
    root.innerHTML = "";
    return;
  }
  const packageLabelKo = packageRow.package_verdict === "PROFITABLE" ? "양수 알고리즘" : "비양수 알고리즘";
  root.hidden = false;
  root.innerHTML = `
    <header><div><span>${packageLabelKo} · ${esc(packageRow.run_key)} · ${esc(windowLabel(packageRow.window))}</span><code>${esc(packageRow.spec_id)}</code></div><code>${esc(packageRow.content_hash)}<br>OOS ${esc(packageRow.oos_dates.join(", "))}</code></header>
    <div class="package-kpis"><span>시도/체결 <b>${integer.format(packageRow.attempts)} / ${integer.format(packageRow.fills)}</b></span><span>체결률 <b>${oneDecimal.format(packageRow.fill_rate * 100)}%</b></span><span>미체결 <b>${integer.format(packageRow.unfilled_attempts)}</b></span><span>총 net <b class="${netClass(packageRow.sum_queue_net_bps)}">${signed(packageRow.sum_queue_net_bps)} bps</b></span><span>시도당 <b class="${netClass(packageRow.mean_queue_net_bps_per_attempt)}">${signed(packageRow.mean_queue_net_bps_per_attempt)} bps</b></span></div>`;
}

function sortTrades(trades, order) {
  return [...trades].sort((a, b) => {
    if (order === "netDesc") return Number(b.stored_net_bps) - Number(a.stored_net_bps);
    if (order === "netAsc") return Number(a.stored_net_bps) - Number(b.stored_net_bps);
    if (order === "recovery") return Number(b.post_entry_max_bid_bps) - Number(a.post_entry_max_bid_bps);
    return `${a.date}-${a.fill_time}-${a.symbol}-${a.package_uid}-${a.signal_i}`
      .localeCompare(`${b.date}-${b.fill_time}-${b.symbol}-${b.package_uid}-${b.signal_i}`);
  });
}

function applyFilters(resetPage = true, scrollToSection = true) {
  const cluster = document.querySelector("#clusterFilter").value;
  const window = document.querySelector("#windowFilter").value;
  const packageVerdict = document.querySelector("#packageVerdictFilter").value;
  const outcome = document.querySelector("#outcomeFilter").value;
  const packageUid = document.querySelector("#packageFilter").value;
  const symbol = document.querySelector("#symbolFilter").value;
  const date = document.querySelector("#dateFilter").value;
  const order = document.querySelector("#sortOrder").value;
  filteredTrades = sortTrades(catalog.trades.filter((trade) =>
    (!cluster || trade.cluster_key === cluster) &&
    (!window || String(trade.window) === window) &&
    (!packageVerdict || trade.package_verdict === packageVerdict) &&
    (!outcome || trade.outcome === outcome) &&
    (!packageUid || trade.package_uid === packageUid) &&
    (!symbol || trade.symbol === symbol) &&
    (!date || trade.date === date)
  ), order);
  if (resetPage) currentPage = 1;
  renderPackageDetail();
  renderFilteredMetrics();
  renderPage(scrollToSection);
}

function renderFilteredMetrics() {
  const rows = filteredTrades;
  const restrictedOutcome = catalog.scope.outcome_only || "";
  const populationLabel = catalog.scope.trade_population_label || "체결";
  const totalNet = rows.reduce((sum, row) => sum + Number(row.stored_net_bps), 0);
  const netMean = rows.length ? totalNet / rows.length : NaN;
  const signals = new Set(rows.map((row) => row.signal_key)).size;
  document.querySelector("#filteredMetrics").innerHTML = `
    <article><span>표시 ${esc(populationLabel)} 카드</span><strong>${integer.format(rows.length)}건</strong><small>${integer.format(new Set(rows.map((row) => row.package_uid)).size)}개 알고리즘 · ${integer.format(signals)}개 신호</small></article>
    <article><span>표시 카드 net 합</span><strong class="${netClass(totalNet)}">${signed(totalNet)} bps</strong><small>중복·겹침 가능 관측치의 기술적 합계</small></article>
    <article><span>카드당 평균 / 중앙</span><strong class="${netClass(netMean)}">${signed(netMean)} / ${signed(median(rows.map((row) => row.stored_net_bps)))} bps</strong><small>저장 queue net</small></article>
    <article><span>${restrictedOutcome ? "손실 카드 / 중복 신호" : "양수 / 음수 체결"}</span><strong>${restrictedOutcome ? `${integer.format(rows.length)} / ${integer.format(Math.max(0, rows.length - signals))}` : `${integer.format(rows.filter((row) => row.outcome === "PROFIT").length)} / ${integer.format(rows.filter((row) => row.outcome === "LOSS").length)}`}</strong><small>${restrictedOutcome ? "같은 원시 신호가 서로 다른 고정 알고리즘에 반복될 수 있음" : `0 bps ${integer.format(rows.filter((row) => row.outcome === "FLAT").length)}건`}</small></article>`;
}

function linePath(points, x, y, key) {
  return points.map((point, index) =>
    `${index ? "L" : "M"}${x(Number(point.seconds_after_entry)).toFixed(2)},${y(Number(point[key])).toFixed(2)}`
  ).join(" ");
}

function priceChart(windowPayload, trade) {
  const points = windowPayload.window.points;
  const width = 900;
  const height = 310;
  const pad = { left: 58, right: 20, top: 28, bottom: 40 };
  const minSeconds = Math.min(...points.map((point) => Number(point.seconds_after_entry)), 0);
  const maxSeconds = Math.max(...points.map((point) => Number(point.seconds_after_entry)), 1);
  const timeSpan = Math.max(maxSeconds - minSeconds, 1);
  const prices = points.flatMap((point) => [Number(point.bid), Number(point.ask)]);
  prices.push(Number(trade.exit_price), Number(trade.entry_price));
  let minPrice = Math.min(...prices);
  let maxPrice = Math.max(...prices);
  const margin = Math.max((maxPrice - minPrice) * .08, maxPrice * .00015, .01);
  minPrice -= margin;
  maxPrice += margin;
  const plotWidth = width - pad.left - pad.right;
  const plotHeight = height - pad.top - pad.bottom;
  const x = (value) => pad.left + (Number(value) - minSeconds) / timeSpan * plotWidth;
  const y = (value) => pad.top + (maxPrice - Number(value)) / (maxPrice - minPrice) * plotHeight;
  const exitSeconds = Math.max(0, Math.min(maxSeconds, Number(trade.hold_seconds)));
  const exitX = x(exitSeconds);
  const exitOnRight = exitX > width * .72;
  const yTicks = Array.from({ length: 5 }, (_, index) => minPrice + (maxPrice - minPrice) * index / 4);
  const xTicks = Array.from({ length: 5 }, (_, index) => minSeconds + timeSpan * index / 4);
  return `
    <svg viewBox="0 0 ${width} ${height}" role="img" aria-label="${esc(trade.symbol)} ${esc(trade.date)} 진입 이후 BID ASK 가격 경로">
      ${yTicks.map((value) => `<line class="chart-grid" x1="${pad.left}" y1="${y(value)}" x2="${width - pad.right}" y2="${y(value)}"></line><text class="chart-label" x="${pad.left - 9}" y="${y(value) + 3}" text-anchor="end">${priceFormat.format(value)}</text>`).join("")}
      ${xTicks.map((value) => `<line class="chart-grid" x1="${x(value)}" y1="${pad.top}" x2="${x(value)}" y2="${height - pad.bottom}"></line><text class="chart-label" x="${x(value)}" y="${height - 16}" text-anchor="middle">${Math.round(value)}초</text>`).join("")}
      <line class="chart-axis" x1="${pad.left}" y1="${height - pad.bottom}" x2="${width - pad.right}" y2="${height - pad.bottom}"></line>
      <line class="chart-entry-price" x1="${pad.left}" y1="${y(trade.entry_price)}" x2="${width - pad.right}" y2="${y(trade.entry_price)}"></line>
      <line class="chart-entry-tick" x1="${x(0)}" y1="${pad.top}" x2="${x(0)}" y2="${height - pad.bottom}"></line>
      <line class="chart-exit-tick" x1="${exitX}" y1="${pad.top}" x2="${exitX}" y2="${height - pad.bottom}"></line>
      <path class="chart-ask" d="${linePath(points, x, y, "ask")}"></path><path class="chart-bid" d="${linePath(points, x, y, "bid")}"></path>
      <circle class="chart-exit-dot" cx="${exitX}" cy="${y(trade.exit_price)}" r="6"></circle>
      <text class="chart-label entry" x="${x(0) + 7}" y="${pad.top + 12}">queue 체결 ${esc(trade.fill_time)}</text>
      <text class="chart-label exit" x="${exitX + (exitOnRight ? -7 : 7)}" y="${pad.top + 29}" text-anchor="${exitOnRight ? "end" : "start"}">청산 ${esc(trade.exit_time)} · ${esc(String(trade.exit_mode).toUpperCase())}</text>
      <text class="chart-label" x="${width - pad.right}" y="${pad.top + 12}" text-anchor="end">끝 ${esc(trade.window_end_time)}</text>
    </svg>`;
}

function tradeCard(trade) {
  const profitablePackage = trade.package_verdict === "PROFITABLE";
  const verdict = profitablePackage ? "양수 알고리즘" : "비양수 알고리즘";
  return `
    <article class="loss-trade-card" data-trade-id="${esc(trade.trade_id)}">
      <header><div class="trade-title"><span class="core3-verdict ${profitablePackage ? "profitable" : ""}">${esc(trade.run_key)} · ${esc(trade.cluster_key)} ${esc(windowLabel(trade.window))} · ${verdict} · ${esc(shortHash(trade.content_hash))}</span><strong>${esc(trade.symbol)} · 진입 ${esc(trade.fill_time)}</strong></div><div class="trade-loss ${netClass(trade.stored_net_bps)}"><b>${signed(trade.stored_net_bps)} bps</b><small>저장 queue net</small></div></header>
      <div class="core3-rule">${esc(trade.spec_id)}</div>
      <div class="trade-chart"><div class="chart-loader">가격 경로를 불러오는 중…</div></div>
      <div class="trade-meta"><div><span>신호 → queue 체결</span><b>${esc(trade.signal_time)} → ${esc(trade.fill_time)}</b></div><div><span>청산</span><b>${esc(trade.exit_time)} · ${esc(String(trade.exit_mode).toUpperCase())}</b></div><div><span>진입 이후 BID 저점 / 고점</span><b class="compact">${signed(trade.post_entry_min_bid_bps)} / ${signed(trade.post_entry_max_bid_bps)} bps</b></div><div><span>구간 끝 BID</span><b class="${netClass(trade.post_entry_end_bid_bps)}">${signed(trade.post_entry_end_bid_bps)} bps${trade.signal_occurrences > 1 ? ` · <i class="signal-repeated">신호 ${integer.format(trade.signal_occurrences)}회</i>` : ""}</b></div></div>
    </article>`;
}

async function loadWindow(trade) {
  if (!windowCache.has(trade.window_url)) {
    windowCache.set(trade.window_url, fetch(trade.window_url, { cache: "no-store" }).then((response) => {
      if (!response.ok) throw new Error(`window HTTP ${response.status}`);
      return response.json();
    }));
  }
  const card = document.querySelector(`[data-trade-id="${CSS.escape(trade.trade_id)}"]`);
  if (!card) return;
  try {
    const windowPayload = await windowCache.get(trade.window_url);
    const currentCard = document.querySelector(`[data-trade-id="${CSS.escape(trade.trade_id)}"]`);
    if (currentCard) currentCard.querySelector(".trade-chart").innerHTML = priceChart(windowPayload, trade);
  } catch (_error) {
    card.querySelector(".trade-chart").innerHTML = '<div class="chart-loader">가격 경로를 불러오지 못했습니다.</div>';
  }
}

function renderPage(scrollToSection = false) {
  const totalPages = Math.max(1, Math.ceil(filteredTrades.length / PAGE_SIZE));
  currentPage = Math.min(currentPage, totalPages);
  const start = (currentPage - 1) * PAGE_SIZE;
  const pageTrades = filteredTrades.slice(start, start + PAGE_SIZE);
  document.querySelector("#tradeGrid").innerHTML = pageTrades.length
    ? pageTrades.map(tradeCard).join("")
    : '<div class="empty-state">선택한 조건에 해당하는 체결 거래가 없습니다.</div>';
  document.querySelector("#resultSummary").textContent = pageTrades.length
    ? `전체 ${integer.format(filteredTrades.length)}건 중 ${integer.format(start + 1)}–${integer.format(start + pageTrades.length)}건 · 카드를 넘기거나 알고리즘·종목·날짜를 다시 선택할 수 있습니다.`
    : "선택한 조건의 체결 거래가 없습니다.";
  document.querySelector("#pageStatus").textContent = `${currentPage} / ${totalPages}`;
  document.querySelector("#previousPage").disabled = currentPage <= 1;
  document.querySelector("#nextPage").disabled = currentPage >= totalPages;
  pageTrades.forEach(loadWindow);
  if (scrollToSection) window.scrollTo({ top: document.querySelector(".trade-section").offsetTop - 10, behavior: "smooth" });
}

function wireControls() {
  document.querySelector(".trade-controls").addEventListener("submit", (event) => event.preventDefault());
  ["#clusterFilter", "#windowFilter", "#packageVerdictFilter"].forEach((selector) => {
    document.querySelector(selector).addEventListener("change", () => {
      refreshPackageFilter();
      applyFilters(true);
    });
  });
  ["#packageFilter", "#outcomeFilter", "#symbolFilter", "#dateFilter", "#sortOrder"].forEach((selector) => {
    document.querySelector(selector).addEventListener("change", () => applyFilters(true));
  });
  document.querySelector("#resetFilters").addEventListener("click", () => {
    ["#packageFilter", "#clusterFilter", "#windowFilter", "#packageVerdictFilter", "#outcomeFilter", "#symbolFilter", "#dateFilter"].forEach((selector) => { document.querySelector(selector).value = ""; });
    document.querySelector("#sortOrder").value = "date";
    refreshPackageFilter();
    applyFilters(true);
  });
  document.querySelector("#previousPage").addEventListener("click", () => { if (currentPage > 1) { currentPage -= 1; renderPage(true); } });
  document.querySelector("#nextPage").addEventListener("click", () => { if (currentPage < Math.ceil(filteredTrades.length / PAGE_SIZE)) { currentPage += 1; renderPage(true); } });
}

async function init() {
  try {
    const response = await fetch(DATA_URL, { cache: "no-store" });
    if (!response.ok) throw new Error(`catalog HTTP ${response.status}`);
    catalog = await response.json();
    renderSummary();
    fillFilters();
    wireControls();
    applyFilters(false, false);
  } catch (_error) {
    document.querySelector("#tradeGrid").innerHTML = '<div class="error-state">거래 데이터를 불러오지 못했습니다.</div>';
    document.querySelector("#resultSummary").textContent = "데이터 오류";
  }
}

init();
