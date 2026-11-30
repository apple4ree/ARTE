(function () {
  "use strict";

  const SVG_NS = "http://www.w3.org/2000/svg";
  const data = window.QUANT_DATA;

  function svg(tag, attributes) {
    const node = document.createElementNS(SVG_NS, tag);
    Object.entries(attributes || {}).forEach(([key, value]) => node.setAttribute(key, value));
    return node;
  }

  function clear(element) {
    element.replaceChildren();
    element.classList.add("q-chart");
  }

  function extent(values) {
    return [Math.min(...values), Math.max(...values)];
  }

  function scale(value, domainMin, domainMax, rangeMin, rangeMax) {
    if (domainMax === domainMin) return (rangeMin + rangeMax) / 2;
    return rangeMin + ((value - domainMin) / (domainMax - domainMin)) * (rangeMax - rangeMin);
  }

  function pathFor(values, x, y) {
    return values.map((value, index) => `${index ? "L" : "M"}${x(index).toFixed(2)},${y(value).toFixed(2)}`).join(" ");
  }

  function textNode(x, y, text, className, anchor) {
    const node = svg("text", { x, y, class: className || "axis-label", "text-anchor": anchor || "start" });
    node.textContent = text;
    return node;
  }

  function tooltip(element) {
    const node = document.createElement("div");
    node.className = "q-chart-tooltip";
    node.setAttribute("role", "tooltip");
    element.appendChild(node);
    return node;
  }

  function equity(element, options) {
    clear(element);
    const settings = Object.assign({ range: "all", series: ["net", "benchmark"], height: 340, compact: false }, options);
    const rangeCount = settings.range === "3m" ? 90 : settings.range === "1y" ? 260 : data.equity.length;
    const rows = data.equity.slice(-rangeCount);
    const width = 1000;
    const height = settings.height;
    const margin = settings.compact ? { top: 12, right: 10, bottom: 20, left: 10 } : { top: 18, right: 62, bottom: 30, left: 12 };
    const plotRight = width - margin.right;
    const plotBottom = height - margin.bottom;
    const allValues = settings.series.flatMap((key) => rows.map((row) => row[key]));
    const [rawMin, rawMax] = extent(allValues);
    const pad = (rawMax - rawMin) * .12 || 5;
    const min = rawMin - pad;
    const max = rawMax + pad;
    const x = (index) => scale(index, 0, rows.length - 1, margin.left, plotRight);
    const y = (value) => scale(value, min, max, plotBottom, margin.top);
    const root = svg("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": "누적 성과 곡선" });

    const defs = svg("defs");
    const gradient = svg("linearGradient", { id: `eq-fill-${element.id || Math.random().toString(16).slice(2)}`, x1: "0", y1: "0", x2: "0", y2: "1" });
    gradient.append(svg("stop", { offset: "0%", "stop-color": "var(--chart-net, #20a06b)", "stop-opacity": ".22" }), svg("stop", { offset: "100%", "stop-color": "var(--chart-net, #20a06b)", "stop-opacity": "0" }));
    defs.appendChild(gradient);
    root.appendChild(defs);

    if (!settings.compact) {
      for (let tick = 0; tick < 5; tick += 1) {
        const value = min + ((max - min) * tick) / 4;
        const yy = y(value);
        root.appendChild(svg("line", { x1: margin.left, y1: yy, x2: plotRight, y2: yy, class: "grid-line" }));
        root.appendChild(textNode(width - 4, yy + 3, `${value.toFixed(0)}`, "axis-label", "end"));
      }
      [0, Math.floor((rows.length - 1) / 2), rows.length - 1].forEach((index, tickIndex) => {
        root.appendChild(textNode(x(index), height - 7, rows[index].date.slice(0, 7), "axis-label", tickIndex === 0 ? "start" : tickIndex === 2 ? "end" : "middle"));
      });
    }

    const colors = { net: "var(--chart-net, #20a06b)", gross: "var(--chart-gross, #8ebc38)", benchmark: "var(--chart-benchmark, #8c9298)" };
    if (settings.series.includes("net") && settings.fill !== false) {
      const area = `${pathFor(rows.map((row) => row.net), x, y)} L${x(rows.length - 1)},${plotBottom} L${x(0)},${plotBottom} Z`;
      root.appendChild(svg("path", { d: area, fill: `url(#${gradient.id})` }));
    }
    settings.series.forEach((key) => {
      root.appendChild(svg("path", {
        d: pathFor(rows.map((row) => row[key]), x, y),
        fill: "none",
        stroke: colors[key],
        "stroke-width": key === "net" ? 2.4 : 1.4,
        "stroke-dasharray": key === "gross" ? "5 4" : "none",
        "vector-effect": "non-scaling-stroke"
      }));
    });

    const guide = svg("line", { x1: 0, y1: margin.top, x2: 0, y2: plotBottom, class: "crosshair" });
    const dot = svg("circle", { cx: 0, cy: 0, r: 4, fill: "var(--chart-net, #20a06b)", stroke: "var(--chart-surface, #fff)", "stroke-width": 2, class: "hover-dot" });
    const hit = svg("rect", { x: margin.left, y: margin.top, width: plotRight - margin.left, height: plotBottom - margin.top, fill: "transparent" });
    root.append(guide, dot, hit);
    element.appendChild(root);
    const tip = tooltip(element);

    hit.addEventListener("pointermove", (event) => {
      const rect = root.getBoundingClientRect();
      const viewX = ((event.clientX - rect.left) / rect.width) * width;
      const index = Math.max(0, Math.min(rows.length - 1, Math.round(scale(viewX, margin.left, plotRight, 0, rows.length - 1))));
      const row = rows[index];
      guide.setAttribute("x1", x(index));
      guide.setAttribute("x2", x(index));
      dot.setAttribute("cx", x(index));
      dot.setAttribute("cy", y(row.net));
      tip.innerHTML = `<strong>${row.date}</strong>${settings.series.map((key) => `<span><i>${key}</i><b>${row[key].toFixed(2)}</b></span>`).join("")}`;
      tip.style.display = "block";
      tip.style.left = `${Math.min(element.clientWidth - 158, Math.max(6, event.clientX - element.getBoundingClientRect().left + 12))}px`;
      tip.style.top = `${Math.max(6, event.clientY - element.getBoundingClientRect().top - 56)}px`;
    });
    hit.addEventListener("pointerleave", () => { tip.style.display = "none"; });
  }

  function drawdown(element, options) {
    clear(element);
    const settings = Object.assign({ height: 150, range: "all" }, options);
    const rangeCount = settings.range === "3m" ? 90 : settings.range === "1y" ? 260 : data.equity.length;
    const rows = data.equity.slice(-rangeCount);
    const width = 1000;
    const height = settings.height;
    const margin = { top: 12, right: 52, bottom: 24, left: 10 };
    const min = Math.min(-1, ...rows.map((row) => row.drawdown));
    const x = (index) => scale(index, 0, rows.length - 1, margin.left, width - margin.right);
    const y = (value) => scale(value, min, 0, height - margin.bottom, margin.top);
    const root = svg("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": "낙폭 차트" });
    [0, min / 2, min].forEach((value) => {
      root.append(svg("line", { x1: margin.left, y1: y(value), x2: width - margin.right, y2: y(value), class: "grid-line" }), textNode(width - 4, y(value) + 3, `${value.toFixed(1)}%`, "axis-label", "end"));
    });
    const area = `${pathFor(rows.map((row) => row.drawdown), x, y)} L${x(rows.length - 1)},${y(0)} L${x(0)},${y(0)} Z`;
    root.appendChild(svg("path", { d: area, fill: "var(--chart-negative-fill, rgba(217,83,79,.18))", stroke: "var(--chart-negative, #d9534f)", "stroke-width": 1.4, "vector-effect": "non-scaling-stroke" }));
    element.appendChild(root);
  }

  function heatmap(element) {
    clear(element);
    const monthEnds = new Map();
    data.equity.forEach((row) => monthEnds.set(row.date.slice(0, 7), row.net));
    let previous = 100;
    const monthKeys = [...monthEnds.keys()];
    const values = [...monthEnds.values()].map((value) => {
      const monthlyReturn = ((value / previous) - 1) * 100;
      previous = value;
      return monthlyReturn;
    });
    const labels = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    const years = [...new Set(monthKeys.map((key) => key.slice(0, 4)))];
    const width = 1000;
    const height = 170;
    const left = 62;
    const top = 26;
    const gap = 5;
    const cellWidth = (width - left - 12 - gap * 11) / 12;
    const cellHeight = 34;
    const root = svg("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": "월별 수익률 히트맵" });
    labels.forEach((label, index) => root.appendChild(textNode(left + index * (cellWidth + gap) + cellWidth / 2, 12, label, "axis-label", "middle")));
    years.forEach((year, yearIndex) => {
      root.appendChild(textNode(0, top + yearIndex * (cellHeight + gap) + 21, year, "axis-label"));
      labels.forEach((label, monthIndex) => {
        const valueIndex = yearIndex * 12 + monthIndex;
        if (valueIndex >= values.length) return;
        const value = values[valueIndex];
        const rect = svg("rect", {
          x: left + monthIndex * (cellWidth + gap), y: top + yearIndex * (cellHeight + gap), width: cellWidth, height: cellHeight,
          rx: 2, fill: value >= 0 ? `color-mix(in srgb, var(--chart-positive, #1f9d68) ${Math.min(82, 18 + value * 12)}%, var(--chart-surface, #fff))` : `color-mix(in srgb, var(--chart-negative, #d9534f) ${Math.min(82, 22 + Math.abs(value) * 15)}%, var(--chart-surface, #fff))`
        });
        root.append(rect, textNode(left + monthIndex * (cellWidth + gap) + cellWidth / 2, top + yearIndex * (cellHeight + gap) + 22, `${value > 0 ? "+" : ""}${value.toFixed(1)}`, "axis-strong", "middle"));
      });
    });
    element.appendChild(root);
    element.dataset.positiveMonths = values.filter((value) => value > 0).length;
    element.dataset.monthCount = values.length;
  }

  function candles(element, trade, options) {
    clear(element);
    const settings = Object.assign({ height: 360, visibleThrough: null }, options);
    const rows = data.candles;
    const width = 1000;
    const height = settings.height;
    const margin = { top: 20, right: 58, bottom: 30, left: 12 };
    const [low, high] = extent(rows.flatMap((row) => [row.low, row.high]));
    const pad = (high - low) * .08;
    const x = (index) => scale(index, 0, rows.length - 1, margin.left, width - margin.right);
    const y = (value) => scale(value, low - pad, high + pad, height - margin.bottom, margin.top);
    const candleWidth = Math.max(2.8, ((width - margin.right - margin.left) / rows.length) * .58);
    const root = svg("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": `${trade.symbol} 거래 진입부터 청산까지의 가격 흐름` });

    for (let tick = 0; tick < 5; tick += 1) {
      const value = low - pad + ((high - low + pad * 2) * tick) / 4;
      root.append(svg("line", { x1: margin.left, y1: y(value), x2: width - margin.right, y2: y(value), class: "grid-line" }), textNode(width - 4, y(value) + 3, value.toFixed(1), "axis-label", "end"));
    }

    const positionStart = x(trade.entryIndex);
    const visiblePositionEnd = settings.visibleThrough === null ? trade.exitIndex : Math.min(trade.exitIndex, settings.visibleThrough);
    if (visiblePositionEnd >= trade.entryIndex) {
      const positionEnd = x(visiblePositionEnd);
      root.appendChild(svg("rect", { x: positionStart, y: margin.top, width: Math.max(1, positionEnd - positionStart), height: height - margin.top - margin.bottom, fill: "var(--chart-position, rgba(43, 128, 255, .08))" }));
    }

    rows.forEach((row, index) => {
      const color = row.close >= row.open ? "var(--chart-up, #15966a)" : "var(--chart-down, #d6534d)";
      const opacity = settings.visibleThrough !== null && index > settings.visibleThrough ? .16 : 1;
      root.appendChild(svg("line", { x1: x(index), y1: y(row.high), x2: x(index), y2: y(row.low), stroke: color, "stroke-width": 1, opacity }));
      root.appendChild(svg("rect", { x: x(index) - candleWidth / 2, y: Math.min(y(row.open), y(row.close)), width: candleWidth, height: Math.max(1, Math.abs(y(row.open) - y(row.close))), fill: color, opacity }));
    });

    const markers = [
      [trade.entryIndex, "ENTRY", "var(--chart-entry, #2563eb)", -12],
      trade.addIndex !== null ? [trade.addIndex, "ADD", "var(--chart-entry, #2563eb)", 17] : null,
      trade.partialIndex !== null ? [trade.partialIndex, "PARTIAL", "var(--chart-exit, #e08b19)", -12] : null,
      [trade.exitIndex, "EXIT", "var(--chart-exit, #e08b19)", 17]
    ].filter((marker) => marker && (settings.visibleThrough === null || marker[0] <= settings.visibleThrough));

    markers.forEach(([index, label, color, offset]) => {
      const yy = offset < 0 ? y(rows[index].high) + offset : y(rows[index].low) + offset;
      root.append(svg("circle", { cx: x(index), cy: offset < 0 ? y(rows[index].high) - 4 : y(rows[index].low) + 4, r: 4.5, fill: color, stroke: "var(--chart-surface, #fff)", "stroke-width": 2 }), textNode(x(index), yy, label, "axis-strong", "middle"));
    });

    [0, 24, 48, 72, 95].forEach((index) => root.appendChild(textNode(x(index), height - 7, rows[index].time, "axis-label", index === 0 ? "start" : index === 95 ? "end" : "middle")));
    element.appendChild(root);
  }

  window.QuantCharts = { equity, drawdown, heatmap, candles };
})();
