"use strict";

const DATA_URL = "microstructure-cluster-atlas.json?v=20260729-core-analysis-v2";
const AXIS_SHORT = ["유동성", "비용", "변동성", "활동성", "ask 취약", "호가 이동"];
const PAGE_SIZE = 60;
const number = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 2 });
const integer = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 0 });

let atlasData = null;
let symbolPage = 0;
let mapState = { group: "", tier: "", query: "" };

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function fmt(value, digits = 1) {
  const numeric = Number(value);
  if (!Number.isFinite(numeric)) return "—";
  return numeric.toLocaleString("ko-KR", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

function signed(value, digits = 2) {
  const numeric = Number(value);
  return `${numeric > 0 ? "+" : ""}${fmt(numeric, digits)}`;
}

function dateLabel(value) {
  const text = String(value);
  return text.length === 8 ? `${text.slice(0, 4)}-${text.slice(4, 6)}-${text.slice(6, 8)}` : text;
}

function colorWithAlpha(hex, alpha) {
  const clean = hex.replace("#", "");
  const value = parseInt(clean, 16);
  return `rgba(${value >> 16},${(value >> 8) & 255},${value & 255},${alpha})`;
}

function tierInfo(tier) {
  if (tier === "CORE_REPRESENTATIVE") return { label: "핵심 대표", className: "core" };
  if (tier === "BOUNDARY_ADJACENT") return { label: "경계 인접", className: "boundary" };
  return { label: "군 내부", className: "interior" };
}

function fillGroupSelects(groups) {
  const options = groups.map((group) =>
    `<option value="${esc(group.key)}">${esc(group.label)} · ${integer.format(group.n)}종목</option>`
  ).join("");
  document.querySelector("#mapGroupFilter").insertAdjacentHTML("beforeend", options);
  document.querySelector("#symbolGroupFilter").insertAdjacentHTML("beforeend", options);
}

function renderDistribution(groups, total) {
  let cursor = 0;
  const stops = [];
  groups.forEach((group) => {
    const start = cursor;
    cursor += group.share;
    stops.push(`${group.color} ${start}% ${cursor}%`);
  });
  document.querySelector("#distributionDonut").innerHTML = `
    <div class="universe-donut" style="background:conic-gradient(${stops.join(",")})">
      <div><strong>${integer.format(total)}</strong><span>100% assigned</span></div>
    </div>
    <div class="donut-legend">
      ${[...groups].sort((a, b) => b.n - a.n).map((group) => `
        <button type="button" data-map-group="${esc(group.key)}">
          <i style="background:${group.color}"></i><span>${esc(group.label)}</span>
          <b>${integer.format(group.n)}</b><em>${fmt(group.share, 1)}%</em>
        </button>`).join("")}
    </div>`;
  document.querySelectorAll("[data-map-group]").forEach((button) => {
    button.addEventListener("click", () => {
      const key = button.dataset.mapGroup;
      document.querySelector("#mapGroupFilter").value = key;
      mapState.group = key;
      drawPcaMap();
      document.querySelector("#pcaMap").scrollIntoView({ behavior: "smooth", block: "center" });
    });
  });
}

function heatColor(value) {
  const v = Math.max(-2.6, Math.min(2.6, Number(value))) / 2.6;
  if (Math.abs(v) < .10) return { background: "#eaecf0", neutral: true };
  const source = v > 0 ? [105, 65, 198] : [14, 147, 132];
  const mix = .25 + Math.abs(v) * .75;
  const rgb = source.map((channel) => Math.round(255 + (channel - 255) * mix));
  return { background: `rgb(${rgb.join(",")})`, neutral: Math.abs(v) < .25 };
}

function renderHeatmap(data) {
  const root = document.querySelector("#clusterHeatmap");
  root.innerHTML = `
    <div class="heatmap">
      <div class="heat-head">설명형 종목군</div>
      ${data.axes.map((axis) => `<div class="heat-head">${esc(axis.label)}</div>`).join("")}
      ${data.groups.map((group) => `
        <div class="heat-label"><i class="group-dot" style="background:${group.color}"></i>${esc(group.label)}</div>
        ${data.axes.map((axis) => {
          const value = group.scores[axis.key];
          const tone = heatColor(value);
          return `<div class="heat-cell ${tone.neutral ? "neutral" : ""}" style="background:${tone.background}" title="${esc(axis.label)} ${signed(value, 3)}">
            ${signed(value, 2)}
          </div>`;
        }).join("")}
      `).join("")}
    </div>`;
}

function renderCoverage(groups) {
  const maxDays = Math.max(...groups.map((group) => group.coverage.max), 1);
  const pos = (value) => Number(value) / maxDays * 100;
  document.querySelector("#coverageChart").innerHTML = groups.map((group) => {
    const coverage = group.coverage;
    return `
      <div class="coverage-row">
        <span><i class="group-dot" style="background:${group.color}"></i>${esc(group.label)}</span>
        <div class="coverage-track" title="10분위 ${coverage.p10}일 · 중앙 ${coverage.median}일 · 90분위 ${coverage.p90}일">
          <i class="coverage-whisker" style="left:${pos(coverage.p10)}%;width:${pos(coverage.p90 - coverage.p10)}%"></i>
          <i class="coverage-box" style="left:${pos(coverage.p25)}%;width:${pos(coverage.p75 - coverage.p25)}%;background:${group.color}"></i>
          <i class="coverage-median" style="left:${pos(coverage.median)}%;background:${group.color}"></i>
        </div>
        <small>중앙 ${fmt(coverage.median, 1)}일</small>
      </div>`;
  }).join("");
}

function renderCoreBars(groups) {
  const root = document.querySelector("#coreBars");
  root.innerHTML = `
    <div class="core-legend">
      <span><i style="background:#12b76a"></i>핵심 대표</span>
      <span><i style="background:#b692f6"></i>군 내부</span>
      <span><i style="background:#fda29b"></i>경계 인접</span>
    </div>
    ${groups.map((group) => {
      const core = group.core_classification;
      const corePct = core.core_selected / core.members * 100;
      const interiorPct = core.interior_not_selected / core.members * 100;
      const boundaryPct = core.boundary_adjacent / core.members * 100;
      return `
        <div class="core-row">
          <span><i class="group-dot" style="background:${group.color}"></i>${esc(group.label)}</span>
          <div class="core-stack" title="핵심 ${core.core_selected} · 군 내부 ${core.interior_not_selected} · 경계 ${core.boundary_adjacent}">
            <i class="core" style="width:${corePct}%"></i>
            <i class="interior" style="width:${interiorPct}%"></i>
            <i class="boundary" style="width:${boundaryPct}%"></i>
          </div>
          <small>핵심 ${core.core_selected} / ${core.members}</small>
        </div>`;
    }).join("")}`;
}

function shortCoreLabel(label) {
  return String(label)
    .replace("매도호가취약", "ask취약")
    .replace("저호가이동", "저호가이동")
    .replace(/형$/, "");
}

function coreDistanceLookup(analysis) {
  const lookup = new Map();
  analysis.pairwise_core_centroid_distances.forEach((row) => {
    lookup.set(`${row.left_group_key}|${row.right_group_key}`, row.distance);
    lookup.set(`${row.right_group_key}|${row.left_group_key}`, row.distance);
  });
  return lookup;
}

function renderCoreAxisHeatmap(analysis, groups) {
  const byKey = new Map(analysis.group_analysis.map((row) => [row.group_key, row]));
  document.querySelector("#coreAxisHeatmap").innerHTML = `
    <div class="heatmap filtered-heatmap">
      <div class="heat-head">필터 통과 종목군</div>
      ${atlasData.axes.map((axis) => `<div class="heat-head">${esc(axis.label)}</div>`).join("")}
      ${groups.map((group) => {
        const row = byKey.get(group.key);
        return `
          <div class="heat-label"><i class="group-dot" style="background:${group.color}"></i>${esc(group.label)}<small>${integer.format(row.core_selected)}개</small></div>
          ${atlasData.axes.map((axis) => {
            const value = row.axis_medians[axis.key];
            const delta = row.delta_vs_full_group_medians[axis.key];
            const tone = heatColor(value);
            return `<div class="heat-cell core-heat-cell ${tone.neutral ? "neutral" : ""}" style="background:${tone.background}" title="${esc(axis.label)} 핵심 ${signed(value, 3)} · 원군 대비 ${signed(delta, 3)}">
              <b>${signed(value, 2)}</b><small>원군 대비 ${signed(delta, 2)}</small>
            </div>`;
          }).join("")}
        `;
      }).join("")}
    </div>`;
}

function renderCoreDistanceMatrix(analysis, groups) {
  const lookup = coreDistanceLookup(analysis);
  const min = analysis.pairwise_core_centroid_distance.min;
  const max = analysis.pairwise_core_centroid_distance.max;
  const tone = (value) => {
    const ratio = (Number(value) - min) / (max - min || 1);
    const alpha = .10 + ratio * .76;
    return {
      background: `rgba(105,65,198,${alpha})`,
      color: ratio > .50 ? "#fff" : "#344054",
    };
  };
  document.querySelector("#coreDistanceMatrix").innerHTML = `
    <div class="distance-matrix">
      <div class="distance-corner">거리</div>
      ${groups.map((group) => `<div class="distance-head" title="${esc(group.label)}"><i style="background:${group.color}"></i>${esc(shortCoreLabel(group.label))}</div>`).join("")}
      ${groups.map((rowGroup) => `
        <div class="distance-label"><i style="background:${rowGroup.color}"></i>${esc(shortCoreLabel(rowGroup.label))}</div>
        ${groups.map((columnGroup) => {
          if (rowGroup.key === columnGroup.key) {
            return `<div class="distance-cell diagonal" title="${esc(rowGroup.label)} 자기 자신">—</div>`;
          }
          const value = lookup.get(`${rowGroup.key}|${columnGroup.key}`);
          const cellTone = tone(value);
          return `<div class="distance-cell" style="background:${cellTone.background};color:${cellTone.color}" title="${esc(rowGroup.label)} ↔ ${esc(columnGroup.label)}: ${fmt(value, 4)}">${fmt(value, 2)}</div>`;
        }).join("")}
      `).join("")}
    </div>
    <div class="distance-legend"><span>가까움 ${fmt(min, 2)}</span><i></i><span>멀어짐 ${fmt(max, 2)}</span></div>`;
}

function renderCoreDiagnostics(analysis, groups) {
  const byKey = new Map(analysis.group_analysis.map((row) => [row.group_key, row]));
  const maxWidth = Math.max(...analysis.group_analysis.map((row) => row.within_core_centroid_mean_distance), 1);
  document.querySelector("#coreDiagnosticBars").innerHTML = groups.map((group) => {
    const row = byKey.get(group.key);
    return `
      <article class="filtered-diag-row">
        <header><span><i class="group-dot" style="background:${group.color}"></i>${esc(group.label)}</span><b>${integer.format(row.core_selected)}개</b></header>
        <div class="diag-metric">
          <span>silhouette 중앙</span>
          <i><b style="width:${Math.min(100, row.core_only_sample_silhouette_median / .75 * 100)}%;background:${group.color}"></b></i>
          <em>${fmt(row.core_only_sample_silhouette_median, 3)}</em>
        </div>
        <div class="diag-metric">
          <span>경계 여유 중앙</span>
          <i><b style="width:${Math.min(100, row.preselection_boundary_margin_median / .75 * 100)}%;background:${colorWithAlpha(group.color, .66)}"></b></i>
          <em>${fmt(row.preselection_boundary_margin_median * 100, 1)}%</em>
        </div>
        <div class="diag-metric inverse">
          <span>군내 평균 폭</span>
          <i><b style="width:${row.within_core_centroid_mean_distance / maxWidth * 100}%"></b></i>
          <em>${fmt(row.within_core_centroid_mean_distance, 3)}</em>
        </div>
      </article>`;
  }).join("");
}

function renderCoreAnalysisCards(analysis, groups) {
  const groupMap = new Map(groups.map((group) => [group.key, group]));
  const axisMap = new Map(atlasData.axes.map((axis) => [axis.key, axis]));
  document.querySelector("#coreAnalysisCards").innerHTML = analysis.group_analysis.map((row) => {
    const group = groupMap.get(row.group_key);
    const strongest = Object.entries(row.axis_medians)
      .sort((left, right) => Math.abs(right[1]) - Math.abs(left[1]))
      .slice(0, 3);
    return `
      <article class="core-analysis-card" style="--group:${group.color}">
        <header>
          <div><span>핵심 ${integer.format(row.core_selected)}개</span><h3>${esc(row.group_label)}</h3></div>
          <strong>${fmt(row.core_only_sample_silhouette_median, 3)}<small>silhouette 중앙</small></strong>
        </header>
        <div class="core-axis-chips">
          ${strongest.map(([key, value]) => `<span><i>${esc(axisMap.get(key).label)}</i><b>${signed(value, 2)}</b><small>${signed(row.delta_vs_full_group_medians[key], 2)}</small></span>`).join("")}
        </div>
        <p>${esc(row.reading)}</p>
        <div class="core-neighbor">
          <span>가장 가까운 핵심 중심</span>
          <b><i style="background:${groupMap.get(row.nearest_group.group_key).color}"></i>${esc(row.nearest_group.group_label)}</b>
          <em>거리 ${fmt(row.nearest_group.distance, 3)}</em>
        </div>
        <div class="core-card-metrics">
          <span><b>${fmt(row.preselection_boundary_margin_median * 100, 1)}%</b>경계 여유 중앙</span>
          <span><b>${fmt(row.within_core_centroid_mean_distance, 3)}</b>군내 평균 폭</span>
          <span><b>${fmt(row.n_days_median, 1)}일</b>유효일 중앙</span>
        </div>
        <div class="core-subgroups">
          <div>
            ${row.subgroup_composition.map((subgroup, index) => `<i style="width:${subgroup.share}%;background:${subgroupColor(group, index, row.subgroup_composition.length)}" title="${esc(subgroup.subgroup_label)} ${subgroup.n}개"></i>`).join("")}
          </div>
          ${row.subgroup_composition.map((subgroup, index) => `<span><i style="background:${subgroupColor(group, index, row.subgroup_composition.length)}"></i>${esc(subgroup.subgroup_label)} <b>${subgroup.n}</b></span>`).join("")}
        </div>
      </article>`;
  }).join("");
}

function renderFilteredAnalysis(analysis, groups) {
  document.querySelector("#coreFullSilhouette").textContent = fmt(analysis.full_universe_silhouette, 3);
  document.querySelector("#coreFilteredSilhouette").textContent = fmt(analysis.core_only_silhouette, 3);
  document.querySelector("#coreNegativeCount").textContent = integer.format(analysis.core_only_negative_silhouette_symbols);
  document.querySelector("#coreMinDistance").textContent = fmt(analysis.pairwise_core_centroid_distance.min, 3);
  document.querySelector("#coreMaxDistance").textContent = fmt(analysis.pairwise_core_centroid_distance.max, 3);
  renderCoreAxisHeatmap(analysis, groups);
  renderCoreDistanceMatrix(analysis, groups);
  renderCoreDiagnostics(analysis, groups);
  renderCoreAnalysisCards(analysis, groups);
}

function radarSvg(group) {
  const width = 310;
  const height = 235;
  const cx = width / 2;
  const cy = 116;
  const radius = 76;
  const point = (index, fraction) => {
    const angle = -Math.PI / 2 + index * Math.PI * 2 / 6;
    return [cx + Math.cos(angle) * radius * fraction, cy + Math.sin(angle) * radius * fraction];
  };
  const polygon = (fraction) => Array.from({ length: 6 }, (_, index) => point(index, fraction).join(",")).join(" ");
  const values = atlasData.axes.map((axis) => {
    const score = group.scores[axis.key];
    return Math.max(.06, Math.min(.98, .5 + score / 5.6));
  });
  return `
    <svg class="radar-svg" viewBox="0 0 ${width} ${height}" role="img" aria-label="${esc(group.label)} 6축 상대 중심값">
      <polygon class="radar-grid" points="${polygon(.25)}"></polygon>
      <polygon class="radar-zero" points="${polygon(.5)}"></polygon>
      <polygon class="radar-grid" points="${polygon(.75)}"></polygon>
      <polygon class="radar-grid" points="${polygon(1)}"></polygon>
      ${Array.from({ length: 6 }, (_, index) => {
        const [x, y] = point(index, 1);
        return `<line class="radar-axis" x1="${cx}" y1="${cy}" x2="${x}" y2="${y}"></line>`;
      }).join("")}
      <polygon class="radar-shape" points="${values.map((value, index) => point(index, value).join(",")).join(" ")}"></polygon>
      ${AXIS_SHORT.map((label, index) => {
        const [x, y] = point(index, 1.22);
        return `<text class="radar-label" x="${x}" y="${y + 3}" text-anchor="middle">${label}</text>`;
      }).join("")}
      <text class="radar-label" x="${cx}" y="228" text-anchor="middle">점선 = 전체 중앙(0)</text>
    </svg>`;
}

function subgroupColor(group, index, total) {
  const alpha = .38 + (index + 1) / total * .58;
  return colorWithAlpha(group.color, alpha);
}

function renderGroupCards(groups) {
  document.querySelector("#groupCards").innerHTML = groups.map((group, index) => {
    const exp = group.explanation;
    const core = group.core_classification;
    const metrics = [
      ["spread", `${fmt(group.metrics.spread_bps, 2)} bps`],
      ["20tick RV", `${fmt(group.metrics.rv_20t_bps, 2)} bps`],
      ["ask1 잔량", integer.format(group.metrics.ask_l1_depth)],
      ["L5 총잔량", integer.format(group.metrics.total_l5_depth)],
      ["ask 상승", `${fmt(group.metrics.ask_quote_up_per_1k, 1)} / 1k`],
      ["중앙 사용일", `${fmt(group.coverage.median, 1)}일`],
    ];
    return `
      <article class="group-card" style="--group:${group.color}">
        <div class="group-identity">
          <div class="group-rank"><span>visual profile ${String(index + 1).padStart(2, "0")}</span><b>${integer.format(group.n)}</b></div>
          <h3>${esc(group.label)}</h3>
          <p><b>${esc(exp.headline)}</b><br>${esc(exp.meaning)}</p>
          <div class="group-share"><div><i style="width:${group.share}%"></i></div><span>전체의 ${fmt(group.share, 1)}% · 내부 ${group.subclusters.length}개 군</span></div>
          <div class="core-callout"><b>핵심 대표 ${core.core_selected}개</b><span>군 내부 ${core.interior_not_selected} · 경계 인접 ${core.boundary_adjacent}</span></div>
          <div class="axis-chips">
            ${group.distinctive_axes.map((axis) => `<span class="axis-chip"><b>${esc(axis.axis)}</b> ${signed(axis.value, 2)}</span>`).join("")}
          </div>
        </div>
        <div class="group-radar">
          ${radarSvg(group)}
          <div class="metric-grid">
            ${metrics.map(([label, value]) => `<article><span>${label}</span><b>${value}</b></article>`).join("")}
          </div>
        </div>
        <div class="group-detail">
          <div class="group-explain">
            <article><span>어떻게 쓰나</span><p>${esc(exp.use)}</p></article>
            <article><span>무엇을 조심하나</span><p>${esc(exp.risk)}</p></article>
          </div>
          <div class="subgroup-block">
            <header><span>군 내부 상대 유형</span><b>${group.subclusters.length}개 · 합계 ${integer.format(group.n)}종목</b></header>
            <div class="subgroup-stack">
              ${group.subclusters.map((sub, subIndex) => `<i style="width:${sub.share}%;background:${subgroupColor(group, subIndex, group.subclusters.length)}" title="${esc(sub.label)} ${sub.n}종목"></i>`).join("")}
            </div>
            <div class="subgroup-list">
              ${group.subclusters.map((sub, subIndex) => `
                <div><i style="background:${subgroupColor(group, subIndex, group.subclusters.length)}"></i><span>${esc(sub.label)}</span><b>${integer.format(sub.n)} · ${fmt(sub.share, 1)}%</b></div>
              `).join("")}
            </div>
          </div>
          <div class="representatives">
            <span>핵심 대표 상위 종목 · 수익 대표 아님</span>
            <div class="symbol-chips">
              ${group.representatives.map((row) => `<button type="button" data-symbol="${row.symbol}" title="핵심 ${row.core_rank}위 · 경계 여유 ${fmt(row.boundary_margin * 100, 1)}% · silhouette ${fmt(row.sample_silhouette, 3)}">${esc(row.name)}<small>${row.symbol} · 핵심 ${row.core_rank}위</small></button>`).join("")}
            </div>
          </div>
        </div>
      </article>`;
  }).join("");
  document.querySelectorAll("[data-symbol]").forEach((button) => {
    button.addEventListener("click", () => {
      document.querySelector("#symbolSearch").value = button.dataset.symbol;
      document.querySelector("#symbolGroupFilter").value = "";
      updateSubgroupOptions();
      document.querySelector("#symbolSubgroupFilter").value = "";
      document.querySelector("#symbolTierFilter").value = "CORE_REPRESENTATIVE";
      symbolPage = 0;
      renderSymbolTable();
      document.querySelector("#explorer").scrollIntoView({ behavior: "smooth" });
    });
  });
}

function initPcaMap() {
  const groupFilter = document.querySelector("#mapGroupFilter");
  const tierFilter = document.querySelector("#mapTierFilter");
  const query = document.querySelector("#mapSymbolSearch");
  groupFilter.addEventListener("change", () => {
    mapState.group = groupFilter.value;
    drawPcaMap();
  });
  tierFilter.addEventListener("change", () => {
    mapState.tier = tierFilter.value;
    drawPcaMap();
  });
  query.addEventListener("input", () => {
    mapState.query = query.value.trim();
    drawPcaMap();
  });
  document.querySelector("#mapReset").addEventListener("click", () => {
    groupFilter.value = "";
    tierFilter.value = "";
    query.value = "";
    mapState = { group: "", tier: "", query: "" };
    drawPcaMap();
  });
  window.addEventListener("resize", drawPcaMap);
  drawPcaMap();
}

function drawPcaMap() {
  if (!atlasData) return;
  const wrap = document.querySelector("#pcaMap");
  const canvas = wrap.querySelector("canvas");
  const tip = wrap.querySelector(".map-tip");
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const width = Math.max(320, wrap.clientWidth);
  const height = window.innerWidth < 720 ? 360 : 430;
  canvas.width = Math.round(width * dpr);
  canvas.height = Math.round(height * dpr);
  canvas.style.height = `${height}px`;
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);

  const pad = { left: 42, right: 18, top: 16, bottom: 34 };
  const all = atlasData.symbols;
  const xs = all.map((row) => row.pca[0]);
  const ys = all.map((row) => row.pca[1]);
  const minX = Math.min(...xs), maxX = Math.max(...xs);
  const minY = Math.min(...ys), maxY = Math.max(...ys);
  const sx = (value) => pad.left + (value - minX) / (maxX - minX || 1) * (width - pad.left - pad.right);
  const sy = (value) => height - pad.bottom - (value - minY) / (maxY - minY || 1) * (height - pad.top - pad.bottom);
  const groups = new Map(atlasData.groups.map((group) => [group.key, group]));
  const query = mapState.query.toLocaleLowerCase("ko-KR");
  const visible = all.filter((row) =>
    (!mapState.group || row.group === mapState.group) &&
    (!mapState.tier || row.membership_tier === mapState.tier) &&
    (!query || row.symbol.includes(query) || row.name.toLocaleLowerCase("ko-KR").includes(query))
  );

  ctx.clearRect(0, 0, width, height);
  ctx.fillStyle = "#fff";
  ctx.fillRect(0, 0, width, height);
  ctx.strokeStyle = "#eaecf0";
  ctx.lineWidth = 1;
  ctx.font = "9px system-ui";
  ctx.fillStyle = "#98a2b3";
  for (let index = 0; index <= 5; index += 1) {
    const x = pad.left + index / 5 * (width - pad.left - pad.right);
    const y = pad.top + index / 5 * (height - pad.top - pad.bottom);
    ctx.beginPath();ctx.moveTo(x, pad.top);ctx.lineTo(x, height - pad.bottom);ctx.stroke();
    ctx.beginPath();ctx.moveTo(pad.left, y);ctx.lineTo(width - pad.right, y);ctx.stroke();
  }
  ctx.fillText("PCA 2", 8, 18);
  ctx.fillText("PCA 1", width - 46, height - 11);

  const projected = [];
  for (const row of all) {
    const activeGroup = !mapState.group || row.group === mapState.group;
    const activeTier = !mapState.tier || row.membership_tier === mapState.tier;
    const activeQuery = !query || row.symbol.includes(query) || row.name.toLocaleLowerCase("ko-KR").includes(query);
    const active = activeGroup && activeTier && activeQuery;
    const group = groups.get(row.group);
    const px = sx(row.pca[0]);
    const py = sy(row.pca[1]);
    const exact = query && (row.symbol === query || row.name.toLocaleLowerCase("ko-KR") === query);
    const baseRadius = row.membership_tier === "CORE_REPRESENTATIVE" ? 2.8 : row.membership_tier === "BOUNDARY_ADJACENT" ? 1.7 : 2.1;
    ctx.beginPath();
    ctx.arc(px, py, exact ? 6 : active ? baseRadius : 1.15, 0, Math.PI * 2);
    ctx.fillStyle = active ? colorWithAlpha(group.color, exact ? 1 : .68) : "rgba(152,162,179,.10)";
    ctx.fill();
    if (exact) {
      ctx.strokeStyle = "#101828";ctx.lineWidth = 2;ctx.stroke();
      ctx.fillStyle = "#101828";ctx.font = "bold 10px system-ui";ctx.fillText(row.name, px + 9, py - 7);
    }
    if (active) projected.push({ row, x: px, y: py, group });
  }
  document.querySelector("#mapCount").textContent = `${integer.format(visible.length)} points`;
  canvas._atlasProjected = projected;
  tip.hidden = true;

  canvas.onmousemove = (event) => {
    const rect = canvas.getBoundingClientRect();
    const mx = event.clientX - rect.left;
    const my = event.clientY - rect.top;
    let nearest = null;
    let best = 10;
    for (const point of canvas._atlasProjected) {
      const distance = Math.hypot(point.x - mx, point.y - my);
      if (distance < best) { best = distance; nearest = point; }
    }
    if (!nearest) { tip.hidden = true; return; }
    const row = nearest.row;
    const tier = tierInfo(row.membership_tier);
    tip.innerHTML = `<b><i class="group-dot" style="background:${nearest.group.color}"></i>${esc(row.name)}</b>
      <span>${row.symbol} · ${tier.label} · ${esc(row.group_label)}<br>${esc(row.subgroup_label)}<br>경계 여유 ${fmt(row.boundary_margin * 100, 1)}% · silhouette ${fmt(row.sample_silhouette, 3)}</span>`;
    tip.style.left = `${Math.min(width - 245, Math.max(8, mx + 12))}px`;
    tip.style.top = `${Math.min(height - 98, Math.max(8, my + 12))}px`;
    tip.hidden = false;
  };
  canvas.onmouseleave = () => { tip.hidden = true; };
}

function updateSubgroupOptions() {
  const group = document.querySelector("#symbolGroupFilter").value;
  const select = document.querySelector("#symbolSubgroupFilter");
  const current = select.value;
  const subgroups = atlasData.groups
    .filter((row) => !group || row.key === group)
    .flatMap((row) => row.subclusters.map((sub) => ({ ...sub, parent: row.label })));
  select.innerHTML = `<option value="">전체 세부군</option>` + subgroups.map((sub) =>
    `<option value="${esc(sub.key)}">${esc(group ? sub.label : `${sub.parent} / ${sub.label}`)} · ${sub.n}</option>`
  ).join("");
  if ([...select.options].some((option) => option.value === current)) select.value = current;
}

function filteredSymbols() {
  const query = document.querySelector("#symbolSearch").value.trim().toLocaleLowerCase("ko-KR");
  const group = document.querySelector("#symbolGroupFilter").value;
  const subgroup = document.querySelector("#symbolSubgroupFilter").value;
  const tier = document.querySelector("#symbolTierFilter").value;
  return atlasData.symbols.filter((row) =>
    (!query || row.symbol.includes(query) || row.name.toLocaleLowerCase("ko-KR").includes(query)) &&
    (!group || row.group === group) &&
    (!subgroup || row.subgroup === subgroup) &&
    (!tier || row.membership_tier === tier)
  );
}

function renderSymbolTable() {
  const rows = filteredSymbols();
  const pages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
  symbolPage = Math.max(0, Math.min(symbolPage, pages - 1));
  const shown = rows.slice(symbolPage * PAGE_SIZE, (symbolPage + 1) * PAGE_SIZE);
  const groups = new Map(atlasData.groups.map((group) => [group.key, group]));
  document.querySelector("#symbolRows").innerHTML = shown.length ? shown.map((row) => {
    const group = groups.get(row.group);
    const tier = tierInfo(row.membership_tier);
    const tierNote = row.membership_tier === "CORE_REPRESENTATIVE"
      ? `${row.core_rank}위 · ${fmt(row.core_score * 100, 1)}점`
      : `여유 ${fmt(row.boundary_margin * 100, 1)}%`;
    return `
      <tr>
        <td><span class="symbol-name">${esc(row.name)}</span><span class="symbol-code">${row.symbol}</span></td>
        <td class="group-cell"><i class="group-dot" style="background:${group.color}"></i>${esc(row.group_label)}</td>
        <td><span class="tier-badge ${tier.className}">${tier.label}</span><span class="tier-score">${tierNote}</span></td>
        <td class="subgroup-cell">${esc(row.subgroup_label)}</td>
        <td class="date-cell"><b>${row.n_days}일</b><br>${dateLabel(row.date_start)}~${dateLabel(row.date_end)}</td>
        <td class="metric-cell">${fmt(row.spread_bps, 2)} bps</td>
        <td class="metric-cell">${fmt(row.rv_20t_bps, 2)} bps</td>
        <td class="metric-cell">${integer.format(row.ask_l1_depth)}</td>
        <td class="metric-cell">${fmt(row.quote_up_per_1k, 2)}</td>
      </tr>`;
  }).join("") : `<tr><td colspan="9"><div class="loading">조건에 맞는 종목이 없습니다.</div></td></tr>`;
  document.querySelector("#symbolResultCount").textContent = `${integer.format(rows.length)}종목`;
  document.querySelector("#pageStatus").textContent = `${symbolPage + 1} / ${pages}`;
  document.querySelector("#pagePrev").disabled = symbolPage === 0;
  document.querySelector("#pageNext").disabled = symbolPage >= pages - 1;
}

function initExplorer() {
  const search = document.querySelector("#symbolSearch");
  const group = document.querySelector("#symbolGroupFilter");
  const subgroup = document.querySelector("#symbolSubgroupFilter");
  const tier = document.querySelector("#symbolTierFilter");
  search.addEventListener("input", () => { symbolPage = 0; renderSymbolTable(); });
  group.addEventListener("change", () => {
    symbolPage = 0; updateSubgroupOptions(); subgroup.value = ""; renderSymbolTable();
  });
  subgroup.addEventListener("change", () => { symbolPage = 0; renderSymbolTable(); });
  tier.addEventListener("change", () => { symbolPage = 0; renderSymbolTable(); });
  document.querySelector("#symbolReset").addEventListener("click", () => {
    search.value = "";group.value = "";updateSubgroupOptions();subgroup.value = "";tier.value = "";symbolPage = 0;renderSymbolTable();
  });
  document.querySelector("#pagePrev").addEventListener("click", () => { symbolPage -= 1;renderSymbolTable(); });
  document.querySelector("#pageNext").addEventListener("click", () => { symbolPage += 1;renderSymbolTable(); });
  updateSubgroupOptions();
  renderSymbolTable();
}

function renderMeta(meta) {
  document.querySelector("#heroSymbols").textContent = integer.format(meta.symbols);
  document.querySelector("#heroGroups").textContent = integer.format(meta.groups);
  document.querySelector("#heroSubgroups").textContent = integer.format(meta.subclusters);
  document.querySelector("#heroCore").textContent = `핵심 대표 ${integer.format(meta.core_classification.core_selected)}개`;
  document.querySelector("#pcaExplained").textContent = `${fmt(meta.pca_explained_pct, 2)}%`;
  document.querySelector("#contractMeta").textContent =
    `${dateLabel(meta.date_start)}~${dateLabel(meta.date_end)} · ` +
    `${integer.format(meta.symbol_days)} 유효 symbol-day · 핵심 ${integer.format(meta.core_classification.core_selected)}개 · silhouette ${fmt(meta.kmeans_silhouette, 5)}`;
}

async function boot() {
  try {
    const response = await fetch(DATA_URL, { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    atlasData = await response.json();
    renderMeta(atlasData.meta);
    fillGroupSelects(atlasData.groups);
    renderDistribution(atlasData.groups, atlasData.meta.symbols);
    renderHeatmap(atlasData);
    renderCoverage(atlasData.groups);
    renderCoreBars(atlasData.groups);
    renderFilteredAnalysis(atlasData.core_analysis, atlasData.groups);
    renderGroupCards(atlasData.groups);
    initPcaMap();
    initExplorer();
  } catch (error) {
    console.error(error);
    document.querySelectorAll("#distributionDonut,#clusterHeatmap,#coverageChart,#coreBars,#coreAxisHeatmap,#coreDistanceMatrix,#coreDiagnosticBars,#coreAnalysisCards,#groupCards,#symbolRows").forEach((root) => {
      root.innerHTML = `<div class="error">클러스터 정본 데이터를 불러오지 못했습니다: ${esc(error.message)}</div>`;
    });
  }
}

boot();
