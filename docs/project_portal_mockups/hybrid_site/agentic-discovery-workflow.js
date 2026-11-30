(() => {
  "use strict";

  const DATA_URL = "agentic-discovery-workflow.json?v=20260813-v4";
  const byId = (id) => document.getElementById(id);
  const node = (tag, className = "", text = "") => {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== "") el.textContent = text;
    return el;
  };
  const append = (parent, ...children) => {
    children.forEach((child) => parent.appendChild(child));
    return parent;
  };
  const number = (value, digits = 0) => Number(value).toLocaleString("ko-KR", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
  const signed = (value, digits = 0) => `${Number(value) >= 0 ? "+" : ""}${number(value, digits)}`;
  const percent = (value, digits = 0) => `${number(Number(value) * 100, digits)}%`;

  function metric(label, value) {
    return append(node("div", "metric-box"), node("strong", "", value), node("span", "", label));
  }

  function conditionText([feature, operator, quantile]) {
    const featureLabels = {
      obi_ex_bbo: "OBI (BBO 제외)",
      "raw:ask_queue_depth_at_l1": "ask L1 잔량",
      "raw:spread_bps": "spread",
      "exit:obi_5": "OBI 5레벨",
    };
    return `${featureLabels[feature] || feature} ${operator} 전일 q${number(Number(quantile) * 100)}`;
  }

  function renderPositiveAlgorithms(data) {
    const overview = byId("winnerOverview");
    const m10 = data.rows.find((row) => row.variant === "M10");
    const m3 = data.rows.find((row) => row.variant === "M3");
    append(
      overview,
      metric("양수 연구 알고리즘", number(data.count)),
      metric("M10 · 19일 합계", `${signed(m10.combined.combined_total_net_bps, 1)}bp`),
      metric("M3 · 19일 합계", `${signed(m3.combined.combined_total_net_bps, 1)}bp`),
      metric("재생에 포함한 비용", `${number(m10.fee.observed_fee_bps)}bp`),
    );

    const blockLabels = {
      MARCH_BACKWARD: "3/23~31 · 과거 진단",
      APRIL_DISCOVERY: "4/09~17 · 발굴",
      APRIL_EXPOSED_LATER: "4/20~24 · 노출 이후",
    };
    const cards = byId("winningAlgorithmCards");
    data.rows.forEach((row) => {
      const card = node("article", `winning-algorithm ${row.variant.toLowerCase()}`);
      const title = append(
        node("header", "winning-head"),
        append(node("div"), node("span", "", row.tier), node("h3", "", row.candidate_id)),
        append(node("div", "combined-result"), node("strong", "", `${signed(row.combined.combined_total_net_bps, 1)}bp`), node("small", "", `${number(row.combined.positive_days)} / ${number(row.combined.days)} 양수일`)),
      );

      const rules = node("div", "algorithm-rule-grid");
      const entry = append(node("article"), node("span", "", "ENTRY"), node("strong", "", row.entry.conditions.map(conditionText).join(" AND ")), node("p", "", "조건이 새로 켜진 첫 tick · 전일 종목별 기준"));
      const event = append(node("article"), node("span", "", "EVENT GUARD"), node("strong", "", `${row.episode_guard.definition_id} · episode당 최대 ${number(row.episode_guard.maximum_submitted_attempts_per_episode)}회`), node("p", "", "OBI·ask 잔량·spread가 모두 전일 q50 쪽으로 돌아온 False 구간에서만 reset"));
      const execution = append(node("article"), node("span", "", "EXECUTION"), node("strong", "", `PASSIVE BID · 최대 ${number(row.execution.max_wait_seconds)}초 대기`), node("p", "", row.claim_boundary.integrated_retry_timing_replayed ? "episode와 다음 재시도 timing까지 통합 재생" : "저장된 attempt anchor 위 shadow 체결"));
      const exit = append(node("article"), node("span", "", "EXIT + COST"), node("strong", "", `${row.exit.rule.map(conditionText).join(" AND ")} · 비용 ${number(row.fee.observed_fee_bps)}bp`), node("p", "", `fallback: stop ${number(row.exit.fallback.stop_bps)}bp · target ${number(row.exit.fallback.target_bps)}bp · 최대 ${number(row.exit.fallback.max_hold_seconds)}초`));
      append(rules, entry, event, execution, exit);

      const table = node("div", "algorithm-results");
      append(table, append(node("div", "algorithm-result-row head"), node("b", "", "재생 구간"), node("span", "", "시도 / 체결"), node("span", "", "총 net"), node("span", "", "시도당 / 체결당"), node("span", "", "양수일")));
      row.blocks.forEach((block) => {
        append(table, append(
          node("div", "algorithm-result-row positive"),
          node("b", "", blockLabels[block.block] || block.block),
          node("span", "", `${number(block.attempts)} / ${number(block.fills)}`),
          node("span", "", `${signed(block.total_net_bps, 1)}bp`),
          node("span", "", `${signed(block.net_bps_per_attempt, 2)} / ${signed(block.net_bps_per_fill, 2)}bp`),
          node("span", "", `${number(block.positive_days)} / ${number(block.dates)}`),
        ));
      });

      const dateCi = row.march_robustness.date_cluster_bootstrap.bootstrap_ci95_net_bps;
      const symbolCi = row.march_robustness.symbol_day_cluster_bootstrap.bootstrap_ci95_net_bps;
      const robustness = append(
        node("div", "algorithm-boundary"),
        node("b", "", "March 결과의 남은 불확실성"),
        node("p", "", `날짜 bootstrap 95% 구간 ${signed(dateCi[0], 0)}~${signed(dateCi[1], 0)}bp · 종목×날짜 구간 ${signed(symbolCi[0], 0)}~${signed(symbolCi[1], 0)}bp. 둘 다 0 포함.`),
        node("p", "", `양수 종목 ${number(row.march_robustness.positive_symbols)} · 음수 종목 ${number(row.march_robustness.negative_symbols)} · 상위 3종목이 gross 양수의 ${percent(row.march_robustness.top_3_share_of_gross_positive, 1)}.`),
      );
      append(card, title, rules, table, robustness);
      cards.appendChild(card);
    });
  }

  function renderExperimentAtlas(data) {
    const groupLabels = {
      CLEAN_SAFE: "안전한 수익 장면",
      "CAUSAL RETEST": "인과 재검사",
      "ENTRY DIAGNOSIS": "진입 진단",
      "EXIT LEDGER": "청산 거래장부",
      "RE-ENTRY": "재진입",
      EPISODE: "같은 시장 사건",
      EXECUTION: "체결",
      "POLICY REPLAY": "거래 규칙 재시험",
      "PIPELINE POWER": "탐색 감도",
      AGENT: "Agent",
      TEMPORAL: "긴 시간 시장지표",
      OUTPUT: "양수 후보 결과",
    };
    const filters = byId("experimentFilters");
    const list = byId("experimentAtlasList");
    const counts = data.rows.reduce((acc, row) => {
      acc[row.group] = (acc[row.group] || 0) + 1;
      return acc;
    }, {});

    const filterRows = [["ALL", "전체", data.count], ...data.groups.map((group) => [group, groupLabels[group] || group, counts[group] || 0])];
    filterRows.forEach(([group, label, count], index) => {
      const button = node("button", index === 0 ? "active" : "");
      button.type = "button";
      button.dataset.group = group;
      append(button, node("b", "", label), node("span", "", number(count)));
      filters.appendChild(button);
    });

    data.rows.forEach((row, index) => {
      const card = node("details", `atlas-card group-${row.group.toLowerCase().replaceAll(" ", "-")}`);
      card.dataset.group = row.group;
      if (index < 3) card.open = true;
      const summary = node("summary");
      append(
        summary,
        node("span", "atlas-id", row.experiment_id),
        append(node("div"), node("small", "", groupLabels[row.group] || row.group), node("strong", "", row.title)),
        node("b", "atlas-result", row.result),
      );

      const body = node("div", "atlas-body");
      const question = append(node("article", "atlas-question"), node("span", "", "연구 질문"), node("p", "", row.question));
      const test = append(node("article", "atlas-test"), node("span", "", "실제로 한 비교"), node("p", "", row.test));
      const metrics = node("div", "atlas-metrics");
      row.metrics.forEach((value) => append(metrics, node("span", "", value)));
      const reading = node("div", "atlas-reading-grid");
      append(
        reading,
        append(node("article", "finding"), node("span", "", "관측"), node("p", "", row.finding)),
        append(node("article", "revision"), node("span", "", "다음 가설 수정"), node("p", "", row.revision)),
      );
      const footer = node("div", "atlas-footer");
      const link = node("a", "", "상세 결과 보기 →");
      link.href = row.link;
      append(footer, append(node("p"), node("b", "", "해석 경계 "), document.createTextNode(row.boundary)), link);
      append(body, append(node("div", "atlas-question-grid"), question, test), metrics, reading, footer);
      append(card, summary, body);
      list.appendChild(card);
    });

    filters.addEventListener("click", (event) => {
      const button = event.target.closest("button[data-group]");
      if (!button) return;
      const group = button.dataset.group;
      filters.querySelectorAll("button").forEach((item) => item.classList.toggle("active", item === button));
      list.querySelectorAll(".atlas-card").forEach((card) => {
        card.hidden = group !== "ALL" && card.dataset.group !== group;
      });
    });
  }

  function renderCausalFlip(data) {
    const root = byId("causalFlip");
    append(
      root,
      append(node("div", "flip-cell"), node("span", "", "기존 보고"), node("strong", "", `${signed(data.old_reported_total_net_bps)}bp`), node("small", "", "비인과 참조 포함")),
      node("div", "flip-arrow", "→"),
      append(node("div", "flip-cell negative"), node("span", "", "전일 기준 재검사"), node("strong", "", `${signed(data.prior_day_retest_total_net_bps)}bp`), node("small", "", "2026-04-09~15")),
    );
  }

  function renderHypotheses(rows) {
    const root = byId("hypothesisVersions");
    const groups = [
      { label: "RQ1 · 어떤 시장 상태가 반등하는가?", rows: rows.slice(0, 2), ids: ["RQ1-H0", "RQ1-H1"] },
      { label: "RQ2 · 왜 뒤 시도가 약해지는가?", rows: rows.slice(2, 4), ids: ["RQ2-H0", "RQ2-H1"] }
    ];
    groups.forEach((group, groupIndex) => {
      const card = node("section", "hypothesis-question");
      card.append(node("h4", "", group.label));
      group.rows.forEach((row, index) => {
        const copy = row.version === "H0" ? "극단적인 정적 상태면 충분" : row.version === "H1" ? "정적 상태에 동적 activity 필요" : row.version === "H2" ? "단순 시간 노후화만으로 설명" : "사건 출생 품질·시간 변화·재시도 선별 혼합";
        append(card, append(node("article", "hypothesis-node"), node("span", "", `${group.ids[index]} · source ${row.version}`), node("b", "", row.title), node("p", "", copy)));
      });
      root.append(card);
      if (groupIndex === 0) root.append(node("div", "question-shift", "질문 전환 →"));
    });
  }

  function renderPower(data) {
    const metrics = byId("powerMetrics");
    append(
      metrics,
      metric("80% mechanism recovery 경계", `${number(data.detection_boundary_bps_at_80pct.mechanism_recovery)}bp`),
      metric("80% relaxed survival 경계", `${number(data.detection_boundary_bps_at_80pct.relaxed_survival)}bp`),
      metric("null 우연 양수 선택", percent(data.null_false_promotion_rate)),
      metric("Agent 의미 보존", `${number(data.agent_profiles)} / ${number(data.agent_profiles)}`),
    );
    const chart = byId("powerChart");
    data.results.forEach((row) => {
      const item = node("div", "power-row");
      const track = node("div", "power-track");
      const bar = node("i");
      bar.style.width = `${row.mechanism_recovery_rate * 100}%`;
      track.appendChild(bar);
      append(item, node("b", "", `${number(row.effect_bps)}bp`), track, node("span", "", `회수 ${percent(row.mechanism_recovery_rate)}`));
      chart.appendChild(item);
    });
  }

  function renderCritic(data) {
    const root = byId("criticMetrics");
    append(
      root,
      metric("실제 Agent 호출", number(data.actual_agent_calls)),
      metric("경쟁 메커니즘", number(data.counts.competing_mechanisms)),
      metric("구별 실험", number(data.counts.experiments)),
      metric("semantic check", data.all_checks_passed ? "PASS" : "FAIL"),
    );
  }

  function renderObservations(data) {
    const root = byId("observationRoles");
    const labels = {
      STRATEGY_OBSERVATION: "현재·과거 전략 관측",
      DIAGNOSTIC_LABEL: "미래 진단 라벨",
      IDENTIFIER: "식별자",
    };
    Object.entries(data.role_counts).forEach(([key, value]) => {
      append(root, append(node("article", "role-card"), node("strong", "", number(value)), node("span", "", labels[key] || key)));
    });
  }

  function renderCandidateFunnel(data) {
    const root = byId("candidateFunnel");
    const rows = [
      ["H3 조합", data.candidate_combinations],
      ["April 양수", data.promoted_count],
      ["통합 timing", data.tiers.positive_integrated_timing_snapshot],
      ["독립 OOS·실거래", data.pristine_oos_or_live_verified],
    ];
    rows.forEach(([label, value]) => append(root, append(node("div", "funnel-step"), node("strong", "", number(value)), node("span", "", label))));
  }

  function renderMarch(data) {
    const root = byId("marchCandidates");
    append(root, append(node("div", "candidate-row head"), node("b", "", "알고리즘"), node("span", "", "체결"), node("span", "", "시도당"), node("span", "", "총 net bp")));
    data.candidate_rows.forEach((row) => {
      const line = node("div", `candidate-row${row.positive ? " positive" : ""}`);
      append(line, node("b", "", row.candidate_id), node("span", "", number(row.fills)), node("span", "", signed(row.mean_net_bps_per_attempt, 2)), node("span", "", signed(row.total_net_bps_across_fills, 1)));
      root.appendChild(line);
    });
  }

  function renderStage1(data) {
    const root = byId("stage1Metrics");
    append(
      root,
      metric("실제 Agent 호출", number(data.actual_agent_calls)),
      metric("정책 후보", number(data.candidate_count)),
      metric("두 block 생존", number(data.positive_in_both_withheld_blocks)),
    );
  }

  function renderStage2(data) {
    const root = byId("stage2Metrics");
    append(
      root,
      metric("통제 사례", number(data.overall.cases)),
      metric("실패 위치", `${number(data.overall.attribution_accuracy * data.overall.cases)} / ${number(data.overall.cases)}`),
      metric("구별 실험", `${number(data.overall.experiment_coverage_rate * data.overall.cases)} / ${number(data.overall.cases)}`),
    );
    const labels = {
      RETRY_POLICY: "재시도",
      ENTRY_EXECUTION: "진입 실행",
      EXIT_POLICY: "청산",
      COMPOSITION_CONFOUNDING: "혼동",
      SIGNAL_VALIDITY: "신호",
      CONCENTRATION: "집중",
      EVENT_SEMANTICS: "사건 의미",
    };
    const matrix = byId("caseMatrix");
    data.cases.forEach((row) => append(matrix, append(node("div", "case-cell"), node("b", "", row.case_id), node("span", "", labels[row.primary_layer_expected] || row.primary_layer_expected))));
  }

  function renderTemporal(data) {
    const root = byId("temporalMetrics");
    append(
      root,
      metric("기본 채굴 Feature", number(data.default_mining_feature_count)),
      metric("새 진단 Feature", number(data.diagnostic_feature_count)),
      metric("첫→4+ 방향 반복", `${number(data.repeated_later_shift_count)} / ${number(data.diagnostic_feature_count)}`),
      metric("출생 차이 반복", `${number(data.repeated_birth_difference_count)} / ${number(data.diagnostic_feature_count)}`),
    );
    const chart = byId("cooldownChart");
    append(chart, append(node("div", "cooldown-head"), node("b", "", "cooldown"), node("span", "", "Discovery 총 net bp"), node("span", "", "이후 기간 총 net bp")));
    const discovery = new Map(data.cooldown.discovery.map((row) => [Number(row.cooldown_seconds), row]));
    const validation = new Map(data.cooldown.validation.map((row) => [Number(row.cooldown_seconds), row]));
    [0, 60, 300].forEach((seconds) => {
      const row = node("div", "cooldown-row");
      const d = discovery.get(seconds);
      const v = validation.get(seconds);
      const dCell = append(node("div", `cooldown-value ${d.total_queue_net_bps >= 0 ? "positive" : "negative"}`), node("i"), node("span", "", `${signed(d.total_queue_net_bps, 0)}bp · ${number(d.attempts)}회`));
      const vCell = append(node("div", `cooldown-value ${v.total_queue_net_bps >= 0 ? "positive" : "negative"}`), node("i"), node("span", "", `${signed(v.total_queue_net_bps, 0)}bp · ${number(v.attempts)}회`));
      append(row, node("b", "", `${seconds}초`), dCell, vCell);
      chart.appendChild(row);
    });
  }

  function render(data) {
    renderPositiveAlgorithms(data.positive_algorithms);
    renderExperimentAtlas(data.experiment_atlas);
    renderCausalFlip(data.causal_failure);
    renderHypotheses(data.causal_failure.hypothesis_versions);
    renderPower(data.power_audit);
    renderCritic(data.mechanism_critic);
    renderObservations(data.observation_space);
    renderCandidateFunnel(data.positive_candidates);
    renderMarch(data.march_backward);
    renderStage1(data.agent_benchmarks.stage1);
    renderStage2(data.agent_benchmarks.stage2);
    renderTemporal(data.temporal_catalog);
    byId("dataTimestamp").textContent = `데이터 생성 ${new Date(data.generated_at).toLocaleString("ko-KR", { timeZone: "UTC" })} UTC · source ${number(data.sources.length)}개`;
  }

  fetch(DATA_URL, { cache: "no-store" })
    .then((response) => {
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      return response.json();
    })
    .then(render)
    .catch((error) => {
      byId("dataTimestamp").textContent = `데이터를 읽지 못함: ${error.message}`;
      console.error(error);
    });
})();
