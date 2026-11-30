(() => {
  "use strict";

  const DATA_URL = "feature-profile-generation-data/catalog.json?v=20260804-v2";
  const SVG_NS = "http://www.w3.org/2000/svg";
  const fetchCache = new Map();
  const state = {
    catalog: null,
    activeRecord: null,
    detail: null,
    runKind: "all",
    runSearch: "",
    activeRegion: 0,
    activeProposal: 0,
    featureSearch: "",
    featureSort: "contrast",
    proposalSearch: "",
  };

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const esc = (value) =>
    String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  const number = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 2 });
  const integer = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 0 });
  const dateTime = (value) => {
    if (!value) return "시각 미상";
    const parsed = new Date(value);
    return Number.isNaN(parsed.valueOf())
      ? String(value)
      : new Intl.DateTimeFormat("ko-KR", {
          year: "numeric",
          month: "2-digit",
          day: "2-digit",
          hour: "2-digit",
          minute: "2-digit",
          timeZone: "Asia/Seoul",
        }).format(parsed);
  };
  const dateLabel = (value) => {
    const text = String(value ?? "");
    return /^\d{8}$/.test(text)
      ? `${text.slice(0, 4)}-${text.slice(4, 6)}-${text.slice(6, 8)}`
      : text;
  };
  const fmt = (value, suffix = "") => {
    if (value === null || value === undefined || value === "") return "—";
    const numeric = Number(value);
    if (!Number.isFinite(numeric)) return String(value);
    return `${number.format(numeric)}${suffix}`;
  };
  const signed = (value, suffix = "") => {
    const numeric = Number(value);
    if (!Number.isFinite(numeric)) return "—";
    return `${numeric >= 0 ? "+" : ""}${number.format(numeric)}${suffix}`;
  };
  const compactValue = (value) => {
    if (value === null || value === undefined || value === "") return "—";
    const numeric = Number(value);
    if (!Number.isFinite(numeric)) return String(value);
    const abs = Math.abs(numeric);
    if ((abs > 0 && abs < 0.001) || abs >= 1_000_000) return numeric.toExponential(3);
    return new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 4 }).format(numeric);
  };
  const boolLabel = (value) => (value ? "YES" : "NO");
  const svgNode = (name, attrs = {}) => {
    const node = document.createElementNS(SVG_NS, name);
    Object.entries(attrs).forEach(([key, value]) => node.setAttribute(key, String(value)));
    return node;
  };
  const appendSvgText = (root, text, attrs = {}) => {
    const node = svgNode("text", attrs);
    node.textContent = text;
    root.append(node);
    return node;
  };
  const fetchJson = (url) => {
    if (!fetchCache.has(url)) {
      fetchCache.set(
        url,
        fetch(url).then((response) => {
          if (!response.ok) throw new Error(`${url}: HTTP ${response.status}`);
          return response.json();
        }),
      );
    }
    return fetchCache.get(url);
  };
  const replaceQuery = (updates) => {
    const url = new URL(window.location.href);
    Object.entries(updates).forEach(([key, value]) => {
      if (value === null || value === undefined || value === "") url.searchParams.delete(key);
      else url.searchParams.set(key, value);
    });
    history.replaceState(null, "", url);
  };

  function attachChrome() {
    const root = document.documentElement;
    const menu = $(".menu");
    const scrim = $(".nav-scrim");
    const setOpen = (open) => {
      root.classList.toggle("nav-open", open);
      menu?.setAttribute("aria-expanded", String(open));
    };
    menu?.addEventListener("click", () => setOpen(!root.classList.contains("nav-open")));
    scrim?.addEventListener("click", () => setOpen(false));
    $$(".sidebar a").forEach((link) => link.addEventListener("click", () => setOpen(false)));
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") setOpen(false);
    });
  }

  function kindLabel(record) {
    if (record.kind === "traced_generation_run") return "단일 종목 연결";
    if (record.kind === "cluster_generation_run") return "종목군 통합";
    return "부분 기록";
  }

  function renderCatalogStats() {
    const counts = state.catalog.counts || {};
    $("#tracedRunCount").textContent = integer.format(
      (counts.traced_runs || 0) + (counts.cluster_runs || 0),
    );
    $("#tracedRegionCount").textContent = integer.format(counts.traced_profit_regions || 0);
    $("#proposalCount").textContent = integer.format(counts.available_proposals || 0);
    $("#catalogUpdated").textContent = `원장 갱신 ${dateTime(state.catalog.generated_at)}`;
  }

  function visibleRecords() {
    const query = state.runSearch.trim().toLowerCase();
    return state.catalog.runs.filter((record) => {
      if (state.runKind !== "all" && record.kind !== state.runKind) return false;
      if (!query) return true;
      const text = [
        record.run_id,
        record.title,
        record.subtitle,
        record.symbol,
        record.cluster_id,
        ...(record.dates || []),
      ]
        .join(" ")
        .toLowerCase();
      return text.includes(query);
    });
  }

  function renderRunList() {
    const root = $("#runList");
    const records = visibleRecords();
    if (!records.length) {
      root.innerHTML = '<div class="repo-loader">조건에 맞는 기록이 없습니다.</div>';
      return;
    }
    root.innerHTML = records
      .map((record) => {
        const active = state.activeRecord?.run_id === record.run_id;
        const partial = record.kind === "historical_output_bundle";
        const firstMetric = record.kind === "cluster_generation_run"
          ? `핵심 ${record.profiled_symbol_count ?? "—"}`
          : `구간 ${record.region_count ?? "—"}`;
        return `<button class="run-card${active ? " active" : ""}" type="button" data-run-id="${esc(record.run_id)}">
          <span class="run-card-top"><i class="run-kind${partial ? " partial" : ""}">${kindLabel(record)}</i><small class="run-date">${esc(record.created_at ? dateTime(record.created_at) : "날짜 미상")}</small></span>
          <strong>${esc(record.title)}</strong>
          <p>${esc(record.subtitle || "")}</p>
          <span class="run-card-metrics"><span>${esc(firstMetric)}</span><span>feature ${record.feature_count ?? "—"}</span><span>후보 ${record.proposal_count ?? "—"}</span><span>코드 ${record.code_count ?? 0}</span></span>
        </button>`;
      })
      .join("");
    $$(".run-card", root).forEach((button) => {
      button.addEventListener("click", () => {
        const record = state.catalog.runs.find((row) => row.run_id === button.dataset.runId);
        if (record) selectRun(record);
      });
    });
  }

  function detailHead(detail, partial = false) {
    const dates = (detail.dates || []).map(dateLabel).join(", ");
    const generation = detail.generation || {};
    const cluster = detail.kind === "cluster_generation_run";
    const metrics = partial
      ? [
          ["기록 상태", "부분", "lineage 불완전"],
          ["남은 후보", (detail.proposals || []).length, "StrategySpec"],
          ["수익구간", "—", "원 가격경로 없음"],
          ["Feature Profile", "—", "원 입력 없음"],
          ["Source commit", detail.source_commit || "—", "회수 기준"],
          ["성과 권한", "없음", "출력 열람 전용"],
        ]
      : cluster
        ? [
          ["종목군", detail.cluster_id, detail.cluster_label || "core cluster"],
          ["핵심 종목", detail.core_scope.requested_symbols, `${detail.core_scope.completed_symbol_profiles} Profile 완료`],
          ["Profile 기여", detail.core_scope.contributing_symbols, `${detail.core_scope.no_profile_symbols} NO_PROFILE`],
          ["Profile", `${detail.profile.profit_entries} + ${detail.profile.baseline_entries}`, "profit + baseline"],
          ["생성 후보", generation.candidate_count, "schema + feature audit"],
          ["Agent 시간", fmt(generation.elapsed_seconds, "초"), generation.model || "—"],
        ]
        : [
          ["종목", detail.symbol, dates || "train date"],
          ["수익구간", detail.regions.length, `${fmt(detail.region_summary.long_run_total_ticks)} ticks`],
          ["Profile", `${detail.profile.profit_entries} + ${detail.profile.baseline_entries}`, "profit + baseline"],
          ["Feature", detail.profile.feature_count, "비교 요약"],
          ["생성 후보", generation.candidate_count, "schema valid"],
          ["Agent 시간", fmt(generation.elapsed_seconds, "초"), generation.model || "—"],
        ];
    return `<header class="detail-head">
      <div class="detail-head-main">
        <div><span class="detail-eyebrow">${partial ? "HISTORICAL OUTPUT BUNDLE" : cluster ? "CORE CLUSTER GENERATION RUN" : "TRACED GENERATION RUN"}</span><h2>${esc(detail.title)}</h2><p>${partial ? "출력 파일은 남아 있지만 당시 입력과 수익구간을 다시 연결할 수 없는 부분 기록입니다." : `${esc(detail.run_id)} · ${esc(dateTime(detail.created_at))}`}</p></div>
        <div class="detail-badges"><span class="detail-badge ${partial ? "warn" : "ok"}">${esc(detail.status)}</span><span class="detail-badge">${esc(detail.evidence_level || (partial ? "OUTPUT_ONLY" : "FUNCTIONAL_SMOKE"))}</span><span class="detail-badge">성과 증거 아님</span></div>
      </div>
      <div class="detail-metrics">${metrics
        .map(([label, value, note]) => `<article><span>${esc(label)}</span><b>${esc(value)}</b><small>${esc(note)}</small></article>`)
        .join("")}</div>
    </header>`;
  }

  function tabs(items) {
    return `<nav class="detail-tabs" aria-label="실행 상세 탭">${items
      .map((item, index) => `<button class="${index === 0 ? "active" : ""}" type="button" data-panel="${esc(item.id)}">${esc(item.label)}</button>`)
      .join("")}</nav>`;
  }

  function wireTabs(root = $("#runDetail")) {
    const buttons = $$(".detail-tabs button", root);
    const activate = (button, updateUrl = true) => {
      buttons.forEach((node) => node.classList.toggle("active", node === button));
      $$(".detail-panel", root).forEach((panel) => panel.classList.toggle("active", panel.dataset.panel === button.dataset.panel));
      if (updateUrl) replaceQuery({ tab: button.dataset.panel });
    };
    buttons.forEach((button) => {
      button.addEventListener("click", () => {
        activate(button);
      });
    });
    const requested = new URLSearchParams(window.location.search).get("tab");
    const requestedButton = buttons.find((button) => button.dataset.panel === requested);
    if (requestedButton) activate(requestedButton, false);
  }

  const configRows = (rows) => `<dl class="config-list">${rows
    .map(([label, value]) => `<div><dt>${esc(label)}</dt><dd>${esc(value)}</dd></div>`)
    .join("")}</dl>`;

  function renderInputPanel(detail) {
    const region = detail.input.region_config || {};
    const profile = detail.input.profile_config || {};
    const generation = detail.input.generation_config || {};
    const hypothesisOnly = generation.output_contract === "HypothesisProposalOutput"
      || generation.authority === "hypothesis_generation_only";
    return `<section class="repo-panel">
      <div class="repo-panel-head"><div><span class="panel-kicker">INPUT CONTRACT</span><h3>무엇을 넣고 실행했나</h3></div><p>같은 실행을 식별하는 종목·날짜·구간 label 설정, baseline 표본 설정과 Agent 요청 설정입니다.</p></div>
      <div class="pipeline-strip">
        <article><span>01</span><b>Raw tick</b><small>${esc(detail.symbol)} · ${(detail.dates || []).map(dateLabel).join(", ")}</small></article>
        <article><span>02</span><b>Profit region</b><small>${esc(region.label_mode)} · W=${esc(region.holding_window)}</small></article>
        <article><span>03</span><b>Feature Profile</b><small>baseline ${esc(profile.baseline_per_profit)}:1 · seed ${esc(profile.random_seed)}</small></article>
        <article><span>04</span><b>Generation Agent</b><small>${esc(generation.model)} · ${esc(generation.reasoning_effort)}</small></article>
        <article><span>05</span><b>${hypothesisOnly ? "Hypothesis" : "StrategySpec"}</b><small>${esc(generation.n_candidates)} candidates</small></article>
      </div>
      <div class="config-grid">
        <article class="config-card"><span>REGION LABEL</span><h4>미래 수익구간 입력</h4>${configRows([
          ["symbol", detail.symbol],
          ["dates", (detail.dates || []).map(dateLabel).join(", ")],
          ["label_mode", region.label_mode],
          ["holding_window", `${region.holding_window} ticks`],
          ["fee_bps_rt", `${region.fee_bps_rt} bps`],
          ["tradeable_edge", `${region.tradeable_edge_bps} bps 초과`],
          ["min_run / max_gap", `${region.min_run_ticks} / ${region.max_gap_ticks} ticks`],
        ])}</article>
        <article class="config-card"><span>FEATURE PROFILE</span><h4>Profit 대조 입력</h4>${configRows([
          ["profit entries", detail.profile.profit_entries],
          ["baseline entries", detail.profile.baseline_entries],
          ["baseline_per_profit", profile.baseline_per_profit],
          ["random_seed", profile.random_seed],
          ["feature_count", detail.profile.feature_count],
          ["summary hash", String(profile.source_summary_sha256 || "—").slice(0, 16)],
        ])}</article>
        <article class="config-card"><span>GENERATION REQUEST</span><h4>Agent 입력</h4>${configRows([
          ["model", generation.model],
          ["reasoning", generation.reasoning_effort],
          ["n_candidates", generation.n_candidates],
          ["top_k_features", generation.top_k_features],
          ["authority", generation.authority],
          ["sandbox", detail.generation.sandbox],
          ["web", detail.generation.web_search],
        ])}</article>
      </div>
      <details class="raw-config"><summary>입력 계약 원문 JSON 보기</summary><pre>${esc(JSON.stringify(detail.input, null, 2))}</pre></details>
    </section>`;
  }

  function regionOptions(detail) {
    return detail.regions
      .map((region, index) => `<option value="${index}">${String(index + 1).padStart(2, "0")} · ${esc(region.start_time)} · ${esc(region.length)} ticks · ${esc(signed(region.label_net_bps, " bps"))}</option>`)
      .join("");
  }

  function renderRegionsPanel(detail) {
    return `<section class="repo-panel">
      <div class="repo-panel-head"><div><span class="panel-kicker">FUTURE-OUTCOME REGIONS</span><h3>어떤 가격구간을 Profile에 넣었나</h3></div><p>위 전체 날짜 그래프의 파란 영역을 누르거나 아래 selector로 6개 구간을 이동할 수 있습니다. 이 구간은 미래를 보고 붙인 discovery label입니다.</p></div>
      <figure class="chart-card"><figcaption class="chart-card-head"><div><span>DAY OVERVIEW</span><b>${esc(detail.symbol)} · ${esc(dateLabel(detail.dates[0]))} 전체 BID/ASK 중간값</b></div><small>파란 영역을 선택하면 아래 가격경로가 바뀝니다.</small></figcaption><div class="chart-wrap"><svg id="overviewChart" viewBox="0 0 1120 300" role="img" aria-label="전체 날짜 가격경로와 수익구간"></svg><div id="overviewTooltip" class="chart-tooltip" hidden></div></div></figure>
      <div class="region-controls"><span class="region-rank" id="regionRank">REGION —</span><label><span>수익구간 선택</span><select id="regionSelect">${regionOptions(detail)}</select></label><button id="previousRegion" type="button">← 이전</button><button id="nextRegion" type="button">다음 →</button></div>
      <div id="regionMetrics" class="region-metrics"></div>
      <figure class="chart-card"><figcaption class="chart-card-head"><div><span>REGION PRICE PATH</span><b id="regionChartTitle">구간 가격경로</b></div><small>BID 청록 · ASK 주황 · 파란 면 label 구간 · 주황 면 oracle tail</small></figcaption><div class="chart-wrap"><svg id="regionChart" viewBox="0 0 1120 430" role="img" aria-label="선택 수익구간 BID ASK 가격경로"></svg><div id="regionTooltip" class="chart-tooltip" hidden></div></div></figure>
      <div class="repo-panel-head"><div><span class="panel-kicker">ENTRY FEATURE SNAPSHOT</span><h3>구간 시작점 feature</h3></div><p>선택 시작점 값과 6개 profit 중앙값, 같은 시간대 baseline 30개 중앙값을 나란히 봅니다.</p></div>
      <div class="feature-toolbar"><input id="regionFeatureSearch" type="search" placeholder="feature 이름 검색"><select id="regionFeatureSort"><option value="contrast">대조 차이 큰 순</option><option value="name">이름 순</option><option value="entry">시작점 절댓값 순</option></select></div>
      <div class="feature-table-wrap"><table class="feature-table"><thead><tr><th>Feature</th><th>선택 시작점</th><th>Profit p50</th><th>Baseline p50</th><th>차이</th><th>방향</th></tr></thead><tbody id="regionFeatureRows"></tbody></table></div>
    </section>`;
  }

  function renderProfilePanel(detail) {
    const top = detail.profile.top_features || [];
    const cluster = detail.kind === "cluster_generation_run";
    const generationConfig = detail.input?.generation_config || {};
    const hypothesisOnly = detail.generation?.output_contract === "hypothesis_generation_only";
    const topK = generationConfig.top_k_features || top.length;
    const profitSampleCap = Math.min(Number(detail.profile.profit_entries) || 0, 60);
    const profileTitle = cluster
      ? `${integer.format(detail.core_scope.contributing_symbols)}개 핵심 종목의 균형 통합 Profile`
      : "6개 수익 시작점과 baseline 30개";
    const profileNote = cluster
      ? `종목당 profit 최대 ${integer.format(detail.input.profile_config.max_profit_entries_per_symbol)}개로 기여도를 제한했습니다. 미래 수익 label을 사용한 discovery 입력이며 OOS 검증이 아닙니다.`
      : "Agent가 읽은 비교 요약입니다. 표본이 한 종목·하루 6개뿐이라는 제약을 함께 읽어야 합니다.";
    return `<section class="repo-panel">
      <div class="repo-panel-head"><div><span class="panel-kicker">AGGREGATE FEATURE PROFILE</span><h3>${esc(profileTitle)}</h3></div><p>${esc(profileNote)}</p></div>
      <div class="profile-delivery-contract">
        <div class="profile-delivery-head"><div><span class="panel-kicker">ACTUAL AGENT INPUT</span><h4>이 Profile이 Agent에 전달된 형식</h4></div><p>Profile JSON 한 개가 아니라 로더가 파일을 읽어 조립한 섹션형 텍스트 <code>user_prompt.txt</code>입니다.</p></div>
        <div class="profile-delivery-grid">
          <article><span>Dataset context</span><b>${esc(detail.cluster_id || detail.symbol)}</b><small>mode · 날짜 · 전체 표본 수</small></article>
          <article><span>summary.md</span><b>≤ 12,000자</b><small>설정·표본·Profile 설명</small></article>
          <article><span>Feature 통계</span><b>상위 ${integer.format(topK)}행</b><small>p10…p99.5 · p50 차이 · 방향</small></article>
          <article><span>Profit 행 후보</span><b>최대 ${integer.format(profitSampleCap)}행</b><small>seed 42 표본 뒤 12,000자 제한</small></article>
          <article><span>고정 계약</span><b>catalog + schema</b><small>허용 feature · JSON 출력 형태</small></article>
        </div>
        <div class="profile-delivery-boundary"><b>포함되지 않는 행 단위 정보</b><span>전체 raw tick, baseline 개별 행, 정렬 ${integer.format(topK + 1)}위 이하 Feature 전체 표는 Agent 프롬프트에 들어가지 않습니다.</span><b>미래 label</b><span><code>run_label_*</code>·<code>run_oracle_*</code>는 표본의 메타데이터일 수 있지만 진입 조건에는 금지됩니다.</span></div>
        <details><summary>프롬프트 섹션 순서 보기</summary><pre>${hypothesisOnly ? "# Authority boundary\n# Dataset context\n# Feature candidate selection\n# Five idea-economics checks\n# Evidence rules\n# Feature semantic catalog\n# LOB hypothesis knowledge base\n# summary.md\n# Qualified feature candidates\n# profit entries sample\n# Output format" : "# Dataset context\n# Mandatory execution constraints\n# StrategySpec JSON grammar\n# Strategy feature catalog\n# LOB hypothesis knowledge base\n# summary.md\n# feature_summary.csv excerpt\n# profit entries sample\n# Proposal guidance"}</pre></details>
      </div>
      <div class="feature-summary-cards">${top.slice(0, 8).map((row) => `<article><code>${esc(row.feature)}</code><b>${esc(signed(row.delta_p50))}</b><small>p50 차이 · ${esc(row.direction)}</small></article>`).join("")}</div>
      <div class="feature-table-wrap"><table class="feature-table"><thead><tr><th>Feature</th><th>Profit p50</th><th>Baseline p50</th><th>p50 차이</th><th>IQR 정규화</th><th>방향</th></tr></thead><tbody>${top.map((row) => featureSummaryRow(row)).join("")}</tbody></table></div>
      <h4>Agent 입력용 summary.md</h4><pre class="profile-note">${esc(detail.profile.summary_markdown)}</pre>
    </section>`;
  }

  function featureDirection(value) {
    const higher = String(value).startsWith("higher");
    return `<span class="feature-direction ${higher ? "higher" : "lower"}">${higher ? "profit가 높음" : "profit가 낮음"}</span>`;
  }

  function featureSummaryRow(row, includeEntry = false) {
    const rawContrast = Math.abs(Number(row.delta_iqr_norm));
    const width = Number.isFinite(rawContrast) ? Math.min(100, Math.log10(1 + rawContrast) * 42) : 0;
    const higher = String(row.direction).startsWith("higher");
    const delta = `<span class="feature-delta"><i style="--delta-width:${width}%;--delta-color:${higher ? "#12b76a" : "#f04438"}"></i>${esc(compactValue(row.delta_p50))}</span>`;
    if (includeEntry) {
      return `<tr><td>${esc(row.feature)}</td><td>${esc(compactValue(row.entry_value))}</td><td>${esc(compactValue(row.profit_p50))}</td><td>${esc(compactValue(row.baseline_p50))}</td><td>${delta}</td><td>${featureDirection(row.direction)}</td></tr>`;
    }
    return `<tr><td>${esc(row.feature)}</td><td>${esc(compactValue(row.profit_p50))}</td><td>${esc(compactValue(row.baseline_p50))}</td><td>${esc(compactValue(row.delta_p50))}</td><td>${esc(compactValue(row.delta_iqr_norm))}</td><td>${featureDirection(row.direction)}</td></tr>`;
  }

  function renderProposalsPanel(detail, proposals = detail.generation.proposals) {
    const hypothesisOnly = detail.generation?.output_contract === "hypothesis_generation_only"
      || proposals.some((row) => Boolean(normalizeProposal(row).hypothesis_id));
    return `<section class="repo-panel">
      <div class="repo-panel-head"><div><span class="panel-kicker">${hypothesisOnly ? "GENERATED HYPOTHESIS" : "LEGACY STRATEGYSPEC"}</span><h3>Profile에서 나온 후보 가설</h3></div><p>${hypothesisOnly ? "시장 사슬, 수익 원천, 체결 가정과 반증 조건까지만 담습니다. 진입·청산·코드는 다음 단계의 일입니다." : "과거 출력입니다. 조건, 실행·청산 설정이 들어 있지만 아직 평가·승격된 전략은 아닙니다."}</p></div>
      <div class="proposal-layout">
        <aside class="proposal-browser"><div class="proposal-toolbar"><input id="proposalSearch" type="search" placeholder="proposal ID·가설 검색"></div><div id="proposalList" class="proposal-list"></div></aside>
        <article id="proposalDetail" class="proposal-detail"></article>
      </div>
    </section>`;
  }

  function renderProvenancePanel(detail) {
    const boundary = detail.generation.authority_boundary || {};
    return `<section class="repo-panel">
      <div class="repo-panel-head"><div><span class="panel-kicker">PROVENANCE & AUTHORITY</span><h3>입력·출력 파일과 Agent 권한</h3></div><p>파일 hash는 같은 Profile과 같은 출력 파일을 다시 식별하기 위한 근거입니다.</p></div>
      <div class="authority-grid">${[
        ["생성", boundary.can_generate],
        ["평가", boundary.can_evaluate],
        ["튜닝", boundary.can_tune],
        ["승격", boundary.can_promote],
        ["본선 연결", boundary.wired_to_active_strategy_search],
      ].map(([label, value]) => `<article><span>${label}</span><b class="${value ? "yes" : "no"}">${boolLabel(value)}</b></article>`).join("")}</div>
      <div class="artifact-table-wrap"><table class="artifact-table"><thead><tr><th>파일</th><th>원 실행 내 위치</th><th>Bytes</th><th>SHA-256</th></tr></thead><tbody>${(detail.artifacts || []).map((item) => `<tr><td>${esc(item.name)}</td><td>${esc(item.relative_source)}</td><td>${esc(integer.format(item.bytes))}</td><td>${esc(item.sha256)}</td></tr>`).join("")}</tbody></table></div>
      <div class="limitation-list"><b>해석 제한</b><ul>${(detail.limitations || []).map((item) => `<li>${esc(item)}</li>`).join("")}</ul></div>
      <details class="raw-config"><summary>이 실행의 전체 detail JSON 보기</summary><pre>${esc(JSON.stringify(detail, null, 2))}</pre></details>
    </section>`;
  }

  function normalizeProposal(item) {
    return item.strategy || item;
  }

  function proposalId(item) {
    const spec = normalizeProposal(item);
    return spec.hypothesis_id || spec.proposal_id;
  }

  function proposalMeta(item) {
    const spec = normalizeProposal(item);
    const counts = item.profit_symbol_count !== undefined
      ? `profit symbols ${item.profit_symbol_count} / selected ${item.selected_symbol_count}`
      : spec.hypothesis_id
        ? `${(spec.observed_clues || []).length} clues · ${spec.profit_source?.primary || "수익 원천 미상"}`
      : `${spec.execution?.entry_mode || "—"} → ${spec.execution?.exit_mode || "—"}`;
    return { spec, counts };
  }

  function filteredProposals(proposals) {
    const query = state.proposalSearch.trim().toLowerCase();
    if (!query) return proposals.map((item, originalIndex) => ({ item, originalIndex }));
    return proposals
      .map((item, originalIndex) => ({ item, originalIndex }))
      .filter(({ item }) => {
        const spec = normalizeProposal(item);
        return [proposalId(spec), spec.thesis, spec.hypothesis, spec.title, spec.tradingview_family, spec.lob_hypothesis_id]
          .join(" ")
          .toLowerCase()
          .includes(query);
      });
  }

  function renderProposalBrowser(proposals) {
    const root = $("#proposalList");
    if (!root) return;
    const visible = filteredProposals(proposals);
    if (!visible.length) {
      root.innerHTML = '<div class="repo-loader">검색 결과가 없습니다.</div>';
      $("#proposalDetail").innerHTML = '<div class="repo-loader">후보를 선택하세요.</div>';
      return;
    }
    if (!visible.some((row) => row.originalIndex === state.activeProposal)) {
      state.activeProposal = visible[0].originalIndex;
    }
    root.innerHTML = visible.map(({ item, originalIndex }) => {
      const { spec, counts } = proposalMeta(item);
      return `<button class="proposal-card${originalIndex === state.activeProposal ? " active" : ""}" type="button" data-proposal-index="${originalIndex}"><span>PROPOSAL ${String(originalIndex + 1).padStart(2, "0")}</span><strong>${esc(proposalId(spec))}</strong><small>${esc(counts)}</small></button>`;
    }).join("");
    $$(".proposal-card", root).forEach((button) => {
      button.addEventListener("click", () => {
        state.activeProposal = Number(button.dataset.proposalIndex);
        renderProposalBrowser(proposals);
        replaceQuery({ proposal: proposalId(proposals[state.activeProposal]) });
      });
    });
    renderProposalDetail(proposals[state.activeProposal]);
  }

  function thresholdLabel(value) {
    if (value && typeof value === "object") {
      const preferred = value.default ?? value.min ?? value.max;
      return `${compactValue(preferred)} [${compactValue(value.min)}–${compactValue(value.max)}]`;
    }
    return compactValue(value);
  }

  function conditionList(conditions) {
    if (!conditions?.length) return "<li>조건 없음</li>";
    return conditions.map((item) => `<li>${esc(item.feature)} ${esc(item.op)} ${esc(thresholdLabel(item.threshold))}</li>`).join("");
  }

  function renderProposalDetail(item) {
    const root = $("#proposalDetail");
    if (!root || !item) return;
    const { spec, counts } = proposalMeta(item);
    if (spec.hypothesis_id) {
      const list = (values, fallback = "기록 없음") => (values?.length ? values : [fallback])
        .map((value) => `<li>${esc(value)}</li>`).join("");
      root.innerHTML = `<header class="proposal-detail-head"><div><span>${esc(spec.lob_hypothesis_id || "IDEA-STAGE HYPOTHESIS")}</span><h4>${esc(spec.hypothesis_id)}</h4></div><i class="execution-chip">가설 전용 · 미구현</i></header>
        <p class="proposal-hypothesis"><b>${esc(spec.title)}</b><br>${esc(spec.thesis)}</p>
        <div class="proposal-columns">
          <section><h5>관측 근거</h5><ul>${list((spec.observed_clues || []).map((row) => `${row.feature} · ${row.direction} · ${row.observation}`))}</ul></section>
          <section><h5>진짜 수익 원천</h5><ul><li>${esc(spec.profit_source?.primary || "미상")} · ${esc(spec.profit_source?.rationale || "기록 없음")}</li></ul></section>
          <section><h5>Market chain</h5><ol>${list(spec.market_chain)}</ol></section>
          <section><h5>Execution chain 가정</h5><ol>${list(spec.execution_chain_assumptions)}</ol></section>
          <section><h5>다른 설명</h5><ul>${list(spec.alternative_explanations)}</ul></section>
          <section><h5>실패 모드</h5><ul>${list(spec.failure_modes)}</ul></section>
          <section><h5>반증에 필요한 관측</h5><ul>${list(spec.falsification_requirements)}</ul></section>
          <section><h5>명세 전에 부족한 정보</h5><ul>${list(spec.missing_information, "없음")}</ul></section>
        </div>
        <p><a class="small-btn" href="hypothesis-validation-runs.html?hypothesis=${esc(encodeURIComponent(`${state.activeRecord?.run_id || ""}::${spec.hypothesis_id}`))}">이 가설의 경제성·가격·체결 검증 보기 →</a></p>
        <details class="raw-config"><summary>Hypothesis JSON 원문</summary><pre>${esc(JSON.stringify(spec, null, 2))}</pre></details>`;
      return;
    }
    const groups = [];
    groups.push(`<section class="condition-group"><span>REGIME</span><ul>${conditionList(spec.regime)}</ul></section>`);
    (spec.steps || []).forEach((step, index) => {
      groups.push(`<section class="condition-group"><span>STEP ${index + 1}</span><ul>${conditionList(step)}</ul></section>`);
    });
    const exitItems = Object.entries(spec.exit || {});
    root.innerHTML = `<header class="proposal-detail-head"><div><span>${esc(spec.tradingview_family || spec.lob_hypothesis_id || "STRATEGY PROPOSAL")}</span><h4>${esc(spec.proposal_id)}</h4></div><i class="execution-chip">${esc(spec.execution?.entry_mode || "—")} → ${esc(spec.execution?.exit_mode || "—")}</i></header>
      ${item.profit_symbol_count !== undefined ? `<div class="proposal-hypothesis"><b>역사 선택 집계:</b> ${esc(counts)}. 당시 전체 입력 Profile과 결과 원장이 없어 현재 성과로 재판정할 수 없습니다.</div>` : ""}
      <p class="proposal-hypothesis">${esc(spec.hypothesis || "가설 설명이 남아 있지 않습니다.")}</p>
      <div class="condition-groups">${groups.join("")}</div>
      <div class="exit-grid">${exitItems.map(([key, value]) => `<article><span>${esc(key)}</span><b>${esc(thresholdLabel(value))}</b></article>`).join("")}</div>
      <div class="proposal-columns">
        <section><h5>예상 실패 모드</h5><ul>${(spec.expected_failure_modes || ["원 실패 모드 기록 없음"]).map((value) => `<li>${esc(value)}</li>`).join("")}</ul></section>
        <section><h5>검증 계획</h5><ul>${(spec.validator_plan || ["원 검증 계획 기록 없음"]).map((value) => `<li>${esc(value)}</li>`).join("")}</ul></section>
      </div>
      <p><a class="small-btn" href="hypothesis-validation-runs.html?hypothesis=${esc(encodeURIComponent(`${state.activeRecord?.run_id || ""}::${spec.proposal_id || ""}`))}">이 가설의 경제성·가격·체결 검증 보기 →</a></p>
      ${item.code ? `<section class="generated-code-panel"><header><div><span>CATALOG-GROUNDED PYTHON</span><b>${esc(item.code.status || "—")}</b></div><small>반복 ${esc(item.code.iterations?.length || 0)}회 · ${esc(String(item.code.final_source_sha256 || "—").slice(0, 16))}</small></header>
        ${item.code.source ? `<details open><summary>최종 Python 원본 보기</summary><pre><code>${esc(item.code.source)}</code></pre></details>` : `<p>검증을 통과한 최종 소스가 없습니다.</p>`}
        <details><summary>코드 생성 → 피드백 → 보완 기록</summary><pre>${esc(JSON.stringify({ iterations: item.code.iterations, feedback: item.code.feedback, authority_boundary: item.code.authority_boundary }, null, 2))}</pre></details>
      </section>` : `<section class="generated-code-panel empty"><b>아직 연결된 Python 소스가 없습니다.</b></section>`}
      <details class="raw-config"><summary>StrategySpec JSON 원문</summary><pre>${esc(JSON.stringify(spec, null, 2))}</pre></details>`;
  }

  function wireProposalBrowser(proposals) {
    const input = $("#proposalSearch");
    if (!input) return;
    input.value = state.proposalSearch;
    input.addEventListener("input", () => {
      state.proposalSearch = input.value;
      renderProposalBrowser(proposals);
    });
    renderProposalBrowser(proposals);
  }

  function renderTraced(detail) {
    const params = new URLSearchParams(window.location.search);
    const requestedRegion = params.get("region");
    const requestedProposal = params.get("proposal");
    state.activeRegion = Math.max(0, detail.regions.findIndex((row) => row.region_id === requestedRegion));
    state.activeProposal = Math.max(0, detail.generation.proposals.findIndex((row) => proposalId(row) === requestedProposal));
    state.proposalSearch = "";
    const root = $("#runDetail");
    root.innerHTML = `${detailHead(detail)}${tabs([
      { id: "input", label: "입력값·실행 흐름" },
      { id: "regions", label: "수익구간 가격경로" },
      { id: "profile", label: "Feature Profile" },
      { id: "proposals", label: "생성 결과" },
      { id: "provenance", label: "출처·권한" },
    ])}
      <div class="detail-panel active" data-panel="input">${renderInputPanel(detail)}</div>
      <div class="detail-panel" data-panel="regions">${renderRegionsPanel(detail)}</div>
      <div class="detail-panel" data-panel="profile">${renderProfilePanel(detail)}</div>
      <div class="detail-panel" data-panel="proposals">${renderProposalsPanel(detail)}</div>
      <div class="detail-panel" data-panel="provenance">${renderProvenancePanel(detail)}</div>`;
    wireTabs(root);
    wireRegions(detail);
    wireProposalBrowser(detail.generation.proposals);
    fetchJson(detail.overview_url)
      .then((overview) => drawOverview(overview, detail))
      .catch((error) => {
        $("#overviewChart").replaceWith(errorBox(`전체 날짜 가격경로: ${error.message}`));
      });
    setActiveRegion(state.activeRegion, false);
  }

  function errorBox(message) {
    const div = document.createElement("div");
    div.className = "repo-error";
    div.textContent = message;
    return div;
  }

  function wireRegions(detail) {
    const select = $("#regionSelect");
    select.value = String(state.activeRegion);
    select.addEventListener("change", () => setActiveRegion(Number(select.value), true));
    $("#previousRegion").addEventListener("click", () => setActiveRegion(state.activeRegion - 1, true));
    $("#nextRegion").addEventListener("click", () => setActiveRegion(state.activeRegion + 1, true));
    const search = $("#regionFeatureSearch");
    const sort = $("#regionFeatureSort");
    search.addEventListener("input", () => {
      state.featureSearch = search.value;
      renderRegionFeatures(detail.regions[state.activeRegion]);
    });
    sort.addEventListener("change", () => {
      state.featureSort = sort.value;
      renderRegionFeatures(detail.regions[state.activeRegion]);
    });
  }

  function setActiveRegion(index, updateUrl = true) {
    const detail = state.detail;
    if (!detail?.regions?.length) return;
    state.activeRegion = Math.max(0, Math.min(detail.regions.length - 1, index));
    const region = detail.regions[state.activeRegion];
    const select = $("#regionSelect");
    if (select) select.value = String(state.activeRegion);
    $("#previousRegion").disabled = state.activeRegion === 0;
    $("#nextRegion").disabled = state.activeRegion === detail.regions.length - 1;
    $("#regionRank").textContent = `REGION ${String(state.activeRegion + 1).padStart(2, "0")} / ${String(detail.regions.length).padStart(2, "0")}`;
    $("#regionChartTitle").textContent = `${region.start_time} · tick ${integer.format(region.start_tick)}–${integer.format(region.end_tick)}`;
    $("#regionMetrics").innerHTML = [
      ["시작", region.start_time, `tick ${integer.format(region.start_tick)}`],
      ["label 구간", `${region.length} ticks`, `끝 ${integer.format(region.end_tick)}`],
      ["최적 청산", `${region.oracle_hold_ticks} ticks`, `tick ${integer.format(region.oracle_exit_tick)}`],
      ["label 순수익", signed(region.label_net_bps, " bps"), "23 bps 비용 차감"],
      ["MFE", signed(region.oracle_mfe_bps, " bps"), "미래 최대 유리"],
      ["MAE", signed(region.oracle_mae_bps, " bps"), "미래 최대 불리"],
    ].map(([label, value, note], metricIndex) => `<article><span>${esc(label)}</span><b class="${metricIndex === 3 || metricIndex === 4 ? "pos" : metricIndex === 5 ? "neg" : ""}">${esc(value)}</b><span>${esc(note)}</span></article>`).join("");
    renderRegionFeatures(region);
    $$(".overview-region").forEach((node) => node.classList.toggle("active", Number(node.dataset.regionIndex) === state.activeRegion));
    const chart = $("#regionChart");
    chart.replaceChildren();
    const loader = svgNode("text", { x: 560, y: 210, "text-anchor": "middle", class: "chart-axis-text" });
    loader.textContent = "선택 구간 가격경로를 불러오는 중…";
    chart.append(loader);
    fetchJson(region.window_url)
      .then((payload) => {
        if (state.detail === detail && detail.regions[state.activeRegion].region_id === payload.region_id) drawRegion(payload);
      })
      .catch((error) => chart.replaceWith(errorBox(`선택 구간 가격경로: ${error.message}`)));
    if (updateUrl) replaceQuery({ region: region.region_id });
  }

  function renderRegionFeatures(region) {
    const root = $("#regionFeatureRows");
    if (!root) return;
    const query = state.featureSearch.trim().toLowerCase();
    const rows = (region.feature_values || []).filter((row) => row.feature.toLowerCase().includes(query));
    rows.sort((left, right) => {
      if (state.featureSort === "name") return left.feature.localeCompare(right.feature);
      if (state.featureSort === "entry") return Math.abs(Number(right.entry_value) || 0) - Math.abs(Number(left.entry_value) || 0);
      return Math.abs(Number(right.delta_iqr_norm) || 0) - Math.abs(Number(left.delta_iqr_norm) || 0);
    });
    root.innerHTML = rows.length
      ? rows.map((row) => featureSummaryRow(row, true)).join("")
      : '<tr><td colspan="6">검색 결과가 없습니다.</td></tr>';
  }

  function chartScales(points, width, height, margin, fields) {
    const ticks = points.map((point) => Number(point.i));
    const prices = points.flatMap((point) => fields.map((field) => Number(point[field]))).filter(Number.isFinite);
    const minTick = Math.min(...ticks);
    const maxTick = Math.max(...ticks);
    let minPrice = Math.min(...prices);
    let maxPrice = Math.max(...prices);
    const pricePadding = Math.max((maxPrice - minPrice) * 0.08, maxPrice * 0.00015, 1);
    minPrice -= pricePadding;
    maxPrice += pricePadding;
    const x = (tick) => margin.left + ((Number(tick) - minTick) / Math.max(1, maxTick - minTick)) * (width - margin.left - margin.right);
    const y = (price) => margin.top + ((maxPrice - Number(price)) / Math.max(1, maxPrice - minPrice)) * (height - margin.top - margin.bottom);
    return { x, y, minTick, maxTick, minPrice, maxPrice };
  }

  function drawGrid(svg, scales, width, height, margin, points) {
    for (let index = 0; index <= 4; index += 1) {
      const ratio = index / 4;
      const y = margin.top + ratio * (height - margin.top - margin.bottom);
      const price = scales.maxPrice - ratio * (scales.maxPrice - scales.minPrice);
      svg.append(svgNode("line", { x1: margin.left, x2: width - margin.right, y1: y, y2: y, class: "chart-grid-line" }));
      appendSvgText(svg, integer.format(price), { x: margin.left - 9, y: y + 4, "text-anchor": "end", class: "chart-axis-text" });
    }
    for (let index = 0; index <= 5; index += 1) {
      const ratio = index / 5;
      const tick = scales.minTick + ratio * (scales.maxTick - scales.minTick);
      const point = points.reduce((best, row) => Math.abs(row.i - tick) < Math.abs(best.i - tick) ? row : best, points[0]);
      const x = scales.x(point.i);
      svg.append(svgNode("line", { x1: x, x2: x, y1: margin.top, y2: height - margin.bottom, class: "chart-grid-line" }));
      appendSvgText(svg, point.time, { x, y: height - 14, "text-anchor": index === 0 ? "start" : index === 5 ? "end" : "middle", class: "chart-axis-text" });
    }
  }

  const linePath = (points, x, y, field) => points.map((point, index) => `${index ? "L" : "M"}${x(point.i).toFixed(2)},${y(point[field]).toFixed(2)}`).join(" ");

  function installChartHover({ svg, tooltip, points, scales, fields, width, height, margin }) {
    const hover = svgNode("line", { y1: margin.top, y2: height - margin.bottom, class: "hover-line" });
    hover.hidden = true;
    svg.append(hover);
    const circles = fields.map(({ field, color }) => {
      const circle = svgNode("circle", { r: 4, fill: color, stroke: "#fff", "stroke-width": 2 });
      circle.hidden = true;
      svg.append(circle);
      return { field, circle };
    });
    svg.addEventListener("mousemove", (event) => {
      const rect = svg.getBoundingClientRect();
      const svgX = ((event.clientX - rect.left) / rect.width) * width;
      const targetTick = scales.minTick + ((svgX - margin.left) / (width - margin.left - margin.right)) * (scales.maxTick - scales.minTick);
      const point = points.reduce((best, row) => Math.abs(row.i - targetTick) < Math.abs(best.i - targetTick) ? row : best, points[0]);
      const x = scales.x(point.i);
      hover.hidden = false;
      hover.setAttribute("x1", x);
      hover.setAttribute("x2", x);
      circles.forEach(({ field, circle }) => {
        circle.hidden = false;
        circle.setAttribute("cx", x);
        circle.setAttribute("cy", scales.y(point[field]));
      });
      tooltip.hidden = false;
      tooltip.innerHTML = `<b>${esc(point.time)}</b><br>tick ${integer.format(point.i)}${fields.map(({ field, label }) => `<br>${esc(label)} ${integer.format(point[field])}원`).join("")}`;
      const localX = event.clientX - rect.left;
      const localY = event.clientY - rect.top;
      tooltip.style.left = `${Math.min(rect.width - 145, Math.max(4, localX + 12))}px`;
      tooltip.style.top = `${Math.max(4, localY - 54)}px`;
    });
    svg.addEventListener("mouseleave", () => {
      hover.hidden = true;
      circles.forEach(({ circle }) => { circle.hidden = true; });
      tooltip.hidden = true;
    });
  }

  function drawOverview(payload, detail) {
    const svg = $("#overviewChart");
    if (!svg) return;
    svg.replaceChildren();
    const width = 1120;
    const height = 300;
    const margin = { left: 68, right: 26, top: 24, bottom: 43 };
    const points = payload.points;
    const scales = chartScales(points, width, height, margin, ["mid"]);
    drawGrid(svg, scales, width, height, margin, points);
    detail.regions.forEach((region, index) => {
      const x1 = scales.x(region.start_tick);
      const x2 = scales.x(region.end_tick);
      const rect = svgNode("rect", {
        x: x1,
        y: margin.top,
        width: Math.max(4, x2 - x1),
        height: height - margin.top - margin.bottom,
        class: `overview-region${index === state.activeRegion ? " active" : ""}`,
        "data-region-index": index,
      });
      rect.addEventListener("click", () => setActiveRegion(index, true));
      svg.append(rect);
    });
    svg.append(svgNode("path", { d: linePath(points, scales.x, scales.y, "mid"), class: "overview-mid" }));
    detail.regions.forEach((region, index) => {
      appendSvgText(svg, String(index + 1), { x: scales.x(region.start_tick) + 4, y: margin.top + 13, fill: "#175cd3", "font-size": 9, "font-weight": 850 });
    });
    installChartHover({
      svg,
      tooltip: $("#overviewTooltip"),
      points,
      scales,
      fields: [{ field: "mid", label: "MID", color: "#344054" }],
      width,
      height,
      margin,
    });
  }

  function drawRegion(payload) {
    const svg = $("#regionChart");
    if (!svg) return;
    svg.replaceChildren();
    const width = 1120;
    const height = 430;
    const margin = { left: 68, right: 28, top: 42, bottom: 48 };
    const points = payload.points;
    const scales = chartScales(points, width, height, margin, ["bid", "ask"]);
    drawGrid(svg, scales, width, height, margin, points);
    const startX = scales.x(payload.start_tick);
    const endX = scales.x(payload.end_tick);
    const exitX = scales.x(payload.oracle_exit_tick);
    svg.append(svgNode("rect", { x: startX, y: margin.top, width: Math.max(1, endX - startX), height: height - margin.top - margin.bottom, class: "region-band" }));
    svg.append(svgNode("rect", { x: endX, y: margin.top, width: Math.max(0, exitX - endX), height: height - margin.top - margin.bottom, class: "oracle-tail" }));
    svg.append(svgNode("path", { d: linePath(points, scales.x, scales.y, "ask"), class: "region-ask" }));
    svg.append(svgNode("path", { d: linePath(points, scales.x, scales.y, "bid"), class: "region-bid" }));
    [
      [startX, "start", "시작"],
      [endX, "end", "label 끝"],
      [exitX, "exit", "oracle 청산"],
    ].forEach(([x, kind, label]) => {
      svg.append(svgNode("line", { x1: x, x2: x, y1: margin.top, y2: height - margin.bottom, class: `event-line ${kind}` }));
      appendSvgText(svg, label, { x: x + 5, y: margin.top - 12, class: `event-text ${kind}` });
    });
    installChartHover({
      svg,
      tooltip: $("#regionTooltip"),
      points,
      scales,
      fields: [
        { field: "bid", label: "BID", color: "#147d78" },
        { field: "ask", label: "ASK", color: "#e27452" },
      ],
      width,
      height,
      margin,
    });
  }

  function renderClusterScope(detail) {
    const scope = detail.core_scope || {};
    const records = scope.symbol_records || [];
    const retryHistory = detail.generation?.retry_history || [];
    const batchEvents = detail.batch_events || [];
    const profileConfig = detail.input?.profile_config || {};
    const generationConfig = detail.input?.generation_config || {};
    const hypothesisOnly = detail.generation?.output_contract === "hypothesis_generation_only";
    const horizon = detail.horizon || profileConfig.horizon || {};
    const horizonLabel = horizon.key || (horizon.kind === "seconds" ? `S${horizon.value}` : `T${horizon.value ?? "—"}`);
    const shape = detail.horizon_statistics || {};
    const shapeQ = shape.quantiles || {};
    return `<section class="repo-panel">
      <div class="repo-panel-head"><div><span class="panel-kicker">CORE CLUSTER INPUT · ${esc(horizonLabel)}</span><h3>${esc(detail.cluster_id)} 핵심 종목 처리 원장</h3></div><p>${esc(horizonLabel)} 미래 수익구간의 종목별 Feature Profile 상태를 먼저 남긴 뒤, 완료된 Profile만 종목당 상한을 적용해 통합했습니다.</p></div>
      <div class="pipeline-strip">
        <article><span>01</span><b>Core symbols</b><small>${integer.format(scope.requested_symbols)}개 · ${esc(horizonLabel)}</small></article>
        <article><span>02</span><b>Symbol Profile</b><small>${integer.format(scope.completed_symbol_profiles)} COMPLETED</small></article>
        <article><span>03</span><b>Balanced pool</b><small>symbol cap ${integer.format(profileConfig.max_profit_entries_per_symbol)}</small></article>
        <article><span>04</span><b>Generation Agent</b><small>${esc(generationConfig.model)} · ${esc(generationConfig.reasoning_effort)}</small></article>
        <article><span>05</span><b>${hypothesisOnly ? "Hypothesis" : "StrategySpec"}</b><small>${integer.format(detail.generation.candidate_count)} candidates</small></article>
      </div>
      <div class="historical-meta">
        <article><span>Profile 완료</span><b>${integer.format(scope.completed_symbol_profiles)}</b></article>
        <article><span>Profile 기여</span><b>${integer.format(scope.contributing_symbols)}</b></article>
        <article><span>NO_PROFILE</span><b>${integer.format(scope.no_profile_symbols)}</b></article>
        <article><span>FAILED</span><b>${integer.format(scope.failed_symbols)}</b></article>
      </div>
      ${shape.region_count !== undefined ? `<div class="historical-meta horizon-shape">
        <article><span>${esc(horizonLabel)} 수익구간</span><b>${integer.format(shape.region_count)}</b></article>
        <article><span>최초 순수익 p50</span><b>${fmt(shapeQ.first_profit_hold_seconds?.p50, "초")}</b></article>
        <article><span>사후 최적 보유 p50</span><b>${fmt(shapeQ.oracle_hold_seconds?.p50, "초")}</b></article>
        <article><span>끝까지 수익 유지</span><b>${fmt((shape.fixed_horizon_positive_rate_conditional || 0) * 100, "%")}</b></article>
      </div><div class="limitation-list"><b>보유시간 통계 해석</b><ul><li>미래에 한 번이라도 비용 차감 순수익이 난 구간만 먼저 선택한 조건부 기술통계입니다.</li><li>사후 최적 보유시간은 live 청산 규칙이나 OOS 성과가 아닙니다.</li></ul></div>` : ""}
      ${retryHistory.length ? `<div class="historical-empty"><span>!</span><div><h3>보존된 Generation 실패 시도 ${integer.format(retryHistory.length)}건</h3><p>실패 응답을 덮어쓰지 않고 별도 attempt로 남긴 뒤 검증 피드백을 포함해 재시도했습니다. 현재 후보는 성공한 최종 시도의 결과입니다.</p><div class="feature-table-wrap"><table class="feature-table"><thead><tr><th>시도</th><th>상태</th><th>소요</th><th>오류 유형</th><th>원인</th></tr></thead><tbody>${retryHistory.map((row) => `<tr><td><code>${esc(row.attempt_id)}</code></td><td>${esc(row.status)}</td><td>${number.format(row.elapsed_seconds || 0)}초</td><td>${esc(row.error_type || "—")}</td><td>${esc(row.error || "기록 없음")}</td></tr>`).join("")}</tbody></table></div></div></div>` : ""}
      ${batchEvents.map((event) => `<div class="historical-empty"><span>!</span><div><h3>${esc(event.status)}</h3><p>${esc(event.reason)}</p><p>미완료 시도 ${integer.format(event.observed_incomplete_attempts?.length || 0)}건을 별도 원장에 보존했고, 완료 manifest에는 영향이 없습니다. 이후 directory lock을 추가했습니다.</p></div></div>`).join("")}
      <div class="feature-table-wrap"><table class="feature-table"><thead><tr><th>종목</th><th>수익구간</th><th>Profile 상태</th><th>Profit</th><th>Baseline</th><th>기여 Profit</th></tr></thead><tbody>${records.map((row) => {
        const selected = scope.selected_counts?.[row.symbol] || {};
        return `<tr><td>${esc(row.symbol)}</td><td>${integer.format(row.profit_regions || 0)}</td><td>${esc(row.profile_status)}</td><td>${integer.format(row.profit_entries || 0)}</td><td>${integer.format(row.baseline_entries || 0)}</td><td>${integer.format(selected.profit_selected || 0)}</td></tr>`;
      }).join("")}</tbody></table></div>
    </section>`;
  }

  function renderCluster(detail) {
    const params = new URLSearchParams(window.location.search);
    const requestedProposal = params.get("proposal");
    state.activeProposal = Math.max(0, detail.generation.proposals.findIndex((row) => proposalId(row) === requestedProposal));
    state.proposalSearch = "";
    const root = $("#runDetail");
    root.innerHTML = `${detailHead(detail)}${tabs([
      { id: "scope", label: "핵심 종목·상태" },
      { id: "profile", label: "종목군 Feature Profile" },
      { id: "proposals", label: `생성 가설 ${detail.generation.proposals.length}개` },
      { id: "provenance", label: "출처·권한" },
    ])}
      <div class="detail-panel active" data-panel="scope">${renderClusterScope(detail)}</div>
      <div class="detail-panel" data-panel="profile">${renderProfilePanel(detail)}</div>
      <div class="detail-panel" data-panel="proposals">${renderProposalsPanel(detail)}</div>
      <div class="detail-panel" data-panel="provenance">${renderProvenancePanel(detail)}</div>`;
    wireTabs(root);
    wireProposalBrowser(detail.generation.proposals);
  }

  function renderHistorical(detail) {
    state.activeProposal = 0;
    state.proposalSearch = "";
    const root = $("#runDetail");
    const proposals = detail.proposals || [];
    root.innerHTML = `${detailHead(detail, true)}${tabs([
      { id: "missing", label: "남아 있는 범위" },
      { id: "outputs", label: `StrategySpec ${proposals.length}개` },
      { id: "raw", label: "원문·출처" },
    ])}
      <div class="detail-panel active" data-panel="missing"><section class="repo-panel">
        <div class="historical-empty"><span>!</span><div><h3>가격경로와 입력 Profile을 다시 연결할 수 없습니다</h3><p>이 묶음은 Git 이력에서 StrategySpec 출력만 회수했습니다. 없는 근거를 현재 데이터로 소급 생성하지 않고, 결손 상태 그대로 보입니다.</p><div class="missing-chips">${(detail.missing || []).map((item) => `<code>${esc(item)}</code>`).join("")}</div></div></div>
        <div class="historical-meta"><article><span>남은 후보</span><b>${integer.format(proposals.length)} StrategySpecs</b></article><article><span>Source commit</span><b>${esc(detail.source_commit || "—")}</b></article><article><span>Selection rule</span><b>${esc(detail.selection_rule || "기록 없음")}</b></article></div>
      </section></div>
      <div class="detail-panel" data-panel="outputs">${renderProposalsPanel({ generation: { proposals } }, proposals)}</div>
      <div class="detail-panel" data-panel="raw"><section class="repo-panel"><div class="repo-panel-head"><div><span class="panel-kicker">RECOVERED SOURCE</span><h3>회수된 묶음 원문</h3></div><p>현재 성과 원장이 아니라 당시 출력 보존본입니다.</p></div><pre class="raw-json">${esc(JSON.stringify(detail, null, 2))}</pre></section></div>`;
    wireTabs(root);
    wireProposalBrowser(proposals);
  }

  async function selectRun(record, preserveSelection = false) {
    state.activeRecord = record;
    state.detail = null;
    renderRunList();
    replaceQuery({
      run: record.run_id,
      region: preserveSelection ? new URLSearchParams(window.location.search).get("region") : null,
      proposal: preserveSelection ? new URLSearchParams(window.location.search).get("proposal") : null,
      tab: preserveSelection ? new URLSearchParams(window.location.search).get("tab") : null,
    });
    $("#runDetail").innerHTML = '<div class="repo-loader large">선택 실행을 불러오는 중…</div>';
    try {
      const detail = await fetchJson(record.detail_url);
      if (state.activeRecord?.run_id !== record.run_id) return;
      state.detail = detail;
      if (record.kind === "traced_generation_run") renderTraced(detail);
      else if (record.kind === "cluster_generation_run") renderCluster(detail);
      else renderHistorical(detail);
    } catch (error) {
      $("#runDetail").innerHTML = `<div class="repo-error">상세 기록을 불러오지 못했습니다: ${esc(error.message)}</div>`;
    }
  }

  function wireCatalogControls() {
    $("#runSearch").addEventListener("input", (event) => {
      state.runSearch = event.target.value;
      renderRunList();
    });
    $$(".run-filter button").forEach((button) => {
      button.addEventListener("click", () => {
        state.runKind = button.dataset.kind;
        $$(".run-filter button").forEach((node) => node.classList.toggle("active", node === button));
        renderRunList();
      });
    });
  }

  async function init() {
    attachChrome();
    wireCatalogControls();
    try {
      state.catalog = await fetchJson(DATA_URL);
      if (state.catalog.schema !== "feature_profile_generation_repository.v1") {
        throw new Error(`지원하지 않는 catalog schema: ${state.catalog.schema}`);
      }
      renderCatalogStats();
      const requested = new URLSearchParams(window.location.search).get("run");
      const initial = state.catalog.runs.find((record) => record.run_id === requested) || state.catalog.runs[0];
      renderRunList();
      if (initial) await selectRun(initial, true);
      else $("#runDetail").innerHTML = '<div class="repo-loader large">저장된 실행이 없습니다.</div>';
    } catch (error) {
      $("#runList").innerHTML = `<div class="repo-error">실행 원장을 불러오지 못했습니다: ${esc(error.message)}</div>`;
      $("#runDetail").innerHTML = '<div class="repo-error">결과 저장소 데이터를 확인할 수 없습니다.</div>';
    }
  }

  init();
})();
