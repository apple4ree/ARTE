"use strict";

const DATA_URL = "profile38-two-cluster-positive-algorithms.json?v=20260729-evaluator-445b-v3";

const number = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 2 });
const integer = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 0 });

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

function shortLabel(label) {
  return label
    .replace("매도호가취약·저유동성형", "매도호가취약 / 저유동성")
    .replace("초고변동성·초고비용형", "초고변동성 / 초고비용");
}

function qLabel(value) {
  const numeric = Number(value);
  return Number.isFinite(numeric) ? `q${Math.round(numeric * 100)}` : String(value);
}

function cleanFeature(value) {
  return String(value).replace(/^exit:/, "").replace(/^raw:/, "");
}

function conditionText(condition) {
  const [feature, op, threshold] = condition;
  return `${cleanFeature(feature)} ${op} ${qLabel(threshold)}`;
}

function renderGroupDonuts(groups) {
  const root = document.querySelector("#groupDonuts");
  root.innerHTML = groups.map((group) => {
    const rate = group.promoted_packages
      ? group.positive_packages / group.promoted_packages * 100
      : 0;
    const color = rate > 0 ? "#12b76a" : "#f04438";
    return `
      <div class="donut-item">
        <div class="donut" style="--value:${rate};--color:${color}">
          <b>${group.positive_packages}/${group.promoted_packages}</b>
        </div>
        <strong>${esc(shortLabel(group.label))}</strong>
        <small>${integer.format(group.symbols)}종목 · 고유 ledger ${group.distinct_attempt_ledgers}</small>
      </div>`;
  }).join("");
}

function renderWindowFunnels(groups) {
  const root = document.querySelector("#windowFunnels");
  const windows = [0, 1, 2];
  root.innerHTML = windows.map((windowId) => {
    const rows = groups.map((group) =>
      group.windows.find((window) => window.window === windowId)
    );
    return `
      <article class="window-card">
        <span>창 ${windowId} · 발굴 5일 → OOS 5일</span>
        ${rows.map((row, index) => {
          const label = index === 0 ? "호가취약 / 저유동성" : "초고변동 / 초고비용";
          const selectedWidth = 100;
          const promotedWidth = row.promoted / Math.max(row.selected, 1) * 100;
          const positiveWidth = row.positive_packages / Math.max(row.selected, 1) * 100;
          const state = row.result_class === "NO_PROMOTED_ENTRY" ? "승격 없음" : `${row.positive_packages} 양수`;
          return `
            <div class="funnel-group">
              <div class="funnel-title"><b>${label}</b><span>${state}</span></div>
              <div class="funnel-bar"><i class="selected" style="width:${selectedWidth}%"></i></div>
              <div class="funnel-bar"><i class="promoted" style="width:${promotedWidth}%"></i></div>
              <div class="funnel-bar"><i class="profitable" style="width:${positiveWidth}%"></i></div>
              <div class="funnel-numbers"><span>선택 ${row.selected}</span><span>승격 ${row.promoted}</span><span>양수 ${row.positive_packages}</span></div>
            </div>`;
        }).join("")}
      </article>`;
  }).join("");
}

function renderAllPackageBars(packages) {
  const root = document.querySelector("#allPackageBars");
  const maxAbs = Math.max(...packages.map((row) =>
    Math.abs(Number(row.mean_queue_net_bps_per_attempt) || 0)
  ));
  root.innerHTML = packages.map((row) => {
    const value = Number(row.mean_queue_net_bps_per_attempt) || 0;
    const height = Math.max(2, Math.abs(value) / maxAbs * 47);
    const polarity = value > 0 ? "positive" : "negative";
    const groupShort = row.cluster_key === "MK02" ? "취약" : "초고변";
    return `
      <div class="package-bar-wrap">
        <i class="package-bar ${polarity}" style="height:${height}%"></i>
        <span class="package-bar-label">${groupShort}·${row.window}</span>
        <span class="bar-tip">${esc(shortLabel(row.cluster_label))} · 창 ${row.window}<br>${row.content_hash.slice(0,8)} · ${signed(value,3)}bps</span>
      </div>`;
  }).join("");
}

function renderFeatureFrequency(group) {
  const root = document.querySelector("#featureFrequency");
  const rows = group.feature_frequency;
  const max = Math.max(...rows.map((row) => row.count));
  root.innerHTML = rows.map((row) => `
    <div class="feature-row">
      <code>${esc(row.feature)}</code>
      <div class="feature-track"><i style="width:${row.count / max * 100}%"></i></div>
      <b>${row.count}</b>
    </div>`).join("");
}

function renderPackageScatter(packages) {
  const root = document.querySelector("#packageScatter");
  const width = 680;
  const height = 270;
  const pad = { left: 48, right: 18, top: 18, bottom: 34 };
  const maxX = Math.max(5, ...packages.map((row) => Number(row.mean_queue_net_bps_per_attempt) || 0));
  const maxY = Math.max(...packages.map((row) => Number(row.fills) || 0));
  const x = (value) => pad.left + Number(value) / maxX * (width - pad.left - pad.right);
  const y = (value) => height - pad.bottom - Math.sqrt(Number(value) / maxY) * (height - pad.top - pad.bottom);
  const ticks = [0, 1, 2, 3, 4, 5];
  root.innerHTML = `
    <svg viewBox="0 0 ${width} ${height}" role="img" aria-label="양수 패키지 시도당 손익과 체결수 산점도">
      ${ticks.map((tick) => `<line class="scatter-grid" x1="${x(tick)}" y1="${pad.top}" x2="${x(tick)}" y2="${height-pad.bottom}"></line>`).join("")}
      <line class="scatter-axis" x1="${pad.left}" y1="${height-pad.bottom}" x2="${width-pad.right}" y2="${height-pad.bottom}"></line>
      <line class="scatter-axis" x1="${pad.left}" y1="${pad.top}" x2="${pad.left}" y2="${height-pad.bottom}"></line>
      ${ticks.map((tick) => `<text class="scatter-label" x="${x(tick)}" y="${height-12}" text-anchor="middle">${tick}</text>`).join("")}
      <text class="scatter-label" x="${width-pad.right}" y="${height-12}" text-anchor="end">bps / attempt</text>
      <text class="scatter-label" x="9" y="${pad.top+5}">fills</text>
      ${packages.map((row) => `
        <circle class="scatter-dot ${row.window === 0 ? "window0" : ""}"
          cx="${x(row.mean_queue_net_bps_per_attempt)}" cy="${y(row.fills)}"
          r="${4 + Math.sqrt(row.attempts) / 25}">
          <title>${row.content_hash} · 창 ${row.window} · ${signed(row.mean_queue_net_bps_per_attempt,3)}bps · ${integer.format(row.fills)} fills</title>
        </circle>`).join("")}
    </svg>`;
}

function renderPackageLists(packages) {
  const positive = packages
    .filter((row) => row.cluster_key === "MK03" && row.mean_queue_net_bps_per_attempt > 0)
    .sort((a, b) => b.mean_queue_net_bps_per_attempt - a.mean_queue_net_bps_per_attempt);
  document.querySelector("#positivePackageRows").innerHTML = positive.map((row, index) => `
    <tr>
      <td class="rank">${String(index + 1).padStart(2, "0")}<br><small>${row.content_hash.slice(0,8)}</small></td>
      <td>창 ${row.window}</td>
      <td><code>${esc(row.conditions.map((condition) => condition.replaceAll("_", " ")).join(" · "))}</code></td>
      <td>${integer.format(row.attempts)} / ${integer.format(row.fills)}<br><small>${fmt(row.fill_rate * 100,1)}%</small></td>
      <td class="gain">${signed(row.mean_queue_net_bps_per_attempt,3)}</td>
      <td class="gain">${signed(row.sum_queue_net_bps,0)}</td>
    </tr>`).join("");

  const negative = packages
    .filter((row) => row.cluster_key === "MK02")
    .sort((a, b) => b.mean_queue_net_bps_per_attempt - a.mean_queue_net_bps_per_attempt);
  document.querySelector("#negativePackageRows").innerHTML = negative.map((row) => `
    <article class="negative-item">
      <span>창 ${row.window} · ${row.content_hash.slice(0,8)}</span>
      <strong>${signed(row.mean_queue_net_bps_per_attempt,3)} bps / attempt</strong>
      <code>${esc(row.conditions.join(" · "))}</code>
    </article>`).join("");
}

function renderExtendedOos(summary) {
  const root = document.querySelector("#extendedOosPanel");
  if (!summary) {
    root.innerHTML = `<div class="oos-loading">추가 시간축 OOS 요약을 찾지 못했습니다.</div>`;
    return;
  }

  const periods = summary.period_comparison || [];
  const oos3 = summary.oos3_result || {};
  const transitions = oos3.oos2_to_oos3_package_transitions || {};
  const paths = summary.three_period_paths?.positive_in_all_three_periods || {};
  const pooled = summary.pooled_three_period_result || {};
  const pooledRuns = pooled.by_run || {};
  const diagnostics = summary.distinct_positive_ledger_diagnostics || {};
  const coverage = Object.values(summary.data_coverage?.covered_symbols_by_date || {});
  const minCoverage = coverage.length ? Math.min(...coverage) : 0;
  const maxCoverage = coverage.length ? Math.max(...coverage) : 0;

  root.innerHTML = `
    <div class="oos-period-grid">
      ${periods.map((period, index) => `
        <article class="oos-period-card ${index === periods.length - 1 ? "latest" : ""}">
          <span>${esc(period.period)}</span>
          <strong>${integer.format(period.positive_package_observations)}<i>/ 37 양수</i></strong>
          <small>고유 ledger ${integer.format(period.positive_distinct_attempt_ledgers)}/33</small>
          <div><b>${signed(period.mean_queue_net_bps_per_attempt,4)}bp</b><em>시도당 평균</em></div>
          <p>${integer.format(period.attempts)} attempts · ${integer.format(period.fills)} fills</p>
        </article>`).join("")}
    </div>

    <div class="oos-transition-grid">
      <article><span>OOS-2 양수 유지</span><strong>${integer.format(transitions.positive_to_positive || 0)} / 30</strong><small>OOS-3 음수 전환 0개</small></article>
      <article><span>OOS-3 회복</span><strong>${integer.format(transitions.negative_to_positive || 0)}개</strong><small>OOS-2 음수 → OOS-3 양수</small></article>
      <article><span>세 기간 모두 양수</span><strong>${integer.format(paths.package_observations || 0)} / 37</strong><small>패키지 관측 기준</small></article>
      <article><span>세 기간 모두 양수</span><strong>${integer.format(paths.distinct_attempt_ledgers || 0)} / 33</strong><small>고유 attempt ledger 기준</small></article>
    </div>

    <article class="oos-run-card">
      <header>
        <div><span>Group × window</span><b>OOS-3와 세 기간 설명용 합산</b></div>
        <small>합산은 중복·중첩 attempt를 포함하며 포트폴리오 손익이 아닙니다.</small>
      </header>
      <div class="oos-run-table-wrap">
        <table class="oos-run-table">
          <thead><tr><th>종목군 · 창</th><th>OOS-3 양수</th><th>OOS-3 시도당</th><th>세 기간 합산 양수</th><th>세 기간 합산 시도당</th></tr></thead>
          <tbody>
            ${(summary.runs || []).map((run) => {
              const combined = pooledRuns[run.run_key] || {};
              return `<tr>
                <td><b>${esc(shortLabel(run.cluster_label))}</b><small>${esc(run.run_key.replace("_", " · "))}</small></td>
                <td>${integer.format(run.positive)}/${integer.format(run.packages)}</td>
                <td class="${run.mean_queue_net_bps_per_attempt >= 0 ? "gain" : "loss"}">${signed(run.mean_queue_net_bps_per_attempt,4)}bp</td>
                <td>${integer.format(combined.positive || 0)}/${integer.format(combined.packages || 0)}</td>
                <td class="${Number(combined.mean_queue_net_bps_per_attempt) >= 0 ? "gain" : "loss"}">${signed(combined.mean_queue_net_bps_per_attempt,4)}bp</td>
              </tr>`;
            }).join("")}
          </tbody>
        </table>
      </div>
    </article>

    <div class="oos-diagnostic-grid">
      <article class="oos-diagnostic good">
        <span>날짜 확산 · OOS-3 양수 고유 ledger 28개</span>
        <strong>5/5일 8개 · 4/5일 9개 · 3/5일 9개</strong>
        <p>최고 수익 날짜 또는 최고 수익 종목을 제거해도 각각 24/28개가 양수를 유지했습니다.</p>
      </article>
      <article class="oos-diagnostic warn">
        <span>꼬리 의존</span>
        <strong>상위 이익 5% 제거 후 0 / 28</strong>
        <p>상위 5건 제거 후 24개, 상위 1% 제거 후 4개만 양수입니다. 반복 양수와 별개로 이익 집중 위험은 큽니다.</p>
      </article>
      <article class="oos-diagnostic scope">
        <span>데이터 범위</span>
        <strong>${integer.format(minCoverage)}–${integer.format(maxCoverage)} / ${integer.format(summary.data_coverage?.target_symbols || 0)}종목</strong>
        <p>OOS-3 일별 보유 데이터 기준입니다. 누락 종목은 snapshot-queue 재생에서 제외됐습니다.</p>
      </article>
    </div>

    <aside class="oos-conclusion">
      <strong>해석</strong>
      <p><b>MK03</b>은 OOS-3에서 27/28, 세 기간 합산에서 28/28 양수로 시간축 반복성이 가장 강했습니다. <b>MK02 w2</b>는 OOS-1 음수에서 OOS-2·3 양수로 회복했지만 세 기간 합산 평균은 +0.1819bp로 얇고, <b>MK02 w0</b>는 세 기간 합산 0/5로 반증이 유지됩니다. 전체 양수 수의 증가는 개선 신호지만, 꼬리 의존·비독립 패키지·불완전 종목 커버리지 때문에 sealed 검증이나 실거래 증명으로 해석할 수 없습니다.</p>
    </aside>`;
}

function renderRepresentative(rep) {
  document.querySelector("#entryRule").innerHTML = rep.entry_structure
    .map((condition) => `<span class="condition-chip">${esc(conditionText(condition))}</span>`)
    .join("");
  document.querySelector("#exitRule").innerHTML = rep.exit_rule
    .map((condition) => `<span class="condition-chip">${esc(conditionText(condition))}</span>`)
    .join("");

  const summary = rep.summary;
  const filled = rep.outcomes.filled_trade_population;
  const concentration = rep.concentration;
  const kpis = [
    ["대표 패키지", rep.content_hash.slice(0, 8), "사후 시각 표본"],
    ["시도 / 체결", `${integer.format(summary.attempts)} / ${integer.format(summary.fills)}`, `fill ${fmt(summary.fill_rate * 100,1)}%`],
    ["총 queue net", `${signed(summary.sum_queue_net_bps,0)} bps`, `${signed(summary.mean_queue_net_bps_per_attempt,3)} / attempt`],
    ["양수 OOS 날짜", `${summary.positive_dates} / ${summary.total_dates}`, "날짜별 합 기준"],
    ["체결 승률", `${fmt(filled.win_rate * 100,1)}%`, `${filled.wins}승 · ${filled.losses}패`],
    ["Profit factor", fmt(filled.profit_factor,3), `HHI ${fmt(concentration.positive_pnl_hhi,5)}`],
  ];
  document.querySelector("#representativeKpis").innerHTML = kpis.map(([label, value, note]) => `
    <article><span>${label}</span><strong>${value}</strong><small>${note}</small></article>`).join("");

  const attempts = summary.attempts;
  const fills = summary.fills;
  const wins = filled.wins;
  const losses = filled.losses;
  const fillRate = fills / attempts * 100;
  document.querySelector("#fillOutcome").innerHTML = `
    <div class="mini-donut" style="background:conic-gradient(#12b76a 0 ${fillRate}%,#e4e7ec ${fillRate}% 100%)">
      <div><b>${fmt(fillRate,1)}%</b><span>modeled fill</span></div>
    </div>
    <div class="outcome-stack">
      ${[
        ["win","이익 체결",wins,fills],
        ["loss","손실 체결",losses,fills],
        ["flat","미체결",attempts-fills,attempts],
      ].map(([kind,label,value,total]) => `
        <div class="outcome-row"><span><b>${label}</b><i>${integer.format(value)}</i></span>
          <div class="outcome-track"><i class="${kind}" style="width:${value/total*100}%"></i></div>
        </div>`).join("")}
    </div>`;

  renderDivergingRows(
    "#dateBars",
    Object.entries(summary.per_date).map(([date, row]) => ({
      label: `${date.slice(4,6)}-${date.slice(6,8)}`,
      value: row.sum_queue_net_bps,
    }))
  );
  renderDivergingRows("#tailBars", [
    { label: "원래 net", value: summary.sum_queue_net_bps },
    { label: "최대 1건 제거", value: concentration.remove_top_1_trade.remaining_net },
    { label: "상위 5건 제거", value: concentration.remove_top_5_trades.remaining_net },
    { label: "상위 1% 제거", value: concentration.remove_top_1pct.remaining_net },
    { label: "상위 5% 제거", value: concentration.remove_top_5pct.remaining_net },
  ]);
}

function renderDivergingRows(selector, rows) {
  const root = document.querySelector(selector);
  const max = Math.max(...rows.map((row) => Math.abs(Number(row.value) || 0)), 1);
  root.innerHTML = rows.map((row) => {
    const value = Number(row.value) || 0;
    return `
      <div class="${selector.includes("tail") ? "tail-row" : "date-row"}">
        <span>${esc(row.label)}</span>
        <div class="diverge-track"><i class="${value >= 0 ? "pos" : "neg"}" style="width:${Math.abs(value)/max*49}%"></i></div>
        <b style="color:${value >= 0 ? "#067647" : "#b42318"}">${signed(value,0)}</b>
      </div>`;
  }).join("");
}

function pathData(points, x, y, key) {
  return points.map((point, index) =>
    `${index ? "L" : "M"}${x(point.i).toFixed(2)},${y(point[key]).toFixed(2)}`
  ).join(" ");
}

function areaData(points, x, y) {
  const ask = points.map((point) => `${x(point.i)},${y(point.ask)}`).join(" ");
  const bid = [...points].reverse().map((point) => `${x(point.i)},${y(point.bid)}`).join(" ");
  return `${ask} ${bid}`;
}

function renderFeatureShift(trade) {
  const shift = trade.feature_shift;
  if (!shift?.features?.length) {
    return `<aside class="feature-shift-panel unavailable">Feature snapshot을 사용할 수 없습니다.</aside>`;
  }
  const phaseClass = { signal: "signal", fill: "fill", exit: "exit" };
  const phaseLetter = { signal: "S", fill: "F", exit: "X" };
  const entryReferenceDays = shift.reference_dates?.entry?.length || 0;
  const exitReferenceDays = shift.reference_dates?.exit?.length || 0;
  const makerLead = trade.exit_mode === "maker" && trade.policy_i !== trade.exit_i
    ? `실제 maker 청산은 policy tick보다 ${integer.format(trade.policy_i - trade.exit_i)}tick 먼저 체결됐습니다.`
    : "실제 청산 tick과 동결 exit-policy 판정 시점을 함께 사용했습니다.";
  return `
    <aside class="feature-shift-panel">
      <header>
        <div><span>Feature shift</span><b>신호 → 체결 → 청산</b></div>
        <small>진입 ${entryReferenceDays}일 · 청산 ${exitReferenceDays}일 동결분포</small>
      </header>
      <div class="feature-phase-legend">
        <span><i class="signal"></i>S 신호</span>
        <span><i class="fill"></i>F 진입 체결</span>
        <span><i class="exit"></i>X 실제 청산</span>
      </div>
      <div class="feature-shift-list">
        ${shift.features.map((feature) => {
          const threshold = Math.max(0, Math.min(100, Number(feature.quantile) * 100));
          const zoneStyle = feature.op === ">"
            ? `left:${threshold}%;right:0`
            : `left:0;right:${100-threshold}%`;
          const deltaSF = Number(feature.delta_signal_to_fill_pp);
          const deltaFX = Number(feature.delta_fill_to_exit_pp);
          return `
            <article class="feature-shift-row">
              <div class="feature-shift-title">
                <code>${esc(cleanFeature(feature.feature))}</code>
                <span class="${feature.role}">${feature.role === "entry" ? "진입" : "청산"}</span>
                <small>${esc(feature.op)} q${Math.round(threshold)}</small>
              </div>
              <div class="feature-distribution">
                <i class="rule-zone" style="${zoneStyle}"></i>
                <i class="rule-threshold" style="left:${threshold}%"></i>
                ${feature.snapshots.map((snapshot) => {
                  const pct = Number(snapshot.frozen_percentile);
                  const position = Number.isFinite(pct)
                    ? Math.max(1, Math.min(99, pct * 100))
                    : 50;
                  return `<i class="feature-marker ${phaseClass[snapshot.phase] || ""} ${snapshot.rule_holds ? "holds" : ""}"
                    style="left:${position}%"><b>${phaseLetter[snapshot.phase] || "?"} q${Number.isFinite(pct) ? Math.round(pct * 100) : "—"}</b></i>`;
                }).join("")}
              </div>
              <div class="feature-deltas">
                <span>S→F ${Number.isFinite(deltaSF) ? signed(deltaSF,1) : "—"}pp</span>
                <span>F→X ${Number.isFinite(deltaFX) ? signed(deltaFX,1) : "—"}pp</span>
                <em>${feature.role === "entry" ? "진입 pooled 기준" : "청산 pooled 기준"}</em>
              </div>
            </article>`;
        }).join("")}
      </div>
      <footer>
        <span>${esc(makerLead)}</span>
        <small>당일 전체분포·미래 tick 미사용</small>
      </footer>
    </aside>`;
}

function renderEntryOutcomeDistribution(summary) {
  const root = document.querySelector("#entryOutcomeDistribution");
  if (!summary?.groups?.length) {
    root.hidden = true;
    return;
  }
  const maxRates = new Map();
  summary.groups.forEach((group) => {
    group.features.forEach((feature) => {
      const current = maxRates.get(feature.feature) || 0;
      maxRates.set(feature.feature, Math.max(current, ...feature.bin_rates.map(Number)));
    });
  });
  root.innerHTML = `
    <div class="entry-outcome-heading">
      <div><span>Entry outcome distribution</span><b>수익·손해 거래의 진입 신호 분포</b></div>
      <small>대표 패키지 전체 체결 ${integer.format(summary.total_trades)}건 · 발굴기간 동결분포 백분위</small>
    </div>
    <div class="entry-outcome-grid">
      ${summary.groups.map((group) => `
        <article class="entry-outcome-card ${group.outcome}">
          <header>
            <div><span>${group.outcome === "profit" ? "PROFIT FILLS" : "LOSS FILLS"}</span><strong>${esc(group.label)} ${integer.format(group.trades)}건</strong></div>
            <div>
              <b>${signed(group.mean_net_bps,1)} bps 평균</b>
              <small>중앙값 ${signed(group.median_net_bps,1)} bps</small>
              <a class="entry-outcome-link" href="profile38-entry-${group.outcome}-trades.html">${integer.format(group.trades)}건 진입 후 그래프 →</a>
            </div>
          </header>
          <div class="entry-outcome-features">
            ${group.features.map((feature) => {
              const maxRate = Math.max(maxRates.get(feature.feature) || 0, .0001);
              const threshold = Math.max(0, Math.min(100, Number(feature.quantile) * 100));
              return `
                <div class="entry-outcome-row">
                  <div class="entry-outcome-title">
                    <code>${esc(cleanFeature(feature.feature))}</code>
                    <small>${esc(feature.op)} q${Math.round(threshold)}</small>
                  </div>
                  <div class="entry-histogram">
                    ${feature.bin_rates.map((rate) =>
                      `<i style="height:${Math.max(2, Number(rate) / maxRate * 100)}%"></i>`
                    ).join("")}
                    <i class="entry-threshold" style="left:${threshold}%"></i>
                  </div>
                  <div class="entry-outcome-axis"><span>q0</span><span>q50</span><span>q100</span></div>
                  <div class="entry-outcome-stats">
                    <span>중앙 50% <b>${qLabel(feature.p25)}–${qLabel(feature.p75)}</b></span>
                    <span>중앙값 <b>${qLabel(feature.median)}</b></span>
                  </div>
                </div>`;
            }).join("")}
          </div>
        </article>`).join("")}
    </div>
    <div class="entry-outcome-note">수익·손해 판정은 체결 거래의 queue net 부호로 나눴고, 막대는 진입 신호 시점 feature를 q10 간격으로 집계했습니다.</div>`;
}

function renderPriceCharts(trades) {
  const root = document.querySelector("#priceCharts");
  root.innerHTML = trades.map((trade) => {
    const points = trade.window.points;
    const width = 960;
    const height = 320;
    const pad = { left: 62, right: 26, top: 30, bottom: 42 };
    const prices = points.flatMap((point) => [point.bid, point.ask]);
    let minPrice = Math.min(...prices);
    let maxPrice = Math.max(...prices);
    const margin = Math.max((maxPrice - minPrice) * .09, maxPrice * .0002);
    minPrice -= margin;
    maxPrice += margin;
    const minI = points[0].i;
    const maxI = points[points.length - 1].i;
    const x = (value) => pad.left + (value - minI) / Math.max(maxI - minI, 1) * (width - pad.left - pad.right);
    const y = (value) => pad.top + (maxPrice - value) / Math.max(maxPrice - minPrice, 1) * (height - pad.top - pad.bottom);
    const yTicks = Array.from({ length: 5 }, (_, index) => minPrice + (maxPrice - minPrice) * index / 4).reverse();
    const xTicks = Array.from({ length: 5 }, (_, index) => Math.round(minI + (maxI - minI) * index / 4));
    const pointByIndex = new Map(points.map((point) => [point.i, point]));
    const markers = [
      { type: "signal", label: "신호", i: trade.signal_i, price: trade.entry_price, color: "#7f56d9" },
      { type: "fill", label: "진입 체결", i: trade.fill_i, price: trade.entry_price, color: "#12b76a" },
      { type: "exit", label: "청산", i: trade.exit_i, price: trade.exit_price, color: "#f04438" },
    ];
    const timeFor = (tick) => {
      let nearest = points[0];
      for (const point of points) {
        if (Math.abs(point.i - tick) < Math.abs(nearest.i - tick)) nearest = point;
      }
      return nearest.time;
    };
    const netColor = trade.stored_net_bps >= 0 ? "#067647" : "#b42318";
    return `
      <article class="price-card">
        <header>
          <div class="trade-title"><span>${esc(trade.selection_label)}</span><strong>${trade.symbol} · ${trade.date}</strong></div>
          <div class="trade-meta"><b style="color:${netColor}">${signed(trade.stored_net_bps,2)} bps</b><small>${trade.exit_mode} exit · hold ${fmt(trade.hold_seconds,0)}s</small></div>
        </header>
        <div class="trade-visual-grid">
          <div class="price-svg-wrap">
            <svg class="price-svg" viewBox="0 0 ${width} ${height}" role="img" aria-label="${trade.symbol} ${trade.date} 가격 경로와 진입 청산">
              ${yTicks.map((tick) => `
                <line class="price-grid" x1="${pad.left}" y1="${y(tick)}" x2="${width-pad.right}" y2="${y(tick)}"></line>
                <text class="axis-label" x="${pad.left-8}" y="${y(tick)+3}" text-anchor="end">${fmt(tick,0)}</text>`).join("")}
              <polygon class="spread-area" points="${areaData(points,x,y)}"></polygon>
              <path class="price-mid" d="${pathData(points,x,y,"mid")}"></path>
              <path class="price-bid" d="${pathData(points,x,y,"bid")}"></path>
              <path class="price-ask" d="${pathData(points,x,y,"ask")}"></path>
              ${markers.map((marker, index) => `
                <line class="event-line" x1="${x(marker.i)}" y1="${pad.top}" x2="${x(marker.i)}" y2="${height-pad.bottom}" stroke="${marker.color}"></line>
                <circle cx="${x(marker.i)}" cy="${y(marker.price)}" r="5.5" fill="${marker.color}" stroke="#fff" stroke-width="2"></circle>
                <text class="event-label" x="${x(marker.i)+(index === 0 ? -5 : 5)}" y="${pad.top+12+index*13}" text-anchor="${index === 0 ? "end" : "start"}" fill="${marker.color}">${marker.label} ${timeFor(marker.i)}</text>`).join("")}
              ${xTicks.map((tick) => `<text class="axis-label" x="${x(tick)}" y="${height-16}" text-anchor="middle">${timeFor(tick)}</text>`).join("")}
            </svg>
          </div>
          ${renderFeatureShift(trade)}
        </div>
        <div class="trade-foot">
          <div><span>신호 → 체결</span><b>${fmt(trade.signal_to_fill_seconds,0)}초</b></div>
          <div><span>진입 가격</span><b>${fmt(trade.entry_price,0)}</b></div>
          <div><span>청산 가격</span><b>${fmt(trade.exit_price,0)}</b></div>
          <div><span>청산 방식</span><b>${trade.exit_mode}</b></div>
          <div><span>fee</span><b>${fmt(trade.fee_bps,1)}bps</b></div>
        </div>
      </article>`;
  }).join("");
}

function renderEvaluator(evaluator) {
  const root = document.querySelector("#evaluatorPanel");
  if (!evaluator || evaluator.status === "PENDING") {
    root.innerHTML = `
      <div class="loading-card"><span class="pulse"></span>
        ${esc(evaluator?.note || "공용 evaluator 산출물 대기 중")}
      </div>`;
    return;
  }
  const synthesis = evaluator.synthesis || {};
  const findings = evaluator.findings || [];
  root.innerHTML = `
    <article class="evaluator-hero">
      <div class="eval-status"><div><strong>${esc(synthesis.status || evaluator.status)}</strong><span>research evidence status</span></div></div>
      <div class="eval-copy">
        <h3>${esc(evaluator.subject_label || "수익 알고리즘 사후 evidence review")}</h3>
        <p>${esc(synthesis.summary_ko || synthesis.summary || evaluator.note || "")}</p>
      </div>
    </article>
    <div class="finding-grid">
      ${findings.map((finding) => `
        <article class="finding-card ${esc(finding.tone || "")}">
          <span>${esc(finding.role || finding.kind || "finding")}</span>
          <strong>${esc(finding.title || finding.topic || "")}</strong>
          <p>${esc(finding.body || finding.statement || "")}</p>
        </article>`).join("")}
    </div>
    <div class="boundary-note">
      <strong>평가 경계</strong>
      <p>${esc(evaluator.boundary || "Evaluator findings는 연구 증거 상태이며 승격 또는 실거래 승인 판정이 아닙니다.")}</p>
    </div>`;
}

async function main() {
  const response = await fetch(DATA_URL, { cache: "no-store" });
  if (!response.ok) throw new Error(`payload HTTP ${response.status}`);
  const data = await response.json();
  const positiveGroup = data.groups.find((group) => group.positive_packages > 0);
  const positivePackages = data.packages.filter((row) =>
    row.cluster_key === positiveGroup.key && row.mean_queue_net_bps_per_attempt > 0
  );
  renderGroupDonuts(data.groups);
  renderWindowFunnels(data.groups);
  renderAllPackageBars(data.packages);
  renderFeatureFrequency(positiveGroup);
  renderPackageScatter(positivePackages);
  renderPackageLists(data.packages);
  renderExtendedOos(data.extended_oos);
  renderRepresentative(data.representative);
  renderEntryOutcomeDistribution(data.representative.entry_outcome_distribution);
  renderPriceCharts(data.representative_trades);
  renderEvaluator(data.evaluator);
}

main().catch((error) => {
  console.error(error);
  const root = document.querySelector("#evaluatorPanel");
  if (root) root.innerHTML = `<div class="loading-card">페이지 데이터 로드 실패: ${esc(error.message)}</div>`;
});
