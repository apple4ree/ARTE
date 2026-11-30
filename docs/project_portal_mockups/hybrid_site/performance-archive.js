(() => {
  "use strict";

  const DATA_URL = "performance-index.json?v=20260907-allstock-v1";
  const MARKET_REGIME_URL = "market-regime-labels.json?v=20260824-v1";
  let algorithms = [];
  let marketRegimes = {};

  const $ = (selector) => document.querySelector(selector);
  const formatNumber = (value, digits = 0) => new Intl.NumberFormat("ko-KR", {
    minimumFractionDigits: digits, maximumFractionDigits: digits,
  }).format(Number(value || 0));
  const formatBps = (value) => {
    const number = Number(value || 0);
    return `${number >= 0 ? "+" : ""}${formatNumber(number, 2)} bps`;
  };
  const formatDate = (value) => {
    const text = String(value || "");
    return /^\d{8}$/.test(text) ? `${text.slice(0, 4)}.${text.slice(4, 6)}.${text.slice(6, 8)}` : text;
  };
  const regimeLabel = (trend) => ({ UP: "상승", DOWN: "하락", SIDEWAYS: "횡보" })[trend] || "";
  const dateTagHtml = (value) => {
    const trend = marketRegimes[String(value)] || "";
    const suffix = trend ? ` ${regimeLabel(trend)}` : "";
    return `<span class="pa-regime-date${trend ? ` is-${trend.toLowerCase()}` : ""}">${formatDate(value)}${suffix}</span>`;
  };
  const algorithmNet = (algorithm) => Number(algorithm.profit_check?.sum_queue_net_bps || 0);
  const stageNet = (algorithm, stage) => {
    const stored = algorithm.stage_metrics?.[stage]?.net_bps;
    if (stored != null) return Number(stored);
    if (stage === "oos" && (algorithm.oos_dates || []).length) {
      const value = algorithm.evaluation_summary?.ledger?.net_bps ?? algorithm.profit_check?.sum_queue_net_bps;
      return value == null ? null : Number(value);
    }
    return null;
  };
  const netClass = (value) => value == null ? "is-empty" : value > 0 ? "positive" : value < 0 ? "negative" : "neutral";
  const stageNetHtml = (value) => `<strong class="pa-stage-net ${netClass(value)}">${value == null ? "-" : formatBps(value)}</strong>`;
  const winRateHtml = (algorithm) => {
    const oos = algorithm.stage_win_rates?.oos;
    const rate = oos?.rate;
    if (rate == null) return `<span class="pa-trades">-</span>`;
    const tip = `OOS ${formatNumber(rate * 100, 1)}% (${formatNumber(oos.wins)}/${formatNumber(oos.trades)})`;
    return `<strong class="pa-winrate ${rate >= 0.5 ? "positive" : ""}" title="${tip}">${formatNumber(rate * 100, 1)}%</strong>`;
  };
  const sourceGroup = (algorithm) => String(algorithm.family_id || algorithm.group_id || "미분류");
  const flattenAlgorithms = (data) => data.hierarchy.flatMap((group) =>
    group.windows.flatMap((window) => window.algorithms.map((algorithm) => ({ ...algorithm, group, window }))));
  const detailUrl = (algorithm) => `performance-detail.html?algorithm=${encodeURIComponent(algorithm.algorithm_id)}#ledger`;
  const executionDate = (algorithm) => algorithm.evaluation_completed_at || algorithm.evaluation_started_at || algorithm.experiment_date || "";
  const executionTime = (algorithm) => {
    const value = Date.parse(executionDate(algorithm));
    return Number.isNaN(value) ? 0 : value;
  };
  const formatExecutionDate = (algorithm) => {
    const value = String(executionDate(algorithm));
    return /^\d{8}$/.test(value) ? formatDate(value) : value.slice(0, 10).replaceAll("-", ".") || "—";
  };

  const setText = (selector, value) => { const node = $(selector); if (node) node.textContent = value; };

  const renderGroupFilter = () => {
    const select = $("#groupFilter");
    [...new Set(algorithms.map(sourceGroup))].sort().forEach((group) => {
      const option = document.createElement("option");
      option.value = group;
      option.textContent = group;
      select.append(option);
    });
  };

  const visibleAlgorithms = () => {
    const text = $("#searchInput").value.trim().toLocaleLowerCase("ko-KR");
    const group = $("#groupFilter").value;
    return algorithms.filter((algorithm) => {
      const searchable = [algorithm.algorithm_id, algorithm.algorithm_label, sourceGroup(algorithm), algorithm.window_id]
        .join(" ").toLocaleLowerCase("ko-KR");
      return (!text || searchable.includes(text)) && (!group || sourceGroup(algorithm) === group);
    });
  };

  const renderRows = () => {
    const body = $("#archiveRows");
    const rows = visibleAlgorithms();
    body.replaceChildren();
    setText("#recordCount", `${formatNumber(rows.length)} / ${formatNumber(algorithms.length)}개 표시`);
    if (!rows.length) {
      const row = document.createElement("tr");
      const cell = document.createElement("td");
      cell.colSpan = 9; cell.className = "pa-empty"; cell.textContent = "조건에 맞는 장부가 없습니다.";
      row.append(cell); body.append(row); return;
    }
    rows.forEach((algorithm) => {
      const row = document.createElement("tr");
      const trades = algorithm.stage_metrics?.oos?.fills ?? algorithm.stage_win_rates?.oos?.trades;
      const totalTrades = algorithm.trade_count ?? algorithm.evaluation_summary?.ledger?.fills ?? 0;
      const symbols = Number(algorithm.symbol_count || 0);
      row.innerHTML = `<td><div class="pa-algorithm"><strong>${algorithm.algorithm_label}</strong><span>${algorithm.algorithm_id}</span></div></td>
        <td><span class="pa-source" title="${algorithm.symbol_scope_label || ""}">${symbols ? `${formatNumber(symbols)}종목` : "-"}</span></td>
        <td>${stageNetHtml(stageNet(algorithm, "discovery"))}</td>
        <td>${stageNetHtml(stageNet(algorithm, "validation"))}</td>
        <td>${stageNetHtml(stageNet(algorithm, "oos"))}</td>
        <td><span class="pa-trades">${trades == null ? "-" : `${formatNumber(trades)}건`}</span></td>
        <td>${winRateHtml(algorithm)}</td>
        <td><span class="pa-period">${formatExecutionDate(algorithm)}</span></td>
        <td><a class="pa-detail-link" href="${detailUrl(algorithm)}">전체 장부 ${formatNumber(totalTrades)}건 보기 ↗</a></td>`;
      body.append(row);
    });
  };

  const renderPage = (data, regimes) => {
    if (data.schema !== "evaluation_trade_replay.v10" || !Array.isArray(data.hierarchy)) {
      throw new Error("지원하지 않는 거래 리플레이 데이터입니다");
    }
    marketRegimes = regimes.dates || {};
    algorithms = flattenAlgorithms(data).sort((left, right) => {
      const leftNet = stageNet(left, "oos");
      const rightNet = stageNet(right, "oos");
      if (leftNet == null || rightNet == null) {
        if (leftNet != null) return -1;
        if (rightNet != null) return 1;
      } else if (leftNet !== rightNet) {
        return rightNet - leftNet;
      }
      return String(left.algorithm_id).localeCompare(String(right.algorithm_id));
    });
    setText("#dataStatus", `보관 장부 ${formatNumber(algorithms.length)}개`);
    renderGroupFilter(); renderRows();
    $("#searchInput").addEventListener("input", renderRows);
    $("#groupFilter").addEventListener("change", renderRows);
  };

  Promise.all([fetch(DATA_URL), fetch(MARKET_REGIME_URL)]).then((responses) => {
    if (responses.some((response) => !response.ok)) throw new Error("성과 라벨 데이터를 불러오지 못했습니다");
    return Promise.all(responses.map((response) => response.json()));
  }).then(([data, regimes]) => renderPage(data, regimes)).catch((error) => {
    setText("#dataStatus", "성과 장부 로드 실패");
  });
})();
