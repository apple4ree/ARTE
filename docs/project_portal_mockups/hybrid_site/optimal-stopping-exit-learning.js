(() => {
  "use strict";

  const DATA_URL = "optimal-stopping-exit-learning.json?v=20260813-exit-learning1";
  const $ = (selector) => document.querySelector(selector);
  const fmt = (value, digits = 0) => Number(value || 0).toLocaleString("ko-KR", {maximumFractionDigits: digits});
  const bps = (value) => `${Number(value) >= 0 ? "+" : ""}${fmt(value, 2)}bp`;
  const pct = (value) => `${fmt(Number(value) * 100, 1)}%`;
  const esc = (value) => String(value ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;");
  let data;
  let activeLabel = "SHOULD_EXIT";
  let activeRule;
  let activeCap = 2;

  const featureNames = {
    "raw:queue_imbalance_best": "최우선 매수·매도 잔량 균형",
    "obi_3": "상위 3호가 잔량 균형",
    "raw:signed_aggr_flow_20": "최근 공격적 매수−매도 흐름",
    "ofi_depth_5": "5호가 주문 흐름 불균형",
    "microprice_dev_bps": "잔량을 반영한 가격의 중간가 이탈",
    "raw:mid_return_20t_bps": "최근 20 tick 중간가 변화",
  };
  const labelMeta = {
    SHOULD_EXIT: {
      title: "지금 나가야 했음",
      copy: "이미 손실이고, 더 기다려도 회복은 작지만 추가 하락은 컸던 순간.",
      values: [-25, -18, -62],
      formula: "현재 ≤ -10bp\n회복 가능 폭 ≤ +10bp\n추가 하락 폭 ≥ 20bp",
      reading: "설명용 예시: -25bp에서 나가면, 기다려 얻을 최선은 -18bp뿐이고 최악은 -62bp.",
    },
    SHOULD_HOLD: {
      title: "계속 들고 있어야 했음",
      copy: "현재는 손실이지만, 이후 본전을 넘어서 크게 회복했던 순간.",
      values: [-25, 22, -32],
      formula: "현재 ≤ -10bp\n향후 최고 ≥ 0bp\n회복 가능 폭 ≥ 40bp",
      reading: "설명용 예시: -25bp였지만 이후 +22bp까지 회복. 여기서 자르면 회복을 놓침.",
    },
    TAKE_PROFIT: {
      title: "수익을 챙겨야 했음",
      copy: "이미 수익이고 더 오를 여지는 작지만, 이후 반납 위험은 컸던 순간.",
      values: [18, 22, -10],
      formula: "현재 ≥ +10bp\n추가 상승 폭 ≤ +5bp\n추가 하락 폭 ≥ 20bp",
      reading: "설명용 예시: +18bp에서 더 얻을 수 있는 건 4bp지만, 이후 -10bp까지 밀림.",
    },
  };

  function renderHero() {
    const h = data.holding_population;
    const c = data.candidate_factory;
    $("#heroStats").innerHTML = [
      ["실제 체결", fmt(h.realized_fills), `${fmt(h.attempts)} 진입 시도`],
      ["보유 관측점", fmt(h.holding_ticks), `${data.method.sample_every_ticks} tick 간격`],
      ["규칙 후보", fmt(c.screened_candidates), "SL 108 + TP 108"],
      ["학습 방식", "규칙 탐색", "RL·신경망 아님"],
    ].map(([label, value, note]) => `<article><span>${label}</span><b>${value}</b><small>${note}</small></article>`).join("");
    $("#holdingStats").innerHTML = [
      ["Discovery", "7일", data.method.discovery_dates.map((x) => `${x.slice(4,6)}/${x.slice(6)}`).join(" · ")],
      ["진입 시도", fmt(h.attempts), "미체결 포함"],
      ["실제 체결", fmt(h.realized_fills), "체결된 거래만 holding 확장"],
      ["보유 관측점", fmt(h.holding_ticks), `최대 미래 ${data.method.continuation_horizon_ticks} tick`],
    ].map(([label, value, note]) => `<article><span>${label}</span><b>${value}</b><small>${note}</small></article>`).join("");
  }

  function renderLabel(label) {
    activeLabel = label;
    document.querySelectorAll("#labelTabs button").forEach((button) => button.classList.toggle("active", button.dataset.label === label));
    const meta = labelMeta[label];
    const [current, best, worst] = meta.values;
    $("#labelDemo").innerHTML = `
      <div class="label-story"><h3>${meta.title}</h3><p>${meta.copy}</p><div class="label-values">
        <div><small>지금 청산</small><b>${bps(current)}</b></div>
        <div><small>향후 최고</small><b>${bps(best)}</b></div>
        <div><small>향후 최저</small><b>${bps(worst)}</b></div>
      </div></div>
      <div class="label-formula"><span>${label}</span><code>${meta.formula}</code><small>${meta.reading}</small></div>`;
  }

  function renderLabels() {
    $("#labelTabs").innerHTML = Object.keys(labelMeta).map((label) => `<button type="button" role="tab" data-label="${label}">${labelMeta[label].title}</button>`).join("");
    $("#labelTabs").addEventListener("click", (event) => {
      const button = event.target.closest("button[data-label]");
      if (button) renderLabel(button.dataset.label);
    });
    const counts = data.holding_population.label_counts;
    const total = Object.values(counts).reduce((sum, value) => sum + Number(value), 0);
    const order = ["SHOULD_EXIT", "SHOULD_HOLD", "TAKE_PROFIT", "NEUTRAL"];
    $("#labelCounts").innerHTML = order.map((label) => `<article><span>${label}</span><b>${fmt(counts[label])}</b><small>${pct(counts[label] / total)} · 서로 독립 거래가 아닌 보유 관측점</small></article>`).join("");
    renderLabel(activeLabel);
  }

  function ruleReading(row) {
    const name = featureNames[row.feature] || row.feature;
    const before = fmt(row.previous_quantile_gte * 100);
    const now = fmt(row.current_quantile_lte * 100);
    if (row.kind === "SL") return `포지션이 ${bps(row.net_bps)} 이하로 밀린 상태에서, ${name}이 ${row.lag} tick 사이 상위 ${100 - before}% 쪽 기준에서 하위 ${now}%로 무너짐. 반전 thesis가 약해졌다는 조기 손절 해석.`;
    return `포지션이 ${bps(row.net_bps)} 이상 수익인 상태에서, ${name}이 ${row.lag} tick 사이 높은 구간에서 하위 ${now}%로 식음. 추가 상승보다 수익 반납 위험을 먼저 보는 해석.`;
  }

  function renderRule(id) {
    activeRule = id;
    document.querySelectorAll("#ruleList button").forEach((button) => button.classList.toggle("active", button.dataset.rule === id));
    const row = data.selected_rules.find((item) => item.algorithm_id === id);
    const relation = row.kind === "SL" ? "≤" : "≥";
    $("#ruleDetail").innerHTML = `
      <span>${row.kind === "SL" ? "PROTECTIVE EXIT" : "PROFIT PROTECTION"}</span><h3>${esc(row.algorithm_id)}</h3>
      <div class="rule-code">현재 순손익 ${relation} ${bps(row.net_bps)}\n${row.lag} tick 전 ${esc(row.feature)} ≥ Q${fmt(row.previous_quantile_gte * 100)}\n현재 ${esc(row.feature)} ≤ Q${fmt(row.current_quantile_lte * 100)}\n→ 기존 exit보다 먼저 청산</div>
      <p class="rule-reading">${esc(ruleReading(row))}</p>
      <div class="rule-metrics">
        <div><small>screen 발화</small><b>${fmt(row.screen_fires)}회</b></div>
        <div><small>screen 합산 개선폭</small><b>${bps(row.screen_matched_delta_total_bps)}</b></div>
        <div><small>개선 거래 비율</small><b>${pct(row.screen_improved_trade_rate)}</b></div>
        <div><small>목표 label 비율</small><b>${pct(row.screen_target_label_rate)}</b></div>
      </div>`;
  }

  function renderRules() {
    $("#ruleList").innerHTML = data.selected_rules.map((row) => `<button type="button" role="tab" data-rule="${esc(row.algorithm_id)}"><b>${row.kind}</b><span>${esc(row.algorithm_id)}<small>${esc(featureNames[row.feature] || row.feature)}</small></span></button>`).join("");
    $("#ruleList").addEventListener("click", (event) => {
      const button = event.target.closest("button[data-rule]");
      if (button) renderRule(button.dataset.rule);
    });
    renderRule(data.selected_rules[0].algorithm_id);
  }

  function renderExactReading() {
    const row = data.exact_replay_reading;
    $("#exactReading").innerHTML = `
      <article><span>Discovery에서 exit만으로 양수</span><b>${row.exit_only_positive_discovery_rules}/10</b><small>기준도 ${bps(row.base_discovery.total_net_bps)}. exit만으로 수익 전환하지 못함</small></article>
      <article><span>뒤 5일에서 양수</span><b>${row.exit_only_positive_later_block_rules}/10</b><small>양수인지와 기준보다 개선인지는 다른 질문</small></article>
      <article><span>뒤 5일에서 기준 초과</span><b>${row.exit_rules_better_than_base_later_block}/10</b><small>기준 ${bps(row.base_later_block.total_net_bps)}보다 나은 exit 수</small></article>`;
  }

  function renderCapSimulator(cap) {
    activeCap = Number(cap);
    document.querySelectorAll("#capButtons button").forEach((button) => button.classList.toggle("active", Number(button.dataset.cap) === activeCap));
    $("#attemptTrack").innerHTML = Array.from({length: 6}, (_, index) => {
      const ordinal = index + 1;
      const allowed = ordinal <= activeCap;
      return `<div class="${allowed ? "allowed" : ""}"><b>${ordinal}번째</b><small>${allowed ? (ordinal === 1 ? "미체결이어도 사용" : "진입 허용") : "무조건 차단"}</small></div>`;
    }).join("");
    $("#capSentence").textContent = `cap ${activeCap}: 이 종목은 오늘 첫 ${activeCap}번의 진입 시도만 허용. 다음 거래일에는 다시 0부터 시작.`;
  }

  function renderCapCandidate(id) {
    const row = data.attempt_cap.candidates.find((item) => item.base_exit_algorithm_id === id);
    const options = [...row.options.map((item) => ({...item, label: `cap ${item.cap}`})), {label: "제한 없음", metrics: row.unrestricted}];
    $("#capOptions").innerHTML = options.map((item) => {
      const selected = Number(item.cap) === Number(row.selected_cap);
      return `<article class="${selected ? "selected" : ""}"><span>${item.label}${selected ? " · 선택" : ""}</span><b>${bps(item.metrics.total_net_bps)}</b><small>${fmt(item.metrics.attempts)} 시도 · ${fmt(item.metrics.fills)} 체결<br>${fmt(item.metrics.positive_dates)}/7일 양수</small></article>`;
    }).join("");
  }

  function renderCaps() {
    $("#capButtons").innerHTML = data.attempt_cap.tested_caps.map((cap) => `<button type="button" role="tab" data-cap="${cap}">cap ${cap}</button>`).join("");
    $("#capButtons").addEventListener("click", (event) => {
      const button = event.target.closest("button[data-cap]");
      if (button) renderCapSimulator(button.dataset.cap);
    });
    const select = $("#capCandidate");
    select.innerHTML = data.attempt_cap.candidates.map((row) => `<option value="${esc(row.base_exit_algorithm_id)}">${esc(row.base_exit_algorithm_id)} · cap ${row.selected_cap}${row.final_selected ? " · 최종 6개 포함" : ""}</option>`).join("");
    select.addEventListener("change", () => renderCapCandidate(select.value));
    renderCapSimulator(activeCap);
    renderCapCandidate(data.attempt_cap.candidates[0].base_exit_algorithm_id);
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
      data = await response.json();
      renderHero();
      renderLabels();
      renderRules();
      renderExactReading();
      renderCaps();
    } catch (error) {
      const box = $("#loadError");
      box.hidden = false;
      box.textContent = `Exit 학습 데이터를 불러오지 못했습니다: ${error.message}`;
    }
  }

  main();
})();
