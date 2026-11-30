(() => {
  "use strict";

  const DATA_URL = "hypothesis-code-agent-runs.json?v=20260805-v3";
  const state = { data: null, clusterIndex: 0, variantIndex: 0 };
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const integer = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 0 });

  function esc(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#039;");
  }

  function num(value, digits = 2) {
    const number = Number(value);
    return Number.isFinite(number) ? number.toLocaleString("ko-KR", { maximumFractionDigits: digits }) : "—";
  }

  function pct(value, digits = 1) {
    const number = Number(value);
    return Number.isFinite(number) ? `${(number * 100).toFixed(digits)}%` : "—";
  }

  function renderTop() {
    const counts = state.data.counts;
    $("#codeCount").textContent = integer.format(counts.codes_generated);
    $("#executedCount").textContent = integer.format(counts.oos_executed_variants);
    $("#positiveCount").textContent = integer.format(counts.oos_positive_variants);
    $("#tradeCount").textContent = integer.format(counts.trade_observations);
    $("#generatedAt").textContent = `${state.data.contract.backtest_dates.join(" · ")} · ${state.data.generated_at}`;
    $("#verdictText").textContent = `${state.data.judgment.execution} ${state.data.judgment.profitability} ${state.data.judgment.overlap}`;
    $("#runRoot").textContent = state.data.run_root.split("/").at(-1);
    const comparison = state.data.previous_run_comparison;
    if (comparison) {
      const previous = comparison.previous;
      const current = comparison.current;
      $("#rerunComparison").innerHTML = `
        <article><b>v1 기술 실패</b><p>${integer.format(previous.oos_failed_variants)} / ${integer.format(previous.codes_generated)}</p></article>
        <article><b>현재 실행 기술 실패</b><p>${integer.format(current.oos_failed_variants)} / ${integer.format(current.codes_generated)}</p></article>
        <article><b>동일 프롬프트</b><p>${state.data.contract.first_attempt_prompt_audit.same_prompt_within_every_cluster ? "MK별 5/5 확인" : "불일치"}</p></article>
        <article><b>봉인 전 재작성</b><p>${integer.format(current.codes_revised_before_freeze)}개 코드</p></article>
        <article><b>성과 피드백</b><p>${comparison.profitability_used_for_regeneration ? "사용" : "미사용"}</p></article>`;
      $("#rerunReason").textContent = comparison.reason;
    } else {
      $("#rerunSection").hidden = true;
    }
  }

  function renderClusterTabs() {
    const root = $("#clusterTabs");
    root.innerHTML = state.data.clusters.map((cluster, index) => `
      <button type="button" role="tab" aria-selected="${index === state.clusterIndex}" class="${index === state.clusterIndex ? "active" : ""}" data-cluster-index="${index}">${esc(cluster.cluster_id)}</button>
    `).join("");
    $$('[data-cluster-index]', root).forEach((button) => button.addEventListener("click", () => {
      state.clusterIndex = Number(button.dataset.clusterIndex);
      state.variantIndex = 0;
      renderClusterTabs();
      renderCluster();
    }));
  }

  function scoreTable(cluster) {
    return `<details class="score-fold"><summary>가설 3개 중 이 가설을 고른 근거</summary>
      <p>${esc(cluster.selection_policy)}</p>
      <div class="table-wrap"><table class="result-table"><thead><tr><th>가설</th><th>점수</th><th>Catalog</th><th>지지</th><th>모순</th><th>패턴</th></tr></thead><tbody>
      ${cluster.candidate_scores.map((row) => `<tr><td><code>${esc(row.hypothesis_id)}</code></td><td>${num(row.score)}</td><td>${row.catalog_coverage_complete ? "완전" : `누락 ${esc((row.missing_catalog_features || []).join(", "))}`}</td><td>${integer.format(row.supporting_horizons)}</td><td>${integer.format(row.contradicting_horizons)}</td><td>${esc(row.horizon_pattern)}</td></tr>`).join("")}
      </tbody></table></div></details>`;
  }

  function variantTabs(cluster) {
    return `<div class="variant-tabs">${cluster.variants.map((variant, index) => `
      <button type="button" class="${index === state.variantIndex ? "active " : ""}${variant.status === "FAILED" ? "failed" : ""}" data-variant-index="${index}">${esc(variant.variant_id)} · ${esc(variant.lens.name)}</button>
    `).join("")}</div>`;
  }

  function statGrid(variant) {
    const stats = variant.backtest;
    return `<div class="stat-grid">
      <article><span>상태</span><b>${esc(variant.status)}</b></article>
      <article><span>거래</span><b>${integer.format(stats.trade_count)}</b></article>
      <article><span>평균 net</span><b>${num(stats.mean_net_bps, 3)} bps</b></article>
      <article><span>승률</span><b>${pct(stats.win_rate)}</b></article>
      <article><span>총 trade bps*</span><b>${num(stats.total_net_bps, 1)}</b></article>
      <article><span>실패 파티션</span><b>${integer.format(stats.partitions_failed)}</b></article>
    </div>`;
  }

  function ledgerTable(variant) {
    const rows = variant.ledger_preview;
    if (!rows.length) return '<div class="error-card">표시할 거래가 없습니다. 실행 실패이거나 실제 신호가 0건입니다.</div>';
    return `<div class="table-wrap"><table class="result-table"><thead><tr><th>종목</th><th>날짜</th><th>진입</th><th>청산</th><th>net bps</th><th>이유</th></tr></thead><tbody>
      ${rows.map((row) => `<tr><td>${esc(row.symbol)}</td><td>${esc(row.date)}</td><td>${esc(row.entry_local_time)}</td><td>${esc(row.exit_local_time)}</td><td>${num(row.net_bps, 3)}</td><td>${esc(row.exit_reason)}</td></tr>`).join("")}
    </tbody></table></div>`;
  }

  function variantDetail(cluster) {
    const variant = cluster.variants[state.variantIndex];
    const meta = variant.metadata;
    const errors = variant.errors.length ? `<div class="error-card"><b>실제 OOS 실행 실패</b>${variant.errors.map((row) => `<p>${integer.format(row.partitions)}개 파티션 · ${esc(row.error)}</p>`).join("")}</div>` : "";
    return `<article class="variant-panel">
      <div class="variant-head"><div><h4>${esc(variant.variant_id)} · ${esc(variant.lens.name)}</h4><p>${esc(variant.lens.instruction)}</p></div><span class="status-badge ${variant.status.toLowerCase()}">${esc(variant.status)}</span></div>
      ${statGrid(variant)}
      <div class="logic-grid">
        <article><h5>Entry logic · Code Agent 원본</h5><p>${esc(meta.entry_logic)}</p></article>
        <article><h5>Exit logic · Code Agent 원본</h5><p>${esc(meta.exit_logic)}</p></article>
        <article><h5>사용 Feature</h5><p>${esc((meta.features || []).join(" · "))}</p></article>
        <article><h5>고정 parameter</h5><pre>${esc(JSON.stringify(meta.parameters, null, 2))}</pre></article>
      </div>
      ${errors}
      <details class="code-fold"><summary>실제 생성 Python 원문 · SHA ${esc(variant.source_sha256.slice(0, 12))}</summary><pre><code>${esc(variant.source_code)}</code></pre></details>
      <details class="code-fold"><summary>거래 장부 미리보기</summary>${ledgerTable(variant)}</details>
      <p class="ledger-note">Agent 생성 ${integer.format(variant.attempt_count)}회 · * 총 trade bps는 여러 종목의 동시 거래 관측을 단순 합한 값이며 포트폴리오 수익이 아닙니다.</p>
    </article>`;
  }

  function overlapPanel(cluster) {
    const summary = cluster.overlap_summary;
    const overlap = cluster.overlap;
    return `<article class="overlap-panel">
      <h4>다섯 구현의 거래 중첩</h4><p>실패 구현은 성공 pair 중앙값에서 제외했습니다.</p>
      <div class="overlap-metrics">
        <article><span>성공 pair</span><b>${integer.format(summary.successful_pair_count)}</b></article>
        <article><span>진입 J 중앙값</span><b>${pct(summary.median_exact_entry_jaccard, 2)}</b></article>
        <article><span>보유구간 J 중앙값</span><b>${pct(summary.median_holding_interval_jaccard, 2)}</b></article>
        <article><span>성공 구현 전체 공통 진입</span><b>${integer.format(overlap.exact_entry_common_successful_variants)} / ${integer.format(overlap.exact_entry_union_successful_variants)}</b></article>
      </div>
      <div class="table-wrap"><table class="result-table"><thead><tr><th>Code A</th><th>Code B</th><th>상태</th><th>정확 진입 J</th><th>보유구간 J</th><th>A 거래 중 B구간과 겹침</th><th>B 거래 중 A구간과 겹침</th></tr></thead><tbody>
      ${overlap.pairwise.map((row) => `<tr><td>${esc(row.a)}</td><td>${esc(row.b)}</td><td>${esc(row.a_status)} / ${esc(row.b_status)}</td><td>${pct(row.exact_entry_jaccard, 2)}</td><td>${pct(row.holding_interval_jaccard, 2)}</td><td>${pct(row.a_trade_any_interval_overlap_rate, 1)}</td><td>${pct(row.b_trade_any_interval_overlap_rate, 1)}</td></tr>`).join("")}
      </tbody></table></div>
    </article>`;
  }

  function renderCluster() {
    const cluster = state.data.clusters[state.clusterIndex];
    const hypothesis = cluster.selected_hypothesis;
    const root = $("#clusterResult");
    root.innerHTML = `<div class="cluster-panel">
      <article class="hypothesis-card"><header><div><span class="cluster-id">${esc(cluster.cluster_id)} · ${esc(cluster.cluster_label)}</span><h3>${esc(hypothesis.title)}</h3></div><span class="source-badge">Generation Agent 가설 원본</span></header><p class="thesis">${esc(hypothesis.thesis)}</p>${scoreTable(cluster)}</article>
      <div>${variantTabs(cluster)}${variantDetail(cluster)}</div>
      ${overlapPanel(cluster)}
    </div>`;
    $$('[data-variant-index]', root).forEach((button) => button.addEventListener("click", () => {
      state.variantIndex = Number(button.dataset.variantIndex);
      renderCluster();
    }));
  }

  async function init() {
    try {
      const response = await fetch(DATA_URL, { cache: "no-store" });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const data = await response.json();
      if (data.schema !== "direct_hypothesis_code_experiment_page.v1") throw new Error(`예상하지 못한 schema: ${data.schema}`);
      state.data = data;
      renderTop();
      renderClusterTabs();
      renderCluster();
    } catch (error) {
      const node = $("#loadError");
      node.hidden = false;
      node.textContent = `결과를 불러오지 못했습니다: ${error.message}`;
      $("#clusterResult").innerHTML = "";
    }
  }

  init();
})();
