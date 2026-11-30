"use strict";

(() => {
  const DATA_URL = document.body.dataset.analysis || "core3-entry-adverse-feature-analysis.json";
  const LEDGER_URL = document.body.dataset.ledger || "core3-oos-trade-ledger.json";
  const integer = new Intl.NumberFormat("ko-KR");
  const one = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 1, minimumFractionDigits: 1 });
  const two = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 2, minimumFractionDigits: 2 });
  const groupOrder = ["negative_peak_loss", "other_loss", "profit"];
  const groupLabels = { negative_peak_loss: "최고 BID 음수 손실", other_loss: "나머지 손실", profit: "수익 거래" };

  function esc(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }
  function num(value, digits = 1) {
    const n = Number(value);
    if (!Number.isFinite(n)) return "—";
    return digits === 0 ? integer.format(n) : digits === 2 ? two.format(n) : one.format(n);
  }
  function signed(value, suffix = "pp") {
    const n = Number(value);
    if (!Number.isFinite(n)) return "—";
    return `${n > 0 ? "+" : n < 0 ? "−" : ""}${one.format(Math.abs(n))}${suffix}`;
  }
  function q(value) {
    const n = Number(value);
    if (!Number.isFinite(n)) return "—";
    if (n < 0.001) return n.toExponential(1);
    return n.toFixed(3);
  }
  function qClass(value) {
    const n = Number(value);
    if (!Number.isFinite(n)) return "q-none";
    return n < 0.05 ? "q-good" : n < 0.1 ? "q-soft" : "q-none";
  }
  function groupClass(group) {
    return group === "negative_peak_loss" ? "focus" : group;
  }
  function findGroup(analysis, key) {
    return analysis.groups.find((row) => row.group === key) || {};
  }
  function significant(features, path) {
    return features.filter((row) => {
      let node = row;
      path.forEach((key) => { node = node?.[key]; });
      return Number(node?.bh_q_value) < 0.05;
    });
  }

  function renderSummary(analysis) {
    const focus = findGroup(analysis, "negative_peak_loss");
    const other = findGroup(analysis, "other_loss");
    const profit = findGroup(analysis, "profit");
    const heroCount = document.querySelector("#heroCount");
    if (heroCount) heroCount.innerHTML = `<span>FOCUS ALGORITHM-TRADE ROWS</span><strong>${integer.format(focus.trades)}</strong><small>저장 queue net &lt; 0 · 표시 구간 최고 BID &lt; 0</small>`;
    document.querySelector("#summaryMetrics").innerHTML = `
      <article><span>집중군</span><strong>${integer.format(focus.trades)}건</strong><small>최고 BID가 엄격히 음수인 손실</small></article>
      <article><span>나머지 손실</span><strong>${integer.format(other.trades)}건</strong><small>최고 BID 0인 ${integer.format(other.zero_peak_trades)}건 · 양수 ${integer.format(other.positive_peak_trades)}건</small></article>
      <article><span>수익 대조군</span><strong>${integer.format(profit.trades)}건</strong><small>저장 queue net &gt; 0</small></article>
      <article><span>동결 알고리즘</span><strong>${integer.format(analysis.scope.algorithm_observations)}개</strong><small>원시 신호 ${integer.format(analysis.scope.distinct_raw_signals)}개 · 반복 행 ${integer.format(analysis.scope.duplicate_signal_rows)}개</small></article>`;
  }
  function caseDateRange(dates) {
    if (!Array.isArray(dates) || !dates.length) return "—";
    const compact = (date) => `${String(date).slice(4, 6)}.${String(date).slice(6, 8)}`;
    return `${compact(dates[0])} ~ ${compact(dates[dates.length - 1])}`;
  }
  function predicateLabel(predicate) {
    if (!Array.isArray(predicate)) return "";
    return `${String(predicate[0]).replace(/^raw:/, "")} ${predicate[1]} q${Math.round(Number(predicate[2]) * 100)}`;
  }
  function renderCaseStudy(analysis) {
    const study = analysis.case_study;
    if (!study) throw new Error("missing single-algorithm case-study metadata");
    const groups = study.filled_groups || {};
    const rules = (study.entry_structure || []).map(predicateLabel).filter(Boolean);
    document.querySelector("#caseStudyBanner").innerHTML = `<article><div class="case-sign-flow"><article class="discovery"><span>발굴 기간 ${esc(caseDateRange(study.discovery_dates))}</span><strong>${signed(study.discovery_entry_mean_queue_net_bps_per_attempt, " bps/시도")}</strong><small>발굴 entry queue net/시도 · exit net 평균 ${signed(study.discovery_exit_mean_net_bps, " bps")}</small></article><i>→</i><article class="oos"><span>독립 OOS ${esc(caseDateRange(study.oos_dates))}</span><strong>${signed(study.oos_mean_queue_net_bps_per_attempt, " bps/시도")}</strong><small>${integer.format(study.oos_attempts)}시도 · ${integer.format(study.oos_fills)}체결 · 합계 ${signed(study.oos_sum_queue_net_bps, " bps")}</small></article></div><div class="case-study-meta"><div><span>OOS 체결 3그룹</span><strong>음수 BID ${integer.format(groups.negative_peak_loss || 0)} · 나머지 손실 ${integer.format(groups.other_loss || 0)} · 수익 ${integer.format(groups.profit || 0)}</strong></div><div><span>고정 진입 규칙</span><strong>${rules.map((rule) => `<b>${esc(rule)}</b>`).join("")}</strong></div><div><span>선정 경계</span><strong>발굴 양수/OOS 음수 전환 사례 중 세 그룹의 최소 체결 수가 큰 한 패키지입니다. 무작위 표본이나 일반화 검정은 아닙니다.</strong></div></div></article>`;
  }

  function renderAlgorithmExplainer(analysis) {
    const study = analysis.case_study;
    const mechanism = study?.mechanism;
    if (!mechanism) throw new Error("missing selected algorithm explainer data");
    const entry = mechanism.entry;
    const exit = mechanism.exit;
    const exitRule = exit.conditions[0];
    const byFeature = (feature) => entry.conditions.find((row) => row.feature === feature) || {};
    const micro = byFeature("microprice_dev_bps");
    const flow20 = byFeature("raw:signed_aggr_flow_20");
    const spread = byFeature("raw:spread_mean50_bps");
    const flow100 = byFeature("trade_imbalance_signed");
    const signalRows = entry.conditions.map((condition) => `<li><code>${esc(condition.feature)} ${esc(condition.op)} ${esc(condition.threshold_label)}</code><span>${esc(condition.label)} · ${esc(condition.role)}</span></li>`).join("");
    const algorithmFlow = [
      ["호가 압력", `${micro.label || "L1 미시가격"}가 상위 분위수이고, 최우선 호가 수량이 위쪽을 가리키는지 본다.`],
      ["체결 흐름", `${flow20.label || "20틱 흐름"}과 ${flow100.label || "100틱 확인"}이 모두 매수 방향인지 교차 확인한다.`],
      ["국면 게이트", `${spread.label || "50틱 평균 스프레드"} 상위 구간만 남긴다. 이는 저비용 필터가 아니라 높은 움직임·비용 국면 선택이다.`],
      ["실행과 청산", "네 조건이 동시에 처음 참이면 BID Maker를 시도하고, 깊은 매수 지지가 약해지면 Taker로 청산한다."],
    ].map((item, index) => `<li><span>${String(index + 1).padStart(2, "0")}</span><p><b>${esc(item[0])}</b>${esc(item[1])}</p></li>`).join("");
    document.querySelector("#algorithmExplainer").innerHTML = `
      <header class="case-algorithm-heading">
        <div><span>ALGORITHM EXPLAINER · MECHANISM · PROFIT STRUCTURE</span><h3>${esc(study.run_key)} · 동결 진입-청산 규칙 <small>${esc(study.content_hash)}</small></h3></div>
        <p>이 사례는 ‘단기 호가·체결 압력이 같은 방향일 때만 Maker로 들어가고, 더 깊은 매수 지지가 무너지면 Taker로 나오는’ 단방향 지속 가설입니다.</p>
      </header>
      <div class="case-algorithm-grid">
        <article><span>무엇을 보나</span><h4>호가 압력 · 공격 체결 · 비용 국면</h4><p>최우선 호가 수량으로 가중한 미시가격, 20틱·100틱 공격 체결 흐름, 50틱 평균 스프레드를 함께 봅니다. 어느 하나만으로는 진입하지 않습니다.</p></article>
        <article class="case-entry-contract"><span>언제 들어가나</span><h4>진입 4조건이 동시에 참일 때</h4><ul>${signalRows}</ul></article>
        <article><span>어떻게 끝내나</span><h4>깊은 매수 지지 약화 뒤 Taker 청산</h4><p><code>${esc(exitRule.feature)}</code> ${esc(exitRule.op)} ${esc(exitRule.threshold_label)}이면 L6–L10 매수 깊이가 상대적으로 약한 상태로 보고 청산합니다. 시간·목표·손절·추적 보호도 별도로 적용됩니다.</p></article>
        <article class="case-research-contract"><span>이 사례에서 검증할 것</span><h4>동일 규칙 안에서 왜 손익이 갈렸나</h4><p>발굴 양수/OOS 음수로 전환된 동결 알고리즘 하나를 고정하고, 손실·수익 체결의 feature와 이후 BID 경로를 비교합니다.</p></article>
      </div>
      <ol class="case-algorithm-flow">${algorithmFlow}</ol>
      <details class="case-algorithm-book" open>
        <summary><span>VISUAL EXAMPLE</span><b>호가창 개념도로 보는 진입과 청산</b><small>실제 수량·특정 종목이 아닌 규칙의 관측 구조</small></summary>
        <div class="case-book-explainer">
          <figure class="case-book-figure">
            <svg viewBox="0 0 1040 370" role="img" aria-label="두 호가창 모두 위에서부터 ASK, spread, BID 순으로 표시한 진입과 청산 개념도">
              <defs><marker id="core3-book-arrow" markerWidth="8" markerHeight="8" refX="6" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8Z" fill="#475467"/></marker></defs>
              <text x="42" y="27" class="case-book-title">진입 시점 · 네 조건 동시 충족</text>
              <text x="560" y="27" class="case-book-title exit">청산 시점 · 깊은 매수 지지 약화</text>
              <rect x="28" y="43" width="476" height="273" rx="12" fill="#fff" stroke="#dbe7ff"/>
              <rect x="536" y="43" width="476" height="273" rx="12" fill="#fff" stroke="#dbe7ff"/>
              <text x="52" y="68" class="case-book-side ask">ASK · 위쪽 매도호가</text><text x="52" y="204" class="case-book-side bid">BID · 아래쪽 매수호가</text>
              <text x="560" y="68" class="case-book-side ask">ASK · 위쪽 매도호가</text><text x="560" y="204" class="case-book-side bid">BID · 아래쪽 매수호가</text>
              <g class="case-book-ask-entry"><rect x="132" y="78" width="180" height="20" rx="4"/><rect x="132" y="105" width="145" height="20" rx="4"/><rect x="132" y="132" width="220" height="20" rx="4"/></g>
              <text x="122" y="92" text-anchor="end" class="case-book-price">ASK L6–L10</text><text x="122" y="119" text-anchor="end" class="case-book-price">ASK 2</text><text x="122" y="146" text-anchor="end" class="case-book-price best">ASK 1</text>
              <rect x="102" y="160" width="286" height="23" rx="6" class="case-book-spread"/><text x="245" y="175" text-anchor="middle" class="case-book-spread-label">spread q70 · 넓은 국면</text>
              <g class="case-book-bid-entry"><rect x="132" y="193" width="236" height="20" rx="4"/><rect x="132" y="220" width="183" height="20" rx="4"/><rect x="132" y="247" width="252" height="20" rx="4"/></g>
              <text x="122" y="207" text-anchor="end" class="case-book-price best">BID 1</text><text x="122" y="234" text-anchor="end" class="case-book-price">BID 2</text><text x="122" y="261" text-anchor="end" class="case-book-price">BID L6–L10</text>
              <circle cx="359" cy="203" r="8" class="case-book-entry-marker"/><path d="M355,212 L235,334" class="case-book-arrow" marker-end="url(#core3-book-arrow)"/><text x="65" y="351" class="case-book-entry-text">L1 가격 압력 + 20/100틱 매수 흐름 → BID Maker</text>
              <g class="case-book-ask-exit"><rect x="675" y="78" width="248" height="20" rx="4"/><rect x="675" y="105" width="175" height="20" rx="4"/><rect x="675" y="132" width="222" height="20" rx="4"/></g>
              <text x="665" y="92" text-anchor="end" class="case-book-price deep">ASK L6–L10 ↑</text><text x="665" y="119" text-anchor="end" class="case-book-price">ASK 2</text><text x="665" y="146" text-anchor="end" class="case-book-price best">ASK 1</text>
              <rect x="645" y="160" width="286" height="23" rx="6" class="case-book-spread"/><text x="788" y="175" text-anchor="middle" class="case-book-spread-label">spread</text>
              <g class="case-book-bid-exit"><rect x="675" y="193" width="155" height="20" rx="4"/><rect x="675" y="220" width="104" height="20" rx="4"/><rect x="675" y="247" width="54" height="20" rx="4"/></g>
              <text x="665" y="207" text-anchor="end" class="case-book-price best">BID 1</text><text x="665" y="234" text-anchor="end" class="case-book-price">BID 2</text><text x="665" y="261" text-anchor="end" class="case-book-price deep">BID L6–L10 ↓</text>
              <path d="M642,245 L642,270 M642,245 L652,245 M642,270 L652,270" class="case-book-bracket"/><text x="631" y="247" text-anchor="end" class="case-book-annotation">청산이 보는</text><text x="631" y="260" text-anchor="end" class="case-book-annotation">깊은 구간</text>
              <circle cx="822" cy="203" r="8" class="case-book-exit-marker"/><path d="M818,212 L892,334" class="case-book-arrow" marker-end="url(#core3-book-arrow)"/><text x="611" y="351" class="case-book-exit-text">L6–L10 q05 → 깊은 지지 붕괴로 보고 BID Taker 청산</text>
            </svg>
            <figcaption>개념도입니다. 막대 길이는 실제 주문량·가격 경로가 아니라, 규칙이 진입에서는 최우선 호가와 체결 흐름을, 청산에서는 L6–L10 깊이를 읽는다는 관측 범위를 표현합니다.</figcaption>
          </figure>
          <div class="case-book-readings">
            <article class="case-book-entry-reading"><span>진입에서 보는 것</span><p><b>${esc(micro.label)}</b>과 <b>${esc(flow20.label)}</b>, <b>${esc(flow100.label)}</b>이 매수 방향으로 맞을 때만 ${esc(entry.execution_model)} 계약으로 진입합니다.</p></article>
            <article class="case-book-guard-reading"><span>추가 보완의 의미</span><p><b>${esc(spread.label)}</b> q70은 저비용 종목을 고르는 조건이 아닙니다. 더 넓은 스프레드에서 움직임도 비용도 큰 국면만 남겨, 후속 움직임이 비용을 보상할 것이라는 가설을 둡니다.</p></article>
            <article class="case-book-exit-reading"><span>청산에서 보는 것</span><p><b>${esc(exitRule.label)}</b> q05는 최우선 호가와 별개로 더 아래 매수 지지가 약해진 상태를 봅니다. 이 청산 가설은 IS에서 선택됐고, OOS 성능으로 증명된 것은 아닙니다.</p></article>
          </div>
        </div>
      </details>
      <p class="case-algorithm-boundary">호가창 그림은 알고리즘의 계산 대상과 판단 순서를 설명하는 개념도입니다. snapshot queue는 표시 잔량을 이용한 체결 근사이므로 실제 주문 우선순위·실거래 수익을 나타내지 않습니다.</p>`;
  }

  function percent(value) {
    const n = Number(value);
    return Number.isFinite(n) ? `${one.format(n * 100)}%` : "—";
  }
  function compactDate(date) {
    const value = String(date || "");
    return value.length === 8 ? `${value.slice(4, 6)}.${value.slice(6, 8)}` : value;
  }
  function mechanismCondition(condition, index) {
    const guard = index >= 2;
    return `<article class="mechanism-condition ${guard ? "guard" : "signal"}"><span>${guard ? "보완 가드" : "핵심 신호"} · ${esc(condition.layer)}</span><h4>${esc(condition.label)}</h4><strong><code>${esc(condition.feature)}</code> ${esc(condition.op)} ${esc(condition.threshold_label)}</strong><p>${esc(condition.role)}</p><small>${esc(condition.formula)}</small></article>`;
  }
  function renderMechanism(analysis) {
    const study = analysis.case_study;
    const mechanism = study?.mechanism;
    if (!mechanism) throw new Error("missing selected algorithm mechanism");
    const entry = mechanism.entry;
    const exit = mechanism.exit;
    const profit = mechanism.oos_profit_structure;
    const discovery = mechanism.discovery;
    const exitRule = exit.conditions[0];
    const fallback = exit.fallback;
    const conditions = entry.conditions.map(mechanismCondition).join("");
    document.querySelector("#mechanismFlow").innerHTML = `
      <article class="mechanism-thesis">
        <header><span>ONE-SIDED CONTINUATION HYPOTHESIS</span><h3>호가·공격체결이 함께 위쪽을 가리키고, 더 깊은 매수 지지가 무너지면 나간다</h3></header>
        <p>이 규칙은 네 조건을 <b>모두</b> 만족하는 순간에만 진입합니다. 처음 두 조건은 즉시 호가와 짧은 체결 흐름을 포착하고, 뒤의 두 조건은 넓은 스프레드 국면과 100틱 지속성으로 그 신호를 보완하려는 역할입니다.</p>
        <div class="mechanism-role-strip"><div><span>발굴 진입 고정</span><strong>${esc(caseDateRange(discovery.entry_mining_dates))}</strong><small>진입 규칙을 먼저 동결</small></div><i>→</i><div><span>청산 규칙 탐색</span><strong>${esc(caseDateRange(discovery.exit_replay_dates))}</strong><small>동결 진입 위에서만 선택</small></div><i>→</i><div><span>독립 평가</span><strong>${esc(caseDateRange(study.oos_dates))}</strong><small>OOS는 선택에 사용하지 않음</small></div></div>
      </article>
      <div class="mechanism-entry-block"><header><span>ENTRY · ALL FOUR MUST FIRE</span><strong>‘상승 압력’이라는 단일 가설을 네 관측 창으로 교차 확인</strong></header><div class="mechanism-conditions">${conditions}</div><p class="mechanism-warning">‘보완 가드’는 규칙 안에서 맡는 설계 역할입니다. 어떤 조건을 추가했을 때 성능이 순차적으로 개선됐다는 ablation 검정은 이 패키지에 없습니다.</p></div>
      <div class="mechanism-transition"><article><span>진입 실행 계약</span><strong>first-fire → snapshot-queue Maker 진입</strong><small>조건이 처음 참일 때 시도하며, terminal 뒤 조건이 계속 참이면 재시도합니다.</small></article><i>→</i><article class="exit-contract"><span>청산 가설</span><strong><code>${esc(exitRule.feature)}</code> ${esc(exitRule.op)} ${esc(exitRule.threshold_label)}</strong><small>${esc(exitRule.role)}</small></article><i>→</i><article><span>청산·보호 계약</span><strong>Taker 청산 · 시간/손절/추적 보호</strong><small>${integer.format(fallback.max_hold_ticks)}틱 또는 ${integer.format(fallback.max_hold_seconds)}초 · 목표 +${num(fallback.target_bps)} bps · 손절 −${num(fallback.stop_bps)} bps</small></article></div>
      <article class="exit-evidence"><span>EXIT DISCOVERY REPLAY · IS ONLY</span><div><strong>${percent(exit.discovery_replay.fire_rate)}</strong><small>청산 규칙 발화율 · ${integer.format(exit.discovery_replay.n_windows)}개 윈도우</small></div><div><strong>${signed(exit.discovery_replay.mean_gain_vs_fixed_bps, " bps")}</strong><small>고정 청산 대비 평균 차이</small></div><div><strong>${signed(exit.discovery_replay.mean_exit_net_bps, " bps")}</strong><small>발굴 재생 평균 순손익</small></div><p>이 청산 규칙은 IS 재생에서 선택됐고 OOS 성과로 검증된 규칙은 아닙니다.</p></article>`;

    const grossScale = Math.max(Math.abs(Number(profit.gross_profit)), Math.abs(Number(profit.gross_loss)), 1);
    const dates = profit.date_rows.map((row) => `<article><span>${esc(compactDate(row.date))}</span><strong>${signed(row.mean_queue_net_bps_per_attempt, " bps/시도")}</strong><small>${integer.format(row.attempts)}시도 · ${integer.format(row.fills)}체결</small></article>`).join("");
    document.querySelector("#profitStructure").innerHTML = `
      <article class="profit-heading"><header><span>OOS PROFIT STRUCTURE</span><h3>가설은 체결 뒤의 지속적 상승으로 보상받아야 했지만, 실제 분포는 반대였다</h3></header><p>아래는 모든 OOS 시도와 그 안에서 실제로 모델 체결된 거래를 분리한 구조입니다.</p></article>
      <div class="profit-funnel" aria-label="OOS 시도에서 체결과 손익으로 이어지는 구조"><article class="attempt-stage"><span>신호 시도</span><strong>${integer.format(profit.attempts)}</strong><small>100%의 OOS entry attempt</small></article><i>→</i><article class="fill-stage"><span>snapshot-queue 체결</span><strong>${integer.format(profit.fills)}</strong><small>${percent(profit.fill_rate)} · 미체결 ${integer.format(profit.unfilled)}</small><div><i style="width:${Math.max(2, Number(profit.fill_rate) * 100)}%"></i></div></article><i>→</i><article class="outcome-stage"><span>체결 손익</span><strong>수익 ${integer.format(profit.wins)} · 손실 ${integer.format(profit.losses)}</strong><small>체결 승률 ${percent(profit.win_rate)}</small><div><i class="win" style="width:${Number(profit.win_rate) * 100}%"></i><i class="loss" style="width:${(1 - Number(profit.win_rate)) * 100}%"></i></div></article></div>
      <div class="profit-cards"><article class="profit-net"><span>최종 queue net</span><strong>${signed(profit.sum_queue_net_bps, " bps")}</strong><small>${signed(profit.mean_queue_net_bps_per_attempt, " bps/시도")} · 체결 평균 ${signed(profit.filled_mean_queue_net_bps, " bps")}</small></article><article><span>총이익 vs 총손실</span><strong>PF ${num(profit.profit_factor, 2)}</strong><div class="gross-bars"><p><b>총이익</b><i><em style="width:${Math.abs(Number(profit.gross_profit)) / grossScale * 100}%"></em></i><strong>+${num(profit.gross_profit)} bps</strong></p><p><b>총손실</b><i><em class="loss" style="width:${Math.abs(Number(profit.gross_loss)) / grossScale * 100}%"></em></i><strong>−${num(Math.abs(Number(profit.gross_loss)))} bps</strong></p></div></article><article class="execution-sensitivity"><span>실행 민감도 진단</span><strong>무queue ${signed(profit.no_queue_mean, " bps/시도")}</strong><small>snapshot queue ${signed(profit.mean_queue_net_bps_per_attempt, " bps/시도")} · all-taker ${signed(profit.taker_mean, " bps/시도")}</small><p>비교 팔은 배포 손익이 아니라 실행 가정의 민감도를 보는 진단값입니다.</p></article></div>
      <article class="negative-date-strip"><header><span>OOS DATE CHECK</span><strong>양수 0일 · 음수 ${integer.format(profit.negative_dates)}일</strong></header><div>${dates}</div></article>`;
    document.querySelector("#mechanismInterpretation").innerHTML = sectionInterpretation(
      "WHAT THIS CASE ACTUALLY SAYS",
      "보완 가설은 명확하지만, 이 OOS에서는 수익 구조로 이어지지 못했다",
      [
        { kind: "result", label: "결과", title: `체결 ${integer.format(profit.fills)}건 중 손실 ${integer.format(profit.losses)}건`, body: `체결 승률은 ${percent(profit.win_rate)}이고 평균 손실 ${signed(profit.average_loss, " bps")}의 절대값이 평균 수익 ${signed(profit.average_win, " bps")}보다 큽니다. 총손실이 총이익을 크게 넘었고, OOS ${integer.format(profit.negative_dates)}일 모두 음수였습니다.` },
        { kind: "implication", label: "시사점", title: "이 조합은 ‘상승 지속’을 충분히 사지 못했다", body: "호가·20틱 흐름에 100틱 확인과 넓은 스프레드 국면을 함께 요구했지만, 모델 체결된 표본에서는 이후 상승의 빈도와 크기가 손실을 상쇄하지 못했습니다. 다음 검정은 각 가드의 제거·교체 ablation과 종목군·날짜별 조건부 재현으로 분리해야 합니다." },
        { kind: "boundary", label: "해석 경계", title: "어느 조건 또는 청산이 원인인지는 아직 모른다", body: "조건별 증분 효과를 시험하지 않았고, 청산은 IS에서 선택됐습니다. 또한 snapshot queue는 실제 우선순위가 아닌 근사이므로, 무queue와 queue의 차이는 실행 민감도 신호이지 실거래 수익의 인과 설명이 아닙니다." },
      ],
    );
  }

  function renderContract(analysis) {
    const detail = analysis.detailed;
    document.querySelector("#contractGrid").innerHTML = `
      <article class="contract-card"><span>관측 단위</span><strong>체결된 알고리즘-거래 1건</strong><p>${esc(detail.comparison_unit)}</p></article>
      <article class="contract-card"><span>feature 정규화</span><strong>알고리즘·종목 내부 percentile</strong><p>${esc(analysis.normalization)}</p></article>
      <article class="contract-card"><span>matched control</span><strong>같은 알고리즘·종목·OOS 날짜</strong><p>${esc(detail.matching_contract)}</p></article>
      <article class="contract-card"><span>다중 비교</span><strong>22개 feature별 BH q-value</strong><p>${esc(detail.multiple_testing)}</p></article>`;
  }

  function metricMedian(detail, group, key) {
    return Number(detail.path_execution[group].metrics.find((row) => row.key === key)?.median);
  }
  function evidenceShift(pooled, matched, style) {
    return `<div class="evidence-shift"><div class="evidence-meter ${style}"><span>전체 대조 · q&lt;0.05</span><div><i style="width:${pooled / 22 * 100}%"></i></div><b>${integer.format(pooled)} / 22</b></div><span class="arrow">→</span><div class="evidence-meter ${style}"><span>같은 맥락 matched</span><div><i style="width:${matched / 22 * 100}%"></i></div><b>${integer.format(matched)} / 22</b></div></div>`;
  }
  function renderInterpretation(analysis) {
    const detail = analysis.detailed;
    const counts = (contrast, family) => significant(analysis.features, ["signal_inference", family, contrast]).length;
    const lossPooled = counts("other_loss", "pooled");
    const lossMatched = counts("other_loss", "matched_algorithm_symbol_date");
    const profitPooled = counts("profit", "pooled");
    const profitMatched = counts("profit", "matched_algorithm_symbol_date");
    const focus = findGroup(analysis, "negative_peak_loss");
    const profit = findGroup(analysis, "profit");
    const focusMax = metricMedian(detail, "negative_peak_loss", "post_entry_max_bid_bps");
    const profitMax = metricMedian(detail, "profit", "post_entry_max_bid_bps");
    const focusEnd = metricMedian(detail, "negative_peak_loss", "post_entry_end_bid_bps");
    const profitEnd = metricMedian(detail, "profit", "post_entry_end_bid_bps");
    const focusTaker = Number(detail.path_execution.negative_peak_loss.exit_modes.taker.share) * 100;
    const profitTaker = Number(detail.path_execution.profit.exit_modes.taker.share) * 100;
    const topCluster = detail.cluster_breakdown[0];
    const topClusterShare = Number(topCluster.groups.negative_peak_loss) / Number(focus.trades) * 100;
    const robustProfitFeatures = significant(analysis.features, ["signal_inference", "matched_algorithm_symbol_date", "profit"])
      .sort((a, b) => Math.abs(Number(b.signal_inference.matched_algorithm_symbol_date.profit.median_delta_pp)) - Math.abs(Number(a.signal_inference.matched_algorithm_symbol_date.profit.median_delta_pp)))
      .slice(0, 3)
      .map((row) => row.feature)
      .join(", ");
    document.querySelector("#interpretationSummary").innerHTML = `
      <article class="interpretation-verdict">
        <span>THE NARROW READING SUPPORTED BY THIS LEDGER</span>
        <h3>‘다른 손실’과는 약하게, ‘수익 거래’와는 일관되게 다른 진입 맥락이 관측됩니다.</h3>
        <p>따라서 이 화면이 지지하는 가장 좁은 해석은 ‘최고 BID 음수 손실은 수익 거래와 다른 feature 상태에서 들어왔고, 이후 반등 없이 끝난 관측군’입니다. 특정 feature 하나가 손실을 일으켰다거나, 그 상태를 피하면 수익이 난다는 결론은 아닙니다.</p>
        <div class="interpretation-chain">
          <article><span>1 · ENTRY CONTEXT</span><strong>${integer.format(profitMatched)} / 22 유지</strong><p>수익 거래와 같은 알고리즘·종목·날짜 안에서 맞춘 뒤에도 feature 격차가 남습니다.</p></article>
          <article><span>2 · POST-ENTRY PATH</span><strong>최고 ${signed(focusMax, " bps")}</strong><p>집중군의 중앙값 최고 BID가 0을 넘지 못하고, 끝 BID는 ${signed(focusEnd, " bps")}입니다.</p></article>
          <article><span>3 · EXIT OUTCOME</span><strong>Taker ${num(focusTaker)}%</strong><p>저장된 Taker 청산 비중은 수익 거래 ${num(profitTaker)}%보다 높습니다.</p></article>
        </div>
      </article>
      <div class="interpretation-grid">
        <article class="interpretation-card">
          <header><div><span>EXPERIMENT 01 · 손실 대 손실</span><h3>‘반등 없음’만의 독립된 진입 신호인가?</h3></div><b class="interpretation-status caution">근거 약화</b></header>
          ${evidenceShift(lossPooled, lossMatched, "shrinks")}
          <p><b>관측:</b> 전체를 합치면 ${integer.format(lossPooled)}개 feature가 보이지만, 같은 동결 알고리즘·종목·OOS 날짜로 맞추면 ${integer.format(lossMatched)}개만 남습니다.</p>
          <div class="meaning"><b>해석</b>전체 장부에서 보였던 차이 대부분은 종목·날짜·알고리즘 구성 차이에 민감합니다. 즉 ‘나머지 손실’과 구분되는 공통 단일 진입 시그니처라고 보기 어렵습니다.</div>
          <p class="falsifier"><b>다음 반증:</b> 남은 feature가 각 종목군·미사용 OOS 창에서도 반복되는지 따로 확인합니다.</p>
        </article>
        <article class="interpretation-card">
          <header><div><span>EXPERIMENT 02 · 손실 대 수익</span><h3>수익 거래와 다른 진입 맥락인가?</h3></div><b class="interpretation-status">격차 유지</b></header>
          ${evidenceShift(profitPooled, profitMatched, "persistent")}
          <p><b>관측:</b> matched 뒤에도 ${integer.format(profitMatched)}개가 남습니다. 절대 차이가 큰 예는 <code>${esc(robustProfitFeatures)}</code>입니다.</p>
          <div class="meaning"><b>해석</b>집중군은 단순히 ‘모든 손실’과 다르다기보다, 수익으로 끝난 진입들과 다른 상태에 더 가깝습니다. 방향은 섞여 있으므로 하나의 임계값으로 환원하면 안 됩니다.</div>
          <p class="falsifier"><b>다음 반증:</b> 이 ${integer.format(profitMatched)}개 조합을 새 OOS에서 사전 고정해, 수익/손실 분리를 재현할 수 있는지 봅니다.</p>
        </article>
        <article class="interpretation-card path-card">
          <header><div><span>EXPERIMENT 03 · 진입 뒤 BID 경로</span><h3>차이가 실제로 ‘반등 실패’로 이어졌나?</h3></div><b class="interpretation-status caution">경로 확인</b></header>
          <p><b>관측:</b> 집중군의 최고 BID 중앙값은 ${signed(focusMax, " bps")}, 끝 BID는 ${signed(focusEnd, " bps")}입니다. 수익 거래는 각각 ${signed(profitMax, " bps")}, ${signed(profitEnd, " bps")}입니다.</p>
          <div class="meaning"><b>해석</b>집중군의 정의가 단순 손익 부호가 아니라 ‘진입 뒤 회복 기회가 없었던 경로’임을 확인합니다. 이 경로 결과가 앞선 entry feature의 원인성을 증명하지는 않습니다.</div>
          <p class="falsifier"><b>다음 반증:</b> 같은 entry feature 상태에서 실제 BID 반등 확률을 별도 모델·독립 날짜로 추정합니다.</p>
        </article>
        <article class="interpretation-card concentration-reading">
          <header><div><span>EXPERIMENT 04 · 집중도 점검</span><h3>모든 종목군에 일반화할 수 있나?</h3></div><b class="interpretation-status caution">범위 제한</b></header>
          <p><b>관측:</b> ${esc(topCluster.cluster_key)} ${esc(topCluster.cluster_label)}가 집중군 ${integer.format(topCluster.groups.negative_peak_loss)}건, 전체 ${integer.format(focus.trades)}건의 ${num(topClusterShare)}%를 차지합니다.</p>
          <div class="meaning"><b>해석</b>현재 결론은 특히 ${esc(topCluster.cluster_key)}의 미시구조 상태가 크게 반영된 집계입니다. Core3 전체의 보편 규칙이라고 말할 근거는 아직 없습니다.</div>
          <p class="falsifier"><b>다음 반증:</b> MK02·MK04에서 별도 효과 지도와 bootstrap 구간을 만들고, 방향·크기가 유지되는지 확인합니다.</p>
        </article>
      </div>`;
  }

  function sectionInterpretation(title, heading, blocks) {
    return `<header><span>${esc(title)}</span><h3>${esc(heading)}</h3></header>${blocks.map((block) => `<article class="${esc(block.kind)}"><span>${esc(block.label)}</span><strong>${esc(block.title)}</strong><p>${block.body}</p></article>`).join("")}`;
  }
  function renderSectionInterpretations(analysis) {
    const detail = analysis.detailed;
    const caseStudy = analysis.case_study;
    const counts = (contrast, family) => significant(analysis.features, ["signal_inference", family, contrast]).length;
    const lossPooled = counts("other_loss", "pooled");
    const lossMatched = counts("other_loss", "matched_algorithm_symbol_date");
    const profitPooled = counts("profit", "pooled");
    const profitMatched = counts("profit", "matched_algorithm_symbol_date");
    const focus = findGroup(analysis, "negative_peak_loss");
    const focusMax = metricMedian(detail, "negative_peak_loss", "post_entry_max_bid_bps");
    const profitMax = metricMedian(detail, "profit", "post_entry_max_bid_bps");
    const focusEnd = metricMedian(detail, "negative_peak_loss", "post_entry_end_bid_bps");
    const profitEnd = metricMedian(detail, "profit", "post_entry_end_bid_bps");
    const focusTaker = Number(detail.path_execution.negative_peak_loss.exit_modes.taker.share) * 100;
    const profitTaker = Number(detail.path_execution.profit.exit_modes.taker.share) * 100;
    const topCluster = detail.cluster_breakdown[0];
    const topClusterShare = Number(topCluster.groups.negative_peak_loss) / Number(focus.trades) * 100;
    const focusSymbols = detail.symbol_breakdown.filter((row) => Number(row.groups.negative_peak_loss) > 0)
      .sort((left, right) => Number(right.groups.negative_peak_loss) - Number(left.groups.negative_peak_loss) || Number(right.trades) - Number(left.trades));
    const topThreeFocus = focusSymbols.slice(0, 3).reduce((sum, row) => sum + Number(row.groups.negative_peak_loss), 0);
    const dateRows = detail.date_breakdown;
    const daysWithFocus = dateRows.filter((row) => Number(row.groups.negative_peak_loss) > 0).length;
    const negativeMeanDays = dateRows.filter((row) => Number(row.mean_queue_net_bps) < 0).length;
    const focusWithControls = Number(detail.symbol_analysis?.overlap?.focus_with_any_control || 0);

    document.querySelector("#visualInterpretation").innerHTML = sectionInterpretation(
      "VISUAL SUMMARY",
      "그림을 함께 읽으면",
      [
        { kind: "result", label: "결과", title: "반등 기회 없는 손실 경로", body: `집중군의 중앙값 최고 BID는 <b>${signed(focusMax, " bps")}</b>, 표시 구간 끝 BID는 <b>${signed(focusEnd, " bps")}</b>입니다.` },
        { kind: "implication", label: "시사점", title: "수익 경로와는 명확히 다름", body: `수익 거래의 최고·끝 BID는 ${signed(profitMax, " bps")} · ${signed(profitEnd, " bps")}입니다. 위 범위 그림은 집중군을 단순 음수 손익보다 ‘회복 실패 경로’로 읽어야 함을 보여 줍니다.` },
        { kind: "boundary", label: "아직 아닌 결론", title: "entry feature가 원인이라는 증거는 아님", body: "이 그림은 진입 뒤 결과입니다. feature 효과 지도와 결합해도, 원인 검증에는 독립 OOS의 반등 확률 검정이 필요합니다." },
      ],
    );
    document.querySelector("#contractInterpretation").innerHTML = sectionInterpretation(
      "HOW TO USE THIS SECTION",
      "이 항목은 결과가 아니라 해석의 범위입니다",
      [
        { kind: "result", label: "고정한 단위", title: `${integer.format(analysis.scope.algorithm_observations)}개 동결 알고리즘의 체결 관측`, body: `${integer.format(analysis.scope.filled_algorithm_trade_observations)}개 algorithm-trade row를 비교합니다.` },
        { kind: "implication", label: "시사점", title: "종목 간 raw 값을 직접 비교하지 않음", body: "feature는 알고리즘·종목 내부 percentile로 바꾼 뒤 대조하므로, 이종 종목의 절대 호가 단위를 한데 섞지 않습니다." },
        { kind: "boundary", label: "해석 한계", title: "반복 원시 신호가 남아 있음", body: `원시 신호 ${integer.format(analysis.scope.distinct_raw_signals)}개가 중복 행 ${integer.format(analysis.scope.duplicate_signal_rows)}개를 만듭니다. 독립 표본의 인과 추정으로 읽지 않습니다.` },
      ],
    );
    document.querySelector("#featureInterpretation").innerHTML = sectionInterpretation(
      "RESULT OF FEATURE CONTRAST",
      caseStudy ? "이 단일 알고리즘에서 feature 대조가 말하는 것" : "feature 대조가 실제로 말하는 것",
      caseStudy ? [
        { kind: "result", label: "대 나머지 손실", title: `${integer.format(lossPooled)} / 22 → ${integer.format(lossMatched)} / 22`, body: "이 알고리즘에서는 전체 대조와 같은 종목·OOS 날짜 matched 대조 모두에서 q&lt;0.05 feature가 없습니다." },
        { kind: "implication", label: "대 수익 거래", title: `${integer.format(profitPooled)} / 22 → ${integer.format(profitMatched)} / 22`, body: "전체 대조에서 보인 차이도 같은 종목·날짜 맥락으로 맞추면 남지 않습니다. 이 사례는 안정적인 단일 feature 분리 신호를 지지하지 않습니다." },
        { kind: "boundary", label: "다음 판정", title: "알고리즘 내부 분석도 원인 검증은 아님", body: "알고리즘 간 섞임은 제거했지만 matched 표본은 27~34건입니다. 새 OOS에 사전 고정한 진입 규칙 또는 별도 반등 확률 검정이 필요합니다." },
      ] : [
        { kind: "result", label: "대 나머지 손실", title: `${integer.format(lossPooled)} / 22 → ${integer.format(lossMatched)} / 22`, body: "전체 차이의 대부분이 같은 알고리즘·종목·OOS 날짜로 맞추면 사라집니다." },
        { kind: "implication", label: "대 수익 거래", title: `${integer.format(profitPooled)} / 22 → ${integer.format(profitMatched)} / 22 유지`, body: "집중군은 ‘모든 손실’보다 ‘수익 거래’와 다른 진입 맥락에 있다는 해석이 더 견고합니다." },
        { kind: "boundary", label: "다음 판정", title: "단일 feature 임계값으로 만들지 않음", body: "남은 feature의 방향은 섞여 있습니다. 새 OOS에서 사전 고정한 조합이 수익/손실을 분리하는지로 다음 판단을 합니다." },
      ],
    );
    document.querySelector("#pathInterpretation").innerHTML = sectionInterpretation(
      "RESULT OF PATH & EXECUTION",
      "가격 경로·청산 분석의 결론",
      [
        { kind: "result", label: "BID 경로", title: `최고 ${signed(focusMax, " bps")} · 끝 ${signed(focusEnd, " bps")}`, body: `수익 거래는 최고 ${signed(profitMax, " bps")} · 끝 ${signed(profitEnd, " bps")}입니다.` },
        { kind: "implication", label: "청산", title: `집중군 Taker ${num(focusTaker)}%`, body: `수익 거래 Taker ${num(profitTaker)}%보다 높습니다. 회복 실패 경로와 maker 청산 실패 뒤 fallback의 동반 관측입니다.` },
        { kind: "boundary", label: "아직 아닌 결론", title: "체결 모델이 실거래 체결을 보장하지 않음", body: "snapshot-queue는 표시 호가 기반 근사입니다. 이 비중을 실제 주문 우선순위나 live fill 증거로 확대하지 않습니다." },
      ],
    );
    document.querySelector("#concentrationInterpretation").innerHTML = sectionInterpretation(
      "RESULT OF CONCENTRATION CHECK",
      caseStudy ? "단일 알고리즘 분석이 제한하는 해석 범위" : "집중도 분석이 제한하는 해석 범위",
      caseStudy ? [
        { kind: "result", label: "종목 집중", title: `상위 3종목 ${integer.format(topThreeFocus)} / ${integer.format(focus.trades)}건`, body: `집중군의 ${num(topThreeFocus / Number(focus.trades) * 100)}%가 상위 3종목에 있으나, 최고 BID 음수 손실은 총 ${integer.format(focusSymbols.length)}개 종목에 걸쳐 나타납니다.` },
        { kind: "implication", label: "같은 종목 대조", title: `${integer.format(focusWithControls)} / ${integer.format(focusSymbols.length)}개 종목에 대조군도 존재`, body: "집중 손실 종목만 따로 분리된 것이 아니라, 같은 종목에서 나머지 손실 또는 수익 거래도 관측됩니다. 단순 종목 universe 차이만으로 손실군을 설명하기 어렵습니다." },
        { kind: "boundary", label: "날짜 범위", title: `집중 손실 ${integer.format(daysWithFocus)} / ${integer.format(dateRows.length)}일 · 평균 queue net 음수 ${integer.format(negativeMeanDays)} / ${integer.format(dateRows.length)}일`, body: "한 날짜의 이상치로만 생긴 실패는 아니지만, 이것은 단일 동결 패키지의 상관된 체결 관측입니다. 다른 MK03 패키지나 종목군으로 일반화하지 않습니다." },
      ] : [
        { kind: "result", label: "가장 큰 기여", title: `${esc(topCluster.cluster_key)}가 ${num(topClusterShare)}%`, body: `${esc(topCluster.cluster_label)}에서 집중군 ${integer.format(topCluster.groups.negative_peak_loss)}건이 나왔습니다.` },
        { kind: "implication", label: "시사점", title: "집계 결론은 MK03의 상태를 크게 반영", body: "효과 지도는 모든 종목군의 평균적 규칙이라기보다, 이 종목군의 미시구조가 주도한 결과일 수 있습니다." },
        { kind: "boundary", label: "다음 판정", title: "종목군별 재현이 필요", body: "MK02·MK04별 효과 지도와 독립 OOS 구간에서 방향·크기가 유지될 때에만 범위를 넓힙니다." },
      ],
    );
  }

  const groupColors = {
    negative_peak_loss: "#f04438",
    other_loss: "#f79009",
    profit: "#12b76a",
  };
  function pathMetrics(detail, group) {
    return Object.fromEntries(detail.path_execution[group].metrics.map((row) => [row.key, row]));
  }
  function linear(value, domainMin, domainMax, rangeMin, rangeMax) {
    if (domainMin === domainMax) return (rangeMin + rangeMax) / 2;
    return rangeMin + ((value - domainMin) / (domainMax - domainMin)) * (rangeMax - rangeMin);
  }
  function compactChart() {
    return window.matchMedia("(max-width: 760px)").matches;
  }
  function compactFeatureName(value) {
    return String(value).replace(/^raw:/, "").replace(/_bps$/, "").slice(0, 18);
  }
  function renderRecoveryChart(detail) {
    const rows = groupOrder.map((group) => {
      const metrics = pathMetrics(detail, group);
      return {
        group,
        low: Number(metrics.post_entry_min_bid_bps?.median),
        high: Number(metrics.post_entry_max_bid_bps?.median),
        end: Number(metrics.post_entry_end_bid_bps?.median),
      };
    });
    const allValues = rows.flatMap((row) => [row.low, row.high, row.end]).filter(Number.isFinite);
    const domainMin = Math.floor((Math.min(...allValues) - 30) / 50) * 50;
    const domainMax = Math.ceil((Math.max(...allValues) + 30) / 50) * 50;
    const compact = compactChart();
    const width = compact ? 440 : 1060; const height = compact ? 284 : 320;
    const left = compact ? 116 : 205; const right = compact ? 31 : 74;
    const scale = (value) => linear(value, domainMin, domainMax, left, width - right);
    const tickCount = compact ? 4 : 6;
    const ticks = Array.from({ length: tickCount + 1 }, (_, index) => domainMin + ((domainMax - domainMin) * index / tickCount));
    const grid = ticks.map((tick) => {
      const x = scale(tick); const zero = Math.abs(tick) < 1e-9;
      return `<line x1="${x}" y1="42" x2="${x}" y2="${height - 34}" class="${zero ? "recovery-zero" : "recovery-grid"}"/><text x="${x}" y="${height - 12}" text-anchor="middle" class="chart-svg-subtle">${num(tick, 0)}</text>`;
    }).join("");
    const glyphs = rows.map((row, index) => {
      const y = (compact ? 84 : 90) + index * (compact ? 61 : 73);
      const lowX = scale(row.low); const highX = scale(row.high); const endX = scale(row.end);
      const color = groupColors[row.group];
      const displayLabel = compact ? { negative_peak_loss: "음수 손실", other_loss: "다른 손실", profit: "수익" }[row.group] : groupLabels[row.group];
      const title = `${groupLabels[row.group]}: 중앙값 최저 ${num(row.low)} bps, 최고 ${num(row.high)} bps, 끝 ${num(row.end)} bps`;
      return `<g><title>${esc(title)}</title><text x="${compact ? 7 : 18}" y="${y + 4}" class="chart-svg-title">${esc(displayLabel)}</text><line x1="${lowX}" y1="${y}" x2="${highX}" y2="${y}" class="recovery-range" stroke="${color}" opacity=".78"/><path d="M ${lowX} ${y - 10} L ${lowX + 10} ${y} L ${lowX} ${y + 10} L ${lowX - 10} ${y} Z" fill="${color}"/><path d="M ${highX} ${y - 10} L ${highX + 10} ${y} L ${highX} ${y + 10} L ${highX - 10} ${y} Z" fill="${color}"/><circle cx="${endX}" cy="${y}" r="7" fill="#1d2939" class="recovery-end"/><text x="${lowX}" y="${y - 18}" text-anchor="middle" class="chart-svg-value">${compact ? signed(row.low, "") : `최저 ${signed(row.low, "")}`}</text><text x="${highX}" y="${y - 18}" text-anchor="middle" class="chart-svg-value">${compact ? signed(row.high, "") : `최고 ${signed(row.high, "")}`}</text><text x="${endX}" y="${y + 28}" text-anchor="middle" class="chart-svg-value">${compact ? signed(row.end, "") : `끝 ${signed(row.end, "")}`}</text></g>`;
    }).join("");
    document.querySelector("#recoveryChart").innerHTML = `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="그룹별 진입 후 BID 중앙값 범위와 끝 지점"><text x="${left}" y="24" class="chart-svg-subtle">진입가 대비 bps · ◆ 최저/최고 · ● 표시 구간 끝</text>${grid}${glyphs}</svg>`;
  }
  function renderExitMix(detail) {
    const rows = groupOrder.map((group) => {
      const modes = detail.path_execution[group].exit_modes;
      const maker = Number(modes.maker?.share) * 100;
      const taker = Number(modes.taker?.share) * 100;
      return `<div class="exit-row"><span>${esc(groupLabels[group])}</span><div class="exit-stack" title="Maker ${num(maker)}%, Taker ${num(taker)}%"><i class="maker" style="width:${maker}%">${num(maker)}%</i><i class="taker" style="width:${taker}%">${num(taker)}%</i></div></div>`;
    }).join("");
    document.querySelector("#exitMixChart").innerHTML = `${rows}<div class="exit-caption"><span><i class="maker"></i>Maker 청산</span><span><i class="taker"></i>Maker 시도 뒤 fallback Taker 청산</span></div>`;
  }
  function renderFocusShare(detail, kind = "cluster", singleAlgorithm = false) {
    const root = document.querySelector("#focusShareChart");
    const rows = singleAlgorithm ? (kind === "symbol" ? detail.symbol_breakdown : detail.date_breakdown) : (kind === "cluster" ? detail.cluster_breakdown : detail.window_breakdown);
    const label = singleAlgorithm ? (kind === "symbol" ? "체결 종목" : "OOS 날짜") : (kind === "cluster" ? "종목군" : "OOS 창");
    const buttons = singleAlgorithm
      ? `<button type="button" data-focus-kind="symbol" class="${kind === "symbol" ? "is-active" : ""}">체결 종목</button><button type="button" data-focus-kind="date" class="${kind === "date" ? "is-active" : ""}">OOS 날짜</button>`
      : `<button type="button" data-focus-kind="cluster" class="${kind === "cluster" ? "is-active" : ""}">종목군</button><button type="button" data-focus-kind="window" class="${kind === "window" ? "is-active" : ""}">OOS 창</button>`;
    root.innerHTML = `<div class="mini-switches">${buttons}</div><div class="focus-share-rows">${rows.map((row) => {
      const name = singleAlgorithm ? (kind === "symbol" ? `종목 ${row.symbol}` : `OOS ${String(row.date).slice(4, 6)}.${String(row.date).slice(6, 8)}`) : (kind === "cluster" ? `${row.cluster_key} · ${row.cluster_label}` : `OOS 창 ${row.window}`);
      const groups = row.groups || {}; const total = Number(row.trades) || 1;
      return `<div class="focus-share-row"><span title="${esc(name)}">${esc(name)}</span><b>${num(Number(row.focus_share_of_losses) * 100)}%</b><div class="share-stack" title="집중군 ${groups.negative_peak_loss} · 나머지 손실 ${groups.other_loss} · 수익 ${groups.profit}"><i class="negative_peak_loss" style="width:${Number(groups.negative_peak_loss || 0) / total * 100}%"></i><i class="other_loss" style="width:${Number(groups.other_loss || 0) / total * 100}%"></i><i class="profit" style="width:${Number(groups.profit || 0) / total * 100}%"></i></div></div>`;
    }).join("")}</div>`;
    root.querySelectorAll("[data-focus-kind]").forEach((button) => button.addEventListener("click", () => renderFocusShare(detail, button.dataset.focusKind, singleAlgorithm)));
  }
  function renderFeatureEffect(analysis, state) {
    const root = document.querySelector("#featureEffectChart");
    const contrast = state.contrast;
    const family = state.family;
    const label = contrast === "profit" ? "수익 거래" : "나머지 손실";
    const familyLabel = family === "pooled" ? "전체 대조" : "같은 알고리즘·종목·OOS 날짜 matched";
    const records = analysis.features.map((feature) => ({
      feature,
      stat: feature.signal_inference[family][contrast],
    })).sort((a, b) => Math.abs(Number(b.stat.median_delta_pp)) - Math.abs(Number(a.stat.median_delta_pp))).slice(0, 12);
    const largest = Math.max(10, ...records.map((row) => Math.abs(Number(row.stat.median_delta_pp))));
    const extent = Math.ceil(largest / 5) * 5;
    const compact = compactChart();
    const width = compact ? 450 : 1060; const rowHeight = compact ? 29 : 31;
    const height = 108 + records.length * rowHeight; const left = compact ? 167 : 292; const right = compact ? 74 : 100;
    const scale = (value) => linear(value, -extent, extent, left, width - right);
    const ticks = compact ? [-extent, 0, extent] : [-extent, -extent / 2, 0, extent / 2, extent];
    const grid = ticks.map((tick) => { const x = scale(tick); return `<line x1="${x}" y1="58" x2="${x}" y2="${height - 28}" class="${Math.abs(tick) < 1e-9 ? "effect-zero" : "effect-grid"}"/><text x="${x}" y="${height - 8}" text-anchor="middle" class="chart-svg-subtle">${signed(tick)}</text>`; }).join("");
    const rows = records.map((row, index) => {
      const y = 79 + index * rowHeight; const delta = Number(row.stat.median_delta_pp); const qValue = Number(row.stat.bh_q_value); const dotClass = qValue < 0.05 ? "significant" : "nonsignificant"; const color = delta >= 0 ? "#6941c6" : "#f04438"; const x = scale(delta); const zero = scale(0); const matchedNote = family === "pooled" ? `n ${integer.format(row.stat.focus_n)} / ${integer.format(row.stat.comparison_n)}` : `n ${integer.format(row.stat.matched_focus_n)} / ${integer.format(row.stat.matched_contexts)} 맥락`;
      const title = `${row.feature.feature}: ${familyLabel}, 집중군 대 ${label}, ${signed(delta)}, q ${q(qValue)}, ${matchedNote}`;
      return `<g><title>${esc(title)}</title><text x="${left - 10}" y="${y + 4}" text-anchor="end" class="effect-feature">${esc(compact ? compactFeatureName(row.feature.feature) : row.feature.feature)}</text><line x1="${zero}" y1="${y}" x2="${x}" y2="${y}" class="effect-bar" stroke="${color}"/><circle cx="${x}" cy="${y}" r="${qValue < 0.05 ? 7 : 5}" fill="${qValue < 0.05 ? color : "#d0d5dd"}" class="effect-dot ${dotClass}"/><text x="${width - right + 8}" y="${y + 4}" class="effect-note">${signed(delta)} · q ${q(qValue)}</text></g>`;
    }).join("");
    root.innerHTML = `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="집중군 feature percentile 효과 지도"><text x="${left}" y="26" class="chart-svg-subtle">${familyLabel} · 집중군 대 ${label} · 양수는 집중군 percentile가 더 높음 · 상위 절대 차이 12개</text>${grid}${rows}</svg>`;
  }
  function bindVisualControls(analysis) {
    const state = { contrast: "profit", family: "matched_algorithm_symbol_date" };
    document.querySelectorAll("[data-effect-contrast]").forEach((button) => button.addEventListener("click", () => {
      state.contrast = button.dataset.effectContrast;
      document.querySelectorAll("[data-effect-contrast]").forEach((item) => item.classList.toggle("is-active", item === button));
      renderFeatureEffect(analysis, state);
    }));
    document.querySelectorAll("[data-effect-family]").forEach((button) => button.addEventListener("click", () => {
      state.family = button.dataset.effectFamily;
      document.querySelectorAll("[data-effect-family]").forEach((item) => item.classList.toggle("is-active", item === button));
      renderFeatureEffect(analysis, state);
    }));
    renderFeatureEffect(analysis, state);
    window.addEventListener("resize", () => {
      renderRecoveryChart(analysis.detailed);
      renderFeatureEffect(analysis, state);
    }, { passive: true });
  }
  function renderVisualDashboard(analysis) {
    const detail = analysis.detailed;
    renderRecoveryChart(detail);
    renderExitMix(detail);
    renderFocusShare(detail, analysis.case_study ? "symbol" : "cluster", Boolean(analysis.case_study));
    bindVisualControls(analysis);
  }

  function inferenceRow(feature, contrast) {
    const pooled = feature.signal_inference.pooled[contrast];
    const matched = feature.signal_inference.matched_algorithm_symbol_date[contrast];
    const entry = Number(feature.entry_rule_algorithm_count) > 0
      ? `<b class="entry-used">ENTRY ${integer.format(feature.entry_rule_algorithm_count)}</b>` : "";
    return `<tr>
      <td>${esc(feature.feature)}${entry}</td>
      <td>${signed(pooled.median_delta_pp)}</td><td>${signed(pooled.rank_biserial, "")}</td><td class="${qClass(pooled.bh_q_value)}">${q(pooled.bh_q_value)}</td>
      <td>${integer.format(matched.matched_focus_n)} / ${integer.format(matched.matched_contexts)}</td><td>${signed(matched.median_delta_pp)}</td><td class="${qClass(matched.bh_q_value)}">${q(matched.bh_q_value)}</td>
    </tr>`;
  }
  function inferenceTable(analysis, contrast) {
    const label = contrast === "other_loss" ? "나머지 손실" : "수익 거래";
    const sorted = [...analysis.features].sort((a, b) => Number(a.signal_inference.matched_algorithm_symbol_date[contrast].bh_q_value) - Number(b.signal_inference.matched_algorithm_symbol_date[contrast].bh_q_value));
    return `<details class="inference-panel">
      <summary><strong>집중군 대 ${label}</strong><span>Δ는 집중군 신호 percentile 중앙값 − 대조군 중앙값입니다. rank-biserial은 전체 대조의 순위 효과크기입니다.</span></summary>
      <div class="inference-table-wrap"><table class="inference-table"><thead><tr>
        <th>feature</th><th>전체 Δ</th><th>rank-r</th><th>전체 q</th><th>matched n / 맥락</th><th>matched Δ</th><th>matched q</th>
      </tr></thead><tbody>${sorted.map((row) => inferenceRow(row, contrast)).join("")}</tbody></table></div>
    </details>`;
  }
  function renderInference(analysis) {
    const pooledOther = significant(analysis.features, ["signal_inference", "pooled", "other_loss"]);
    const matchedOther = significant(analysis.features, ["signal_inference", "matched_algorithm_symbol_date", "other_loss"]);
    const pooledProfit = significant(analysis.features, ["signal_inference", "pooled", "profit"]);
    const matchedProfit = significant(analysis.features, ["signal_inference", "matched_algorithm_symbol_date", "profit"]);
    document.querySelector("#inferenceReadout").innerHTML = `
      <article><strong>대 나머지 손실</strong><p>전체 22개 중 q&lt;0.05 feature는 ${integer.format(pooledOther.length)}개, 같은 알고리즘·종목·날짜 matched 대조에서는 ${integer.format(matchedOther.length)}개입니다. 전체 표본의 차이가 맥락 구성 차이에 민감한지 확인합니다.</p></article>
      <article><strong>대 수익 거래</strong><p>전체 22개 중 q&lt;0.05 feature는 ${integer.format(pooledProfit.length)}개, matched 대조에서는 ${integer.format(matchedProfit.length)}개입니다. 남는 차이도 기술적 연관성일 뿐 원인으로 단정하지 않습니다.</p></article>
      <article><strong>읽는 법</strong><p>q는 각 표 안에서 22개 feature를 Benjamini–Hochberg 보정한 값입니다. q&lt;0.05는 화면상 강조 기준이며, 반복 원시 신호와 queue 모델 한계를 제거하지는 않습니다.</p></article>`;
    document.querySelector("#inferenceTables").innerHTML = ["other_loss", "profit"].map((contrast) => inferenceTable(analysis, contrast)).join("");
  }

  function ledgerGroup(trade) {
    if (Number(trade.stored_net_bps) > 0) return "profit";
    return Number(trade.post_entry_max_bid_bps) < 0 ? "negative_peak_loss" : "other_loss";
  }
  function numericMedian(values) {
    const sorted = values.map(Number).filter(Number.isFinite).sort((left, right) => left - right);
    const middle = Math.floor(sorted.length / 2);
    return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
  }
  function representativeTrade(rows) {
    const medianNet = numericMedian(rows.map((row) => row.stored_net_bps));
    return [...rows].sort((left, right) =>
      Math.abs(Number(left.stored_net_bps) - medianNet) - Math.abs(Number(right.stored_net_bps) - medianNet) ||
      String(left.trade_id).localeCompare(String(right.trade_id))
    )[0];
  }
  function pathLine(points, x, y, key) {
    return points.map((point, index) =>
      `${index ? "L" : "M"}${x(Number(point.seconds_after_entry)).toFixed(2)},${y(Number(point[key])).toFixed(2)}`
    ).join(" ");
  }
  function ledgerPriceChart(windowPayload, trade) {
    const points = windowPayload.window.points;
    const width = 900;
    const height = 310;
    const pad = { left: 58, right: 20, top: 28, bottom: 40 };
    const minSeconds = Math.min(...points.map((point) => Number(point.seconds_after_entry)), 0);
    const maxSeconds = Math.max(...points.map((point) => Number(point.seconds_after_entry)), 1);
    const timeSpan = Math.max(maxSeconds - minSeconds, 1);
    const prices = points.flatMap((point) => [Number(point.bid), Number(point.ask)]);
    prices.push(Number(trade.exit_price), Number(trade.entry_price));
    let minPrice = Math.min(...prices);
    let maxPrice = Math.max(...prices);
    const margin = Math.max((maxPrice - minPrice) * .08, maxPrice * .00015, .01);
    minPrice -= margin;
    maxPrice += margin;
    const plotWidth = width - pad.left - pad.right;
    const plotHeight = height - pad.top - pad.bottom;
    const x = (value) => pad.left + (Number(value) - minSeconds) / timeSpan * plotWidth;
    const y = (value) => pad.top + (maxPrice - Number(value)) / (maxPrice - minPrice) * plotHeight;
    const exitSeconds = Math.max(0, Math.min(maxSeconds, Number(trade.hold_seconds)));
    const exitX = x(exitSeconds);
    const exitOnRight = exitX > width * .72;
    const yTicks = Array.from({ length: 5 }, (_, index) => minPrice + (maxPrice - minPrice) * index / 4);
    const xTicks = Array.from({ length: 5 }, (_, index) => minSeconds + timeSpan * index / 4);
    return `
      <svg viewBox="0 0 ${width} ${height}" role="img" aria-label="${esc(trade.symbol)} ${esc(trade.date)} 대표 체결의 진입 이후 BID ASK 가격 경로">
        ${yTicks.map((value) => `<line class="chart-grid" x1="${pad.left}" y1="${y(value)}" x2="${width - pad.right}" y2="${y(value)}"></line><text class="chart-label" x="${pad.left - 9}" y="${y(value) + 3}" text-anchor="end">${two.format(value)}</text>`).join("")}
        ${xTicks.map((value) => `<line class="chart-grid" x1="${x(value)}" y1="${pad.top}" x2="${x(value)}" y2="${height - pad.bottom}"></line><text class="chart-label" x="${x(value)}" y="${height - 16}" text-anchor="middle">${Math.round(value)}초</text>`).join("")}
        <line class="chart-axis" x1="${pad.left}" y1="${height - pad.bottom}" x2="${width - pad.right}" y2="${height - pad.bottom}"></line>
        <line class="chart-entry-price" x1="${pad.left}" y1="${y(trade.entry_price)}" x2="${width - pad.right}" y2="${y(trade.entry_price)}"></line>
        <line class="chart-entry-tick" x1="${x(0)}" y1="${pad.top}" x2="${x(0)}" y2="${height - pad.bottom}"></line>
        <line class="chart-exit-tick" x1="${exitX}" y1="${pad.top}" x2="${exitX}" y2="${height - pad.bottom}"></line>
        <path class="chart-ask" d="${pathLine(points, x, y, "ask")}"></path><path class="chart-bid" d="${pathLine(points, x, y, "bid")}"></path>
        <circle class="chart-exit-dot" cx="${exitX}" cy="${y(trade.exit_price)}" r="6"></circle>
        <text class="chart-label entry" x="${x(0) + 7}" y="${pad.top + 12}">queue 체결 ${esc(trade.fill_time)}</text>
        <text class="chart-label exit" x="${exitX + (exitOnRight ? -7 : 7)}" y="${pad.top + 29}" text-anchor="${exitOnRight ? "end" : "start"}">청산 ${esc(trade.exit_time)} · ${esc(String(trade.exit_mode).toUpperCase())}</text>
        <text class="chart-label" x="${width - pad.right}" y="${pad.top + 12}" text-anchor="end">끝 ${esc(trade.window_end_time)}</text>
      </svg>`;
  }
  function representativePathCard(group, trade, windowPayload) {
    const netClass = Number(trade.stored_net_bps) > 0 ? "positive" : "negative";
    const pathClass = groupClass(group);
    return `
      <article class="loss-trade-card representative-path-card ${pathClass}">
        <header><div class="trade-title"><span>${esc(groupLabels[group])} · 대표 실제 체결</span><strong>${esc(trade.symbol)} · ${esc(String(trade.date).slice(4, 6))}.${esc(String(trade.date).slice(6, 8))} · 진입 ${esc(trade.fill_time)}</strong></div><div class="trade-loss ${netClass}"><b>${signed(trade.stored_net_bps, " bps")}</b><small>저장 queue net</small></div></header>
        <div class="trade-chart">${ledgerPriceChart(windowPayload, trade)}</div>
        <div class="trade-meta"><div><span>신호 → queue 체결</span><b>${esc(trade.signal_time)} → ${esc(trade.fill_time)}</b></div><div><span>청산</span><b>${esc(trade.exit_time)} · ${esc(String(trade.exit_mode).toUpperCase())}</b></div><div><span>진입 이후 BID 저점 / 고점</span><b>${signed(trade.post_entry_min_bid_bps, " bps")} / ${signed(trade.post_entry_max_bid_bps, " bps")}</b></div><div><span>구간 끝 BID</span><b class="${Number(trade.post_entry_end_bid_bps) > 0 ? "positive" : "negative"}">${signed(trade.post_entry_end_bid_bps, " bps")}</b></div></div>
      </article>`;
  }
  async function renderRepresentativePaths(analysis) {
    const root = document.querySelector("#pathRepresentativeCharts");
    if (!root || !analysis.case_study?.package_uid) return;
    try {
      const response = await fetch(LEDGER_URL, { cache: "no-store" });
      if (!response.ok) throw new Error(`ledger HTTP ${response.status}`);
      const ledger = await response.json();
      const packageTrades = ledger.trades.filter((trade) => trade.package_uid === analysis.case_study.package_uid);
      const representatives = groupOrder.map((group) => {
        const rows = packageTrades.filter((trade) => ledgerGroup(trade) === group);
        return { group, trade: representativeTrade(rows) };
      });
      if (representatives.some((row) => !row.trade)) throw new Error("missing representative group trade");
      const paths = await Promise.all(representatives.map(async (row) => {
        const response = await fetch(row.trade.window_url, { cache: "no-store" });
        if (!response.ok) throw new Error(`window HTTP ${response.status}`);
        return { ...row, windowPayload: await response.json() };
      }));
      root.innerHTML = paths.map((row) => representativePathCard(row.group, row.trade, row.windowPayload)).join("");
    } catch (_error) {
      root.innerHTML = '<div class="detail-empty">대표 체결 가격 경로를 불러오지 못했습니다. 전체 장부에서 개별 경로를 확인할 수 있습니다.</div>';
    }
  }

  function concentrationRows(rows, kind) {
    return rows.map((row) => {
      const name = kind === "algorithm" ? `${row.run_key} · ${row.content_hash}` : kind === "cluster" ? `${row.cluster_key} · ${row.cluster_label}` : kind === "symbol" ? `종목 ${row.symbol}` : kind === "date" ? `OOS ${String(row.date).slice(4, 6)}.${String(row.date).slice(6, 8)}` : `OOS 창 ${row.window}`;
      const groups = row.groups || {};
      return `<tr><td title="${esc(row.package_uid || name)}">${esc(name)}</td><td>${integer.format(row.trades)}</td><td class="focus-count">${integer.format(groups.negative_peak_loss || 0)}</td><td>${integer.format(groups.other_loss || 0)}</td><td class="profit-count">${integer.format(groups.profit || 0)}</td><td>${num(Number(row.focus_share_of_losses) * 100)}%</td><td>${signed(row.mean_queue_net_bps, " bps")}</td><td>${integer.format(row.distinct_raw_signals)}</td></tr>`;
    }).join("");
  }
  function concentrationDimension(kind) {
    return kind === "algorithm" ? "동결 알고리즘" : kind === "cluster" ? "종목군" : kind === "symbol" ? "종목" : kind === "date" ? "OOS 날짜" : "OOS 창";
  }
  function concentrationCard(title, body, rows, kind, wide = false) {
    return `<article class="concentration-card ${wide ? "wide" : ""}"><header><h3>${esc(title)}</h3><p>${esc(body)}</p></header><div class="table-wrap"><table class="concentration-table"><thead><tr><th>${concentrationDimension(kind)}</th><th>체결</th><th>집중군</th><th>나머지 손실</th><th>수익</th><th>손실 중 집중군</th><th>평균 queue net</th><th>원시 신호</th></tr></thead><tbody>${concentrationRows(rows, kind)}</tbody></table></div></article>`;
  }
  function foldableConcentrationCard(title, body, rows, kind) {
    return `<details class="concentration-card wide concentration-fold"><summary><span>ALGORITHM DETAIL · COLLAPSED</span><strong>${esc(title)} 펼치기</strong><small>${integer.format(rows.length)}개 알고리즘 · ${esc(body)}</small></summary><div class="table-wrap"><table class="concentration-table"><thead><tr><th>동결 알고리즘</th><th>체결</th><th>집중군</th><th>나머지 손실</th><th>수익</th><th>손실 중 집중군</th><th>평균 queue net</th><th>원시 신호</th></tr></thead><tbody>${concentrationRows(rows, kind)}</tbody></table></div></details>`;
  }
  function renderConcentrationVisual(detail, singleAlgorithm = false) {
    const root = document.querySelector("#concentrationVisual");
    if (!root) return;
    if (!singleAlgorithm) {
      root.hidden = true;
      return;
    }
    root.hidden = false;
    const focusTotal = detail.symbol_breakdown.reduce((sum, row) => sum + Number(row.groups.negative_peak_loss), 0);
    const focusRows = detail.symbol_breakdown.filter((row) => Number(row.groups.negative_peak_loss) > 0)
      .sort((left, right) => Number(right.groups.negative_peak_loss) - Number(left.groups.negative_peak_loss) || Number(right.trades) - Number(left.trades));
    const topRows = focusRows.slice(0, 8);
    const topThree = focusRows.slice(0, 3).reduce((sum, row) => sum + Number(row.groups.negative_peak_loss), 0);
    const topEight = topRows.reduce((sum, row) => sum + Number(row.groups.negative_peak_loss), 0);
    const maxFocus = Math.max(...topRows.map((row) => Number(row.groups.negative_peak_loss)), 1);
    const dateRows = [...detail.date_breakdown].sort((left, right) => String(left.date).localeCompare(String(right.date)));
    const maxTrades = Math.max(...dateRows.map((row) => Number(row.trades)), 1);
    const negativeMeanDays = dateRows.filter((row) => Number(row.mean_queue_net_bps) < 0).length;
    const symbolBars = topRows.map((row) => {
      const focus = Number(row.groups.negative_peak_loss);
      const other = Number(row.groups.other_loss);
      const profit = Number(row.groups.profit);
      return `<article class="focus-symbol-row"><div><strong>${esc(row.symbol)}</strong><small>전체 ${integer.format(row.trades)}건 · 대조 손실 ${integer.format(other)} · 수익 ${integer.format(profit)}</small></div><div class="focus-symbol-track" title="최고 BID 음수 손실 ${integer.format(focus)} / ${integer.format(focusTotal)}건"><i style="width:${focus / maxFocus * 100}%"></i></div><b>${integer.format(focus)}<small>/ ${integer.format(focusTotal)}</small></b></article>`;
    }).join("");
    const dateRowsHtml = dateRows.map((row) => {
      const focus = Number(row.groups.negative_peak_loss);
      const other = Number(row.groups.other_loss);
      const profit = Number(row.groups.profit);
      const net = Number(row.mean_queue_net_bps);
      const total = Math.max(Number(row.trades), 1);
      return `<article class="oos-date-row"><div class="oos-date-label"><strong>${esc(String(row.date).slice(4, 6))}.${esc(String(row.date).slice(6, 8))}</strong><small>체결 ${integer.format(row.trades)}건</small></div><div class="oos-date-track" title="집중 손실 ${integer.format(focus)} · 나머지 손실 ${integer.format(other)} · 수익 ${integer.format(profit)}"><div style="width:${Number(row.trades) / maxTrades * 100}%"><i class="negative_peak_loss" style="flex:${focus}"></i><i class="other_loss" style="flex:${other}"></i><i class="profit" style="flex:${profit}"></i></div></div><div class="oos-date-outcome"><b>집중 ${integer.format(focus)} · 수익 ${integer.format(profit)}</b><small class="${net < 0 ? "negative" : "positive"}">표시 체결 평균 ${signed(net, " bps")}</small></div></article>`;
    }).join("");
    root.innerHTML = `
      <div class="concentration-readout">
        <article class="focus"><span>최고 BID 음수 손실</span><strong>${integer.format(focusTotal)}건</strong><small>${integer.format(focusRows.length)}개 종목 · ${integer.format(dateRows.length)}개 OOS 날짜</small></article>
        <article><span>상위 3종목 집중</span><strong>${integer.format(topThree)} <small>/ ${integer.format(focusTotal)}</small></strong><small>${num(topThree / focusTotal * 100)}% · 한 종목에만 국한되지 않음</small></article>
        <article><span>상위 8종목 누적</span><strong>${integer.format(topEight)} <small>/ ${integer.format(focusTotal)}</small></strong><small>${num(topEight / focusTotal * 100)}% · 나머지 ${integer.format(focusTotal - topEight)}건은 다른 ${integer.format(focusRows.length - topRows.length)}종목</small></article>
        <article class="negative"><span>OOS 날짜 평균</span><strong>${integer.format(negativeMeanDays)} <small>/ ${integer.format(dateRows.length)}일</small></strong><small>모든 날짜에서 표시 체결 평균 queue net 음수</small></article>
      </div>
      <div class="concentration-visual-grid">
        <article class="concentration-visual-card symbol-map"><header><span>FOCUS-LOSS SYMBOL MAP</span><h3>상위 8종목이 집중 손실의 ${num(topEight / focusTotal * 100)}%</h3><p>막대 길이는 최고 BID 음수 손실 건수입니다. 오른쪽에는 같은 종목의 나머지 손실·수익 거래를 함께 적어, 종목 자체와 결과군을 구분합니다.</p></header><div class="focus-symbol-bars">${symbolBars}</div><footer><i class="focus"></i>막대: 최고 BID 음수 손실 수 · 표시는 이 알고리즘의 체결 관측</footer></article>
        <article class="concentration-visual-card date-map"><header><span>OOS DATE OUTCOME STRIP</span><h3>손실은 5개 OOS 날짜 모두에 존재</h3><p>막대의 전체 길이는 그 날짜의 체결 수, 색 분할은 집중 손실·나머지 손실·수익의 구성입니다. 따라서 규모와 구성 변화를 함께 읽습니다.</p></header><div class="oos-date-legend"><span><i class="negative_peak_loss"></i>최고 BID 음수 손실</span><span><i class="other_loss"></i>나머지 손실</span><span><i class="profit"></i>수익</span></div><div class="oos-date-rows">${dateRowsHtml}</div></article>
      </div>`;
  }
  function renderConcentration(detail, singleAlgorithm = false) {
    renderConcentrationVisual(detail, singleAlgorithm);
    const cards = singleAlgorithm
      ? [
        concentrationCard("종목별 원시 집계", "위 종목 막대에 쓴 전체 체결·그룹별 건수·평균 queue net입니다.", detail.symbol_breakdown, "symbol"),
        concentrationCard("OOS 날짜별 원시 집계", "위 날짜 스트립에 쓴 체결·그룹별 건수·평균 queue net입니다.", detail.date_breakdown, "date"),
      ]
      : [
        concentrationCard("종목군", "각 종목군의 모든 동결 알고리즘 관측을 합산했습니다.", detail.cluster_breakdown, "cluster"),
        concentrationCard("OOS 창", "창 번호는 Core3의 각 발굴·OOS 분할을 뜻합니다.", detail.window_breakdown, "window"),
        foldableConcentrationCard("동결 알고리즘 전체", "집중군 건수 내림차순입니다. 같은 원시 신호 반복도 원시 신호 열에서 확인할 수 있습니다.", detail.algorithm_breakdown, "algorithm"),
      ];
    document.querySelector("#concentrationTables").innerHTML = cards.join("");
  }

  function membershipLabel(presence) {
    const key = presence.join("|");
    const labels = {
      negative_peak_loss: "집중 손실만",
      other_loss: "나머지 손실만",
      profit: "수익만",
      "negative_peak_loss|other_loss": "집중 + 나머지 손실",
      "negative_peak_loss|profit": "집중 손실 + 수익",
      "other_loss|profit": "대조군 공통",
      "negative_peak_loss|other_loss|profit": "세 그룹 공통",
    };
    return labels[key] || key;
  }
  function symbolPresenceTags(row) {
    return groupOrder.filter((group) => Number(row.groups[group]) > 0).map((group) => `<b class="presence-tag ${groupClass(group)}">${esc(groupLabels[group])} ${integer.format(row.groups[group])}</b>`).join(" ");
  }
  function symbolClusters(row) {
    return row.clusters.map((cluster) => `<b class="cluster-tag">${esc(cluster.cluster_key)} · ${esc(cluster.cluster_label)}</b>`).join(" ");
  }
  function symbolIdentity(row) {
    return `<b>${esc(row.symbol)}</b>${row.symbol_name ? `<small>${esc(row.symbol_name)}</small>` : ""}`;
  }
  function shareOf(value, total) {
    return total ? Number(value) / Number(total) * 100 : 0;
  }
  function membershipStyle(key) {
    const styles = {
      "negative_peak_loss|other_loss|profit": "all-three",
      "negative_peak_loss|other_loss": "focus-other",
      "negative_peak_loss|profit": "focus-profit",
      negative_peak_loss: "focus-only",
      "other_loss|profit": "controls-shared",
      other_loss: "other-only",
      profit: "profit-only",
    };
    return styles[key] || "other-only";
  }
  function symbolVisualMap(data, patterns, patternOrder) {
    const total = Number(data.union_symbols);
    const groupCoverage = groupOrder.map((group) => {
      const count = Number(data.group_symbol_counts[group]);
      return `<article class="symbol-coverage-row ${groupClass(group)}"><div><span>${esc(groupLabels[group])}</span><strong>${integer.format(count)} <i>/ ${integer.format(total)}종목</i></strong></div><div class="symbol-coverage-track"><i style="width:${shareOf(count, total)}%"></i></div><b>${num(shareOf(count, total))}%</b></article>`;
    }).join("");
    const partitionLegend = patternOrder.map((key) => {
      const row = patterns.get(key) || { presence: key.split("|"), symbols: 0 };
      const style = membershipStyle(key);
      return `<li class="${style}"><i></i><span>${esc(membershipLabel(row.presence))}</span><b>${integer.format(row.symbols)} / ${integer.format(total)}</b><small>${num(shareOf(row.symbols, total))}%</small></li>`;
    }).join("");
    const partitionBar = patternOrder.map((key) => {
      const row = patterns.get(key) || { presence: key.split("|"), symbols: 0 };
      return `<i class="${membershipStyle(key)}" style="flex:${Number(row.symbols)}" title="${esc(membershipLabel(row.presence))}: ${integer.format(row.symbols)} / ${integer.format(total)}종목 (${num(shareOf(row.symbols, total))}%)"><b>${Number(row.symbols) >= 10 ? integer.format(row.symbols) : ""}</b></i>`;
    }).join("");
    const clusterRows = data.cluster_summary.map((row) => `<article class="symbol-cluster-row"><div><span>${esc(row.cluster_key)} · ${esc(row.cluster_label)}</span><strong>${integer.format(row.symbols)} <i>/ ${integer.format(total)}종목</i></strong><small>집중 손실 ${integer.format(row.group_symbols.negative_peak_loss)} · 나머지 손실 ${integer.format(row.group_symbols.other_loss)} · 수익 ${integer.format(row.group_symbols.profit)}</small></div><div class="symbol-cluster-track"><i style="width:${shareOf(row.symbols, total)}%"></i></div><b>${num(shareOf(row.symbols, total))}%</b></article>`).join("");
    return `<article class="symbol-universe-card"><header><div><span>UNIQUE SYMBOL UNIVERSE</span><h3>전체 <b>${integer.format(total)}</b>개 고유 종목</h3><p>아래 모든 비율의 분모입니다. 세 그룹의 단순 합계가 아니라, 한 번이라도 체결 관측이 있는 종목의 합집합입니다.</p></div><strong>${integer.format(total)}<small>종목</small></strong></header><div class="symbol-coverage-bars">${groupCoverage}</div></article><article class="symbol-partition-chart"><header><div><span>EXCLUSIVE MEMBERSHIP MAP</span><h3>${integer.format(total)}개를 겹치지 않는 7개 관계로 분할</h3></div><p>막대의 각 구간은 서로 겹치지 않아, 전체 길이가 정확히 ${integer.format(total)}종목입니다. 위의 세 그룹 막대는 서로 중복될 수 있습니다.</p></header><div class="symbol-partition-bar" role="img" aria-label="전체 ${integer.format(total)}개 종목의 손실군과 대조군 소속 관계"><span class="partition-axis">0</span><div>${partitionBar}</div><span class="partition-axis">${integer.format(total)}종목</span></div><ul class="symbol-partition-legend">${partitionLegend}</ul></article><article class="symbol-cluster-chart"><header><div><span>ORIGINAL CLUSTER COVERAGE</span><h3>${integer.format(total)}개 중 원래 종목군의 구성</h3></div><p>막대 길이는 각 원래 종목군의 고유 종목 수입니다. 부연 숫자는 그 군 안에서 각 체결 그룹에 등장한 종목 수로, 서로 겹칠 수 있습니다.</p></header><div class="symbol-cluster-rows">${clusterRows}</div></article>`;
  }
  function symbolMatchesPresence(row, filter) {
    const groups = row.groups;
    const focus = Number(groups.negative_peak_loss) > 0;
    const other = Number(groups.other_loss) > 0;
    const profit = Number(groups.profit) > 0;
    if (!filter) return true;
    if (filter === "focus") return focus;
    if (filter === "all_three") return focus && other && profit;
    if (filter === "focus_only") return focus && !other && !profit;
    if (filter === "focus_other") return focus && other && !profit;
    if (filter === "focus_profit") return focus && !other && profit;
    if (filter === "control_only") return !focus;
    return false;
  }
  function renderSymbolAnalysis(analysis) {
    const data = analysis.detailed.symbol_analysis;
    if (!data) throw new Error("missing Core3 symbol analysis");
    const patternOrder = [
      "negative_peak_loss|other_loss|profit",
      "negative_peak_loss|other_loss",
      "negative_peak_loss|profit",
      "negative_peak_loss",
      "other_loss|profit",
      "other_loss",
      "profit",
    ];
    const patterns = new Map(data.patterns.map((row) => [row.presence_key, row]));
    const groupCards = groupOrder.map((group) => `<article class="symbol-group-card ${groupClass(group)}"><span>${esc(groupLabels[group])}</span><strong>${integer.format(data.group_symbol_counts[group])}종목</strong><small>해당 그룹의 체결 관측이 하나 이상인 고유 종목</small></article>`).join("");
    const patternCards = patternOrder.map((key) => {
      const row = patterns.get(key) || { presence: key.split("|"), symbols: 0, trades: 0, example_symbols: [] };
      const style = key === "negative_peak_loss|other_loss|profit" ? "all-three" : key === "negative_peak_loss" ? "focus-only" : !key.includes("negative_peak_loss") ? "control-only" : "";
      const examples = row.example_symbols.length ? `예: ${row.example_symbols.slice(0, 4).join(", ")}` : "해당 없음";
      return `<article class="symbol-pattern-card ${style}"><span>${esc(membershipLabel(row.presence))}</span><strong>${integer.format(row.symbols)}종목</strong><small>${integer.format(row.trades)} algorithm-trade · ${esc(examples)}</small></article>`;
    }).join("");
    const clusterCards = data.cluster_summary.map((row) => {
      const total = groupOrder.reduce((sum, group) => sum + Number(row.groups[group]), 0) || 1;
      return `<article class="symbol-cluster-card"><span>${esc(row.cluster_key)} · ${esc(row.cluster_label)}</span><strong>고유 ${integer.format(row.symbols)}종목</strong><small>집중 손실 포함 ${integer.format(row.group_symbols.negative_peak_loss)}종목 · 나머지 손실 ${integer.format(row.group_symbols.other_loss)} · 수익 ${integer.format(row.group_symbols.profit)}</small><div class="cluster-symbol-stack" title="집중 손실 ${row.groups.negative_peak_loss} · 나머지 손실 ${row.groups.other_loss} · 수익 ${row.groups.profit}"><i class="negative_peak_loss" style="width:${Number(row.groups.negative_peak_loss) / total * 100}%"></i><i class="other_loss" style="width:${Number(row.groups.other_loss) / total * 100}%"></i><i class="profit" style="width:${Number(row.groups.profit) / total * 100}%"></i></div></article>`;
    }).join("");
    document.querySelector("#symbolOverlapMap").innerHTML = symbolVisualMap(data, patterns, patternOrder);

    const presenceFilter = document.querySelector("#symbolPresenceFilter");
    const clusterFilter = document.querySelector("#symbolClusterFilter");
    const sort = document.querySelector("#symbolSort");
    data.cluster_summary.forEach((row) => {
      const option = document.createElement("option");
      option.value = row.cluster_key;
      option.textContent = `${row.cluster_key} · ${row.cluster_label}`;
      clusterFilter.append(option);
    });
    const updateTable = () => {
      const rows = data.symbols.filter((row) => symbolMatchesPresence(row, presenceFilter.value))
        .filter((row) => !clusterFilter.value || row.clusters.some((cluster) => cluster.cluster_key === clusterFilter.value));
      rows.sort((left, right) => {
        if (sort.value === "symbol") return String(left.symbol).localeCompare(String(right.symbol));
        if (sort.value === "tradesDesc") return Number(right.trades) - Number(left.trades) || String(left.symbol).localeCompare(String(right.symbol));
        return Number(right.groups.negative_peak_loss) - Number(left.groups.negative_peak_loss) || Number(right.trades) - Number(left.trades) || String(left.symbol).localeCompare(String(right.symbol));
      });
      document.querySelector("#symbolTable").innerHTML = `<table class="symbol-table"><thead><tr><th>종목</th><th>원래 종목군</th><th>그룹 포함 관계</th><th>집중 손실</th><th>나머지 손실</th><th>수익</th><th>알고리즘 관측</th><th>원시 신호</th><th>평균 queue net</th></tr></thead><tbody>${rows.map((row) => `<tr><td class="symbol-identity">${symbolIdentity(row)}</td><td>${symbolClusters(row)}</td><td>${symbolPresenceTags(row)}</td><td class="focus-count">${integer.format(row.groups.negative_peak_loss)}</td><td>${integer.format(row.groups.other_loss)}</td><td class="profit-count">${integer.format(row.groups.profit)}</td><td>${integer.format(row.algorithm_observations)}</td><td>${integer.format(row.distinct_raw_signals)}</td><td>${signed(row.mean_queue_net_bps, " bps")}</td></tr>`).join("")}</tbody></table><p class="symbol-table-status">${integer.format(rows.length)} / ${integer.format(data.union_symbols)} 고유 종목 표시 · 종목명은 군집화 기간의 이름 스냅샷</p>`;
    };
    [presenceFilter, clusterFilter, sort].forEach((control) => control.addEventListener("change", updateTable));
    updateTable();

    document.querySelector("#symbolInterpretation").innerHTML = sectionInterpretation(
      "RESULT OF SYMBOL OVERLAP",
      "손실군과 대조군은 대부분 같은 종목에서 만납니다",
      [
        { kind: "result", label: "교집합", title: `집중 손실 ${integer.format(data.group_symbol_counts.negative_peak_loss)}종목 중 ${integer.format(data.overlap.focus_with_any_control)}종목`, body: `집중 손실 종목의 ${num(Number(data.overlap.focus_with_any_control) / Number(data.group_symbol_counts.negative_peak_loss) * 100)}%가 나머지 손실 또는 수익 대조군에도 등장합니다. 세 그룹 공통은 ${integer.format(data.overlap.all_three)}종목입니다.` },
        { kind: "implication", label: "시사점", title: "feature 대조는 주로 같은 종목 안의 결과 차이", body: `집중 손실만 있는 종목은 ${integer.format(data.overlap.focus_only)}개입니다. 따라서 수익 대조와의 차이가 단순 종목 universe 불일치만으로 생겼다고 보기는 어렵습니다.` },
        { kind: "boundary", label: "원래 종목군", title: "종목군별로도 따로 읽어야 함", body: "표의 원래 종목군은 Core3 사전 군집입니다. 한 종목군이 관측을 많이 만들면 전체 feature 결과를 주도할 수 있으므로, 필터로 종목군별 분포를 확인해야 합니다." },
      ],
    );
  }

  function render(analysis) {
    if (analysis.schema !== "core3_entry_adverse_feature_analysis.v1" || !analysis.detailed) throw new Error("unexpected Core3 adverse detailed schema");
    renderSummary(analysis);
    renderAlgorithmExplainer(analysis);
    renderCaseStudy(analysis);
    renderMechanism(analysis);
    renderVisualDashboard(analysis);
    renderContract(analysis);
    renderInference(analysis);
    renderRepresentativePaths(analysis);
    renderConcentration(analysis.detailed, Boolean(analysis.case_study));
    renderSymbolAnalysis(analysis);
    renderSectionInterpretations(analysis);
  }
  function fail() {
    ["#algorithmExplainer", "#summaryMetrics", "#caseStudyBanner", "#mechanismFlow", "#profitStructure", "#mechanismInterpretation", "#visualInterpretation", "#contractGrid", "#contractInterpretation", "#inferenceReadout", "#featureInterpretation", "#pathRepresentativeCharts", "#pathInterpretation", "#concentrationVisual", "#concentrationTables", "#concentrationInterpretation", "#symbolOverlapMap", "#symbolTable", "#symbolInterpretation", "#recoveryChart", "#exitMixChart", "#focusShareChart", "#featureEffectChart"].forEach((selector) => {
      const node = document.querySelector(selector);
      if (node) node.innerHTML = '<div class="detail-empty">Core3 상세 분석을 불러오지 못했습니다.</div>';
    });
  }
  fetch(DATA_URL, { cache: "no-store" }).then((response) => {
    if (!response.ok) throw new Error(`analysis HTTP ${response.status}`);
    return response.json();
  }).then(render).catch(fail);
})();
