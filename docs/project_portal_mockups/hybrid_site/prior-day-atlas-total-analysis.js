(() => {
  "use strict";

  const body = document.body;
  const $ = (selector) => document.querySelector(selector);
  const esc = (value) => String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
  const fmt = (value, digits = 0) => Number(value || 0).toLocaleString("ko-KR", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
  const signed = (value, digits = 1) => `${Number(value) >= 0 ? "+" : ""}${fmt(value, digits)}`;
  const pct = (value, digits = 1) => `${fmt(Number(value) * 100, digits)}%`;

  async function fetchJson(url, live = false) {
    const separator = url.includes("?") ? "&" : "?";
    const response = await fetch(live ? `${url}${separator}_=${Date.now()}` : url, { cache: "no-store" });
    if (!response.ok) throw new Error(`${url}: HTTP ${response.status}`);
    return response.json();
  }

  function dataVisual(title, subtitle, content, className = "") {
    return `<section class="data-visual ${esc(className)}"><header><div><span>DATA VISUAL</span><h4>${esc(title)}</h4></div><p>${esc(subtitle)}</p></header>${content}</section>`;
  }

  function parseCondition(condition) {
    const match = String(condition).match(/^(.*)_([<>])_q(\d+)$/);
    return match ? `${match[1]} ${match[2]} q${match[3]}` : String(condition).replaceAll("_", " ");
  }

  function representativePackages(sweep) {
    const chosen = new Map();
    [...sweep.positive_packages]
      .sort((a, b) => Number(b.sum_queue_net_bps) - Number(a.sum_queue_net_bps))
      .forEach((row) => {
        if (!chosen.has(row.behavior_group)) chosen.set(row.behavior_group, row);
      });
    return [...chosen.values()].sort((a, b) => a.cluster.localeCompare(b.cluster));
  }

  function renderAlgorithmContext(sweep) {
    const reps = representativePackages(sweep);
    const primary = reps[1] || reps[0];
    const signals = primary.formula.split(" AND ").map((condition) => `<li><code>${esc(primary.cluster)}</code><span>${esc(parseCondition(condition))}</span></li>`).join("");
    const methods = [
      ["이전", "pooled 고정", "여러 종목·탐색 날짜를 한 분포로 합쳐 Q를 한 번 계산", ""],
      ["비교축", "종목별 고정", "종목별 Q이지만 이후 날짜에도 같은 값을 계속 사용", "middle"],
      ["현재", "종목별 전일 갱신", "거래일마다 같은 종목의 가장 가까운 이전 유효일 Q를 사용", "current"],
    ];
    $("#algorithmContext").classList.add("atlas-context");
    $("#algorithmContext").innerHTML = `
      <header class="algorithm-heading">
        <div><span>ANALYSIS TARGET</span><h3>전일 백분위 Atlas <small>MK01 · MK04 · MK06 · 24 run</small></h3></div>
        <p>기존 진입·청산 문법을 유지한 채 백분위 기준만 종목별 직전 유효일로 바꿔 다시 발굴한 실험입니다. 아래 대표식은 세 종목군에서 양수로 관측된 서로 다른 거래 행동 3개를 대표하며, 전체 Atlas 수익성을 뜻하지 않습니다.</p>
      </header>
      <div class="algorithm-grid">
        <article><span>무엇을 보나</span><h4>세 미시구조 종목군</h4><p>MK01 82종목, MK04·MK06 각 100종목에서 호가·체결 feature의 상대적 위치를 진입 조건으로 조합합니다.</p></article>
        <article class="entry-contract"><span>대표식 하나로 보면</span><h4>${esc(primary.cluster)} W${primary.window} · ${esc(primary.behavior_group)}</h4><ul>${signals}</ul></article>
        <article><span>어떻게 끝내나</span><h4>${esc(sweep.contract.exit_contract)}</h4><p>진입은 snapshot-queue maker 체결을 재생하고, 동결된 position 청산 계약으로 종료합니다. 실제 주문 우선순위 증거는 아닙니다.</p></article>
        <article class="research-contract"><span>이번 연구에서 바꾼 것</span><h4>Q의 정보 범위</h4><p>당일과 미래를 보지 않고, 각 거래일·종목의 직전 유효 거래일 분포만 사용합니다. 참조일이 없으면 같은 날로 대체하지 않고 거래를 생략합니다.</p></article>
      </div>
      <ol class="algorithm-flow">
        <li><span>01</span><p><b>기준일 검색</b>같은 종목의 직전 유효일</p></li>
        <li><span>02</span><p><b>진입식 발굴</b>3~4개 feature 조건 조합</p></li>
        <li><span>03</span><p><b>패키지 동결</b>진입·청산·실행 계약 고정</p></li>
        <li><span>04</span><p><b>OOS 재생</b>후보 없음까지 모두 보존</p></li>
      </ol>
      <details class="algorithm-book">
        <summary><span>THRESHOLD METHODS</span><b>이전 Q와 현재 Q를 한눈에 비교</b><small>클릭해서 펼치기</small></summary>
        <div class="atlas-book">${methods.map(([tag, title, text, cls]) => `<article class="${cls}"><span>${tag}</span><b>${title}</b><small>q70은 실제 값이 아니라 기준 분포의 70백분위</small><p>${text}</p></article>`).join("")}</div>
      </details>
      <aside class="algorithm-example"><span>대표식과 전체 결과를 구분</span><p><b>양수 관측 ${sweep.funnel.positive_packages}개 · 대표 행동 ${sweep.funnel.distinct_positive_behaviors}개</b>같은 거래 결과를 만든 두 MK04 조건식은 독립 성공 두 번이 아니라 하나의 행동으로 묶습니다. 전체 ${sweep.funnel.packages}개 패키지 합계는 음수입니다.</p></aside>
      <p class="algorithm-boundary">이 페이지의 합계는 겹치는 OOS 창과 동일 원시 신호의 반복을 포함한 패키지 관측입니다. 독립 포트폴리오 수익률이나 실거래 수익 증명이 아닙니다.</p>
    `;
  }

  function methodProblemVisual(sweep) {
    const fixed = sweep.fixed_package_retest;
    const methods = [
      ["이전 기본", "pooled 고정", "종목 A·B·C와 탐색창 전체를 한 통에 합침", `<span>A+B+C</span><i>→</i><b>Q 하나</b>`, ""],
      ["비교용", "종목별 고정", "종목 혼합은 없지만 날짜가 변해도 Q는 그대로", `<span>QA · QB · QC</span>`, "middle"],
      ["현재 채택", "종목별 전일", "D의 Q는 같은 종목의 D−1 최신 유효일에서만", `<span>D−1</span><i>→</i><b>D 거래</b>`, "current"],
    ];
    const cards = methods.map(([tag, title, text, diagram, cls]) => `<article class="method-card ${cls}"><span>${tag}</span><b>${title}</b><div class="method-diagram">${diagram}</div><p>${text}</p><small>${cls === "current" ? "당일·미래 참조 금지" : cls === "middle" ? "시간 적응 없음" : "종목 혼합·탐색창 내부 미래 참조 가능"}</small></article>`).join("");
    const retest = `<div class="retest-bridge"><div><span>이전 방식에서 양수였던 고정식</span><strong>${fmt(fixed.source_profitable)}개</strong><small>${signed(fixed.old_sum_queue_net_bps, 0)} bps</small></div><i>→</i><div><span>전일 종목별 Q로 같은 식 재평가</span><strong>${fmt(fixed.retained_profitable)}개 유지</strong><small>${signed(fixed.new_sum_queue_net_bps, 0)} bps</small></div></div>`;
    return dataVisual("같은 q라도 정보 범위가 다르다", "과거 양수식의 급격한 재평가 변화가 Q 계산 경로를 다시 감사하게 만든 출발점입니다.", `<div class="method-compare">${cards}</div>${retest}`);
  }

  function causalContractVisual(sweep) {
    const audit = sweep.reference_audit;
    const timeline = `<div class="causal-timeline"><div class="causal-day"><span>D−2</span><b>과거 거래일</b><small>필요하면 뒤로 검색</small></div><div class="causal-day reference"><span>D−1 · 기준</span><b>같은 종목 Q</b><small>가장 가까운 유효일</small></div><i>→</i><div class="causal-day target"><span>D · 거래</span><b>Q를 고정해 판단</b><small>당일 전체 분포 미사용</small></div><i>×</i><div class="causal-day forbidden"><span>D 이후</span><b>사용 금지</b><small>미래 참조</small></div></div>`;
    const cells = [
      ["발굴 참조 기록", fmt(audit.discovery_recorded_references), "same/future 0"],
      ["OOS 해결", `${fmt(audit.oos_resolved)} / ${fmt(audit.oos_slots)}`, pct(audit.oos_coverage)],
      ["OOS 미해결", fmt(audit.oos_missing), "거래 생략"],
      ["OOS same/future", fmt(audit.oos_same_or_future), "누수 없음"],
    ].map(([label, value, note]) => `<div><span>${label}</span><strong>${value}</strong><small>${note}</small></div>`).join("");
    return dataVisual("거래일 D에서 실제로 볼 수 있는 것", "참조일을 못 찾으면 같은 날로 되돌아가지 않고 해당 종목·날짜의 거래를 생략합니다.", `${timeline}<div class="audit-strip">${cells}</div>`);
  }

  function representativeVisual(sweep) {
    const cards = representativePackages(sweep).map((row) => {
      const conditions = row.formula.split(" AND ").map((condition) => `<code>${esc(parseCondition(condition))}</code>`).join("");
      return `<article class="representative-card"><header><span>${esc(row.cluster)} · W${row.window}</span><b>${esc(row.behavior_group)}</b></header><div class="condition-list">${conditions}</div><div class="representative-stats"><div><span>시도</span><b>${fmt(row.attempts)}</b></div><div><span>체결</span><b>${fmt(row.fills)}</b></div><div><span>queue net</span><b class="positive">${signed(row.sum_queue_net_bps, 1)}</b></div></div></article>`;
    }).join("");
    return dataVisual("세 종목군의 양수 대표 행동식", "양수 4개 중 동일 거래 결과를 만든 MK04 두 식을 하나로 묶어 서로 다른 행동 3개만 표시합니다.", `<div class="representative-grid">${cards}</div>`);
  }

  function windowMap(sweep) {
    const clusters = sweep.contract.clusters;
    const windows = Array.from({ length: sweep.contract.windows }, (_, index) => index);
    const rows = new Map(sweep.window_rows.map((row) => [`${row.cluster}:${row.window}`, row]));
    let html = `<div class="window-cell head"></div>${windows.map((window) => `<div class="window-cell head">W${window}</div>`).join("")}`;
    clusters.forEach((cluster) => {
      html += `<div class="window-cell label">${cluster}</div>`;
      windows.forEach((window) => {
        const row = rows.get(`${cluster}:${window}`);
        const cls = row.state === "positive" ? "positive" : row.state === "non_positive" ? "non-positive" : "empty";
        const text = row.state === "positive" ? `+${row.positive_count}/${row.package_count}` : row.state === "non_positive" ? `−${row.package_count}` : "없음";
        html += `<div class="window-cell ${cls}" title="${esc(row.reason)}">${text}</div>`;
      });
    });
    return html;
  }

  function atlasResultVisual(sweep) {
    const f = sweep.funnel;
    const p = sweep.performance;
    const steps = [
      ["계획 run", f.runs, "3군 × 8창", ""],
      ["후보 없음", f.no_promotion_runs, "음성 결과 보존", "negative"],
      ["OOS run", f.oos_runs, "후보가 남은 창", ""],
      ["동결 패키지", f.packages, `${f.positive_packages} 양수 · ${f.non_positive_packages} 비양수`, ""],
    ].map(([label, value, note, cls]) => `<article class="${cls}"><span>${label}</span><strong>${fmt(value)}</strong><small>${note}</small></article>`).join("");
    return dataVisual("24개 run에서 OOS 패키지까지", `총 ${fmt(p.attempts)} 시도 중 ${fmt(p.fills)} 체결 · fill rate ${pct(p.fill_rate)} · 합계 ${signed(p.sum_queue_net_bps, 0)} bps`, `<div class="atlas-funnel">${steps}</div><div class="window-map">${windowMap(sweep)}</div>`);
  }

  function arityVisual(sweep) {
    const arity = sweep.arity;
    const scoredMax = Math.max(...Object.values(arity.scored));
    const cards = ["3", "4"].map((key) => {
      const scoredWidth = Math.max(1, Math.log10(arity.scored[key] + 1) / Math.log10(scoredMax + 1) * 100);
      const promotedWidth = Math.max(1, arity.promoted[key] / Math.max(1, arity.promoted["4"]) * 100);
      return `<article class="arity-card ${arity.promoted[key] === 0 ? "zero" : ""}"><header><b>${key}조건</b><span>OOS ${fmt(arity.oos_packages[key])}</span></header><div class="arity-bar"><span>scored</span><i style="width:${scoredWidth}%"></i><b>${fmt(arity.scored[key])}</b></div><div class="arity-bar"><span>eval card</span><i style="width:${arity.eval_cards[key] / 720 * 100}%"></i><b>${fmt(arity.eval_cards[key])}</b></div><div class="arity-bar"><span>승격</span><i style="width:${promotedWidth}%"></i><b>${fmt(arity.promoted[key])}</b></div></article>`;
    }).join("");
    const matrix = `<div class="fair-matrix"><div class="head">백분위 방식</div><div class="head">3조건 Top-K 30</div><div class="head">4조건 Top-K 30</div>${["pooled 고정", "종목별 고정", "종목별 전일"].map((label) => `<div class="head">${label}</div><div>같은 검증 기회</div><div>같은 검증 기회</div>`).join("")}</div>`;
    return dataVisual("기존 불균형과 새 3×2 설계", "기존 전역 shortlist에서는 4조건이 모든 OOS 자리를 차지했습니다. 새 실험은 조건 수별 Top-K를 따로 남깁니다.", `<div class="arity-grid">${cards}</div>${matrix}`);
  }

  function pickPath(paths, cohort) {
    const rows = paths.filter((path) => path.cohort === cohort);
    return rows.find((path) => Math.abs(Number(path.selection?.quantile) - .5) < .001) || rows[Math.floor(rows.length / 2)] || rows[0];
  }

  function pricePathSvg(path) {
    const points = path.checkpoints || [];
    if (!points.length) return "";
    const width = 520;
    const height = 176;
    const left = 42;
    const right = 12;
    const top = 15;
    const bottom = 28;
    const xs = points.map((point) => Number(point.seconds_from_fill));
    const ys = points.flatMap((point) => [Number(point.bid_bps), Number(point.ask_bps), 0]);
    const minX = Math.min(...xs);
    const maxX = Math.max(...xs);
    let minY = Math.min(...ys);
    let maxY = Math.max(...ys);
    const padY = Math.max(1, (maxY - minY) * .08);
    minY -= padY;
    maxY += padY;
    const x = (value) => left + (Number(value) - minX) / Math.max(1, maxX - minX) * (width - left - right);
    const y = (value) => top + (maxY - Number(value)) / Math.max(1, maxY - minY) * (height - top - bottom);
    const curve = (key) => points.map((point, index) => `${index ? "L" : "M"}${x(point.seconds_from_fill).toFixed(2)},${y(point[key]).toFixed(2)}`).join(" ");
    const exitSeconds = Number(path.markers?.exit_execution?.seconds_from_fill ?? path.execution.hold_seconds);
    const exitX = x(exitSeconds);
    return `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="${esc(path.cohort)} 실제 BID ASK 경로"><rect x="${exitX}" y="${top}" width="${Math.max(0, width - right - exitX)}" height="${height - top - bottom}" class="diagnostic-zone"/><line x1="${left}" x2="${width - right}" y1="${y(0)}" y2="${y(0)}" class="zero-line"/><line x1="${x(0)}" x2="${x(0)}" y1="${top}" y2="${height - bottom}" class="entry-line"/><line x1="${exitX}" x2="${exitX}" y1="${top}" y2="${height - bottom}" class="exit-line"/><path d="${curve("ask_bps")}" class="ask-path"/><path d="${curve("bid_bps")}" class="bid-path"/><text x="${left}" y="${top + 4}" class="axis-label">${signed(maxY, 0)}</text><text x="${left}" y="${height - bottom}" class="axis-label">${signed(minY, 0)}</text><text x="${x(0) + 4}" y="${top + 11}" class="event-label">체결</text><text x="${Math.min(exitX + 4, width - 40)}" y="${top + 24}" class="event-label exit">청산</text><text x="${left}" y="${height - 8}" class="axis-label">${fmt(minX)}s</text><text x="${width - right - 25}" y="${height - 8}" class="axis-label">${fmt(maxX)}s</text></svg>`;
  }

  function pricePathsVisual(feature, agent) {
    const cohorts = [["adverse_b_loss", "B · 최고 BID 음수 손실"], ["other_loss", "나머지 손실"], ["profit", "수익 거래"]];
    const charts = cohorts.map(([cohort, label]) => {
      const path = pickPath(agent.price_paths, cohort);
      return `<article class="path-chart atlas-path"><div><b>${label}</b><small>${path.symbol} · ${path.date} · ${signed(path.execution.stored_net_bps, 1)} bps</small></div>${pricePathSvg(path)}</article>`;
    }).join("");
    const groups = Object.fromEntries(feature.groups.map((group) => [group.group, group.trades]));
    return dataVisual("손실을 가격 경로로 다시 분류", `B는 체결부터 저장 청산 뒤 120 이벤트 tick 진단 꼬리까지 최고 BID가 진입보다 낮았던 손실입니다. 손익은 저장 청산에서 끝납니다.`, `<div class="visual-legend"><span><i style="background:#175cd3"></i>BID</span><span><i style="background:#f79009"></i>ASK</span><span><i style="background:#6941c6"></i>청산 뒤는 진단만</span></div><div class="path-grid">${charts}</div><div class="audit-strip"><div><span>B 손실</span><strong>${fmt(groups.negative_peak_loss)}</strong><small>회복 기회 없음</small></div><div><span>나머지 손실</span><strong>${fmt(groups.other_loss)}</strong><small>0bps 이상 기회</small></div><div><span>수익 거래</span><strong>${fmt(groups.profit)}</strong><small>queue net 양수</small></div><div><span>전체 체결 관측</span><strong>${fmt(feature.scope.filled_algorithm_trade_observations)}</strong><small>54개 패키지</small></div></div>`, "price-visual");
  }

  function featureLookup(cluster, feature) {
    const adverse = cluster.adverse_features.find((row) => row.feature === feature);
    const dedup = cluster.deduplicated.features.find((row) => row.feature === feature);
    return { b: Number(adverse?.signal_delta_vs_profit_pp || 0), dedup: Number(dedup?.loss_minus_profit_median_pp || 0) };
  }

  function clusterFeatureVisual(catalog) {
    const features = [["raw:signed_aggr_flow_20", "공격적 체결 흐름"], ["raw:mid_return_20t_bps", "단기 mid 변화"], ["vamp_bbo", "BBO VAMP"], ["raw:spread_bps", "호가 차이"]];
    let matrix = `<div class="feature-matrix"><div class="matrix-head">B−수익 · pp</div>${catalog.clusters.map((cluster) => `<div class="matrix-head">${cluster.cluster_key} · B ${fmt(cluster.groups.find((group) => group.group === "negative_peak_loss").trades)}건</div>`).join("")}`;
    features.forEach(([feature, label]) => {
      matrix += `<div class="feature-label"><b>${esc(feature.replace("raw:", ""))}</b><small>${label}</small></div>`;
      catalog.clusters.forEach((cluster) => {
        const effect = featureLookup(cluster, feature);
        matrix += `<div class="feature-effect ${effect.b >= 0 ? "up" : "down"}"><strong>${signed(effect.b, 1)} pp</strong><small>중복 제거 전체 손실−수익 ${signed(effect.dedup, 1)} pp</small><div class="effect-track"><i style="width:${Math.min(100, Math.abs(effect.b) * 2)}%"></i></div></div>`;
      });
    });
    matrix += `</div>`;
    return dataVisual("같은 분석을 종목군 안에서 다시 수행", "signed flow는 세 군에서 B 손실이 수익보다 낮은 방향이 반복됐고, mid return은 B에 더 특화됐습니다. MK04 B=25건은 큰 효과만큼 표본 주의가 필요합니다.", `<div style="overflow-x:auto">${matrix}</div>`);
  }

  function guardVisual(progress, clusterProgress) {
    const flow = progress.global_flow_guard;
    const cluster = clusterProgress || progress.cluster_guard;
    const flowPercent = flow.completed_algorithms / flow.total_algorithms * 100;
    const clusterPercent = cluster.completed_algorithms / cluster.total_algorithms * 100;
    const selections = Object.entries(cluster.cluster_selections || {}).map(([key, selection]) => `<code>${key} · ${selection.feature} ${selection.operator} q${Math.round(selection.quantile * 100)}</code>`).join("");
    const flowDelta = flow.delta_guard_minus_baseline.sum_queue_net_bps;
    const clusterDelta = cluster.overall?.delta_guard_minus_baseline?.sum_queue_net_bps || 0;
    const cards = `<div class="guard-grid"><article class="guard-card"><header><span>GLOBAL GUARD</span><i>${flow.completed_algorithms >= flow.total_algorithms ? "COMPLETE" : "RUNNING"}</i></header><h5>signed_aggr_flow_20 &gt; q50</h5><p>세 종목군 모두에 같은 조건 하나를 추가해 baseline과 비교합니다.</p><div class="progress-track"><i style="width:${flowPercent}%"></i></div><div class="progress-meta"><b>${fmt(flow.completed_algorithms)} / ${fmt(flow.total_algorithms)}</b><span>부분 Δ ${signed(flowDelta, 0)} bps</span></div></article><article class="guard-card"><header><span>CLUSTER GUARDS</span><i>${cluster.completed_algorithms >= cluster.total_algorithms ? "COMPLETE" : "RUNNING"}</i></header><h5>종목군별로 다른 feature</h5><p>기존 entry에 없고 네 대조 방향이 일치한 feature를 군별로 결과 전에 봉인했습니다.</p><div class="progress-track"><i style="width:${clusterPercent}%"></i></div><div class="progress-meta"><b>${fmt(cluster.completed_algorithms)} / ${fmt(cluster.total_algorithms)}</b><span>부분 Δ ${signed(clusterDelta, 0)} bps</span></div><div class="guard-selection-list">${selections}</div></article></div>`;
    return dataVisual("feature 관측을 조건으로 바꾼 두 재생", "부분 합계는 최종 판단이나 조건 재선택에 사용하지 않습니다. 54개를 모두 실행한 뒤 baseline·공통 guard·종목군 guard를 비교합니다.", cards);
  }

  function fairComparisonVisual(progress) {
    const threshold = progress.threshold_arity_comparison;
    const labels = { pooled_fixed: "pooled 고정", per_symbol_fixed: "종목별 고정", prior_day_per_symbol: "종목별 전일" };
    const policies = threshold.policies.map((policy) => `<article><span>${labels[policy.key] || policy.key}</span><b>${policy.completed_clusters.length} / 3 종목군</b><div class="progress-track"><i style="width:${policy.completed_clusters.length / 3 * 100}%"></i></div><small>${policy.completed_clusters.length ? `완료 ${policy.completed_clusters.join(" · ")}` : "아직 완료 없음"}</small></article>`).join("");
    const states = `<div class="evidence-state-grid"><article><span>확인</span><b>미래 참조 제거</b><p>현재 전일 계약의 저장 참조일 감사에서 same/future 0건.</p></article><article><span>확인</span><b>후보 없음 보존</b><p>24 run 중 15 run을 억지 승격 없이 음성 결과로 남김.</p></article><article class="hold"><span>보류</span><b>전일 Q의 수익 우위</b><p>같은 선택 기회의 3×2 비교 완료 전에는 판단 불가.</p></article><article class="hold"><span>보류</span><b>feature guard 개선</b><p>54개 고정 재생이 모두 끝난 뒤에만 판정.</p></article></div>`;
    return dataVisual("세 백분위 방식 × 3·4조건 공정 비교", `동일 종목·날짜·조건 문법·청산에서 조건 수별 Top-K ${threshold.top_k_per_arity}를 따로 봉인합니다. 2026-04-13~17은 기존 Atlas에 노출돼 untouched OOS는 아닙니다.`, `<div class="policy-progress">${policies}</div>${states}`);
  }

  function example(tag, title, body, stats, tone = "") {
    return `<article class="evidence-example ${tone}"><span class="example-tag">${esc(tag)}</span><h4>${esc(title)}</h4><p>${esc(body)}</p><div class="example-stats">${stats.map(([label, value, unit = ""]) => `<div><span>${esc(label)}</span><strong>${esc(value)} <small>${esc(unit)}</small></strong></div>`).join("")}</div></article>`;
  }

  function journeyCard(row) {
    const metrics = row.metrics.map(([label, value, unit = ""]) => `<div><span>${esc(label)}</span><strong>${esc(value)} <small>${esc(unit)}</small></strong></div>`).join("");
    return `<article class="journey-card" id="${esc(row.anchor)}"><div class="step-rail"><span>${esc(row.step)}</span><i></i></div><div class="journey-body"><header><span>${esc(row.label)}</span><h3>${esc(row.title)}</h3></header><div class="change-axis"><b>이번 단계의 고정·변경</b><p>${esc(row.changed)}</p></div>${row.visual}<div class="detail-copy">${row.detail.map((paragraph) => `<p>${esc(paragraph)}</p>`).join("")}</div>${row.examples?.length ? `<div class="example-label"><span>실제 예시</span><i></i></div><div class="example-grid">${row.examples.join("")}</div>` : ""}<div class="result-box"><b>관찰 · 해석</b><p class="finding">${esc(row.finding)}</p><div class="mini-metrics">${metrics}</div></div><aside class="decision-box"><b>결정</b><p>${esc(row.decision)}</p></aside><aside class="next-step"><b>다음</b><span>${esc(row.next)}</span></aside>${row.links?.length ? `<div class="card-links">${row.links.map(([label, href]) => `<a href="${esc(href)}">${esc(label)} ↗</a>`).join("")}</div>` : ""}</div></article>`;
  }

  function renderJourney({ sweep, feature, followup, cluster, agent, progress, liveCluster }) {
    const fixed = sweep.fixed_package_retest;
    const groups = Object.fromEntries(feature.groups.map((group) => [group.group, group.trades]));
    const clusterProgress = liveCluster || progress.cluster_guard;
    const flow = progress.global_flow_guard;
    const threshold = progress.threshold_arity_comparison;
    const steps = [
      {
        step: "01", anchor: "cause", label: "문제 발견", title: "이전 pooled 고정 Q를 다시 의심한 이유",
        changed: "기존 알고리즘·청산·실행은 건드리지 않고, Q가 어떤 날짜와 종목을 보았는지만 감사",
        visual: methodProblemVisual(sweep),
        detail: ["q70은 현재 값이 상위 30%라는 뜻이 아니라, 기준 분포에서 계산된 실제 임계값이다. 이전 기본 경로는 여러 종목과 탐색창 전체를 합쳐 한 번 계산한 값을 고정했다.", "따라서 종목별 가격대·활동성 차이가 섞였고, 탐색창 앞쪽 거래 관점에서는 뒤쪽 날짜의 정보도 임계값에 포함될 수 있었다. 과거 양수식 14개를 인과적인 전일 Q로 다시 계산하자 1개만 양수로 남았다."],
        examples: [example("RETEST", "기존 양수식 14개 재평가", "조건식 자체는 유지하고 백분위 기준만 종목별 직전 유효일로 바꿨습니다.", [["양수 유지", `${fixed.retained_profitable}/${fixed.source_profitable}`], ["새 합계", signed(fixed.new_sum_queue_net_bps, 0), "bps"]], "failed")],
        finding: "좋았던 조건식의 상당 부분이 조건 자체보다 pooled·고정된 임계값에 의존했을 가능성이 드러났다.",
        metrics: [["이전 양수", fmt(fixed.source_profitable), "개"], ["전일 Q 양수", fmt(fixed.retained_profitable), "개"], ["재평가 합", signed(fixed.new_sum_queue_net_bps, 0), "bps"]],
        decision: "pooled 고정 Q를 기본 계약에서 제외하고, 발굴과 OOS 모두 종목별 직전 유효일 기준으로 다시 수행한다.",
        next: "미래를 보지 않는 Q를 실제 run마다 재현할 수 있도록 참조일을 저장한다.",
        links: [["고정 14개 재평가", "prior-day-percentile-retest.html"]],
      },
      {
        step: "02", anchor: "causal-contract", label: "계약 수정", title: "오늘의 Q는 같은 종목의 어제에서만",
        changed: "threshold policy만 prior_valid_day_per_symbol.v1으로 변경 · 같은 날 fallback 금지",
        visual: causalContractVisual(sweep),
        detail: ["거래일 D와 종목 S가 주어지면 D보다 이른 거래일을 최신순으로 검색한다. 필요한 진입·청산 feature가 모두 충분한 하나의 공통 참조일을 찾았을 때만 Q를 만든다.", "참조일이 없는 334개 OOS slot은 당일 분포나 다른 종목으로 메우지 않고 거래를 생략했다."],
        finding: "발굴과 OOS 저장 참조일에서 당일 또는 미래 참조는 0건이었다. 방법의 인과성은 수정됐지만 이것만으로 수익성을 보장하지는 않는다.",
        metrics: [["발굴 same/future", fmt(sweep.reference_audit.discovery_same_or_future), "건"], ["OOS coverage", pct(sweep.reference_audit.oos_coverage), ""], ["OOS same/future", fmt(sweep.reference_audit.oos_same_or_future), "건"]],
        decision: "종목별 직전 유효일을 현재 기본 백분위 계약으로 채택하고 미해결 종목은 skip한다.",
        next: "수정된 계약 아래에서 세 종목군·8개 이동 창을 처음부터 다시 발굴한다.",
      },
      {
        step: "03", anchor: "representatives", label: "대표식", title: "Atlas에서 양수로 관측된 세 가지 대표 행동",
        changed: "전체 양수 4개를 독립 성공으로 세지 않고, 동일 거래 결과를 공유한 조건식은 행동 단위로 묶음",
        visual: representativeVisual(sweep),
        detail: ["MK01·MK04·MK06에서 양수였던 패키지 관측은 4개지만 MK04의 두 조건식은 같은 거래 결과를 만들었다. 따라서 서로 다른 대표 행동은 3개다.", "대표식은 Atlas가 어떤 상태를 골랐는지 이해하기 위한 예시다. 뒤에서 보는 전체 54개 패키지 결과보다 먼저 대표식만 보고 방법을 선택하지 않는다."],
        finding: "세 군의 대표식은 모두 4조건이었지만, 이는 4조건이 우월해서가 아니라 기존 shortlist가 4조건에 검증 기회를 몰아준 결과일 수 있다.",
        metrics: [["양수 패키지", fmt(sweep.funnel.positive_packages), "개"], ["대표 행동", fmt(sweep.funnel.distinct_positive_behaviors), "개"], ["대표식 조건 수", "4", "개"]],
        decision: "대표식은 메커니즘 설명용으로 보존하되, 전체 성능 판정은 비양수 50개와 후보 없음 15 run까지 포함한다.",
        next: "Atlas 전체 OOS funnel과 종목군·창별 분포를 확인한다.",
        links: [["Atlas 결과 원문", "prior-day-atlas-sweep-results.html"]],
      },
      {
        step: "04", anchor: "atlas-oos", label: "전체 실험", title: "전일 Q Atlas 24 run의 OOS 결과",
        changed: "양수만 추리지 않고 후보 없음·비양수·양수 패키지 관측을 모두 같은 funnel에 보존",
        visual: atlasResultVisual(sweep),
        detail: ["24개 종목군×이동 창 중 15개는 발굴 통과 후보가 없었다. 이는 실행 실패가 아니라 엄격한 전일 Q 조건 아래 남길 알고리즘이 없었다는 음성 결과다.", `OOS로 간 9 run의 54개 패키지는 ${fmt(sweep.performance.attempts)}회 진입을 시도해 ${fmt(sweep.performance.fills)}회 체결됐고, queue net 합계는 ${signed(sweep.performance.sum_queue_net_bps, 0)}bps였다.`],
        finding: "거래당 손실 폭과 시도 수가 줄어든 동시에 수익 기회도 줄었다. 현재 결과는 방법 수정 성공이지 수익 알고리즘 발견 성공은 아니다.",
        metrics: [["후보 없음", `${sweep.funnel.no_promotion_runs}/${sweep.funnel.runs}`, "run"], ["양수 / 비양수", `${sweep.funnel.positive_packages}/${sweep.funnel.non_positive_packages}`, "패키지"], ["시도당 평균", signed(sweep.performance.mean_queue_net_bps_per_attempt, 2), "bps"]],
        decision: "현재 verdict를 ‘방법 수정 확인 · 수익성 보류’로 유지한다.",
        next: "3조건이 아예 OOS에 오르지 못한 선택 불균형을 분리한다.",
        links: [["전체 Atlas 결과", "prior-day-atlas-sweep-results.html"]],
      },
      {
        step: "05", anchor: "arity-comparison", label: "비교 설계", title: "기존 3조건·4조건 비교가 성립하지 않은 이유",
        changed: "기존 결과를 4조건 우위로 해석하지 않고, 조건 수별 동일 Top-K를 주는 새 비교 계약을 설계",
        visual: arityVisual(sweep),
        detail: ["기존 전역 상위 30개 방식에서 4조건이 validation과 OOS 자리를 모두 차지해 3조건은 OOS 패키지 0개였다.", "새 비교는 pooled 고정·종목별 고정·종목별 전일 세 방식 각각에서 3조건 30개와 4조건 30개를 따로 남긴 뒤 패키지를 봉인한다."],
        finding: "현재 데이터가 말하는 것은 ‘4조건이 더 좋다’가 아니라 ‘4조건에 더 많은 검증 기회가 배정됐다’이다.",
        metrics: [["3조건 OOS", fmt(sweep.arity.oos_packages["3"]), "개"], ["4조건 OOS", fmt(sweep.arity.oos_packages["4"]), "개"], ["새 arity별 K", fmt(sweep.next_experiment.equal_top_k), "개"]],
        decision: "3조건·4조건 성능 판단을 보류하고 3×2 공정 비교 결과만 사용한다.",
        next: "조건 수 비교와 별개로, 전체 체결의 손실 경로를 하나씩 펼쳐 진입 실패 유형을 찾는다.",
      },
      {
        step: "06", anchor: "loss-paths", label: "거래 장부", title: "13,718개 체결을 가격 경로로 다시 분류",
        changed: "최종 손익만 보지 않고, 실제 queue 체결부터 저장 청산과 청산 뒤 진단 꼬리까지 BID·ASK 경로를 관찰",
        visual: pricePathsVisual(feature, agent),
        detail: ["B는 저장 queue net이 음수이면서, 체결부터 청산 뒤 120 이벤트 tick까지 최고 BID가 진입보다 낮았던 거래다. 청산 뒤 구간은 늦게 팔았다는 가정이 아니라 회복 가능성 진단이다.", "같은 원시 신호가 여러 패키지와 겹치는 OOS 창에서 반복될 수 있으므로 카드 13,718개는 독립 거래 13,718개와 같지 않다."],
        finding: "손실 7,349건 중 1,019건은 청산을 조금 바꾸는 문제보다 애초 진입 뒤 BID 회복이 없었던 B 유형이었다.",
        metrics: [["B 손실", fmt(groups.negative_peak_loss), "건"], ["나머지 손실", fmt(groups.other_loss), "건"], ["수익 거래", fmt(groups.profit), "건"]],
        decision: "추가 진입 feature 후보는 전체 손실과 B 손실을 구분해 찾고, B의 post-exit 구간은 손익에 넣지 않는다.",
        next: "진입 시점 feature 차이가 전체 손실·패키지·원신호 중복 제거 후에도 남는지 확인한다.",
        links: [["전체 가격 경로 카드", "prior-day-atlas-trade-ledger.html#trade-paths"]],
      },
      {
        step: "07", anchor: "cluster-features", label: "feature 분석", title: "전체에서 작았던 차이를 종목군 안에서 재검사",
        changed: "동결 패키지×종목 백분위 정규화는 유지하고, 전체 손실 비교·패키지 방향 투표·원신호 중복 제거 뒤 종목군을 분리",
        visual: clusterFeatureVisual(cluster),
        detail: ["54개 패키지의 13,718개 체결 관측은 4,818개 원시 신호로 줄어든다. 패키지마다 손익 방향이 섞인 7개 원신호는 consensus 비교에서 제외했다.", "signed_aggr_flow_20은 세 군 모두 B 손실에서 수익보다 낮았고, 원신호 중복 제거 전체 손실 비교에서도 같은 방향이 남았다. mid_return_20t는 B 비교는 반복됐지만 MK04 전체 손실에서 방향이 뒤집혀 B 특화 단서로 남겼다."],
        finding: "모든 종목군에 하나의 feature를 강제하는 가설과, 각 군의 분포에서 따로 고른 조건을 비교할 근거가 생겼다.",
        metrics: [["패키지 관측", fmt(followup.scope.packages), "개"], ["원시 신호", fmt(followup.step3_deduplicated_consensus_signals.raw_signal_keys), "개"], ["중복 행 제거", fmt(followup.step3_deduplicated_consensus_signals.removed_algorithm_trade_rows), "행"]],
        decision: "공통 guard는 signed flow q50으로, 종목군별 guard는 기존 entry에 없고 네 대조 방향이 일치한 feature로 결과 전에 고정한다.",
        next: "선택된 조건을 54개 패키지 전부에 적용해 baseline과 같은 날짜에서 재생한다.",
        links: [["종목군별 feature 상세", "prior-day-atlas-trade-ledger.html#cluster-feature-analysis"]],
      },
      {
        step: "08", anchor: "followups", label: "후속 실험", title: "공통 조건과 종목군별 조건을 동시에 검증",
        changed: "feature 관측 뒤 조건·방향·q50을 먼저 봉인 · 실행 중 중간 결과로 조건을 바꾸지 않음",
        visual: guardVisual(progress, clusterProgress),
        detail: ["공통 arm은 세 군 모두 raw:signed_aggr_flow_20 > q50을 추가한다. 종목군 arm은 MK01 maker_buy_fill_pressure < q50, MK04 vamp_bbo < q50, MK06 signed_aggr_flow_20 > q50을 사용한다.", "두 실험 모두 2026-04-20~24를 재생하지만 이 기간은 다른 분석에서 이미 노출됐다. 따라서 독립 확인이 아니라 고정 조건의 비교 재생이다."],
        finding: "현재 숫자는 일부 패키지의 부분 합계다. 완료 패키지 수가 다르고 결과가 계속 변하므로 개선·악화 결론은 54개 완료 뒤에만 낸다.",
        metrics: [["공통 guard", `${flow.completed_algorithms}/${flow.total_algorithms}`, "완료"], ["종목군 guard", `${clusterProgress.completed_algorithms}/${clusterProgress.total_algorithms}`, "완료"], ["OOS", "2026-04-20~24", ""]],
        decision: "조건을 다시 고르지 않고 54개 패키지를 끝까지 실행한다. 완료 후 공통·baseline-only·guard-only 거래를 함께 분해한다.",
        next: "feature 실험과 별개로 세 백분위 방식 × 두 조건 수의 공정 비교 패키지를 준비한다.",
        links: [["공통 guard 최종 결과", "prior-day-atlas-flow-guard-results.html"], ["종목군 guard 진행률", "prior-day-atlas-cluster-guard-backtest.html"], ["종목군 guard 최종 결과", "prior-day-atlas-cluster-guard-results.html"]],
      },
      {
        step: "09", anchor: "fair-comparison", label: "현재 검증", title: "백분위 방식 × 조건 수 공정 비교와 현재 결론",
        changed: "동일 종목·날짜·진입 문법·청산·queue 모델 · arity별 Top-K 30 · 패키지 봉인 뒤 OOS 한 번",
        visual: fairComparisonVisual(progress),
        detail: ["준비 단계는 3개 정책×3개 종목군의 후보 채굴 9 job이다. 각 정책 안에서 3조건·4조건 후보를 별도로 평가하고 정확히 같은 K를 봉인한다.", "비교 OOS 2026-04-13~17은 기존 Atlas에서 이미 노출됐으므로 새로운 독립 확증이라고 부르지 않는다. OOS 결과로 패키지나 조건을 재선택하지 않는 비교 계약만 지킨다."],
        finding: "지금 확정된 것은 인과적인 참조일 계약과 음성 결과 보존이다. 전일 Q의 수익 우위, 3조건·4조건 우위, feature guard 개선은 모두 실행 완료 전 보류다.",
        metrics: [["준비 job", `${threshold.completed_jobs}/${threshold.total_jobs}`, "완료"], ["arity별 Top-K", fmt(threshold.top_k_per_arity), "개"], ["OOS 개봉", threshold.sealed_dates_consumed ? "열림" : "아직 안 엶", ""]],
        decision: "공정 비교와 두 guard 실험이 완료될 때까지 현재 기본값은 종목별 전일 Q, 추가 guard 없음으로 유지한다.",
        next: "완료 뒤 방법×arity×종목군별 시도·체결·손익·안정성을 같은 표에서 판정하고, 이후 미사용 기간은 별도 lock-box로 남긴다.",
        links: [["백분위 × 3·4조건 최종 비교", "prior-day-threshold-arity-comparison.html"]],
      },
    ];
    $("#journeyList").innerHTML = steps.map(journeyCard).join("");
  }

  function renderLedger(progress) {
    const links = [
      ["Atlas 종합 결과", "prior-day-atlas-sweep-results.html"],
      ["전체 거래·feature 장부", "prior-day-atlas-trade-ledger.html"],
      ["종목군별 조건 백테스트", "prior-day-atlas-cluster-guard-backtest.html"],
      ["공통 flow guard 최종 비교", "prior-day-atlas-flow-guard-results.html"],
      ["종목군 guard 최종 비교", "prior-day-atlas-cluster-guard-results.html"],
      ["백분위 × 3·4조건 공정 비교", "prior-day-threshold-arity-comparison.html"],
      ["고정 14개 전일 Q 재평가", "prior-day-percentile-retest.html"],
      ["B 포함 전체 가격 경로", "prior-day-atlas-trade-ledger.html#trade-paths"],
    ];
    $("#linkGrid").innerHTML = links.map(([label, href]) => `<a href="${href}"><span>${label}</span><b>페이지 열기 ↗</b></a>`).join("");
    const sources = {
      sweep: "iterations/profile_sweep_atlas_mk01_mk04_mk06_prior_day_5d5d_20260731",
      sweep_summary: "docs/project_portal_mockups/hybrid_site/prior-day-atlas-sweep-results.json",
      trade_ledger: "docs/project_portal_mockups/hybrid_site/prior-day-atlas-all-trades.json",
      feature_analysis: "docs/project_portal_mockups/hybrid_site/prior-day-atlas-feature-analysis.json",
      feature_followup: "docs/project_portal_mockups/hybrid_site/prior-day-atlas-feature-followup.json",
      cluster_features: "docs/project_portal_mockups/hybrid_site/prior-day-atlas-cluster-feature-analysis.json",
      fair_comparison: "iterations/threshold_arity_comparison_mk01_mk04_mk06_5d5d_20260803",
      global_guard: "iterations/prior_day_atlas_flow_guard_oos_20260420_20260424",
      cluster_guard: "iterations/prior_day_atlas_cluster_guard_oos_20260420_20260424",
    };
    $("#sourceList").innerHTML = Object.entries(sources).map(([key, path]) => `<code>${key} · ${path}</code>`).join("");
    $("#generatedAt").textContent = `progress snapshot ${new Date(progress.generated_at).toISOString()}`;
  }

  async function init() {
    try {
      const [sweep, feature, followup, cluster, agent, progress, liveCluster] = await Promise.all([
        fetchJson(body.dataset.sweep),
        fetchJson(body.dataset.feature),
        fetchJson(body.dataset.followup),
        fetchJson(body.dataset.cluster),
        fetchJson(body.dataset.agent),
        fetchJson(body.dataset.progress),
        fetchJson(body.dataset.clusterProgress, true).catch(() => null),
      ]);
      renderAlgorithmContext(sweep);
      renderJourney({ sweep, feature, followup, cluster, agent, progress, liveCluster });
      renderLedger(progress);
      document.documentElement.dataset.ready = "true";
    } catch (error) {
      console.error(error);
      $(".report").insertAdjacentHTML("afterbegin", `<div class="error">연구 흐름 데이터를 불러오지 못했습니다: ${esc(error.message)}</div>`);
    }
  }

  init();
})();
