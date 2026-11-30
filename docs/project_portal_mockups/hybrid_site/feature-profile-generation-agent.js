(() => {
  "use strict";

  const DATA_URL = "feature-profile-generation-current.json?v=20260805-current1";
  const state = { data: null, clusterIndex: 0, hypothesisIndex: 0 };
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const integer = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 0 });
  const number = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 2 });

  function esc(value) {
    return String(value ?? "—")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#039;");
  }

  function fmt(value, suffix = "") {
    const numeric = Number(value);
    return Number.isFinite(numeric) ? `${number.format(numeric)}${suffix}` : "—";
  }

  function dateTime(value) {
    if (!value) return "기록 없음";
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString("ko-KR");
  }

  function directionLabel(value) {
    if (String(value).startsWith("higher")) return '<span class="direction-up">↑ 높음</span>';
    if (String(value).startsWith("lower")) return '<span class="direction-down">↓ 낮음</span>';
    return "—";
  }

  function renderHeader() {
    const data = state.data;
    $("#completedCount").textContent = integer.format(data.counts.completed_cluster_runs);
    $("#clusterCountNote").textContent = `${integer.format(data.counts.cluster_runs)}개 중`;
    $("#hypothesisCount").textContent = integer.format(data.counts.hypotheses);
    $("#auditCount").textContent = integer.format(data.counts.valid_audits);
    $("#generatedAt").textContent = `공개 데이터 생성 ${dateTime(data.generated_at)}`;
  }

  function renderClusterTabs() {
    const root = $("#clusterTabs");
    root.innerHTML = state.data.clusters.map((cluster, index) => `
      <button type="button" role="tab" aria-selected="${index === state.clusterIndex}" class="${index === state.clusterIndex ? "active" : ""}" data-cluster-index="${index}">
        ${esc(cluster.cluster_id)} · ${integer.format(cluster.hypotheses.length)}
      </button>`).join("");
    $$("button", root).forEach((button) => {
      button.addEventListener("click", () => {
        state.clusterIndex = Number(button.dataset.clusterIndex);
        state.hypothesisIndex = 0;
        renderClusterTabs();
        renderCluster();
      });
    });
  }

  function renderHorizonTable(cluster) {
    return `<div class="table-scroll"><table class="current-table">
      <thead><tr><th>Horizon</th><th>Profit 표본</th><th>Baseline</th><th>선별 Feature</th><th>NO CANDIDATE</th></tr></thead>
      <tbody>${cluster.horizons.map((row) => `<tr>
        <td><b>${esc(row.horizon_key)}</b></td>
        <td>${integer.format(row.n_profit_entries || 0)}</td>
        <td>${integer.format(row.n_baseline || 0)}</td>
        <td>${integer.format(row.selected_feature_count || 0)}</td>
        <td>${row.no_feature_candidate ? "YES" : "NO"}</td>
      </tr>`).join("")}</tbody>
    </table></div>`;
  }

  function matrixCell(row, horizonKey) {
    const value = row.by_horizon?.[horizonKey];
    if (!value) return '<td title="선별 기준 미통과">—</td>';
    return `<td>${directionLabel(value.direction)}<br><small>S ${esc(fmt(value.distribution_score))} · Z ${esc(fmt(value.robust_z))}</small></td>`;
  }

  function renderFeatureMatrix(cluster) {
    const horizons = cluster.horizon_keys;
    return `<div class="table-scroll"><table class="current-table">
      <thead><tr><th>Feature</th>${horizons.map((key) => `<th>${esc(key)}</th>`).join("")}</tr></thead>
      <tbody>${cluster.feature_horizon_matrix.map((row) => `<tr>
        <td><code>${esc(row.feature)}</code></td>
        ${horizons.map((key) => matrixCell(row, key)).join("")}
      </tr>`).join("")}</tbody>
    </table></div>`;
  }

  function list(values, fallback = "기록 없음") {
    const items = values?.length ? values : [fallback];
    return items.map((value) => `<li>${esc(value)}</li>`).join("");
  }

  function clueList(values) {
    return list((values || []).map((row) => `${row.feature} · ${(row.horizons || []).join(", ")} · ${row.observation}`));
  }

  function provenanceTag(text, tone = "agent") {
    return `<small class="provenance-tag ${esc(tone)}">[${esc(text)}]</small>`;
  }

  function renderHypothesisDetail(cluster) {
    const hypothesis = cluster.hypotheses[state.hypothesisIndex];
    if (!hypothesis) return '<div class="loading-card">생성된 가설이 없습니다.</div>';
    const support = (hypothesis.supporting_horizons || []).map((key) => `<span>${esc(key)} 지지</span>`).join("");
    const against = (hypothesis.contradicting_horizons || []).map((key) => `<span class="against">${esc(key)} 반대</span>`).join("");
    return `<article class="hypothesis-detail">
      <header><span>${esc(hypothesis.horizon_pattern)} · ${esc(hypothesis.profit_source?.primary)}</span><h4>${esc(hypothesis.title)}</h4>${provenanceTag("Generation Agent 추론 원본")}</header>
      <p class="thesis">${esc(hypothesis.thesis)}</p>
      <div class="horizon-source">${provenanceTag("Generation Agent horizon 판정 원본", "mixed")}</div>
      <div class="horizon-chips">${support}${against || '<span class="against">명시적 반대 없음</span>'}</div>
      <div class="detail-columns">
        <section><h5>Horizon 해석 ${provenanceTag("코드 관측값을 읽은 Generation Agent 추론 원본", "mixed")}</h5><p>${esc(hypothesis.horizon_rationale)}</p></section>
        <section><h5>관측 근거 ${provenanceTag("코드 관측값 + Generation Agent 설명 원본", "observed")}</h5><ul>${clueList(hypothesis.observed_clues)}</ul></section>
        <section><h5>Market chain ${provenanceTag("Generation Agent 추론 원본 · 미검증", "unverified")}</h5><ol>${list(hypothesis.market_chain)}</ol></section>
        <section><h5>Execution chain 가정 ${provenanceTag("Generation Agent 가정 원본 · 미검증", "unverified")}</h5><ol>${list(hypothesis.execution_chain_assumptions)}</ol></section>
        <section><h5>진짜 수익 원천 ${provenanceTag("Generation Agent 분류·추론 원본 · 미검증", "unverified")}</h5><p>${esc(hypothesis.profit_source?.rationale)}</p></section>
        <section><h5>다른 설명 ${provenanceTag("Generation Agent 추론 원본", "agent")}</h5><ul>${list(hypothesis.alternative_explanations)}</ul></section>
        <section><h5>실패 모드 ${provenanceTag("Generation Agent 추론 원본", "agent")}</h5><ul>${list(hypothesis.failure_modes)}</ul></section>
        <section><h5>반증 조건 ${provenanceTag("Generation Agent가 제안한 향후 검사안", "future")}</h5><ul>${list(hypothesis.falsification_requirements)}</ul></section>
        <section><h5>아직 부족한 정보 ${provenanceTag("Generation Agent 추론 원본", "agent")}</h5><ul>${list(hypothesis.missing_information, "없음")}</ul></section>
      </div>
      <details class="raw-fold"><summary>Hypothesis JSON 원문</summary><pre>${esc(JSON.stringify(hypothesis, null, 2))}</pre></details>
    </article>`;
  }

  function renderHypotheses(cluster) {
    return `<div class="hypothesis-grid">
      <div class="hypothesis-list">${cluster.hypotheses.map((hypothesis, index) => `
        <button type="button" class="${index === state.hypothesisIndex ? "active" : ""}" data-hypothesis-index="${index}">
          <strong>${esc(hypothesis.hypothesis_id)}</strong>
          <small>${esc(hypothesis.title)}</small>
        </button>`).join("")}</div>
      <div id="hypothesisDetail">${renderHypothesisDetail(cluster)}</div>
    </div>`;
  }

  function renderAudit(cluster) {
    const audit = cluster.audit || {};
    return `<div class="audit-panel">
      <article><span>전체 유효</span><b>${audit.valid ? "PASS" : "FAIL"}</b></article>
      <article><span>가설 수</span><b>${integer.format(audit.hypothesis_count || 0)}</b></article>
      <article><span>허용 Feature</span><b>${integer.format(audit.allowed_feature_count || 0)}</b></article>
      <article><span>확인 Horizon</span><b>${integer.format(audit.allowed_horizon_count || 0)}</b></article>
    </div>
    <details class="raw-fold"><summary>감사 JSON과 산출물 hash 보기</summary><pre>${esc(JSON.stringify({ audit: cluster.audit, artifacts: cluster.artifacts }, null, 2))}</pre></details>`;
  }

  function renderCluster() {
    const cluster = state.data.clusters[state.clusterIndex];
    const root = $("#clusterResult");
    root.innerHTML = `<header class="cluster-head">
      <div><span>${esc(cluster.generation_unit)}</span><h3>${esc(cluster.cluster_id)} · ${esc(cluster.cluster_label)}</h3><p>${esc(cluster.horizon_keys.join(" + "))}</p></div>
      <div class="run-badges"><i>${esc(cluster.status)}</i><i class="neutral">${esc(cluster.model)}</i><i class="neutral">${esc(cluster.reasoning_effort)}</i></div>
    </header>
    <div class="cluster-body">
      <div class="run-metrics">
        <article><span>생성 가설</span><b>${integer.format(cluster.hypotheses.length)}</b></article>
        <article><span>Feature 합집합</span><b>${integer.format(cluster.selected_feature_union.length)}</b></article>
        <article><span>Horizon Profile</span><b>${integer.format(cluster.horizons.length)}</b></article>
        <article><span>Agent 시간</span><b>${fmt(cluster.elapsed_seconds, "초")}</b></article>
        <article><span>감사</span><b>${cluster.audit?.valid ? "PASS" : "FAIL"}</b></article>
      </div>
      <section class="result-block"><h4>Horizon별 입력 상태</h4>${renderHorizonTable(cluster)}</section>
      <section class="result-block"><h4>선별 Feature의 horizon 교차표</h4>${renderFeatureMatrix(cluster)}</section>
      <section class="result-block"><h4>생성된 가설</h4>${renderHypotheses(cluster)}</section>
      <section class="result-block"><h4>출력 감사</h4>${renderAudit(cluster)}</section>
    </div>`;
    $$("[data-hypothesis-index]", root).forEach((button) => {
      button.addEventListener("click", () => {
        state.hypothesisIndex = Number(button.dataset.hypothesisIndex);
        $$("[data-hypothesis-index]", root).forEach((node) => node.classList.toggle("active", node === button));
        $("#hypothesisDetail").innerHTML = renderHypothesisDetail(cluster);
      });
    });
  }

  async function start() {
    try {
      const response = await fetch(DATA_URL, { cache: "no-store" });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const data = await response.json();
      if (data.schema !== "current_multi_horizon_hypothesis_generation_page.v1") {
        throw new Error(`지원하지 않는 schema: ${data.schema}`);
      }
      state.data = data;
      renderHeader();
      renderClusterTabs();
      renderCluster();
    } catch (error) {
      const box = $("#loadError");
      box.hidden = false;
      box.textContent = `현재 결과를 불러오지 못했습니다: ${error.message}`;
      $("#clusterResult").innerHTML = "";
    }
  }

  start();
})();
