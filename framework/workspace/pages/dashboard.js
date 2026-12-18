"use strict";

function highlights(run, data, stages) {
  const stage = stages.includes("Final") ? "Final" : stages.at(-1);
  const values = data.nodes.map(n => n.stages[stage]?.net).filter(Number.isFinite);
  const gains = values.filter(v => v > 0).length;
  const losses = values.filter(v => v < 0).length;
  const flat = values.length - gains - losses;
  const query = "?run=" + encodeURIComponent(run.id);
  const research = run.research;
  const cards = $("#highlights");
  cards.innerHTML = `
    <a class="card cover" href="./${query}">
      <span class="kicker">01　성과 분석</span>
      <strong>전략 ${number(data.nodes.length)}개</strong>
      <span>${esc(savedState(run))} · 구간 평가 ${number(run.completedStages)}건</span>
    </a>
    <div class="card">
      <span class="kicker">02　${esc(stage)} · 전략별 손익 분포</span>
      <strong>${values.length ? `<span class="positive">수익 ${gains}</span>　<span class="negative">손실 ${losses}</span>` : "평가 기록 없음"}</strong>
      <span>${values.length ? `보합 ${flat}개 · 미집계 ${data.nodes.length - values.length}개` : "해당 구간의 손익을 확인할 수 없습니다."}</span>
      <div class="distribution" aria-hidden="true"><i style="flex:${gains}"></i><i style="flex:${flat}"></i><i style="flex:${losses}"></i></div>
    </div>
    ${research ? `<a class="card pale" href="research.html${query}">
      <span class="kicker">03　연구 계보</span>
      <strong>관측 패턴 ${number(research.patterns)}개</strong>
      <span>가설 ${number(research.schemas)}개 → 전략 ${number(data.nodes.length)}개</span>
    </a>` : `<a class="card pale" href="mail.html${query}#journal">
      <span class="kicker">03　작업 일지</span>
      <strong>실험 기록 찾기</strong>
      <span>실험 ID로 관련 요청 검색</span>
    </a>`}`;
  cards.hidden = false;
}

let comparisonRequest = 0;

async function compareRun(run) {
  const ticket = ++comparisonRequest;
  const panel = $("#profits");
  $("#highlights").hidden = true;
  panel.textContent = "전략별 손익 불러오는 중…";
  try {
    const data = await (await atlasFetch(run.snapshot)).json();
    if (ticket !== comparisonRequest) return;
    if (data.runId !== run.id) throw Error("저장 실험을 확인할 수 없습니다.");
    const stages = Object.keys(data.stages);
    highlights(run, data, stages);
    const large = data.nodes.some((n) =>
      Object.values(n.stages).some((s) => Math.abs(s.net) >= 100000),
    );
    const rows = data.nodes.map((n) => {
      const cells = stages.map((stage) => {
        const s = n.stages[stage];
        const query = new URLSearchParams({
          run: run.id,
          strategy: n.id,
          stage,
        });
        const label = s?.net == null ? "—" : money(s.net) + "원";
        return `<td><a data-name="${esc(stage)}" class="${netClass(s?.net)}" href="./?${query}" aria-label="${esc(n.id)} ${esc(stage)} ${label}">${label}</a></td>`;
      });
      return `<tr><th scope="row">${esc(n.id)}<small>${n.parent ? "정제 " + n.round + "차" : "원본"}</small></th>${cells.join("")}</tr>`;
    });
    panel.innerHTML = `<div class="profit-table"><table class="${large ? "large" : ""}">
      <thead><tr><th scope="col">전략</th>${stages.map((stage) => `<th scope="col">${esc(stage)}</th>`).join("")}</tr></thead>
      <tbody>${rows.join("")}</tbody></table></div>`;
  } catch (e) {
    if (ticket === comparisonRequest) panel.textContent = e.message;
  }
}
function comparisonPicker(ready) {
  const picker = $("#compare-run");
  picker.hidden = !ready.length;
  if (!ready.length) {
    $("#highlights").hidden = true;
    $("#profits").textContent = "분석할 저장 실험이 없습니다.";
    return;
  }
  const current = ready.find((r) => r.id === picker.value) || ready[0];
  picker.innerHTML = ready
    .map((r) => `<option value="${esc(r.id)}">${esc(runLabel(r))}</option>`)
    .join("");
  picker.value = current.id;
  picker.onchange = () => compareRun(ready.find((r) => r.id === picker.value));
  compareRun(current);
}
async function showRuns() {
  const catalog = await (await atlasFetch("data/catalog.json")).json();
  const ready = catalog.runs.filter(r => r.available);
  comparisonPicker(ready);
  $("#experiments").innerHTML = ready.slice(0, 3).map(r => `
    <a class="entry" href="${r.research ? "research.html" : "./"}?run=${encodeURIComponent(r.id)}">
      <b>${esc(runLabel(r))}</b>
      <small>${esc(savedState(r))} · 전략 ${number(r.strategies)}개</small>
    </a>`).join("") || "수집된 결과 없음";
}

async function showIssues() {
  const { tasks } = await readTasks();
  const logs = tasks
    .filter((t) => t.latestJournal)
    .sort((a, b) => b.latestJournal.time.localeCompare(a.latestJournal.time));
  const open = tasks.filter((t) => !t.issue.closedAt);
  const entry = (t, log) => `<a class="entry" href="mail.html#${log ? "journal" : "inbox"}/${t.issue.number}/${t.ordinal}">
    <b><span>#${t.issue.number}</span>${esc(log ? t.latestJournal.title || t.latestJournal.summary || t.name : t.name)}</b>
    <small>${timeLabel(log ? t.latestJournal.time : t.request.time)}</small></a>`;
  $("#requests").innerHTML = open.slice(0, 3).map(t => entry(t, false)).join("") || "진행 가능한 요청 없음";
  $("#issues").innerHTML = logs.slice(0, 3).map(t => entry(t, true)).join("") || "일지 없음";
}

showIssues().catch(e => {
  $("#issues").textContent = $("#requests").textContent = e.message;
});
function updateRuns() {
  showRuns().catch(e => {
    if (!$("#compare-run").hidden) return;
    $("#profits").textContent = $("#experiments").textContent = e.message;
  });
}
updateRuns();
setInterval(() => {
  if (!document.hidden) updateRuns();
}, 300000);
