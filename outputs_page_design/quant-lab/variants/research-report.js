(function () {
  "use strict";
  const data = window.QUANT_DATA;
  document.getElementById("rr-description").textContent = data.algorithm.description;
  document.getElementById("rr-hypothesis").textContent = data.algorithm.hypothesis;
  document.getElementById("rr-caveat").textContent = data.methodology.caveat;
  document.getElementById("rr-rules").innerHTML = data.algorithm.rules.map((rule) => `<li>${rule}</li>`).join("");
  const roles = ["Observation window", "Signal decay", "Candidate threshold", "Position sizing", "Portfolio constraint", "Execution cost"];
  document.getElementById("rr-parameters").innerHTML = data.algorithm.parameters.map(([name,value],index) => `<tr><td>${name}</td><td>${value}</td><td>${roles[index]}</td></tr>`).join("");
  const stats = [["Net PnL","$648,320","Gross PnL","$713,540"],["Fees","−$38,210","Slippage","−$27,010"],["CAGR","21.1%","Volatility","8.3%"],["Sharpe","1.77","Sortino","2.67"],["Calmar","1.78","Maximum drawdown","−11.86%"],["Win rate","58.5%","Profit factor","1.68"],["Average win","+0.94%","Average loss","−0.78%"],["Expectancy","+0.23R","Average holding","2h 18m"],["Max loss streak","6","Turnover","7.4×"],["Market exposure","38.2%","Fill rate","96.8%"],["Excess return","+36.4%","SPY correlation","0.41"],["Total trades","241","OOS window","6 months"]];
  document.getElementById("rr-stats").innerHTML = stats.map((row) => `<tr>${row.map((value) => `<td>${value}</td>`).join("")}</tr>`).join("");
  QuantCharts.equity(document.getElementById("rr-equity"), {series:["net","gross","benchmark"],height:330,fill:false});
  QuantCharts.drawdown(document.getElementById("rr-drawdown"), {height:150});
  QuantCharts.heatmap(document.getElementById("rr-heatmap"));
  QuantCharts.candles(document.getElementById("rr-candles"), data.trades[0], {height:370});
})();
