(() => {
  "use strict";

  const DATA_URL = "hypothesis-validation-runs.json?v=20260805-v1";
  const state = {
    data: null,
    filter: "tested",
    verdict: "all",
    search: "",
    activeKey: null,
  };
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const esc = (value) => String(value ?? "—").replace(/[&<>'"]/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;",
  })[char]);
  const number = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 2 });
  const integer = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 0 });

  const fmt = (value, suffix = "") => {
    if (value === null || value === undefined || value === "") return "—";
    const numeric = Number(value);
    return Number.isFinite(numeric) ? `${number.format(numeric)}${suffix}` : "—";
  };
  const signed = (value, suffix = "") => {
    if (value === null || value === undefined || value === "") return "—";
    const numeric = Number(value);
    return Number.isFinite(numeric) ? `${numeric >= 0 ? "+" : ""}${number.format(numeric)}${suffix}` : "—";
  };
  const percent = (value) => {
    if (value === null || value === undefined || value === "") return "—";
    const numeric = Number(value);
    return Number.isFinite(numeric) ? `${number.format(numeric * 100)}%` : "—";
  };
  const valueClass = (value) => Number(value) > 0 ? "pos" : Number(value) < 0 ? "neg" : "neutral";
  const mean = (summary) => summary?.mean;
  const list = (items, fallback = "기록 없음") => {
    const rows = (items || []).filter((item) => item !== null && item !== undefined && item !== "");
    return `<ul>${(rows.length ? rows : [fallback]).map((item) => `<li>${esc(item)}</li>`).join("")}</ul>`;
  };
  const dictRows = (value) => Object.entries(value || {});
  const publicHref = (path) => {
    const marker = "docs/project_portal_mockups/hybrid_site/";
    const text = String(path || "");
    return text.includes(marker) ? text.split(marker)[1] : null;
  };
  const dateText = (value) => {
    const text = String(value || "");
    return /^\d{8}$/.test(text) ? `${text.slice(0, 4)}-${text.slice(4, 6)}-${text.slice(6, 8)}` : text;
  };
  const horizonText = (value) => {
    if (!value) return "horizon 미상";
    if (typeof value === "object") return value.key || `${value.value || "?"} ${value.kind || ""}`.trim();
    return String(value);
  };

  const labels = {
    READY_FOR_FALSIFICATION_NOT_VALIDATED: "실험 가능한 아이디어",
    HOLD_POSTSELECTION_BIAS: "사후선택 편향 보류",
    HOLD_PARTIAL_LINEAGE: "계보 불완전 보류",
    FALSIFIED_PILOT_BOTH_CHAINS: "시장·거래 두 사슬 반증",
    FALSIFIED_PILOT_EXECUTION_CHAIN: "거래 사슬 반증",
    INCONCLUSIVE_PILOT: "표본 부족·판단 보류",
    SURVIVED_PILOT: "두 사슬 생존",
    SURVIVED: "생존",
    FALSIFIED: "반증",
    INSUFFICIENT_SAMPLE: "표본 부족",
    INCONCLUSIVE_NO_SIGNAL: "신호 없음",
    OBSERVABLE_AT_ENTRY: "진입 때 관측 가능",
    long_directional_price_rise: "상승 방향 가격 이동",
  };
  const label = (value) => labels[value] || String(value || "—");
  const statusClass = (value) => {
    if (value === "FALSIFIED_PILOT_BOTH_CHAINS") return "both";
    if (value === "FALSIFIED_PILOT_EXECUTION_CHAIN") return "execution";
    if (value === "INCONCLUSIVE_PILOT") return "inconclusive";
    if (value === "SURVIVED_PILOT") return "ready";
    return "ready";
  };

  function attachChrome() {
    const menu = $(".menu");
    const scrim = $(".nav-scrim");
    const setOpen = (open) => {
      document.documentElement.classList.toggle("nav-open", open);
      menu?.setAttribute("aria-expanded", String(open));
    };
    menu?.addEventListener("click", () => setOpen(!document.documentElement.classList.contains("nav-open")));
    scrim?.addEventListener("click", () => setOpen(false));
    $$(".sidebar a").forEach((link) => link.addEventListener("click", () => setOpen(false)));
  }

  function renderHeadline() {
    const data = state.data;
    const headline = data.headline;
    $("#survivorCount").textContent = integer.format(headline.survived_both_chains || 0);
    $("#experimentCount").textContent = integer.format(headline.experimented_hypotheses || 0);
    $("#ideaCount").textContent = integer.format(headline.idea_reviews || 0);
    $("#testedCount").textContent = integer.format(headline.experimented_hypotheses || 0);
    $("#attemptCount").textContent = integer.format(headline.attempts || 0);
    $("#fillCount").textContent = integer.format(headline.fills || 0);
    $("#bothCount").textContent = integer.format(headline.survived_both_chains || 0);
    $("#runId").textContent = data.run_id;
    $("#dataSchema").textContent = data.schema;
    $("#sourceCommit").textContent = data.sources.repository_commit || "—";

    $("#processMap").innerHTML = (data.method.steps || []).map((step, index) => `<article class="process-card">
      <span>0${index + 1} · ${esc(step.id)}</span><h3>${esc(step.label)}</h3>
      <dl><dt>입력</dt><dd>${esc(step.input)}</dd><dt>작업</dt><dd>${esc(step.work)}</dd><dt>증거</dt><dd>${esc(step.output)}</dd></dl>
    </article>`).join("");
    $("#methodContracts").innerHTML = dictRows(data.method.contracts).map(([key, value]) => `<article><b>${esc(key)}</b><span>${esc(value)}</span></article>`).join("");
  }

  function visibleHypotheses() {
    const query = state.search.trim().toLowerCase();
    return state.data.hypotheses.filter((row) => {
      if (state.filter === "tested" && !row.experiment_selected) return false;
      if (state.filter === "idea_only" && row.experiment_selected) return false;
      if (state.verdict !== "all" && row.experiment?.status?.overall !== state.verdict) return false;
      if (!query) return true;
      const review = row.review;
      return [row.hypothesis_key, row.proposal_id, row.cluster_id, review.idea?.family,
        review.idea?.hypothesis, review.mechanism?.economic_source]
        .join(" ").toLowerCase().includes(query);
    }).sort((a, b) => [a.cluster_id || "ZZZ", a.proposal_id].join("|")
      .localeCompare([b.cluster_id || "ZZZ", b.proposal_id].join("|")));
  }

  function itemStatus(row) {
    return row.experiment?.status?.overall || row.review.status;
  }

  function renderList() {
    const rows = visibleHypotheses();
    $("#visibleCount").textContent = `${integer.format(rows.length)}개 표시 · 전체 ${integer.format(state.data.hypotheses.length)}개`;
    const root = $("#hypothesisList");
    if (!rows.length) {
      root.innerHTML = '<div class="validation-loader">조건에 맞는 가설이 없습니다.</div>';
      $("#hypothesisDetail").innerHTML = '<div class="validation-loader large">다른 필터를 선택하세요.</div>';
      return;
    }
    if (!rows.some((row) => row.hypothesis_key === state.activeKey)) state.activeKey = rows[0].hypothesis_key;
    root.innerHTML = rows.map((row) => {
      const status = itemStatus(row);
      const experiment = row.experiment;
      const meta = experiment
        ? `${row.cluster_id || "—"} · 신호 ${integer.format(experiment.raw_signals || 0)} · 시도 ${integer.format(experiment.execution_ledger_summary?.attempts || 0)}`
        : `${row.cluster_id || row.review.source?.run_id || "—"} · 경제성 심사만`;
      return `<button class="hypothesis-item${row.hypothesis_key === state.activeKey ? " active" : ""}" type="button" data-key="${esc(row.hypothesis_key)}">
        <span class="hypothesis-item-top"><span>${esc(row.cluster_id || row.horizon || "IDEA")}</span><i class="${statusClass(status)}" title="${esc(label(status))}"></i></span>
        <strong>${esc(row.proposal_id)}</strong><small>${esc(meta)}</small>
      </button>`;
    }).join("");
    $$(".hypothesis-item", root).forEach((button) => button.addEventListener("click", () => {
      state.activeKey = button.dataset.key;
      const url = new URL(window.location.href);
      url.searchParams.set("hypothesis", state.activeKey);
      history.replaceState(null, "", url);
      renderList();
      renderDetail();
      if (window.innerWidth < 1050) $("#hypothesisDetail").scrollIntoView({ behavior: "smooth", block: "start" });
    }));
    renderDetail();
  }

  function sourceChips(row) {
    const source = row.review.source || {};
    const href = publicHref(source.path);
    const dates = state.data.run_config.experiment_dates || [];
    const period = dates.length ? `${dateText(dates[0])} ~ ${dateText(dates[dates.length - 1])}` : "기간 미상";
    return [
      `<span>${esc(source.run_id || "run 미상")}</span>`,
      `<span>${esc(source.lineage_status || "계보 미상")}</span>`,
      `<span>${esc(source.evidence_level || "근거 수준 미상")}</span>`,
      row.experiment ? `<span>Strategy ${esc(String(row.experiment.frozen_strategy_sha256 || "").slice(0, 12))}</span>` : "",
      row.experiment ? `<span>실험 ${esc(period)}</span>` : "",
      href ? `<a href="${esc(href)}">원 생성 detail JSON</a>` : "",
    ].join("");
  }

  function renderIdeaStage(row) {
    const review = row.review;
    const idea = review.idea || {};
    const observable = review.observability || {};
    const profit = review.profit_source || {};
    const mechanism = review.mechanism || {};
    const cost = review.cost_and_fill || {};
    const contract = review.falsification_contract || {};
    const roles = dictRows(idea.features_by_role).map(([role, features]) => `<p><b>${esc(role)}</b><br>${esc((features || []).join(" · "))}</p>`).join("");
    return `<section class="stage-card">
      <header class="stage-head"><b class="stage-number">01</b><div><span>IDEA ECONOMICS</span><h3>아이디어 단계 경제성 심사</h3></div><p>수익을 측정하기 전, 검사할 수 있는 주장인지 먼저 고정한 결과</p></header>
      <div class="stage-body">
        <div class="audit-five">
          <article><span>1 · 관측 가능성</span><b>${esc(label(observable.status))}</b><p>catalog 확인 ${integer.format(observable.catalog_grounded_features || 0)} / ${integer.format(observable.feature_count || 0)}개</p>${list(observable.temporal_ambiguities, "시간 모호성 없음")}</article>
          <article><span>2 · 진짜 수익 원천</span><b>${esc(label(profit.primary))}</b>${list(profit.supporting_components)}<p>${esc(profit.important_distinction)}</p></article>
          <article><span>3 · 인과 연결</span><b>${esc(mechanism.economic_source)}</b>${list(review.causal_risks)}</article>
          <article><span>4 · 비용과 체결</span><b>목표 ${fmt(cost.declared_target_net_bps, "bp")}</b><p>${esc(cost.interpretation)}</p><p>${esc(cost.maker_warning)}</p></article>
          <article><span>5 · 반증 조건</span><b>${esc(label(review.status))}</b>${list(contract.predeclared_failure)}</article>
        </div>
        <div class="mechanism-chain">
          <article><span>관측 상태</span><p>${esc(mechanism.setup)}</p></article>
          <article><span>전달 메커니즘</span><p>${esc(mechanism.transmission)}</p></article>
          <article><span>반드시 나와야 할 반응</span><p>${esc(mechanism.required_price_response)}</p></article>
        </div>
        <div class="evidence-grid">
          <article class="evidence-panel"><h4>실험 전에 요구한 증거</h4>${list(contract.must_see)}</article>
          <article class="evidence-panel warn"><h4>수익 원천으로 세지 않은 것</h4>${list(profit.not_profit_sources)}<p><b>사용 feature 역할</b></p>${roles}</article>
        </div>
      </div>
    </section>`;
  }

  function horizonRows(priceResponse) {
    const order = ["ticks_50", "ticks_100", "ticks_240", "seconds_30", "seconds_60", "seconds_240"];
    const horizonLabel = { ticks_50: "50 ticks", ticks_100: "100 ticks", ticks_240: "240 ticks", seconds_30: "30초", seconds_60: "60초", seconds_240: "240초 · 주 판정" };
    return order.filter((key) => priceResponse?.[key]).map((key) => {
      const row = priceResponse[key];
      return `<tr><td>${esc(horizonLabel[key])}</td><td>${integer.format(row.signal_mid_bps?.n || 0)}</td>
        <td class="${valueClass(mean(row.signal_mid_bps))}">${signed(mean(row.signal_mid_bps), "bp")}</td>
        <td class="${valueClass(mean(row.control_mid_bps))}">${signed(mean(row.control_mid_bps), "bp")}</td>
        <td class="${valueClass(mean(row.paired_signal_minus_control_mid_bps))}">${signed(mean(row.paired_signal_minus_control_mid_bps), "bp")}</td>
        <td class="${valueClass(mean(row.signal_taker_net_bps))}">${signed(mean(row.signal_taker_net_bps), "bp")}</td>
        <td>${percent(row.signal_mid_bps?.positive_rate)}</td></tr>`;
    }).join("");
  }

  function renderMarketStage(experiment) {
    const primary = experiment.price_response?.seconds_240 || {};
    return `<section class="stage-card">
      <header class="stage-head"><b class="stage-number">02</b><div><span>MARKET CHAIN</span><h3>시장 상태 → 가격 반응</h3></div><p>${esc(experiment.status?.market_chain_rule)}</p></header>
      <div class="stage-body">
        <div class="metric-grid">
          <article><span>원 신호</span><b>${integer.format(experiment.raw_signals || 0)}</b><small>조건이 켜진 모든 tick</small></article>
          <article><span>비중첩 사건</span><b>${integer.format(experiment.non_overlapping_events || 0)}</b><small>240초 이상 분리</small></article>
          <article><span>matched control</span><b>${integer.format(experiment.matched_controls || 0)}</b><small>같은 종목·날짜·시간·spread</small></article>
          <article><span>시장 사슬</span><b>${esc(label(experiment.status?.market_chain))}</b><small>240초 주 판정</small></article>
          <article><span>가설 family</span><b>${esc(experiment.family || "—")}</b><small>${esc(experiment.cluster_id || "—")}</small></article>
          <article><span>신호 간격</span><b>≥ 240초</b><small>반응 창 중첩 억제</small></article>
        </div>
        <div class="primary-proof">
          <article><span>신호 뒤 240초 mid</span><b class="${valueClass(mean(primary.signal_mid_bps))}">${signed(mean(primary.signal_mid_bps), "bp")}</b><small>n=${integer.format(primary.signal_mid_bps?.n || 0)}</small></article>
          <article><span>신호 − matched control mid</span><b class="${valueClass(mean(primary.paired_signal_minus_control_mid_bps))}">${signed(mean(primary.paired_signal_minus_control_mid_bps), "bp")}</b><small>두 조건 모두 양수여야 시장 사슬 생존</small></article>
          <article><span>ASK 진입·BID 청산 markout</span><b class="${valueClass(mean(primary.signal_taker_net_bps))}">${signed(mean(primary.signal_taker_net_bps), "bp")}</b><small>고정 240초·23bp 비용</small></article>
        </div>
        <div class="data-table-wrap"><table class="data-table"><thead><tr><th>관측 지평</th><th>n</th><th>신호 mid</th><th>대조군 mid</th><th>신호−대조군</th><th>taker 순 markout</th><th>mid 양수율</th></tr></thead><tbody>${horizonRows(experiment.price_response)}</tbody></table></div>
        <p class="table-note">mid 반응은 메커니즘 검사. taker 순 markout은 그 움직임이 ASK/BID와 비용을 넘는지 보는 실행 가능한 가격 검사.</p>
      </div>
    </section>`;
  }

  function feeBars(fees) {
    const rows = dictRows(fees);
    const max = Math.max(...rows.map(([, value]) => Math.abs(Number(value) || 0)), 1);
    return rows.map(([fee, value]) => `<div class="fee-row"><span>${esc(fee)}bp</span><div class="fee-track"><i style="width:${Math.abs(Number(value) || 0) / max * 50}%"></i></div><b>${signed(value, "bp")}</b></div>`).join("");
  }

  function formatTime(seconds) {
    const numeric = Number(seconds);
    if (!Number.isFinite(numeric)) return "—";
    const hour = Math.floor(numeric / 3600);
    const minute = Math.floor((numeric % 3600) / 60);
    const second = numeric % 60;
    return `${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")}:${second.toFixed(3).padStart(6, "0")}`;
  }

  function sampleRows(samples) {
    const roleLabel = { worst_fill: "손실 체결", middle_fill: "중간 체결", best_fill: "수익 체결", miss: "미체결" };
    return (samples || []).map((row) => `<tr>
      <td><span class="sample-role ${esc(row.sample_role)}">${esc(roleLabel[row.sample_role] || row.sample_role)}</span></td>
      <td>${esc(row.symbol)}</td><td>${esc(row.date)}</td><td>${formatTime(row.signal_time_s)}</td>
      <td>${esc(row.entry_mode)}</td><td>${fmt(row.entry_order_price)}</td><td>${esc(row.entry_fill_reason)}</td>
      <td>${esc(row.fill_status)}</td><td>${fmt(row.entry_price)}</td><td>${fmt(row.exit_price)}</td>
      <td>${esc(row.exit_reason)}</td><td class="${valueClass(row.gross_bps)}">${signed(row.gross_bps, "bp")}</td>
      <td>${fmt(row.fee_bps_rt, "bp")}</td><td class="${valueClass(row.net_bps)}">${signed(row.net_bps, "bp")}</td>
    </tr>`).join("");
  }

  function renderExecutionStage(experiment, samples) {
    const summary = experiment.execution_ledger_summary || {};
    const dates = dictRows(summary.by_date);
    const fillSelection = summary.fill_selection || {};
    return `<section class="stage-card">
      <header class="stage-head"><b class="stage-number">03</b><div><span>EXECUTION CHAIN</span><h3>신호 → 주문 → 체결·미체결 → 청산 → 비용</h3></div><p>${esc(experiment.status?.execution_chain_rule)}</p></header>
      <div class="stage-body">
        <div class="metric-grid">
          <article><span>시도</span><b>${integer.format(summary.attempts || 0)}</b><small>신호 뒤 주문 제출</small></article>
          <article><span>체결</span><b>${integer.format(summary.fills || 0)}</b><small>${percent(summary.fill_rate)}</small></article>
          <article><span>미체결</span><b>${integer.format(summary.misses || 0)}</b><small>순손익 0으로 포함</small></article>
          <article><span>총 순손익</span><b class="${valueClass(summary.sum_net_bps)}">${signed(summary.sum_net_bps, "bp")}</b><small>가설 내부 합계</small></article>
          <article><span>시도당</span><b class="${valueClass(summary.bps_per_attempt)}">${signed(summary.bps_per_attempt, "bp")}</b><small>주 판정값</small></article>
          <article><span>체결당</span><b class="${valueClass(summary.bps_per_fill)}">${signed(summary.bps_per_fill, "bp")}</b><small>미체결 제외</small></article>
        </div>
        <div class="date-fee-grid">
          <div><div class="subsection-title"><h4>날짜별 재현</h4><p>하루에만 몰린 착시 확인</p></div><div class="data-table-wrap"><table class="data-table"><thead><tr><th>날짜</th><th>시도</th><th>체결</th><th>순손익 합</th><th>시도당</th></tr></thead><tbody>${dates.map(([date, row]) => `<tr><td>${esc(date)}</td><td>${integer.format(row.attempts || 0)}</td><td>${integer.format(row.fills || 0)}</td><td class="${valueClass(row.sum_net_bps)}">${signed(row.sum_net_bps, "bp")}</td><td class="${valueClass(row.bps_per_attempt)}">${signed(row.bps_per_attempt, "bp")}</td></tr>`).join("")}</tbody></table></div></div>
          <article class="evidence-panel"><h4>왕복 비용 민감도 · 시도당</h4><div class="fee-bars">${feeBars(summary.fee_sensitivity_bps_per_attempt)}</div><div class="subsection-title"><h4>체결 선택</h4></div><p>체결 신호 240초 markout <b class="${valueClass(mean(fillSelection.filled_signal_240s_taker_net_bps))}">${signed(mean(fillSelection.filled_signal_240s_taker_net_bps), "bp")}</b></p><p>미체결 신호 <b class="${valueClass(mean(fillSelection.unfilled_signal_240s_taker_net_bps))}">${signed(mean(fillSelection.unfilled_signal_240s_taker_net_bps), "bp")}</b></p><p>${esc(fillSelection.warning)}</p></article>
        </div>
        <div class="subsection-title"><h4>실제 가격·체결 증거 표본</h4><p>${esc(state.data.sample_policy.description)}</p></div>
        <div class="data-table-wrap"><table class="data-table"><thead><tr><th>표본</th><th>종목</th><th>날짜</th><th>신호 시각</th><th>진입</th><th>주문가</th><th>체결 이유</th><th>상태</th><th>진입가</th><th>청산가</th><th>청산 이유</th><th>총손익</th><th>비용</th><th>순손익</th></tr></thead><tbody>${sampleRows(samples)}</tbody></table></div>
        <p class="table-note">maker 행의 recorded touch·quote cross는 실제 queue 순번이나 부분체결을 증명하지 않습니다. 전수 24,755행은 원 parquet와 보고서 집계가 일치하는지 빌더가 다시 확인했습니다.</p>
      </div>
    </section>`;
  }

  function renderChallengeStage(experiment) {
    const summary = experiment.execution_ledger_summary || {};
    const ablations = (experiment.condition_removal || []).slice().sort((a, b) => Math.abs(Number(b.full_minus_removed_mid_mean_bps) || 0) - Math.abs(Number(a.full_minus_removed_mid_mean_bps) || 0));
    const exits = dictRows(summary.exit_reasons);
    const symbols = summary.top5_symbols_by_absolute_pnl || [];
    return `<section class="stage-card">
      <header class="stage-head"><b class="stage-number">04</b><div><span>CHALLENGE TESTS</span><h3>조건 제거·집중도·민감도</h3></div><p>가설의 장식 조건을 걷어내고 무엇이 실제로 기여했는지 확인</p></header>
      <div class="stage-body">
        <div class="subsection-title"><h4>조건 하나씩 제거</h4><p>원본−제거본이 양수면 그 조건이 240초 반응에 도움. 음수면 빼는 편이 나았음.</p></div>
        <div class="data-table-wrap"><table class="data-table ablation-table"><thead><tr><th>제거 조건</th><th>feature</th><th>제거본 신호</th><th>비중첩 사건</th><th>제거본 mid</th><th>원본−제거본 mid</th><th>원본−제거본 taker</th></tr></thead><tbody>${ablations.map((row) => `<tr><td class="wrap">${esc(row.removed)}</td><td class="wrap"><code>${esc(row.feature)}</code></td><td>${integer.format(row.signal_count || 0)}</td><td>${integer.format(row.non_overlapping_event_count || 0)}</td><td class="${valueClass(mean(row.primary_240s_mid_bps))}">${signed(mean(row.primary_240s_mid_bps), "bp")}</td><td class="${Number(row.full_minus_removed_mid_mean_bps) > 0 ? "helps" : "hurts"}">${signed(row.full_minus_removed_mid_mean_bps, "bp")}</td><td class="${Number(row.full_minus_removed_mean_bps) > 0 ? "helps" : "hurts"}">${signed(row.full_minus_removed_mean_bps, "bp")}</td></tr>`).join("")}</tbody></table></div>
        <div class="evidence-grid">
          <article class="evidence-panel"><h4>종목 집중도</h4><p>절대 손익 상위 5종목 비중 <b>${percent(summary.top5_absolute_symbol_pnl_share)}</b></p><div class="data-table-wrap"><table class="data-table"><thead><tr><th>종목</th><th>순손익</th></tr></thead><tbody>${symbols.map((row) => `<tr><td>${esc(row.symbol)}</td><td class="${valueClass(row.net_bps)}">${signed(row.net_bps, "bp")}</td></tr>`).join("")}</tbody></table></div></article>
          <article class="evidence-panel"><h4>청산 사유</h4><div class="data-table-wrap"><table class="data-table"><thead><tr><th>사유</th><th>횟수</th></tr></thead><tbody>${exits.map(([reason, count]) => `<tr><td>${esc(reason)}</td><td>${integer.format(count)}</td></tr>`).join("")}</tbody></table></div><p class="table-note">entry_timeout은 미체결. target·stop·trailing_stop·time_stop은 체결 후 가격 경로에서 발생.</p></article>
        </div>
      </div>
    </section>`;
  }

  function verdictMeaning(status) {
    if (status === "FALSIFIED_PILOT_BOTH_CHAINS") return "가격 반응 조건과 거래 수익 조건이 모두 버티지 못했습니다.";
    if (status === "FALSIFIED_PILOT_EXECUTION_CHAIN") return "가격 반응은 남았지만 spread·체결·비용을 지난 시도당 수익이 음수였습니다.";
    if (status === "INCONCLUSIVE_PILOT") return "신호가 없거나 시도 30회 미만이라 참·거짓을 판단하지 않았습니다.";
    return "이번 파일럿의 두 반증 조건을 통과했을 뿐, 독립 확증이나 승격을 뜻하지 않습니다.";
  }

  function renderVerdictStage(experiment) {
    const status = experiment.status || {};
    return `<section class="stage-card">
      <header class="stage-head"><b class="stage-number">05</b><div><span>FALSIFICATION VERDICT</span><h3>최종 파일럿 판정</h3></div><span class="status-badge ${statusClass(status.overall)}">${esc(label(status.overall))}</span></header>
      <div class="stage-body"><div class="verdict-grid">
        <article class="verdict-panel"><span>시장 메커니즘 사슬</span><b>${esc(label(status.market_chain))}</b><p>${esc(status.market_chain_rule)}</p></article>
        <article class="verdict-panel"><span>주문·체결 사슬</span><b>${esc(label(status.execution_chain))}</b><p>${esc(status.execution_chain_rule)}</p></article>
        <article class="verdict-panel"><span>합친 결론</span><b>${esc(label(status.overall))}</b><p>${esc(verdictMeaning(status.overall))}</p></article>
      </div></div>
    </section>`;
  }

  function renderBoundaries() {
    const data = state.data;
    return `<section class="stage-card"><header class="stage-head"><b class="stage-number">!</b><div><span>READING BOUNDARY</span><h3>이 결과로 말할 수 없는 것</h3></div><p>파일럿 결과를 실전 증명으로 키워 읽지 않기 위한 경계</p></header><div class="stage-body">${list(data.reading_boundary)}<div class="source-box">report: ${esc(data.sources.authoritative_report)}<br>ledger: ${esc(data.sources.row_level_ledger)}<br>ledger sha256: ${esc(data.sources.ledger_sha256)}</div></div></section>`;
  }

  function renderDetail() {
    const row = state.data.hypotheses.find((item) => item.hypothesis_key === state.activeKey);
    if (!row) return;
    const review = row.review;
    const experiment = row.experiment;
    const status = itemStatus(row);
    const noExperiment = `<section class="stage-card"><header class="stage-head"><b class="stage-number">02</b><div><span>EXPERIMENT NOT SELECTED</span><h3>가격·체결 실험은 아직 없음</h3></div><p>이번 실행은 현재 구조화된 S240 가설 21개만 선택</p></header><div class="stage-body"><div class="no-experiment"><b>경제성 심사까지만 수행</b><p>이 가설이 틀렸다는 뜻이 아닙니다. 사후선택·계보 상태 또는 이번 S240 선택 범위 때문에 가격 재생 대상으로 들어가지 않은 상태입니다.</p></div></div></section>`;
    $("#hypothesisDetail").innerHTML = `<article class="detail-hero">
      <div class="detail-hero-top"><div><div class="detail-eyebrow"><span>${esc(row.cluster_id || "IDEA REVIEW")}</span><span>${esc(horizonText(row.horizon))}</span><span>${esc(review.idea?.family || "family 미상")}</span></div><h2>${esc(row.proposal_id)}</h2></div><span class="status-badge ${statusClass(status)}">${esc(label(status))}</span></div>
      <p>${esc(review.idea?.hypothesis || "가설 원문 없음")}</p><div class="detail-chips">${sourceChips(row)}</div>
    </article>
    ${renderIdeaStage(row)}
    ${experiment ? renderMarketStage(experiment) : noExperiment}
    ${experiment ? renderExecutionStage(experiment, row.attempt_samples) : ""}
    ${experiment ? renderChallengeStage(experiment) : ""}
    ${experiment ? renderVerdictStage(experiment) : ""}
    ${renderBoundaries()}`;
  }

  function wireControls() {
    const input = $("#hypothesisSearch");
    input.addEventListener("input", () => { state.search = input.value; renderList(); });
    $$(".hypothesis-filter button").forEach((button) => button.addEventListener("click", () => {
      state.filter = button.dataset.filter;
      state.verdict = "all";
      $("#verdictFilter").value = "all";
      $$(".hypothesis-filter button").forEach((item) => item.classList.toggle("active", item === button));
      renderList();
    }));
    $("#verdictFilter").addEventListener("change", (event) => { state.verdict = event.target.value; renderList(); });
  }

  async function init() {
    attachChrome();
    try {
      const response = await fetch(DATA_URL);
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      state.data = await response.json();
      const requested = new URLSearchParams(window.location.search).get("hypothesis");
      if (requested && state.data.hypotheses.some((row) => row.hypothesis_key === requested)) {
        state.activeKey = requested;
        const selected = state.data.hypotheses.find((row) => row.hypothesis_key === requested);
        if (!selected.experiment_selected) {
          state.filter = "all";
          $$(".hypothesis-filter button").forEach((button) => button.classList.toggle("active", button.dataset.filter === "all"));
        }
      }
      renderHeadline();
      wireControls();
      renderList();
    } catch (error) {
      $("#hypothesisDetail").innerHTML = `<div class="validation-loader large">검증 자료를 불러오지 못했습니다: ${esc(error.message)}</div>`;
      $("#hypothesisList").innerHTML = '<div class="validation-loader">데이터 연결 실패</div>';
    }
  }

  init();
})();
