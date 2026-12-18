"use strict";

function stat(label, value, detail, warn = false) {
  return `<div class="stat ${warn ? "warn" : ""}"><p>${esc(label)}</p><b>${esc(value)}</b><small>${esc(detail)}</small></div>`;
}
let comparisonRequest = 0;

async function compareRun(run) {
  const ticket = ++comparisonRequest;
  const panel = $("#profits");
  panel.textContent = "전략별 손익 불러오는 중…";
  try {
    const data = await (await atlasFetch(run.snapshot)).json();
    if (ticket !== comparisonRequest) return;
    if (data.runId !== run.id) throw Error("저장 실험을 확인할 수 없습니다.");
    const stages = Object.keys(data.stages);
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
      <tbody>${rows.join("")}</tbody></table></div>
      <small>${run.stale ? "이전 추출본 · " : ""}청산 거래 기준 · 비용 차감 후 · 손익을 선택하면 해당 구간의 성과 분석으로 이동합니다.</small>`;
  } catch (e) {
    if (ticket === comparisonRequest) panel.textContent = e.message;
  }
}
function comparisonPicker(ready) {
  const picker = $("#compare-run");
  $(".comparison").hidden = !ready.length;
  if (!ready.length) return;
  const current = ready.find((r) => r.id === picker.value) || ready[0];
  picker.innerHTML = ready
    .map((r) => `<option value="${esc(r.id)}">${esc(runLabel(r))}</option>`)
    .join("");
  picker.value = current.id;
  picker.onchange = () => compareRun(ready.find((r) => r.id === picker.value));
  compareRun(current);
}
async function showServer() {
  const c = await (await atlasFetch("data/catalog.json")).json();
  const h = c.health;
  const fresh = h && Date.now() - Date.parse(h.checkedAt) < 15 * 60000;
  const ready = c.runs.filter((r) => r.available);
  comparisonPicker(ready);
  const active = fresh ? h.active : [];
  const stale = ready.filter((r) => r.stale).length;
  const due = Date.parse(c.nextCollectionAt) < Date.now();
  $("#health").innerHTML = `<div class="stats">${
    stat(
      "서버 상태 수집",
      fresh ? "최근 응답" : "확인 필요",
      timeLabel(h?.checkedAt),
      !fresh,
    ) +
    stat(
      "실행 확인된 실험",
      fresh ? active.length + "개" : "확인 불가",
      "5분마다 프로세스 확인",
      !fresh,
    ) +
    stat(
      "성과 분석 가능",
      ready.length + " / " + c.runs.length,
      "상세 없음 " +
        (c.runs.length - ready.length) +
        "개 · 이전 추출본 " +
        stale +
        "개",
    ) +
    stat(
      "실험 결과 수집",
      due ? "예정 시각 경과" : c.intervalHours + "시간 주기",
      timeLabel(c.collectedAt),
      due,
    )
  }</div><p>요청함 조회 기준 ${timeLabel(h?.workerCursor)}　·　마지막 백업 성공 ${timeLabel(h?.backupAt)}</p>
  ${active.map((r) => `<p>실행 중 · ${esc(runLabel(r))} · ${esc(r.state)}</p>`).join("")}`;
  $("#experiments").innerHTML =
    `<section><div class="row"><h2>최근 연구</h2><a href="research.html">Research Graph ↗</a></div>
  ${
    ready
      .slice(0, 5)
      .map(
        (
          r,
        ) => `<a class="entry" href="${r.research ? "research.html" : "./"}?run=${encodeURIComponent(r.id)}">
  <b>${esc(runLabel(r))}</b>
  <small><span>${r.stale ? "이전 추출본" : esc(runStates[r.state] || r.state)}</span>${r.research ? `패턴 ${r.research.patterns} · 가설 ${r.research.schemas} · ` : ""}전략 ${r.strategies} · 평가 ${number(r.completedStages)}건</small></a>`,
      )
      .join("") || "수집된 결과 없음"
  }
  </section>`;
}
async function showIssues(force) {
  const { tasks, time } = await readTasks(undefined, force);
  const logs = tasks
    .filter((t) => t.latestJournal)
    .sort((a, b) => b.latestJournal.time.localeCompare(a.latestJournal.time));
  const open = tasks.filter((t) => !t.issue.closedAt);
  const entry = (
    t,
    log,
  ) => `<a class="entry" href="mail.html#${log ? "journal" : "inbox"}/${t.issue.number}/${t.ordinal}">
    <b><span>#${t.issue.number}</span>${esc(log ? t.latestJournal.summary || t.name : t.name)}</b>
    <small>${timeLabel(log ? t.latestJournal.time : t.updated)}</small></a>`;
  $("#issues").innerHTML =
    `<p>열린 Issue의 요청 ${open.length}건 · 일지 있는 요청 ${logs.length}건</p>
  <h3>최근 작업 일지</h3>${
    logs
      .slice(0, 3)
      .map((t) => entry(t, true))
      .join("") || "기록 없음"
  }
  <h3>열린 Issue의 요청</h3>${
    open
      .slice(0, 2)
      .map((t) => entry(t, false))
      .join("") || "열린 요청 없음"
  }
  <small>GitHub 조회 ${timeLabel(time)}</small>`;
}
async function refresh(force) {
  $("#refresh").disabled = true;
  await Promise.all([
    showServer().catch((e) => {
      $("#health").textContent = e.message;
      $("#experiments").textContent = "실험 결과 연결 대기";
    }),
    showIssues(force).catch((e) => {
      $("#issues").textContent = e.message;
    }),
  ]);
  $("#refresh").disabled = false;
}
$("#refresh").onclick = () => refresh(true);
refresh(false);
setInterval(() => {
  if (!document.hidden && !$("#refresh").disabled)
    showServer().catch((e) => ($("#health").textContent = e.message));
}, 300000);
