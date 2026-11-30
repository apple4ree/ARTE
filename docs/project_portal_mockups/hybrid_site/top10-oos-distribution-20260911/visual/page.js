(() => {
  const BASE = 'top10-oos-distribution-20260911/';
  const BASE_STAGES = [['discovery', '발굴'], ['validation', '검증'], ['final', 'Final']];
  let STAGES = BASE_STAGES;  // OOS2 결과가 있으면 start() 에서 붙인다
  const COLOR = {discovery: '#2b5f97', validation: '#069c91', final: '#8c72be', oos2: '#c55916'};
  const DASH = {discovery: 'solid', validation: 'dash', final: 'dot', oos2: 'dashdot'};
  const $ = (id) => document.getElementById(id);
  let D = null;
  let current = null;

  const fmt = (v, d = 0) => v == null || !isFinite(v) ? '-' : Number(v).toLocaleString('ko-KR', {minimumFractionDigits: d, maximumFractionDigits: d});
  const sign = (v) => v > 0 ? '+' : v < 0 ? '−' : '';
  const man = (v) => v == null ? '-' : sign(v) + fmt(Math.abs(v) / 1e4, 1) + '만';
  const won = (v) => v == null ? '-' : sign(v) + fmt(Math.abs(v), 0) + '원';
  const bp = (v) => v == null ? '-' : sign(v) + fmt(Math.abs(v), 1) + 'bp';
  const pct = (v, d = 1) => v == null ? '-' : fmt(v * 100, d) + '%';
  const tone = (v) => v > 0 ? 'pos' : v < 0 ? 'neg' : '';
  const esc = (v) => String(v ?? '').replace(/[&<>"]/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
  const day = (d) => `${+d.slice(4, 6)}/${+d.slice(6)}`;
  const span = (dates) => dates.length > 2 ? `${day(dates[0])}–${day(dates.at(-1))} · ${dates.length}일` : dates.map(day).join('·');
  const layout = (extra = {}) => ({paper_bgcolor: '#fff', plot_bgcolor: '#fff', font: {family: 'Malgun Gothic, sans-serif', size: 10, color: '#6d8190'},
    margin: {l: 58, r: 22, t: 25, b: 42}, hoverlabel: {font: {size: 11}}, hovermode: 'closest',
    xaxis: {gridcolor: '#edf1f4', zeroline: false}, yaxis: {gridcolor: '#edf1f4', zeroline: true, zerolinecolor: '#b8c8d0'},
    legend: {orientation: 'h', x: 0, y: 1.13, font: {size: 10}}, ...extra});
  const plot = (id, traces, extra) => Plotly.react(id, traces, layout(extra), {displaylogo: false, responsive: true, modeBarButtonsToRemove: ['lasso2d', 'select2d']});

  // 요청한 지표만. [이름, 표시, 색 판단값]
  const METRICS = [
    ['순손익', (s) => man(s.net), (s) => s.net],
    ['거래당 순익', (s) => `${won(s.per_trade)}<small>${bp(s.per_trade_bp)}</small>`, (s) => s.per_trade],
    ['주문', (s) => `${fmt(s.posted)}건<small>신호 ${fmt(s.signals)}</small>`],
    ['체결', (s) => `${fmt(s.fills)}건`],
    ['체결률', (s) => pct(s.fill_rate)],
    ['MDD', (s) => pct(s.mdd, 2)],
    ['Sharpe', (s) => s.sharpe == null ? '-' : `${fmt(s.sharpe, 1)}<small>${s.sharpe_days}일</small>`],
    ['승률', (s) => pct(s.win_rate)],
  ];
  const cell = ([, show, value], s) => `<td class="${value ? tone(value(s)) : ''}">${show(s)}</td>`;

  function runSummary() {
    const c = D.counts, totals = D.algorithms.map((a) => a.stages.total);
    const lo = (key) => Math.min(...totals.map((t) => t[key])), hi = (key) => Math.max(...totals.map((t) => t[key]));
    $('runVerdict').innerHTML = `동결 ${c.frozen}개 중 <strong>${c.three_stage_positive}개가 발굴·검증·Final 모두 흑자</strong>다. 모두 정제 1라운드 자식이고, 6일 합 순손익은 ${man(lo('net'))}~${man(hi('net'))}, 거래당 ${won(lo('per_trade'))}~${won(hi('per_trade'))}(${bp(lo('per_trade_bp'))}~${bp(hi('per_trade_bp'))})이다.`
      + (D.oos2?.available ? ` <strong>OOS2(7/22–8/14 · 18거래일 · 선택에 한 번도 안 쓴 구간)에서는 ${D.oos2.positive}/${D.algorithms.length}개가 흑자</strong>다.`
        + (D.oos2.frozen_count ? ` 동결 ${D.oos2.frozen_count}개 전체로는 ${D.oos2.frozen_positive}개.` : '') : '');
    const s = D.settings;
    const boxes = [
      ['선택 기준', `${D.selection}. 구간별 양수는 발굴 ${c.positive.discovery} · 검증 ${c.positive.validation} · Final ${c.positive.final} / ${c.frozen}. 여기서는 순손익·거래당 순익·주문·체결·체결률·MDD·Sharpe·승률만 본다.`],
      ['run 설정', `전종목 · 가설 2 × variant 3 = 부모 6 → 청산 탐색 ${s.exit_search_cells}칸 → 정제 ${s.refinement} 자식 18 · Agent ${s.model} (${s.effort}) · ${s.portfolio}.`],
      ['읽을 때 주의', '발굴·검증·Final 은 구간마다 2거래일뿐이라 순손익과 Sharpe 가 크게 흔들린다. 파라미터와 청산은 발굴 2일에서 골랐다. 검증·Final 날은 선택에 안 썼지만 기본 청산을 정한 29일 재생에는 들어 있었다. '
        + (D.oos2?.available ? `OOS2 는 ${D.oos2.input}. ${D.oos2.method}.`
          + (D.oos2.negative_elsewhere_positive_oos2 ? ` 그런데 동결 ${D.oos2.frozen_count}개 중 ${D.oos2.frozen_positive}개가 OOS2 에서 흑자고, 발굴·검증·Final 에서 모두 적자였던 ${D.oos2.negative_elsewhere_positive_oos2}개도 OOS2 에서는 흑자다. 이 구간 자체가 거의 모두에게 유리하다는 뜻이므로, OOS2 숫자를 알고리즘을 가려내는 근거로 쓰면 안 된다.` : '')
          : '한 번도 안 쓴 OOS2(7/22–8/14)는 아직 결과가 없다.')],
    ];
    $('frameworkConditionSummary').innerHTML = boxes.map(([h, p]) => `<div><h3>${h}</h3><p>${esc(p)}</p></div>`).join('');
    $('runNote').textContent = '종목 수(날짜별 전종목) · ' + Object.entries(D.symbols).map(([d, n]) => `${day(d)} ${fmt(n)}`).join(' · ');
  }

  function comparison() {
    const stage = $('compareStage').value;
    $('compareTable').innerHTML = `<thead><tr><th>알고리즘</th>${METRICS.map(([name]) => `<th>${name}</th>`).join('')}</tr></thead><tbody>`
      + D.algorithms.map((a) => `<tr class="pick${a.id === current ? ' active' : ''}" data-id="${esc(a.id)}"><th>${esc(a.id)}<small>부모 ${esc(a.parent)}</small></th>${METRICS.map((m) => cell(m, a.stages[stage])).join('')}</tr>`).join('')
      + '</tbody>';
    $('compareTable').querySelectorAll('tr.pick').forEach((row) => row.onclick = () => {
      choose(row.dataset.id);
      $('algorithm').scrollIntoView({behavior: 'smooth', block: 'start'});
    });
    const ids = D.algorithms.map((a) => a.id);
    plot('compareNet', STAGES.map(([key, label]) => ({type: 'bar', name: label, x: ids, y: D.algorithms.map((a) => a.stages[key].net / 1e4),
      marker: {color: COLOR[key]}, hovertemplate: `%{x}<br>${label} %{y:+.1f}만<extra></extra>`})),
      {barmode: 'group', bargap: .25, xaxis: {tickangle: -25, automargin: true}, yaxis: {gridcolor: '#edf1f4', zeroline: true, zerolinecolor: '#b8c8d0', ticksuffix: '만'}});
  }

  function kpis(a) {
    const t = a.stages.total;
    const cards = [
      ['6일 순손익', man(t.net), t.net, '발굴+검증+Final · 구간마다 1천만원 시작'],
      ['거래당 순익', won(t.per_trade), t.per_trade, bp(t.per_trade_bp) + ' · 100만원 기준'],
      ['체결률', pct(t.fill_rate), null, `체결 ${fmt(t.fills)} / 주문 ${fmt(t.posted)}`],
      ['MDD', pct(t.mdd, 2), null, '구간별 최대 낙폭 중 최악'],
      ['Sharpe', fmt(t.sharpe, 1), null, `일수익률 ${t.sharpe_days}개 · √252`],
      ['승률', pct(t.win_rate), null, '체결 중 순손익 > 0'],
    ];
    $('kpis').innerHTML = cards.map(([label, value, v, note]) => `<div class="kpi"><span>${label}</span><strong class="${v == null ? '' : tone(v)}">${value}</strong><small>${esc(note)}</small></div>`).join('');
  }

  function hypothesis(a) {
    const h = a.hypothesis;
    $('lineageLabel').textContent = `정제 ${a.round}라운드 자식 · 부모 ${a.parent} · 제안 #${a.proposal_rank}`;
    $('hypothesisTitle').textContent = h.title;
    const claims = h.claims.map((c) => `<li><code>${esc(c.id)} · ${esc(c.feature)}</code><br>${esc(c.text)}</li>`).join('');
    const exit = a.exit.words.map((w) => `<li>${esc(w)}</li>`).join('');
    $('hypothesisBody').innerHTML = `<div><h3>근거</h3><p>${esc(h.rationale)}</p></div><div><h3>주장 (claim)</h3><ul>${claims}</ul></div>`
      + `<div><h3>청산 · 부모 청산 탐색에서 고른 칸</h3><ul>${exit}</ul><p><code>${esc(a.exit.cell)}</code></p></div>`;
  }

  function formula(a) {
    const f = a.formula;
    $('conditionExpression').textContent = f.lines.join('\n  AND ');
    $('rawExpression').textContent = f.expression;
    $('parameterTable').innerHTML = '<thead><tr><th>파라미터</th><th>종류</th><th>고른 값</th><th>발굴 격자</th><th>비고</th></tr></thead><tbody>'
      + f.parameters.map((p) => `<tr><th>${esc(p.name)}</th><td>${p.kind === 'rolling_quantile' ? '직전 100틱 분위' : '고정값'}</td><td>${p.kind === 'rolling_quantile' ? 'Q' : ''}${p.value}</td><td>${p.grid.join(' · ')}</td><td class="text">${p.framework_gate ? '프레임워크가 덧댄 스프레드 문턱' : ''}</td></tr>`).join('')
      + '</tbody>';
    $('featureTable').innerHTML = '<thead><tr><th>feature</th><th>계산</th><th>뜻</th></tr></thead><tbody>'
      + f.features.map((x) => `<tr><th>${esc(x.name)}</th><td class="text">${esc(x.observable)}</td><td class="text">${esc(x.meaning)}</td></tr>`).join('')
      + '</tbody>';
  }

  function stageTable(a) {
    const columns = [...BASE_STAGES.map(([key, label]) => [key, `${label} ${span(a.stages[key].dates)}`]), ['total', '발굴+검증+Final 6일 합'],
      ...STAGES.filter(([key]) => key === 'oos2').map(([key, label]) => [key, `${label} ${span(a.stages[key].dates)}`])];
    $('stageTable').innerHTML = `<thead><tr><th>지표</th>${columns.map(([, label]) => `<th>${label}</th>`).join('')}</tr></thead><tbody>`
      + METRICS.map((m) => `<tr><th>${m[0]}</th>${columns.map(([key]) => cell(m, a.stages[key])).join('')}</tr>`).join('')
      + '</tbody>';
  }

  function intraday(a) {
    const stages = STAGES.filter(([key]) => a.curves[key]);
    const bins = a.curves[stages[0][0]].cum_net.length, step = D.bin_minutes;
    const x = Array.from({length: bins}, (_, i) => `${String(9 + Math.floor(i * step / 60)).padStart(2, '0')}:${String((i * step) % 60).padStart(2, '0')}`);
    const band = [{type: 'rect', xref: 'x', yref: 'paper', x0: x[0], x1: x[2], y0: 0, y1: 1, fillcolor: '#fde68a', opacity: .35, line: {width: 0}}];
    plot('intraday', stages.map(([key, label]) => ({type: 'scatter', mode: 'lines', name: `${label} ${man(a.curves[key].cum_net[bins - 1])}`,
      x, y: a.curves[key].cum_net.map((v) => v / 1e4), line: {color: COLOR[key], width: 2, dash: DASH[key]},
      hovertemplate: `${label} %{x} 누적 %{y:+.1f}만<extra></extra>`})),
      {hovermode: 'x unified', shapes: band, xaxis: {gridcolor: '#edf1f4', nticks: 8}, yaxis: {gridcolor: '#edf1f4', zeroline: true, zerolinecolor: '#b8c8d0', ticksuffix: '만'}});
    plot('intradayFills', stages.map(([key, label]) => ({type: 'bar', name: label, x, y: a.curves[key].fills,
      marker: {color: COLOR[key]}, opacity: .75, hovertemplate: `${label} %{x} 체결 %{y}건<extra></extra>`})),
      {barmode: 'group', bargap: .1, shapes: band, showlegend: false, margin: {l: 58, r: 22, t: 8, b: 42},
        xaxis: {gridcolor: '#edf1f4', nticks: 8}, yaxis: {type: 'log', gridcolor: '#edf1f4', title: {text: '체결', font: {size: 10}}}});
  }

  const DAY_WIN = '#008678', DAY_LOSS = '#c54c53';
  const TIME_TICKS = {tickvals: [0, 60, 120, 180, 240, 300, 360, 390], ticktext: ['09:00', '10:00', '11:00', '12:00', '13:00', '14:00', '15:00', '15:30']};
  const SMALL_TICKS = {tickvals: [0, 120, 240, 390], ticktext: ['09:00', '11:00', '13:00', '15:30']};
  const label = (key) => STAGES.find(([k]) => k === key)[1];
  const clock = (m) => { const t = Math.floor(m); return `${String(9 + Math.floor(t / 60)).padStart(2, '0')}:${String(t % 60).padStart(2, '0')}`; };
  let PATHS = null;

  const dayBounds = (days) => {
    const lo = Math.min(0, ...days.map((d) => d.min / 1e4)), hi = Math.max(0, ...days.map((d) => d.max / 1e4));
    const pad = Math.max((hi - lo) * .08, .1);
    return [lo - pad, hi + pad];
  };
  const dayLayout = (range, small) => ({margin: small ? {l: 52, r: 14, t: 10, b: 36} : {l: 65, r: 22, t: 25, b: 55}, hovermode: 'x unified', showlegend: false,
    xaxis: {gridcolor: '#edf1f4', zeroline: false, range: [0, 390], ...(small ? SMALL_TICKS : TIME_TICKS)},
    yaxis: {gridcolor: '#edf1f4', range, zeroline: true, zerolinecolor: '#6b7f8d', zerolinewidth: 1.3, ticksuffix: '만'}});
  const dayTrace = (key, d, color, width) => ({type: 'scatter', mode: 'lines', x: d.curve.map((p) => p[0]), y: d.curve.map((p) => p[1] / 1e4),
    line: {color, width}, customdata: d.curve.map((p) => [key, d.date, clock(p[0]), p[1]]),
    hovertemplate: `${label(key)} · ${day(d.date)}<br>%{customdata[2]}<br>NET %{customdata[3]:,.0f}원<extra></extra>`});

  async function renderDays(a) {
    const url = BASE + 'stages/' + encodeURIComponent(a.id) + '.json';
    const data = await (await fetch(url + '?v=' + encodeURIComponent(D.generated_at || '1'))).json();
    if (current !== a.id) return;
    PATHS = data;
    $('stageDownload').href = url;
    const previous = $('stageDate').value;
    $('stageDate').innerHTML = '<option value="none">날짜 선택 → 한 곡선 크게</option>'
      + STAGES.flatMap(([key, lab]) => data.stages[key].days.map((d) => `<option value="${key}|${d.date}">${lab} · ${day(d.date)} · 종가 NET ${man(d.net)}</option>`)).join('');
    $('stageDate').value = [...$('stageDate').options].some((o) => o.value === previous) ? previous : 'none';
    drawDays();
  }

  function drawDays() {
    const panels = $('stagePanels');
    panels.querySelectorAll('.js-plotly-plot').forEach((el) => Plotly.purge(el));
    panels.replaceChildren();
    const all = STAGES.flatMap(([key]) => PATHS.stages[key].days), common = $('stageScale').value === 'common', bounds = dayBounds(all);
    for (const [key, lab] of STAGES) {
      const days = PATHS.stages[key].days;
      const group = document.createElement('section');
      group.className = 'stage-day-group';
      group.innerHTML = `<div class="stage-group-head"><h3 style="color:${COLOR[key]}">${lab}</h3><span class="unit">${span(days.map((d) => d.date))} · 구간 순손익 ${man(days.reduce((sum, d) => sum + d.net, 0))}</span></div><div class="stage-outcome-columns"></div>`;
      panels.append(group);
      const columns = group.querySelector('.stage-outcome-columns');
      for (const [kind, title, chosen, color] of [['win', '수익일', days.filter((d) => d.net > 0), DAY_WIN], ['loss', '손실일', days.filter((d) => d.net < 0), DAY_LOSS]]) {
        const column = document.createElement('section');
        column.className = 'stage-outcome-column stage-outcome-' + kind;
        column.innerHTML = `<h4 style="color:${color}">${title} · ${chosen.length}일</h4><div class="stage-day-grid"></div>`;
        columns.append(column);
        const grid = column.querySelector('.stage-day-grid');
        if (!chosen.length) { grid.innerHTML = '<p class="stage-outcome-empty">해당 날짜 없음</p>'; continue; }
        for (const d of chosen) {
          const id = `day-${key}-${d.date}`;
          const card = document.createElement('section');
          card.className = 'panel stage-card';
          card.innerHTML = `<div class="panel-head"><h3 style="color:${COLOR[key]}">${lab} · ${day(d.date)}${d.start > 32400 ? ' · 부분 관측' : ''}</h3><span class="unit">종가 NET ${man(d.net)} · 최저 ${man(d.min)} · 최고 ${man(d.max)}</span></div><div id="${id}" class="stage-day-plot"></div>`;
          grid.append(card);
          plot(id, [dayTrace(key, d, color, 2.2)], dayLayout(common ? bounds : dayBounds([d]), true));
          $(id).on('plotly_click', (event) => {
            const cd = event.points?.[0]?.customdata;
            if (!cd) return;
            $('stageDate').value = cd[0] + '|' + cd[1];
            focusDay();
            $('stageFocusPanel').scrollIntoView({behavior: 'smooth', block: 'center'});
          });
        }
      }
    }
    focusDay();
  }

  function focusDay() {
    const value = $('stageDate').value;
    $('stageFocusPanel').hidden = value === 'none' || !PATHS;
    if ($('stageFocusPanel').hidden) return;
    const [key, date] = value.split('|');
    const d = PATHS.stages[key].days.find((x) => x.date === date);
    if (!d) return;
    const all = STAGES.flatMap(([k]) => PATHS.stages[k].days);
    $('stageFocusTitle').textContent = `${label(key)} · ${day(date)} · 종가 NET ${man(d.net)} · 최저 ${man(d.min)} · 최고 ${man(d.max)}`;
    plot('stageFocus', [dayTrace(key, d, d.net >= 0 ? DAY_WIN : DAY_LOSS, 3)], dayLayout($('stageScale').value === 'common' ? dayBounds(all) : dayBounds([d]), false));
  }

  function choose(id) {
    const a = D.algorithms.find((item) => item.id === id) || D.algorithms[0];
    current = a.id;
    $('algorithm').value = a.id;
    history.replaceState(null, '', '#algo-' + a.id);
    $('algorithmId').textContent = `${a.id} · 청산 ${a.exit.profile_id}`;
    $('assumptions').textContent = '초기 1천만원(구간마다 새로) · 거래당 100만원 · 비용 23bp · 동시 주문 자리 10 · 15:15 진입 마감 · 15:17 정리 · 15:19 시장가';
    kpis(a); hypothesis(a); formula(a); stageTable(a); intraday(a); comparison();
    renderDays(a).catch((error) => console.error(error));
  }

  async function start() {
    try {
      D = await (await fetch(BASE + 'data.json?t=' + Date.now(), {cache: 'no-store'})).json();
      $('algorithm').innerHTML = D.algorithms.map((a, i) => `<option value="${esc(a.id)}">${String(i + 1).padStart(2, '0')} · ${esc(a.id)} · 6일 ${man(a.stages.total.net)}</option>`).join('');
      if (D.oos2?.available) {
        STAGES = [...BASE_STAGES, ['oos2', 'OOS2']];
        $('compareStage').insertAdjacentHTML('beforeend', '<option value="oos2">OOS2 7/22–8/14 · 18일</option>');
        $('oos2Badge').textContent = 'OOS2 7/22–8/14 · 호가 스냅샷';
        $('footerNote').textContent = 'OOS2 는 NAS 호가 스냅샷 입력(체결은 잔량 감소로 추정) · 3일 묶음 재생을 이어 붙임 · 발굴 구간 성과는 성능이 아니다 · OOS 확증 주장이 아니다';
      }
      runSummary();
      $('compareStage').onchange = comparison;
      $('stageScale').onchange = drawDays;
      $('stageDate').onchange = focusDay;
      $('algorithm').onchange = () => choose($('algorithm').value);
      const hash = location.hash.match(/^#algo-(.+)$/);
      choose(hash ? decodeURIComponent(hash[1]) : D.algorithms[0].id);
      $('loading').textContent = '';
    } catch (error) {
      $('loading').textContent = '불러오기 실패';
      console.error(error);
    }
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
