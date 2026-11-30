(() => {
  "use strict";

  const DATA_URL = "feature-profile-quality-profit-clean-safe-comparison.json?v=20260814-sample-balance2";
  const $ = (selector) => document.querySelector(selector);
  const fmt = (value) => Number(value || 0).toLocaleString("ko-KR");
  const decimal = (value, digits = 2) => Number(value || 0).toLocaleString("ko-KR", {minimumFractionDigits: digits, maximumFractionDigits: digits});
  const signed = (value, digits = 2) => `${Number(value) < 0 ? "−" : "+"}${Math.abs(Number(value)).toLocaleString("ko-KR", {minimumFractionDigits: digits, maximumFractionDigits: digits})}`;
  const arrow = (before, after) => `${fmt(before)} → ${fmt(after)}`;
  const featureGlosses = {
    "mid_return_5t_bps": "아주 짧은 가격 변화",
    "mid_return_20t_bps": "조금 더 긴 가격 변화",
    "book_imbalance_velocity": "호가잔량 균형의 변화 속도",
    "microprice_velocity_1t": "잔량 반영 가격의 변화 속도",
    "zscore(microprice_velocity_1t, 500)": "microprice 속도의 평소 대비 위치",
    "zscore(obi_1, 500)": "최우선 호가 불균형의 평소 대비 위치",
    "ofi_depth_5": "5단계 주문흐름 불균형",
    "ofi_depth_10": "10단계 주문흐름 불균형",
    "pct_rank(ofi_depth_5, 500)": "5단계 OFI의 최근 순위",
    "pct_rank(ofi_depth_10, 500)": "10단계 OFI의 최근 순위",
    "zscore(ofi_depth_5, 500)": "5단계 OFI의 평소 대비 위치",
  };
  let payload;
  let selectedCluster = "MK01";

  const escapeHtml = (value) => String(value ?? "")
    .replaceAll("&", "&amp;").replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;").replaceAll('"', "&quot;");

  function renderHero() {
    const p = payload.profile;
    const g = payload.generation;
    $("#heroMetrics").innerHTML = [
      ["가설에 전달한 근거 행", arrow(p.before.selected_candidate_rows, p.after.selected_candidate_rows), "수익과 실패의 차이"],
      ["고유 시장지표", arrow(p.before.selected_features, p.after.selected_features), "43개 → 61개"],
      ["생성 가설", arrow(g.before_hypotheses, g.after_hypotheses), "같은 모델·질문"],
      ["근거 조합 겹침", `${g.clue_jaccard_percent}%`, `${g.shared_clue_forms}/${g.before_clue_forms + g.after_clue_forms - g.shared_clue_forms} 조합`],
    ].map(([label, value, note]) => `<article><span>${label}</span><b>${value}</b><small>${note}</small></article>`).join("");
  }

  function renderJudgement() {
    const j = payload.judgement;
    const p = payload.profile;
    const g = payload.generation;
    $("#generatedAt").textContent = `${new Date(payload.generated_at).toLocaleString("ko-KR")} 생성 · gpt-5.6-terra medium`;
    $("#judgementGrid").innerHTML = `
      <article><span>한 줄 결론</span><b>${escapeHtml(j.headline)}</b><p>가설 수는 ${g.before_hypotheses}개에서 ${g.after_hypotheses}개, 실제로 인용한 시장지표·관측 형태는 ${g.before_clue_forms}개에서 ${g.after_clue_forms}개로 늘어남.</p></article>
      <article><span>크게 달라진 것</span><b>Agent가 읽은 수익·실패 장면의 차이</b><p>가설에 전달한 근거 행은 ${p.before.selected_candidate_rows}개에서 ${fmt(p.after.selected_candidate_rows)}개, 고유 시장지표는 ${p.before.selected_features}개에서 ${p.after.selected_features}개로 늘어남.</p></article>
      <article><span>거의 그대로인 것</span><b>가설의 큰 가족</b><p>${escapeHtml(j.remaining_concentration)}</p></article>`;
  }

  function renderProfile() {
    const p = payload.profile;
    const regions = p.profit_region_candidates;
    const items = [
      ["전처리 대상 수익 구간", regions.before, regions.after],
      ["가설에 전달한 근거 행", p.before.selected_candidate_rows, p.after.selected_candidate_rows],
      ["고유 시장지표", p.before.selected_features, p.after.selected_features],
      ["지표·형태 조합", p.before.selected_feature_forms, p.after.selected_feature_forms],
    ];
    $("#profileComparison").innerHTML = items.map(([label, before, after]) => `
      <article><span>${label}</span><div><b>${fmt(before)}</b><i>→</i><strong>${fmt(after)}</strong></div></article>`).join("");
    const balance = p.matched_sample_balance;
    const balanceCard = (label, row) => `
      <article>
        <span>${label}</span>
        <div><b>수익 ${fmt(row.profit_rows)}</b><b>실패 비교 ${fmt(row.comparison_rows)}</b></div>
        <strong>수익 : 실패 비교 = 1 : ${decimal(row.comparison_per_profit)}</strong>
        <small>구성비 ${decimal(row.profit_percent)}% : ${decimal(row.comparison_percent)}%</small>
      </article>`;
    const profitDrop = 100 * (1 - balance.after.profit_rows / balance.before.profit_rows);
    const comparisonDrop = 100 * (1 - balance.after.comparison_rows / balance.before.comparison_rows);
    const regionRetention = 100 * regions.after / regions.before;
    $("#sampleBalance").innerHTML = `
      <header><span>Clean-safe 표본 구성</span><b>남은 수익 장면과 새로 짝지은 실패 비교 장면</b></header>
      <div>${balanceCard("Clean-safe 특징표", balance.after)}</div>
      <p>수익 후보 구간은 ${fmt(regions.before)}개에서 ${fmt(regions.after)}개로 줄어 ${decimal(regionRetention)}%만 남음. 실제 특징표의 수익 행은 ${decimal(profitDrop)}%, 실패 비교 행은 ${decimal(comparisonDrop)}% 감소. 다만 수익 장면 하나에 최대 네 종류의 실패 장면을 다시 붙였기 때문에 비율은 거의 1:4로 유지.</p>
      <small>여기서 ‘실패 비교’는 실제 손실 거래 전체가 아님. 같은 시간대·비슷한 배경·비슷한 원리의 실패·아슬한 실패를 수익 장면과 비교하려고 새로 짝지은 장면.</small>`;
    const roles = p.fresh_matched_rows;
    const roleLabels = {profit:"안전한 수익",legacy_time_baseline:"같은 시간대",context_failure:"비슷한 배경 실패",mechanism_failure:"비슷한 원리 실패",near_miss:"아슬한 실패"};
    $("#baselineCounts").innerHTML = `<b>새로 짝지은 수익·실패 장면</b>${Object.entries(roleLabels).map(([key, label]) => `<span>${label} ${fmt(roles[key])}</span>`).join("")}<span>안전한 수익구간 ${fmt(p.clean_safe_profit_regions)}개 / ${fmt(p.clean_safe_unique_starts)} 시작점</span>`;
  }

  function renderFamilies() {
    const g = payload.generation;
    const keys = [...new Set([...Object.keys(g.before_family_counts), ...Object.keys(g.after_family_counts)])];
    const max = Math.max(1, ...keys.flatMap((key) => [g.before_family_counts[key] || 0, g.after_family_counts[key] || 0]));
    $("#familyComparison").innerHTML = keys.map((key) => {
      const before = g.before_family_counts[key] || 0;
      const after = g.after_family_counts[key] || 0;
      return `<div class="cs-family-row"><span>${escapeHtml(payload.family_labels[key] || key)}</span><i><b style="width:${100 * before / max}%"></b></i><strong>${before}</strong><i class="after"><b style="width:${100 * after / max}%"></b></i><strong>${after}</strong></div>`;
    }).join("");
    const patterns = [...new Set([...Object.keys(g.before_pattern_counts), ...Object.keys(g.after_pattern_counts)])];
    $("#patternComparison").innerHTML = patterns.map((key) => `<span>${escapeHtml(payload.pattern_labels[key] || key)} <b>${g.before_pattern_counts[key] || 0} → ${g.after_pattern_counts[key] || 0}</b></span>`).join("");
  }

  function renderQualityEconomics() {
    const q = payload.quality_interpretation;
    const e = payload.economic_followup;
    const before = q.before;
    const after = q.after;
    $("#qualityHeadline").innerHTML = `<b>핵심</b><p>${escapeHtml(q.headline)}</p>`;
    $("#qualityMetrics").innerHTML = [
      ["가설당 관측 단서", decimal(before.mean_observed_clues), decimal(after.mean_observed_clues), "근거가 조금 더 구체적"],
      ["가설당 시장 전개 단계", decimal(before.mean_market_chain_steps), decimal(after.mean_market_chain_steps), "상태 설명이 조금 더 연결됨"],
      ["Catalog 미지원 단서", fmt(before.catalog_gap_clues), fmt(after.catalog_gap_clues), "탈락 수가 아니라 구현 번역 부담"],
      ["시간 차이를 밝힌 가설", fmt(before.direction_change_hypotheses + before.short_horizon_only_hypotheses), fmt(after.direction_change_hypotheses + after.short_horizon_only_hypotheses), "방향 변화 2 · 단기 전용 1"],
    ].map(([label, left, right, note]) => `<article><span>${label}</span><div><b>${left}</b><i>→</i><strong>${right}</strong></div><small>${note}</small></article>`).join("");
    $("#qualityImprovements").innerHTML = q.improvements.map((row, index) => `<article><span>0${index + 1}</span><h4>${escapeHtml(row.title)}</h4><p>${escapeHtml(row.body)}</p></article>`).join("");
    $("#qualityGap").innerHTML = `<b>남은 간격</b><p>${escapeHtml(q.remaining_gap)}</p>`;

    $("#implementationBridge").innerHTML = `
      <header><span>후속 workflow 연결</span><b>${escapeHtml(e.implementation_status)}</b></header>
      <div><article><small>Clean-safe 생성</small><b>${fmt(e.source_hypotheses)}개 가설</b></article><i>→</i><article><small>종목군별 선택</small><b>${fmt(e.selected_hypotheses)}개 가설</b></article><i>→</i><article><small>의미 해석 후 동결</small><b>${fmt(e.frozen_contracts)}개 계약</b></article><i>→</i><article><small>후행 진단 재생</small><b>${e.dates.map((value) => value.slice(4)).join("·")}</b></article></div>
      <p>6개 가설이 8개 계약이 됐다는 사실 자체가 자연어 한 문장이 알고리즘 하나로 아직 고정되지 않았음을 보여줌.</p>`;

    $("#economicMetrics").innerHTML = [
      ["원시 신호 시도", fmt(e.signal_attempts), "넓은 조건이 만든 기회 수"],
      ["비중복 진입", fmt(e.non_overlapping_entries), "포지션 겹침 제거 뒤"],
      ["실현 청산", fmt(e.realized_exits), `OPEN ${fmt(e.open_positions)}개 제외`],
      ["양수 청산", `${fmt(e.positive_realized_net_exits)} · ${decimal(e.positive_realized_net_exit_percent, 1)}%`, "비용 후 순손익 양수"],
      ["청산당 평균", `${signed(e.mean_realized_net_bps_per_exit)}bp`, `${e.negative_mean_contracts}/${e.frozen_contracts} 계약 평균 음수`],
      ["전체 실현 순손익", `${signed(e.total_realized_net_bps, 2)}bp`, "미실현 OPEN은 합계에서 제외"],
    ].map(([label, value, note]) => `<article><span>${label}</span><b>${value}</b><small>${note}</small></article>`).join("");
    $("#economicReasons").innerHTML = e.failure_reasons.map((row, index) => `<article><span>0${index + 1}</span><h4>${escapeHtml(row.title)}</h4><p>${escapeHtml(row.body)}</p></article>`).join("");
    $("#economicConclusion").innerHTML = `
      <b>정확한 결론</b><p>${escapeHtml(e.conclusion)}</p>
      <small>실행: ${escapeHtml(e.execution.entry)} → ${escapeHtml(e.execution.mark_and_exit)} · 왕복 ${decimal(e.execution.round_trip_fee_bps, 0)}bp · ${escapeHtml(e.execution.exit)}. 이 재생은 독립 OOS 주장이 아니라 후행 진단이다.</small>`;
  }

  function renderIdealHypothesisAnalysis() {
    const a = payload.ideal_hypothesis_analysis;
    const e = a.evidence;
    const d = a.draft;
    $("#idealVerdict").innerHTML = `<b>판단</b><p>${escapeHtml(a.verdict)}</p>`;
    $("#idealEvidence").innerHTML = [
      ["조심스러운 may 표현", `${e.may_hypotheses}/${e.hypotheses}`, "생성된 모든 가설"],
      ["co-occur 연관 표현", `${e.cooccur_hypotheses}/${e.hypotheses}`, "원인보다 동시 관측"],
      ["Spec 단계 미결정 항목", fmt(e.unresolved_items), `6개 가설 · 평균 ${decimal(e.mean_unresolved_items)}개`],
      ["가설에서 나온 청산", `0/${e.contracts}`, "8개 계약 모두 source exit 없음"],
    ].map(([label, value, note]) => `<article><span>${label}</span><b>${value}</b><small>${note}</small></article>`).join("");
    $("#academicCauseChain").innerHTML = a.cause_chain.map((row, index) => `<article><span>0${index + 1}</span><h4>${escapeHtml(row.title)}</h4><p>${escapeHtml(row.body)}</p></article>`).join("");
    $("#generationFormula").innerHTML = `
      <article><span>현재</span><p>${escapeHtml(a.current_formula)}</p></article>
      <i>→</i>
      <article class="ideal"><span>이상적</span><p>${escapeHtml(a.ideal_formula)}</p></article>`;

    $("#idealQuestion").innerHTML = `<b>질문부터 바꾸기</b><p>${escapeHtml(a.ideal_generation.question)}</p>`;
    $("#idealBlocks").innerHTML = a.ideal_generation.required_blocks.map((row, index) => `<article><span>${index + 1}</span><h4>${escapeHtml(row.title)}</h4><p>${escapeHtml(row.body)}</p></article>`).join("");
    $("#idealPrediction").innerHTML = `<b>예상되는 변화</b><p>${escapeHtml(a.ideal_generation.prediction)}</p>`;

    $("#draftHeader").innerHTML = `<div><span>${escapeHtml(d.policy_schema)}</span><h4>${escapeHtml(d.name)}</h4></div><b>${escapeHtml(d.status)}</b>`;
    $("#draftThesis").textContent = d.thesis;
    $("#draftSteps").innerHTML = d.steps.map((row, index) => `<article><span>${escapeHtml(row.state)}</span><i>${index + 1}</i><div><h5>${escapeHtml(row.title)}</h5><p>${escapeHtml(row.body)}</p></div></article>`).join("");
    $("#draftWhy").innerHTML = `<b>왜 더 가까운가</b><span>${escapeHtml(d.why_closer)}</span>`;
    $("#draftBoundary").innerHTML = `<b>현재 경계</b><span>${escapeHtml(d.boundary)}</span>`;
  }

  function featureRows(rows, maxCount) {
    return rows.map((row) => `<article class="cs-feature-row">
      <header><code>${escapeHtml(row.feature)}</code><small>${escapeHtml(featureGlosses[row.feature] || "")}</small></header>
      <div class="cs-feature-bars">
        <div><span>전</span><i><b style="width:${100 * row.before / maxCount}%"></b></i></div>
        <div class="after"><span>후</span><i><b style="width:${100 * row.after / maxCount}%"></b></i></div>
      </div>
      <strong>${row.before} → ${row.after}</strong>
    </article>`).join("");
  }

  function renderFeatures() {
    const g = payload.generation;
    const names = new Set([...Object.keys(g.before_feature_usage), ...Object.keys(g.after_feature_usage)]);
    const rows = [...names].map((feature) => ({
      feature,
      before: g.before_feature_usage[feature] || 0,
      after: g.after_feature_usage[feature] || 0,
    })).map((row) => ({...row, delta: row.after - row.before}));
    const gains = rows.filter((row) => row.delta > 0).sort((a, b) => b.delta - a.delta || b.after - a.after || a.feature.localeCompare(b.feature)).slice(0, 5);
    const losses = rows.filter((row) => row.delta < 0).sort((a, b) => a.delta - b.delta || b.before - a.before || a.feature.localeCompare(b.feature)).slice(0, 6);
    const maxCount = Math.max(1, ...rows.flatMap((row) => [row.before, row.after]));
    const unionCount = g.before_feature_names + g.after_feature_names - g.shared_feature_names;
    $("#featureSummary").innerHTML = `
      <article><span>고유 시장지표 이름</span><b>${g.before_feature_names} → ${g.after_feature_names}</b><small>Agent가 실제 가설 근거로 인용</small></article>
      <article><span>공통 이름</span><b>${g.shared_feature_names}/${unionCount}</b><small>겹침률 ${g.feature_name_jaccard_percent}%</small></article>
      <article class="takeaway"><span>핵심 이동</span><b>OFI 깊이 → 가격·microprice·장부 회복</b><small>재료는 크게 교체됐지만 반등 이야기는 여전히 우세</small></article>`;
    $("#featureGains").innerHTML = featureRows(gains, maxCount);
    $("#featureLosses").innerHTML = featureRows(losses, maxCount);
  }

  function clueChips(values, emptyText) {
    if (!values.length) return `<span class="muted">${emptyText}</span>`;
    return `<div class="cs-chip-list">${values.map((value) => `<code>${escapeHtml(value.replace("::", " · "))}</code>`).join("")}</div>`;
  }

  function hypothesisCard(row) {
    return `<article class="cs-hypothesis">
      <div class="cs-hypothesis-top"><span>${escapeHtml(row.family_label)}</span><span class="pattern">${escapeHtml(row.horizon_pattern_label)}</span></div>
      <h4>${escapeHtml(row.title)}</h4>
      <p>${escapeHtml(row.thesis)}</p>
      <details><summary>가설 근거 ${row.clues.length}개 보기</summary><div class="cs-chip-list">${row.clues.map((clue) => `<code>${escapeHtml(clue.feature_form)} · ${escapeHtml(clue.feature)} · ${clue.direction === "higher_in_profit" ? "수익 장면에서 높음" : "수익 장면에서 낮음"}</code>`).join("")}</div></details>
    </article>`;
  }

  function renderCluster(clusterId) {
    selectedCluster = clusterId;
    const row = payload.clusters.find((item) => item.cluster_id === clusterId);
    document.querySelectorAll("#clusterTabs button").forEach((button) => button.classList.toggle("active", button.dataset.cluster === clusterId));
    const b = row.profile.before;
    const a = row.profile.after;
    $("#clusterOverview").innerHTML = `
      <header><div><span>${row.cluster_id}</span><h3>${escapeHtml(row.cluster_label)}</h3></div><b>가설 ${row.before.hypothesis_count} → ${row.after.hypothesis_count}</b></header>
      <p>${escapeHtml(row.reading)}</p>
      <div class="cs-cluster-stats">
        <div><small>가설에 쓴 시장지표</small><b>${b.selected_features} → ${a.selected_features}</b></div>
        <div><small>선택 후보 행</small><b>${b.selected_candidate_rows} → ${a.selected_candidate_rows}</b></div>
        <div><small>근거 조합</small><b>${row.clue_comparison.before_count} → ${row.clue_comparison.after_count}</b></div>
        <div><small>근거 조합 겹침률</small><b>${row.clue_comparison.jaccard_percent}%</b></div>
      </div>`;
    $("#clueDelta").innerHTML = `
      <article class="added"><h4>새로 사용한 clue ${row.clue_comparison.added.length}개</h4>${clueChips(row.clue_comparison.added, "새 clue 없음")}</article>
      <article><h4>더는 사용하지 않은 clue ${row.clue_comparison.removed.length}개</h4>${clueChips(row.clue_comparison.removed, "제외된 clue 없음")}</article>`;
    $("#beforeHypotheses").innerHTML = row.before.hypotheses.map(hypothesisCard).join("");
    $("#afterHypotheses").innerHTML = row.after.hypotheses.map(hypothesisCard).join("");
  }

  function renderClusters() {
    $("#clusterTabs").innerHTML = payload.clusters.map((row) => `<button type="button" role="tab" data-cluster="${row.cluster_id}">${row.cluster_id} <small>${row.before.hypothesis_count}→${row.after.hypothesis_count}</small></button>`).join("");
    $("#clusterTabs").addEventListener("click", (event) => {
      const button = event.target.closest("button[data-cluster]");
      if (button) renderCluster(button.dataset.cluster);
    });
    renderCluster(selectedCluster);
  }

  function wireNavigation() {
    const menu = $(".menu");
    const scrim = $(".nav-scrim");
    if (!menu || !scrim) return;
    menu.addEventListener("click", () => {
      const opened = document.body.classList.toggle("nav-open");
      menu.setAttribute("aria-expanded", String(opened));
    });
    scrim.addEventListener("click", () => {
      document.body.classList.remove("nav-open");
      menu.setAttribute("aria-expanded", "false");
    });
  }

  async function main() {
    wireNavigation();
    try {
      const response = await fetch(DATA_URL, {cache: "no-store"});
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      payload = await response.json();
      renderHero(); renderJudgement(); renderProfile(); renderFamilies(); renderQualityEconomics(); renderFeatures(); renderClusters(); renderIdealHypothesisAnalysis();
    } catch (error) {
      const box = $("#loadError");
      box.hidden = false;
      box.textContent = `비교 데이터를 불러오지 못했습니다: ${error.message}`;
    }
  }

  main();
})();
