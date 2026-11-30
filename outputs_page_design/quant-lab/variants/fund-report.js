(function () {
  "use strict";
  const data = window.QUANT_DATA;

  document.getElementById("fr-description").textContent = data.algorithm.description;
  document.getElementById("fr-hypothesis").textContent = data.algorithm.hypothesis;
  document.getElementById("fr-caveat").textContent = data.methodology.caveat;
  document.getElementById("fr-rules").innerHTML = data.algorithm.rules.map((rule) => `<li>${rule}</li>`).join("");
  document.getElementById("fr-params").innerHTML = data.algorithm.parameters.map(([key, value]) => `<div><dt>${key}</dt><dd>${value}</dd></div>`).join("");

  const statistics = [
    ["Sortino", "2.67"],
    ["Calmar", "1.78"],
    ["Volatility", "8.3%"],
    ["Profit factor", "1.68"],
    ["Win rate", "58.5%"],
    ["Average win", "+0.94%"],
    ["Average loss", "−0.78%"],
    ["Expectancy", "+0.23R"],
    ["Average holding", "2h 18m"],
    ["Max loss streak", "6"],
    ["Turnover", "7.4×"],
    ["Fill rate", "96.8%"],
    ["Excess return", "+36.4%"],
    ["SPY correlation", "0.41"],
    ["Total trades", "241"]
  ];

  document.getElementById("fr-stats").innerHTML = statistics.map(([key, value]) => `<div class="fr-stat-row"><span>${key}</span><b>${value}</b></div>`).join("");
  QuantCharts.equity(document.getElementById("fr-equity"), { series: ["net", "gross", "benchmark"], height: 340, fill: false });
  QuantCharts.drawdown(document.getElementById("fr-drawdown"), { height: 160 });
  QuantCharts.heatmap(document.getElementById("fr-heatmap"));
  QuantCharts.candles(document.getElementById("fr-candles"), data.trades[0], { height: 360 });
})();
