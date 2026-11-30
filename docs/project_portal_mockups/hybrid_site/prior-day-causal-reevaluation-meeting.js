(() => {
  "use strict";

  const DATA_URL = "prior-day-causal-reevaluation-meeting.json?v=20260803-v9";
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
  const signed = (value, digits = 1) => {
    const n = Number(value || 0);
    return `${n > 0 ? "+" : n < 0 ? "−" : ""}${fmt(Math.abs(n), digits)}`;
  };
  const pct = (value, digits = 1) => `${fmt(Number(value) * 100, digits)}%`;
  const tone = (value) => Number(value) >= 0 ? "positive" : "negative";

  function dataVisual(title, subtitle, content, className = "") {
    return `<section class="data-visual ${esc(className)}"><header><div><span>DATA VISUAL</span><h4>${esc(title)}</h4></div><p>${esc(subtitle)}</p></header>${content}</section>`;
  }

  function linksHtml(rows) {
    return rows.map((row) => `<a href="${esc(row.href)}">${esc(row.title)} ↗</a>`).join("");
  }

  function journeyCard(row) {
    const metrics = row.metrics.map(([label, value, unit, cls = ""]) => `<div><span>${esc(label)}</span><strong class="${esc(cls)}">${esc(value)}</strong><small>${esc(unit)}</small></div>`).join("");
    return `<article class="journey-card" id="${esc(row.anchor)}"><div class="step-rail ${esc(row.rail || "")}"><span>${esc(row.step)}</span><i></i></div><div class="journey-body"><header><span>${esc(row.label)}</span><h3>${esc(row.title)}</h3></header><div class="change-axis"><b>이번 단계의 고정·변경</b><p>${esc(row.changed)}</p></div>${row.visual}<div class="detail-copy">${row.detail.map((text) => `<p>${esc(text)}</p>`).join("")}</div><div class="result-box"><b>관찰 · 해석</b><p class="finding">${esc(row.finding)}</p><div class="mini-metrics">${metrics}</div></div><aside class="decision-box"><b>결정</b><p>${esc(row.decision)}</p></aside>${row.next ? `<aside class="next-step"><b>다음</b><span>${esc(row.next)}</span></aside>` : ""}${row.links?.length ? `<div class="card-links">${linksHtml(row.links)}</div>` : ""}</div></article>`;
  }

  function renderHero(data) {
    $("#heroEyebrow").textContent = data.hero.eyebrow;
    $("#heroTitle").textContent = data.hero.title.replaceAll("\n", " ");
    $("#heroSummary").textContent = data.hero.summary;
    $("#heroDecision").textContent = data.hero.decision;
    const h = data.phase1.headline;
    const f = data.phase2.funnel;
    const s = data.phase3.scope;
    $("#heroMetrics").innerHTML = [
      ["기존 알고리즘 생존", `${h.retained_profitable} / ${h.source_profitable}`, "전일 Q에서도 양수"],
      ["재탐색 OOS 양수", `${f.positive_packages} / ${f.packages}`, `${f.no_promotion_runs}/${f.runs} run 후보 없음`],
      ["분석한 체결 관측", fmt(s.algorithm_trade_rows), `${fmt(s.distinct_raw_signals)}개 원시 신호`],
      ["BID 미회복 손실 B", fmt(s.adverse_b_rows), `전체 손실 ${fmt(s.loss_rows)}건 중`],
    ].map(([label, value, note]) => `<article><span>${esc(label)}</span><strong>${esc(value)}</strong><small>${esc(note)}</small></article>`).join("");
  }

  function renderOverview(data) {
    const origin = data.meeting_origin;
    const topics = origin.topics.map((topic) => `<article><b>${esc(topic.visual)}</b><div><strong>${esc(topic.title)}</strong><p>${esc(topic.body)}</p></div></article>`).join("");
    $("#meetingOrigin").innerHTML = `<section class="meeting-topics"><header><span>PREVIOUS MEETING</span><h3>${esc(origin.source_label)}</h3></header><div>${topics}</div></section><div class="origin-transition"><span>논의에서 발견</span><i>→</i></div><article class="origin-card danger"><span>핵심 문제</span><h3>오늘의 Q가 뒤 날짜를 볼 수 있음</h3><div class="origin-diagram"><b>d</b><i>전체 train Q</i><b>d+1</b><b>d+2</b></div><p>${esc(origin.problem)}</p></article><div class="origin-transition"><span>규칙 교체</span><i>→</i></div><article class="origin-card fixed"><span>채택한 규칙</span><h3>종목별 최신 유효 과거일 Q</h3><div class="origin-diagram"><b>d′</b><i>종목별 Q</i><em>→</em><b>d</b><small>d′ &lt; d</small></div><p>${esc(origin.repair)}</p></article>`;
    const h = data.phase1.headline, f = data.phase2.funnel, s = data.phase3.scope;
    const diagrams = [
      `<div class="research-mini-flow"><b>${h.source_profitable}</b><i>→</i><b>${h.retained_profitable}</b><small>기존 양수 → 전일 Q 양수</small></div>`,
      `<div class="research-mini-flow long"><b>${f.runs} run</b><i>→</i><b>${f.oos_runs} OOS</b><i>→</i><b>${f.packages} pkg</b><i>→</i><b>${f.positive_packages}+</b></div>`,
      `<div class="research-mini-flow long"><b>${s.packages} pkg</b><i>→</i><b>${fmt(s.algorithm_trade_rows)} trades</b><i>→</i><b>feature</b><i>→</i><b>guard</b></div>`,
    ];
    $("#researchMap").innerHTML = data.research_flow.map((row, index) => `<a href="${esc(row.href.replace("phase-", "experiment-"))}" class="research-map-card experiment-${index + 1}"><header><span>${esc(row.number)}</span><b>${esc(row.tag)}</b></header><h3>${esc(row.title)}</h3><p>${esc(row.question)}</p>${diagrams[index]}<strong>${esc(row.answer)}</strong></a>`).join("");
  }

  function phase1Visual(row) {
    const h = row.headline;
    const maxNet = Math.max(Math.abs(h.old_sum_queue_net_bps), Math.abs(h.new_sum_queue_net_bps));
    const methods = `<div class="method-compare two"><article class="method-card"><span>기존 결과</span><b>과거 알고리즘 14개 고정</b><div class="method-diagram"><span>진입식·청산</span><i>+</i><b>기존 Q 경로</b></div><p>기존 평가에서 양수였던 패키지를 다시 고르지 않고 그대로 사용했습니다.</p><small>후보 재선정 없음</small></article><article class="method-card current"><span>재검사</span><b>종목별 최신 유효 과거일 Q</b><div class="method-diagram"><span>d−1</span><i>→</i><b>d 거래</b></div><p>같은 q 조건도 종목별 직전 유효일의 실제 임계값으로 다시 발화합니다.</p><small>당일·미래 참조 금지</small></article></div>`;
    const bridge = `<div class="retest-bridge"><div><span>이전 평가</span><strong>${h.source_profitable}개 양수</strong><small class="positive">${signed(h.old_sum_queue_net_bps, 0)} bps</small></div><i>→</i><div><span>전일 Q 재생</span><strong>${h.retained_profitable}개 유지</strong><small class="negative">${signed(h.new_sum_queue_net_bps, 0)} bps</small></div></div>`;
    const bars = `<div class="retest-net-bars"><div><span>기존 net</span><i><em class="positive-bar" style="width:${Math.abs(h.old_sum_queue_net_bps) / maxNet * 100}%"></em></i><b class="positive">${signed(h.old_sum_queue_net_bps, 0)}</b></div><div><span>전일 Q net</span><i><em class="negative-bar" style="width:${Math.abs(h.new_sum_queue_net_bps) / maxNet * 100}%"></em></i><b class="negative">${signed(h.new_sum_queue_net_bps, 0)}</b></div></div>`;
    return dataVisual("고정 알고리즘에 Q 기준만 다시 적용", "후보를 새로 찾는 실험이 아니라, 이전 양수 알고리즘의 현재 인과 규칙 내구성을 확인한 단계입니다.", `${methods}${bridge}${bars}`);
  }

  function windowMap(row) {
    const clusters = row.contract.clusters;
    const windows = Array.from({ length: row.contract.windows }, (_, index) => index);
    const lookup = new Map(row.window_rows.map((item) => [`${item.cluster}:${item.window}`, item]));
    let html = `<div class="window-cell head"></div>${windows.map((window) => `<div class="window-cell head">W${window}</div>`).join("")}`;
    clusters.forEach((cluster) => {
      html += `<div class="window-cell label">${esc(cluster)}</div>`;
      windows.forEach((window) => {
        const item = lookup.get(`${cluster}:${window}`);
        const cls = item.state === "positive" ? "positive" : item.state === "non_positive" ? "non-positive" : "empty";
        const text = item.state === "positive" ? `+${item.positive_count}/${item.package_count}` : item.state === "non_positive" ? `−${item.package_count}` : "없음";
        html += `<div class="window-cell ${cls}" title="${esc(item.reason)}">${text}</div>`;
      });
    });
    return html;
  }

  function representativePackages(row) {
    const selected = new Map();
    [...row.positive_packages]
      .sort((a, b) => Number(b.sum_queue_net_bps) - Number(a.sum_queue_net_bps))
      .forEach((item) => { if (!selected.has(item.behavior_group)) selected.set(item.behavior_group, item); });
    return [...selected.values()];
  }

  function phase2Visual(row) {
    const f = row.funnel, p = row.performance, audit = row.audit;
    const steps = [
      ["계획 run", f.runs, "3군 × 8창", ""], ["후보 없음", f.no_promotion_runs, "음성 결과 보존", "negative"], ["OOS run", f.oos_runs, "validation 통과", ""], ["동결 패키지", f.packages, `${f.positive_packages} 양수 · ${f.non_positive_packages} 비양수`, ""],
    ].map(([label, value, note, cls]) => `<article class="${cls}"><span>${label}</span><strong>${fmt(value)}</strong><small>${note}</small></article>`).join("");
    const auditCells = [
      ["발굴 참조 기록", fmt(audit.discovery_recorded_references), "same/future 0"], ["OOS 해결", `${fmt(audit.oos_resolved)} / ${fmt(audit.oos_slots)}`, pct(audit.oos_coverage)], ["OOS 미해결", fmt(audit.oos_missing), "거래 생략"], ["OOS same/future", fmt(audit.oos_same_or_future), "누수 없음"],
    ].map(([label, value, note]) => `<div><span>${label}</span><strong>${value}</strong><small>${note}</small></div>`).join("");
    const reps = representativePackages(row).map((item) => `<article class="representative-card"><header><span>${esc(item.cluster)} · W${item.window}</span><b>${esc(item.behavior_group)}</b></header><div class="condition-list">${item.formula.split(" AND ").map((condition) => `<code>${esc(condition.replaceAll("_", " "))}</code>`).join("")}</div><div class="representative-stats"><div><span>시도</span><b>${fmt(item.attempts)}</b></div><div><span>체결</span><b>${fmt(item.fills)}</b></div><div><span>net</span><b class="positive">${signed(item.sum_queue_net_bps, 1)}</b></div></div></article>`).join("");
    return `${dataVisual("전일 Q 프레임워크의 24 run funnel", `전체 ${fmt(p.attempts)}회 시도 · ${fmt(p.fills)}회 체결 · 합계 ${signed(p.sum_queue_net_bps, 0)} bps`, `<div class="atlas-funnel">${steps}</div><div class="audit-strip">${auditCells}</div><div class="window-map">${windowMap(row)}</div>`)}${dataVisual("양수 4개를 대표 행동 3개로 정리", "동일 거래 결과를 공유한 MK04 두 조건식은 독립 성공 두 번이 아니라 하나의 행동으로 묶었습니다.", `<div class="representative-grid meeting-representatives">${reps}</div>`)}`;
  }

  function pricePathSvg(path) {
    const points = path.checkpoints || [];
    if (!points.length) return "";
    const width = 520, height = 176, left = 42, right = 12, top = 15, bottom = 28;
    const xs = points.map((point) => Number(point.seconds_from_fill));
    const ys = points.flatMap((point) => [Number(point.bid_bps), Number(point.ask_bps), 0]);
    const minX = Math.min(...xs), maxX = Math.max(...xs, 1);
    let minY = Math.min(...ys), maxY = Math.max(...ys);
    const pad = Math.max(1, (maxY - minY) * .08); minY -= pad; maxY += pad;
    const x = (value) => left + (Number(value) - minX) / Math.max(1, maxX - minX) * (width - left - right);
    const y = (value) => top + (maxY - Number(value)) / Math.max(1, maxY - minY) * (height - top - bottom);
    const curve = (key) => points.map((point, index) => `${index ? "L" : "M"}${x(point.seconds_from_fill).toFixed(2)},${y(point[key]).toFixed(2)}`).join(" ");
    const exitX = x(Math.min(Number(path.exit_seconds), maxX));
    return `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="${esc(path.label)} BID ASK 경로"><rect x="${exitX}" y="${top}" width="${Math.max(0, width - right - exitX)}" height="${height - top - bottom}" class="diagnostic-zone"/><line x1="${left}" x2="${width-right}" y1="${y(0)}" y2="${y(0)}" class="zero-line"/><line x1="${exitX}" x2="${exitX}" y1="${top}" y2="${height-bottom}" class="exit-line"/><path d="${curve("ask_bps")}" class="ask-path"/><path d="${curve("bid_bps")}" class="bid-path"/><text x="${left}" y="${top+4}" class="axis-label">${signed(maxY,0)}</text><text x="${left}" y="${height-bottom}" class="axis-label">${signed(minY,0)}</text><text x="${left}" y="${height-8}" class="axis-label">체결 0s</text><text x="${Math.min(exitX+4,width-42)}" y="${top+20}" class="event-label exit">청산</text><text x="${width-right-28}" y="${height-8}" class="axis-label">${fmt(path.diagnostic_seconds)}s</text></svg>`;
  }

  function phase3aVisual(row) {
    const s = row.scope;
    const cohort = `<div class="cohort-stack"><article><span>수익 거래</span><strong class="positive">${fmt(s.profit_rows)}</strong><i><em class="profit" style="width:${s.profit_rows/s.algorithm_trade_rows*100}%"></em></i></article><article><span>나머지 손실</span><strong class="negative">${fmt(s.loss_rows-s.adverse_b_rows)}</strong><i><em class="loss" style="width:${(s.loss_rows-s.adverse_b_rows)/s.algorithm_trade_rows*100}%"></em></i></article><article><span>BID 미회복 손실 B</span><strong class="negative">${fmt(s.adverse_b_rows)}</strong><i><em class="adverse" style="width:${s.adverse_b_rows/s.loss_rows*100}%"></em></i><small>전체 손실의 ${pct(s.adverse_b_rows/s.loss_rows)}</small></article></div>`;
    const charts = row.price_paths.map((path) => `<article class="path-chart atlas-path"><div><b>${esc(path.label)}</b><small>${esc(path.symbol)} · ${esc(path.date)} · ${signed(path.net_bps,1)} bps</small></div>${pricePathSvg(path)}</article>`).join("");
    return dataVisual("13,718개 체결을 가격 경로로 다시 분류", `B는 ${row.adverse_b_definition}입니다.`, `${cohort}<div class="visual-legend"><span><i style="background:#175cd3"></i>BID</span><span><i style="background:#f79009"></i>ASK</span><span><i style="background:#fef3f2"></i>청산 뒤 진단 꼬리</span></div><div class="path-grid">${charts}</div>`);
  }

  function phase3bVisual(row) {
    const maxAbs = Math.max(...row.feature_rows.flatMap((item) => [Math.abs(Number(item.all_trade_delta_pp || 0)), Math.abs(Number(item.deduplicated_delta_pp || 0))]));
    const featureRows = row.feature_rows.map((item) => {
      const value = Number(item.deduplicated_delta_pp ?? item.all_trade_delta_pp);
      const width = Math.abs(value) / maxAbs * 50;
      const left = value < 0 ? 50 - width : 50;
      return `<article><code>${esc(item.feature.replace("raw:",""))}</code><div class="feature-diverging"><i></i><em class="${value < 0 ? "left" : "right"}" style="left:${left}%;width:${width}%"></em></div><strong class="${tone(value)}">${signed(value,1)}pp</strong><small>패키지 방향 ${item.direction_consistency == null ? "—" : pct(item.direction_consistency)}</small></article>`;
    }).join("");
    const clusterRows = Object.entries(row.cluster_selections).map(([cluster,item]) => `<article><b>${esc(cluster)}</b><div><code>${esc(item.feature)}</code><strong>${esc(item.operator)} 전일 q50</strong></div><span>방향 일치 ${pct(item.direction_consistency)}</span><small>최소 효과 ${fmt(item.minimum_absolute_effect_pp,1)}pp</small></article>`).join("");
    return dataVisual("손실 − 수익 진입 feature 중앙값 차이", "0에서 멀수록 두 집단의 차이는 크지만, 관찰된 차이가 곧 OOS 개선을 뜻하지는 않습니다.", `<div class="feature-analysis-layout"><div class="feature-delta-chart"><header><span>feature</span><b>손실이 낮음</b><b>0</b><b>손실이 높음</b></header>${featureRows}</div><div class="cluster-selection"><header><span>종목군별 고정 후보</span><h5>기존 진입식에 없던 feature</h5></header>${clusterRows}</div></div>`);
  }

  function guardCard(guard) {
    const base = guard.baseline, changed = guard.guard, delta = guard.delta, tradeoff = guard.tradeoff;
    const maxAttempts = Math.max(base.attempts, changed.attempts);
    return `<article class="paired-guard-card"><header><div><span>${esc(guard.label)}</span><h5>${esc(guard.key === "global" ? "signed_aggr_flow_20 > 전일 q50" : "MK01·MK04·MK06별 feature >/< 전일 q50")}</h5></div><b>시도 ${pct(guard.attempt_retention)} 잔존</b></header><div class="guard-arm"><span>BASELINE</span><i><em style="width:${base.attempts/maxAttempts*100}%"></em></i><strong>${fmt(base.attempts)}회</strong><b class="negative">${signed(base.sum_queue_net_bps,0)} bps</b><small>양수 ${base.positive_packages}</small></div><div class="guard-arm changed"><span>GUARD</span><i><em style="width:${changed.attempts/maxAttempts*100}%"></em></i><strong>${fmt(changed.attempts)}회</strong><b class="negative">${signed(changed.sum_queue_net_bps,0)} bps</b><small>양수 ${changed.positive_packages}</small></div><div class="guard-tradeoff"><div><span>회피 손실</span><b class="positive">${signed(tradeoff.avoided_loss_bps,0)}</b></div><div><span>포기 수익</span><b class="negative">${signed(-tradeoff.sacrificed_profit_bps,0)}</b></div><div><span>총 net 변화</span><b class="positive">${signed(delta.sum_queue_net_bps,0)}</b></div><div><span>시도당 변화</span><b class="negative">${signed(delta.mean_queue_net_bps_per_attempt,3)}</b></div></div></article>`;
  }

  function phase3cVisual(row) {
    return dataVisual("고정한 추가 진입조건을 다음 5일 블록에 재생", "청산·실행은 유지했습니다. 총손실 감소와 함께 사라진 시도·수익 패키지·시도당 손익을 같이 표시합니다.", `<div class="paired-guard-grid">${row.guards.map(guardCard).join("")}</div>`);
  }

  function renderJourney(data) {
    const p1 = data.phase1, p2 = data.phase2, p3 = data.phase3;
    const h = p1.headline, f = p2.funnel, perf = p2.performance, s = p3.scope;
    const steps = [
      {
        step:"01", anchor:"experiment-1", label:"본 실험 1 · 기존 알고리즘 재검사", title:"예전 양수 알고리즘 14개를 전일 Q로 다시 재생",
        changed:p1.changed, visual:phase1Visual(p1),
        detail:[p1.interpretation[0].body,p1.interpretation[1].body,p1.interpretation[2].body],
        finding:"기존 수익군의 양수 유지는 1/14에 그쳤습니다. 다만 원본의 옛 Q 정책 metadata가 완전하지 않아 차이를 Q 변경 하나의 인과효과로 단정하지 않습니다.",
        metrics:[["기존 양수",fmt(h.source_profitable),"개"],["전일 Q 양수",fmt(h.retained_profitable),"개"],["net 변화",signed(h.pnl_delta_bps,0),"bps","negative"]],
        decision:"기존 알고리즘의 내구성은 확인되지 않았습니다. 새 전일 Q 규칙 아래에서 후보를 처음부터 다시 발굴합니다.",
        next:"전일 Q를 discovery·validation·OOS 전 구간에 적용해 프레임워크 전체를 재실행합니다.", links:p1.links,
      },
      {
        step:"02", anchor:"experiment-2", label:"본 실험 2 · 프레임워크 재탐색", title:"전일 Q 기반으로 3개 종목군 × 8개 window를 처음부터 재탐색",
        changed:"기존 진입·청산 문법과 실행 모델은 유지 · discovery와 OOS의 Q 참조만 prior_valid_day_per_symbol.v1로 통일",
        visual:phase2Visual(p2),
        detail:[`24개 run 중 ${f.no_promotion_runs}개는 validation에서 승격 후보가 없었습니다. 이는 실패가 아니라 남길 알고리즘이 없었다는 음성 결과입니다.`,`OOS로 간 ${f.oos_runs}개 run의 ${f.packages}개 패키지는 ${fmt(perf.attempts)}회 시도해 ${fmt(perf.fills)}회 체결됐고, 전체 queue net과 시도당 net은 모두 음수였습니다.`,`최종 54개는 모두 4조건이었지만 이 사실만으로 4조건 우위라고 해석하지 않습니다.`],
        finding:"참조일 감사에서는 discovery와 OOS 모두 same/future 0건이었지만, 방법 수정이 수익 알고리즘 발견으로 이어지지는 않았습니다.",
        metrics:[["후보 없음",`${f.no_promotion_runs}/${f.runs}`,"run"],["OOS 양수",`${f.positive_packages}/${f.packages}`,"패키지"],["시도당 net",signed(perf.mean_queue_net_bps_per_attempt,3),"bps","negative"]],
        decision:"전일 Q를 인과 기준으로 유지하되 현재 후보를 전략으로 채택하지 않습니다. 다음으로 54개 후보의 실제 체결 경로를 진단합니다.",
        next:"최종 손익만 보지 않고 queue 체결부터 저장 청산과 청산 뒤 진단 꼬리까지 BID·ASK를 펼칩니다.", links:p2.links,
      },
      {
        step:"3A", anchor:"experiment-3a", label:"본 실험 3-A · 가격 경로 장부", title:"54개 후보의 13,718개 체결을 손실 유형별로 다시 분류",
        rail:"phase-three", changed:"알고리즘과 저장 손익은 그대로 유지 · 각 체결에 BID·ASK 경로와 청산 뒤 120 event-row 진단 꼬리를 부착",
        visual:phase3aVisual(p3),
        detail:[`13,718개는 ${fmt(s.distinct_raw_signals)}개 원시 신호가 겹치는 패키지와 window에서 반복된 알고리즘 관측 행입니다. 독립 거래 수나 포트폴리오 거래 수와 같지 않습니다.`,`B는 청산을 늦췄다면 수익이었다는 가정이 아닙니다. post-exit 구간은 손익에 넣지 않고, 진입 뒤 회복 가능성이 애초에 있었는지를 분류하는 진단에만 사용합니다.`],
        finding:`전체 손실 ${fmt(s.loss_rows)}건 중 ${fmt(s.adverse_b_rows)}건은 진입 뒤 최고 BID조차 신호 시 게시 BID를 회복하지 못한 B 유형이었습니다.`,
        metrics:[["수익 관측",fmt(s.profit_rows),"행"],["전체 손실",fmt(s.loss_rows),"행"],["B 손실",fmt(s.adverse_b_rows),"행","negative"]],
        decision:"B를 결과 집단으로만 사용해 feature 차이를 탐색합니다. B 여부 자체는 진입 시점에 알 수 없으므로 진입조건으로 사용하지 않습니다.",
        next:"수익·일반 손실·B 손실의 진입 feature를 비교하고 중복 원시 신호와 종목군 편향을 다시 점검합니다.", links:[p3.links[0]],
      },
      {
        step:"3B", anchor:"experiment-3b", label:"본 실험 3-B · 진입 feature 분석", title:"손익 차이가 반복되는 feature와 종목군별 후보를 선별",
        rail:"phase-three", changed:"22개 feature를 종목별 백분위로 정규화 · 전체 손실 비교, 패키지 방향 투표, 원시 신호 중복 제거, 종목군 분리를 순서대로 적용",
        visual:phase3bVisual(p3),
        detail:[`${fmt(p3.dedup_scope.raw_signal_keys)}개 원시 신호 중 결과가 패키지마다 섞인 ${fmt(p3.dedup_scope.mixed_outcome_signals_excluded)}개는 임의로 손익 label을 주지 않고 제외했습니다. 패키지 반복 관측 ${fmt(p3.dedup_scope.removed_algorithm_trade_rows)}행을 제거했습니다.`,`전체 공통 후보로 signed_aggr_flow_20을, 종목군별 후보로 MK01 maker_buy_fill_pressure, MK04 vamp_bbo, MK06 signed_aggr_flow_20을 고정했습니다. 모두 q50과 방향을 다음 블록 결과를 보기 전에 정했습니다.`],
        finding:"일부 feature 차이는 반복됐지만, 이는 설명적 분리입니다. 실제 개선 여부는 동일 패키지에 조건을 추가한 재생 결과로만 판정합니다.",
        metrics:[["분석 feature",fmt(s.features),"개"],["원시 신호",fmt(p3.dedup_scope.raw_signal_keys),"개"],["중복 행 제거",fmt(p3.dedup_scope.removed_algorithm_trade_rows),"행"]],
        decision:"전역 조건 하나와 종목군별 조건 세 개를 사전에 고정하고, 청산과 실행을 바꾸지 않은 비교 재생으로 넘깁니다.",
        next:"동일 54개 패키지에 추가 진입조건만 적용해 제거된 손실과 포기한 수익을 함께 계산합니다.", links:[p3.links[1]],
      },
      {
        step:"3C", anchor:"experiment-3c", label:"본 실험 3-C · 진입조건 개선 재생", title:"공통 조건과 종목군별 조건이 실제 OOS 손익을 개선하는지 비교",
        rail:"phase-three", changed:"동일 54개 패키지·2026-04-20~24·동일 청산·동일 snapshot-queue 실행 · 진입조건 하나만 추가",
        visual:phase3cVisual(p3),
        detail:["공통 flow 조건은 시도의 62.9%, 종목군별 조건은 54.5%만 남겼습니다. 두 경우 모두 총손실 절댓값은 줄었습니다.","그러나 시도당 net은 두 실험 모두 악화됐고, 양수 패키지는 공통 조건 19→14, 종목군별 조건 19→13으로 감소했습니다.","2026-04-20~24는 feature 선택 이후의 다음 블록이지만 프로젝트 전체에서는 이미 노출된 날짜이므로 독립 확증으로 부르지 않습니다."],
        finding:"총손실 감소는 우수한 거래 선택보다 대량의 거래 제거로 설명됩니다. 수익 거래와 양수 패키지도 같이 제거돼 개선 조건을 채택할 근거가 되지 못했습니다.",
        metrics:[["공통 시도 잔존",pct(p3.guards[0].attempt_retention),""],["종목군 시도 잔존",pct(p3.guards[1].attempt_retention),""],["양수 패키지",`19→${p3.guards[1].guard.positive_packages}`,"종목군 guard","negative"]],
        decision:"추가 guard 채택을 보류합니다. 현재 결론은 ‘손실 제거 가능성은 있으나 기대값과 양수 후보 수는 개선되지 않음’입니다.",
        next:"새 미사용 OOS가 확보되기 전에는 이 조건을 다시 조정해 성과를 선택하지 않습니다.", links:[p3.links[2],p3.links[3]],
      },
    ];
    $("#journeyList").innerHTML = steps.map(journeyCard).join("");
  }

  function renderFeatureQAudit(data) {
    const row = data.feature_q_audit;
    const method = row.method;
    const classCopy = {
      relative: {
        title: "상대 상태 · Q 의미 있음",
        note: "매수·매도 균형이나 중간가격 대비 압력처럼 단위가 정규화된 값",
      },
      conditional: {
        title: "조건부 Q · 보정 필요",
        note: "거래량·잔량·틱 활동성과 시간대에 따라 기준 자체가 움직이는 값",
      },
      reencode: {
        title: "현재 Q 부적합 · 재표현",
        note: "절대 가격이거나 대부분 0인 이벤트라 순위형 Q가 메커니즘을 흐리는 값",
      },
    };
    const mechanismCards = row.mechanism_classes.map((item) => {
      const copy = classCopy[item.key];
      return `<article class="mechanism-class ${esc(item.key)}"><header><span>${fmt(item.count)} / 22</span><h3>${esc(copy.title)}</h3></header><p>${esc(copy.note)}</p><div>${item.features.map((feature) => `<code>${esc(feature)}</code>`).join("")}</div></article>`;
    }).join("");

    const byIdentity = new Map(row.features.map((item) => [item.identity, item]));
    const highlights = [
      "vamp_bbo",
      "obi_ex_bbo",
      "obi_10",
      "spread_bps",
      "spread_change_bps",
      "mid_return_20t_bps",
      "kyle_lambda_proxy",
      "microprice_dev_bps",
      "signed_aggr_flow_20",
      "ofi_depth_5",
    ].map((feature) => byIdentity.get(feature)).filter(Boolean);
    const diagnosticRows = highlights.map((item) => {
      const calibration = Number(item.calibration_abs_error_median);
      const collapse = Number(item.quantile_collapse_rate);
      return `<article class="q-diagnostic-row ${esc(item.mechanism_class)}"><code>${esc(item.identity)}</code><div class="q-diagnostic-bar"><i><em style="width:${Math.min(100, calibration / .4 * 100)}%"></em></i><b>${fmt(calibration * 100, 1)}pp</b></div><div class="q-diagnostic-bar collapse"><i><em style="width:${collapse * 100}%"></em></i><b>${pct(collapse, 0)}</b></div><small>${fmt(item.promoted_package_occurrences)} pkg</small></article>`;
    }).join("");

    const relationshipTitles = {
      exact_monotone_duplicate: "Q에서는 같은 조건",
      mechanical_interaction: "독립 feature가 아닌 결합식",
      absolute_level: "절대 가격과 상대 압력 분리",
    };
    const relationshipNotes = {
      exact_monotone_duplicate: "같은 q·같은 방향이면 진입 마스크도 사실상 같습니다.",
      mechanical_interaction: "조건 3개가 서로 다른 근거 3개라는 뜻은 아닙니다.",
      absolute_level: "날짜를 넘겨 비교하려면 중간가격 대비 값이 더 자연스럽습니다.",
    };
    const relationships = row.relationships.map((item, index) => `<article class="q-relation-card relation-${index + 1}"><span>${esc(relationshipTitles[item.kind])}</span><div>${item.features.map((feature, featureIndex) => `${featureIndex ? "<i>↔</i>" : ""}<code>${esc(feature)}</code>`).join("")}</div><strong>${esc(item.formula)}</strong><p>${esc(relationshipNotes[item.kind])}</p></article>`).join("");

    const packageAudit = row.package_audit;
    $("#qAuditRoot").innerHTML = `
      <div class="q-audit-thesis">
        <article><span>1 · 인과성 질문</span><h3>거래일보다 과거 자료만 봤는가?</h3><div><b>d′</b><i>Q</i><em>→</em><b>d</b></div><p>현재 전일 Q 규칙은 이 경계를 지킵니다.</p></article>
        <i>≠</i>
        <article class="suitability"><span>2 · 적합성 질문</span><h3>어제의 q80이 오늘도 높은 상태인가?</h3><div><b>전일 q80</b><i>분포 이동</i><em>→</em><b>오늘 q?</b></div><p>feature마다 별도로 확인해야 합니다.</p></article>
      </div>
      ${dataVisual("22개 후보를 메커니즘별 Q 정책으로 분리", "상대 상태와 raw 규모, 절대 가격을 같은 전일 Q 규칙으로 묶지 않습니다.", `<div class="mechanism-class-grid">${mechanismCards}</div>`)}
      ${dataVisual("전일 문턱이 다음 날에도 같은 분위인가", `6개 종목군 × 군별 5종목 · 2026-03-16~24 · 유효 종목-일 ${fmt(method.usable_symbol_days)}개. 왼쪽은 익일 위치 오차, 오른쪽은 q20~q80 중복 비율입니다.`, `<div class="q-diagnostic-chart"><header><span>feature</span><b>익일 위치 오차</b><b>Q 중복 종목·일</b><small>승격 pkg 포함</small></header>${diagnosticRows}</div><aside class="q-diagnostic-key"><p><b>vamp_bbo 40.0pp</b> · 절대 가격이라 전일 q가 다음 날 거의 다른 위치가 됨</p><p><b>spread_change 100%</b> · 0값 집중으로 q20~q80이 동일해짐</p><p><b>ofi_depth_5</b> · Q 중복은 많지만 익일 위치 오차는 작아, 제거보다 Q 격자 축소 대상</p></aside>`)}
      ${dataVisual("22개 이름이 22개 독립 메커니즘은 아님", "같은 호가 상태의 별칭·단조변환·결합식은 조건 수를 늘려도 새로운 경제적 근거가 되지 않습니다.", `<div class="q-relation-grid">${relationships}</div>`)}
      <div class="q-audit-decision">
        <div class="q-package-impact"><article><span>승격 패키지</span><strong>${fmt(packageAudit.promoted_packages)}</strong></article><article><span>vamp 포함</span><strong>${fmt(packageAudit.vamp_bbo_occurrences)}</strong></article><article><span>spread change 포함</span><strong>${fmt(packageAudit.spread_change_bps_occurrences)}</strong></article><article><span>고중복 feature 포함</span><strong>${fmt(packageAudit.high_collapse_feature_package_count)}</strong></article></div>
        <aside><span>NEXT CONTRACT</span><h3>feature가 아니라 feature × 문턱 정책을 후보로</h3><p>${esc(row.decision)}</p><small>${esc(row.role)}</small></aside>
      </div>
      <div class="boundary-stack q-audit-boundaries"><p>150개 유효 종목·일의 층화 표본 진단이며 전체 universe 전수조사는 아닙니다.</p><p>분위 보정 오차와 Q 중복은 문턱 정책의 문제를 보여주지만, 기존 OOS 손실의 직접 원인임을 증명하지는 않습니다.</p></div>`;
  }

  function renderConclusion(data) {
    $("#decisionGrid").innerHTML = data.decision.items.map((item) => `<article><span>${esc(item.status)}</span><h3>${esc(item.title)}</h3><p>${esc(item.body)}</p></article>`).join("");
    $("#boundaryList").innerHTML = data.boundaries.map((text) => `<p>${esc(text)}</p>`).join("");
  }

  function renderAppendix(data) {
    const row = data.appendix;
    $("#appendixQuestion").innerHTML = `<span>우리가 추가로 던진 질문</span><blockquote>“${esc(row.question)}”</blockquote><p>${esc(row.why)}</p><aside><b>이 실험의 의의</b>${esc(row.role)}</aside>`;
    const maxRate = Math.max(...row.arms.map((arm) => Number(arm.positive_rate)));
    $("#appendixArms").innerHTML = row.arms.map((arm) => `<article><div><span>${esc(arm.policy_label)}</span><b>${arm.arity}조건</b></div><i><em style="width:${Number(arm.positive_rate)/maxRate*100}%"></em></i><strong>${arm.positive_packages}/${arm.packages} 양수</strong><small class="negative">net ${signed(arm.sum_net_bps,0)}</small></article>`).join("");
    $("#appendixFinding").textContent = row.finding;
    $("#appendixLimitations").innerHTML = row.limitations.map((text) => `<p>${esc(text)}</p>`).join("");
    $("#appendixLinks").innerHTML = linksHtml(row.links);
  }

  function renderEvidence(data) {
    const links = [...data.phase1.links,...data.phase2.links,...data.phase3.links,...data.feature_q_audit.links,...data.appendix.links];
    $("#linkGrid").innerHTML = links.map((row) => `<a href="${esc(row.href)}"><span>${esc(row.title)}</span><b>페이지 열기 ↗</b></a>`).join("");
    $("#sourceList").innerHTML = Object.entries(data.sources).map(([key,path]) => `<code>${esc(key)} · ${esc(path)}</code>`).join("");
    $("#generatedAt").textContent = `생성 ${new Date(data.generated_at).toLocaleString("ko-KR", { timeZone:"Asia/Seoul" })}`;
  }

  async function init() {
    const response = await fetch(DATA_URL, { cache:"no-store" });
    if (!response.ok) throw new Error(`meeting data HTTP ${response.status}`);
    const data = await response.json();
    renderHero(data);
    renderOverview(data);
    renderJourney(data);
    renderFeatureQAudit(data);
    renderConclusion(data);
    renderAppendix(data);
    renderEvidence(data);
    document.documentElement.dataset.ready = "true";
  }

  init().catch((error) => {
    console.error(error);
    $(".report").insertAdjacentHTML("afterbegin", `<div class="error">연구 흐름 데이터를 불러오지 못했습니다: ${esc(error.message)}</div>`);
  });
})();
