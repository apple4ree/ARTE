"use strict";

let runs, data, graph, strategy, stage;
const parameters = new URLSearchParams(location.search);
const flow = $("#flow");
const column = (title, cards) =>
  `<div class="column"><h3>${title}</h3><div class="stack">${cards.join("")}</div></div>`;
function connect() {
  const svg = flow.querySelector("svg");
  if (!svg) return;
  const vertical = matchMedia("(max-width:950px)").matches;
  svg.setAttribute("width", 0);
  svg.setAttribute("height", 0);
  svg.setAttribute("width", flow.scrollWidth);
  svg.setAttribute("height", flow.scrollHeight);
  const origin = svg.getBoundingClientRect();
  const byId = new Map(
    [...flow.querySelectorAll("[data-id]")].map((b) => [b.dataset.id, b]),
  );
  const paths = [];
  for (const b of byId.values()) {
    const from = byId.get(b.dataset.from);
    if (!from) continue;
    const a = from.getBoundingClientRect(),
      z = b.getBoundingClientRect();
    const x = a.right - origin.left - (vertical ? a.width / 2 : 0),
      y = a.bottom - origin.top - (vertical ? 0 : a.height / 2);
    const u = z.left - origin.left + (vertical ? z.width / 2 : 0),
      v = z.top - origin.top + (vertical ? 0 : z.height / 2);
    const mid = vertical ? (y + v) / 2 : (x + u) / 2;
    const line = vertical
      ? `${x},${mid} ${u},${mid}`
      : `${mid},${y} ${mid},${v}`;
    paths.push(
      `<path pathLength="1" d="M${x},${y} C${line} ${u},${v}" fill="none" stroke="${b.classList.contains("path") ? "#275acb" : "#97a8c4"}" stroke-width="2"/>`,
    );
  }
  svg.innerHTML = paths.join("");
}
new ResizeObserver(connect).observe(flow);

function observation() {
  const pattern = graph.patterns.find(
    (p) => p.pattern_id === $("#patterns").value,
  );
  if (!pattern) {
    $("#observation").textContent = "관측 패턴 기록 없음";
    return;
  }
  const round = graph.rounds.find((r) => r.round === pattern.round);
  const linked = graph.schemas.filter(
    (s) => s.pattern_id === pattern.pattern_id,
  );
  const arrows = (list) =>
    list?.map((x) => (x > 0 ? "↑" : x < 0 ? "↓" : "→")).join(" ") || "—";
  $("#observation").innerHTML =
    `<p><strong>${esc(pattern.pattern_id)} · ${number(pattern.step_ticks)}틱 간격</strong>　${linked.length ? "연결 가설 " + linked.length + "개" : "연결된 가설 없음"}</p>
    <dl class="facts"><dt>발생 횟수</dt><dd>관측 구간 ${number(pattern.observed_windows)}개 중 ${number(pattern.occurrences)}회</dd>
    <dt>변화 순서</dt><dd>신호 ${arrows(pattern.changes?.signal)}　환경 ${arrows(pattern.changes?.context)}</dd></dl>
    <p>${esc(round?.reason)}</p>`;
}

function render() {
  const node = data.nodes.find((n) => n.id === strategy);
  const chain = new Set();
  for (let id = strategy; id && !chain.has(id); id = graph.parents[id])
    chain.add(id);
  const schema = graph.schemas.find((s) => s.strategies.includes(strategy));
  const pattern = graph.patterns.find(
    (p) => p.pattern_id === schema?.pattern_id,
  );
  const query = new URLSearchParams({ run: data.runId, strategy, stage });
  history.replaceState(null, "", "?" + query);
  $("#atlas").href = "./?" + query;
  $("#journal").href =
    "mail.html?run=" + encodeURIComponent(data.runId) + "#journal";
  $("#counts").textContent =
    `관측 ${graph.rounds.length}라운드 · 패턴 ${graph.patterns.length}개 · 가설 ${graph.schemas.length}개 · 전략 ${data.nodes.length}개 · 평가 ${graph.evaluations.length}건`;
  $("#stages").innerHTML = Object.keys(data.stages)
    .map((s) => `<button aria-pressed="${s === stage}">${esc(s)}</button>`)
    .join("");
  const columns = [];
  if (pattern)
    columns.push(
      column("01　시장 패턴", [
        `<button class="origin cover" data-id="pattern"><small>관측 ${number(pattern.round)}라운드</small><b>${esc(pattern.pattern_id)} · ${number(pattern.step_ticks)}틱</b>${number(pattern.occurrences)}회 관측</button>`,
      ]),
    );
  if (schema)
    columns.push(
      column("02　경제적 가설", [
        `<button class="idea path" data-id="schema" data-from="pattern"><small>AlphaSchema</small><b>${esc(schema.event)}</b><small>${esc(schema.schema_id)}</small></button>`,
      ]),
    );
  const groups = new Map();
  for (const n of data.nodes) {
    const round = n.round || 0;
    if (!groups.has(round)) groups.set(round, []);
    const from =
      graph.parents[n.id] ||
      (schema?.strategies.includes(n.id) ? "schema" : "");
    const result = evaluationFor(graph, n.id, stage);
    const {filled: fills, net} = n.stages[stage] || {};
    groups.get(round)
      .push(`<button class="${chain.has(n.id) ? "path" : ""}" data-id="${esc(n.id)}" data-from="${esc(from)}" data-strategy aria-pressed="${n.id === strategy}">
      <small>${esc(n.id)}</small>
      <strong class="${netClass(net)}">실현손익 ${money(net)}원</strong>
      <b>${result?.match ? matchLabel(result.match.fills) : "체결 " + number(fills) + "건"}</b>
      <small>${result?.match ? "진입 판단 일치 " + number(result.match.decisions.matched) + " / " + number(result.match.decisions.total) : "패턴 일치도 기록 없음"}</small></button>`);
  }
  for (const round of [...groups.keys()].sort((a, b) => a - b))
    columns.push(
      column(
        round ? `0${round + 3}　정제 ${number(round)}차` : "03　초기 전략",
        groups.get(round),
      ),
    );
  flow.innerHTML = '<svg aria-hidden="true"></svg>' + columns.join("");
  connect();
  $("#selected").textContent = node.id;
  $("#record").innerHTML =
    `<p>${esc(node.title)}</p>` + evidence(graph, strategy, stage);
  if (pattern) $("#patterns").value = pattern.pattern_id;
  observation();
}

async function openResearch(run) {
  $("#runs").disabled = true;
  $("#research").hidden = true;
  $("#notice").textContent = "연구 기록 불러오는 중…";
  try {
    const item = runs.find((r) => r.id === run);
    data = await (await atlasFetch(item.snapshot)).json();
    if (data.runId !== run || !data.research || !data.nodes.length)
      throw Error("연구 기록을 확인할 수 없습니다.");
    graph = data.research;
    strategy =
      data.nodes.find((n) => n.id === parameters.get("strategy"))?.id ||
      data.nodes[0].id;
    stage = Object.keys(data.stages).includes(parameters.get("stage"))
      ? parameters.get("stage")
      : "Discovery";
    $("#runs").value = run;
    $("#notice").textContent = item.stale ? "이전 추출본 표시 중" : "";
    $("#patterns").innerHTML = graph.patterns
      .map(
        (p) =>
          `<option value="${esc(p.pattern_id)}">${esc(p.pattern_id)} · ${number(p.occurrences)}회</option>`,
      )
      .join("");
    const labels = {
      agent_completed: "Agent 완료",
      agent_failed: "Agent 오류",
      tool_completed: "도구 완료",
      checkpoint_reused: "이전 기록 재사용",
    };
    $("#events").innerHTML =
      graph.events
        .map(
          (e) =>
            `<li>${esc(labels[e.event])} · ${esc(e.tool || e.role)}<small>${timeLabel(e.at)}</small></li>`,
        )
        .join("") || "기록 없음";
    $("#research").hidden = false;
    render();
  } catch (e) {
    $("#notice").textContent =
      e.message + " 새로고침하거나 다른 실험을 선택하세요.";
  } finally {
    $("#runs").disabled = false;
  }
}
flow.onclick = (e) => {
  const button = e.target.closest("button");
  if (!button) return;
  if (button.hasAttribute("data-strategy")) {
    strategy = button.dataset.id;
    render();
    flow.querySelector('[aria-pressed="true"]').focus({ preventScroll: true });
  } else {
    const pattern = button.dataset.id === "pattern";
    if (pattern) {
      $("#patterns").value = graph.schemas.find((s) =>
        s.strategies.includes(strategy),
      ).pattern_id;
      observation();
    }
    $(pattern ? "#observation" : "#record")
      .closest("section")
      .scrollIntoView({ block: "start" });
  }
};
$("#patterns").onchange = observation;
$("#stages").onclick = (e) => {
  if (e.target.matches("button")) {
    stage = e.target.textContent;
    render();
  }
};
$("#runs").onchange = (e) => openResearch(e.target.value);
async function boot() {
  const catalog = await (await atlasFetch("data/catalog.json")).json();
  runs = catalog.runs.filter((r) => r.available && r.research);
  if (!runs.length) throw Error("수집된 Research Graph가 없습니다.");
  $("#runs").innerHTML = runs
    .map((r) => `<option value="${esc(r.id)}">${esc(runLabel(r))}</option>`)
    .join("");
  const run = parameters.get("run");
  await openResearch(runs.some((r) => r.id === run) ? run : runs[0].id);
}
boot().catch((e) => ($("#notice").textContent = e.message));
