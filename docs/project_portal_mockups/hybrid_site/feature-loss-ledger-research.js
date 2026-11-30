(function () {
  "use strict";

  const DATA_URL = "feature-loss-ledger-research-data.json?v=20260813-v7";
  const SVG_NS = "http://www.w3.org/2000/svg";
  const pathLabel = {
    BEST: "최고 수익",
    TYPICAL_PROFIT: "보통 수익",
    TYPICAL_LOSS: "보통 손실",
    WORST: "최대 손실"
  };
  const blockLabel = {
    MARCH_BACKWARD: "March 과거 방향 진단",
    APRIL_DISCOVERY: "April 발굴",
    APRIL_EXPOSED_LATER: "April 노출 이후"
  };
  const hypothesisCopy = {
    H0: ["극단 호가 상태면 충분", "정적인 극단값 자체가 수익 반등 진입을 만든다는 시작 가설."],
    H1: ["동적 활동이 함께 필요", "같은 극단 상태라도 실제 거래 활동이 붙어야 반등한다는 수정."],
    H2: ["같은 사건 안에서 신호가 낡음", "사건이 오래 이어질수록 방향 우위가 시간 때문에 줄어든다는 가설."],
    H3: ["출생 품질·노후화·재시도 선별의 혼합", "오래 남을 사건은 시작부터 다르고, 재시도 표본도 이전 실패 경로가 골라낸다는 현재 설명."]
  };

  function byId(id) { return document.getElementById(id); }
  function clear(target) { while (target.firstChild) target.removeChild(target.firstChild); }
  function node(tag, className, textValue) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (textValue !== undefined) element.textContent = textValue;
    return element;
  }
  function svgNode(tag, attrs, textValue) {
    const element = document.createElementNS(SVG_NS, tag);
    Object.entries(attrs || {}).forEach(([key, value]) => element.setAttribute(key, String(value)));
    if (textValue !== undefined) element.textContent = textValue;
    return element;
  }
  function number(value, digits) {
    if (value === null || value === undefined || Number.isNaN(Number(value))) return "—";
    return Number(value).toLocaleString("ko-KR", {
      minimumFractionDigits: digits || 0,
      maximumFractionDigits: digits || 0
    });
  }
  function signed(value, digits) {
    if (value === null || value === undefined) return "—";
    return `${Number(value) >= 0 ? "+" : ""}${number(value, digits)}bp`;
  }
  function percent(part, total) { return total > 0 ? (part / total) * 100 : 0; }
  function shortDate(value) { return `${String(value).slice(4, 6)}.${String(value).slice(6, 8)}`; }

  function renderCohorts(data) {
    const target = byId("cohortDefinitions");
    data.audit.method.cohorts.forEach((item, index) => {
      const card = node("article");
      card.append(node("small", "", `GROUP ${index + 1}`));
      card.append(node("b", "", item.label));
      card.append(node("span", "", item.meaning));
      card.title = item.rule;
      target.append(card);
    });
  }

  function renderAudit(data) {
    const chart = byId("auditPopulationChart");
    const detail = byId("auditPopulationDetail");
    const note = byId("auditModeNote");
    const buttons = Array.from(document.querySelectorAll("[data-audit-mode]"));
    let mode = "cohort";
    let selected = 0;

    function drawDetail(item) {
      clear(detail);
      const copy = node("p", "", item.reading);
      const link = node("a", "", "원본 페이지 →");
      link.href = item.link;
      detail.append(copy, link);
    }

    function draw() {
      clear(chart);
      data.audit.populations.forEach((item, index) => {
        const row = node("div", `audit-row${index === selected ? " active" : ""}`);
        row.tabIndex = 0;
        row.setAttribute("role", "button");
        row.setAttribute("aria-label", `${item.label} 상세 보기`);
        const label = node("div", "audit-label");
        label.append(node("b", "", item.label), node("small", "", `${item.period} · ${number(item.algorithms)} 알고리즘 관측`));
        const track = node("div", "audit-track");
        let valueText;
        if (mode === "cohort" && item.cohort_mode === "loss_only") {
          const segment = node("i", "loss-only");
          segment.style.width = "100%";
          segment.title = `손실 전용 장부 ${number(item.fills)}체결 · 수익군 대조 없음`;
          track.append(segment);
          valueText = `${number(item.fills)} 손실만`;
        } else if (mode === "cohort") {
          const total = item.adverse + item.other_loss + item.profit;
          [["adverse", item.adverse], ["other-loss", item.other_loss], ["profit", item.profit]].forEach(([className, value]) => {
            const segment = node("i", className);
            segment.style.width = `${percent(value, total)}%`;
            segment.title = `${className === "adverse" ? "최고 BID 음수" : className === "other-loss" ? "나머지 손실" : "수익"} ${number(value)}`;
            track.append(segment);
          });
          valueText = `${number(total)} 체결`;
        } else if (item.distinct_signals !== null && item.duplicate_rows !== null) {
          const total = item.distinct_signals + item.duplicate_rows;
          [["unique", item.distinct_signals], ["duplicate", item.duplicate_rows]].forEach(([className, value]) => {
            const segment = node("i", className);
            segment.style.width = `${percent(value, total)}%`;
            segment.title = `${className === "unique" ? "고유 신호" : "중복행"} ${number(value)}`;
            track.append(segment);
          });
          valueText = `${number(item.distinct_signals)} 고유`;
        } else {
          const missing = node("i", "duplicate");
          missing.style.width = "100%";
          missing.title = "이 산출물에는 고유 신호 식별자를 따로 저장하지 않음";
          track.append(missing);
          valueText = "분리 미저장";
        }
        const value = node("div", "audit-value", valueText);
        const choose = () => { selected = index; draw(); drawDetail(item); };
        row.addEventListener("click", choose);
        row.addEventListener("keydown", (event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); choose(); } });
        row.append(label, track, value);
        chart.append(row);
      });
    }

    buttons.forEach((button) => button.addEventListener("click", () => {
      mode = button.dataset.auditMode;
      buttons.forEach((item) => item.classList.toggle("active", item === button));
      note.textContent = mode === "cohort"
        ? "막대 = 최고 BID 음수 손실 + 나머지 손실 + 수익"
        : "파랑 = 고유 원시 신호 · 회색 = 알고리즘/window 중복행";
      draw();
    }));
    draw();
    drawDetail(data.audit.populations[selected]);
  }

  function renderEvidence(data) {
    const strength = byId("strengthList");
    const limits = byId("limitList");
    strength.className = "evidence-list";
    limits.className = "evidence-list";
    data.audit.strengths.forEach((textValue, index) => {
      const item = node("article");
      item.append(node("i", "", String(index + 1).padStart(2, "0")), node("p", "", textValue));
      strength.append(item);
    });
    data.audit.limits.forEach((entry, index) => {
      const item = node("article");
      const copy = node("p");
      copy.append(node("b", "", entry.title), document.createTextNode(entry.detail));
      item.append(node("i", "", String(index + 1).padStart(2, "0")), copy);
      limits.append(item);
    });
  }

  function renderAcademicEvaluation(data) {
    const evaluation = data.audit.academic_evaluation;
    const verdict = byId("academicVerdict");
    const verdictCopy = node("div");
    verdictCopy.append(
      node("span", "", "ACADEMIC VERDICT"),
      node("h3", "", evaluation.verdict.title),
      node("p", "", evaluation.verdict.body)
    );
    const analogy = node("blockquote", "", evaluation.verdict.analogy);
    verdict.append(verdictCopy, analogy);

    const target = byId("academicEvidence");
    function makeCard(term, title, status, statusClass) {
      const card = node("article", "academic-card");
      const header = node("header");
      const heading = node("div");
      heading.append(node("small", "", term), node("h3", "", title));
      header.append(heading, node("span", statusClass || "", status));
      const body = node("div", "academic-card-body");
      card.append(header, body);
      target.append(card);
      return { card, body };
    }
    function metric(label, value, note) {
      const item = node("div", "academic-metric");
      item.append(node("small", "", label), node("strong", "", value));
      if (note) item.append(node("span", "", note));
      return item;
    }
    function judgment(body, textValue) {
      body.append(node("p", "academic-judgment", textValue));
    }

    const association = evaluation.association;
    const associationCard = makeCard("DESCRIPTIVE ASSOCIATION", "관측된 feature 차이는 일부 남았음", "관측 증거 O", "pass");
    associationCard.card.classList.add("featured");
    const associationMetrics = node("div", "academic-metrics four");
    associationMetrics.append(
      metric("중복 전 중앙값 차이", `+${number(association.pooled_delta_pp, 2)}%p`, association.feature),
      metric("중복 제거 뒤", `+${number(association.deduplicated_delta_pp, 2)}%p`, `rank-biserial ${number(association.deduplicated_rank_biserial, 3)}`),
      metric("알고리즘별 같은 방향", `${association.loss_higher_packages}/${association.non_tie_packages}`, `${number(association.package_direction_consistency_pct, 1)}%`),
      metric("다중검정 보정", `q=${Number(association.deduplicated_bh_q).toExponential(1)}`, "BH q-value")
    );
    associationCard.body.append(associationMetrics);
    judgment(associationCard.body, association.judgment);

    const heterogeneity = evaluation.heterogeneity;
    const heterogeneityCard = makeCard("EFFECT HETEROGENEITY", "모집단이 바뀌자 방향이 뒤집힘", "일반화 X", "fail");
    const flip = node("div", "effect-flip");
    const flipAxis = node("div", "effect-axis");
    const representative = node("i", "negative");
    representative.style.width = `${Math.abs(heterogeneity.representative_delta_pp) / 40 * 50}%`;
    const core = node("i", "positive");
    core.style.width = `${Math.abs(heterogeneity.core3_delta_pp) / 40 * 50}%`;
    flipAxis.append(representative, node("b", "", "0"), core);
    flip.append(
      node("div", "effect-labels", `대표 사례 ${number(heterogeneity.representative_delta_pp, 1)}%p`),
      flipAxis,
      node("div", "effect-labels right", `Core3 ${heterogeneity.core3_delta_pp >= 0 ? "+" : ""}${number(heterogeneity.core3_delta_pp, 1)}%p`)
    );
    heterogeneityCard.body.append(node("code", "academic-feature", heterogeneity.feature), flip);
    judgment(heterogeneityCard.body, heterogeneity.judgment);

    const dependence = evaluation.dependence;
    const dependenceCard = makeCard("PSEUDOREPLICATION", "거래행 79.6%는 알고리즘 간 중복 기록", "독립 표본 X", "fail");
    const stack = node("div", "dependence-stack");
    const unique = node("i", "unique");
    unique.style.width = `${100 - dependence.duplicate_pct}%`;
    unique.title = `고유 신호 ${number(dependence.unique_signals)}`;
    const duplicate = node("i", "duplicate");
    duplicate.style.width = `${dependence.duplicate_pct}%`;
    duplicate.title = `중복행 ${number(dependence.duplicate_rows)}`;
    stack.append(unique, duplicate);
    const dependenceMetrics = node("div", "academic-metrics three");
    dependenceMetrics.append(
      metric("알고리즘×체결행", number(dependence.algorithm_trade_rows)),
      metric("고유 원시 신호", number(dependence.unique_signals)),
      metric("중복행", `${number(dependence.duplicate_rows)} · ${number(dependence.duplicate_pct, 1)}%`)
    );
    dependenceCard.body.append(stack, dependenceMetrics);
    judgment(dependenceCard.body, dependence.judgment);

    const intervention = evaluation.intervention;
    const interventionCard = makeCard("INTERVENTION VALIDITY", "차단은 됐지만 경제성은 좋아지지 않음", "처방 실패", "fail");
    const attemptBars = node("div", "attempt-bars");
    [["Baseline", intervention.baseline_attempts, 100], ["Guard", intervention.guard_attempts, intervention.guard_attempts / intervention.baseline_attempts * 100]].forEach(([label, value, width]) => {
      const row = node("div");
      row.append(node("b", "", label));
      const track = node("span");
      const bar = node("i", label === "Guard" ? "guard" : "");
      bar.style.width = `${width}%`;
      track.append(bar);
      row.append(track, node("strong", "", number(value)));
      attemptBars.append(row);
    });
    const interventionMetrics = node("div", "academic-metrics two");
    interventionMetrics.append(
      metric("진입 시도", `-${number(intervention.attempt_reduction_pct, 1)}%`, `${number(intervention.baseline_attempts)} → ${number(intervention.guard_attempts)}`),
      metric("총손익 변화", signed(intervention.delta_net_bps, 1), "시도당 효율은 개선")
    );
    interventionCard.body.append(attemptBars, interventionMetrics);
    judgment(interventionCard.body, intervention.judgment);

    const definition = evaluation.definition_sensitivity;
    const definitionCard = makeCard("OUTCOME DEFINITION", "손실 정의만 바꿔도 성공률이 달라짐", "민감함", "warn");
    const definitionCompare = node("div", "definition-compare");
    definitionCompare.append(
      metric("최고 BID 음수 손실", `${definition.adverse_transfer_improved}/${definition.adverse_transfer_eligible}`, "다음 구간 총손익 개선"),
      node("i", "", "↔"),
      metric("전체 손실", `${definition.all_loss_transfer_improved}/${definition.all_loss_transfer_eligible}`, "다음 구간 총손익 개선")
    );
    definitionCard.body.append(definitionCompare);
    judgment(definitionCard.body, definition.judgment);

    const conflict = evaluation.objective_conflict;
    const conflictCard = makeCard("OBJECTIVE CONFLICT", "합산 손실 감소가 개선처럼 보인 착시", "지표 충돌", "warn");
    const conflictMetrics = node("div", "academic-metrics three");
    conflictMetrics.append(
      metric("합산 queue net", signed(conflict.delta_net_bps, 0), "손실 감소"),
      metric("양수 알고리즘 관측", `${conflict.baseline_positive} → ${conflict.guard_positive}`, "6개 감소"),
      metric("시도당 손익", `${number(conflict.baseline_bps_per_attempt, 3)} → ${number(conflict.guard_bps_per_attempt, 3)}bp`, "더 악화")
    );
    conflictCard.body.append(conflictMetrics);
    judgment(conflictCard.body, conflict.judgment);

    const validation = evaluation.validation;
    const validationCard = makeCard("EXTERNAL VALIDITY", "새 독립 확인 구간이 남지 않았음", "검증 0", "fail");
    validationCard.card.classList.add("wide");
    const validationMetrics = node("div", "academic-metrics three");
    validationMetrics.append(
      metric("Feature·q 선택", validation.selection_span),
      metric("고정 비교", validation.comparison_span),
      metric("그 다음 구간", validation.later_coverage)
    );
    validationCard.body.append(validationMetrics);
    judgment(validationCard.body, validation.judgment);
  }

  function renderGuards(data) {
    const chart = byId("guardTransferChart");
    const detail = byId("guardDetail");
    let selected = 0;
    function show(item) {
      const extra = item.baseline_net_bps === undefined
        ? ""
        : ` Baseline ${signed(item.baseline_net_bps, 1)} → guard ${signed(item.selected_net_bps, 1)}.`;
      clear(detail);
      const copy = node("span", "", `${item.judgment}${extra} `);
      const link = node("a", "", "원본 →");
      link.href = item.link;
      detail.append(copy, link);
    }
    function draw() {
      clear(chart);
      data.audit.guard_results.forEach((item, index) => {
        const row = node("div", `guard-row${index === selected ? " active" : ""}`);
        row.tabIndex = 0;
        row.setAttribute("role", "button");
        const label = node("b", "", item.label);
        const track = node("div", "guard-track");
        const eligible = node("i");
        eligible.style.width = `${percent(item.eligible, item.candidates)}%`;
        eligible.title = `고정 조건 통과 ${item.eligible}/${item.candidates}`;
        const improved = node("i", "improved");
        improved.style.width = `${percent(item.net_improved, item.candidates)}%`;
        improved.title = `다음 구간 총손익 개선 ${item.net_improved}/${item.candidates}`;
        track.append(eligible, improved);
        const value = node("span", "", `${item.net_improved} / ${item.eligible} 개선`);
        const choose = () => { selected = index; draw(); show(item); };
        row.addEventListener("click", choose);
        row.addEventListener("keydown", (event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); choose(); } });
        row.append(label, track, value);
        chart.append(row);
      });
    }
    draw();
    show(data.audit.guard_results[0]);
  }

  function renderFeatureCycles(data) {
    const chart = byId("featureCycleChart");
    const detail = byId("featureCycleDetail");
    const cycles = data.audit.feature_research_cycles;
    let selected = 0;
    function show(item) {
      clear(detail);
      const fields = [
        ["양수 패키지", `${item.baseline_positive} → ${item.result_positive} / ${item.packages}`],
        ["총손익", `${signed(item.baseline_net_bps, 0)} → ${signed(item.result_net_bps, 0)}`],
        ["시도당 손익", `${signed(item.baseline_bps_per_attempt, 2)} → ${signed(item.result_bps_per_attempt, 2)}`],
        ["남긴 시도", `${number(item.attempt_retention_pct, 1)}%`]
      ];
      fields.forEach(([label, value]) => {
        const block = node("div");
        block.append(node("small", "", label), node("b", "", value));
        detail.append(block);
      });
      const reading = node("div", "reading");
      reading.append(node("small", "", item.evidence_role), node("b", "", item.reading));
      const link = node("a", "", "원본 결과 →");
      link.href = item.link;
      reading.append(link);
      detail.append(reading);
    }
    function draw() {
      clear(chart);
      cycles.forEach((item, index) => {
        const before = percent(item.baseline_positive, item.packages);
        const after = percent(item.result_positive, item.packages);
        const color = item.result_positive > item.baseline_positive ? "#176a4b" : item.result_positive < item.baseline_positive ? "#a83d3d" : "#a86718";
        const row = node("div", `cycle-row${index === selected ? " active" : ""}`);
        row.tabIndex = 0;
        row.setAttribute("role", "button");
        row.setAttribute("aria-label", `${item.label} 상세 보기`);
        const label = node("div");
        label.append(node("b", "", item.label), node("small", "", item.family));
        const track = node("div", "cycle-track");
        track.style.setProperty("--cycle-before", `${before}%`);
        track.style.setProperty("--cycle-after", `${after}%`);
        track.style.setProperty("--cycle-color", color);
        const connector = node("i");
        connector.style.left = `${Math.min(before, after)}%`;
        connector.style.width = `${Math.max(1, Math.abs(after - before))}%`;
        track.append(connector);
        const value = node("span", "", `${item.baseline_positive} → ${item.result_positive} · Δ ${signed(item.delta_net_bps, 0)}`);
        const choose = () => { selected = index; draw(); show(item); };
        row.addEventListener("click", choose);
        row.addEventListener("keydown", (event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); choose(); } });
        row.append(label, track, value);
        chart.append(row);
      });
    }
    draw();
    show(cycles[0]);
  }

  function renderRepair(data) {
    renderDiagnosis(data.followup.diagnosis);
    renderUpgrade(data.followup.upgrade);
    const layers = byId("ledgerLayers");
    data.followup.ledger_layers.forEach((item, index) => {
      const card = node("div", `ledger-layer${index === 1 ? " active" : ""}`);
      card.tabIndex = 0;
      card.setAttribute("role", "button");
      card.append(node("small", "num", String(index + 1).padStart(2, "0")), node("b", "", item.label), node("small", "", item.question), node("span", "", item.artifact));
      card.addEventListener("click", () => {
        Array.from(layers.children).forEach((entry) => entry.classList.remove("active"));
        card.classList.add("active");
      });
      card.addEventListener("keydown", (event) => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); card.click(); } });
      layers.append(card);
    });
    drawStates(byId("marketStateMachine"), data.followup.market_event_states, "reset");
    drawStates(byId("orderStateMachine"), data.followup.order_policy_states, "cap");
  }

  function renderDiagnosis(diagnosis) {
    byId("diagnosisHeadline").textContent = diagnosis.headline;
    byId("diagnosisInterpretation").textContent = diagnosis.interpretation;
    const summary = byId("diagnosisSummary");
    diagnosis.summary.forEach((item, index) => {
      const card = node("article", index === 2 ? "focal" : "");
      card.append(
        node("small", "", item.label),
        node("b", "", item.title),
        node("p", "", item.detail)
      );
      summary.append(card);
    });

    const experiments = byId("diagnosisExperiments");
    diagnosis.experiments.forEach((item) => {
      const row = node("article", "experiment-row");
      const identity = node("div", "experiment-identity");
      identity.append(node("strong", "", item.id), node("small", "", item.role));

      const question = node("div", "experiment-question");
      question.append(node("small", "", "물은 것"), node("b", "", item.question), node("p", "", item.test));

      const evidence = node("div", "experiment-evidence");
      evidence.append(node("small", "", "실제 관측"));
      const metrics = node("ul");
      item.metrics.forEach((metricValue) => metrics.append(node("li", "", metricValue)));
      evidence.append(metrics);

      const verdict = node("div", "experiment-verdict");
      verdict.append(
        node("small", "", "판단"),
        node("b", "", item.result),
        node("p", "", item.finding),
        node("em", "", `장부 변경 · ${item.revision}`),
        node("span", "", `경계 · ${item.boundary}`)
      );
      row.append(identity, question, evidence, verdict);
      experiments.append(row);
    });
  }

  function renderUpgrade(upgrade) {
    const beforeAfter = byId("upgradeBeforeAfter");
    upgrade.before_after.forEach((item) => {
      const row = node("article");
      const axis = node("strong", "", item.axis);
      const before = node("div", "before");
      before.append(node("small", "", "기존"), node("b", "", item.before));
      const arrow = node("i", "", "→");
      const after = node("div", "after");
      after.append(node("small", "", "고도화"), node("b", "", item.after));
      row.append(axis, before, arrow, after, node("p", "", item.why));
      beforeAfter.append(row);
    });

    const decisionMap = byId("upgradeDecisionMap");
    upgrade.decision_map.forEach((item, index) => {
      const card = node("article");
      const problem = node("div", "decision-problem");
      problem.append(node("small", "", `문제 ${String(index + 1).padStart(2, "0")}`), node("b", "", item.problem));
      const idea = node("div", "decision-idea");
      idea.append(node("small", "", "해결 아이디어"), node("b", "", item.idea));
      const implementation = node("div", "decision-implementation");
      implementation.append(node("small", "", "실제 구현"), node("p", "", item.implementation));
      card.append(problem, node("i", "", "→"), idea, node("i", "", "→"), implementation);
      decisionMap.append(card);
    });

    const contract = upgrade.candidate_contract;
    const contractFlow = byId("candidateContract");
    const steps = [
      ["01 · 진입", contract.entry],
      ["02 · 사건 경계", contract.episode_korean],
      ["03 · 횟수", contract.attempt],
      ["04 · 실행", contract.executions.map((item) => `${item.id}: ${item.rule}`).join("\n")],
      ["05 · 청산", contract.exit],
      ["06 · 비용", contract.fee]
    ];
    steps.forEach(([label, copy], index) => {
      if (index > 0) contractFlow.append(node("i", "", "→"));
      const step = node("article", index === 2 ? "focal" : "");
      step.append(node("small", "", label), node("p", "", copy));
      contractFlow.append(step);
    });
    byId("candidateBoundary").textContent = `해석 경계 · ${contract.boundary}`;
  }

  function drawStates(target, states, focal) {
    states.forEach((state, index) => {
      if (index > 0) target.append(node("span", "state-arrow", "→"));
      target.append(node("div", `state-node${state.toLowerCase() === focal ? " focal" : ""}`, state));
    });
  }

  function renderHypotheses(data) {
    const tabs = byId("hypothesisTabs");
    const state = byId("hypothesisState");
    let selected = data.followup.hypotheses.length - 1;
    function draw() {
      Array.from(tabs.children).forEach((button, index) => {
        button.classList.toggle("active", index === selected);
        button.setAttribute("aria-selected", String(index === selected));
      });
      const item = data.followup.hypotheses[selected];
      const copy = hypothesisCopy[item.version] || [item.title, item.title];
      clear(state);
      const body = node("div");
      body.append(node("h4", "", copy[0]), node("p", "", copy[1]));
      state.append(node("strong", "", item.version), body, node("em", "", item.status.replaceAll("_", " ")));
    }
    data.followup.hypotheses.forEach((item, index) => {
      const button = node("button", "", item.version);
      button.type = "button";
      button.setAttribute("role", "tab");
      button.addEventListener("click", () => { selected = index; draw(); });
      tabs.append(button);
    });
    draw();
  }

  function scale(domainMin, domainMax, rangeMin, rangeMax) {
    const span = domainMax - domainMin || 1;
    return (value) => rangeMin + ((value - domainMin) / span) * (rangeMax - rangeMin);
  }
  function pathFrom(points, x, y, field) {
    return points.map((point, index) => `${index ? "L" : "M"}${x(point.relative_seconds).toFixed(2)} ${y(point[field]).toFixed(2)}`).join(" ");
  }
  function niceTicks(min, max, count) {
    const rawStep = (max - min) / Math.max(1, count - 1);
    const power = 10 ** Math.floor(Math.log10(Math.max(rawStep, 0.0001)));
    const step = Math.ceil(rawStep / power) * power;
    const start = Math.floor(min / step) * step;
    const ticks = [];
    for (let value = start; value <= max + step; value += step) {
      if (value >= min - step * .2) ticks.push(value);
      if (ticks.length > count + 2) break;
    }
    return ticks;
  }

  function renderPaths(data) {
    const tabs = byId("pathTabs");
    let selected = 1;
    data.paths.representative.forEach((item, index) => {
      const button = node("button", "", pathLabel[item.label] || item.label);
      button.type = "button";
      button.setAttribute("role", "tab");
      button.addEventListener("click", () => { selected = index; draw(); });
      tabs.append(button);
    });
    function draw() {
      Array.from(tabs.children).forEach((button, index) => {
        button.classList.toggle("active", index === selected);
        button.setAttribute("aria-selected", String(index === selected));
      });
      drawPathMeta(data.paths.representative[selected]);
      drawPricePath(data.paths.representative[selected]);
    }
    draw();
    drawAggregatePath(data.paths.fill_by_outcome);
    drawDailyPnl(data.paths.daily_results);
  }

  function drawPathMeta(item) {
    const target = byId("pathMeta");
    clear(target);
    const fields = [
      ["종목 · 구간", `${item.name} · ${blockLabel[item.block] || item.block}`],
      ["날짜", `${item.date.slice(0, 4)}-${item.date.slice(4, 6)}-${item.date.slice(6, 8)}`],
      ["진입가", `${number(item.entry_price)}원`],
      ["체결 / 보유", `${number(item.fill_seconds)}초 / ${number(item.hold_seconds)}초`],
      ["비용 후 순손익", signed(item.actual_exit_net_bps, 1)]
    ];
    fields.forEach(([label, value]) => {
      const block = node("div");
      block.append(node("small", "", label), node("b", "", value));
      target.append(block);
    });
  }

  function drawPricePath(item) {
    const svg = byId("pricePathChart");
    const preserved = Array.from(svg.children).filter((child) => child.tagName.toLowerCase() === "title" || child.tagName.toLowerCase() === "desc");
    clear(svg);
    preserved.forEach((child) => svg.append(child));
    const width = 1040, height = 500;
    const margin = { left: 76, right: 28, top: 46, bottom: 58 };
    const points = item.points;
    const xValues = points.map((point) => point.relative_seconds).concat([0, item.fill_seconds, item.exit_seconds]);
    const yValues = points.flatMap((point) => [point.ask_bps, point.bid_bps, point.mid_bps]).concat([0]);
    const xMin = Math.min(...xValues), xMax = Math.max(...xValues);
    const rawMin = Math.min(...yValues), rawMax = Math.max(...yValues);
    const yPad = Math.max(12, (rawMax - rawMin) * .1);
    const yMin = rawMin - yPad, yMax = rawMax + yPad;
    const x = scale(xMin, xMax, margin.left, width - margin.right);
    const y = scale(yMin, yMax, height - margin.bottom, margin.top);

    niceTicks(yMin, yMax, 6).forEach((tick) => {
      if (tick < yMin || tick > yMax) return;
      svg.append(svgNode("line", { x1: margin.left, x2: width - margin.right, y1: y(tick), y2: y(tick), class: tick === 0 ? "chart-zero" : "chart-grid" }));
      svg.append(svgNode("text", { x: margin.left - 10, y: y(tick) + 3, class: "chart-axis-label", "text-anchor": "end" }, `${number(tick)}bp`));
    });
    niceTicks(xMin, xMax, 7).forEach((tick) => {
      if (tick < xMin || tick > xMax) return;
      svg.append(svgNode("line", { x1: x(tick), x2: x(tick), y1: margin.top, y2: height - margin.bottom, class: "chart-grid" }));
      svg.append(svgNode("text", { x: x(tick), y: height - 27, class: "chart-axis-label", "text-anchor": "middle" }, `${number(tick)}s`));
    });
    [["ask_bps", "chart-ask"], ["bid_bps", "chart-bid"], ["mid_bps", "chart-mid"]].forEach(([field, className]) => {
      svg.append(svgNode("path", { d: pathFrom(points, x, y, field), class: className }));
    });
    [[0, "신호"], [item.fill_seconds, "체결"], [item.exit_seconds, "청산"]].forEach(([time, label], index) => {
      const markerX = x(time);
      svg.append(svgNode("line", { x1: markerX, x2: markerX, y1: margin.top, y2: height - margin.bottom, class: "chart-marker" }));
      svg.append(svgNode("rect", { x: Math.min(markerX + 3, width - 70), y: margin.top + index * 15 - 9, width: 54, height: 13, class: "chart-label-mask" }));
      svg.append(svgNode("text", { x: Math.min(markerX + 7, width - 66), y: margin.top + index * 15, class: "chart-marker-label" }, `${label} ${number(time)}s`));
    });
    const tooltip = byId("pathTooltip");
    const shell = svg.parentElement;
    points.forEach((point) => {
      const dot = svgNode("circle", { cx: x(point.relative_seconds), cy: y(point.mid_bps), r: 4.5, class: "chart-dot", fill: "#176a4b", tabindex: 0 });
      const show = (event) => {
        tooltip.textContent = `${point.relative_seconds >= 0 ? "+" : ""}${point.relative_seconds}초\nASK ${number(point.ask)}원 · ${signed(point.ask_bps, 1)}\nBID ${number(point.bid)}원 · ${signed(point.bid_bps, 1)}\nMID ${number(point.mid, 1)}원 · ${signed(point.mid_bps, 1)}`;
        tooltip.hidden = false;
        const rect = shell.getBoundingClientRect();
        const clientX = event.clientX || rect.left + 120;
        const clientY = event.clientY || rect.top + 120;
        tooltip.style.left = `${Math.min(clientX - rect.left + shell.scrollLeft + 12, shell.scrollWidth - 190)}px`;
        tooltip.style.top = `${Math.max(8, clientY - rect.top - 36)}px`;
      };
      dot.addEventListener("pointerenter", show);
      dot.addEventListener("pointermove", show);
      dot.addEventListener("focus", show);
      dot.addEventListener("pointerleave", () => { tooltip.hidden = true; });
      dot.addEventListener("blur", () => { tooltip.hidden = true; });
      svg.append(dot);
    });
    const legend = svgNode("g", { class: "chart-legend" });
    [["#a83d3d", "ASK"], ["#315f8d", "BID"], ["#176a4b", "MID"]].forEach(([color, label], index) => {
      legend.append(svgNode("line", { x1: margin.left + index * 92, x2: margin.left + 24 + index * 92, y1: 20, y2: 20, stroke: color, "stroke-width": 2 }));
      legend.append(svgNode("text", { x: margin.left + 31 + index * 92, y: 23 }, label));
    });
    svg.append(legend);
  }

  function drawAggregatePath(rows) {
    const svg = byId("aggregatePathChart");
    const preserved = Array.from(svg.children);
    clear(svg);
    preserved.forEach((child) => svg.append(child));
    const width = 760, height = 420;
    const margin = { left: 64, right: 24, top: 42, bottom: 50 };
    const groups = {
      PROFIT: rows.filter((row) => row.group === "PROFIT"),
      LOSS: rows.filter((row) => row.group === "LOSS")
    };
    const xValues = rows.map((row) => row.relative_seconds);
    const yValues = rows.map((row) => row.mean_mid_bps).concat([0]);
    const xMin = Math.min(...xValues), xMax = Math.max(...xValues);
    const rawMin = Math.min(...yValues), rawMax = Math.max(...yValues);
    const yPad = Math.max(8, (rawMax - rawMin) * .12);
    const yMin = rawMin - yPad, yMax = rawMax + yPad;
    const x = scale(xMin, xMax, margin.left, width - margin.right);
    const y = scale(yMin, yMax, height - margin.bottom, margin.top);
    niceTicks(yMin, yMax, 5).forEach((tick) => {
      if (tick < yMin || tick > yMax) return;
      svg.append(svgNode("line", { x1: margin.left, x2: width - margin.right, y1: y(tick), y2: y(tick), class: tick === 0 ? "chart-zero" : "chart-grid" }));
      svg.append(svgNode("text", { x: margin.left - 8, y: y(tick) + 3, class: "chart-axis-label", "text-anchor": "end" }, `${number(tick)}bp`));
    });
    [...new Set(xValues)].forEach((tick) => {
      svg.append(svgNode("text", { x: x(tick), y: height - 22, class: "chart-axis-label", "text-anchor": "middle" }, `${number(tick)}s`));
    });
    Object.entries(groups).forEach(([group, points]) => {
      svg.append(svgNode("path", { d: pathFrom(points, x, y, "mean_mid_bps"), class: group === "PROFIT" ? "chart-profit" : "chart-loss" }));
      points.forEach((point) => svg.append(svgNode("circle", { cx: x(point.relative_seconds), cy: y(point.mean_mid_bps), r: 3, fill: group === "PROFIT" ? "#176a4b" : "#a83d3d" })));
    });
    const legend = svgNode("g", { class: "chart-legend" });
    [["#176a4b", `수익 체결 n=${groups.PROFIT[0] ? groups.PROFIT[0].n : "—"}`], ["#a83d3d", `손실 체결 n=${groups.LOSS[0] ? groups.LOSS[0].n : "—"}`]].forEach(([color, label], index) => {
      legend.append(svgNode("line", { x1: margin.left + index * 180, x2: margin.left + 26 + index * 180, y1: 18, y2: 18, stroke: color, "stroke-width": 2 }));
      legend.append(svgNode("text", { x: margin.left + 34 + index * 180, y: 21 }, label));
    });
    svg.append(legend);
  }

  function drawDailyPnl(rows) {
    const target = byId("dailyPnlChart");
    const maxAbs = Math.max(...rows.map((row) => Math.abs(row.total_net_bps)));
    rows.forEach((item) => {
      const column = node("div", `daily-column${item.total_net_bps < 0 ? " negative" : ""}`);
      const bar = node("i", "bar");
      const height = Math.max(1, (Math.abs(item.total_net_bps) / maxAbs) * 43);
      bar.style.height = `${height}%`;
      bar.style[item.total_net_bps >= 0 ? "bottom" : "top"] = "50%";
      bar.title = `${shortDate(item.date)} · ${blockLabel[item.block]} · ${signed(item.total_net_bps, 1)} · ${item.fills}체결`;
      const label = node("small", "", shortDate(item.date));
      column.append(bar, label);
      target.append(column);
    });
  }

  function renderResults(data) {
    const retry = byId("retryEconomicsChart");
    const maxAbs = Math.max(...data.followup.retry_economics.map((row) => Math.abs(row.net_bps)));
    data.followup.retry_economics.forEach((item) => {
      const row = node("div", "retry-row");
      const track = node("div", "retry-track");
      const left = node("div", "left");
      const right = node("div", "right");
      const bar = node("i", item.net_bps >= 0 ? "positive" : "negative");
      bar.style.width = `${percent(Math.abs(item.net_bps), maxAbs)}%`;
      (item.net_bps >= 0 ? right : left).append(bar);
      track.append(left, right);
      row.append(node("b", "", item.order), track, node("span", "", `${signed(item.net_bps, 1)}${item.r60_bps === null ? "" : ` · R60 ${signed(item.r60_bps, 2)}`}`));
      retry.append(row);
    });

    const algorithms = byId("positiveAlgorithmCards");
    data.followup.policy_replay.positive_algorithms.forEach((item) => {
      const card = node("article");
      const header = node("header");
      header.append(node("code", "", item.candidate_id), node("span", "", item.variant === "M10" ? "통합 timing snapshot" : "저장 신호 기준 shadow execution"));
      const total = node("div", "algorithm-total", signed(item.combined.combined_total_net_bps, 1));
      const blocks = node("div", "algorithm-blocks");
      item.blocks.forEach((entry) => {
        const block = node("div");
        block.append(node("small", "", blockLabel[entry.block] || entry.block), node("b", "", signed(entry.total_net_bps, 1)));
        blocks.append(block);
      });
      const fillRate = item.combined.combined_fills / item.combined.combined_attempts * 100;
      const copy = node("p", "", `${number(item.combined.combined_attempts)}시도 · ${number(item.combined.combined_fills)}체결 · 체결률 ${number(fillRate, 1)}% · 시도당 ${signed(item.combined.combined_total_net_bps / item.combined.combined_attempts, 2)} · 체결당 ${signed(item.combined.combined_total_net_bps / item.combined.combined_fills, 2)} · 양수일 ${item.combined.positive_days}/${item.combined.days}`);
      card.append(header, total, blocks, copy);
      algorithms.append(card);
    });
  }

  function renderSources(data) {
    byId("sourceStamp").textContent = `${data.generated_at.slice(0, 19).replace("T", " ")} UTC 생성 · ${data.sources.length}개 원본`;
    const links = byId("sourceLinks");
    data.links.forEach((item) => {
      const link = node("a");
      link.href = item.href;
      link.append(document.createTextNode(item.label), node("span", "", `${item.kind.toUpperCase()} →`));
      links.append(link);
    });
    const ledger = byId("sourceLedger");
    data.sources.forEach((item) => {
      const row = node("div", "source-ledger-row");
      row.append(node("span", "", item.key), node("code", "", `${item.path} · ${item.sha256}`), node("b", "", `${number(item.bytes)} bytes`));
      ledger.append(row);
    });
  }

  function showError(error) {
    const main = document.querySelector("main");
    const box = node("p", "data-error", `시각화 데이터를 읽지 못했음: ${error.message}`);
    main.prepend(box);
  }

  fetch(DATA_URL, { cache: "no-store" })
    .then((response) => {
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      return response.json();
    })
    .then((data) => {
      renderCohorts(data);
      renderAcademicEvaluation(data);
      renderGuards(data);
      renderFeatureCycles(data);
      renderRepair(data);
      renderPaths(data);
      renderResults(data);
      renderSources(data);
    })
    .catch(showError);
}());
