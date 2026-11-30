(() => {
  "use strict";

  const DATA_URL = "feature-profile-quality-profit-generation.json?v=20260806-quality-generation3";
  const state = { data: null, clusterIndex: 0, hypothesisIndex: 0 };
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
  const integer = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 0 });
  const decimal = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 1 });

  function esc(value) {
    return String(value ?? "—")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#039;");
  }

  function dateTime(value) {
    if (!value) return "기록 없음";
    const parsed = new Date(value);
    return Number.isNaN(parsed.getTime()) ? String(value) : parsed.toLocaleString("ko-KR");
  }

  function list(values) {
    if (!values?.length) return '<span class="muted">기록 없음</span>';
    return `<ul>${values.map((value) => `<li>${esc(value)}</li>`).join("")}</ul>`;
  }

  function renderHeader() {
    const { counts, family_counts: families, overall_interpretation: overall } = state.data;
    $("#completedClusters").textContent = integer.format(counts.completed_clusters);
    $("#hypothesisCount").textContent = integer.format(counts.hypotheses);
    $("#attemptCount").textContent = integer.format(counts.attempts);
    $("#failedAttemptNote").textContent = `감사 실패 ${integer.format(counts.failed_attempts)}회 보존`;
    $("#familyCount").textContent = integer.format(Object.keys(families).length);
    $("#generatedAt").textContent = `페이지 데이터 생성 ${dateTime(state.data.generated_at)}`;
    $("#overallHeadline").textContent = overall.headline;
    $("#overallBody").textContent = overall.body;
    $("#overallFollowup").textContent = overall.strongest_followup;
    const maximum = Math.max(...Object.values(families));
    $("#familyBars").innerHTML = Object.entries(families).map(([name, count]) => `
      <div><span>${esc(name)}</span><i><b style="width:${(count / maximum) * 100}%"></b></i><strong>${integer.format(count)}</strong></div>
    `).join("");
  }

  function renderClusterTabs() {
    const root = $("#clusterTabs");
    root.innerHTML = state.data.clusters.map((cluster, index) => `
      <button type="button" role="tab" aria-selected="${index === state.clusterIndex}" class="${index === state.clusterIndex ? "active" : ""}" data-index="${index}">
        ${esc(cluster.cluster_id)} <small>${integer.format(cluster.hypotheses.length)}</small>
      </button>
    `).join("");
    $$('button', root).forEach((button) => button.addEventListener("click", () => {
      state.clusterIndex = Number(button.dataset.index);
      state.hypothesisIndex = 0;
      renderClusterTabs();
      renderCluster();
    }));
  }

  function renderClusterSummary(cluster) {
    const usage = cluster.usage?.total || {};
    const profile = cluster.profile;
    $("#clusterSummary").innerHTML = `
      <div class="cluster-title">
        <div><span>${esc(cluster.cluster_id)}</span><h3>${esc(cluster.cluster_label)}</h3></div>
        <div class="run-badges"><b>${esc(cluster.status)}</b><span>${esc(cluster.model)}</span><span>${esc(cluster.reasoning_effort)}</span></div>
      </div>
      <div class="cluster-stat-grid">
        <article><span>선택 진입 행</span><b>${integer.format(profile.selected_entry_candidate_rows)}</b></article>
        <article><span>근거 horizon 행</span><b>${integer.format(profile.selected_feature_evidence_rows)}</b></article>
        <article><span>Holding 변화 행</span><b>${integer.format(profile.selected_holding_change_rows)}</b></article>
        <article><span>실제 입력 token</span><b>${integer.format(usage.inputTokens || 0)}</b></article>
        <article><span>출력 token</span><b>${integer.format(usage.outputTokens || 0)}</b></article>
        <article><span>소요 시간</span><b>${decimal.format(cluster.elapsed_seconds || 0)}s</b></article>
      </div>
    `;
  }

  function renderHypothesisTabs(cluster) {
    const root = $("#hypothesisTabs");
    root.innerHTML = cluster.hypotheses.map((entry, index) => `
      <button type="button" role="tab" aria-selected="${index === state.hypothesisIndex}" class="${index === state.hypothesisIndex ? "active" : ""}" data-index="${index}">
        H${index + 1} <small>${esc(entry.interpretation.family)}</small>
      </button>
    `).join("");
    $$('button', root).forEach((button) => button.addEventListener("click", () => {
      state.hypothesisIndex = Number(button.dataset.index);
      renderHypothesisTabs(cluster);
      renderHypothesis(cluster);
    }));
  }

  function clueRows(hypothesis) {
    return hypothesis.observed_clues.map((clue) => `
      <tr>
        <td><code>${esc(clue.feature_form)}:${esc(clue.feature)}</code></td>
        <td>${clue.direction === "higher_in_profit" ? "↑ Profit에서 높음" : "↓ Profit에서 낮음"}</td>
        <td>${esc(clue.horizons.join(" · "))}</td>
      </tr>
    `).join("");
  }

  function orderBookRows(side, widths) {
    const levels = side === "ask" ? ["ASK3", "ASK2", "ASK1"] : ["BID1", "BID2", "BID3"];
    return widths.map((width, index) => `
      <div class="book-row ${side}">
        <span>${levels[index]}</span>
        <i><b style="width:${width}%"></b></i>
      </div>
    `).join("");
  }

  function orderBook(title, badge, state, className = "") {
    return `
      <article class="lob-stage ${className}">
        <header><span>${esc(badge)}</span><b>${esc(title)}</b></header>
        <div class="lob-book" aria-label="${esc(title)} 개념 호가창">
          ${orderBookRows("ask", state.ask)}
          <div class="book-spread"><span>매도호가</span><b>↕</b><span>매수호가</span></div>
          ${orderBookRows("bid", state.bid)}
        </div>
        <p>${esc(state.caption)}</p>
      </article>
    `;
  }

  function visualConfig(hypothesis, reading) {
    const hasRecoveryClue = hypothesis.observed_clues.some((clue) =>
      (clue.feature.includes("book_imbalance") || clue.feature.includes("obi_"))
      && clue.direction === "higher_in_profit"
    );

    if (reading.family === "장부 회복") {
      return {
        signal: { ask: [48, 42, 34], bid: [84, 72, 60], caption: "bid 쪽 힘이 상대적으로 살아나는 모습" },
        expected: { ask: [38, 32, 27], bid: [92, 80, 68], caption: "가설이 기대하는 반등 직전 모습" },
      };
    }

    if (reading.family === "최근 가격 하락") {
      return {
        signal: { ask: [58, 62, 66], bid: [56, 52, 48], caption: "가격은 내려왔지만 장부 회복은 아직 확인되지 않음" },
        expected: { ask: [42, 36, 30], bid: [86, 74, 62], caption: "가설이 기대할 뿐, Profile이 확인하지 않은 회복" },
      };
    }

    if (reading.family === "큐 활동") {
      return {
        signal: hasRecoveryClue
          ? { ask: [70, 82, 88], bid: [68, 72, 64], caption: "ask가 늘지만 장부 불균형은 개선되는 복합 상태" }
          : { ask: [72, 84, 92], bid: [36, 30, 24], caption: "활동은 크지만 방향만 보면 매도 압력이 강한 모습" },
        expected: { ask: [44, 36, 30], bid: [84, 74, 62], caption: "흡수·소진이 실제일 때만 가능한 다음 장면" },
      };
    }

    return {
      signal: { ask: [66, 80, 90], bid: [42, 34, 28], caption: "ask 증가·bid 감소로 단순화한 매도 압력 개념도" },
      expected: { ask: [42, 34, 28], bid: [88, 74, 62], caption: "압력 종료가 사실일 때 기대하는 회복 모습" },
    };
  }

  function renderLobVisual(hypothesis, reading, translation) {
    const visual = visualConfig(hypothesis, reading);
    return `
      <details class="lob-visual">
        <summary>
          <span>호가창 그림으로 보기</span>
          <small>접어서 볼 수 있는 이해용 개념도</small>
        </summary>
        <div class="lob-visual-body">
          <p class="visual-boundary">원본 JSON의 market_chain을 호가창 모양으로 단순화한 개념도. 실제 가격·수량·시간 순서를 재현한 자료가 아니며, 막대 길이도 데이터 값이 아님.</p>
          <div class="market-story steps-${translation.market_chain.length}">
            ${translation.market_chain.map((text, index) => `
              <article class="story-step step-${index}"><span>시장 전개 ${index + 1}</span><b>${esc(text)}</b></article>
            `).join('<i aria-hidden="true">→</i>')}
          </div>
          <div class="lob-comparison">
            ${orderBook("Profile에서 잡힌 상태", "관측 단서", visual.signal, "observed")}
            <div class="lob-arrow" aria-hidden="true"><b>→</b><span>아직 미확인</span></div>
            ${orderBook("가설이 기대하는 상태", "예상 장면", visual.expected, "expected")}
          </div>
        </div>
      </details>
    `;
  }

  function renderHypothesis(cluster) {
    const entry = cluster.hypotheses[state.hypothesisIndex];
    const hypothesis = entry.raw;
    const translation = entry.translation;
    const reading = entry.interpretation;
    $("#rawMeta").innerHTML = `
      <div><span>ID</span><code>${esc(hypothesis.hypothesis_id)}</code></div>
      <div><span>Agent title</span><b>${esc(hypothesis.title)}</b></div>
      <div><span>Pattern</span><b>${esc(hypothesis.horizon_pattern)}</b></div>
    `;
    $("#rawJson").textContent = JSON.stringify(hypothesis, null, 2);
    $("#hypothesisReading").innerHTML = `
      <div class="reading-head">
        <span>원본 JSON 번역 · ${esc(reading.family)}</span>
        <h3><small>가설:</small> ${esc(translation.title)}</h3>
        <p>${esc(translation.thesis)}</p>
      </div>
      <div class="translated-agent-fields">
        <article><span>시장 전개 <code>market_chain</code></span>${list(translation.market_chain)}</article>
        <article class="failure"><span>실패 조건 <code>failure_modes</code></span>${list(translation.failure_modes)}</article>
      </div>
      ${renderLobVisual(hypothesis, reading, translation)}
      <div class="table-scroll"><table class="clue-table">
        <thead><tr><th>관측 단서</th><th>Profile 방향</th><th>관측 horizon</th></tr></thead>
        <tbody>${clueRows(hypothesis)}</tbody>
      </table></div>
      <div class="our-reading-grid">
        <article class="wide"><span>우리의 해석</span><p>${esc(reading.our_read)}</p></article>
        <article class="risk"><span>틀릴 수 있는 이유</span><p>${esc(reading.main_risk)}</p></article>
        <article class="next"><span>확인해야 할 것</span><p>${esc(reading.next_test)}</p></article>
      </div>
    `;
  }

  function auditIssue(audit) {
    if (!audit || audit.valid) return "없음";
    const parts = [];
    const missing = Object.keys(audit.claimed_horizons_without_clue_evidence || {});
    const direction = Object.keys(audit.clue_direction_mismatches || {});
    if (missing.length) parts.push(`근거 없는 horizon: ${missing.join(", ")}`);
    if (direction.length) parts.push(`방향 불일치: ${direction.join(", ")}`);
    return parts.join(" · ") || "감사 실패 상세는 원문 기록 참조";
  }

  function renderAttempts(cluster) {
    $("#attemptHistory").innerHTML = cluster.attempts.map((attempt, index) => `
      <article class="attempt ${attempt.status === "FAILED" ? "failed" : "completed"}">
        <div class="attempt-top"><b>시도 ${index + 1}</b><span>${esc(attempt.status)}</span><small>${decimal.format(attempt.elapsed_seconds || 0)}s</small></div>
        <p>${esc(auditIssue(attempt.audit))}</p>
        <code>${esc(attempt.raw_response_sha256 || "raw response 없음")}</code>
        ${attempt.raw_response ? `<details><summary>이 시도의 Agent raw 응답 보기</summary><pre>${esc(JSON.stringify(attempt.raw_response, null, 2))}</pre></details>` : ""}
      </article>
    `).join("");
  }

  function renderArtifacts(cluster) {
    $("#artifactList").innerHTML = Object.entries(cluster.artifacts).map(([name, artifact]) => `
      <article><div><b>${esc(name)}</b><small>${esc(artifact.relative_path)}</small></div><code>${esc(artifact.sha256)}</code><span>${integer.format(artifact.bytes)} bytes</span></article>
    `).join("");
  }

  function renderCluster() {
    const cluster = state.data.clusters[state.clusterIndex];
    renderClusterSummary(cluster);
    renderHypothesisTabs(cluster);
    renderHypothesis(cluster);
    renderAttempts(cluster);
    renderArtifacts(cluster);
  }

  async function load() {
    try {
      const response = await fetch(DATA_URL, { cache: "no-store" });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      state.data = await response.json();
      renderHeader();
      renderClusterTabs();
      renderCluster();
    } catch (error) {
      const root = $("#loadError");
      root.hidden = false;
      root.textContent = `결과 JSON을 불러오지 못했습니다: ${error.message}`;
    }
  }

  const menu = $(".menu");
  const scrim = $(".nav-scrim");
  menu?.addEventListener("click", () => {
    const opened = document.body.classList.toggle("nav-open");
    menu.setAttribute("aria-expanded", String(opened));
  });
  scrim?.addEventListener("click", () => {
    document.body.classList.remove("nav-open");
    menu?.setAttribute("aria-expanded", "false");
  });

  load();
})();
