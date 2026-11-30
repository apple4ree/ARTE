(function () {
  "use strict";
  const data = window.QUANT_DATA;
  let selectedRange = "all";
  let selectedTrade = data.trades[0];
  let selectedFilter = "all";

  document.getElementById("algorithm-description").textContent = data.algorithm.description;
  document.getElementById("algorithm-hypothesis").textContent = data.algorithm.hypothesis;
  document.getElementById("caveat").textContent = data.methodology.caveat;

  const rules = document.getElementById("rules-list");
  data.algorithm.rules.forEach((rule) => { const item = document.createElement("li"); item.textContent = rule; rules.appendChild(item); });
  const parameters = document.getElementById("parameter-list");
  data.algorithm.parameters.forEach(([name, value]) => { const row = document.createElement("div"); row.innerHTML = `<dt>${name}</dt><dd>${value}</dd>`; parameters.appendChild(row); });

  const statistics = [
    ["Gross PnL", "$713,540"], ["Fees", "−$38,210"], ["Slippage", "−$27,010"], ["Sortino", "2.67"], ["Calmar", "1.78"], ["Volatility", "8.3%"],
    ["Avg win", "+0.94%"], ["Avg loss", "−0.78%"], ["Expectancy", "+0.23R"], ["Avg holding", "2h 18m"], ["Max loss streak", "6"], ["Turnover", "7.4×"],
    ["Exposure", "38.2%"], ["Fill rate", "96.8%"], ["Excess return", "+36.4%"], ["SPY correlation", "0.41"], ["Trades", "241"], ["OOS window", "6 months"]
  ];
  document.getElementById("stat-grid").innerHTML = statistics.map(([label, value]) => `<article><span>${label}</span><strong>${value}</strong></article>`).join("");

  function renderPerformance() {
    QuantCharts.equity(document.getElementById("equity-chart"), { range: selectedRange, series: ["net", "gross", "benchmark"], height: 350 });
    QuantCharts.drawdown(document.getElementById("drawdown-chart"), { range: selectedRange, height: 155 });
  }
  QuantCharts.heatmap(document.getElementById("heatmap-chart"));

  document.getElementById("range-buttons").addEventListener("click", (event) => {
    const button = event.target.closest("button[data-range]");
    if (!button) return;
    selectedRange = button.dataset.range;
    document.querySelectorAll("#range-buttons button").forEach((item) => item.classList.toggle("selected", item === button));
    renderPerformance();
  });

  function renderTradeList() {
    const visible = data.trades.filter((trade) => selectedFilter === "all" || trade.result === selectedFilter);
    if (!visible.some((trade) => trade.id === selectedTrade.id)) selectedTrade = visible[0];
    document.getElementById("trade-list").innerHTML = visible.map((trade) => `<button class="cf-trade-button${trade.id === selectedTrade.id ? " selected" : ""}" type="button" data-trade="${trade.id}"><span>${trade.date} · ${trade.id}</span><strong>${trade.symbol} ${trade.side}</strong><em class="${trade.pnl < 0 ? "loss" : ""}">${trade.pnl > 0 ? "+" : "−"}$${Math.abs(trade.pnl).toLocaleString("en-US")}</em></button>`).join("");
    renderTradeDetail();
  }

  function renderTradeDetail() {
    const trade = selectedTrade;
    document.getElementById("trade-id").textContent = `${trade.date} · ${trade.id}`;
    document.getElementById("trade-symbol").textContent = trade.symbol;
    document.getElementById("trade-side").textContent = trade.side;
    document.getElementById("trade-pnl").textContent = `${trade.pnl >= 0 ? "+" : "−"}$${Math.abs(trade.pnl).toLocaleString("en-US")}`;
    document.getElementById("trade-return").textContent = `${trade.returnPct >= 0 ? "+" : ""}${trade.returnPct.toFixed(2)}%`;
    document.getElementById("trade-note").textContent = trade.note;
    const pnlNode = document.getElementById("trade-pnl");
    pnlNode.style.color = trade.pnl >= 0 ? "var(--cf-green)" : "#cf5650";
    QuantCharts.candles(document.getElementById("candle-chart"), trade, { height: 365 });
  }

  document.getElementById("trade-list").addEventListener("click", (event) => {
    const button = event.target.closest("button[data-trade]");
    if (!button) return;
    selectedTrade = data.trades.find((trade) => trade.id === button.dataset.trade);
    renderTradeList();
  });

  document.getElementById("trade-filter").addEventListener("click", (event) => {
    const button = event.target.closest("button[data-filter]");
    if (!button) return;
    selectedFilter = button.dataset.filter;
    document.querySelectorAll("#trade-filter button").forEach((item) => item.classList.toggle("selected", item === button));
    renderTradeList();
  });

  document.getElementById("theme-toggle").addEventListener("click", () => {
    const root = document.documentElement;
    root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
  });

  renderPerformance();
  renderTradeList();
})();
