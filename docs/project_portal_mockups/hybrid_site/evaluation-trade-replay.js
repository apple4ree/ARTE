(() => {
  "use strict";

  const DATA_URL = "evaluation-trade-replay.json?v=20260831-sandbox11-gbdt-cart-v3";
  const SVG_NS = "http://www.w3.org/2000/svg";
  const SPECIALIST_NAMES = {
    evidence_integrity: "증거 무결성·인과성",
    pnl_ledger: "손익 장부",
    robustness: "강건성·민감도",
    tick_alpha_mechanism: "Tick Alpha 메커니즘",
    fill_selection_queue: "체결 선택·Queue",
    lifecycle_attribution: "진입·청산 Lifecycle",
    applicability_scope: "적용 범위",
  };
  const COLORS = {
    ask: "#e27452",
    bid: "#147d78",
    band: "#d7eeea",
    mid: "#334155",
    signal: "#2563eb",
    fill: "#059669",
    policy: "#d97706",
    exit: "#dc2626",
    grid: "#e8edf3",
  };

  let payload = null;
  let visibleTrades = [];
  let activeIndex = 0;
  let renderToken = 0;
  const windowCache = new Map();
  const reportCache = new Map();
  const catalogCache = new Map();
  let catalogRenderToken = 0;
  const requestedSelection = new URLSearchParams(window.location.search);

  const $ = (selector) => document.querySelector(selector);
  const setText = (selector, value) => {
    const node = $(selector);
    if (node) node.textContent = value;
  };
  const svgNode = (name, attributes = {}) => {
    const node = document.createElementNS(SVG_NS, name);
    Object.entries(attributes).forEach(([key, value]) => {
      node.setAttribute(key, String(value));
    });
    return node;
  };
  const formatNumber = (value, digits = 0) =>
    new Intl.NumberFormat("ko-KR", {
      minimumFractionDigits: digits,
      maximumFractionDigits: digits,
    }).format(Number(value));
  const formatPrice = (value) => `${formatNumber(value, 0)}원`;
  const formatPercent = (value, digits = 1) =>
    `${formatNumber(Number(value) * 100, digits)}%`;
  const formatDate = (value) => {
    const text = String(value);
    return /^\d{8}$/.test(text)
      ? `${text.slice(0, 4)}-${text.slice(4, 6)}-${text.slice(6, 8)}`
      : text;
  };
  const formatBps = (value) => {
    const number = Number(value);
    return `${number >= 0 ? "+" : ""}${formatNumber(number, 2)} bps`;
  };
  const duration = (seconds) => {
    const value = Math.max(0, Number(seconds));
    if (value < 60) return `${formatNumber(value, value % 1 ? 1 : 0)}초`;
    const minutes = Math.floor(value / 60);
    const remainder = Math.round(value % 60);
    return `${minutes}분 ${remainder}초`;
  };
  const predicateText = (predicate) =>
    `${predicate[0]} ${predicate[1]} q${Math.round(Number(predicate[2]) * 100)}`;

  const attachChrome = () => {
    $(".menu")?.addEventListener("click", () => {
      document.body.classList.toggle("nav-open");
    });
    const scrim = document.createElement("div");
    scrim.className = "nav-scrim";
    scrim.addEventListener("click", () => {
      document.body.classList.remove("nav-open");
    });
    document.body.append(scrim);
  };

  const pathData = (points, x, y, field) =>
    points
      .map(
        (point, index) =>
          `${index === 0 ? "M" : "L"}${x(point.i).toFixed(2)},${y(point[field]).toFixed(2)}`,
      )
      .join(" ");

  const polygonData = (points, x, y) => {
    const upper = points.map(
      (point) => `${x(point.i).toFixed(2)},${y(point.ask).toFixed(2)}`,
    );
    const lower = [...points]
      .reverse()
      .map((point) => `${x(point.i).toFixed(2)},${y(point.bid).toFixed(2)}`);
    return [...upper, ...lower].join(" ");
  };

  const markerPoint = (trade, field) => {
    const index = Number(trade[field]);
    return trade.window.points.find((point) => Number(point.i) === index);
  };

  const appendText = (group, text, x, y, attributes = {}) => {
    const node = svgNode("text", { x, y, ...attributes });
    node.textContent = text;
    group.append(node);
    return node;
  };

  const eventMarker = ({
    group,
    x,
    y,
    color,
    label,
    labelY,
    shape,
    anchor = "middle",
  }) => {
    group.append(
      svgNode("line", {
        x1: x,
        x2: x,
        y1: 45,
        y2: 548,
        stroke: color,
        class: "chart-event-line",
      }),
    );
    if (shape === "triangle-up") {
      group.append(
        svgNode("polygon", {
          points: `${x},${y - 9} ${x - 8},${y + 7} ${x + 8},${y + 7}`,
          fill: color,
          stroke: "#fff",
          "stroke-width": 2,
        }),
      );
    } else if (shape === "triangle-down") {
      group.append(
        svgNode("polygon", {
          points: `${x},${y + 9} ${x - 8},${y - 7} ${x + 8},${y - 7}`,
          fill: color,
          stroke: "#fff",
          "stroke-width": 2,
        }),
      );
    } else if (shape === "diamond") {
      group.append(
        svgNode("polygon", {
          points: `${x},${y - 7} ${x + 7},${y} ${x},${y + 7} ${x - 7},${y}`,
          fill: color,
          stroke: "#fff",
          "stroke-width": 2,
        }),
      );
    } else {
      group.append(
        svgNode("circle", {
          cx: x,
          cy: y,
          r: 7,
          fill: color,
          stroke: "#fff",
          "stroke-width": 2,
        }),
      );
    }
    appendText(group, label, x, labelY, {
      fill: color,
      "text-anchor": anchor,
      class: "chart-event-label",
    });
  };

  const drawChart = (trade) => {
    const svg = $("#replayChart");
    const tooltip = $("#chartTooltip");
    svg.replaceChildren();
    tooltip.hidden = true;

    const width = 1120;
    const height = 600;
    const margin = { left: 76, right: 34, top: 78, bottom: 52 };
    const innerWidth = width - margin.left - margin.right;
    const innerHeight = height - margin.top - margin.bottom;
    const points = trade.window.points;
    const startIndex = Number(points[0].i);
    const endIndex = Number(points[points.length - 1].i);
    const prices = points.flatMap((point) => [Number(point.bid), Number(point.ask)]);
    const rawMin = Math.min(...prices);
    const rawMax = Math.max(...prices);
    const padding = Math.max((rawMax - rawMin) * 0.09, rawMax * 0.00035, 1);
    const minPrice = rawMin - padding;
    const maxPrice = rawMax + padding;
    const x = (index) =>
      margin.left +
      ((Number(index) - startIndex) / Math.max(1, endIndex - startIndex)) *
        innerWidth;
    const y = (price) =>
      margin.top +
      ((maxPrice - Number(price)) / Math.max(1, maxPrice - minPrice)) *
        innerHeight;

    const root = svgNode("g");
    svg.append(root);

    const clip = svgNode("clipPath", { id: "plotClip" });
    clip.append(
      svgNode("rect", {
        x: margin.left,
        y: margin.top,
        width: innerWidth,
        height: innerHeight,
      }),
    );
    const defs = svgNode("defs");
    defs.append(clip);
    root.append(defs);

    const plot = svgNode("g", { "clip-path": "url(#plotClip)" });
    root.append(plot);
    const exitX = x(trade.exit_i);
    plot.append(
      svgNode("rect", {
        x: exitX,
        y: margin.top,
        width: Math.max(0, margin.left + innerWidth - exitX),
        height: innerHeight,
        fill: "#f1f5f9",
        opacity: 0.82,
      }),
    );
    const fillX = x(trade.fill_i);
    plot.append(
      svgNode("rect", {
        x: fillX,
        y: margin.top,
        width: Math.max(1, exitX - fillX),
        height: innerHeight,
        fill: "#dbeafe",
        opacity: 0.23,
      }),
    );

    const grid = svgNode("g");
    root.append(grid);
    for (let step = 0; step <= 5; step += 1) {
      const ratio = step / 5;
      const gridY = margin.top + ratio * innerHeight;
      const price = maxPrice - ratio * (maxPrice - minPrice);
      grid.append(
        svgNode("line", {
          x1: margin.left,
          x2: margin.left + innerWidth,
          y1: gridY,
          y2: gridY,
          class: "chart-grid",
        }),
      );
      appendText(grid, formatNumber(price, 0), margin.left - 12, gridY + 4, {
        "text-anchor": "end",
        class: "chart-axis",
      });
    }
    for (let step = 0; step <= 5; step += 1) {
      const ratio = step / 5;
      const point = points[Math.round(ratio * (points.length - 1))];
      const gridX = x(point.i);
      grid.append(
        svgNode("line", {
          x1: gridX,
          x2: gridX,
          y1: margin.top,
          y2: margin.top + innerHeight,
          class: "chart-grid",
        }),
      );
      appendText(grid, point.time, gridX, height - 22, {
        "text-anchor": step === 0 ? "start" : step === 5 ? "end" : "middle",
        class: "chart-axis",
      });
    }
    appendText(grid, "가격 (KRW)", 14, margin.top - 24, {
      class: "chart-note",
    });
    appendText(
      grid,
      "사후 관측 · 평가 전용",
      margin.left + innerWidth - 10,
      margin.top + 20,
      {
        "text-anchor": "end",
        class: "chart-note",
      },
    );

    plot.append(
      svgNode("polygon", {
        points: polygonData(points, x, y),
        fill: COLORS.band,
        opacity: 0.72,
      }),
      svgNode("path", {
        d: pathData(points, x, y, "mid"),
        fill: "none",
        stroke: COLORS.mid,
        "stroke-width": 1.2,
        opacity: 0.42,
      }),
      svgNode("path", {
        d: pathData(points, x, y, "ask"),
        fill: "none",
        stroke: COLORS.ask,
        "stroke-width": 2,
        "stroke-linejoin": "round",
      }),
      svgNode("path", {
        d: pathData(points, x, y, "bid"),
        fill: "none",
        stroke: COLORS.bid,
        "stroke-width": 2.2,
        "stroke-linejoin": "round",
      }),
    );

    if (trade.passive_exit_order_posted) {
      plot.append(
        svgNode("line", {
          x1: x(trade.policy_i),
          x2: exitX,
          y1: y(trade.passive_exit_price),
          y2: y(trade.passive_exit_price),
          stroke: COLORS.policy,
          "stroke-width": 1.5,
          "stroke-dasharray": "7 5",
          opacity: 0.8,
        }),
      );
    }

    const events = svgNode("g");
    root.append(events);
    const signalPoint = markerPoint(trade, "signal_i");
    const policyPoint = markerPoint(trade, "policy_i");
    const policyVisible = Boolean(policyPoint);
    eventMarker({
      group: events,
      x: x(trade.signal_i),
      y: y(signalPoint.mid),
      color: COLORS.signal,
      label: `진입 신호·bid 게시 ${trade.signal_time}`,
      labelY: 18,
      shape: "circle",
      anchor: "start",
    });
    eventMarker({
      group: events,
      x: x(trade.fill_i),
      y: y(trade.entry_price),
      color: COLORS.fill,
      label: `진입 체결 ${trade.fill_time}`,
      labelY: 36,
      shape: "triangle-up",
      anchor: "start",
    });
    if (policyVisible) {
      eventMarker({
        group: events,
        x: x(trade.policy_i),
        y: y(policyPoint.mid),
        color: COLORS.policy,
        label: `청산 신호·ask 게시 ${trade.policy_time}`,
        labelY: 54,
        shape: "diamond",
        anchor:
          x(trade.policy_i) > margin.left + innerWidth * 0.72 ? "end" : "start",
      });
    }
    eventMarker({
      group: events,
      x: x(trade.exit_i),
      y: y(trade.exit_price),
      color: COLORS.exit,
      label:
        trade.exit_mode === "taker"
          ? `Fallback 청산 ${trade.exit_time}`
          : `청산 ${trade.exit_time}`,
      labelY: policyVisible ? 72 : 54,
      shape: "triangle-down",
      anchor:
        x(trade.exit_i) > margin.left + innerWidth * 0.72 ? "end" : "start",
    });

    const hover = svgNode("g", { visibility: "hidden" });
    const hoverLine = svgNode("line", {
      y1: margin.top,
      y2: margin.top + innerHeight,
      stroke: "#64748b",
      "stroke-width": 1,
      "stroke-dasharray": "3 3",
    });
    const hoverBid = svgNode("circle", {
      r: 4,
      fill: COLORS.bid,
      stroke: "#fff",
      "stroke-width": 1.5,
    });
    const hoverAsk = svgNode("circle", {
      r: 4,
      fill: COLORS.ask,
      stroke: "#fff",
      "stroke-width": 1.5,
    });
    hover.append(hoverLine, hoverBid, hoverAsk);
    root.append(hover);

    svg.onmousemove = (event) => {
      const rect = svg.getBoundingClientRect();
      const localX = ((event.clientX - rect.left) / rect.width) * width;
      if (localX < margin.left || localX > margin.left + innerWidth) {
        hover.setAttribute("visibility", "hidden");
        tooltip.hidden = true;
        return;
      }
      const ratio = (localX - margin.left) / innerWidth;
      const index = Math.max(
        0,
        Math.min(points.length - 1, Math.round(ratio * (points.length - 1))),
      );
      const point = points[index];
      const hoverX = x(point.i);
      hover.setAttribute("visibility", "visible");
      hoverLine.setAttribute("x1", hoverX);
      hoverLine.setAttribute("x2", hoverX);
      hoverBid.setAttribute("cx", hoverX);
      hoverBid.setAttribute("cy", y(point.bid));
      hoverAsk.setAttribute("cx", hoverX);
      hoverAsk.setAttribute("cy", y(point.ask));
      tooltip.innerHTML = `<b>${point.time} · tick ${point.relative_tick >= 0 ? "+" : ""}${point.relative_tick}</b><span>Ask ${formatPrice(point.ask)}</span><span>Bid ${formatPrice(point.bid)}</span><span>Spread ${formatPrice(point.ask - point.bid)}</span>`;
      tooltip.hidden = false;
      const tooltipX = Math.min(rect.width - 190, Math.max(8, event.clientX - rect.left));
      const tooltipY = Math.min(rect.height - 44, Math.max(44, event.clientY - rect.top));
      tooltip.style.left = `${tooltipX}px`;
      tooltip.style.top = `${tooltipY}px`;
    };
    svg.onmouseleave = () => {
      hover.setAttribute("visibility", "hidden");
      tooltip.hidden = true;
    };
  };

  const setOptions = (select, rows, preferredValue, labelFor) => {
    select.replaceChildren(
      ...rows.map((row) => {
        const option = document.createElement("option");
        option.value = String(row.id);
        option.textContent = labelFor(row);
        return option;
      }),
    );
    const preferred = String(preferredValue || "");
    select.value = rows.some((row) => String(row.id) === preferred)
      ? preferred
      : String(rows[0]?.id || "");
    select.disabled = rows.length <= 1;
  };

  const selectedGroup = () =>
    payload.hierarchy.find((row) => String(row.id) === $("#groupSelect").value);
  const selectedWindow = () =>
    selectedGroup()?.windows.find(
      (row) => String(row.id) === $("#windowSelect").value,
    );
  const selectedAlgorithm = () =>
    selectedWindow()?.algorithms.find(
      (row) => String(row.algorithm_id) === $("#algorithmSelect").value,
    );
  const selectedSymbol = () =>
    selectedAlgorithm()?.symbols.find(
      (row) => String(row.id) === $("#symbolSelect").value,
    );

  const updateUrl = (trade) => {
    const url = new URL(window.location.href);
    url.searchParams.set("group", $("#groupSelect").value);
    url.searchParams.set("window", $("#windowSelect").value);
    url.searchParams.set("algorithm", $("#algorithmSelect").value);
    url.searchParams.set("symbol", $("#symbolSelect").value);
    url.searchParams.set("result", $("#tradeResultFilter").value);
    url.searchParams.set("trade", trade.trade_id);
    window.history.replaceState({}, "", url);
  };

  const statusClass = (status) =>
    String(status || "UNKNOWN")
      .toLowerCase()
      .replace(/[^a-z]+/g, "-");

  const setEvaluationStatus = (selector, status) => {
    const node = $(selector);
    if (!node) return;
    node.textContent = status || "UNKNOWN";
    node.className = `evaluation-status ${statusClass(status)}`;
  };

  const clampRatio = (value) =>
    Math.max(0, Math.min(1, Number.isFinite(Number(value)) ? Number(value) : 0));

  const setRatioBar = (barSelector, valueSelector, row) => {
    const groups = Number(row?.groups || 0);
    const positive = Number(row?.positive_groups || 0);
    const ratio = groups > 0 ? clampRatio(positive / groups) : 0;
    const bar = $(barSelector);
    if (bar) bar.style.width = `${ratio * 100}%`;
    setText(valueSelector, `${formatNumber(positive)}/${formatNumber(groups)}`);
  };

  const setDivergingBar = (selector, value, scale) => {
    const bar = $(selector);
    if (!bar) return;
    const numeric = Number(value || 0);
    const width = Math.min(50, Math.abs(numeric) / Math.max(scale, 1) * 48);
    bar.style.width = `${width}%`;
    bar.style.left = numeric >= 0 ? "50%" : `${50 - width}%`;
    bar.className = `value ${numeric >= 0 ? "positive" : "negative"}`;
  };

  const setEvidenceFlag = (selector, label, isMet, metText, missingText) => {
    const node = $(selector);
    if (!node) return;
    node.textContent = `${label} ${isMet ? metText : missingText}`;
    node.className = isMet ? "met" : "";
  };

  const element = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  };

  const loadEvaluationReport = async (url) => {
    const version = encodeURIComponent(payload?.created_at || "current");
    const requestUrl = `${url}${url.includes("?") ? "&" : "?"}v=${version}`;
    if (!reportCache.has(requestUrl)) {
      reportCache.set(
        requestUrl,
        fetch(requestUrl).then((response) => {
          if (!response.ok) {
            throw new Error(`전문 HTTP ${response.status}`);
          }
          return response.json();
        }),
      );
    }
    return reportCache.get(requestUrl);
  };

  const loadAlgorithmCatalog = async (algorithm) => {
    if (algorithm._catalogLoaded) {
      return { symbols: algorithm.symbols || [] };
    }
    if (!algorithm.trade_catalog_url) {
      algorithm._catalogLoaded = true;
      return { symbols: algorithm.symbols || [] };
    }
    const version = encodeURIComponent(payload?.created_at || "current");
    const requestUrl =
      `${algorithm.trade_catalog_url}` +
      `${algorithm.trade_catalog_url.includes("?") ? "&" : "?"}v=${version}`;
    if (!catalogCache.has(requestUrl)) {
      catalogCache.set(
        requestUrl,
        fetch(requestUrl).then(async (response) => {
          if (!response.ok) {
            throw new Error(`거래 목록 HTTP ${response.status}`);
          }
          const catalog = await response.json();
          if (
            catalog.schema !== "evaluation_trade_algorithm_catalog.v1" ||
            catalog.algorithm_id !== algorithm.algorithm_id
          ) {
            throw new Error("알고리즘 거래 목록 계약이 일치하지 않습니다");
          }
          return catalog;
        }),
      );
    }
    const catalog = await catalogCache.get(requestUrl);
    algorithm.symbols = catalog.symbols || [];
    algorithm._catalogLoaded = true;
    return catalog;
  };

  const appendEvidenceRows = (container, rows) => {
    const section = element("section", "full-report-section");
    section.append(
      element("h4", "", `근거 원문 · evidence ${formatNumber(rows.length)}건`),
    );
    const list = element("div", "full-evidence-list");
    rows.forEach((row) => {
      const item = document.createElement("article");
      item.append(
        element("code", "", row.path || "경로 없음"),
        element("p", "", row.observation || "관측 원문 없음"),
      );
      list.append(item);
    });
    section.append(list);
    container.append(section);
  };

  const appendTextList = (container, title, values, className = "") => {
    if (!values?.length) return;
    const section = element("section", `full-report-section ${className}`.trim());
    section.append(element("h4", "", `${title} · ${formatNumber(values.length)}건`));
    const list = document.createElement("ol");
    values.forEach((value) => list.append(element("li", "", value)));
    section.append(list);
    container.append(section);
  };

  const appendFindings = (container, findings) => {
    if (!findings?.length) return;
    const section = element("section", "full-report-section full-findings");
    section.append(
      element("h4", "", `상세 Findings · ${formatNumber(findings.length)}건`),
    );
    const list = element("div", "full-finding-list");
    findings.forEach((finding, index) => {
      const item = document.createElement("article");
      const head = document.createElement("header");
      head.append(
        element("span", "", `${formatNumber(index + 1)} · ${finding.kind}`),
        element("strong", "", finding.topic),
      );
      item.append(
        head,
        element("p", "finding-statement", finding.statement),
      );
      if (finding.evidence?.length) {
        const evidence = element("div", "finding-evidence");
        finding.evidence.forEach((row) => {
          const line = document.createElement("div");
          line.append(
            element("code", "", row.path),
            element("p", "", row.observation),
          );
          evidence.append(line);
        });
        item.append(evidence);
      }
      item.append(
        element("p", "finding-why", `왜 중요한가 · ${finding.why_it_matters}`),
      );
      if (finding.caveats?.length) {
        const caveats = document.createElement("ul");
        caveats.className = "finding-caveats";
        finding.caveats.forEach((value) => {
          caveats.append(element("li", "", value));
        });
        item.append(caveats);
      }
      list.append(item);
    });
    section.append(list);
    container.append(section);
  };

  const renderFullReport = (container, bundle, report) => {
    container.replaceChildren();
    const meta = element("div", "full-report-meta");
    meta.append(
      element("span", "", `SOURCE ${bundle.source_schema || report.schema}`),
      element("span", "", `${report.status} · ${report.role_id}`),
      element("span", "", "연구 범위 전문 · 평가 범위 밖 문장 제외"),
    );
    container.append(meta);
    appendFindings(container, report.findings || []);
    if (report.evidence?.length) {
      appendEvidenceRows(container, report.evidence);
    }
    appendTextList(container, "연구상 한계", report.limitations, "is-limitations");
    appendTextList(
      container,
      "누락된 연구 증거",
      report.missing_evidence,
      "is-missing",
    );

    const raw = document.createElement("details");
    raw.className = "full-report-raw";
    raw.append(
      element("summary", "", "구조화 전문 JSON 보기"),
      element("pre", "", JSON.stringify(report, null, 2)),
    );
    container.append(raw);
  };

  const renderEvaluationSummary = (algorithm) => {
    const evaluation = algorithm.evaluation_summary;
    if (!evaluation) {
      setText("#evaluationTitle", "공용 평가 요약이 없습니다");
      setText("#evaluationSummary", "선택한 알고리즘의 team_result가 연결되지 않았습니다.");
      setText("#evaluationSummaryKo", "연결된 한국어 요약이 없습니다.");
      setText("#evaluationSpecialistCount", "0 agents");
      $("#specialistStatuses")?.replaceChildren();
      return;
    }
    const synthesis = evaluation.synthesis || {};
    const authority = synthesis.authority || {};
    const ledger = evaluation.ledger || {};
    const robustness = evaluation.robustness || {};
    const boundary = evaluation.evidence_boundary || {};
    const specialists = evaluation.specialists || [];
    const isPending = algorithm.evaluation_state === "pending_full_team";

    setEvaluationStatus("#evaluationStatus", synthesis.status);
    setText(
      "#evaluationTitle",
      isPending
        ? `${algorithm.evaluation_label} · 공용 7-Agent 평가 대기`
        : `${algorithm.evaluation_label} · 공용 연구 평가 종합 요약`,
    );
    const summaryNode = $("#evaluationSummary");
    summaryNode.textContent = synthesis.summary || "요약 없음";
    summaryNode.title = synthesis.summary || "";
    const summaryKoNode = $("#evaluationSummaryKo");
    summaryKoNode.textContent = synthesis.summary_ko || "한국어 번역 없음";
    summaryKoNode.title = synthesis.summary_ko || "";
    setText("#evaluationPromotion", authority.promotion || "unknown");
    setText("#evaluationGateOverride", authority.gate_override || "unknown");
    setText(
      "#evaluationSpecialistCount",
      isPending
        ? `${formatNumber(specialists.length)}/7 agents · 대기`
        : `${formatNumber(specialists.length)} agents`,
    );

    const specialistContainer = $("#specialistStatuses");
    specialistContainer.replaceChildren(
      ...specialists.map((report, index) => {
        const card = document.createElement("article");
        card.className = "specialist-report";

        const header = document.createElement("header");
        const identity = document.createElement("div");
        identity.className = "specialist-identity";
        const role = document.createElement("span");
        role.textContent =
          `AGENT ${String(index + 1).padStart(2, "0")} · ${report.role_id}`;
        const title = document.createElement("h3");
        title.textContent =
          SPECIALIST_NAMES[report.role_id] || report.role_id;
        identity.append(role, title);
        const status = document.createElement("strong");
        status.textContent = report.status;
        status.className = `evaluation-status ${statusClass(report.status)}`;
        header.append(identity, status);

        const original = document.createElement("div");
        original.className = "evaluation-summary-copy original";
        const originalLabel = document.createElement("span");
        originalLabel.textContent = "영문 연구 진단 · summary";
        const originalText = document.createElement("p");
        originalText.textContent = report.summary || "영문 요약 없음";
        original.append(originalLabel, originalText);

        const translation = document.createElement("div");
        translation.className = "evaluation-summary-copy translation";
        const translationLabel = document.createElement("span");
        translationLabel.textContent = "한국어 번역 · summary_ko";
        const translationText = document.createElement("p");
        translationText.textContent =
          report.summary_ko || "한국어 번역 없음";
        translation.append(translationLabel, translationText);

        const scope = document.createElement("small");
        scope.className = "evaluation-summary-scope";
        scope.textContent =
          "위 내용은 한 단락 요약입니다. 아래 버튼에서 연구 범위 전문을 확인할 수 있습니다.";

        const actions = element("div", "specialist-report-actions");
        const fullButton = element("button", "", "전문 보기");
        fullButton.type = "button";
        fullButton.setAttribute("aria-expanded", "false");
        const fullReport = element("div", "specialist-full-report");
        fullReport.hidden = true;
        let loaded = false;
        fullButton.addEventListener("click", async () => {
          const opening = fullReport.hidden;
          if (!opening) {
            fullReport.hidden = true;
            card.classList.remove("is-expanded");
            fullButton.textContent = "전문 보기";
            fullButton.setAttribute("aria-expanded", "false");
            return;
          }
          fullReport.hidden = false;
          card.classList.add("is-expanded");
          fullButton.textContent = loaded ? "전문 닫기" : "전문 불러오는 중…";
          fullButton.setAttribute("aria-expanded", "true");
          if (loaded) return;
          fullButton.disabled = true;
          try {
            if (!algorithm.evaluation_report_url) {
              throw new Error("연결된 전문 artifact가 없습니다.");
            }
            const bundle = await loadEvaluationReport(
              algorithm.evaluation_report_url,
            );
            const full = (bundle.specialists || []).find(
              (item) => item.role_id === report.role_id,
            );
            if (!full) {
              throw new Error(`${report.role_id} 전문이 없습니다.`);
            }
            renderFullReport(fullReport, bundle, full);
            loaded = true;
            fullButton.textContent = "전문 닫기";
          } catch (error) {
            fullReport.replaceChildren(
              element(
                "p",
                "full-report-error",
                `전문을 불러오지 못했습니다: ${error.message}`,
              ),
            );
            fullReport.hidden = true;
            card.classList.remove("is-expanded");
            fullButton.setAttribute("aria-expanded", "false");
            fullButton.textContent = "다시 시도";
          } finally {
            fullButton.disabled = false;
          }
        });
        actions.append(fullButton);

        card.append(
          header,
          original,
          translation,
          scope,
          actions,
          fullReport,
        );
        return card;
      }),
    );

    setEvaluationStatus(
      "#evaluationRobustnessStatus",
      robustness.status || "UNKNOWN",
    );
    const fillRate = clampRatio(ledger.fill_rate);
    const fillDonut = $("#evaluationFillDonut");
    fillDonut.style.setProperty("--fill-angle", `${fillRate * 360}deg`);
    fillDonut.setAttribute(
      "aria-label",
      `Attempt ${formatNumber(ledger.attempts)}건 중 ${formatNumber(ledger.fills)}건 체결, 체결률 ${formatPercent(fillRate)}`,
    );
    setText("#evaluationFillRate", formatPercent(fillRate));
    setText("#evaluationAttempts", `${formatNumber(ledger.attempts)} attempts`);
    setText("#evaluationFills", formatNumber(ledger.fills));
    setText("#evaluationUnfilled", formatNumber(ledger.unfilled));

    const decidedTrades = Number(ledger.wins || 0) + Number(ledger.losses || 0);
    const winRatio =
      decidedTrades > 0 ? clampRatio(Number(ledger.wins || 0) / decidedTrades) : 0;
    const winsBar = $("#evaluationWinsBar");
    const lossesBar = $("#evaluationLossesBar");
    winsBar.style.width = `${winRatio * 100}%`;
    lossesBar.style.width = `${(1 - winRatio) * 100}%`;
    winsBar.parentElement.setAttribute(
      "aria-label",
      `승 ${formatNumber(ledger.wins)}건, 패 ${formatNumber(ledger.losses)}건`,
    );
    setText("#evaluationWins", formatNumber(ledger.wins));
    setText("#evaluationLosses", formatNumber(ledger.losses));
    setText(
      "#evaluationProfitFactor",
      `PF ${formatNumber(ledger.profit_factor, 3)}`,
    );

    setRatioBar("#evaluationDateBar", "#evaluationDateRatio", robustness.by_date);
    setRatioBar(
      "#evaluationSymbolBar",
      "#evaluationSymbolRatio",
      robustness.by_symbol,
    );
    setRatioBar(
      "#evaluationRegimeBar",
      "#evaluationRegimeRatio",
      robustness.by_regime,
    );

    const totalNet = Number(ledger.net_bps || 0);
    const withoutTop = Number(robustness.net_without_top_trade || 0);
    const divergingScale = Math.max(Math.abs(totalNet), Math.abs(withoutTop), 1);
    setDivergingBar("#evaluationNetTotalBar", totalNet, divergingScale);
    setDivergingBar(
      "#evaluationConcentrationBar",
      withoutTop,
      divergingScale,
    );
    const netTotal = $("#evaluationNetTotal");
    netTotal.textContent = formatBps(totalNet);
    netTotal.className = totalNet >= 0 ? "positive" : "negative";
    const concentration = $("#evaluationConcentration");
    concentration.textContent = formatBps(withoutTop);
    concentration.className =
      withoutTop >= 0 ? "positive" : "negative";

    setEvidenceFlag(
      "#evaluationSealedHoldout",
      "Sealed holdout",
      boundary.sealed_holdout_present,
      "있음",
      "없음",
    );
    setEvidenceFlag(
      "#evaluationMultipleTesting",
      "Multiple-testing",
      boundary.multiple_testing_correction_documented,
      "보정",
      "미보정",
    );
    const missingEvidence = $("#evaluationMissingEvidence");
    const missingCount = (boundary.missing_evidence || []).length;
    missingEvidence.textContent = `미충족 ${formatNumber(missingCount)}건`;
    missingEvidence.className = missingCount === 0 ? "met" : "";
  };

  const renderAlgorithmSummary = (algorithm) => {
    const profit = algorithm.profit_check || {};
    setText(
      "#selectedAlgorithmTitle",
      `${algorithm.group_id} › ${algorithm.window_id} › ${algorithm.evaluation_label} · ${String(algorithm.package_content_hash).slice(0, 8)}`,
    );
    setText(
      "#selectedAlgorithmProfit",
      `${formatNumber(algorithm.attempts)} attempts · ${formatNumber(algorithm.modeled_entry_fills)} entry fills · ${formatBps(profit.sum_queue_net_bps)} total · ${formatBps(profit.mean_queue_net_bps_per_attempt)}/attempt · maker ${formatNumber(algorithm.maker_exits)} · taker ${formatNumber(algorithm.taker_exits)}`,
    );
    renderEvaluationSummary(algorithm);
  };

  const renderTrade = (trade, algorithm) => {
    const isMaker = trade.exit_mode === "maker";
    setText(
      "#tradeCategory",
      `${algorithm.group_id} › ${algorithm.window_id} › ${trade.symbol} › ${isMaker ? "Maker" : "Taker"}`,
    );
    setText(
      "#tradeTitle",
      `${algorithm.evaluation_label} · ${trade.symbol} · ${formatDate(trade.date)} · ${trade.signal_time} 신호`,
    );
    const net = $("#tradeNet");
    net.textContent = formatBps(trade.stored_net_bps);
    net.className = Number(trade.stored_net_bps) >= 0 ? "positive" : "negative";
    setText("#tradeFillDelay", duration(trade.signal_to_fill_seconds));
    setText("#tradeHold", duration(trade.hold_seconds));
    setText("#tradeExitMode", isMaker ? "Maker" : "Taker");
    setText(
      "#tradeExitDetail",
      isMaker
        ? "청산 신호에서 ask 게시 후 Maker 체결"
        : "청산 신호에서 ask 게시 후 bid fallback",
    );
    setText(
      "#tradeWindowCaption",
      `${formatDate(trade.date)} ${trade.window.points[0].time}–${trade.window.points.at(-1).time} · ${formatNumber(trade.window.points.length)} reconstructed ticks`,
    );
    setText(
      "#entryRule",
      algorithm.entry_structure.map(predicateText).join(" ∧ "),
    );
    setText(
      "#exitRule",
      algorithm.exit_rule.length
        ? algorithm.exit_rule.map(predicateText).join(" ∧ ")
        : "고정 fallback",
    );
    setText("#sourceRun", algorithm.path);
    drawChart(trade);
  };

  const renderWindowError = (message) => {
    const svg = $("#replayChart");
    svg.replaceChildren();
    const errorText = svgNode("text", {
      x: 560,
      y: 290,
      "text-anchor": "middle",
      fill: "#b42318",
      class: "chart-event-label",
    });
    errorText.textContent = message;
    svg.append(errorText);
  };

  const renderSelectedTrade = async () => {
    const tradeId = $("#tradeSelect").value;
    activeIndex = Math.max(
      0,
      visibleTrades.findIndex((row) => row.trade_id === tradeId),
    );
    const trade = visibleTrades[activeIndex];
    const algorithm = selectedAlgorithm();
    if (!trade || !algorithm) return;
    renderAlgorithmSummary(algorithm);
    updateUrl(trade);
    $("#previousTrade").disabled = visibleTrades.length <= 1;
    $("#nextTrade").disabled = visibleTrades.length <= 1;
    setText(
      "#tradeTitle",
      `${trade.symbol} · ${formatDate(trade.date)} ${trade.signal_time} 경로를 불러오는 중`,
    );
    const token = ++renderToken;
    try {
      let windowArtifact = windowCache.get(trade.window_url);
      if (!windowArtifact) {
        const windowUrl = new URL(trade.window_url, window.location.href);
        windowUrl.searchParams.set("v", payload.created_at);
        const response = await fetch(windowUrl);
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        windowArtifact = await response.json();
        if (
          windowArtifact.schema !== "evaluation_trade_window.v1" ||
          windowArtifact.trade_id !== trade.trade_id
        ) {
          throw new Error("거래 경로 artifact 계약이 일치하지 않습니다");
        }
        windowCache.set(trade.window_url, windowArtifact);
      }
      if (token !== renderToken) return;
      renderTrade({ ...trade, window: windowArtifact.window }, algorithm);
    } catch (error) {
      if (token !== renderToken) return;
      setText("#tradeTitle", `${trade.symbol} 거래 경로 로드 실패`);
      renderWindowError(`거래 경로를 불러오지 못했습니다: ${error.message}`);
    }
  };

  const populateTrades = (preferredTrade) => {
    const symbol = selectedSymbol();
    const allTrades = symbol?.trades || [];
    const resultFilter = $("#tradeResultFilter");
    const matchesResult = (trade) => {
      const net = Number(trade.stored_net_bps);
      if (resultFilter.value === "profit") return net > 0;
      if (resultFilter.value === "loss") return net < 0;
      return true;
    };
    visibleTrades = allTrades.filter(matchesResult);
    if (visibleTrades.length === 0 && allTrades.length > 0) {
      resultFilter.value = "all";
      visibleTrades = allTrades;
    }
    setOptions(
      $("#tradeSelect"),
      visibleTrades.map((trade) => ({ ...trade, id: trade.trade_id })),
      preferredTrade,
      (trade) =>
        `${trade.exit_mode === "maker" ? "Maker" : "Taker"} · ${formatDate(trade.date)} ${trade.signal_time} → ${trade.exit_time} · ${formatBps(trade.stored_net_bps)} · ${duration(trade.hold_seconds)}`,
    );
    renderSelectedTrade();
  };

  const populateSymbols = async (preferredSymbol, preferredTrade) => {
    const algorithm = selectedAlgorithm();
    if (!algorithm) return;
    const token = ++catalogRenderToken;
    const symbolSelect = $("#symbolSelect");
    const tradeSelect = $("#tradeSelect");
    symbolSelect.disabled = true;
    tradeSelect.disabled = true;
    symbolSelect.replaceChildren(
      new Option("알고리즘 거래 목록 불러오는 중…", ""),
    );
    tradeSelect.replaceChildren(new Option("거래 목록 대기", ""));
    try {
      const catalog = await loadAlgorithmCatalog(algorithm);
      if (
        token !== catalogRenderToken ||
        selectedAlgorithm()?.algorithm_id !== algorithm.algorithm_id
      ) {
        return;
      }
      setOptions(
        symbolSelect,
        catalog.symbols || [],
        preferredSymbol,
        (symbol) => `${symbol.label} · ${formatNumber(symbol.trade_count)}개 구간`,
      );
      symbolSelect.disabled = false;
      tradeSelect.disabled = false;
      populateTrades(preferredTrade);
    } catch (error) {
      if (token !== catalogRenderToken) return;
      symbolSelect.replaceChildren(new Option("거래 목록 로드 실패", ""));
      tradeSelect.replaceChildren(new Option("거래 목록 로드 실패", ""));
      setText("#tradeTitle", `알고리즘 거래 목록을 불러오지 못했습니다: ${error.message}`);
    }
  };

  const populateAlgorithms = (
    preferredAlgorithm,
    preferredSymbol,
    preferredTrade,
  ) => {
    const evaluationWindow = selectedWindow();
    setOptions(
      $("#algorithmSelect"),
      (evaluationWindow?.algorithms || []).map((algorithm) => ({
        ...algorithm,
        id: algorithm.algorithm_id,
      })),
      preferredAlgorithm,
      (algorithm) =>
        `${algorithm.evaluation_label} · ${String(algorithm.package_content_hash).slice(0, 8)} · ${formatBps(algorithm.profit_check.sum_queue_net_bps)} total`,
    );
    populateSymbols(preferredSymbol, preferredTrade);
  };

  const populateWindows = (
    preferredWindow,
    preferredAlgorithm,
    preferredSymbol,
    preferredTrade,
  ) => {
    const group = selectedGroup();
    setOptions(
      $("#windowSelect"),
      group?.windows || [],
      preferredWindow,
      (evaluationWindow) =>
        `${evaluationWindow.label} · ${formatNumber(evaluationWindow.profitable_algorithm_count)}개 수익 알고리즘 · ${formatNumber(evaluationWindow.trade_count)}개 구간`,
    );
    populateAlgorithms(preferredAlgorithm, preferredSymbol, preferredTrade);
  };

  const populateGroups = (
    preferredGroup,
    preferredWindow,
    preferredAlgorithm,
    preferredSymbol,
    preferredTrade,
  ) => {
    setOptions(
      $("#groupSelect"),
      payload.hierarchy,
      preferredGroup,
      (group) =>
        `${group.label} · ${formatNumber(group.evaluation_window_count)}개 window · ${formatNumber(group.profitable_algorithm_count)}개 수익 알고리즘`,
    );
    populateWindows(
      preferredWindow,
      preferredAlgorithm,
      preferredSymbol,
      preferredTrade,
    );
  };

  const attachSelectionEvents = () => {
    $("#groupSelect").onchange = () => populateWindows();
    $("#windowSelect").onchange = () => populateAlgorithms();
    $("#algorithmSelect").onchange = () => populateSymbols();
    $("#symbolSelect").onchange = () => populateTrades();
    $("#tradeResultFilter").onchange = () => populateTrades();
    $("#tradeSelect").onchange = () => renderSelectedTrade();
    $("#previousTrade").onclick = () => {
      activeIndex = (activeIndex - 1 + visibleTrades.length) % visibleTrades.length;
      $("#tradeSelect").value = visibleTrades[activeIndex].trade_id;
      renderSelectedTrade();
    };
    $("#nextTrade").onclick = () => {
      activeIndex = (activeIndex + 1) % visibleTrades.length;
      $("#tradeSelect").value = visibleTrades[activeIndex].trade_id;
      renderSelectedTrade();
    };
  };

  const renderPage = (data) => {
    payload = data;
    if (
      data.initial_window?.schema === "evaluation_trade_window.v1" &&
      data.initial_window?.window_url
    ) {
      windowCache.set(data.initial_window.window_url, data.initial_window);
    }
    setText(
      "#runAdapter",
      `${formatNumber(data.population.profitable_algorithms)}개 수익 알고리즘 · Maker + Taker`,
    );
    setText(
      "#runHash",
      `${data.filter.experiment_start_date}—${data.filter.experiment_end_date}`,
    );
    const createdAt = new Date(data.created_at);
    setText(
      "#globalUpdated",
      Number.isNaN(createdAt.getTime())
        ? "Artifact 저장됨"
        : `Artifact ${createdAt.toLocaleTimeString("ko-KR", {
            hour: "2-digit",
            minute: "2-digit",
            hour12: false,
          })}`,
    );
    setText("#populationGroups", formatNumber(data.population.profitable_groups));
    setText(
      "#populationWindows",
      formatNumber(data.population.evaluation_windows),
    );
    setText(
      "#populationAlgorithms",
      formatNumber(data.population.profitable_algorithms),
    );
    setText("#populationTrades", formatNumber(data.population.trade_intervals));
    setText(
      "#populationNegative",
      formatNumber(data.population.negative_trade_intervals),
    );
    setText(
      "#excludedAlgorithmCount",
      formatNumber(data.population.unprofitable_excluded_algorithms),
    );
    setText(
      "#excludedExperimentCount",
      formatNumber(data.population.taker_contract_excluded_experiments),
    );
    setText(
      "#includedMakerCount",
      formatNumber(data.population.maker_completed_trades),
    );
    setText(
      "#includedTakerCount",
      formatNumber(data.population.taker_completed_trades),
    );
    setText(
      "#evaluatedAlgorithmCount",
      formatNumber(data.population.full_team_evaluated_algorithms),
    );
    setText(
      "#pendingAlgorithmCount",
      formatNumber(data.population.full_team_pending_algorithms),
    );
    const requestedResult = requestedSelection.get("result");
    $("#tradeResultFilter").value = ["all", "profit", "loss"].includes(
      requestedResult,
    )
      ? requestedResult
      : "all";
    attachSelectionEvents();
    populateGroups(
      requestedSelection.get("group"),
      requestedSelection.get("window"),
      requestedSelection.get("algorithm"),
      requestedSelection.get("symbol"),
      requestedSelection.get("trade"),
    );
  };

  attachChrome();
  fetch(DATA_URL)
    .then((response) => {
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      return response.json();
    })
    .then((data) => {
      if (data.schema !== "evaluation_trade_replay.v10") {
        throw new Error(`지원하지 않는 schema: ${data.schema}`);
      }
      if (
        !Array.isArray(data.hierarchy) ||
        data.hierarchy.length === 0 ||
        Number(data.population.trade_intervals) === 0
      ) {
        throw new Error("표시할 수익 알고리즘 거래가 없습니다");
      }
      renderPage(data);
    })
    .catch((error) => {
      const workbench = $(".replay-workbench");
      workbench.innerHTML = `<div class="error-card panel">거래 리플레이를 불러오지 못했습니다: ${error.message}</div>`;
    });
})();
