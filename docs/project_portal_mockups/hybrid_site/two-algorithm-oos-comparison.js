"use strict";

const DATA_URL = "two-algorithm-oos-comparison.json?v=20260729-v1";
const integer = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 0 });

const FEATURE_LABELS = {
  "ask_vacuum_100": "매도호가 진공 · 100t",
  "raw:bid_queue_depth_at_l1": "매수 1호가 잔량",
  "vol_flow": "거래량 흐름",
  "ask_depth_total_5": "매도 L1–L5 총잔량",
  "raw:queue_imbalance_best": "최우선호가 불균형",
  "raw:spread_bps": "현재 스프레드",
  "raw:spread_mean50_bps": "최근 50t 평균 스프레드",
  "exit:obi_3": "3호가 OBI",
  "exit:raw:queue_imbalance_best": "최우선호가 불균형",
  "exit:raw:spread_bps": "현재 스프레드",
};

const AXIS_SHORT = {
  execution_liquidity_score: "실행 유동성",
  micro_cost_score: "스프레드 비용",
  realized_volatility_score: "단기 변동성",
  flow_activity_score: "거래 활동성",
  ask_fragility_score: "매도호가 취약",
  quote_mobility_score: "호가 이동성",
};

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function fmt(value, digits = 2) {
  const numeric = Number(value);
  if (!Number.isFinite(numeric)) return "—";
  return numeric.toLocaleString("ko-KR", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

function signed(value, digits = 2) {
  const numeric = Number(value);
  if (!Number.isFinite(numeric)) return "—";
  return `${numeric > 0 ? "+" : ""}${fmt(numeric, digits)}`;
}

function pct(value, digits = 1) {
  const numeric = Number(value);
  return Number.isFinite(numeric) ? `${fmt(numeric * 100, digits)}%` : "—";
}

function compactDate(date) {
  return `${date.slice(4, 6)}.${date.slice(6, 8)}`;
}

function dateRange(dates) {
  if (!dates?.length) return "—";
  return `${compactDate(dates[0])}–${compactDate(dates.at(-1))}`;
}

function qLabel(value) {
  const numeric = Number(value);
  return Number.isFinite(numeric) ? `q${Math.round(numeric * 100)}` : esc(value);
}

function conditionHtml(condition) {
  const [feature, operator, threshold] = condition;
  return `<span class="condition"><span>${esc(FEATURE_LABELS[feature] || feature)}</span><b>${esc(operator)} ${qLabel(threshold)}</b></span>`;
}

function algorithmByTone(data, tone) {
  return data.algorithms.find((row) => row.tone === tone);
}

function renderHero(data) {
  document.querySelector("#contractBadges").innerHTML = [
    ["식·임계값 동결", ""],
    ["신규 OOS 선택 미사용", ""],
    ["민감도 탐색 OFF", ""],
    ["1주 snapshot queue", "warn"],
  ].map(([label, kind]) => `<span class="${kind}">${label}</span>`).join("");

  document.querySelector("#heroScores").innerHTML = data.algorithms.map((algorithm) => {
    const row = algorithm.periods.new;
    return `
      <article class="hero-score ${algorithm.tone}">
        <div>
          <span class="algo-label">${esc(algorithm.short_name)}</span>
          <span class="verdict-chip">NEW OOS · ${row.positive_dates}/${row.total_dates}일 양수</span>
        </div>
        <div class="hero-number">
          <strong>${signed(row.net_bps, 0)}</strong>
          <span>queue net bps · 1주 합산</span>
        </div>
        <div class="hero-metrics">
          <div><b>${signed(row.bps_per_attempt, 3)}</b><small>bps / attempt</small></div>
          <div><b>${integer.format(row.fills)}</b><small>modeled fills</small></div>
          <div><b>${integer.format(row.wins)} / ${integer.format(row.losses)}</b><small>양수 / 음수 체결</small></div>
          <div><b>${fmt(row.profit_factor, 3)}</b><small>profit factor</small></div>
        </div>
      </article>`;
  }).join("");

  const calendar = data.calendar;
  document.querySelector("#calendarBoundary").textContent =
    `같은 알고리즘의 이전↔신규 OOS 중첩은 0일입니다. 두 알고리즘끼리는 신규 ${calendar.cross_algorithm_new_overlap.length}일을 모두 공유해 같은 장세를 비교했습니다.`;
  document.querySelector("#calendarStats").innerHTML = `
    <div><strong>${calendar.algorithm_day_observations}</strong><span>algorithm-days</span></div>
    <div><strong>${calendar.unique_oos_dates}</strong><span>unique dates</span></div>`;
}

function radarSvg(group, axisCatalog) {
  const cx = 150;
  const cy = 150;
  const outer = 92;
  const labelRadius = 122;
  const axes = axisCatalog.map((axis) => axis.key);
  const point = (index, radius) => {
    const angle = -Math.PI / 2 + index * Math.PI * 2 / axes.length;
    return [cx + Math.cos(angle) * radius, cy + Math.sin(angle) * radius];
  };
  const ring = (ratio) => axes.map((_, index) => point(index, outer * ratio).join(",")).join(" ");
  const scoreRadius = (score) => {
    const normalized = Math.max(0, Math.min(1, (Number(score) + 1.2) / 3.8));
    return 18 + normalized * 74;
  };
  const scorePoints = axes.map((axis, index) => point(index, scoreRadius(group.scores[axis])));
  return `
    <svg class="radar" viewBox="0 0 300 300" role="img" aria-label="${esc(group.label)} 6축 미시구조 지문">
      ${[.25,.5,.75,1].map((ratio) => `<polygon class="radar-ring" points="${ring(ratio)}"></polygon>`).join("")}
      ${axes.map((_, index) => {
        const [x, y] = point(index, outer);
        return `<line class="radar-axis" x1="${cx}" y1="${cy}" x2="${x}" y2="${y}"></line>`;
      }).join("")}
      <polygon class="radar-shape" points="${scorePoints.map((row) => row.join(",")).join(" ")}"></polygon>
      ${scorePoints.map(([x, y], index) => `<circle class="radar-dot" cx="${x}" cy="${y}" r="4"><title>${esc(AXIS_SHORT[axes[index]])}: ${signed(group.scores[axes[index]], 3)}</title></circle>`).join("")}
      ${axes.map((axis, index) => {
        const [x, y] = point(index, labelRadius);
        const anchor = x < cx - 10 ? "end" : x > cx + 10 ? "start" : "middle";
        return `<text class="radar-label" x="${x}" y="${y}" text-anchor="${anchor}">${index + 1} · ${esc(AXIS_SHORT[axis])}</text>`;
      }).join("")}
    </svg>`;
}

function axisBars(group, axisCatalog) {
  const min = -1.2;
  const max = 2.6;
  const span = max - min;
  const zero = Math.abs(min) / span * 100;
  return axisCatalog.map((axis) => {
    const value = Number(group.scores[axis.key]);
    const width = Math.abs(value) / span * 100;
    const left = value >= 0 ? zero : (value - min) / span * 100;
    return `
      <div class="axis-row">
        <span>${esc(AXIS_SHORT[axis.key])}</span>
        <div class="axis-track"><i style="left:${left}%;width:${width}%"></i></div>
        <b>${signed(value, 2)}</b>
      </div>`;
  }).join("");
}

function renderGroups(data) {
  document.querySelector("#groupCards").innerHTML = data.algorithms.map((algorithm) => {
    const group = algorithm.group;
    return `
      <article class="group-card ${algorithm.tone}">
        <header class="group-card-head">
          <div>
            <span>${esc(group.key)} · anchor ${esc(group.anchor.symbol)}</span>
            <h3>${esc(group.label)}</h3>
            <p>${esc(group.anchor.name)}에서 시작한 미시구조 군</p>
          </div>
          <div class="universe-count">
            <strong>${integer.format(group.symbols)}</strong>
            <small>종목 · 전체 ${fmt(group.share_pct,2)}%</small>
          </div>
        </header>
        <div class="fingerprint-grid">
          ${radarSvg(group, data.axis_catalog)}
          <div class="axis-bars">${axisBars(group, data.axis_catalog)}</div>
        </div>
        <div class="group-reading">
          <div><span>군의 성격</span><b>${esc(group.headline)}</b></div>
          <div><span>군 자체 위험</span><b>${esc(group.risk)}</b></div>
        </div>
        <div class="representatives">
          ${group.representatives.map((row) => `<span>${esc(row.symbol)} · ${esc(row.name)}</span>`).join("")}
        </div>
      </article>`;
  }).join("");
}

function renderMechanisms(data) {
  document.querySelector("#mechanismCards").innerHTML = data.algorithms.map((algorithm) => `
    <article class="mechanism-card ${algorithm.tone}">
      <header class="mechanism-head">
        <div><span>${esc(algorithm.short_name)} · ${algorithm.content_hash.slice(0, 8)}</span><h3>${esc(algorithm.mechanism.title)}</h3></div>
        <b class="hypothesis-chip">${esc(algorithm.mechanism.status)}</b>
      </header>
      <div class="trade-flow">
        <div class="flow-stage entry">
          <span>ENTRY · ${algorithm.entry.structure.length} CONDITIONS</span>
          <div class="conditions">${algorithm.entry.structure.map(conditionHtml).join("")}</div>
        </div>
        <i>→</i>
        <div class="flow-stage execution"><span>QUEUE</span><b>maker bid</b><small>first fire · retry</small></div>
        <i>→</i>
        <div class="flow-stage exit">
          <span>EXIT · ${algorithm.exit.rule.length} CONDITION${algorithm.exit.rule.length > 1 ? "S" : ""}</span>
          <div class="conditions">${algorithm.exit.rule.map(conditionHtml).join("")}</div>
        </div>
      </div>
      <div class="mechanism-steps">${algorithm.mechanism.steps.map((step) => `<div>${esc(step)}</div>`).join("")}</div>
      <p class="mechanism-reading">${esc(algorithm.mechanism.reading)}</p>
    </article>`).join("");
}

function dateChips(dates) {
  return dates.map((date) => `<i>${compactDate(date)}</i>`).join("");
}

function renderCalendars(data) {
  const rows = data.algorithms.map((algorithm) => `
    <article class="calendar-lane">
      <div class="lane-title"><span>${esc(algorithm.name)}</span><b>${esc(algorithm.group.label)}</b></div>
      <div class="lane-periods">
        <div class="lane-period discovery"><span>Discovery / freeze · 5D</span><div class="date-chips">${dateChips(algorithm.discovery_dates)}</div></div>
        <div class="lane-period previous"><span>Previous OOS · 5D</span><div class="date-chips">${dateChips(algorithm.periods.previous.dates)}</div></div>
        <div class="lane-period new"><span>New OOS · 5D</span><div class="date-chips">${dateChips(algorithm.periods.new.dates)}</div></div>
      </div>
    </article>`).join("");
  const calendar = data.calendar;
  document.querySelector("#calendarLanes").innerHTML = `${rows}
    <div class="overlap-note">
      <div><b>0일</b><span>각 식의 이전 ↔ 신규 OOS 중첩</span></div>
      <div><b>${calendar.cross_algorithm_previous_overlap.map(compactDate).join(" · ")}</b><span>두 식의 이전 OOS 공통 날짜</span></div>
      <div><b>${calendar.cross_algorithm_new_overlap.length}/5일</b><span>두 식의 신규 공통 비교 기간</span></div>
    </div>`;
}

function renderNewScoreboard(data) {
  document.querySelector("#newOosScoreboard").innerHTML = data.algorithms.map((algorithm) => {
    const row = algorithm.periods.new;
    return `
      <article class="scoreboard-card ${algorithm.tone}">
        <header class="scoreboard-head">
          <span>${esc(algorithm.short_name)}</span>
          <b>${dateRange(row.dates)} · ${row.positive_dates}/${row.total_dates}일 양수</b>
        </header>
        <div class="scoreboard-primary">
          <div><strong>${signed(row.bps_per_attempt, 4)}</strong><span>queue net bps / attempt</span></div>
          <aside><b>${signed(row.net_bps, 1)}</b><small>summed queue net bps</small></aside>
        </div>
        <div class="funnel">
          ${[
            ["시도", row.attempts, row.attempts],
            ["체결", row.fills, row.attempts],
            ["양수 체결", row.wins, row.attempts],
            ["음수 체결", row.losses, row.attempts],
          ].map(([label, value, total]) => `
            <div class="funnel-row">
              <span>${label}</span>
              <div class="funnel-track"><i style="width:${value / total * 100}%"></i></div>
              <b>${integer.format(value)}</b>
            </div>`).join("")}
        </div>
        <div class="outcome-split">
          <div><span>체결 승률</span><b>${pct(row.win_rate_filled)}</b></div>
          <div class="loss"><span>체결 손실률</span><b>${pct(1 - row.win_rate_filled)}</b></div>
        </div>
      </article>`;
  }).join("");
}

function renderDailyBars(data) {
  const mint = algorithmByTone(data, "mint").periods.new;
  const amber = algorithmByTone(data, "amber").periods.new;
  const maxAbs = Math.max(
    ...mint.per_date.map((row) => Math.abs(row.net_bps)),
    ...amber.per_date.map((row) => Math.abs(row.net_bps)),
    1
  );
  const byDate = (rows) => Object.fromEntries(rows.map((row) => [row.date, row]));
  const mintRows = byDate(mint.per_date);
  const amberRows = byDate(amber.per_date);
  document.querySelector("#dailyBars").innerHTML = mint.dates.map((date) => {
    const bars = [
      ["mint", mintRows[date]],
      ["amber", amberRows[date]],
    ];
    return `
      <div class="day-group">
        ${bars.map(([tone, row]) => {
          const polarity = row.net_bps >= 0 ? "pos" : "neg";
          const height = Math.max(2, Math.abs(row.net_bps) / maxAbs * 48);
          return `<div class="daily-bar-wrap"><i class="daily-bar ${tone} ${polarity}" style="height:${height}%"><b>${signed(row.net_bps,0)}</b></i></div>`;
        }).join("")}
        <span class="day-label">${compactDate(date)}</span>
      </div>`;
  }).join("");
}

function metricCell(value, formatter = integer.format.bind(integer)) {
  return formatter(value);
}

function renderPeriodComparisons(data) {
  const periodLabel = { previous: "이전 OOS", new: "신규 OOS", combined: "결합 관측" };
  document.querySelector("#periodComparisons").innerHTML = data.algorithms.map((algorithm) => {
    const periods = ["previous", "new", "combined"].map((key) => algorithm.periods[key]);
    const metrics = [
      ["시도", (row) => metricCell(row.attempts)],
      ["체결", (row) => metricCell(row.fills)],
      ["양수 거래", (row) => metricCell(row.wins)],
      ["음수 거래", (row) => metricCell(row.losses)],
      ["양수 날짜", (row) => `${row.positive_dates}/${row.total_dates}`],
      ["Profit factor", (row) => fmt(row.profit_factor, 3)],
    ];
    return `
      <article class="period-card ${algorithm.tone}">
        <header class="period-head"><span>${esc(algorithm.name)}</span><b>이전 → 신규 → 결합</b></header>
        <div class="period-strip">
          ${periods.map((row) => `
            <div class="period-block ${row.key === "new" ? "new" : ""}">
              <span>${periodLabel[row.key]}</span>
              <strong>${signed(row.net_bps, 0)}</strong>
              <small>${signed(row.bps_per_attempt, 4)}bp / attempt<br>${dateRange(row.dates)}</small>
            </div>`).join("")}
        </div>
        <div class="metric-table">
          <div class="metric-row header"><span>관측</span>${periods.map((row) => `<b>${periodLabel[row.key]}</b>`).join("")}</div>
          ${metrics.map(([label, formatter]) => `<div class="metric-row"><span>${label}</span>${periods.map((row) => `<b>${formatter(row)}</b>`).join("")}</div>`).join("")}
        </div>
      </article>`;
  }).join("");
}

function stressTrack(value, maxAbs) {
  const width = Math.min(50, Math.abs(Number(value) || 0) / maxAbs * 50);
  const polarity = Number(value) >= 0 ? "pos" : "neg";
  return `<div class="stress-track"><i class="${polarity}" style="width:${width}%"></i></div>`;
}

function renderStress(data) {
  document.querySelector("#stressPanels").innerHTML = data.algorithms.map((algorithm) => {
    const row = algorithm.periods.new;
    const stressRows = [
      ["원래 신규 OOS", row.net_bps],
      ["최고 수익 날짜 제거", row.net_without_best_date],
      ["상위 이익 1% 제거", row.net_without_top_1pct_profit],
    ];
    const maxAbs = Math.max(...stressRows.map(([, value]) => Math.abs(Number(value) || 0)), 1);
    return `
      <article class="stress-card ${algorithm.tone}">
        <header><span>${esc(algorithm.short_name)}</span><b>체결 렌즈 + 꼬리 제거</b></header>
        <div class="lens-grid">
          <div class="lens primary"><span>queue / attempt</span><strong class="${row.bps_per_attempt >= 0 ? "pos" : "neg"}">${signed(row.bps_per_attempt,3)}</strong><small>현재 페이지의 주 평가치</small></div>
          <div class="lens"><span>no-queue mean</span><strong class="${row.no_queue_mean >= 0 ? "pos" : "neg"}">${signed(row.no_queue_mean,3)}</strong><small>평가 JSON 대안 가격가정</small></div>
          <div class="lens"><span>taker mean</span><strong class="${row.taker_mean >= 0 ? "pos" : "neg"}">${signed(row.taker_mean,3)}</strong><small>즉시 체결 가격가정</small></div>
        </div>
        <div class="stress-lines">
          ${stressRows.map(([label, value]) => `
            <div class="stress-line">
              <span>${label}</span>
              ${stressTrack(value, maxAbs)}
              <b style="color:${Number(value) >= 0 ? "#087552" : "#b42318"}">${signed(value,0)}bps</b>
            </div>`).join("")}
        </div>
      </article>`;
  }).join("");
}

function renderSources(data) {
  const rows = [
    ["페이지 데이터 계약", DATA_URL.split("?")[0]],
    ["추가 OOS 실행 manifest", data.sources.run_manifest],
    ["추가 OOS 요약", data.sources.run_summary],
    ["종목군 시각 atlas", data.sources.cluster_atlas],
  ];
  data.algorithms.forEach((algorithm) => {
    rows.push([`${algorithm.name} 패키지`, algorithm.sources.package]);
    rows.push([`${algorithm.name} 이전 OOS`, algorithm.sources.previous_evaluation]);
    rows.push([`${algorithm.name} 신규 OOS`, algorithm.sources.new_evaluation]);
  });
  document.querySelector("#sourceList").innerHTML = rows
    .map(([label, path]) => `<div><span>${esc(label)}</span><code>${esc(path)}</code></div>`)
    .join("");
}

function render(data) {
  renderHero(data);
  renderGroups(data);
  renderMechanisms(data);
  renderCalendars(data);
  renderNewScoreboard(data);
  renderDailyBars(data);
  renderPeriodComparisons(data);
  renderStress(data);
  renderSources(data);
}

fetch(DATA_URL, { cache: "no-store" })
  .then((response) => {
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  })
  .then(render)
  .catch((error) => {
    document.querySelectorAll(".loading-card").forEach((node) => {
      node.textContent = `페이지 데이터를 불러오지 못했습니다: ${error.message}`;
    });
    console.error(error);
  });
