(() => {
  "use strict";

  const DATA_URL = "profit-region-to-oos-meeting-data.json?v=20260807-v8";
  const order = ["T100", "S30", "S60", "S90", "S120", "S180", "S240"];
  const familyColors = ["#176a4b", "#6b4ea0", "#d1933f", "#4b78a5", "#b8655f"];
  const roleLabels = {
    entry_setup: "진입 준비",
    entry_trigger: "진입 방아쇠",
    mechanism_claim: "시장 설명",
    economic_payoff: "기대 효과",
    falsification: "반증 조건",
  };
  const roleColors = {
    entry_setup: "#176a4b",
    entry_trigger: "#39a276",
    mechanism_claim: "#6b4ea0",
    economic_payoff: "#d1933f",
    falsification: "#73817a",
  };
  const byId = (id) => document.getElementById(id);
  const number = (value, digits = 0) => Number(value).toLocaleString("ko-KR", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
  const node = (tag, className, text) => {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined) element.textContent = text;
    return element;
  };
  const append = (parent, ...children) => {
    children.filter(Boolean).forEach((child) => parent.appendChild(child));
    return parent;
  };

  function renderClusters(data) {
    const root = byId("clusterBars");
    const max = Math.max(...data.map((item) => item.full_count));
    data.forEach((item) => {
      const row = node("div", "cluster-row");
      const label = node("div", "cluster-label");
      append(label, node("b", "", item.cluster_id), node("small", "", item.label));
      const track = node("div", "dual-track");
      const full = node("i", "full");
      full.style.width = `${(item.full_count / max) * 100}%`;
      const core = node("i", "core");
      core.style.width = `${(item.core_count / max) * 100}%`;
      append(track, full, core);
      append(row, label, track, node("div", "bar-value", `${number(item.full_count)} / ${item.core_count}`));
      root.appendChild(row);
    });
  }

  function renderHorizonQuality(rows) {
    const root = byId("horizonQualityChart");
    const sorted = [...rows].sort((a, b) => order.indexOf(a.horizon_key) - order.indexOf(b.horizon_key));
    const maxRate = Math.max(...sorted.map((item) => item.quality_tick_rate));
    sorted.forEach((item) => {
      const row = node("div", "horizon-row");
      const track = node("div", "single-track");
      const bar = node("i");
      bar.style.width = `${(item.quality_tick_rate / maxRate) * 100}%`;
      track.appendChild(bar);
      append(
        row,
        node("b", "row-key", item.horizon_key),
        track,
        node("span", "row-stat", `${number(item.quality_tick_rate * 100, 2)}% · ${number(item.quality_regions)}구간`),
      );
      root.appendChild(row);
    });
  }

  function renderBalance(rows) {
    const root = byId("controlBalanceChart");
    const labels = {
      context_failure: "배경 실패",
      legacy_time_baseline: "같은 시간 baseline",
      mechanism_failure: "원리 실패",
      near_miss: "near miss",
    };
    const max = Math.max(...rows.map((item) => item.median_abs_standardized_difference));
    rows.forEach((item) => {
      const row = node("div", "balance-row");
      const track = node("div", "single-track");
      const bar = node("i");
      bar.style.width = `${(item.median_abs_standardized_difference / max) * 100}%`;
      track.appendChild(bar);
      append(
        row,
        node("b", "row-key", labels[item.role] || item.role),
        track,
        node("span", "row-stat", number(item.median_abs_standardized_difference, 3)),
      );
      root.appendChild(row);
    });
  }

  function renderEffects(rows) {
    const root = byId("horizonEffectChart");
    const sorted = [...rows].sort((a, b) => order.indexOf(a.horizon_key) - order.indexOf(b.horizon_key));
    const maxEffect = Math.max(...sorted.map((item) => item.median_effect));
    sorted.forEach((item) => {
      const row = node("div", "effect-row");
      const pair = node("div", "effect-pair");
      const effect = node("i", "effect");
      effect.style.width = `${(item.median_effect / maxEffect) * 100}%`;
      const consistency = node("i", "consistency");
      consistency.style.width = `${item.median_symbol_day_consistency * 100}%`;
      append(pair, effect, consistency);
      append(
        row,
        node("b", "row-key", item.horizon_key),
        pair,
        node("span", "row-stat", `효과 ${number(item.median_effect, 3)} · 일관 ${number(item.median_symbol_day_consistency * 100, 1)}%`),
      );
      root.appendChild(row);
    });
  }

  function renderFamilyChart(id, source) {
    const root = byId(id);
    const entries = Array.isArray(source)
      ? source.map((item) => [item.family, item.count])
      : Object.entries(source);
    const total = entries.reduce((sum, item) => sum + Number(item[1]), 0);
    const strip = node("div", "family-strip");
    const list = node("div", "family-list");
    entries.forEach(([label, count], index) => {
      const color = familyColors[index % familyColors.length];
      const segment = node("i");
      segment.style.width = `${(count / total) * 100}%`;
      segment.style.background = color;
      strip.appendChild(segment);
      const item = node("div", "family-item");
      const dot = node("i");
      dot.style.background = color;
      append(item, dot, node("span", "", label), node("b", "", `${count} · ${number((count / total) * 100, 1)}%`));
      list.appendChild(item);
    });
    append(root, strip, list);
  }

  function renderCandidateHeatmap(rows) {
    const root = byId("mkCandidateHeatmap");
    const head = node("div", "heat-head");
    append(head, node("span", "", "MK"), node("span", "", "배경"), node("span", "", "near"), node("span", "", "양쪽"));
    root.appendChild(head);
    const max = Math.max(...rows.flatMap((item) => [item.context_candidates, item.near_miss_candidates, item.both_candidates]));
    rows.forEach((item) => {
      const row = node("div", "heat-row");
      row.appendChild(node("b", "", item.cluster_id));
      [item.context_candidates, item.near_miss_candidates, item.both_candidates].forEach((value) => {
        const cell = node("span", "heat-cell", String(value));
        cell.style.background = `rgba(23, 106, 75, ${0.18 + (value / max) * 0.82})`;
        row.appendChild(cell);
      });
      root.appendChild(row);
    });
  }

  function renderLift(item) {
    const root = byId("jointLiftChart");
    [
      ["수익 장면", item.profit_fraction, "profit"],
      ["비교 장면", item.control_fraction, "control"],
    ].forEach(([label, value, className]) => {
      const card = node("div", `lift-column ${className}`);
      const meter = node("div", "lift-meter");
      const bar = node("i");
      bar.style.width = `${value * 100}%`;
      meter.appendChild(bar);
      append(card, node("span", "", label), node("b", "", `${number(value * 100, 2)}%`), meter);
      root.appendChild(card);
    });
  }

  function renderFunnel(counts) {
    const root = byId("generationFunnel");
    [
      ["MK 입력", counts.clusters],
      ["Agent 시도", counts.attempts],
      ["완료 MK", counts.completed_clusters],
      ["생성 가설", counts.hypotheses],
    ].forEach(([label, value]) => {
      append(root, append(node("div", "funnel-step"), node("span", "", label), node("b", "", String(value))));
    });
  }

  function renderHypotheses(clusters) {
    const root = byId("hypothesisGrid");
    clusters.forEach((cluster) => {
      const card = node("article", "hypothesis-card");
      const families = [...new Set(cluster.hypotheses.map((item) => item.family))].join(" · ");
      const first = cluster.hypotheses[0];
      const header = node("header");
      append(header, node("b", "", cluster.cluster_id), node("span", "", `${cluster.hypotheses.length}개 가설`));
      append(
        card,
        header,
        node("h4", "", first.title),
        node("p", "", first.easy_summary),
        node("small", "", `${families} · Feature ${cluster.selected_feature_count}개 · 근거행 ${number(cluster.evidence_rows)}`),
      );
      root.appendChild(card);
    });
  }

  function renderSelections(rows) {
    const root = byId("selectionChart");
    rows.forEach((item) => {
      const row = node("div", "selection-row");
      append(
        row,
        node("b", "", item.cluster_id),
        node("span", "candidate-pill", `${item.candidate_count} → 1`),
        node("span", "score-pill", `${number(item.selection_score, 2)}점`),
        node("p", "", item.selected_title),
      );
      root.appendChild(row);
    });
  }

  function renderClauses(roles) {
    const root = byId("clauseStackChart");
    const entries = Object.entries(roles);
    const total = entries.reduce((sum, item) => sum + item[1], 0);
    const totalBar = node("div", "clause-total");
    const legend = node("div", "clause-legend");
    entries.forEach(([role, count]) => {
      const segment = node("div", "clause-segment", String(count));
      segment.style.width = `${(count / total) * 100}%`;
      segment.style.background = roleColors[role];
      totalBar.appendChild(segment);
      const item = node("div");
      const color = node("i");
      color.style.background = roleColors[role];
      append(item, color, node("b", "", String(count)), node("span", "", roleLabels[role] || role));
      legend.appendChild(item);
    });
    append(root, totalBar, legend);
  }

  function renderCodeOutcomes(rows) {
    const root = byId("codeOutcomeChart");
    rows.forEach((item) => {
      const row = node("div", "dot-row");
      row.appendChild(node("b", "", item.cluster_id));
      for (let index = 0; index < item.entry_program_count; index += 1) {
        row.appendChild(node("i", "draft-dot"));
      }
      row.appendChild(node("small", "", "5/5 같은 AND 구조"));
      root.appendChild(row);
    });
  }

  function unresolvedValues(value, found = new Set()) {
    if (Array.isArray(value)) {
      value.forEach((item) => unresolvedValues(item, found));
    } else if (value && typeof value === "object") {
      Object.values(value).forEach((item) => unresolvedValues(item, found));
    } else if (typeof value === "string" && value.startsWith("UNRESOLVED:")) {
      found.add(value);
    }
    return found;
  }

  function programShape(program) {
    const input = program.signal.args[0].input;
    if (input.op === "primitive") return "원시 OFI 현재값 두 개를 같은 틱에서 AND";
    if (input.op === "rolling_zscore") return `${input.window}틱 z-score 두 개를 같은 틱에서 AND`;
    if (input.op === "difference" && input.input.op === "rolling_zscore") {
      return `${input.input.window}틱 z-score의 ${input.lag}틱 변화 두 개를 AND`;
    }
    if (input.op === "difference") return `원시 OFI의 ${input.lag}틱 변화 두 개를 AND`;
    return "두 OFI 조건을 같은 틱에서 AND";
  }

  function renderReasons(rows) {
    const root = byId("stage13MkGrid");
    rows.forEach((item) => {
      const card = node("article", "reason-card");
      const header = node("header");
      const unresolved = unresolvedValues(item.representative_entry_program).size;
      const rawVariants = Object.keys(item.raw_program_hash_counts).length;
      append(header, node("b", "", item.cluster_id), node("span", "", `구조 5/5 일치 · 미정 값 ${unresolved}`));
      append(
        card,
        header,
        node("p", "", `${programShape(item.representative_entry_program)} · 표현 차이 ${rawVariants}종, 정규화 구조 1종`),
      );
      root.appendChild(card);
    });
  }

  function renderFidelity(audit) {
    const totals = audit.totals;
    const verdictMeta = {
      SKELETON_PASS: { className: "pass", label: "골격 통과" },
      INCOMPLETE_MAPPING: { className: "omitted", label: "단서 누락" },
      MEANING_MISMATCH: { className: "variant", label: "의미 변경" },
    };
    const metrics = [
      [String(totals.semantic_skeleton_pass_cluster_count) + "/" + String(totals.cluster_count), "의미 골격 통과"],
      [String(totals.exact_clue_count) + "/" + String(totals.expected_clue_count), "Feature·변환·시간 단위 정확 일치"],
      [String(totals.encoded_direction_match_count) + "/" + String(totals.encoded_condition_count), "코드에 들어간 방향 일치"],
      [
        String(
          totals.unauthorized_numeric_literal_count
          + totals.outcome_use_count
          + totals.dynamic_exit_addition_count
        ),
        "허가 없는 숫자·미래값·Exit 추가",
      ],
    ];
    const metricRoot = byId("fidelityMetrics");
    metrics.forEach(([value, label]) => {
      append(
        metricRoot,
        append(
          node("article", "fidelity-metric"),
          node("strong", "", value),
          node("span", "", label),
        ),
      );
    });

    const chart = byId("fidelityMkChart");
    audit.clusters.forEach((item) => {
      const verdict = verdictMeta[item.verdict];
      const row = node("div", "fidelity-chart-row");
      const track = node("div", "fidelity-stack");
      [
        ["exact", item.exact_clue_count],
        ["omitted", item.omitted_clue_count],
        ["mismatch", item.form_mismatch_count],
      ].forEach(([kind, count]) => {
        if (!count) return;
        const bar = node("i", kind);
        bar.style.width = `${(count / item.expected_clue_count) * 100}%`;
        bar.title = `${kind}: ${count}`;
        track.appendChild(bar);
      });
      append(
        row,
        node("b", "", item.cluster_id),
        track,
        node(
          "span",
          "fidelity-chart-count",
          `정확 ${item.exact_clue_count} · 빠짐 ${item.omitted_clue_count} · 변경 ${item.form_mismatch_count}`,
        ),
        node("em", verdict.className, verdict.label),
      );
      chart.appendChild(row);
    });

    const details = byId("fidelityMkDetails");
    audit.clusters.forEach((item) => {
      const source = item.original_hypothesis;
      const translation = item.translated_hypothesis;
      const verdict = verdictMeta[item.verdict];
      const card = node("article", `fidelity-detail ${verdict.className}`);
      const head = node("header", "fidelity-detail-head");
      const title = node("div");
      append(title, node("b", "", item.cluster_id), node("small", "", item.hypothesis_id));
      append(
        head,
        title,
        node(
          "span",
          verdict.className,
          verdict.label,
        ),
      );

      const body = node("div", "fidelity-detail-body");
      const original = node("section", "fidelity-original fidelity-translated");
      append(
        original,
        node("h4", "", "한국어 번역 · 메인"),
        node("label", "", "가설"),
        node("h5", "", translation.title),
        node("label", "", "핵심 주장"),
        node("blockquote", "", translation.thesis),
      );

      const clues = node("div", "original-field");
      clues.appendChild(node("label", "", "관측 단서"));
      source.observed_clues.forEach((clue, index) => {
        const clueBox = node("div", "original-clue");
        append(
          clueBox,
          node("code", "", `${index + 1}. ${clue.feature} · ${clue.feature_form}`),
          node("p", "", `${clue.direction === "higher_in_profit" ? "수익 표본에서 높음" : "수익 표본에서 낮음"} · ${clue.horizons.join(" · ")}`),
        );
        clues.appendChild(clueBox);
      });
      original.appendChild(clues);

      const chain = node("div", "original-field");
      chain.appendChild(node("label", "", "시장 전개"));
      const chainList = node("ol");
      translation.market_chain.forEach((value) => chainList.appendChild(node("li", "", value)));
      chain.appendChild(chainList);
      original.appendChild(chain);

      const failures = node("div", "original-field");
      failures.appendChild(node("label", "", "실패 가능성"));
      const failureList = node("ul");
      translation.failure_modes.forEach((value) => failureList.appendChild(node("li", "", value)));
      failures.appendChild(failureList);
      original.appendChild(failures);

      const rawDetails = node("details", "original-json");
      rawDetails.appendChild(node("summary", "", "영어 가설 원문과 세부 항목 펼치기"));
      const rawBody = node("div", "original-json-body");
      append(
        rawBody,
        node("label", "", "TITLE"),
        node("h5", "", source.title),
        node("label", "", "THESIS"),
        node("blockquote", "", source.thesis),
      );
      const rawClues = node("div", "original-field");
      rawClues.appendChild(node("label", "", "OBSERVED CLUES"));
      source.observed_clues.forEach((clue, index) => {
        const clueBox = node("div", "original-clue");
        append(
          clueBox,
          node("code", "", `${index + 1}. ${clue.feature} · ${clue.feature_form} · ${clue.direction}`),
          node("p", "", clue.observation),
        );
        rawClues.appendChild(clueBox);
      });
      rawBody.appendChild(rawClues);
      rawBody.appendChild(node("pre", "", JSON.stringify(source, null, 2)));
      rawDetails.appendChild(rawBody);
      original.appendChild(rawDetails);

      const comparison = node("section", "fidelity-comparison");
      comparison.appendChild(node("h4", "", "코드는 이렇게 읽었음"));
      const codeBox = node("div", "code-reading");
      codeBox.appendChild(node("b", "", "같은 틱에서 아래 조건을 모두 만족(AND)"));
      const codeList = node("ol");
      item.code_conditions.forEach((condition) => {
        codeList.appendChild(
          node("li", "", `${condition.feature} · ${condition.feature_form} ${condition.comparator} 미정 문턱`),
        );
      });
      codeBox.appendChild(codeList);
      comparison.appendChild(codeBox);

      comparison.appendChild(node("h4", "issue-title", "골격·실행 판정 상세"));
      const issues = node("div", "fidelity-issues");

      const andIssue = node("article", "fidelity-issue spec");
      append(
        andIssue,
        node("b", "", "의미 관계 미정 · AND / OR / 각각 / 시간 순서"),
        node("p", "", "원문은 여러 단서의 의미 관계를 정하지 않았음. 현재 AND는 임시 해석일 뿐 골격 실패로 세지 않음. 12단계 Spec이 관계를 직접 정하거나 UNRESOLVED로 남기도록 수정해야 하며, 그전에는 완성 신호가 아님."),
      );
      issues.appendChild(andIssue);

      item.clues.filter((clue) => clue.status === "OMITTED").forEach((clue) => {
        const issue = node("article", "fidelity-issue omitted");
        append(
          issue,
          node("b", "", `골격 실패 · 원문 단서 누락 · ${clue.feature} ${clue.feature_form}`),
          node("p", "", "원문 가설을 지지한 관측 단서인데 코드 조건에는 없음. 이 값이 전혀 맞지 않아도 나머지 조건만으로 신호가 나갈 수 있어, 원문이 설명한 장면과 코드가 고르는 장면이 달라짐."),
        );
        issues.appendChild(issue);
      });

      item.clues.filter((clue) => clue.status === "FORM_MISMATCH").forEach((clue) => {
        const issue = node("article", "fidelity-issue mismatch");
        append(
          issue,
          node("b", "", `골격 실패 · 시간 형태 변경 · ${clue.feature_form} → ${clue.actual.feature_form}`),
          node("p", "", `원문은 ${clue.feature}의 5틱 변화량, 즉 현재값에서 5틱 전 값을 뺀 움직임을 봄. 코드는 ${clue.actual.feature}의 현재 수준만 봄. 계속 낮게 머문 장면과 방금 급락한 장면을 구분하지 못하므로 서로 다른 틱에서 신호가 생김.`),
        );
        issues.appendChild(issue);
      });

      const unresolved = node("article", "fidelity-issue incomplete");
      append(
        unresolved,
        node("b", "", `실행 숫자 미정 · ${item.unresolved_parameter_count}개`),
        node("p", "", "문턱값·워밍업·계산 최소 표본 등이 UNRESOLVED로 남아 있음. 숫자를 몰래 만든 왜곡은 아니지만, 어느 틱에서 신호가 켜지는지 아직 계산할 수 없는 미완성 상태."),
      );
      const parameterList = node("code", "parameter-list", item.unresolved_parameters.join("\n"));
      unresolved.appendChild(parameterList);
      issues.appendChild(unresolved);

      const preserved = node("article", "fidelity-issue preserved");
      append(
        preserved,
        node("b", "", "보존된 부분"),
        node("p", "", `코드에 들어간 ${item.encoded_condition_count}개 조건의 낮은 방향은 모두 <=로 보존. 허가 없는 숫자·미래 결과·동적 Exit도 추가하지 않음.`),
      );
      issues.appendChild(preserved);

      comparison.appendChild(issues);
      append(body, original, comparison);
      append(card, head, body);
      details.appendChild(card);
    });
  }

  function renderStages1423(result) {
    const metrics = byId("stage1423Metrics");
    const latest = result.latest_exit_followup;
    [
      [number(result.totals.variant_accepted_count), "수용·동결 Variant"],
      [number(result.totals.shadow_output_count), "Shadow 독립 재현"],
      [`${result.base_run.oos.positive_cell_count} / ${result.base_run.oos.contract_horizon_cell_count}`, "본 OOS 양수 셀"],
      [number(latest.ledger.rows), "최신 거래 장부 행"],
    ].forEach(([value, label]) => {
      const card = node("article");
      append(card, node("strong", "", value), node("span", "", label));
      metrics.appendChild(card);
    });

    const variantRoot = byId("variantStageChart");
    const variantMax = Math.max(...result.by_mk.map((item) => item.variant_proposed_count), 1);
    result.by_mk.forEach((item) => {
      const row = node("div", "variant-stage-row");
      const track = node("div", "variant-track");
      const proposed = node("i", "proposed");
      proposed.style.width = `${(item.variant_proposed_count / variantMax) * 100}%`;
      const accepted = node("i", "accepted");
      accepted.style.width = `${(item.variant_accepted_count / variantMax) * 100}%`;
      append(track, proposed, accepted);
      append(
        row,
        node("b", "", item.cluster_id),
        track,
        node("span", "", `${item.variant_accepted_count} / ${item.variant_proposed_count}`),
      );
      variantRoot.appendChild(row);
    });

    const replayRows = latest.same_period_oos_replay.per_mk;
    const maxLoss = Math.max(...replayRows.map((item) => Math.abs(item.best_observed_cell.net_bps_per_fill)), 1);
    const oosRoot = byId("latestOosChart");
    replayRows.forEach((item) => {
      const best = item.best_observed_cell;
      const row = node("div", "latest-oos-row");
      const track = node("div", "negative-track");
      const bar = node("i");
      bar.style.width = `${(Math.abs(best.net_bps_per_fill) / maxLoss) * 100}%`;
      track.appendChild(bar);
      append(
        row,
        node("b", "", item.cluster_id),
        track,
        node("span", "", `${number(best.net_bps_per_fill, 1)} · ${best.horizon}`),
      );
      oosRoot.appendChild(row);
    });

    const comparisonRoot = byId("exitComparisonChart");
    latest.comparison_to_base.by_mk.forEach((item) => {
      const row = node("div", "exit-comparison-row");
      const track = node("div", "exit-comparison-track");
      const bar = node("i");
      bar.style.width = `${(item.improved_cell_count / item.cell_count) * 100}%`;
      track.appendChild(bar);
      append(
        row,
        node("b", "", item.cluster_id),
        track,
        node("span", "", `${item.improved_cell_count} / ${item.cell_count}`),
      );
      comparisonRoot.appendChild(row);
    });
  }

  function showError(error) {
    const targets = document.querySelectorAll(".bar-chart, .horizon-chart, .balance-chart, .effect-chart, .family-chart, .candidate-heatmap, .funnel, .selection-chart, .clause-chart, .code-outcome, .fidelity-metrics, .fidelity-chart, .fidelity-details, .stage1423-metrics, .variant-stage-chart, .latest-oos-chart, .exit-comparison-chart");
    targets.forEach((target) => {
      if (!target.children.length) target.appendChild(node("div", "data-error", "저장된 실험 결과를 불러오지 못했음."));
    });
    byId("dataTimestamp").textContent = `데이터 읽기 실패: ${error.message}`;
  }

  fetch(DATA_URL, { cache: "no-store" })
    .then((response) => {
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      return response.json();
    })
    .then((data) => {
      const profile = data.quality_profile;
      renderClusters(data.universe.clusters);
      renderHorizonQuality(profile.scope.region_rows);
      renderBalance(profile.entry_analysis.match_balance);
      renderEffects(profile.entry_analysis.horizon_effect);
      renderFamilyChart("featureFamilyChart", profile.entry_analysis.family_counts);
      renderCandidateHeatmap(profile.entry_analysis.clusters);
      renderLift(profile.entry_analysis.joint_highlights[0]);
      renderFunnel(data.generation.counts);
      renderFamilyChart("hypothesisFamilyChart", data.generation.family_counts);
      renderHypotheses(data.generation.clusters);
      renderSelections(data.stages_11_13.per_mk);
      renderClauses(data.stages_11_13.stage_12.role_totals);
      const restored = data.stages_11_13.stage_13_restored;
      renderCodeOutcomes(restored.per_mk);
      renderReasons(restored.per_mk);
      renderFidelity(data.hypothesis_code_fidelity);
      renderStages1423(data.stages_14_23);
      const time = new Date(data.stages_14_23.latest_exit_followup.completed_at).toLocaleString("ko-KR", { timeZone: "UTC", hour12: false });
      const hash = data.sources[data.sources.length - 1].sha256.slice(0, 12);
      byId("dataTimestamp").textContent = `최신 23단계 결과 ${time} UTC · source ${hash}`;
    })
    .catch(showError);
})();
