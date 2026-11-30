(() => {
  "use strict";

  const REQUESTED_ALGORITHM_ID = new URLSearchParams(window.location.search).get("algorithm") || "";
  const DETAIL_DIR = REQUESTED_ALGORITHM_ID.startsWith("S11__")
    ? "sandbox11-performance-details"
    : "performance-details";
  const DATA_URL = REQUESTED_ALGORITHM_ID
    ? `${DETAIL_DIR}/${encodeURIComponent(REQUESTED_ALGORITHM_ID)}.json?v=20260907-cash-fixed-v1`
    : "evaluation-trade-replay.json?v=20260901-refinement30-final-v2";
  // 카탈로그·창 파일을 다시 만들 때 올린다. 데이터 날짜만으로는 캐시가 안 깨진다.
  const ARTIFACT_VERSION = "20260907-price-window-v2";
  const SYMBOL_NAME_URL = "symbol-name-map.json?v=20260824-v1";
  const MARKET_REGIME_URL = "market-regime-labels.json?v=20260824-v1";
  const SVG_NS = "http://www.w3.org/2000/svg";
  const windowCache = new Map();
  let payload;
  let symbolNames = {};
  let marketRegimes = {};
  let algorithms = [];
  let selected;
  let ledgerTrades = [];
  let tradeFilter = "all";
  let tradeStageFilter = "all";
  let tradeSearchQuery = "";
  let selectedTradeId;
  let tradeRenderToken = 0;
  let tradeLedgerToken = 0;
  let tradeListRenderToken = 0;
  let selectedTradeButton;
  let accountStage = "oos";
  let performanceBasis = "compound";

  const $ = (selector) => document.querySelector(selector);
  const setText = (selector, value) => {
    const node = $(selector);
    if (node) node.textContent = value;
  };
  const formatNumber = (value, digits = 0) =>
    new Intl.NumberFormat("ko-KR", {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    }).format(Number(value));
  const formatBps = (value) => {
    const number = Number(value || 0);
    return `${number >= 0 ? "+" : ""}${formatNumber(number, 2)} bps`;
  };
  const formatPercent = (value, digits = 1) =>
    `${formatNumber(Number(value || 0) * 100, digits)}%`;
  const formatDate = (value) => {
    const text = String(value || "");
    return /^\d{8}$/.test(text)
      ? `${text.slice(0, 4)}.${text.slice(4, 6)}.${text.slice(6, 8)}`
      : text;
  };
  const regimeLabel = (trend) => ({ UP: "상승", DOWN: "하락", SIDEWAYS: "횡보" })[trend] || "";
  const appendDateTag = (root, value) => {
    const trend = marketRegimes[String(value)] || "";
    const tag = document.createElement("span");
    tag.className = `cf-regime-date${trend ? ` is-${trend.toLowerCase()}` : ""}`;
    tag.textContent = `${formatDate(value)}${trend ? ` ${regimeLabel(trend)}` : ""}`;
    if (trend) tag.title = `${regimeLabel(trend)} 우세일`;
    root.append(tag);
  };
  const setDateTags = (selector, values) => {
    const root = $(selector);
    if (!root) return;
    root.replaceChildren();
    (values || []).forEach((value, index) => {
      if (index) root.append(" ");
      appendDateTag(root, value);
    });
  };
  const symbolId = (symbol) =>
    typeof symbol === "object" ? symbol.id || symbol.symbol || "" : String(symbol || "");
  const formatSymbol = (symbol) => symbolNames[symbolId(symbol)] || symbolId(symbol);
  const duration = (seconds) => {
    const value = Math.max(0, Number(seconds || 0));
    if (value < 60) return `${formatNumber(value)}초`;
    return `${Math.floor(value / 60)}분 ${Math.round(value % 60)}초`;
  };
  const svgNode = (name, attributes = {}) => {
    const node = document.createElementNS(SVG_NS, name);
    Object.entries(attributes).forEach(([key, value]) =>
      node.setAttribute(key, String(value)),
    );
    return node;
  };
  const predicateText = (predicate) =>
    `${predicate[0]} ${predicate[1]} q${Math.round(Number(predicate[2]) * 100)}`;
  const algorithmNet = (algorithm) =>
    Number(algorithm.profit_check?.sum_queue_net_bps || 0);
  const selectedId = () => selected?.algorithm_id;

  const flattenAlgorithms = (data) =>
    data.hierarchy.flatMap((group) =>
      group.windows.flatMap((window) =>
        window.algorithms.map((algorithm) => ({ ...algorithm, group, window })),
      ),
    );

  const renderPageStatus = () => {
    const createdAt = new Date(payload.created_at);
    const count = payload.algorithm_total ?? algorithms.length;
    setText("#dataStatus", `실행 장부 · ${formatNumber(count)}개`);
    setText("#ledgerCaption", "거래 장부를 불러오는 중");
    setText("#footerStatus", Number.isNaN(createdAt.getTime()) ? "Artifact 저장됨" : `Artifact ${payload.created_at.slice(0, 10)}`);
  };

  const renderCoverage = (algorithm) => {
    const symbols = algorithm.symbols || [];
    const shown = symbols.slice(0, 14).map(formatSymbol);
    const remaining = Math.max(0, symbols.length - shown.length);
    setText("#coveragePeriodLabel", algorithm.display_dates_label || "OOS 날짜");
    setDateTags("#coverageOosDates", algorithm.display_dates || algorithm.oos_dates);
    setDateTags("#coverageDiscoveryDates", algorithm.discovery_dates);
    const count = algorithm.symbol_count ?? symbols.length;
    setText("#coverageSymbolCount", `${formatNumber(count)}종목`);
    setText("#coverageSymbols", algorithm.symbol_scope_label || (shown.join(" · ") + (remaining ? ` · 외 ${formatNumber(remaining)}종목` : "")));
    const source = [
      algorithm.path,
      algorithm.execution_model ? `실행계약 ${algorithm.execution_model}` : "",
      algorithm.contract_sha256 ? `contract ${algorithm.contract_sha256}` : "",
      algorithm.package_content_hash ? `package ${algorithm.package_content_hash}` : "",
      algorithm.frozen_parameters && Object.keys(algorithm.frozen_parameters).length
        ? `동결값 ${Object.entries(algorithm.frozen_parameters).map(([k, v]) => `${k}=${v}`).join(" · ")}`
        : "",
    ].filter(Boolean);
    setText("#coverageSource", source.length ? source.join(" · ") : "저장된 원본 위치가 없습니다.");
  };

  const ENTRY_FEATURE_LABELS = {
    ask_depth_total_5: "1~5호가의 매도 잔량",
    ask_vacuum_100: "최근 100틱의 매도호가 공백",
    ask_vacuum_20: "최근 20틱의 매도호가 공백",
    deep_depth_imbalance_6_10: "6~10호가의 깊은 잔량 불균형",
    kyle_lambda_proxy: "체결량 대비 가격 민감도",
    microprice_dev_bps: "잔량가중 가격과 중간가의 차이",
    obi_10: "10단계 호가 불균형",
    obi_ex_bbo: "최우선호가를 제외한 잔량 불균형",
    ofi_depth_5: "1~5호가의 순주문흐름",
    ask_queue_depth_at_l1: "최우선 매도호가 잔량",
    bid_queue_depth_at_l1: "최우선 매수호가 잔량",
    mid_return_20t_bps: "최근 20틱 중간가 수익률",
    queue_imbalance_best: "최우선호가의 매수 잔량 비중",
    signed_aggr_flow_20: "최근 20틱 공격적 순체결 흐름",
    spread_bps: "현재 호가 스프레드",
    spread_mean50_bps: "최근 50틱 평균 호가 스프레드",
    vol_flow: "최근 20틱 총 체결량",
  };

  const describeEntryRule = (rule) => {
    const [rawName, comparator, quantile] = rule;
    const name = String(rawName).replace(/^raw:/, "");
    const label = ENTRY_FEATURE_LABELS[name] || name;
    const percentile = `${formatNumber(Number(quantile) * 100)}백분위`;
    const relation = { ">": "높은", ">=": "높거나 같은", "<": "낮은", "<=": "낮거나 같은" }[comparator] || comparator;
    return `${label}가 ${percentile}보다 ${relation} 조건`;
  };

  const describeHypothesis = (algorithm) => {
    if (algorithm.hypothesis_summary) return algorithm.hypothesis_summary;
    const conditions = (algorithm.entry_structure || []).map(describeEntryRule);
    if (!conditions.length) return "저장된 진입 조건이 없어 가설을 설명할 수 없습니다.";
    return `이 기록에는 ${conditions.join(", ")} 조건만 저장돼 있습니다. 이 조건이 왜 가격 경로로 이어진다고 봤는지의 메커니즘 설명은 저장되지 않았습니다.`;
  };

  const renderRules = (algorithm) => {
    const rules = $("#ruleList");
    rules.replaceChildren();
    const entryRules = algorithm.entry_rule_labels ||
      (algorithm.entry_structure || []).map((rule) => `진입 · ${predicateText(rule)}`);
    const exitRules = algorithm.exit_rule_labels ||
      [
        ...(algorithm.exit_rule || []).map((rule) => `청산 · ${predicateText(rule)}`),
        ...(algorithm.exit_rule_label ? [`청산 · ${algorithm.exit_rule_label}`] : []),
      ];
    [...entryRules, ...exitRules].forEach((text) => {
      const item = document.createElement("li");
      item.textContent = text;
      rules.append(item);
    });
    setText("#hypothesisSummary", describeHypothesis(algorithm));
  };

  const renderStageMetrics = (algorithm, trades = []) => {
    const section = $("#stageMetrics");
    const grid = $("#stageMetricsGrid");
    const storedStages = algorithm.stage_metrics || {};
    const hasOosLedger = (algorithm.oos_dates || []).length || /oos/i.test(String(algorithm.display_dates_label || ""));
    const fallbackOos = hasOosLedger ? algorithm.evaluation_summary?.ledger : undefined;
    if (!section || !grid) return;
    section.hidden = false;
    setText("#stageMetricsNote", storedStages.note || "각 구간의 완료 거래 장부 기준 순 성과입니다. 장부가 없으면 -로 표시합니다.");
    grid.replaceChildren();
    [
      ["discovery", "발굴"],
      ["validation", "Val"],
      ["oos", "OOS"],
    ].forEach(([key, label]) => {
      const stageTrades = trades.filter((trade) => tradeStage(trade, algorithm) === key);
      const stored = storedStages[key] || (key === "oos" ? fallbackOos : undefined);
      const hasTrades = stageTrades.length > 0 && !algorithm.trade_catalog_scope?.is_preview;
      const netBps = hasTrades ? stageTrades.reduce((sum, trade) => sum + tradeNet(trade), 0) : stored?.net_bps;
      const dates = stored?.dates || ({
        discovery: algorithm.discovery_dates,
        validation: algorithm.validation_dates,
        oos: algorithm.oos_dates,
      })[key] || [];
      const stageLabel = algorithm.stage_labels?.[key] || label;
      const card = document.createElement("article");
      card.className = "cf-stage-card";
      const title = document.createElement("span");
      title.textContent = dates.length ? `${stageLabel} · ${dates.map(formatDate).join(" · ")}` : stageLabel;
      const net = document.createElement("strong");
      net.textContent = netBps == null ? "-" : formatBps(netBps);
      net.className = netBps > 0 ? "positive" : netBps < 0 ? "negative" : "";
      const detail = document.createElement("p");
      if (hasTrades && stored?.attempts != null) detail.textContent = `${formatNumber(stageTrades.length)} fills / ${formatNumber(stored.attempts)} attempts`;
      else if (hasTrades) detail.textContent = `${formatNumber(stageTrades.length)}개 체결 거래`;
      else if (stored?.fills != null) detail.textContent = `${formatNumber(stored.fills)} fills / ${formatNumber(stored.attempts)} attempts`;
      else detail.textContent = stored?.state === "BACKTEST_ERROR" ? "계산 오류 · 조건 JSON에서 오류 확인" : "저장된 거래 장부 없음";
      card.append(title, net, detail);
      grid.append(card);
    });
  };

  const renderAccountMetrics = (algorithm) => {
    const grid = $("#accountMetricsGrid");
    if (!grid) return;
    const compound = performanceBasis === "compound";
    const storedReport = algorithm[`${performanceBasis}_metrics`]?.[accountStage];
    const report = compound || storedReport?.schema === "backtest_amount_cash.v1" ? storedReport : null;
    const unavailable = algorithm[`${performanceBasis}_unavailable`]?.[accountStage];
    setText("#accountTitle", compound ? "금액 기준 성과 · 복리" : "금액 기준 성과 · 고정 금액");
    document.querySelectorAll("[data-performance-basis]").forEach((button) => {
      const active = button.dataset.performanceBasis === performanceBasis;
      button.classList.toggle("selected", active);
      button.setAttribute("aria-pressed", String(active));
    });
    const unavailableLabel = ({ NOT_RUN: "미실행", PENDING: "계산 대기",
      BACKTEST_RUNNING: "백테스트 진행 중", BACKTEST_ERROR: "백테스트 오류" })[unavailable?.state] || "미계산";
    const stageLabel = algorithm.stage_labels?.[accountStage]
      || ({ discovery: "발굴", validation: "Val", oos: "OOS" })[accountStage];
    const dates = report?.dates || algorithm.stage_metrics?.[accountStage]?.dates
      || algorithm[`${accountStage}_dates`] || [];
    document.querySelectorAll("[data-account-stage]").forEach((button) => {
      const active = button.dataset.accountStage === accountStage;
      button.classList.toggle("selected", active);
      button.setAttribute("aria-pressed", String(active));
    });
    setText("#accountSettings", compound
      ? `초기자금 ${formatNumber(report?.initial_cash_krw ?? 10000000)}원 · 매수 시점 총 평가금액의 ${formatPercent(report?.equity_fraction ?? 0.1, 0)} · 현금 부족 시 매수 제외`
      : `초기자금 ${formatNumber(report?.initial_cash_krw ?? 10000000)}원 · 매번 ${formatNumber(report?.notional_krw ?? 1000000)}원 · 현금 부족 시 매수 제외`);
    setText("#accountDates", `${stageLabel} · ${dates.length ? dates.map(formatDate).join(" · ") : "날짜 없음"}${report ? "" : ` · ${unavailableLabel}`}`);
    const money = (value) => value == null ? "—" : `${formatNumber(value, 2)}원`;
    const count = (value, unit) => value == null ? "—" : `${formatNumber(value)}${unit}`;
    const sharpeBasis = "일별 계좌 수익률";
    const sharpeReason = !report ? `이 구간 ${unavailableLabel}`
      : report.sharpe_unavailable_reason === "fewer_than_two_days" ? "평가일 2일 미만 · 계산 불가"
      : report.sharpe_unavailable_reason === "zero_variance" ? `${sharpeBasis} 변동 없음 · 계산 불가`
      : `${sharpeBasis} ${formatNumber(report.sharpe_observations)}일 · 연율화`;
    const cards = [
      ["총 순손익", money(report?.net_pnl_krw), report?.total_return == null ? "비용 차감 후" : `계좌 수익률 ${formatPercent(report.total_return, 3)}`, report?.net_pnl_krw],
      ["최종 평가금액", money(report?.ending_equity_krw), "초기자금 + 누적 순손익"],
      ["MDD · 최대 낙폭", report?.max_drawdown == null ? "—" : formatPercent(report.max_drawdown, 3), "보유 중 평가손익 포함 · 계좌 최고점 대비 하락률"],
      ["Sharpe", report?.sharpe == null ? "—" : formatNumber(report.sharpe, 2), sharpeReason],
      ["거래당 평균 순손익", money(report?.mean_net_pnl_krw), "자금 조건을 통과해 실행된 거래 기준", report?.mean_net_pnl_krw],
      ["거래 순손익 중앙값", money(report?.median_net_pnl_krw), "실행된 거래 손익을 정렬했을 때 가운데 값", report?.median_net_pnl_krw],
      ["승률", report?.win_rate == null ? "—" : formatPercent(report.win_rate, 2), "실행된 거래 중 비용 차감 후 순손익 > 0인 비율"],
      ["실행된 거래", count(report?.fills, "건"), report ? `원본 체결 ${formatNumber(report.source_fills)}건` : "원본 체결 장부에서 자금 조건 적용"],
      ["현금 부족으로 건너뛴 매수", count(report?.skipped_insufficient_cash, "건"), "목표 투자금과 비용을 모두 낼 수 없으면 제외"],
      ["최대 동시 보유", count(report?.max_concurrent_positions, "종목"), report ? `종목 중복 보유로 제외 ${formatNumber(report.skipped_position_limit)}건` : "종목마다 동시 보유 1건"],
    ];
    grid.replaceChildren();
    cards.forEach(([label, value, caption, signed]) => {
      const card = document.createElement("article");
      const title = document.createElement("span");
      const metric = document.createElement("strong");
      const note = document.createElement("p");
      title.textContent = label;
      metric.textContent = value;
      metric.className = signed > 0 ? "positive" : signed < 0 ? "negative" : "";
      note.textContent = caption;
      card.append(title, metric, note);
      grid.append(card);
    });
    setText("#accountMetricsNote", report?.note || unavailable?.reason
      || "이 구간의 자금 제한을 적용한 결과는 아직 계산되지 않았습니다.");
  };

  const renderSelection = (algorithm) => {
    const ledger = algorithm.evaluation_summary?.ledger || {};
    const profit = algorithm.profit_check || {};
    const hasTradeCatalog = Boolean(algorithm.trade_catalog_url);
    const hasExitMix = algorithm.maker_exits != null && algorithm.taker_exits != null;
    const exitCount = hasExitMix ? Number(algorithm.maker_exits) + Number(algorithm.taker_exits) : 0;
    setText("#kpiNet", ledger.net_bps == null ? "—" : formatBps(ledger.net_bps));
    setText("#kpiAttempts", ledger.attempts == null ? "—" : formatNumber(ledger.attempts));
    setText("#kpiFills", ledger.fills == null ? "—" : formatNumber(ledger.fills));
    setText("#kpiFillRate", ledger.fill_rate == null ? "fill rate —" : `fill rate ${formatPercent(ledger.fill_rate)}`);
    setText("#kpiWinRate", ledger.filled_win_rate == null ? "—" : formatPercent(ledger.filled_win_rate));
    setText("#kpiWins", ledger.wins == null ? "—" : `${formatNumber(ledger.wins)} win / ${formatNumber(ledger.losses)} loss`);
    setText("#kpiProfitFactor", ledger.profit_factor == null ? "—" : formatNumber(ledger.profit_factor, 2));
    setText("#kpiExitMix", hasExitMix ? `${formatNumber(algorithm.maker_exits)} / ${formatNumber(algorithm.taker_exits)}` : "—");
    setText("#kpiNetCaption", profit.mean_queue_net_bps_per_attempt == null ? algorithm.performance_status_label || "저장된 OOS 결과 없음" : `${formatBps(profit.mean_queue_net_bps_per_attempt)} / ${ledger.scorable == null ? "attempt" : "채점 가능 결정"}`);
    const link = $("#replayLink");
    link.hidden = !hasTradeCatalog;
    if (hasTradeCatalog) {
      link.href = `evaluation-trade-replay.html?group=${encodeURIComponent(algorithm.group_id)}&window=${encodeURIComponent(algorithm.window_id)}&algorithm=${encodeURIComponent(algorithm.algorithm_id)}`;
      const replayCount = algorithm.trade_catalog_scope?.rows ?? algorithm.trade_count ?? exitCount;
      link.textContent = `${formatNumber(replayCount)}개 거래${algorithm.trade_catalog_scope?.is_preview ? " 미리보기" : ""} 리플레이 보기 ↗`;
    }
    const individualLedger = algorithm.individual_ledger;
    const download = $("#ledgerDownloadLink");
    download.hidden = !individualLedger?.url;
    if (individualLedger?.url) {
      download.href = individualLedger.url;
      download.textContent = `${formatNumber(individualLedger.rows)}건 개별 체결 장부 다운로드 ↧`;
    }
    const conditionArtifact = algorithm.condition_artifact;
    const conditionDownload = $("#conditionDownloadLink");
    conditionDownload.hidden = !conditionArtifact?.url;
    if (conditionArtifact?.url) {
      conditionDownload.href = conditionArtifact.url;
      conditionDownload.textContent = conditionArtifact.label || `${formatNumber(conditionArtifact.trees)}개 tree · ${formatNumber(conditionArtifact.split_nodes)}개 전체 조건 JSON 다운로드 ↧`;
    }
    const decisionLedger = algorithm.decision_ledger;
    const decisionDownload = $("#decisionLedgerDownloadLink");
    decisionDownload.hidden = !decisionLedger?.url;
    if (decisionLedger?.url) {
      decisionDownload.href = decisionLedger.url;
      decisionDownload.textContent = `${formatNumber(decisionLedger.rows)}건 전체 주문 시도 장부 다운로드 ↧`;
    }
    renderCoverage(algorithm);
    renderRules(algorithm);
    renderStageMetrics(algorithm);
    renderAccountMetrics(algorithm);
    requestAnimationFrame(() => loadTradeLedger(algorithm));
  };

  const markerPoint = (trade, field) =>
    trade.window.points.find((point) => Number(point.i) === Number(trade[field]));

  const appendTradeMarker = (root, trade, field, price, label, color, x, y, labelY) => {
    const point = markerPoint(trade, field);
    if (!point) return;
    const cx = x(point.i);
    const cy = y(price(point));
    root.append(svgNode("line", { x1: cx, x2: cx, y1: 28, y2: 238, stroke: color, "stroke-width": 1, "stroke-dasharray": "4 4" }));
    root.append(svgNode("circle", { cx, cy, r: 6, fill: color, stroke: "#fff", "stroke-width": 2 }));
    const text = svgNode("text", { x: cx, y: labelY, fill: color, "text-anchor": "middle", class: "cf-trade-marker" });
    text.textContent = label;
    root.append(text);
  };

  const drawTradeChart = (trade) => {
    const svg = $("#tradeChart");
    svg.replaceChildren();
    const points = trade.window.points || [];
    if (!points.length) return;
    const width = 1000;
    const left = 14;
    const right = 946;
    const top = 28;
    const bottom = 238;
    const start = Number(points[0].i);
    const end = Number(points.at(-1).i);
    const prices = points.flatMap((point) => [Number(point.bid), Number(point.ask)]);
    const rawMin = Math.min(...prices);
    const rawMax = Math.max(...prices);
    const padding = Math.max((rawMax - rawMin) * 0.08, 1);
    const min = rawMin - padding;
    const max = rawMax + padding;
    const x = (index) => left + ((Number(index) - start) / Math.max(1, end - start)) * (right - left);
    const y = (price) => top + ((max - Number(price)) / Math.max(1, max - min)) * (bottom - top);
    for (let step = 0; step < 4; step += 1) {
      const lineY = top + ((bottom - top) * step) / 3;
      svg.append(svgNode("line", { x1: left, x2: right, y1: lineY, y2: lineY, class: "cf-trade-grid" }));
    }
    const positionStart = x(trade.fill_i);
    const positionEnd = x(trade.exit_i);
    svg.append(svgNode("rect", { x: positionStart, y: top, width: Math.max(1, positionEnd - positionStart), height: bottom - top, class: "position" }));
    const path = (key) => points.map((point, index) => `${index ? "L" : "M"}${x(point.i).toFixed(2)},${y(point[key]).toFixed(2)}`).join(" ");
    const spread = [
      ...points.map((point) => `${x(point.i).toFixed(2)},${y(point.ask).toFixed(2)}`),
      ...[...points].reverse().map((point) => `${x(point.i).toFixed(2)},${y(point.bid).toFixed(2)}`),
    ].join(" ");
    svg.append(svgNode("polygon", { points: spread, class: "spread-band" }));
    svg.append(svgNode("path", { d: path("ask"), class: "ask-line" }));
    svg.append(svgNode("path", { d: path("bid"), class: "bid-line" }));
    const markerLayer = svgNode("g", { class: "markers" });
    appendTradeMarker(markerLayer, trade, "signal_i", (point) => point.bid, "SIGNAL", "#2f64e1", x, y, 18);
    appendTradeMarker(markerLayer, trade, "fill_i", () => trade.entry_price, "FILL", "#0f8b63", x, y, 34);
    appendTradeMarker(markerLayer, trade, "exit_i", () => trade.exit_price, "EXIT", "#cf5650", x, y, 50);
    svg.append(markerLayer);
    const axis = svgNode("g", { class: "axis" });
    [[left, points[0].time, "start"], [(left + right) / 2, points[Math.floor(points.length / 2)].time, "middle"], [right, points.at(-1).time, "end"]].forEach(([xPos, text, anchor]) => {
      const label = svgNode("text", { x: xPos, y: 282, "text-anchor": anchor });
      label.textContent = text;
      axis.append(label);
    });
    svg.append(axis);
  };

  const renderTrade = (trade, algorithm) => {
    const net = Number(trade.stored_net_bps || 0);
    const isMaker = trade.exit_mode === "maker";
    const category = $("#tradeCategory");
    category.replaceChildren(`${algorithm.algorithm_label} · ${tradeStageLabel(tradeStage(trade, algorithm))} · `);
    appendDateTag(category, trade.date);
    category.append(" · 선택 거래");
    setText("#tradeTitle", `${formatSymbol(trade.symbol)} · ${trade.signal_time}`);
    setText("#tradeExitMode", trade.exit_mode ? (isMaker ? "MAKER" : "TAKER") : "—");
    setText("#tradeNet", formatBps(net));
    $("#tradeNet").className = net > 0 ? "positive" : net < 0 ? "negative" : "neutral";
    setText("#tradeNetCaption", trade.exit_mode
      ? (isMaker ? "maker exit" : "taker fallback")
      : `gross ${formatBps(trade.gross_bps)} · cost ${formatBps(trade.explicit_cost_bps)}`);
    const windowCaption = $("#tradeWindowCaption");
    windowCaption.replaceChildren();
    appendDateTag(windowCaption, trade.date);
    windowCaption.append(` ${trade.window.points[0].time} — ${trade.window.points.at(-1).time} · ${formatNumber(trade.window.points.length)} reconstructed ticks`);
    setText("#tradeSource", `Bid1 · Ask1 · signal ${trade.signal_i} → exit ${trade.exit_i}`);
    setText("#signalTime", trade.signal_time);
    setText("#fillTime", trade.fill_time);
    setText("#exitTime", trade.exit_time);
    setText("#holdTime", duration(trade.hold_seconds));
    setText("#entryPrice", `${formatNumber(trade.entry_price)}원`);
    setText("#exitPrice", `${formatNumber(trade.exit_price)}원`);
    setText("#tradeNetDetail", formatBps(net));
    setText("#tradeMemo", `${formatSymbol(trade.symbol)}의 ${formatDate(trade.date)} 거래입니다. 신호부터 체결·청산까지 저장된 가격 흐름을 그대로 표시합니다.`);
    drawTradeChart(trade);
  };

  const renderTradeError = (message) => {
    setText("#tradeTitle", "거래 경로를 불러오지 못했습니다");
    setText("#tradeWindowCaption", message);
    $("#tradeChart").replaceChildren();
  };

  const renderLedgerRow = (trade, algorithm) => {
    const net = Number(trade.stored_net_bps || 0);
    const category = $("#tradeCategory");
    category.replaceChildren(`${algorithm.algorithm_label} · ${tradeStageLabel(tradeStage(trade, algorithm))} · `);
    appendDateTag(category, trade.date);
    category.append(" · 개별 체결 행");
    setText("#tradeTitle", `${formatSymbol(trade.symbol)} · ${trade.signal_time}`);
    setText("#tradeExitMode", String(trade.exit_mode || "").toUpperCase() || "—");
    setText("#tradeNet", formatBps(net));
    $("#tradeNet").className = net > 0 ? "positive" : net < 0 ? "negative" : "neutral";
    setText("#tradeNetCaption", `gross ${formatBps(trade.gross_bps)} · cost ${formatBps(trade.explicit_cost_bps)}`);
    setText("#tradeWindowCaption", "전체 개별 체결 장부의 브라우저 미리보기 행입니다. 가격 경로는 저장하지 않았습니다.");
    setText("#tradeSource", `signal tick ${formatNumber(trade.signal_i)} → exit tick ${formatNumber(trade.exit_i)}`);
    setText("#signalTime", trade.signal_time);
    setText("#fillTime", trade.fill_time);
    setText("#exitTime", trade.exit_time);
    setText("#holdTime", duration(trade.hold_seconds));
    setText("#entryPrice", `${formatNumber(trade.entry_price)}원`);
    setText("#exitPrice", `${formatNumber(trade.exit_price)}원`);
    setText("#tradeNetDetail", formatBps(net));
    setText("#tradeMemo", `청산 사유: ${trade.exit_reason || "저장값 없음"}. 전체 행은 상단 CSV.GZ 다운로드에 들어 있습니다.`);
    $("#tradeChart").replaceChildren();
  };

  const fetchJson = async (url) => {
    const target = new URL(url, window.location.href);
    target.searchParams.set("v", `${payload.created_at}|${ARTIFACT_VERSION}`);
    const response = await fetch(target);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  };

  const tradeNet = (trade) => Number(trade.stored_net_bps || 0);
  const tradeStageDates = (algorithm) => {
    const dates = {
      discovery: new Set(algorithm.discovery_dates || []),
      validation: new Set(algorithm.validation_dates || algorithm.stage_metrics?.validation?.dates || []),
      oos: new Set(algorithm.oos_dates || algorithm.stage_metrics?.oos?.dates || []),
    };
    if (dates.discovery.size || dates.validation.size || dates.oos.size) return dates;
    const displayed = algorithm.display_dates || [];
    const label = String(algorithm.display_dates_label || "");
    if (label.includes("discovery_")) displayed.forEach((date) => dates.discovery.add(date));
    else if (label.includes("oos_")) displayed.forEach((date) => dates.oos.add(date));
    else if (label.includes("selection_20260316_20260401")) {
      displayed.filter((date) => date <= "20260320").forEach((date) => dates.discovery.add(date));
      displayed.filter((date) => date >= "20260330" && date <= "20260401").forEach((date) => dates.validation.add(date));
    }
    return dates;
  };
  const tradeStage = (trade, algorithm = selected) => {
    if (["discovery", "validation", "oos"].includes(trade.stage)) return trade.stage;
    const dates = tradeStageDates(algorithm || {});
    return ["discovery", "validation", "oos"].find((stage) => dates[stage].has(String(trade.date))) || "unclassified";
  };
  const tradeStageLabel = (stage, algorithm = selected) => algorithm?.stage_labels?.[stage] || ({
    discovery: "발굴",
    validation: "Val",
    oos: "OOS",
    unclassified: "날짜 미분류",
  })[stage] || "날짜 미분류";
  const normalizeSearch = (value) => String(value || "").replaceAll(" ", "").toLocaleLowerCase("ko-KR");
  const filteredTrades = () => ledgerTrades.filter((trade) => {
    const netMatches = tradeFilter === "all"
      || (tradeFilter === "profit" && tradeNet(trade) > 0)
      || (tradeFilter === "loss" && tradeNet(trade) < 0);
    const stageMatches = tradeStageFilter === "all" || tradeStage(trade) === tradeStageFilter;
    const symbolMatches = !tradeSearchQuery || normalizeSearch(`${symbolId(trade.symbol)} ${formatSymbol(trade.symbol)}`).includes(tradeSearchQuery);
    return netMatches && stageMatches && symbolMatches;
  });
  const tradeFilterLabel = () => {
    if (tradeSearchQuery) return "검색 결과";
    const result = ({ all: "전체", profit: "수익", loss: "손실" })[tradeFilter];
    const stage = tradeStageFilter === "all" ? "" : `${tradeStageLabel(tradeStageFilter)} · `;
    return `${stage}${result}`;
  };

  const createTradeButton = (trade) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "cf-trade-button";
    button.dataset.tradeId = trade.trade_id;
    button.classList.toggle("selected", trade.trade_id === selectedTradeId);
    const date = document.createElement("span");
    date.className = "cf-trade-date";
    appendDateTag(date, trade.date);
    date.append(` · ${trade.signal_time}`);
    const title = document.createElement("strong");
    title.textContent = formatSymbol(trade.symbol);
    const result = document.createElement("em");
    result.textContent = formatBps(tradeNet(trade));
    result.classList.toggle("loss", tradeNet(trade) < 0);
    button.append(date, title, result);
    button.addEventListener("click", () => selectTrade(trade, button));
    if (trade.trade_id === selectedTradeId) selectedTradeButton = button;
    return button;
  };

  const renderTradeList = () => {
    const list = $("#tradeList");
    const visible = filteredTrades();
    const token = ++tradeListRenderToken;
    const profitCount = ledgerTrades.filter((trade) => tradeNet(trade) > 0).length;
    const lossCount = ledgerTrades.filter((trade) => tradeNet(trade) < 0).length;
    const stageCounts = ["discovery", "validation", "oos"].reduce((counts, stage) => {
      counts[stage] = ledgerTrades.filter((trade) => tradeStage(trade) === stage).length;
      return counts;
    }, {});
    setText("#allTradeCount", formatNumber(ledgerTrades.length));
    setText("#profitTradeCount", formatNumber(profitCount));
    setText("#lossTradeCount", formatNumber(lossCount));
    setText("#allStageTradeCount", formatNumber(ledgerTrades.length));
    setText("#discoveryTradeCount", formatNumber(stageCounts.discovery));
    setText("#validationTradeCount", formatNumber(stageCounts.validation));
    setText("#oosTradeCount", formatNumber(stageCounts.oos));
    document.querySelectorAll("[data-trade-filter]").forEach((button) =>
      button.classList.toggle("selected", button.dataset.tradeFilter === tradeFilter));
    document.querySelectorAll("[data-trade-stage]").forEach((button) =>
      button.classList.toggle("selected", button.dataset.tradeStage === tradeStageFilter));
    list.replaceChildren();
    selectedTradeButton = undefined;
    if (!visible.length) {
      const empty = document.createElement("p");
      empty.className = "cf-trade-empty";
      empty.textContent = tradeSearchQuery
        ? "찾는 종목 거래가 없습니다."
        : tradeStageFilter !== "all"
          ? `${tradeStageLabel(tradeStageFilter)} 거래 장부가 없습니다.`
          : tradeFilter === "all" ? "표시할 거래가 없습니다." : `${tradeFilter === "profit" ? "수익" : "손실"} 거래가 없습니다.`;
      list.append(empty);
      return;
    }
    let cursor = 0;
    const appendBatch = () => {
      if (token !== tradeListRenderToken) return;
      const next = Math.min(cursor + 120, visible.length);
      const fragment = document.createDocumentFragment();
      for (; cursor < next; cursor += 1) fragment.append(createTradeButton(visible[cursor]));
      list.append(fragment);
      const scope = selected?.trade_catalog_scope;
      if (scope?.is_preview && tradeFilter === "all" && tradeStageFilter === "all" && !tradeSearchQuery) {
        setText("#ledgerCaption", `${formatNumber(scope.total_rows)}건 전체 장부 · 화면은 ${formatNumber(cursor)} / ${formatNumber(scope.rows)}건 미리보기`);
      } else {
        setText("#ledgerCaption", `${formatNumber(visible.length)}개 ${tradeFilterLabel()} 거래 · ${formatNumber(cursor)} / ${formatNumber(visible.length)} 목록 표시`);
      }
      if (cursor < visible.length) requestAnimationFrame(appendBatch);
    };
    appendBatch();
  };

  const selectTrade = async (trade, button) => {
    const token = ++tradeRenderToken;
    if (selectedTradeButton && selectedTradeButton !== button) selectedTradeButton.classList.remove("selected");
    selectedTradeId = trade.trade_id;
    if (button) {
      selectedTradeButton = button;
      selectedTradeButton.classList.add("selected");
    }
    setText("#tradeTitle", "거래 경로를 불러오는 중");
    setText("#tradeWindowCaption", "선택 거래의 가격 경로를 불러오는 중입니다.");
    const windowUrl = trade.window_url
      || `evaluation-trade-replay-windows/${encodeURIComponent(trade.trade_id).replaceAll("%3A", ":")}.json`;
    try {
      let artifact = windowCache.get(windowUrl);
      if (!artifact) {
        artifact = await fetchJson(windowUrl);
        windowCache.set(windowUrl, artifact);
      }
      if (token !== tradeRenderToken) return;
      if (artifact.schema !== "evaluation_trade_window.v1" || artifact.trade_id !== trade.trade_id) {
        throw new Error("거래 경로 데이터가 맞지 않습니다");
      }
      renderTrade({ ...trade, window: artifact.window }, selected);
    } catch (error) {
      if (token !== tradeRenderToken) return;
      if (!trade.window_url && error.message === "HTTP 404") {
        renderLedgerRow(trade, selected);
        return;
      }
      renderTradeError(`거래 경로 로드 실패: ${error.message}`);
    }
  };

  const refreshTradeList = () => {
    const visible = filteredTrades();
    const nextTrade = visible.some((trade) => trade.trade_id === selectedTradeId) ? undefined : visible[0];
    if (nextTrade) selectedTradeId = nextTrade.trade_id;
    if (!visible.length) selectedTradeId = undefined;
    renderTradeList();
    if (nextTrade) selectTrade(nextTrade);
    if (!visible.length) {
      tradeRenderToken += 1;
      setText("#tradeTitle", "표시할 거래가 없습니다");
      setText("#tradeWindowCaption", tradeSearchQuery
        ? "찾는 종목 거래가 없습니다."
        : tradeStageFilter !== "all"
          ? `${tradeStageLabel(tradeStageFilter)} 거래 장부가 없습니다.`
          : `${tradeFilter === "profit" ? "수익" : "손실"} 거래가 없습니다.`);
      $("#tradeChart").replaceChildren();
    }
  };

  const loadTradeLedger = async (algorithm) => {
    const token = ++tradeLedgerToken;
    tradeRenderToken += 1;
    ledgerTrades = [];
    selectedTradeId = undefined;
    setText("#ledgerCaption", "거래 목록을 불러오는 중");
    renderTradeList();
    setText("#tradeTitle", "거래를 불러오는 중");
    setText("#tradeWindowCaption", "선택 알고리즘의 완료 거래를 불러오는 중입니다.");
    if (!algorithm.trade_catalog_url) {
      const individualLedger = algorithm.individual_ledger;
      if (individualLedger?.url) {
        setText("#ledgerCaption", `${formatNumber(individualLedger.rows)}건 개별 체결 장부를 CSV.GZ로 보관했습니다.`);
        setText("#tradeTitle", "개별 체결 장부 파일");
        setText("#tradeWindowCaption", "상단의 다운로드 링크에서 모든 체결 행을 받을 수 있습니다. 브라우저 리플레이 카탈로그는 만들지 않았습니다.");
      } else {
        setText("#ledgerCaption", "개별 체결 장부는 저장하지 않았습니다. 구간 합계만 표시합니다.");
        setText("#tradeTitle", "개별 체결 장부 없음");
        setText("#tradeWindowCaption", "발굴·Validation 구간의 집계 성과와 규칙만 보관했습니다.");
      }
      $("#tradeChart").replaceChildren();
      return;
    }
    try {
      const catalog = payload.trade_catalogs?.[algorithm.algorithm_id]
        || await fetchJson(algorithm.trade_catalog_url);
      if (token !== tradeLedgerToken || selectedId() !== algorithm.algorithm_id) return;
      ledgerTrades = (catalog.symbols || []).flatMap((symbol) => symbol.trades || [])
        .sort((left, right) => `${right.date} ${right.signal_time}`.localeCompare(`${left.date} ${left.signal_time}`));
      if (!ledgerTrades.length) throw new Error("완료 거래가 없습니다");
      renderStageMetrics(algorithm, ledgerTrades);
      const firstTrade = filteredTrades()[0];
      if (firstTrade) {
        const scope = algorithm.trade_catalog_scope;
        selectedTradeId = firstTrade.trade_id;
        renderTradeList();
        if (scope?.is_preview) {
          setText("#ledgerCaption", `${formatNumber(scope.total_rows)}건 전체 장부 · 화면은 ${formatNumber(scope.rows)}건 미리보기`);
        }
        selectTrade(firstTrade);
      }
      else {
        renderTradeList();
        setText("#tradeTitle", "표시할 거래가 없습니다");
        setText("#tradeWindowCaption", tradeStageFilter !== "all"
          ? `${tradeStageLabel(tradeStageFilter)} 거래 장부가 없습니다.`
          : `${tradeFilter === "profit" ? "수익" : "손실"} 거래가 없습니다.`);
        $("#tradeChart").replaceChildren();
      }
    } catch (error) {
      if (token !== tradeLedgerToken || selectedId() !== algorithm.algorithm_id) return;
      renderTradeError(`거래 목록 로드 실패: ${error.message}`);
    }
  };


  const INTRADAY_STAGES = [
    ["discovery", "발굴"],
    ["validation", "Validation"],
    ["oos", "OOS"],
    ["exploration", "탐색"],
  ];

  const renderIntraday = async (algorithm) => {
    const chart = $("#intradayChart");
    if (!chart) return;
    chart.replaceChildren();
    setText("#intradayCaption", "장중 곡선을 불러오는 중");
    const legend = $("#intradayLegend");
    if (legend) legend.replaceChildren();
    let payloadData;
    try {
      payloadData = await fetchJson(`performance-intraday/${encodeURIComponent(algorithm.algorithm_id)}.json`);
    } catch (_error) {
      setText("#intradayCaption", "이 알고리즘은 장중 곡선을 만들지 않았습니다.");
      return;
    }
    const stages = INTRADAY_STAGES.filter(([key]) => payloadData.stages?.[key]);
    if (!stages.length) {
      setText("#intradayCaption", "표시할 구간이 없습니다.");
      return;
    }
    const bins = payloadData.bins;
    const step = payloadData.bin_minutes;
    const W = 1000, H = 420, L = 78, R = 20, T = 18, B = 46, HB = 62;
    const plotW = W - L - R, plotH = H - T - B - HB;
    const values = stages.flatMap(([key]) => payloadData.stages[key].cum_net);
    const maxFills = Math.max(1, ...stages.flatMap(([key]) => payloadData.stages[key].fills));
    let lo = Math.min(0, ...values), hi = Math.max(0, ...values);
    if (hi === lo) hi = lo + 1;
    const pad = (hi - lo) * 0.08;
    lo -= pad; hi += pad;
    const x = (i) => L + (plotW * i) / (bins - 1);
    const y = (v) => T + plotH - ((v - lo) / (hi - lo)) * plotH;
    const add = (name, attrs, text) => {
      const node = document.createElementNS(SVG_NS, name);
      Object.entries(attrs).forEach(([k, v]) => node.setAttribute(k, v));
      if (text != null) node.textContent = text;
      chart.append(node);
      return node;
    };

    add("rect", {class: "open-band", x: L, y: T, width: plotW * (10 / (bins * step)), height: plotH});
    for (let g = 0; g <= 4; g += 1) {
      const yy = T + (plotH * g) / 4;
      add("line", {class: "grid", x1: L, x2: W - R, y1: yy, y2: yy});
      add("text", {class: "tick", x: L - 10, y: yy + 4, "text-anchor": "end"},
        formatNumber(lo + ((hi - lo) * (4 - g)) / 4, 0));
    }
    if (lo < 0 && hi > 0) add("line", {class: "zero", x1: L, x2: W - R, y1: y(0), y2: y(0)});

    const barBase = T + plotH + HB;
    stages.forEach(([key]) => {
      payloadData.stages[key].fills.forEach((count, i) => {
        if (!count) return;
        const h = (count / maxFills) * (HB - 14);
        add("rect", {class: "bar", x: x(i) - 3, y: barBase - h, width: 6, height: h});
      });
    });
    add("line", {class: "axis", x1: L, x2: W - R, y1: barBase, y2: barBase});
    add("text", {class: "tick", x: L - 10, y: barBase + 4, "text-anchor": "end"}, "체결");

    stages.forEach(([key, label]) => {
      const points = payloadData.stages[key].cum_net.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
      add("polyline", {class: `line ${key}`, points});
      if (legend) {
        const item = document.createElement("b");
        const swatch = document.createElement("i");
        swatch.style.background = getComputedStyle(chart.querySelector(`.line.${key}`)).stroke;
        item.append(swatch, `${label} ${formatBps(payloadData.stages[key].total_net)} · ${formatNumber(payloadData.stages[key].total_fills)}건`);
        legend.append(item);
      }
    });

    for (let m = 0; m <= 390; m += 60) {
      const i = Math.min(bins - 1, m / step);
      add("text", {class: "tick", x: x(i), y: H - 14, "text-anchor": "middle"},
        `${String(9 + Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`);
    }
    setText("#intradayCaption", `5분 칸 · 09:00~15:30 · 노란 띠는 09:00~09:10`);
  };

  const renderPage = (data, regimes) => {
    if (data.schema !== "evaluation_trade_replay.v10" || !Array.isArray(data.hierarchy)) {
      throw new Error("지원하지 않는 거래 리플레이 데이터입니다");
    }
    payload = data;
    marketRegimes = regimes.dates || {};
    if (data.initial_window?.schema === "evaluation_trade_window.v1" && data.initial_window?.window_url) {
      windowCache.set(data.initial_window.window_url, data.initial_window);
    }
    algorithms = flattenAlgorithms(data);
    selected = algorithms.find((algorithm) => algorithm.algorithm_id === REQUESTED_ALGORITHM_ID) || algorithms[0];
    if (!selected) throw new Error("표시할 알고리즘이 없습니다");
    renderPageStatus();
    renderSelection(selected);
    renderIntraday(selected);
    if (selected.algorithm_id.startsWith("S11__") && !window.location.hash) {
      requestAnimationFrame(() => $("#ledger").scrollIntoView({ block: "start" }));
    }
    document.querySelectorAll("[data-account-stage]").forEach((button) => {
      button.addEventListener("click", () => {
        accountStage = button.dataset.accountStage;
        renderAccountMetrics(selected);
      });
    });
    document.querySelectorAll("[data-performance-basis]").forEach((button) => {
      button.addEventListener("click", () => {
        performanceBasis = button.dataset.performanceBasis;
        renderAccountMetrics(selected);
      });
    });
    document.querySelectorAll("[data-trade-filter]").forEach((button) => {
      button.addEventListener("click", () => {
        tradeFilter = button.dataset.tradeFilter;
        refreshTradeList();
      });
    });
    document.querySelectorAll("[data-trade-stage]").forEach((button) => {
      button.addEventListener("click", () => {
        tradeStageFilter = button.dataset.tradeStage;
        refreshTradeList();
      });
    });
    $("#tradeSearch").addEventListener("input", (event) => {
      tradeSearchQuery = normalizeSearch(event.currentTarget.value);
      refreshTradeList();
    });
  };

  const loadStaticJson = (url) =>
    fetch(url).then((response) => {
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      return response.json();
    });

  Promise.all([loadStaticJson(DATA_URL), loadStaticJson(SYMBOL_NAME_URL), loadStaticJson(MARKET_REGIME_URL)])
    .then(([data, names, regimes]) => {
      symbolNames = names.names || {};
      renderPage(data, regimes);
    })
    .catch((error) => {
      setText("#dataStatus", "거래 장부 로드 실패");
    });
})();
