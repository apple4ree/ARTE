(() => {
  "use strict";

  const DATA_URL = "generation-agent-input-mode-report.json?v=20260818-v4b";
  const MECHANISM_URL = "generation-agent-input-mode-mechanisms.json?v=20260818-v1";
  const IDEAL_COMPARISON_URL = "ideal-hypotheses-vs-generation-comparison.json?v=20260818-v2";
  const IDEAL_KO_URL = "tick-profit-hypotheses-H01-H09.ko.md?v=20260818-v1";
  const IDEAL_EN_URL = "tick-profit-hypotheses-H01-H09.en.md?v=20260818-v1";
  const $ = (selector) => document.querySelector(selector);
  const fmt = (value) => Number(value || 0).toLocaleString("ko-KR");
  const pct = (value) => `${Number(value || 0).toLocaleString("ko-KR", {maximumFractionDigits: 1})}%`;
  const escapeHtml = (value) => String(value ?? "")
    .replaceAll("&", "&amp;").replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;").replaceAll('"', "&quot;");

  function renderHero(data) {
    const e = data.experiment;
    $("#heroConclusion").textContent = data.conclusion;
    $("#traceBoundary").textContent = data.boundary.reasoning_trace;
    $("#heroMetrics").innerHTML = [
      ["완료 가설", fmt(e.completed_hypotheses), "공식 comparison report"],
      ["완료 Agent 호출", fmt(e.completed_runs), "6개 MK · 반복 생성"],
      ["입력 방식", fmt(data.modes.length), "같은 모델·출력 계약"],
      ["분석 기간", "5일", "2026-03-16~20"],
    ].map(([label, value, note]) => `<article><span>${label}</span><b>${value}</b><small>${note}</small></article>`).join("");
  }

  function renderFindings(data) {
    $("#findingGrid").innerHTML = data.findings.map((row, index) => `
      <article><span>0${index + 1}</span><h3>${escapeHtml(row.title)}</h3><p>${escapeHtml(row.body)}</p></article>`).join("");
  }

  function rawOriginalCard(label, note, original, url, kind) {
    return `<details class="im-original-doc ${kind}">
      <summary><span>${escapeHtml(label)}</span><b>원문 열기</b><small>${escapeHtml(note)}</small></summary>
      <div class="im-original-meta"><span>원문 그대로 · JSON/Markdown 문법·줄바꿈 보존</span><a href="${url}" target="_blank" rel="noopener">원문 파일 열기 ↗</a></div>
      <pre>${escapeHtml(original)}</pre>
    </details>`;
  }

  function renderIdealOriginals(data, generatedOriginals, koOriginal, enOriginal) {
    const idealOriginals = [
      ["한국어 이상 가설 H01–H09", "Korean ideal hypotheses · Markdown 그대로", koOriginal, IDEAL_KO_URL],
      ["English ideal hypotheses H01–H09", "English ideal hypotheses · Markdown unchanged", enOriginal, IDEAL_EN_URL],
    ];
    $("#idealHypothesisOriginals").innerHTML = `
      <aside class="im-ideal-boundary"><b>원문 보존</b><p>좌측은 각 입력 방식에서 실제로 나온 Agent JSON 한 건씩이다. 우측은 H01–H09 한·영 Markdown 원문이다. 네 좌측 원문은 전체 978개를 대표하는 표본일 뿐, 집계 결과를 다시 쓴 요약이 아니다.</p></aside>
      <div class="im-ideal-original-grid">
        <article class="im-original-column generated"><header><span>LEFT · ACTUAL AGENT OUTPUT</span><b>실제 생성된 가설 원문</b><p>MK01에서 각 입력 방식을 한 번 실행해 저장된 JSON. 네 방식의 실제 문장 구조를 바로 비교.</p></header>${generatedOriginals.map((row) => rawOriginalCard(row.label, row.description, row.text, row.url, "generated")).join("")}</article>
        <article class="im-original-column ideal"><header><span>RIGHT · HUMAN IDEAL</span><b>이상 가설 원문</b><p>H01–H09 사람이 쓴 기준안. 한국어와 영어 원문 모두 보존.</p></header>${idealOriginals.map(([label, note, original, url]) => rawOriginalCard(label, note, original, url, "ideal")).join("")}</article>
      </div>
      <p class="im-caption">이상안 공통 구조: ${data.ideal_structure.sections_per_hypothesis.map(escapeHtml).join(" · ")}</p>`;
  }

  function renderIdealComparison(data) {
    const generated = data.generated_structure;
    const metrics = [
      ["이상 가설", `${fmt(data.ideal_structure.count)}개`, "각 H에 7개 명세 절"],
      ["현재 생성 가설", `${fmt(generated.count)}개`, `의미상 메커니즘 ${fmt(generated.mechanism_count)}개`],
      ["확정 진입", `${fmt(generated.with_explicit_entry_rule)}개`, "978개 중"],
      ["확정 청산", `${fmt(generated.with_explicit_exit_rule)}개`, "978개 중"],
    ];
    $("#idealHypothesisComparison").innerHTML = `
      <div class="im-ideal-verdict"><span>비교 결론</span><b>${escapeHtml(data.summary)}</b><p>${escapeHtml(data.scope.not_a_profitability_comparison)}</p></div>
      <div class="im-ideal-metrics">${metrics.map(([label, value, note]) => `<article><span>${escapeHtml(label)}</span><b>${escapeHtml(value)}</b><small>${escapeHtml(note)}</small></article>`).join("")}</div>
      <figure class="im-spec-figure">
        <div class="im-spec-flow">
          <article class="ideal"><span>이상 가설의 한 episode</span><b>원인 상태</b><i>→</i><b>확인 trigger</b><i>→</i><b>next-tick 진입</b><i>→</i><b>무효화·청산</b></article>
          <article class="generated"><span>현재 생성 가설의 주된 모양</span><b>관측 단서</b><i>→</i><b>가능한 설명</b><i>→</i><b>나중 가격 이동 가능성</b></article>
        </div>
        <figcaption>둘 다 경제적 설명과 위험을 말할 수 있다. 차이는 설명을 거래 하나의 시작·중단 규칙으로 닫았는지다.</figcaption>
      </figure>
      <div class="im-table-wrap">
        <table class="im-table im-ideal-table"><thead><tr><th>비교 항목</th><th>H01–H09 기준안</th><th>현재 생성 978개</th><th>무슨 차이인가</th></tr></thead><tbody>
          ${data.dimensions.map((row) => `<tr><td><b>${escapeHtml(row.dimension)}</b></td><td>${escapeHtml(row.ideal)}</td><td>${escapeHtml(row.generated)}</td><td>${escapeHtml(row.meaning)}</td></tr>`).join("")}
        </tbody></table>
      </div>
      <div class="im-ideal-note"><b>중요한 해석</b><p>${escapeHtml(generated.note)}</p><p>${escapeHtml(data.ideal_structure.shared_execution)}</p></div>
      <div class="im-hypothesis-map"><header><span>H01–H09 ONE-TO-ONE MAP</span><b>각 이상 가설과 현재 생성본의 가장 가까운 가족</b><p>가까운 경제적 이야기와, 아직 빠져 있는 검증·실행 조건을 함께 표시.</p></header>
        ${data.mappings.map((row) => `<details class="im-hypothesis-map-row">
          <summary><code>${escapeHtml(row.id)}</code><div><b>${escapeHtml(row.title_ko)}</b><small>${escapeHtml(row.title_en)}</small></div><span>${escapeHtml(row.closest_generated)}</span></summary>
          <div class="im-hypothesis-map-body">
            <section class="ideal"><span>이상 가설의 경로</span><p>${escapeHtml(row.ideal_path)}</p></section>
            <section><span>가장 가까운 현재 생성본</span><p>${escapeHtml(row.generated_example)}</p></section>
            <section class="gap"><span>직접적인 차이</span><p>${escapeHtml(row.gap)}</p></section>
            <code>${escapeHtml(row.source)}</code>
          </div>
        </details>`).join("")}
      </div>
      <details class="im-sources"><summary>이 비교에 사용한 원문·집계 경로 보기</summary><div>${data.sources.map((row) => `<code>${escapeHtml(row.label)}<br>${escapeHtml(row.path)}${row.sha256 ? `<br>sha256 ${escapeHtml(row.sha256)}` : ""}</code>`).join("")}</div></details>`;
  }

  function metric(value) {
    return `<div class="metric"><b>${pct(value)}</b><i><span style="width:${Math.min(100, Number(value || 0))}%"></span></i></div>`;
  }

  function renderModes(data) {
    $("#modeTable").innerHTML = data.modes.map((mode) => `
      <tr>
        <td><b>${escapeHtml(mode.label)}</b><small>${fmt(mode.runs)}회 호출 · 평균 ${mode.mean_hypotheses_per_run}개</small></td>
        <td class="number">${fmt(mode.hypotheses)}</td>
        <td>${escapeHtml(mode.reading)}</td>
        <td>${escapeHtml(mode.result)}</td>
        <td>${metric(mode.cross_horizon_percent)}</td>
        <td>${metric(mode.insufficient_evidence_percent)}</td>
        <td>${escapeHtml(mode.limit)}</td>
      </tr>`).join("");

    $("#modeCards").innerHTML = data.modes.map((mode) => `
      <article>
        <span>${escapeHtml(mode.label)}</span>
        <b>고유 메커니즘 ${fmt(mode.unique_mechanism_signatures)}개</b>
        <p><strong>가설이 인용한 단서 방향</strong><small>${escapeHtml(mode.direction_context)}</small>낮음 ${pct(mode.lower_in_profit_percent)} · 높음 ${pct(mode.higher_in_profit_percent)}<small>가설당 인용 단서 ${mode.mean_observed_clues}개</small></p>
        <div class="im-chips">${mode.top_features.slice(0, 4).map((row) => `<code>${escapeHtml(row.feature)} · ${fmt(row.count)}</code>`).join("")}</div>
      </article>`).join("");
  }

  function renderTraces(data) {
    $("#traceList").innerHTML = data.representative_inference_traces.map((trace, traceIndex) => `
      <article class="im-trace">
        <header><div><span>TRACE ${String(traceIndex + 1).padStart(2, "0")} · ${escapeHtml(trace.trace_kind)}</span><h3>${escapeHtml(trace.label)}</h3></div><p>${escapeHtml(trace.trace_note)}</p></header>
        <div class="im-trace-steps">${trace.steps.map((step, index) => `
          <article class="im-trace-step"><span>${index + 1} · ${escapeHtml(step.label)}</span><b>${escapeHtml(step.evidence)}</b><p>${escapeHtml(step.meaning)}</p></article>`).join("")}</div>
        <div class="im-trace-final"><span>최종 생성 가설<br>${escapeHtml(trace.final_hypothesis.pattern)}</span><div><h4>${escapeHtml(trace.final_hypothesis.title)}</h4><p>${escapeHtml(trace.final_hypothesis.thesis)}</p></div></div>
        <details><summary>이 경로를 확인할 원본 산출물</summary><div class="im-artifacts">${trace.artifacts.map((path) => `<code>${escapeHtml(path)}</code>`).join("")}</div></details>
      </article>`).join("");
  }

  function renderModeEvaluations(data) {
    $("#modeEvaluationList").innerHTML = data.mode_evaluations.map((row, index) => `
      <article class="im-evaluation-card">
        <header><span>EXPERIMENT ${String(index + 1).padStart(2, "0")}</span><h3>${escapeHtml(row.label)}</h3><p>${escapeHtml(row.overall_pattern)}</p></header>
        <div class="im-evaluation-body">
          <section><span>주요 메커니즘</span><ul>${row.main_algorithms.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul></section>
          <section><span>잘한 점</span><p>${escapeHtml(row.strength)}</p></section>
          <section class="warn"><span>추상적인 점</span><p>${escapeHtml(row.abstract_problem)}</p></section>
          <section class="warn"><span>실행 빈칸</span><p>${escapeHtml(row.execution_gap)}</p></section>
        </div>
        <footer><b>판정</b><p>${escapeHtml(row.judgement)}</p></footer>
      </article>`).join("");
  }

  function renderFamilies(data) {
    const pathLabels = {
      reversal: "반전", continuation: "지속", stabilization_then_rise: "안정화 후 상승",
      mixed: "horizon 혼합", non_directional: "비방향", insufficient: "선택 불가", other: "기타",
    };
    const analysis = data.mechanism_analysis;
    $("#familyTable").innerHTML = analysis.rows.map((row) => {
      const dominant = row.dominant_mechanisms.slice(0, 4).map((item) => {
        const ratio = row.total ? 100 * item.count / row.total : 0;
        return `<span><b>${escapeHtml(item.label)}</b> ${fmt(item.count)} · ${pct(ratio)}</span>`;
      }).join("");
      const paths = Object.entries(row.path_logic).map(([key, value]) =>
        `<span><b>${escapeHtml(pathLabels[key] || key)}</b> ${fmt(value)}</span>`).join("");
      return `<tr><td><b>${escapeHtml(row.mode)}</b></td><td class="number">${fmt(row.total)}</td><td class="number"><b>${fmt(row.unique_mechanisms)}</b></td><td><div class="im-mechanism-list">${dominant}</div></td><td><div class="im-mechanism-list">${paths}</div></td></tr>`;
    }).join("");
    $("#familyNote").textContent = `${analysis.method} ${analysis.signature_definition} ${analysis.boundary}`;
  }

  function renderMechanismDetails(data) {
    const groups = data.groups.map((group) => `
      <details class="im-mechanism-group">
        <summary><span>${escapeHtml(group.label)}</span><b>${fmt(group.mechanisms.length)}개 메커니즘</b><small>${fmt(group.hypothesis_count)}개 가설</small></summary>
        <div class="im-mechanism-detail-list">${group.mechanisms.map((row) => `
          <details class="im-mechanism-detail">
            <summary><code>${escapeHtml(row.mechanism_id)}</code><span>${escapeHtml(row.signal_label)} → ${escapeHtml(row.mechanism_label)} → ${escapeHtml(row.path_label)}</span><b>${fmt(row.count)}개</b></summary>
            <div class="im-mechanism-detail-body">
              <p class="definition">${escapeHtml(row.definition)}</p>
              <div class="im-mechanism-dimensions">
                <article><span>관측 신호</span><b>${escapeHtml(row.signal_label)}</b></article>
                <article><span>경제적 전이</span><b>${escapeHtml(row.mechanism_label)}</b></article>
                <article><span>예상 가격 경로</span><b>${escapeHtml(row.path_label)}</b></article>
              </div>
              <div class="im-mechanism-mode-counts">${row.mode_counts.map((item) => `<span>${escapeHtml(item.mode)} <b>${fmt(item.count)}</b></span>`).join("")}</div>
              <div class="im-mechanism-explanations">
                <section><h4>대표 생성 설명</h4><ol>${row.representative_explanations.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ol></section>
                <section><h4>이렇게 분류한 근거</h4><ol>${row.classification_rationales.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ol></section>
              </div>
              <details class="im-mechanism-sources"><summary>대표 원문 산출물</summary><div>${row.source_examples.map((item) => `<code>${escapeHtml(item.mode)} · ${escapeHtml(item.cluster)} · ${escapeHtml(item.hypothesis_id)}<br>${escapeHtml(item.path)}</code>`).join("")}</div></details>
            </div>
          </details>`).join("")}</div>
      </details>`).join("");
    $("#mechanismDetails").innerHTML = `
      <header><div><span>SEMANTIC MECHANISM INDEX</span><b>978개 가설 → 전역 고유 메커니즘 ${fmt(data.global_unique_mechanisms)}개</b></div><p>${escapeHtml(data.definition)} ${escapeHtml(data.boundary)}</p></header>
      <div class="im-mechanism-groups">${groups}</div>`;
  }

  function renderAbstraction(data) {
    const audit = data.abstraction_audit;
    const stats = [
      ["전체 가설", audit.all_hypotheses],
      ["long 방향", audit.long_side],
      ["반증 문장 있음", audit.with_falsification_text],
      ["실행 가정 문장 있음", audit.with_execution_assumption_text],
      ["확정 진입 규칙", audit.with_explicit_entry_rule],
      ["확정 청산 규칙", audit.with_explicit_exit_rule],
    ];
    $("#abstractionAudit").innerHTML = `
      <div class="im-audit-verdict"><span>판정</span><b>${escapeHtml(audit.verdict)}</b></div>
      <div class="im-audit-stats">${stats.map(([label, value]) => `<article><span>${escapeHtml(label)}</span><b>${fmt(value)}</b></article>`).join("")}</div>
      <ol>${audit.findings.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ol>`;
  }

  function renderDayComparison(data) {
    const day = data.day_comparison;
    const review = day.natural_language_review;
    const groupCards = day.all_clusters.map((row) => `
      <article><span>전체 6개 MK · ${row.days}일</span><b>${fmt(row.hypotheses)}개 가설 · 메커니즘 ${fmt(row.unique_mechanisms)}개</b><p>근거 부족 ${fmt(row.insufficient_evidence)}개 · ${pct(row.insufficient_percent)}</p><small>지속 ${fmt(row.path_continuation)} · 반전 ${fmt(row.path_reversal)} · 안정화 후 상승 ${fmt(row.path_stabilization)}</small></article>`).join("");
    const mkCards = day.same_mk04_followup.map((row) => `
      <article><span>같은 MK04 · ${row.days}일</span><b>${fmt(row.hypotheses)}개 가설</b><p>근거 부족 ${fmt(row.insufficient_evidence)}개</p><small>직접 분류한 메커니즘 가족 ${fmt(row.mechanism_families)}개</small></article>`).join("");
    const familyRows = review.family_rows.map((row) => `
      <tr><td><b>${escapeHtml(row.family)}</b><small>${escapeHtml(row.meaning)}</small></td><td>${fmt(row.one_day)}</td><td>${fmt(row.five_day)}</td></tr>`).join("");
    const pairedExamples = review.paired_examples.map((row) => `
      <article class="im-day-pair">
        <header><span>관측 모양</span><b>${escapeHtml(row.pattern)}</b></header>
        <div><span>1일치 · ${escapeHtml(row.one_day_title)}</span><p>${escapeHtml(row.one_day_path)}</p></div>
        <div><span>5일치 · ${escapeHtml(row.five_day_title)}</span><p>${escapeHtml(row.five_day_path)}</p></div>
        <footer><b>차이</b><p>${escapeHtml(row.difference)}</p></footer>
      </article>`).join("");
    $("#dayComparison").innerHTML = `
      <aside><b>실제 데이터 경계</b><p>${escapeHtml(day.actual_input_boundary)}</p></aside>
      <div class="im-day-grid">${groupCards}${mkCards}</div>
      <section class="im-day-language">
        <header><span>문장 단위 검토</span><b>같은 MK04의 46개 가설을 직접 읽은 비교</b><p>${escapeHtml(review.scope)}</p></header>
        <div class="im-day-natural-grid">
          <article><span>1일치의 말하기 방식</span><p>${escapeHtml(review.one_day_character)}</p></article>
          <article><span>5일치의 말하기 방식</span><p>${escapeHtml(review.five_day_character)}</p></article>
        </div>
        <div class="im-day-family-wrap">
          <table><thead><tr><th>주된 이야기</th><th>1일</th><th>5일</th></tr></thead><tbody>${familyRows}</tbody></table>
          <ol>${review.shared_reasoning_grammar.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ol>
        </div>
        <div class="im-day-pairs">${pairedExamples}</div>
        <div class="im-day-reading"><article><b>실질적인 차이</b><p>${escapeHtml(review.substantive_difference)}</p></article><article><b>해석</b><p>${escapeHtml(review.interpretation)}</p></article></div>
      </section>
      <div class="im-day-verdict"><b>판정</b><p>${escapeHtml(day.verdict)}</p><small>${escapeHtml(day.remaining_limit)}</small></div>`;
  }

  function renderCodeAlignment(data) {
    const code = data.code_alignment;
    const prior = code.prior_alignment_evidence;
    const current = code.current_mk04_conversion_snapshot;
    const failures = current.failure_breakdown;
    $("#codeAlignment").innerHTML = `
      <div class="im-code-verdict"><span>판정</span><b>${escapeHtml(code.verdict)}</b></div>
      <div class="im-code-grid">
        <article><span>기존 전용 정합성 실험</span><b>${fmt(prior.same_contract_conformance_passed)}/${fmt(prior.clusters)} 통과</b><p>자유 구현 ${fmt(prior.free_form_implementations)}개 비교</p><small>${escapeHtml(prior.meaning)}</small></article>
        <article><span>이번 MK04 변환 snapshot</span><b>${fmt(current.completed_parent_hypotheses)}/${fmt(current.source_hypotheses)} parent 완료</b><p>동결 contract ${fmt(current.frozen_contracts)}개 · 실패 ${fmt(current.failed_parent_hypotheses)}개</p><small>이번 전체 4방식의 정합성 완료 증거는 아님</small></article>
      </div>
      <div class="im-failure-grid">
        <article><b>${fmt(failures.missing_core_members_file_during_reorganization)}</b><span>디렉토리 재정리 중 파일 부재</span></article>
        <article><b>${fmt(failures.critic_no_executable_variant)}</b><span>실행 variant 없음</span></article>
        <article><b>${fmt(failures.no_discovery_observations)}</b><span>숫자 해소 관측 없음</span></article>
        <article><b>${fmt(failures.type_error + failures.partial_clause_code_batch)}</b><span>구현·부분 batch 오류</span></article>
      </div>
      <ol>${code.interpretation.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ol>`;
  }

  function renderRawSeries(data) {
    $("#rawDaySeries").innerHTML = data.raw_day_series.map((row) => {
      const ratio = row.hypotheses ? 100 * row.insufficient_evidence / row.hypotheses : 0;
      return `<article><span>원시 가격 ${row.days}일</span><b>${fmt(row.hypotheses)}개</b><small>${fmt(row.runs)}회 호출</small><strong>근거 부족 ${fmt(row.insufficient_evidence)}개 · ${pct(ratio)}</strong><i><em style="width:${ratio}%"></em></i></article>`;
    }).join("");
  }

  function renderSources(data) {
    $("#sourceList").innerHTML = data.sources.map((row) => `<code>${escapeHtml(row.path)}<br>sha256 ${escapeHtml(row.sha256)}</code>`).join("");
    $("#generatedAt").textContent = `${new Date(data.generated_at).toLocaleString("ko-KR")} 생성 · ${data.experiment.completed_hypotheses} hypotheses`;
  }

  function bindNav() {
    const menu = $(".menu");
    const scrim = $(".nav-scrim");
    const close = () => { document.body.classList.remove("nav-open"); menu?.setAttribute("aria-expanded", "false"); };
    menu?.addEventListener("click", () => {
      const open = !document.body.classList.contains("nav-open");
      document.body.classList.toggle("nav-open", open);
      menu.setAttribute("aria-expanded", String(open));
    });
    scrim?.addEventListener("click", close);
  }

  async function init() {
    bindNav();
    try {
      const [response, mechanismResponse, comparisonResponse, koResponse, enResponse] = await Promise.all([
        fetch(DATA_URL, {cache: "no-store"}),
        fetch(MECHANISM_URL, {cache: "no-store"}),
        fetch(IDEAL_COMPARISON_URL, {cache: "no-store"}),
        fetch(IDEAL_KO_URL, {cache: "no-store"}),
        fetch(IDEAL_EN_URL, {cache: "no-store"}),
      ]);
      if (!response.ok || !mechanismResponse.ok || !comparisonResponse.ok || !koResponse.ok || !enResponse.ok) {
        throw new Error(`HTTP ${response.status}/${mechanismResponse.status}/${comparisonResponse.status}/${koResponse.status}/${enResponse.status}`);
      }
      const [data, mechanismData, comparisonData, koOriginal, enOriginal] = await Promise.all([
        response.json(), mechanismResponse.json(), comparisonResponse.json(), koResponse.text(), enResponse.text(),
      ]);
      if (data.schema !== "generation_agent_input_mode_report.v4") throw new Error("알 수 없는 데이터 형식");
      if (mechanismData.schema !== "generation_agent_input_mode_mechanism_details.v1") throw new Error("알 수 없는 메커니즘 데이터 형식");
      if (comparisonData.schema !== "ideal_hypotheses_vs_generation.v1") throw new Error("알 수 없는 이상 가설 비교 데이터 형식");
      const generatedOriginalResponses = await Promise.all(comparisonData.generated_originals.map((row) => fetch(`${row.staged_path}?v=20260818-v1`, {cache: "no-store"})));
      if (generatedOriginalResponses.some((row) => !row.ok)) throw new Error("실제 생성 가설 원문을 불러오지 못했습니다");
      const generatedOriginals = await Promise.all(generatedOriginalResponses.map(async (response, index) => ({
        ...comparisonData.generated_originals[index], text: await response.text(), url: comparisonData.generated_originals[index].staged_path,
      })));
      renderHero(data);
      renderFindings(data);
      renderIdealOriginals(comparisonData, generatedOriginals, koOriginal, enOriginal);
      renderIdealComparison(comparisonData);
      renderModes(data);
      renderModeEvaluations(data);
      renderFamilies(data);
      renderMechanismDetails(mechanismData);
      renderAbstraction(data);
      renderDayComparison(data);
      renderCodeAlignment(data);
      renderTraces(data);
      renderRawSeries(data);
      renderSources(data);
    } catch (error) {
      const box = $("#loadError");
      box.hidden = false;
      box.textContent = `보고서 데이터를 불러오지 못했습니다: ${error.message}`;
    }
  }

  init();
})();
