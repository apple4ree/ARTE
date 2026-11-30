"use strict";

const OUTCOME = document.body.dataset.outcome === "profit" ? "profit" : "loss";
const IS_PROFIT = OUTCOME === "profit";
const DATA_URL = document.body.dataset.catalog ||
  (IS_PROFIT ? "profile38-entry-profit-trades.json" : "profile38-entry-loss-trades.json");
const OUTCOME_KO = IS_PROFIT ? "수익" : "손해";
const OUTCOME_FILL_LABEL = IS_PROFIT ? "양수" : "음수";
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

function median(values) {
  const sorted = values.map(Number).filter(Number.isFinite).sort((a, b) => a - b);
  if (!sorted.length) return NaN;
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}

function fillFilters() {
  const symbols = [...new Set(catalog.trades.map((trade) => trade.symbol))].sort();
  const dates = [...new Set(catalog.trades.map((trade) => trade.date))].sort();
  document.querySelector("#symbolFilter").insertAdjacentHTML(
    "beforeend",
    symbols.map((symbol) => `<option value="${esc(symbol)}">${esc(symbol)}</option>`).join("")
  );
  document.querySelector("#dateFilter").insertAdjacentHTML(
    "beforeend",
    dates.map((date) => `<option value="${esc(date)}">${esc(date)}</option>`).join("")
  );
}

function renderSummary() {
  const trades = catalog.trades;
  const mean = trades.reduce((sum, trade) => sum + Number(trade.stored_net_bps), 0) / trades.length;
  const med = median(trades.map((trade) => trade.stored_net_bps));
  const symbols = new Set(trades.map((trade) => trade.symbol)).size;
  const dates = new Set(trades.map((trade) => trade.date)).size;
  document.querySelector("#heroCount").innerHTML = `
    <span>${IS_PROFIT ? "PROFIT" : "LOSS"} FILLS</span>
    <strong>${integer.format(catalog[`${OUTCOME}_trade_count`])}</strong>
    <small>${dates}개 OOS 날짜 · ${symbols}개 종목</small>`;
  document.querySelector("#summaryMetrics").innerHTML = `
    <article><span>${OUTCOME_KO} 거래</span><strong>${integer.format(trades.length)}건</strong><small>대표 패키지의 ${OUTCOME_FILL_LABEL} 체결</small></article>
    <article><span>평균 저장 손익</span><strong>${signed(mean)} bps</strong><small>거래별 queue net</small></article>
    <article><span>중앙 저장 손익</span><strong>${signed(med)} bps</strong><small>거래별 queue net 중앙값</small></article>
    <article><span>표시 구간</span><strong>${integer.format(catalog.window_contract.max_hold_ticks)}틱</strong><small>최대 ${integer.format(catalog.window_contract.max_hold_seconds)}초</small></article>`;
  document.querySelector("#algorithmId").textContent = catalog.algorithm_id;
}

function sortTrades(trades, order) {
  return [...trades].sort((a, b) => {
    if (order === "date") {
      return `${a.date}-${a.fill_time}-${a.symbol}`.localeCompare(`${b.date}-${b.fill_time}-${b.symbol}`);
    }
    if (order === "symbol") {
      return `${a.symbol}-${a.date}-${a.fill_time}`.localeCompare(`${b.symbol}-${b.date}-${b.fill_time}`);
    }
    if (order === "recovery") {
      return Number(b.post_entry_max_bid_bps) - Number(a.post_entry_max_bid_bps);
    }
    return IS_PROFIT
      ? Number(b.stored_net_bps) - Number(a.stored_net_bps)
      : Number(a.stored_net_bps) - Number(b.stored_net_bps);
  });
}

function applyFilters(resetPage = true, scrollToSection = true) {
  const symbol = document.querySelector("#symbolFilter").value;
  const date = document.querySelector("#dateFilter").value;
  const order = document.querySelector("#sortOrder").value;
  filteredTrades = sortTrades(
    catalog.trades.filter((trade) =>
      (!symbol || trade.symbol === symbol) &&
      (!date || trade.date === date)
    ),
    order
  );
  if (resetPage) currentPage = 1;
  renderPage(scrollToSection);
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
  prices.push(Number(trade.exit_price));
  let minPrice = Math.min(...prices, Number(trade.entry_price));
  let maxPrice = Math.max(...prices, Number(trade.entry_price));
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
  const xTicks = Array.from(
    { length: 5 },
    (_, index) => minSeconds + timeSpan * index / 4
  );
  const startLabel = trade.fill_time;
  const endLabel = trade.window_end_time;
  return `
    <svg viewBox="0 0 ${width} ${height}" role="img" aria-label="${esc(trade.symbol)} ${esc(trade.date)} 진입 이후 BID ASK 가격 경로">
      ${yTicks.map((value) => `
        <line class="chart-grid" x1="${pad.left}" y1="${y(value)}" x2="${width - pad.right}" y2="${y(value)}"></line>
        <text class="chart-label" x="${pad.left - 9}" y="${y(value) + 3}" text-anchor="end">${priceFormat.format(value)}</text>`).join("")}
      ${xTicks.map((value) => `
        <line class="chart-grid" x1="${x(value)}" y1="${pad.top}" x2="${x(value)}" y2="${height - pad.bottom}"></line>
        <text class="chart-label" x="${x(value)}" y="${height - 16}" text-anchor="middle">${Math.round(value)}초</text>`).join("")}
      <line class="chart-axis" x1="${pad.left}" y1="${height - pad.bottom}" x2="${width - pad.right}" y2="${height - pad.bottom}"></line>
      <line class="chart-entry-price" x1="${pad.left}" y1="${y(trade.entry_price)}" x2="${width - pad.right}" y2="${y(trade.entry_price)}"></line>
      <line class="chart-entry-tick" x1="${x(0)}" y1="${pad.top}" x2="${x(0)}" y2="${height - pad.bottom}"></line>
      <line class="chart-exit-tick" x1="${exitX}" y1="${pad.top}" x2="${exitX}" y2="${height - pad.bottom}"></line>
      <path class="chart-ask" d="${linePath(points, x, y, "ask")}"></path>
      <path class="chart-bid" d="${linePath(points, x, y, "bid")}"></path>
      <circle class="chart-exit-dot" cx="${exitX}" cy="${y(trade.exit_price)}" r="6"></circle>
      <text class="chart-label entry" x="${x(0) + 7}" y="${pad.top + 12}">진입 체결 ${esc(startLabel)}</text>
      <text class="chart-label exit" x="${exitX + (exitOnRight ? -7 : 7)}" y="${pad.top + 29}" text-anchor="${exitOnRight ? "end" : "start"}">청산 ${esc(trade.exit_time)} · ${esc(String(trade.exit_mode).toUpperCase())}</text>
      <text class="chart-label" x="${width - pad.right}" y="${pad.top + 12}" text-anchor="end">끝 ${esc(endLabel)}</text>
    </svg>`;
}

function tradeCard(trade) {
  return `
    <article class="loss-trade-card" data-trade-id="${esc(trade.trade_id)}">
      <header>
        <div class="trade-title">
          <span>${IS_PROFIT ? "PROFIT" : "LOSS"} #${integer.format(trade.rank)} · ${esc(trade.date)}</span>
          <strong>${esc(trade.symbol)} · 진입 ${esc(trade.fill_time)}</strong>
        </div>
        <div class="trade-loss">
          <b>${signed(trade.stored_net_bps)} bps</b>
          <small>저장 손익</small>
        </div>
      </header>
      <div class="trade-chart"><div class="chart-loader">가격 경로를 불러오는 중…</div></div>
      <div class="trade-meta">
        <div><span>신호 → 체결</span><b>${esc(trade.signal_time)} → ${esc(trade.fill_time)}</b></div>
        <div><span>진입 이후 최저 BID</span><b class="negative">${signed(trade.post_entry_min_bid_bps)} bps</b></div>
        <div><span>진입 이후 최고 BID</span><b class="${Number(trade.post_entry_max_bid_bps) >= 0 ? "positive" : "negative"}">${signed(trade.post_entry_max_bid_bps)} bps</b></div>
        <div><span>구간 끝 BID</span><b class="${Number(trade.post_entry_end_bid_bps) >= 0 ? "positive" : "negative"}">${signed(trade.post_entry_end_bid_bps)} bps</b></div>
      </div>
    </article>`;
}

async function loadWindow(trade) {
  if (!windowCache.has(trade.window_url)) {
    windowCache.set(trade.window_url, fetch(trade.window_url).then((response) => {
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
  } catch (error) {
    card.querySelector(".trade-chart").innerHTML = `<div class="chart-loader">가격 경로를 불러오지 못했습니다.</div>`;
  }
}

function renderPage(scrollToSection = false) {
  const totalPages = Math.max(1, Math.ceil(filteredTrades.length / PAGE_SIZE));
  currentPage = Math.min(currentPage, totalPages);
  const start = (currentPage - 1) * PAGE_SIZE;
  const pageTrades = filteredTrades.slice(start, start + PAGE_SIZE);
  const root = document.querySelector("#tradeGrid");
  root.innerHTML = pageTrades.length
    ? pageTrades.map(tradeCard).join("")
    : `<div class="empty-state">선택한 조건에 해당하는 ${OUTCOME_KO} 거래가 없습니다.</div>`;
  document.querySelector("#resultSummary").textContent = filteredTrades.length
    ? `전체 ${integer.format(filteredTrades.length)}건 중 ${integer.format(start + 1)}–${integer.format(start + pageTrades.length)}건`
    : "0건";
  document.querySelector("#pageStatus").textContent = `${currentPage} / ${totalPages}`;
  document.querySelector("#previousPage").disabled = currentPage <= 1;
  document.querySelector("#nextPage").disabled = currentPage >= totalPages;
  pageTrades.forEach(loadWindow);
  if (scrollToSection) {
    window.scrollTo({ top: document.querySelector(".trade-section").offsetTop - 10, behavior: "smooth" });
  }
}

function wireControls() {
  ["#symbolFilter", "#dateFilter", "#sortOrder"].forEach((selector) => {
    document.querySelector(selector).addEventListener("change", () => applyFilters(true));
  });
  document.querySelector("#resetFilters").addEventListener("click", () => {
    document.querySelector("#symbolFilter").value = "";
    document.querySelector("#dateFilter").value = "";
    document.querySelector("#sortOrder").value = OUTCOME;
    applyFilters(true);
  });
  document.querySelector("#previousPage").addEventListener("click", () => {
    if (currentPage > 1) {
      currentPage -= 1;
      renderPage(true);
    }
  });
  document.querySelector("#nextPage").addEventListener("click", () => {
    if (currentPage * PAGE_SIZE < filteredTrades.length) {
      currentPage += 1;
      renderPage(true);
    }
  });
}

async function init() {
  try {
    const response = await fetch(DATA_URL);
    if (!response.ok) throw new Error(`catalog HTTP ${response.status}`);
    catalog = await response.json();
    renderSummary();
    fillFilters();
    wireControls();
    applyFilters(false, false);
  } catch (error) {
    document.querySelector("#tradeGrid").innerHTML =
      `<div class="error-state">${OUTCOME_KO} 거래 데이터를 불러오지 못했습니다.</div>`;
    document.querySelector("#resultSummary").textContent = "데이터 오류";
  }
}

init();
