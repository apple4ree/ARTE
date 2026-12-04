"use strict";
const $ = (s) => document.querySelector(s);
const esc = (v) =>
  String(v ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const number = (n) => (n == null ? "—" : Math.round(n).toLocaleString("ko-KR"));
const money = (n) =>
  n == null ? "—" : (n >= 0 ? "+" : "−") + number(Math.abs(n));
const pct = (n) => (n == null ? "—" : (n * 100).toFixed(2) + "%");
const dateLabel = (d) => String(d).replace(/^(\d{4})-?(\d{2})-?(\d{2})$/, "$1/$2/$3");
const clock = (t) =>
  t == null ? "—" : new Date(t * 1000).toISOString().slice(11, 19);
const stamp = (t) =>
  t == null
    ? "—"
    : new Date(t * 1000).toISOString().slice(0, 19).replaceAll("-", "/").replace("T", " ");
function symbolName(s) {
  const name = (s.name || "").trim().replace(/_\d{8}$/, "");
  if (name && name !== s.code && !/^\d{8}$/.test(name)) return name;
  return krxNames[s.code] || "종목명 미등록";
}
let experiment,
  nodes = [],
  selected = "",
  family = "all",
  rootFilter = "all",
  stage = "Validation",
  tab = "performance",
  symbolMetric = "net",
  symbolSort = "desc",
  symbolQuery = "",
  symbolPage = 0,
  tradePage = 0,
  currentData = null,
  currentParent = null,
  requestNumber = 0;
const pageSize = 12,
  cache = new Map();
function selectedNode() {
  return nodes.find((n) => n.id === selected);
}
async function loadStage(n, which) {
  const file = n.stages[which].file;
  if (!cache.has(file)) {
    cache.set(
      file,
      atlasFetch(file)
        .then((r) => {
          if (!r.ok) throw new Error("데이터 파일을 불러오지 못했습니다.");
          return r.json();
        })
        .catch((e) => {
          cache.delete(file);
          throw e;
        }),
    );
  }
  return cache.get(file);
}
function ancestors(id) {
  const ids = new Set([id]);
  let n = nodes.find((n) => n.id === id);
  while (n?.parent) {
    ids.add(n.parent);
    n = nodes.find((v) => v.id === n.parent);
  }
  return ids;
}
function drawGraph() {
  if (!nodes.length || !$("#canvas").clientWidth) return;
  const compact =
    $("#canvas").clientWidth < 600 || nodes.some((n) => n.round > 1);
  $(".graph-panel").classList.toggle("compact-lineage", compact);
  const roots = nodes.filter(
    (n) =>
      !n.parent &&
      (family === "all" || n.family === family) &&
      (rootFilter === "all" || n.id === rootFilter),
  );
  let y = 24;
  const visible = [];
  const childrenOf = (id) => nodes.filter((n) => n.parent === id);
  function visit(n, depth = 0) {
    visible.push({ ...n, col: depth, y });
    y += 208;
    childrenOf(n.id).forEach((child) => visit(child, depth + 1));
  }
  for (const root of roots) {
    if (compact) {
      visit(root);
      y += 30;
    } else {
      const children = childrenOf(root.id);
      visible.push({
        ...root,
        col: 0,
        y: y + Math.max(0, children.length - 1) * 104,
      });
      children.forEach((n, i) =>
        visible.push({ ...n, col: 1, y: y + i * 208 }),
      );
      y += Math.max(1, children.length) * 208 + 30;
    }
  }
  const indent = (n) => 3 + Math.min(n.col, 3) * 5;

  const height = Math.max(440, y),
    path = ancestors(selected),
    profitScale = Math.max(
      1,
      ...nodes.flatMap((n) =>
        Object.values(n.stages).map((s) => Math.abs(s.net)),
      ),
    );
  $("#canvas").style.height = height + "px";
  $("#nodes").innerHTML = visible
    .map(
      (n) =>
        `<button class="node ${selected === n.id ? "selected" : ""}" data-node="${esc(n.id)}" style="left:${compact ? indent(n) : n.col === 0 ? 5 : 57}%;top:${n.y}px;width:${compact ? 94 - indent(n) : 36}%" aria-pressed="${selected === n.id}" title="${esc(n.title)}"><span class="node-top"><span>${compact ? (n.parent ? "정제 " + n.round + "차 · " : "원본 · ") : ""}${esc(n.id.replace(n.family + "__", ""))}</span><span class="family-tag">${esc(n.family)}${n.hasChildren ? '<i class="parent-dot"></i>' : ""}</span></span><strong>${esc(n.title)}</strong><span class="node-stage-profits">${[
          "Discovery",
          "Validation",
          "Final",
        ]
          .map((which) => {
            const v = n.stages[which],
              label =
                Math.abs(v.net) >= 10000
                  ? (v.net >= 0 ? "+" : "−") +
                    (Math.abs(v.net) / 10000).toFixed(1) +
                    "만"
                  : money(v.net);
            return `<span class="node-stage-profit" data-profit-stage="${which}" title="${which} · ${experiment.stages[which].map(dateLabel).join(", ")} · 실현손익 ${money(v.net)}원${v.portfolioState === "INCOMPLETE" ? " · 계좌 집계 미완료" : ""} · 청산 ${number(v.count)}건" aria-label="${which} 순손익 ${money(v.net)}원"><span>${which}</span><span class="node-stage-track" aria-hidden="true"><i class="${v.net < 0 ? "loss" : ""}" style="left:${v.net < 0 ? 50 - (Math.abs(v.net) / profitScale) * 50 : 50}%;width:${(Math.abs(v.net) / profitScale) * 50}%"></i></span><b class="${v.net < 0 ? "negative" : ""}">${label}${v.portfolioState === "INCOMPLETE" ? " *" : ""}</b></span>`;
          })
          .join(
            "",
          )}</span><span class="node-profit-unit" title="모든 전략·구간에 동일한 눈금 적용. 왼쪽 −${number(profitScale)}원 / 중앙 0원 / 오른쪽 +${number(profitScale)}원">실현손익(원) · 비용 차감 · 공통 눈금 · 중앙 0</span></button>`,
    )
    .join("");
  const w = $("#canvas").clientWidth;
  $("#connections").setAttribute("viewBox", `0 0 ${w} ${height}`);
  $("#connections").innerHTML = visible
    .filter((n) => n.parent)
    .map((n) => {
      const p = visible.find((p) => p.id === n.parent);
      const x1 = w * 0.41,
        x2 = w * 0.57,
        y1 = p.y + 92,
        y2 = n.y + 92;
      return `<path class="edge ${path.has(n.id) ? "highlight" : ""}" d="${compact ? `M${(w * (indent(p) + 2)) / 100} ${p.y + 184} V${y2} H${(w * indent(n)) / 100}` : `M${x1} ${y1} C${(x1 + x2) / 2} ${y1},${(x1 + x2) / 2} ${y2},${x2} ${y2}`}"/>`;
    })
    .join("");
  $("#nodes")
    .querySelectorAll("button")
    .forEach((b) => (b.onclick = () => selectNode(b.dataset.node)));
}
let lineageWindowY = null,
  detailLayoutSnapshot = null;
function selectNode(id) {
  if (innerWidth <= 960) lineageWindowY = scrollY;
  selected = id;
  orderPage = 0;
  orderQuery = "";
  orderFilter = "all";
  orderReason = "all";
  symbolPage = 0;
  symbolQuery = "";
  drawGraph();
  renderDetail();
  if (innerWidth <= 960)
    $("#details").scrollIntoView({
      behavior: matchMedia("(prefers-reduced-motion:reduce)").matches
        ? "instant"
        : "smooth",
      block: "start",
    });
}
function dateRange() {
  return experiment.stages[stage].map(dateLabel).join(", ");
}
function stageButtons() {
  return `<div class="stage-picker">${Object.keys(experiment.stages)
    .map(
      (s) =>
        `<button data-stage="${s}" class="${s === stage ? "selected" : ""}" aria-pressed="${s === stage}">${s}</button>`,
    )
    .join("")}</div>`;
}
function series(t, keys) {
  let sum = 0;
  const buckets = new Map();
  for (const r of t) {
    const key = Math.floor(r.exitTime / 3600) * 3600 + 3600;
    buckets.set(key, (buckets.get(key) || 0) + r.net);
  }
  return keys.map((k) => (sum += buckets.get(k) || 0));
}
function chart(t, parent = null) {
  const keys = [
    ...new Set([
      ...experiment.stages[stage].flatMap((d) =>
        [9, 10, 11, 12, 13, 14, 15, 16].map(
          (h) =>
            Date.parse(
              `${d.slice(0, 4)}-${d.slice(4, 6)}-${d.slice(6, 8)}T${String(h).padStart(2, "0")}:00:00Z`,
            ) / 1000,
        ),
      ),
      ...t.map((r) => Math.floor(r.exitTime / 3600) * 3600 + 3600),
      ...(parent || []).map((r) => Math.floor(r.exitTime / 3600) * 3600 + 3600),
    ]),
  ].sort((a, b) => a - b);
  const child = series(t, keys),
    prior = parent ? series(parent, keys) : null,
    all = [0, ...child, ...(prior || [])],
    lo = Math.min(...all),
    hi = Math.max(...all),
    pad = Math.max((hi - lo) * 0.12, 1000),
    min = lo - pad,
    max = hi + pad;
  const y = (v) => 154 - ((v - min) / (max - min)) * 128,
    x = (i) => 48 + (i * 285) / (keys.length - 1 || 1),
    pts = (vs) => vs.map((v, i) => `${x(i)},${y(v)}`).join(" ");
  const ticks = [hi, 0, lo].filter((v, i, a) => a.indexOf(v) === i);
  const guides = ticks
    .map(
      (v) =>
        `<line x1="48" x2="333" y1="${y(v)}" y2="${y(v)}" class="${v === 0 ? "zero-line" : "chart-grid"}"/><text x="42" y="${y(v) + 3}" text-anchor="end" class="axis-label">${Math.abs(v) >= 10000 ? (v / 10000).toFixed(1) + "만" : number(v)}</text>`,
    )
    .join("");
  const labelIndices = new Set([
    0,
    Math.floor(keys.length / 3),
    Math.floor((keys.length * 2) / 3),
    keys.length - 1,
  ]);
  return `<div class="plot-card"><div class="plot-heading"><b>누적 실현손익</b><span>원 · 시간대별 청산 합계 <button class="replay-motion" aria-label="차트 애니메이션 다시 보기">↻</button></span></div>${parent ? '<div class="plot-legend"><span><i></i>자식</span><span><i class="parent-line"></i>부모</span></div>' : ""}<svg class="equity-plot" viewBox="0 0 350 185" role="img" aria-label="실제 백테스트 장부의 시간대별 누적 실현손익${parent ? " 부모 자식 비교" : ""}"><title>청산된 거래의 순손익 합계. ${keys.map((k, i) => `${stamp(k)}: ${money(child[i])}원${prior ? ", 부모 " + money(prior[i]) + "원" : ""}`).join("; ")}</title>${guides}<g class="chart-series">${prior ? `<polyline class="parent-curve" points="${pts(prior)}"/>` : ""}<polyline class="child-curve" points="${pts(child)}"/>${child.map((v, i) => `<circle class="chart-point" tabindex="0" role="button" aria-label="${stamp(keys[i])} ${money(v)}원" data-readout="${stamp(keys[i])}까지 · ${parent ? "자식 " : ""}${money(v)}원${prior ? " / 부모 " + money(prior[i]) + "원" : ""}" cx="${x(i)}" cy="${y(v)}" r="3"><title>${money(v)}원</title></circle>`).join("")}</g>${keys.map((k, i) => (labelIndices.has(i) ? `<text x="${x(i)}" y="170" text-anchor="${i === 0 ? "start" : i === keys.length - 1 ? "end" : "middle"}" class="axis-label">${stamp(k).slice(0, 10)}<tspan x="${x(i)}" dy="9">${clock(k).slice(0, 5)}</tspan></text>` : "")).join("")}</svg><div class="chart-readout">${t.length ? "청산 시점 기준 · 미실현 손익 제외" : "청산 거래 없음 · 실현손익 0"}<span>점을 선택해 정확한 값 확인 · 장부 시각(KRX)</span></div></div>`;
}
function bars(
  rows,
  {
    unit = "원",
    signed = true,
    metric = "net",
    clickable = false,
    percent = false,
    scale = null,
  } = {},
) {
  const max = percent
    ? 100
    : (scale ?? Math.max(1, ...rows.map((r) => Math.abs(r.value ?? 0))));
  return `<div class="bar-chart" data-metric="${metric}"><div class="bar-scale"><span>${signed ? "−" + number(max) : "0"}</span><span>${signed ? "0" : ""}</span><span>${number(max)}${unit}</span></div>${rows
    .map((r) => {
      const width = (Math.abs(r.value ?? 0) / max) * (signed ? 50 : 100),
        left = signed ? (r.value < 0 ? 50 - width : 50) : 0;
      return `<${clickable ? "button" : "div"} class="bar-row ${clickable ? "symbol-button" : ""}" ${clickable ? `data-symbol="${esc(r.symbol)}" title="${esc(r.label)} · ${esc(r.symbol)} 거래 상세"` : ""} aria-label="${esc(r.label)} ${r.value == null ? "기록 없음" : (signed ? money(r.value) : percent ? r.value.toFixed(2) : number(r.value)) + unit}${clickable ? ", 거래 상세" : ""}"><span class="bar-label">${esc(r.label)}${r.sub ? `<small>${esc(r.sub)}</small>` : ""}</span><span class="bar-track ${signed ? "diverging" : ""}"><i class="bar-fill ${r.value < 0 ? "loss" : ""}" style="left:${left}%;width:${width}%"></i></span><span class="bar-value ${r.value < 0 ? "negative" : ""}">${r.value == null ? "—" : signed ? money(r.value) : percent ? r.value.toFixed(2) : number(r.value)}<small>${r.value == null ? "" : unit}</small></span></${clickable ? "button" : "div"}>`;
    })
    .join("")}</div>`;
}
function outcome(s) {
  const flat = s.count - s.wins - s.losses;
  return `<div class="plot-card"><div class="plot-heading"><b>수익 거래 비율 <strong>${s.count ? pct(s.wins / s.count) : "—"}</strong></b><span>청산 ${number(s.count)}건</span></div><div class="outcome-track" role="img" aria-label="수익 ${s.wins}건, 손실 ${s.losses}건, 손익 0 ${flat}건">${s.count ? `<span style="width:${(s.wins / s.count) * 100}%">${number(s.wins)}</span><span class="loss" style="width:${(s.losses / s.count) * 100}%">${number(s.losses)}</span>${flat ? `<span class="flat" style="width:${(flat / s.count) * 100}%">${flat}</span>` : ""}` : ""}</div><div class="outcome-legend"><span>수익 ${number(s.wins)}건</span><span>손실 ${number(s.losses)}건 · 손익 0 ${flat}건</span></div></div>`;
}
function fillCard(s) {
  return `<div class="plot-card fill-card"><div class="plot-heading"><b>진입 주문 체결률 <strong>${pct(s.fillRate)}</strong></b><span>일부라도 체결된 주문의 비율</span></div>${bars(
    [
      {
        label: "주문 체결률",
        value: s.fillRate == null ? null : s.fillRate * 100,
      },
      {
        label: "수량 체결률",
        value: s.quantityFillRate == null ? null : s.quantityFillRate * 100,
      },
    ],
    { unit: "%", signed: false, percent: true, metric: "fill-rate" },
  )}<div class="fill-counts"><span>체결 주문 <b>${number(s.filled)}</b></span><span>제출 주문 <b>${number(s.orders)}</b></span><span>부분 체결 <b>${number(s.partial)}</b></span></div><p class="detail-hint">주문 체결률 = 일부라도 체결된 주문 수 ÷ 제출 주문 수.<br>수량 체결률 = 총 체결 수량 ÷ 총 제출 수량.<br>두 지표 모두 거절 ${number(s.rejected)}건 제외. 부분 체결 후 취소도 실제 체결분은 포함.</p></div>`;
}
function daily(t) {
  return experiment.stages[stage].map((date) => {
    const fills = t.filter(
      (t) =>
        new Date(t.exitTime * 1000)
          .toISOString()
          .slice(0, 10)
          .replaceAll("-", "") === date,
    );
    return {
      date: dateLabel(date),
      count: fills.length,
      net: fills.reduce((a, b) => a + b.net, 0),
    };
  });
}
function symbolRows(data, parent = null) {
  const codes = parent
      ? [
          ...new Set([
            ...data.symbols.map((s) => s.code),
            ...parent.symbols.map((s) => s.code),
          ]),
        ]
      : data.symbols.map((s) => s.code),
    own = new Map(data.symbols.map((s) => [s.code, s])),
    prior = new Map((parent?.symbols || []).map((s) => [s.code, s]));
  return codes.map((code) => {
    const s = own.get(code),
      p = prior.get(code),
      info = s || p;
    let value = (s?.net || 0) - (parent ? p?.net || 0 : 0);
    if (!parent && symbolMetric === "count") value = s.count;
    if (!parent && symbolMetric === "wins")
      value = s.count ? (s.wins / s.count) * 100 : null;
    if (!parent && ["fillRate", "quantityFillRate"].includes(symbolMetric))
      value = s[symbolMetric] == null ? null : s[symbolMetric] * 100;
    return {
      symbol: code,
      label: symbolName(info),
      value,
      sub: parent ? "" : `체결 ${number(s.filled)} / 주문 ${number(s.orders)}`,
      count: s?.count || 0,
    };
  });
}
function renderSymbols() {
  const parent = tab === "compare" ? currentParent : null;
  let rows = symbolRows(currentData, parent);
  const signed = !!parent || symbolMetric === "net";
  const max = Math.max(1, ...rows.map((r) => Math.abs(r.value ?? 0)));
  const q = symbolQuery.trim().toLowerCase();
  if (q)
    rows = rows.filter((r) =>
      (r.label + " " + r.symbol).toLowerCase().includes(q),
    );
  rows.sort((a, b) => {
    if (a.value == null || b.value == null)
      return a.value == null && b.value == null
        ? a.symbol.localeCompare(b.symbol)
        : a.value == null
          ? 1
          : -1;
    return (
      (symbolSort === "asc" ? a.value - b.value : b.value - a.value) ||
      a.symbol.localeCompare(b.symbol)
    );
  });
  const pages = Math.max(1, Math.ceil(rows.length / pageSize));
  symbolPage = Math.min(symbolPage, pages - 1);
  const slice = rows.slice(symbolPage * pageSize, (symbolPage + 1) * pageSize);
  $("#symbol-chart").innerHTML = rows.length
    ? bars(slice, {
        clickable: true,
        signed,
        percent:
          !parent &&
          ["wins", "fillRate", "quantityFillRate"].includes(symbolMetric),
        unit: signed ? "원" : symbolMetric === "count" ? "건" : "%",
        metric: parent ? "delta" : symbolMetric,
        scale: max,
      })
    : '<p class="empty-state">검색 결과가 없습니다.</p>';
  $("#symbol-pagination").innerHTML =
    `<span>${number(rows.length)}종목 · ${symbolPage + 1}/${pages} · ${symbolSort === "asc" ? "오름차순" : "내림차순"}</span><button id="symbols-prev" aria-label="이전 종목" ${symbolPage === 0 ? "disabled" : ""}>←</button><button id="symbols-next" aria-label="다음 종목" ${symbolPage >= pages - 1 ? "disabled" : ""}>→</button>`;
  $("#symbols-prev").onclick = () => {
    symbolPage--;
    renderSymbols();
  };
  $("#symbols-next").onclick = () => {
    symbolPage++;
    renderSymbols();
  };
  $("#symbol-chart")
    .querySelectorAll("[data-symbol]")
    .forEach((b) => (b.onclick = () => openTrades(b.dataset.symbol)));
  $("#symbol-chart")
    .querySelectorAll(".bar-chart")
    .forEach((el) => motionObserver.observe(el));
}
function symbolSection(compare = false) {
  return `<div class="section-title"><b>${compare ? "종목별 손익 변화" : "종목별 성과"}</b><span>${compare ? "자식 − 부모 · 원" : "막대 선택 → 거래 상세"}</span></div>${
    compare
      ? ""
      : `<div class="metric-switch">${[
          ["net", "순손익"],
          ["count", "거래 수"],
          ["wins", "승률"],
          ["fillRate", "주문 체결률"],
          ["quantityFillRate", "수량 체결률"],
        ]
          .map(
            ([m, l]) =>
              `<button data-metric-choice="${m}" class="${m === symbolMetric ? "selected" : ""}" aria-pressed="${m === symbolMetric}">${l}</button>`,
          )
          .join("")}</div>`
  }<div class="symbol-controls"><input class="symbol-search" id="symbol-search" type="search" placeholder="종목명 또는 코드 검색" aria-label="종목 검색" value="${esc(symbolQuery)}"><label class="symbol-sort-label">정렬<select id="symbol-sort" aria-label="종목별 성과 정렬"><option value="desc" ${symbolSort === "desc" ? "selected" : ""}>내림차순 · 큰 값부터</option><option value="asc" ${symbolSort === "asc" ? "selected" : ""}>오름차순 · 작은 값부터</option></select></label></div><div id="symbol-chart"></div><div class="pagination" id="symbol-pagination"></div><p class="detail-hint">${compare ? "← 악화 · 개선 → / 클릭하면 자식의 거래 표시" : "종목별 손익 합계 = 청산 거래 실현손익 · 모든 장부 종목 검색 가능"}</p>`;
}
function renderPerformance(n, data) {
  const s = data.stats;
  return `<div class="metric-label">${stage} · 청산 거래 실현손익 <span class="stage-dates">${dateRange()}</span></div><div class="big-number ${s.net < 0 ? "negative" : ""}">${money(s.net)}<small>원 <span class="return-value">${pct(s.net / s.initial)}</span></small></div>${chart(data.trades)}${fillCard(s)}${outcome(s)}<div class="plot-card"><div class="plot-heading"><b>일별 청산 거래</b><span>${number(s.count)}건</span></div>${bars(
    daily(data.trades).map((d) => ({ label: d.date, value: d.count })),
    { unit: "건", signed: false, metric: "daily-count" },
  )}</div>${symbolSection()}${sourceInfo(data)}`;
}
function sourceInfo(data) {
  return `<details class="source-info"><summary>데이터 출처 · 계산 기준</summary><p>저장된 백테스트 결과의 스냅샷. 실거래·실시간 모니터링 아님.</p><p>초기자금 ${number(data.stats.initial)}원. 손익은 청산 장부의 비용 차감 후 순손익 합계.</p><p>주문 체결률은 주문 건수 기준, 수량 체결률은 총 주문 수량 기준으로 재계산합니다. 거절 주문은 제외합니다.</p><code>${esc(data.source.ledger)}</code><small>원장 SHA-256: ${esc(data.source.sha256)}</small><a href="${esc(selectedNode().stages[stage].file)}" download>현재 전략 데이터 JSON ↓</a></details>`;
}
function comparison(n, p, data, parent) {
  if (!p)
    return '<div class="empty-state">초기 전략이라 부모가 없습니다. 정제 자식을 선택하면 비교할 수 있습니다.</div>';
  const delta = data.stats.net - parent.stats.net;
  return `<div class="comparison-names"><span>부모 <b>${esc(p.id)}</b></span><span>자식 <b>${esc(n.id)}</b></span></div><div class="metric-label">${stage} · 부모 대비 순손익 차이</div><div class="big-number ${delta < 0 ? "negative" : ""}">${money(delta)}<small>원</small></div>${chart(data.trades, parent.trades)}<div class="plot-card"><div class="plot-heading"><b>진입 주문 체결률 비교</b><span>동일한 분모 정의</span></div>${bars(
    [
      {
        label: "부모",
        value:
          parent.stats.fillRate == null ? null : parent.stats.fillRate * 100,
        sub: `${number(parent.stats.filled)}/${number(parent.stats.orders)}`,
      },
      {
        label: "자식",
        value: data.stats.fillRate == null ? null : data.stats.fillRate * 100,
        sub: `${number(data.stats.filled)}/${number(data.stats.orders)}`,
      },
    ],
    { signed: false, percent: true, unit: "%", metric: "compare-fill" },
  )}</div><div class="plot-card"><div class="plot-heading"><b>진입 수량 체결률 비교</b><span>총 체결 수량 ÷ 총 제출 수량</span></div>${bars(
    [
      {
        label: "부모",
        value:
          parent.stats.quantityFillRate == null
            ? null
            : parent.stats.quantityFillRate * 100,
      },
      {
        label: "자식",
        value:
          data.stats.quantityFillRate == null
            ? null
            : data.stats.quantityFillRate * 100,
      },
    ],
    {
      signed: false,
      percent: true,
      unit: "%",
      metric: "compare-quantity-fill",
    },
  )}</div>${symbolSection(true)}<details class="condition condition-diff"><summary>부모·자식 진입 조건 보기</summary><small>부모</small><code>${esc(p.rule)}</code><small>자식</small><code>${esc(n.rule)}</code></details><button class="quiet" id="go-parent">← 부모 전략 열기</button>${sourceInfo(data)}`;
}
function condition(n) {
  return `<div class="condition"><div class="eyebrow">FROZEN STRATEGY · 실제 실행 조건</div><h3>진입 조건</h3><code>${esc(n.rule)}</code><p class="detail-hint">대괄호는 파라미터 이름. rolling_quantile 값은 가격이 아닌 분위수입니다.</p><h3>선택된 파라미터</h3>${Object.entries(
    n.parameters,
  )
    .map(
      ([k, v]) =>
        `<div class="info-row"><span>${esc(k)}<small>${esc(n.parameterKinds[k])}</small></span><b>${esc(v)}</b></div>`,
    )
    .join(
      "",
    )}<h3>실험에 기록된 전략 설명</h3><p>${esc(n.desc)}</p><p class="detail-hint">전략 생성 시 작성된 설명이며 성과가 입증됐다는 뜻은 아닙니다.</p><h3>고정 실행 설정</h3><div class="info-row"><span>초기자금 / 주문금액</span><b>${number(n.execution.initial)} / ${number(n.execution.notional)}원</b></div><div class="info-row"><span>동시 주문 상한</span><b>${number(n.execution.maxOrders)}</b></div><div class="info-row"><span>왕복 비용</span><b>${number(n.execution.feeBps)}bps</b></div><div class="info-row"><span>주문 지연</span><b>${n.execution.latencyMs == null ? "해당 프로필에 기록 없음" : n.execution.latencyMs + "ms"}</b></div><div class="info-row"><span>선택된 청산</span><b>${esc(n.exit)}</b></div></div>`;
}
const motionObserver = new IntersectionObserver(
  (entries) => {
    for (const entry of entries) {
      if (entry.isIntersecting) {
        entry.target.classList.add("is-visible");
        motionObserver.unobserve(entry.target);
      }
    }
  },
  { threshold: 0.15 },
);
function bindChartInteractions(root) {
  root
    .querySelectorAll(".plot-card,.bar-chart")
    .forEach((el) => motionObserver.observe(el));
  root.querySelectorAll(".equity-plot").forEach((svg) => {
    const points = [...svg.querySelectorAll(".chart-point")],
      card = svg.closest(".plot-card");
    const guide = document.createElementNS(
      "http://www.w3.org/2000/svg",
      "line",
    );
    guide.setAttribute("class", "hover-guide");
    guide.setAttribute("y1", "26");
    guide.setAttribute("y2", "154");
    guide.style.display = "none";
    svg.append(guide);
    const show = (point) => {
      card.querySelector(".chart-readout").textContent = point.dataset.readout;
      points.forEach((p) => p.classList.toggle("active-point", p === point));
      guide.setAttribute("x1", point.getAttribute("cx"));
      guide.setAttribute("x2", point.getAttribute("cx"));
      guide.style.display = "";
    };
    points.forEach((point) => {
      point.addEventListener("mouseenter", () => show(point));
      point.addEventListener("focus", () => show(point));
      point.addEventListener("click", () => show(point));
      point.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          show(point);
        }
      });
    });
    svg.addEventListener("pointermove", (e) => {
      const pos = svg.createSVGPoint();
      pos.x = e.clientX;
      pos.y = e.clientY;
      const x = pos.matrixTransform(svg.getScreenCTM().inverse()).x;
      show(
        points.reduce((a, b) =>
          Math.abs(Number(a.getAttribute("cx")) - x) <
          Math.abs(Number(b.getAttribute("cx")) - x)
            ? a
            : b,
        ),
      );
    });
    svg.addEventListener("pointerleave", () => {
      guide.style.display = "none";
      points.forEach((p) => p.classList.remove("active-point"));
    });
    card.querySelector(".replay-motion").onclick = () => {
      card.classList.add("manual-replay");
      card.classList.remove("is-visible");
      void card.offsetWidth;
      card.classList.add("is-visible");
    };
  });
}
const orderCache = new Map();
let currentOrders = null,
  orderQuery = "",
  orderFilter = "all",
  orderReason = "all",
  orderPage = 0;
const terminalLabels = {
  filled: "전량 체결",
  cancelled_timeout: "시간 종료",
  REPLACED_BY_STRONGER: "다른 주문으로 교체",
  CANCEL_FOR_EXIT: "청산을 위한 잔량 취소",
  REJECTED_INSUFFICIENT_CASH: "주문 가능 현금 부족",
  REJECTED_SLOTS_FULL: "동시 주문·보유 한도 초과",
  REJECTED_BELOW_ONE_SHARE: "1주 미만 주문",
  OPEN: "진입 주문 미종료",
};
const categoryLabels = {
  all: "전체 진입 시도",
  posted: "제출 주문",
  rejected: "제출 전 거절",
  full: "전량 체결",
  partial: "부분 체결",
  unfilled: "미체결",
};
const terminalText = (r) => terminalLabels[r] || r || "종료 사유 기록 없음";
const orderCategory = (o) =>
  o.reason.startsWith("REJECTED") || o.qty <= 0
    ? "rejected"
    : o.filled <= 0
      ? "unfilled"
      : o.filled >= o.qty
        ? "full"
        : "partial";
async function loadOrders(n, which) {
  const file = n.stages[which].ordersFile;
  if (!file) throw new Error("이 구간의 주문 장부가 아직 연결되지 않았습니다.");
  if (!orderCache.has(file)) {
    if (orderCache.size >= 3) orderCache.delete(orderCache.keys().next().value);
    const pending = atlasFetch(file)
      .then((r) => {
        if (!r.ok) throw new Error("주문 장부를 불러오지 못했습니다.");
        return new Response(
          r.body.pipeThrough(new DecompressionStream("gzip")),
        ).json();
      })
      .then((d) => ({
        ...d,
        rows: undefined,
        orders: d.rows.map(
          ([
            symbol,
            id,
            time,
            reason,
            qty,
            filled,
            fillTime,
            price,
            bid,
            ask,
          ]) => ({
            symbol,
            id,
            time,
            reason: reason || "",
            qty,
            filled,
            fillTime,
            price,
            bid,
            ask,
          }),
        ),
      }));
    orderCache.set(file, pending);
    pending.catch(() => {
      if (orderCache.get(file) === pending) orderCache.delete(file);
    });
  }
  return orderCache.get(file);
}
function renderAnatomy(data, orders) {
  const c = orders.counts,
    rate = (v, total) => (total ? pct(v / total) : "—");
  const item = (key, count, total) =>
    `<button class="order-flow-item" data-order-filter="${key}" aria-pressed="${orderFilter === key}"><span>${categoryLabels[key]}</span><b>${number(count)}</b><small>${rate(count, total)} · ${key === "full" || key === "partial" || key === "unfilled" ? "제출 주문" : "전체 시도"} 대비</small></button>`;
  const reasons = new Map(),
    rejections = new Map();
  orders.orders.forEach((o) => {
    const group = orderCategory(o) === "rejected" ? rejections : reasons;
    group.set(o.reason, (group.get(o.reason) || 0) + 1);
  });
  const reasonChart = (map, metric) =>
    bars(
      [...map]
        .sort((a, b) => b[1] - a[1])
        .map(([r, count]) => ({ label: terminalText(r), value: count })),
      { signed: false, unit: "건", metric },
    );
  return `<div class="section-title"><b>주문 흐름</b><span>${stage} · ${dateRange()}</span></div><p class="detail-hint">숫자를 선택하면 아래 주문 목록을 좁혀 봅니다. 백테스트 진입 기록 기준입니다.</p><div class="order-flow">${item("all", c.attempts, c.attempts)}<div class="order-flow-branches">${item("rejected", c.rejected, c.attempts)}${item("posted", c.posted, c.attempts)}</div><p class="order-flow-arrow">제출 주문 ↓</p><div class="order-flow-outcomes">${item("full", c.full, c.posted)}${item("partial", c.partial, c.posted)}${item("unfilled", c.unfilled, c.posted)}</div></div>${fillCard(data.stats)}<div class="plot-card order-reasons"><div class="plot-heading"><b>제출 후 종료 사유</b><span>${number(c.posted)}건</span></div>${reasons.size ? reasonChart(reasons, "order-reasons") : '<p class="empty-state">제출 주문 없음</p>'}<p class="detail-hint">시간 종료·잔량 취소에는 부분 체결 주문도 포함됩니다. 체결 여부는 위 주문 흐름에서 구분합니다.</p></div><details class="source-info"><summary>제출 전 거절 사유 · ${number(c.rejected)}건</summary>${rejections.size ? reasonChart(rejections, "order-rejections") : "<p>거절 기록 없음</p>"}</details><div class="section-title" id="orders-title"><b>주문 검색 목록</b><span>진입 기록 시각순</span></div><input id="order-search" class="symbol-search" type="search" aria-label="주문 검색" placeholder="종목명·코드·주문 번호 검색" value="${esc(orderQuery)}"><div class="order-filters"><select id="order-filter" aria-label="주문 체결 상태">${Object.entries(
    categoryLabels,
  )
    .map(
      ([k, v]) =>
        `<option value="${k}" ${k === orderFilter ? "selected" : ""}>${v}</option>`,
    )
    .join(
      "",
    )}</select><select id="order-reason" aria-label="주문 종료 사유"><option value="all">모든 종료 사유</option>${[
    ...new Set(orders.orders.map((o) => o.reason)),
  ]
    .sort()
    .map(
      (r) =>
        `<option value="${esc(r)}" ${r === orderReason ? "selected" : ""}>${esc(terminalText(r))}</option>`,
    )
    .join(
      "",
    )}</select></div><div class="pagination" id="order-pagination"></div><div id="order-list"></div><p class="detail-hint">주문을 펼치면 가격·수량·시각을 확인할 수 있습니다. 취소·만료 시각과 주문 지정가는 이 장부에 별도 저장되지 않아 추정하지 않습니다.</p><details class="source-info"><summary>주문 장부 출처</summary><p>전체 진입 시도 포함. 거절 또는 주문 수량 0 이하는 제출 전 거절로 분류. 시각은 장부 시각(KRX)입니다.</p><code>${esc(orders.source.ledger)}</code><small>SHA-256: ${esc(orders.source.sha256)}</small><a href="${esc(selectedNode().stages[stage].ordersFile)}" download>전체 주문 데이터 JSON.gz ↓</a></details>`;
}
function renderOrderList() {
  const names = new Map(
      currentData.symbols.map((s) => [s.code, symbolName(s)]),
    ),
    q = orderQuery.trim().toLowerCase();
  const rows = currentOrders.orders.filter((o) => {
    const category = orderCategory(o);
    return (
      (orderFilter === "all" ||
        (orderFilter === "posted"
          ? category !== "rejected"
          : category === orderFilter)) &&
      (orderReason === "all" || o.reason === orderReason) &&
      (!q ||
        `${o.symbol} ${names.get(o.symbol) || symbolName({code: o.symbol})} ${o.id}`
          .toLowerCase()
          .includes(q))
    );
  });
  const pages = Math.max(1, Math.ceil(rows.length / 20));
  orderPage = Math.min(orderPage, pages - 1);
  $("#order-pagination").innerHTML =
    `<span>${number(rows.length)}건 · ${orderPage + 1}/${pages}</span><button id="orders-prev" aria-label="이전 주문" ${orderPage === 0 ? "disabled" : ""}>←</button><button id="orders-next" aria-label="다음 주문" ${orderPage === pages - 1 ? "disabled" : ""}>→</button>`;
  const pair = (label, value) =>
    `<div><dt>${label}</dt><dd>${value}</dd></div>`;
  $("#order-list").innerHTML =
    rows
      .slice(orderPage * 20, (orderPage + 1) * 20)
      .map((o) => {
        const category = orderCategory(o),
          wait =
            o.fillTime != null && o.time != null && o.fillTime >= o.time
              ? (o.fillTime - o.time).toFixed(3) + "초"
              : "기록 없음";
        return `<details class="order-record"><summary><span><b>${esc(names.get(o.symbol) || symbolName({code: o.symbol}))}</b><small>${o.symbol} · #${o.id} · ${esc(stamp(o.time))}</small></span><span class="order-record-status">${categoryLabels[category]}<small>${number(o.filled)} / ${number(o.qty)}주</small></span></summary><p>${esc(terminalText(o.reason))}</p><dl>${pair("진입 기록 시각", esc(stamp(o.time)))}${pair("최초 체결 시각", esc(stamp(o.fillTime)))}${pair("첫 체결까지", wait)}${pair("체결 / 주문 수량", number(o.filled) + " / " + number(o.qty) + "주")}${pair("평균 체결가", o.price == null ? "기록 없음" : number(o.price) + "원")}${pair("주문 지정가", "별도 기록 없음")}${pair("진입 기록 최우선 매수호가", o.bid == null ? "기록 없음" : number(o.bid) + "원")}${pair("진입 기록 최우선 매도호가", o.ask == null ? "기록 없음" : number(o.ask) + "원")}</dl><code>${esc(o.reason || "종료 사유 기록 없음")}</code>${category === "partial" ? '<p class="detail-hint">일부 수량은 실제 체결됐고, 나머지는 위 사유로 종료됐습니다.</p>' : ""}</details>`;
      })
      .join("") || '<p class="empty-state">조건에 맞는 주문이 없습니다.</p>';
  $("#orders-prev").onclick = () => {
    orderPage--;
    renderOrderList();
  };
  $("#orders-next").onclick = () => {
    orderPage++;
    renderOrderList();
  };
  document
    .querySelectorAll("[data-order-filter]")
    .forEach((b) =>
      b.setAttribute("aria-pressed", b.dataset.orderFilter === orderFilter),
    );
}
function bindAnatomy() {
  if (![...$("#order-reason").options].some((o) => o.value === orderReason))
    orderReason = "all";
  $("#order-reason").value = orderReason;
  renderOrderList();
  $("#order-search").oninput = (e) => {
    orderQuery = e.target.value;
    orderPage = 0;
    renderOrderList();
  };
  $("#order-filter").onchange = (e) => {
    orderFilter = e.target.value;
    orderPage = 0;
    renderOrderList();
  };
  $("#order-reason").onchange = (e) => {
    orderReason = e.target.value;
    orderPage = 0;
    renderOrderList();
  };
  document.querySelectorAll("[data-order-filter]").forEach(
    (b) =>
      (b.onclick = () => {
        orderFilter = b.dataset.orderFilter;
        orderReason = "all";
        orderQuery = "";
        orderPage = 0;
        $("#order-filter").value = orderFilter;
        $("#order-reason").value = "all";
        $("#order-search").value = "";
        renderOrderList();
        $("#orders-title").scrollIntoView({
          behavior: matchMedia("(prefers-reduced-motion:reduce)").matches
            ? "instant"
            : "smooth",
          block: "start",
        });
      }),
  );
}

async function renderDetail({ stageOnly = false } = {}) {
  const body = $("#detail-body"),
    status = $("#detail-status");
  body.getAnimations().forEach((animation) => animation.cancel());
  if (stageOnly)
    body.style.minHeight = body.getBoundingClientRect().height + "px";
  body.classList.toggle("stage-refresh", stageOnly);
  status.textContent = "";
  if (!$("#stage-controls").children.length)
    $("#stage-controls").innerHTML = stageButtons();
  $("#stage-controls").hidden = tab === "condition";
  document.querySelectorAll("[data-stage]").forEach((b) => {
    b.classList.toggle("selected", b.dataset.stage === stage);
    b.setAttribute("aria-pressed", b.dataset.stage === stage);
  });
  const ticket = ++requestNumber,
    n = selectedNode();
  motionObserver.disconnect();
  if (!stageOnly)
    $("#detail-heading").innerHTML =
      `<div class="detail-kicker"><span>${esc(n.family)} / ${n.parent ? "REFINEMENT " + n.round : "ORIGINAL"}</span><span>실제 백테스트</span></div><h2 class="detail-title">${esc(n.title)}</h2><div class="detail-id">${esc(n.id)}</div><p class="detail-desc">${n.parent ? "부모 " + esc(n.parent) + " · " + esc(n.population) : esc(n.representation || "초기 전략")} / ${stage}</p>`;
  document.querySelectorAll("[data-tab]").forEach((b) => {
    b.classList.toggle("selected", b.dataset.tab === tab);
    b.setAttribute("aria-selected", b.dataset.tab === tab);
  });
  if (tab === "condition") {
    body.style.minHeight = "";
    body.inert = false;
    body.removeAttribute("aria-busy");
    body.innerHTML = condition(n);
    return;
  }
  body.inert = true;
  body.setAttribute("aria-busy", "true");
  status.textContent = stage + " 장부 불러오는 중…";
  try {
    const p = nodes.find((p) => p.id === n.parent),
      [data, parent, orders] = await Promise.all([
        loadStage(n, stage),
        tab === "compare" && p ? loadStage(p, stage) : null,
        tab === "anatomy" ? loadOrders(n, stage) : null,
      ]);
    if (ticket !== requestNumber) return;
    currentData = data;
    currentParent = parent;
    currentOrders = orders;
    $("#detail-body").innerHTML =
      tab === "performance"
        ? renderPerformance(n, data)
        : tab === "anatomy"
          ? renderAnatomy(data, orders)
          : comparison(n, p, data, parent);
    if (!stageOnly) body.style.minHeight = "";
    body.inert = false;
    body.removeAttribute("aria-busy");
    status.textContent = "";
    $(".detail-desc").textContent =
      (n.parent
        ? "부모 " + n.parent + " · " + n.population
        : n.representation || "초기 전략") +
      " / " +
      stage;
    if (
      data.stats.portfolioState === "INCOMPLETE" ||
      parent?.stats.portfolioState === "INCOMPLETE"
    )
      body.insertAdjacentHTML(
        "afterbegin",
        '<p class="portfolio-warning">계좌 집계 미완료 · 미청산 보유분 등은 제외한 청산 거래 실현손익입니다. 전체 계좌 수익률로 해석하지 마세요.</p>',
      );
    bindChartInteractions(body);
    if (tab === "anatomy") bindAnatomy();
    if ($("#symbol-chart")) {
      $("#symbol-sort").onchange = (e) => {
        symbolSort = e.target.value;
        symbolPage = 0;
        renderSymbols();
      };
      renderSymbols();
      $("#symbol-search").oninput = (e) => {
        symbolQuery = e.target.value;
        symbolPage = 0;
        renderSymbols();
      };
    }

    document.querySelectorAll("[data-metric-choice]").forEach(
      (b) =>
        (b.onclick = () => {
          symbolMetric = b.dataset.metricChoice;
          symbolPage = 0;
          document.querySelectorAll("[data-metric-choice]").forEach((x) => {
            x.classList.toggle("selected", x === b);
            x.setAttribute("aria-pressed", x === b);
          });
          renderSymbols();
        }),
    );
    if ($("#go-parent")) $("#go-parent").onclick = () => selectNode(p.id);
    if (stageOnly && !matchMedia("(prefers-reduced-motion:reduce)").matches)
      body.animate([{ opacity: 0.65 }, { opacity: 1 }], {
        duration: 240,
        easing: "ease-out",
      });
  } catch (e) {
    if (ticket === requestNumber) {
      body.inert = false;
      body.removeAttribute("aria-busy");
      status.innerHTML = `${esc(e.message)} <button class="quiet" id="retry-data">다시 불러오기</button>`;
      $("#retry-data").onclick = () => renderDetail({ stageOnly });
    }
  }
}
const reasonLabels = {
  trailing_ask_queue: "추적 지정가 체결",
  time_stop_market: "시간 종료 시장가",
  stop_loss_market: "손절 시장가",
  end_of_day: "장 마감",
};
function openTrades(symbol) {
  const data = currentData,
    sym = data.symbols.find((s) => s.code === symbol),
    t = data.trades.filter((t) => t.symbol === symbol),
    name = symbolName(sym || currentParent?.symbols.find((s) => s.code === symbol) || {code: symbol});
  $("#trade-title").textContent = `${name} · ${symbol}`;
  $("#trade-caption").textContent =
    `${selected} / ${stage} / 청산 ${number(t.length)}건 / 순손익 ${money(t.reduce((a, b) => a + b.net, 0))}원`;
  $("#trade-charts").innerHTML = (sym ? fillCard(sym) : "") + chart(t);
  $("#trade-rows").innerHTML = "";
  tradePage = 0;
  const tableRows = () => {
    const rows = t.slice(tradePage * 50, (tradePage + 1) * 50);
    $("#trade-rows").innerHTML =
      rows
        .map(
          (t) =>
            `<tr><td>${esc(stamp(t.fillTime))}</td><td>${esc(stamp(t.exitTime))}</td><td>${number(t.entry)}</td><td>${number(t.exit)}</td><td>${number(t.qty)} / ${number(t.orderQty)}${t.partial ? " (부분)" : ""}</td><td class="money ${t.net < 0 ? "negative" : ""}">${money(t.net)}</td><td>${esc(reasonLabels[t.reason] || t.reason)}</td></tr>`,
        )
        .join("") || '<tr><td colspan="7">청산 거래가 없습니다.</td></tr>';
    const pages = Math.max(1, Math.ceil(t.length / 50));
    $("#trade-pagination").innerHTML =
      `<span>전체 ${number(t.length)}건 · ${tradePage + 1}/${pages} · 청산 시각순</span><button id="trades-prev" ${tradePage === 0 ? "disabled" : ""} aria-label="이전 거래">←</button><button id="trades-next" ${tradePage >= pages - 1 ? "disabled" : ""} aria-label="다음 거래">→</button>`;
    $("#trades-prev").onclick = () => {
      tradePage--;
      tableRows();
    };
    $("#trades-next").onclick = () => {
      tradePage++;
      tableRows();
    };
  };
  tableRows();
  $("#trade-dialog").showModal();
  bindChartInteractions($("#trade-charts"));
}
function filters() {
  $("#families").innerHTML =
    `<button data-family="all" class="selected">전체 가설</button>${[...new Set(nodes.map((n) => n.family))].map((f) => `<button data-family="${esc(f)}">${esc(f)}</button>`).join("")}<select id="root-filter" aria-label="원본 전략별 계보"><option value="all">전체 원본 전략</option>${nodes
      .filter((n) => !n.parent)
      .map((n) => `<option value="${esc(n.id)}">${esc(n.id)}</option>`)
      .join("")}</select>`;
  document.querySelectorAll("[data-family]").forEach(
    (b) =>
      (b.onclick = () => {
        family = b.dataset.family;
        rootFilter = "all";
        $("#root-filter").value = "all";
        document
          .querySelectorAll("[data-family]")
          .forEach((x) => x.classList.toggle("selected", x === b));
        drawGraph();
        $(".graph-scroll").scrollTop = 0;
      }),
  );
  $("#root-filter").onchange = (e) => {
    rootFilter = e.target.value;
    family = "all";
    document
      .querySelectorAll("[data-family]")
      .forEach((x) =>
        x.classList.toggle("selected", x.dataset.family === "all"),
      );
    drawGraph();
    $(".graph-scroll").scrollTop = 0;
  };
}
let runCatalog = null,
  activeRun = null,
  runRequest = 0;
const runStates = {
  OOS2_COMPLETE: "OOS2 완료",
  OOS2_RUNNING: "OOS2 실행 중",
  STOPPED_MEMORY_GUARD: "메모리 보호로 중단",
  FINAL_COMPLETE: "Final 완료",
};
const seoulTime = new Intl.DateTimeFormat("sv-SE", {
  timeZone: "Asia/Seoul", year: "numeric", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
});
const timeLabel = (t) => t ? seoulTime.format(new Date(t)).replaceAll("-", "/") + " KST" : "—";
// 저장된 실행의 launch.json에서 확인한 실험 조건. 같은 조건의 재실행은 시작 시각으로 구분한다.
const savedRunNames = new Map([
  ["augsep_d5_j3_v3_f6_rebound_handwritten_r2_min05", "급락 뒤 반등 · 8~9월"],
  ["augsep_d5_j3_v3_f6_4x3_r2_trail1pct_min05_active40", "1% 추적 청산 · 8~9월 가설 4개"],
  ["augsep_d5_j3_v3_f6_6x3_r2_trail1pct_min05_active40", "1% 추적 청산 · 8~9월 가설 6개"],
  ["augsep_d5_j3_v3_f6_4x3_r2_noexs_lat100_longexit", "장 마감까지 보유 허용 · 8~9월 가설 4개"],
  ["augsep_d5_j3_v3_f6_6x3_r2_noexs_lat100_longexit", "장 마감까지 보유 허용 · 8~9월 가설 6개"],
  ["augsep_d5_j3_v3_f6_4x3_r2_noexs_lat100", "정제 전략의 청산 규칙 선택 · 8~9월"],
  ["allstocks_4x3_fo3_r3b2_d2_v2_o2_nas18_trailing900_noexs_lat100_free", "청산 탐색 끔 · 정제 3회"],
  ["allstocks_4x3_fo3_r3b2_d2_v2_o2_nas18_trailing900_exitsearch_lat100_free", "청산 탐색 · 스프레드 제한 없이 정제 3회"],
  ["allstocks_4x3_fo3_r2_d2_v2_o2_nas18_trailing900_exitsearch_lat100_free", "청산 탐색 · 스프레드 제한 없이 정제 2회"],
  ["allstocks_4x3_fo3_r2_d2_v2_o2_nas18_trailing900_exitsearch_lat100_top3", "수익 상위 3건을 빼고 전략 선정"],
  ["allstocks_2x3_fo3_r2_d2_v2_o2_nas18_trailing900_exitsearch_lat100_ind", "청산 탐색 · 기술 지표 추가"],
  ["allstocks_2x3_fo3_r2_d2_v2_o2_nas18_trailing900_exitsearch_lat100", "청산 탐색 · 주문 지연 100ms"],
  ["allstocks_2x3_fo3_r2_d2_v2_o2_nas18_trailing900_exitsearch_lat25", "청산 탐색 · 주문 지연 25ms"],
  ["allstocks_2x3_fo3_r2_d2_v2_o2_nas18_trailing900_exitsearch", "청산 탐색 · 기본 설정"],
]);

function runLabel(r) {
  const stamp = /_(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})\d{2}Z$/.exec(r.id);
  const stem = stamp ? r.id.slice(0, stamp.index) : r.id;
  const name = r.displayName?.trim() || savedRunNames.get(stem.replace(/_s\d+$/, "")) || stem.replaceAll("_", " ");
  return stamp ? `${name} · 실행 ${stamp[1]}/${stamp[2]}/${stamp[3]} ${stamp[4]}:${stamp[5]} UTC` : name;
}
function renderRunPicker() {
  $(".run-select").innerHTML =
    `<label for="run-picker">저장 실험 선택</label><select id="run-picker" aria-label="저장 실험 선택">${runCatalog.runs.map((r) => `<option value="${esc(r.id)}" ${r.id === activeRun?.id ? "selected" : ""} ${r.available ? "" : "disabled"}>${esc(runLabel(r))} · ${number(r.strategies)}전략${r.available ? "" : " · 수집 대기"}</option>`).join("")}</select><button class="quiet" id="refresh-runs">결과 새로고침</button>`;
  $("#run-picker").onchange = (e) => openRun(e.target.value);
  $("#refresh-runs").onclick = async () => {
    try {
      await fetchCatalog();
      renderRunPicker();
      renderCollectionStatus();
      const latest = runCatalog.runs.find(
        (r) => r.id === activeRun?.id && r.available,
      );
      if (latest && latest.snapshot !== activeRun.snapshot)
        await openRun(latest.id);
    } catch (e) {
      $("#collection-status").textContent =
        "수집 목록을 불러오지 못했습니다. 다시 시도해 주세요.";
    }
  };
}
function renderCollectionStatus() {
  const current =
    runCatalog.runs.find((r) => r.id === activeRun?.id) || activeRun;
  $("#collection-status").textContent =
    `12시간마다 수집 · 마지막 확인 ${timeLabel(runCatalog.collectedAt)} · 다음 예정 ${timeLabel(runCatalog.nextCollectionAt)}${current?.snapshot !== activeRun?.snapshot ? " · 선택 실험의 새 결과가 있습니다. 실험을 다시 선택하면 반영됩니다." : ""}`;
  $("#collection-runs").innerHTML = runCatalog.runs
    .map(
      (r) =>
        `<li><b>${esc(runLabel(r))}</b><span>${esc(runStates[r.state] || r.state)} · ${r.available ? "쇼룸 연결됨" : "완료 장부 수집 대기"}${r.stale ? " · 이전 추출본 유지" : ""}${r.collectionState === "EXPORT_FAILED" ? " · 추출 오류, 다음 수집에서 재시도" : ""}</span></li>`,
    )
    .join("");
}
async function fetchCatalog() {
  const r = await atlasFetch("data/catalog.json");
  if (!r.ok) throw new Error("수집 목록이 없습니다.");
  runCatalog = await r.json();
}
async function openRun(id) {
  const item = runCatalog.runs.find((r) => r.id === id && r.available);
  if (!item) return;
  const ticket = ++runRequest;
  ++requestNumber;
  $("#run-journal").inert = true;
  $("#collection-status").textContent = "선택한 실험 불러오는 중…";
  $("#details").inert = true;
  $(".graph-panel").inert = true;
  try {
    const response = await atlasFetch(item.snapshot);
    if (!response.ok) throw new Error("실험 파일을 불러오지 못했습니다.");
    const data = await response.json();
    if (ticket !== runRequest) return;
    if (data.runId !== item.id || !data.nodes?.length)
      throw new Error("실험 ID 또는 전략 계보를 확인할 수 없습니다.");
    if (data.market !== "KRX")
      throw new Error(
        "이 Atlas 상세 화면은 KRX 기록을 지원합니다.",
      );
    experiment = data;
    activeRun = item;
    const journal = new URL("mail.html", location.href);
    journal.searchParams.set("run", item.id);
    journal.hash = "journal";
    $("#run-journal").href = journal.href;
    $("#run-journal").hidden = false;
    nodes = data.nodes;
    selected = nodes[0].id;
    family = "all";
    rootFilter = "all";
    stage = "Validation";
    tab = "performance";
    symbolQuery = "";
    symbolPage = 0;
    orderQuery = "";
    orderFilter = "all";
    orderReason = "all";
    orderPage = 0;
    cache.clear();
    orderCache.clear();
    currentData = null;
    currentParent = null;
    currentOrders = null;
    $("#detail-body").style.minHeight = "";
    $("#detail-body").innerHTML = "";
    $("#stage-controls").innerHTML = "";
    const roots = nodes.filter((n) => !n.parent),
      allDates = Object.values(experiment.stages).flat().sort();
    $(".overview").innerHTML =
      `<div><span>초기 가설</span><b>${new Set(nodes.map((n) => n.family)).size}<small>hypotheses</small></b><em>원본 ${roots.length}개 진입식</em></div><div><span>평가 전략</span><b>${nodes.length}<small>strategies</small></b><em>원본 ${roots.length} · 정제 ${nodes.length - roots.length}</em></div><div><span>완료 정제</span><b>${experiment.roundsCompleted}<small>/ ${experiment.roundsRequested} rounds</small></b><em>${esc(runStates[item.state] || item.state)}</em></div><div><span>평가 종목군</span><b>${number(experiment.universeCount)}<small>symbols</small></b><em>${dateLabel(allDates[0])} — ${dateLabel(allDates.at(-1))}</em></div>`;
    $(".method-note p").innerHTML =
      `<b>이 실험의 기록</b>정제 ${experiment.roundsCompleted}/${experiment.roundsRequested}차 완료. ${esc(experiment.stopReason || "")}${experiment.frozenBeforeValidation ? " Validation 전에 전략 고정." : ""} 화면은 Discovery·Validation·Final의 저장 장부입니다. OOS2 상태는 실험 전체 상태이며 이 화면의 성과 구간에 포함되지 않습니다.${item.incompletePortfolios ? ` 계좌 집계 미완료 ${item.incompletePortfolios}개 전략·구간은 청산 거래의 실현손익만 표시합니다.` : ""}${item.sdkNote ? `<details class="sdk-note"><summary>Codex SDK 상태 요약 · 자동 생성</summary><p>${esc(item.sdkNote)}</p></details>` : ""}`;
    $("#run-provenance").textContent =
      `실험 ${experiment.runId} · 추출 ${timeLabel(experiment.exportedAt)}${item.stale ? " · 원본 변경/수집 오류로 이전 추출본 표시" : ""}`;
    $(".stage-head").innerHTML = "<span>원본 → 정제 · 모든 차수 표시</span>";
    $(".legend-note").textContent = "원본·정제 후보의 저장 결과";
    filters();
    drawGraph();
    $(".graph-scroll").scrollTop = 0;
    renderRunPicker();
    renderCollectionStatus();
    const url = new URL(location.href);
    url.searchParams.set("run", id);
    history.replaceState(null, "", url);
    renderDetail();
  } catch (e) {
    if (ticket === runRequest) {
      $("#collection-status").textContent =
        e.message + " · 실험을 다시 선택해 주세요.";
      if ($("#run-picker") && activeRun) $("#run-picker").value = activeRun.id;
    }
  } finally {
    if (ticket === runRequest) {
      $("#run-journal").inert = false;
      $("#details").inert = false;
      $(".graph-panel").inert = false;
    }
  }
}
async function boot() {
  new ResizeObserver(drawGraph).observe($("#canvas"));
  try {
    await fetchCatalog();
    const requested = new URL(location.href).searchParams.get("run");
    const first =
      runCatalog.runs.find((r) => r.id === requested && r.available) ||
      runCatalog.runs.find((r) => r.available);
    if (!first) throw new Error("아직 표시 가능한 실험이 없습니다.");
    await openRun(first.id);
  } catch (e) {
    $("#collection-status").textContent = e.message + " ";
    const retry = document.createElement("button");
    retry.textContent = "새로고침";
    retry.onclick = () => location.reload();
    $("#collection-status").append(retry);
    $("#detail-body").innerHTML =
      '<p class="empty-state">수집이 완료된 뒤 페이지를 새로고침해 주세요.</p>';
  }
}

$("#close-dialog").onclick = () => $("#trade-dialog").close();
$("#trade-dialog").onclick = (e) => {
  if (e.target === $("#trade-dialog")) {
    const r = e.target.getBoundingClientRect();
    if (
      e.clientX < r.left ||
      e.clientX > r.right ||
      e.clientY < r.top ||
      e.clientY > r.bottom
    )
      e.target.close();
  }
};
document.querySelectorAll("[data-tab]").forEach(
  (b) =>
    (b.onclick = () => {
      tab = b.dataset.tab;
      symbolPage = 0;
      orderPage = 0;
      renderDetail();
    }),
);
$("#reset").onclick = () => {
  if (!nodes.length) return;
  family = "all";
  rootFilter = "all";
  tab = "performance";
  stage = "Validation";
  symbolMetric = "net";
  symbolSort = "desc";
  symbolQuery = "";
  symbolPage = 0;
  filters();
  $(".graph-scroll").scrollTop = 0;
  selectNode(nodes[0].id);
};
$("#expand-detail").onclick = () => {
  const explorer = $(".explorer"),
    button = $("#expand-detail"),
    graph = $(".graph-scroll");
  if (!explorer.classList.contains("detail-expanded")) {
    detailLayoutSnapshot = {
      y: scrollY,
      top: graph.scrollTop,
      left: graph.scrollLeft,
    };
    explorer.classList.add("detail-expanded");
    button.textContent = "↙ 나란히 보기";
    button.setAttribute("aria-expanded", "true");
    $("#details").scrollIntoView({ block: "start", behavior: "instant" });
  } else {
    explorer.classList.remove("detail-expanded");
    button.textContent = "↗ 넓게 보기";
    button.setAttribute("aria-expanded", "false");
    drawGraph();
    requestAnimationFrame(() =>
      requestAnimationFrame(() => {
        if (detailLayoutSnapshot) {
          graph.scrollTop = detailLayoutSnapshot.top;
          graph.scrollLeft = detailLayoutSnapshot.left;
          window.scrollTo({ top: detailLayoutSnapshot.y, behavior: "instant" });
        }
        button.focus({ preventScroll: true });
      }),
    );
  }
};
$("#back-to-lineage").onclick = () => {
  if ($(".explorer").classList.contains("detail-expanded"))
    $("#expand-detail").click();
  else {
    window.scrollTo({
      top:
        lineageWindowY ??
        $(".graph-panel").getBoundingClientRect().top + scrollY,
      behavior: "instant",
    });
    const node = $("#nodes .node.selected");
    if (node) node.focus({ preventScroll: true });
  }
};
$("#stage-controls").onclick = (e) => {
  const b = e.target.closest("[data-stage]");
  if (!b || b.dataset.stage === stage) return;
  stage = b.dataset.stage;
  symbolPage = 0;
  orderPage = 0;
  renderDetail({ stageOnly: true });
};
boot();
